# `system_settings`: cấu hình chung và đồng bộ Gateway

Module lưu sáu cấu hình cho một nhà, cho phép `HOME_USER/ADMIN` đọc, chỉ `ADMIN` cập nhật; cung cấp một projection (bản chiếu chỉ gồm các trường cần gửi) tới Gateway. Lưu DB, gửi snapshot, nhận receipt xác nhận là ba mốc riêng. `SYNCED` không chứng minh quạt/servo/LED đã thực thi.

Code hiện đã nối port settings với [`GatewayAdapter`](../gateway/adapter.py) qua [`create_app`](../main.py). Các docstring và [contract 001](README.md) còn nhãn `DRAFT-MOCK` phản ánh phạm vi ban đầu; transport thật đã tồn tại, nhưng [wire contract 003](../gateway/README.md) vẫn draft và kiểm chứng lưu cấu hình/automation trên phần cứng thật vẫn cần bằng chứng riêng.

## Thành phần, mô hình và giá trị mặc định

```text
system_settings/
├── router.py        # GET/PATCH, parser JSON Decimal sau admission
├── schemas.py       # SettingsPatch/Response, temperature_tenths
├── models.py        # SystemSettings, GatewaySyncState
├── repository.py    # snapshot, validation, conditional update, receipt
├── service.py       # SettingsService và callback Gateway
└── gateway_port.py  # protocol nội bộ, context, snapshot/receipt model
```

Các default dưới đây được [`IdentityService.bootstrap_admin`](../identity/service.py) ghi một lần, không phải default tự khôi phục mỗi lần đọc hay restart.

| Trường HTTP | Kiểu, đơn vị, miền | Default bootstrap | Nơi sử dụng hiện tại |
| --- | --- | --- | --- |
| `automation_mode` | `Suggest` hoặc `Auto`, phân biệt hoa/thường | `Suggest` | Chọn nhánh suggestion/Auto và được kiểm lại trước dispatch tự động; gửi Gateway. |
| `temperature_threshold` | JSON number °C, 0 tới 50, chính xác bội 0.1 | 32.0 | Rule dùng phép so sánh `>`; lưu integer phần mười °C và gửi Gateway. |
| `away_mode` | JSON boolean | false | Mẫu cửa mới dùng để bật SECURITY; tắt Away resolve SECURITY ngay trong transaction PATCH. |
| `confirm_override_enabled` | JSON boolean | true | Đọc khi CONFIRM suggestion để quyết định gia hạn khóa; PATCH không sửa khóa đã có. |
| `max_sensor_age_seconds` | JSON integer, 1 tới 3600 s | 30 | Dashboard xét freshness; automation/alerts kiểm lại tuổi mẫu lúc xử lý. |
| `suggestion_ttl_seconds` | JSON integer, 1 tới 3600 s | 60 | Tính expires_at cho suggestion mới và cooldown theo hạn đó. |

[`SystemSettings`](models.py) là singleton (đúng một bản ghi chủ đạo) `settings_id=1`, `settings_version>=1`, `updated_by` FK tới `users.user_id`, `updated_at` UTC. CHECK giới hạn mode, nhiệt độ integer 0 tới 500, thời hạn và boolean. [`GatewaySyncState`](models.py) cũng key 1, FK tới settings, giữ `gateway_id`, `desired_gateway_version>=1`, `acknowledged_gateway_version` và `last_ack_at`. Hai trường ACK cùng null hoặc cùng khác null, ACK trong `[1, desired]`. Repository còn kiểm `desired<=settings_version`, Admin còn tồn tại, updater hợp lệ, kiểu giá trị lưu và Gateway ID cấu hình khớp DB.

| Dữ liệu | Ở đâu | Qua restart |
| --- | --- | --- |
| Sáu settings, metadata/version, desired/ack/time | Hai bảng DB | Giữ nguyên nếu dùng lại DB |
| `GatewaySnapshot`/`GatewayReceipt` | Pydantic object trong process | Đọc/tạo lại từ DB hoặc message |
| Current connection/context, dirty hint, retry schedule | Adapter/transport trong RAM | Mất; cần kết nối xác thực mới |

[`repository.read_snapshot`](repository.py) kiểm schema rồi join guard/settings/sync cùng các kiểm tra Admin/updater trong một SELECT. Đọc không tự seed/repair: chưa bootstrap sạch → `SETUP_REQUIRED`; thiếu/hỏng dữ liệu → `DATA_INTEGRITY_ERROR`; schema head hoặc Gateway ID khác → `CONFIGURATION_ERROR`. Mỗi request vẫn có các statement khác để auth/schema; không gọi toàn HTTP request là một snapshot isolation transaction.

## Giá trị nhiệt độ chính xác và validation PATCH

[`router.read_patch`](router.py) decode JSON bằng `parse_float=Decimal`, `parse_int=int`, cấm NaN/Infinity. Decimal giữ dạng số thập phân chính xác để không xét `32.1` qua sai số nhị phân của float. Đây là cơ chế biểu diễn/validation số, không phải thuật toán lọc cảm biến.

[`schemas.temperature_tenths`](schemas.py) chỉ nhận `int` đúng kiểu hoặc `Decimal`, kiểm hữu hạn và `[0,50]`, bỏ trailing zero của hệ số, rồi từ chối exponent nhỏ hơn −1. Cuối cùng đổi sang integer phần mười °C. `32.10` và `3.21e1` cùng thành `321`; `32.15` bị từ chối, không làm tròn; `0`, `-0.0` thành 0; chuỗi `"32.1"`, boolean, float truyền trực tiếp từ Python không hợp lệ. Chuyển float chỉ ở output sau khi storage đã được kiểm.

`SettingsPatch` strict, cấm extra field, bắt buộc `expected_version` integer ≥1 và ít nhất một trường settings. Trường bỏ qua được giữ nguyên; `null` gửi tường minh bị từ chối. `1.0` không được nhận cho trường integer; `true` không phải version. Một trường lỗi làm từ chối toàn PATCH trước transaction. Body rỗng → 422; JSON không parse được → 400; schema/policy sai → 422 với danh sách field/code đã lọc. Parser này không có hook cấm khóa JSON lặp như `dashboard.strict_json`.

## PATCH và optimistic concurrency control

Optimistic concurrency control (OCC: kiểm soát cập nhật đồng thời bằng version) yêu cầu client gửi version của bản đã đọc. Client đọc GET, chỉnh một số trường rồi PATCH `expected_version`. Version cũ phải GET lại và quyết định cập nhật mới; server không tự merge hai thay đổi dựa trên bản cũ.

```mermaid
sequenceDiagram
    participant C as Admin client
    participant R as settings.router
    participant S as SettingsService
    participant DB as Database
    participant G as GatewayAdapter
    participant A as AlertService
    participant E as EventHub
    C->>R: PATCH expected_version và các trường
    R->>R: admit_request, authenticate, Admin check
    R->>R: read_patch với Decimal, SettingsPatch
    R->>S: patch(token, changes) trong threadpool
    S->>DB: BEGIN, UPDATE mutation_guard
    S->>DB: valid_session, role Admin, read_snapshot
    alt expected_version cũ
        S->>DB: ROLLBACK
        S-->>R: SETTINGS_VERSION_CONFLICT
        R-->>C: 409
    else Version đúng, giá trị không đổi
        S->>DB: without_mutation, ROLLBACK
        S-->>R: Snapshot giữ nguyên
        R-->>C: 200
    else Có thay đổi
        S->>DB: UPDATE settings WHERE version cũ
        opt automation_mode hoặc nhiệt độ đổi
            S->>DB: desired_gateway_version = settings_version mới
        end
        S->>A: settings_changed(session, updated)
        A->>DB: Resolve SECURITY và cập nhật alarm nếu Away off
        S->>DB: COMMIT
        S->>E: Publish settings.updated và thay đổi alert
        opt Projection đổi và có port
            S->>G: notify_settings_available(gateway_id)
        end
        S-->>R: Snapshot đã lưu
        R-->>C: 200
    end
```

Thứ tự thực tế ở [`SettingsService.patch`](service.py): quota/auth/role và parse tại router; trong callback `apply` lấy lại phiên và role, `read_snapshot`, so version, chuyển storage values, rồi mới xét no-op. Cùng giá trị nhưng `expected_version` cũ vẫn 409. No-op rollback cả guard, giữ metadata, settings version, sync state, không notify.

Thay đổi thật gọi [`conditional_update`](repository.py): `UPDATE ... WHERE settings_id=1 AND settings_version=<bản đọc>`, tăng `settings_version` đúng một, đổi `updated_by/updated_at`. Rowcount khác 1 → 409. Mutation guard chung tuần tự hóa writer, còn điều kiện version thể hiện precondition của client. Nếu lock tạm thời, [common.write_transaction](../common/README.md) thử lại callback với DB mới nhưng giữ expected_version gốc, không tự đổi yêu cầu thành version hiện hành.

Trước commit, `changed` ghi `settings.updated` với settings_version mới vào bộ gom thay đổi; `on_change` đã được main nối tới `AlertService.settings_changed`, chạy trong cùng transaction. Lỗi callback làm rollback cả settings và cảnh báo. Sau commit, helper publish invalidation rồi chỉ khi projection đổi mới gọi notify Gateway. Notify là hint (gợi báo), không gửi snapshot cố định hoặc thực hiện request mạng trong transaction. Port ném lỗi thì service log warning cố định và vẫn trả 200, vì DB đã commit; adapter chưa hoạt động cũng có thể bỏ qua hint. Snapshot HTTP được dựng trong transaction, không chờ ACK nên có thể vẫn `PENDING` dù Gateway xác nhận rất nhanh ngay sau đó.

Ví dụ hai Admin cùng đọc version 4, người thứ nhất đổi Away → version 5. Người thứ hai gửi nhiệt độ với `expected_version=4` bị 409, dù sửa trường khác. Nếu người thứ hai GET lại rồi gửi `expected_version=5`, thay đổi mới được xét.

## Các version không cùng ý nghĩa

| Version | Ý nghĩa / khi đổi |
| --- | --- |
| `settings_version` | Tăng một với mọi thay đổi thật của bất kỳ trong sáu settings. Bootstrap =1. |
| `desired_gateway_version` | Nhận settings_version mới chỉ khi `automation_mode` hoặc nhiệt độ thay đổi; có thể nhảy số. |
| `config_version` trong snapshot/receipt | Tên trên wire của desired version; không phải một counter độc lập. |
| `acknowledged_gateway_version` | Version desired đã được current connection xác nhận và backend commit. |
| `schema_version` | Nội bộ settings luôn 1; Gateway router chuyển sang 1/2/3 theo subprotocol khi gửi/nhận. Đây là version cấu trúc message. |
| `mutation_guard.revision` | Revision chung của mọi mutation backend; xem [common](../common/README.md). |

Ví dụ từ `(settings=1, desired=1, ack=1)`: đổi Away → `(2,1,1)`, vẫn `SYNCED`; đổi TTL → `(3,1,1)`; đổi nhiệt độ → `(4,4,1)`, `PENDING`; receipt version 4 → `(4,4,4)`, `SYNCED`. Cập nhật projection không xóa ACK cũ ngay, nên có thể thấy `ack<desired`. Reconnect mới xóa ACK/time và yêu cầu xác nhận lại.

`public_settings` tính `SYNCED` chỉ khi `ack==desired`; còn lại `PENDING`. Đây không phải online/offline của Gateway. Sau restart backend, ACK bền vẫn được trả cho tới lần connection ready mới; Gateway connection status ở dashboard có thể `UNKNOWN` trong khi settings đang `SYNCED` theo receipt trước đó.

## Snapshot, transport, reconnect và receipt

[`repository.gateway_snapshot`](repository.py) tạo `GatewaySnapshot` từ bản đã kiểm: `type=settings.snapshot`, `schema_version=1`, Gateway ID, desired version và đúng hai trường `automation_mode/temperature_threshold`. Nhiệt độ tạo từ integer tenths thành Decimal; serializer xuất JSON number. Away, override, freshness, TTL không gửi trong projection này.

```mermaid
sequenceDiagram
    participant GW as Gateway peer
    participant A as GatewayAdapter và Connection
    participant S as SettingsService
    participant DB as Database
    GW->>A: WebSocket auth và readiness thành công
    A->>A: Giữ authority, thay context sang PREPARING
    A->>S: gateway_connection_ready(context)
    S->>DB: Guard, read_snapshot, xóa receipt cũ nếu có
    S->>DB: COMMIT hoặc rollback no-op khi ACK đã null
    S-->>A: Snapshot hiện hành
    A->>A: ONLINE
    A-->>GW: connection.ready
    A->>DB: latest_settings đọc lại snapshot và ACK
    A-->>GW: settings.snapshot
    GW->>GW: Validate và lưu bền theo contract
    GW->>A: settings.applied
    A->>A: business gate cho current context
    A->>S: record_gateway_receipt(context, payload)
    S->>S: Validate schema và Gateway ID
    S->>DB: Guard, đọc lại desired
    alt Version bằng desired và chưa ACK
        S->>DB: Ghi ACK/time, COMMIT
        S-->>A: accepted
    else Trùng, cũ hoặc tương lai
        S->>DB: without_mutation, ROLLBACK
        S-->>A: duplicate, stale hoặc invalid
    end
```

Sơ đồ thể hiện code [`GatewayAdapter.replace/latest_settings/receipt`](../gateway/adapter.py), [`GatewayState.replace/business/current_connection`](../gateway/session.py), [`Connection.run/reader/writer`](../gateway/router.py). Transport hiện đọc lại DB trước dispatch, không dùng snapshot ready làm hàng đợi các bản trung gian. `GatewayConnectionContext` là capability do adapter tạo: object chứng minh quyền kết nối trong process; sao chép cùng ID không tạo quyền. `current_connection` giữ authority qua callback/commit để replacement không xen giữa. Operation đã được business gate nhận có thể hoàn tất trước replacement; operation còn chờ từ phiên cũ không được quyền ghi cho phiên mới.

Sau ready thành công, ACK cũ bị xóa dù configuration không đổi. Ready DB lỗi rollback; không gửi snapshot/không công bố online cho candidate lỗi. Phiên cũ đã bị supersede không được tự hồi sinh. `_connection_gate` kiểm có adapter/context đúng type/Gateway ID rồi nhờ adapter xác thực current context, không tin `gateway_id` do payload tự khai.

[`record_gateway_receipt`](service.py) trả kết quả nội bộ:

| Trường hợp | Kết quả | Tác động DB settings |
| --- | --- | --- |
| Schema extra/thiếu/sai kiểu, wrong Gateway, context cũ/giả | `invalid` | Không ghi ACK |
| `config_version < desired` | `stale` | No-op, không lùi ACK/time |
| `config_version > desired` | `invalid` | No-op, không xác nhận bản backend chưa muốn |
| Bằng desired, đã ACK desired | `duplicate` | No-op, giữ nguyên `last_ack_at` |
| Bằng desired, chưa ACK | `accepted` | Ghi version và UTC backend nhận/ghi receipt trong transaction |

`GatewayReceipt` strict với `schema_version` integer đúng 1, `config_version` integer ≥1. Storage error không được đổi thành `accepted`. Trong wire v1, accepted/duplicate không có `settings.result` riêng; stale/invalid được transport đổi thành `protocol.error` `SETTINGS_STALE/SETTINGS_INVALID`. Receipt được chấp nhận ghi thêm `settings.updated` trong transaction; clear receipt lúc reconnect cũng phát thông báo nếu có thay đổi. Receipt hợp lệ có thể cập nhật observation Gateway ngoài transaction settings; do đó no-op receipt không có nghĩa toàn adapter tuyệt đối không có side effect.

Nếu notify thất lạc, adapter `_tick` đánh dấu đọc settings khoảng mỗi 5 s. [`SettingsSchedule.should_send`](../gateway/scheduler.py) gửi khi version chưa ACK và version khác lần gửi trước, hoặc đã đủ 5 s từ send-start cho cùng version. Version mới có thể gửi sớm hơn chu kỳ retry của bản cũ; không chờ receipt cũ. Khi socket chậm, send/close có timeout 5 s và backpressure (cơ chế từ chối/đóng khi phía nhận không theo kịp). Các mốc là policy code, không bảo đảm thời gian end-to-end cố định khi DB/network lỗi.

Reconnect lấy latest từ DB, không replay mọi lần chỉnh. Mất process giữa commit và notify không mất desired version; DB giữ receipt/settings nhưng RAM mất hint/schedule. Theo contract, Gateway cần validate và commit cấu hình của nó trước `settings.applied`; backend chỉ xác thực receipt đúng phiên/version, không trực tiếp kiểm tra ổ lưu trữ của phần cứng. Simulator và test transport là bằng chứng mô phỏng, không thay nghiệm thu mất điện HW.

## Giao diện và ví dụ

| Loại | Giao diện | Quyền / kết quả / lỗi chính |
| --- | --- | --- |
| HTTP GET | `/api/v1/system-settings` | Phiên `HOME_USER/ADMIN`; 200; 401, 429, 503. |
| HTTP PATCH | `/api/v1/system-settings` | Admin; 200 cả no-op; 400 JSON, 401, 403, 409 version, 422 validation, 429, 503. |
| Internal read port | `read_latest_gateway_snapshot(gateway_id)` | Adapter tin cậy, Gateway ID cấu hình; không phải route công khai. |
| Internal callback | `gateway_connection_ready(context)` | Current context, trả snapshot và reset receipt theo transaction. |
| Internal callback | `record_gateway_receipt(context, payload)` | Current context, trả disposition trong bảng trên. |
| Adapter port | `notify_settings_available(gateway_id)` | Hint sau commit; `current_connection(context)` là context manager giữ quyền qua callback. |

HTTP success dùng `Cache-Control: no-store`; lỗi chung có thể 500 như các feature khác. Module không có CLI riêng; bootstrap defaults thuộc `cli.py/identity`. Contract tích hợp: [OpenAPI chính thức 1.0.0](../../contracts/openapi.json), PUBLISHED / 19 operations, và [FE guide](../../contracts/frontend-api-guide.md). Review/nghiệm thu bên ngoài vẫn pending.

Ví dụ PATCH với `Authorization: Bearer <ADMIN_SESSION_TOKEN>` và `Content-Type: application/json`:

```json
{"expected_version":1,"automation_mode":"Auto","temperature_threshold":33.5}
```

Response 200 giả, trước ACK Gateway:

```json
{
  "automation_mode": "Auto",
  "temperature_threshold": 33.5,
  "away_mode": false,
  "confirm_override_enabled": true,
  "max_sensor_age_seconds": 30,
  "suggestion_ttl_seconds": 60,
  "settings_version": 2,
  "updated_by": "11111111-1111-4111-8111-111111111111",
  "updated_at": "2026-11-15T03:00:00Z",
  "gateway_sync": {
    "gateway_id": "gateway-01",
    "status": "PENDING",
    "desired_gateway_version": 2,
    "acknowledged_gateway_version": null,
    "last_ack_at": null
  }
}
```

Ví dụ dưới dùng WebSocket v1 (v2/v3 thay schema_version bằng version đã thương lượng); nội bộ GatewaySnapshot/GatewayReceipt vẫn dùng version 1:

```json
{"type":"settings.snapshot","schema_version":1,"gateway_id":"gateway-01","config_version":2,"settings":{"automation_mode":"Auto","temperature_threshold":33.5}}
```

```json
{"type":"settings.applied","schema_version":1,"gateway_id":"gateway-01","config_version":2}
```

Gửi lại PATCH đầu với expected 1 sau khi đã lên 2 trả 409, kể cả giá trị giống. Gửi `{"expected_version":2,"temperature_threshold":33.50}` là no-op 200. Gửi `{"expected_version":2,"temperature_threshold":33.51}` trả 422, toàn cấu hình giữ nguyên. Gửi chỉ `expected_version` cũng 422.

## Bản đồ cơ chế, kiểm chứng và giới hạn

| Cơ chế | Mục đích | File / symbol |
| --- | --- | --- |
| Decimal → integer tenths | Kiểm 0.1°C chính xác, không làm tròn đầu vào | [`schemas.py`](schemas.py): `temperature_tenths`, `SettingsPatch.storage_values` |
| OCC + guarded conditional UPDATE | Không ghi đè bản client đọc đã cũ | [`service.py`](service.py): `patch`; [`repository.py`](repository.py): `conditional_update` |
| Joined snapshot + validation | Settings/metadata/sync nhất quán, phát hiện dữ liệu hỏng | [`repository.py`](repository.py): `read_snapshot`, `validate_snapshot` |
| Projection version | Chỉ đồng bộ hai trường Gateway sử dụng | [`repository.py`](repository.py): `gateway_snapshot`, `conditional_update` |
| Durable desired state + hint sau commit | Khôi phục khi notify mất, gửi latest | [`service.py`](service.py): `patch`; [`gateway/adapter.py`](../gateway/adapter.py): `_tick` |
| Context gate và receipt matching | Ngăn phiên cũ/ACK cũ thay trạng thái mới | [`service.py`](service.py): `_connection_gate`, `record_gateway_receipt`; [`gateway/session.py`](../gateway/session.py) |

Test tiêu biểu: [`test_settings_validation.py`](../../tests/contract/test_settings_validation.py) kiểm kiểu/precision/body; [`test_settings_races.py`](../../tests/integration/test_settings_races.py) kiểm cùng version, revoke trước guard và retry vẫn giữ expected version; [`test_settings_persistence.py`](../../tests/integration/test_settings_persistence.py) kiểm lưu/đọc; [`test_settings_scope_isolation.py`](../../tests/integration/test_settings_scope_isolation.py) kiểm ranh giới cấu hình; [`test_gateway_settings_receipts.py`](../../tests/integration/test_gateway_settings_receipts.py) dùng port mock kiểm duplicate/stale/giả context/rollback; [`test_gateway_settings_transport_races.py`](../../tests/integration/test_gateway_settings_transport_races.py) kiểm ready lỗi và ACK xen PATCH qua transport. Lệnh chạy nhóm ở [README package](../README.md).

Khi cứ `PENDING`, kiểm lần lượt Gateway credential/catalog/readiness, current socket, desired so với ACK, receipt schema/version và lỗi storage; đừng lặp PATCH để tăng version. Khi 409, GET lại thay vì retry nguyên body; 503 dữ liệu hỏng cần chẩn đoán DB, không bootstrap reset. Gateway có thể offline trong khi settings vẫn `SYNCED` theo receipt đã lưu; trạng thái kết nối nằm ở dashboard.

## Thời điểm tác động tới các feature khác

| Thay đổi | Tác động ngay trong PATCH | Lần xử lý tiếp theo |
| --- | --- | --- |
| Away off | Resolve mọi SECURITY đang ACTIVE; tính lại alarm desired trong cùng transaction | Gateway v3 gửi alarm latest theo lịch khoảng 1 giây |
| Away on | Chỉ lưu setting, không quét lại cửa cũ | Mẫu door_open hợp lệ mới quyết định SECURITY |
| Mode/threshold | Tăng desired Gateway version; không phát command ngay | Telemetry chọn Suggest/Auto; Auto kiểm lại policy trước dispatch |
| Max sensor age | Không chọn lại pointer từ history | GET tính freshness mới; rule/alert và Auto kiểm tuổi dữ liệu hiện tại |
| Suggestion TTL | Không đổi expires_at của suggestion cũ | Suggestion mới lấy TTL hiện hành; cooldown dùng expires_at đã lưu |
| Confirm override | Không rút, xóa hay gia hạn khóa hiện tại | CONFIRM đọc giá trị mới; UI/VOICE vẫn luôn gia hạn khóa khi accepted |

Đổi mode sang Auto không chuyển toàn bộ PENDING suggestion thành command. `AutomationService.decide` coi CONFIRM là quyết định của người dùng: kiểm phiên, status/expiry và admission chung, đọc confirm_override_enabled, nhưng không chạy lại rule nhiệt độ hoặc `allowed` của Auto. Có thể CONFIRMED kèm command REJECTED; phải đọc cmd_id/reason. Chi tiết ở [automation](../automation/README.md).

Thay đổi desired alarm không nằm trong projection hai trường settings; đó là luồng riêng của [alerts](../alerts/README.md). Settings SYNCED chỉ là receipt cấu hình, không chứng minh alarm hay actuator đã hoạt động.

[Module settings](README.md) mô tả nền tảng và các consumer hiện tại. Nhãn DRAFT-MOCK trong docstring không có nghĩa adapter còn chỉ là mock. Contract Gateway vẫn draft; peer kiểm thử không chứng nhận firmware lưu bền hay thiết bị thực thi.
