# Alerts: cảnh báo nghiệp vụ và alarm output

Module lưu SECURITY, SENSOR_FAULT, GATEWAY_OFFLINE, cung cấp API đọc và điều phối alarm desired/receipt qua Gateway v3. Cảnh báo nghiệp vụ, output mong muốn và receipt delivery (xác nhận tiếp nhận yêu cầu output) là ba trạng thái riêng. `hardware_verified` hiện luôn false; gửi alarm hoặc nhận SIMULATED không chứng minh âm thanh/LED vật lý đã hoạt động. [README package](../README.md) có tổng quan, [commands](../commands/README.md) quản lý LED overlay và bằng chứng thiết bị.

## Cấu trúc và caller

```text
alerts/
├── service.py     # AlertService: set, sensor, settings_changed, tick, frame, receipt, read
├── models.py      # Alert và AlarmOutput
├── router.py      # GET /api/v1/alerts
└── schemas.py     # AlertDTO, AlarmOutputDTO và list
```

Main nối AlertService với CommandRuntime; AutomationService gọi sensor trong transaction telemetry. SettingsService gọi settings_changed trong transaction PATCH. Gateway flow tick gọi tick trong transaction khoảng mỗi giây và gửi frame alarm qua writer hiện có. Receipt chạy trên data worker dưới current-connection business gate. Module không có writer/network client riêng hay endpoint tạo/resolve alert thủ công.

## Dữ liệu và chống trùng

[Migration 0004](../../migrations/versions/0004_core_flows.py) tạo:

| Bảng | Khóa/invariant và ý nghĩa |
| --- | --- |
| alerts / Alert | alert_id UUID; kind/source_id, status, created_at/resolved_at, version; ACTIVE phải resolved_at=null, RESOLVED phải có thời điểm |
| alarm_outputs / AlarmOutput | PK gateway_id; desired ACTIVE/INACTIVE, version>=1, 0<=delivered_version<=version, delivery_status và updated_at |

Partial unique index `uq_alerts_active_source` chỉ cho một ACTIVE theo (kind,source_id). `AlertService.set` tìm ACTIVE: điều kiện true mà chưa có thì tạo UUID mới/version=1; false và đang ACTIVE thì resolve/version+1; cùng điều kiện không tạo row hay tăng version. Guard tuần tự hóa caller tuân theo helper, index là ràng buộc thêm của DB.

Sau resolve, lần kích hoạt mới tạo alert_id mới/version=1, không mở lại row RESOLVED. Alert history và alarm desired/delivery giữ qua restart. last_connection không quyết định lifecycle hiện tại; trạng thái liveness thật lấy từ GatewayState trong RAM. Watermark sensor bền ở automation.

```mermaid
stateDiagram-v2
    [*] --> ACTIVE: Điều kiện bật, tạo alert_id mới và version 1
    ACTIVE --> ACTIVE: Điều kiện vẫn bật, không tạo trùng
    ACTIVE --> RESOLVED: Điều kiện tắt, version tăng
    RESOLVED --> [*]: Giữ row lịch sử
    note right of RESOLVED
        Kích hoạt lại tạo alert_id khác
        Row này không trở về ACTIVE
    end note
```

## Nguồn và điều kiện của từng cảnh báo

| Kind/source_id | Kích hoạt | Resolve và trường hợp giữ nguyên |
| --- | --- | --- |
| SENSOR_FAULT / sensor_id:quantity | Current sample đủ điều kiện flow nhưng quality khác VALID, gồm MISSING/null/sentinel/out-of-range | Quantity VALID mới hơn watermark resolve; mẫu replay/cũ/stale không tác động |
| SECURITY / sensor_id của cửa | door_open VALID có value_text="1", away_mode=true | door_open VALID mới bằng 0 hoặc tắt Away; door sample lỗi giữ SECURITY hiện tại và có thể thêm SENSOR_FAULT |
| GATEWAY_OFFLINE / gateway_id | Flow tick thấy status OFFLINE | ONLINE resolve; UNKNOWN không kích hoạt hoặc resolve |

Các callback sensor chỉ được gọi cho `current_samples` qua [automation](../automation/README.md): live, accepted, đủ điều kiện current/error, tuổi lúc xử lý trong [0,max_sensor_age_seconds], measured_at vượt watermark. Điều kiện default tuổi tối đa 30 giây. Telemetry tương lai trong dung sai 2 giây của dashboard không kích flow khi tuổi còn âm.

Không có watchdog riêng tạo SENSOR_FAULT khi sensor im lặng hoặc giá trị chỉ chuyển STALE do thời gian. GATEWAY_OFFLINE cần liveness đã được quan sát; backend mới khởi động với UNKNOWN không tự coi là mất mạng. Alert OFFLINE đã lưu có thể vẫn ACTIVE qua restart UNKNOWN đến khi nhận ONLINE.

Tắt Away resolve mọi SECURITY đang ACTIVE trong cùng transaction PATCH và tính lại alarm desired. Bật Away chỉ lưu setting, không quét lại mẫu cửa cũ; phải đợi mẫu đủ điều kiện mới. Nếu Away đang false, mọi PATCH thật vẫn gọi settings_changed và resolve SECURITY còn ACTIVE; no-op PATCH không gọi callback.

## Một vòng SECURITY và transaction

Ví dụ Away=true, cửa có mẫu mới door_open=1 hợp lệ: tạo alert A/version1 ACTIVE và alarm desired ACTIVE. Cửa gửi null tiếp theo: A giữ ACTIVE, thêm SENSOR_FAULT; không diễn giải dữ liệu lỗi là đã đóng cửa. Sau mẫu mới door_open=0 hợp lệ: resolve A/version2 và fault nếu đang ACTIVE. Alarm chỉ về INACTIVE khi không còn SECURITY ACTIVE nào khác.

```mermaid
sequenceDiagram
    participant G as Gateway
    participant AU as AutomationService
    participant AL as AlertService
    participant DB as Database
    participant EV as EventHub
    G->>AU: Telemetry cửa mới
    AU->>DB: Guard, ingest/current và watermark
    AU->>AL: sensor trong cùng session
    AL->>DB: set SENSOR_FAULT và SECURITY theo quality/Away
    AL->>DB: output theo tồn tại SECURITY ACTIVE
    AU->>DB: COMMIT
    AU->>EV: alert.updated và sensor.updated
    G->>AL: Gateway timer yêu cầu latest alarm frame
    AL->>DB: Đọc AlarmOutput
    AL-->>G: alarm.desired qua singleton writer
    G->>AL: alarm.applied đúng phiên/version
    AL->>DB: Guard, lưu delivered_version/status, COMMIT
    AL->>EV: alert.updated với resource_id Gateway
    Note over G,AL: Receipt không chứng minh âm thanh phần cứng
```

set/output cùng transaction với telemetry hoặc settings; lỗi rollback cả alert và dữ liệu kích hoạt. ORM after_flush gom alert.updated; alarm receipt gọi changed tường minh. DB commit xong mới publish, không chờ FE nhận event. Timer phát alarm độc lập response HTTP và telemetry.result.

## Alarm desired, receipt và reconnect

`output` tính `desired=ACTIVE` nếu tồn tại ít nhất một SECURITY ACTIVE, ngược lại INACTIVE. SENSOR_FAULT/GATEWAY_OFFLINE không tự bật sound_requested. Row alarm đầu tiên có version=1, delivered_version=0, delivery_status=PENDING. Khi desired đổi, tăng version, đặt PENDING và updated_at; giữ delivered_version cũ để biết receipt đã thuộc bản trước. Nếu desired không đổi, không tăng version.

Tick với connection v3 bảo đảm có row output ban đầu, kể cả INACTIVE. `frame` chỉ trả khi connection v3 và ready; adapter lấy latest khoảng mỗi 1 giây, đưa vào sync_pending gộp theo loại rồi gửi qua singleton writer. Code vẫn gửi lại current desired sau receipt, không có nhánh ngừng gửi chỉ vì delivered_version đã bằng version; dưới tải thực tế có thể gửi trễ hơn một giây.

BE → Gateway, ví dụ giả:

```json
{"type":"alarm.desired","schema_version":3,"gateway_id":"gateway-01","version":1,"security":true,"sound_requested":true}
```

Gateway → BE:

```json
{"type":"alarm.applied","schema_version":3,"gateway_id":"gateway-01","version":1,"delivery_status":"SIMULATED"}
```

Receipt shape đóng, version integer từ 1 tới int64, gateway_id đúng cấu hình, delivery_status chỉ SIMULATED/UNSUPPORTED/UNKNOWN. Không có HARDWARE_VERIFIED/APPLIED_SUCCESS trên wire hiện tại.

`receipt` giữ business authority rồi transaction: chỉ nhận version bằng row.version hiện hành; stale/future không đổi delivery hoặc mở gate. Cùng version/status đã lưu không đổi payload nghiệp vụ, nhưng callback vẫn return bình thường nên guard có thể tăng. Receipt khác status cùng current version được lưu. Sau commit, đặt connection.alarm_version nếu context vẫn đúng.

Command v3 yêu cầu alarm_version khác 0 để hoàn tất readiness ban đầu của phiên. Gate hiện không so alarm_version với mọi desired version mới trong DB; LED còn bị chặn trực tiếp khi desired SECURITY ACTIVE. Do đó command có thể được nhận khi Gateway chưa ACK lần đổi alarm mới nhất.

Reconnect không xóa delivered_version/status đã lưu; connection mới chưa có alarm_version nên cần receipt current version mới để mở gate. Receipt cũ trên DB không tự làm phiên mới ready. Alarm API có thể báo delivery SIMULATED trong lúc Gateway OFFLINE; phải đọc thêm trạng thái kết nối. Khi chưa có row, alarm_output=null.

## LED overlay và âm thanh

SECURITY desired được Gateway dùng cho alarm output và LED arbiter (bộ phận chọn ưu tiên). DISCONNECT là lý do do Gateway tự quản lý; resolve SECURITY không xóa DISCONNECT. [Command control](../commands/control.py) nhận led.alert.state và chiếu ACTIVE/INACTIVE/UNKNOWN theo revision/sync/time. Đây là observation riêng, không sửa confirmed_state ON/OFF.

LED command bị PRIORITY_BLOCKED khi SECURITY desired ACTIVE hoặc overlay ACTIVE; UNKNOWN/stale không được suy thành INACTIVE. Khi clear, backend không phát command khôi phục trạng thái cũ. Alert ACTIVE chỉ chứng minh điều kiện nghiệp vụ đang bật, không xác nhận đèn đang nháy hoặc loa đang kêu.

Delivery SIMULATED biểu thị kết quả mô phỏng; UNSUPPORTED/UNKNOWN cũng không xác nhận phần cứng. HTTP luôn xuất hardware_verified=false. Thiết bị âm thanh, đường điều khiển và ACK phần cứng thật vẫn cần thống nhất; xem ranh giới [Gateway v3/alarm](README.md).

## HTTP và realtime

GET `/api/v1/alerts` yêu cầu Bearer HOME_USER/ADMIN, quota reads, xác thực lại ở service và kiểm readiness. Query chỉ status ACTIVE (default) hoặc RESOLVED, limit 1 tới 100 (default20), offset 0 tới 1.000.000 (default0). Từ chối query lạ/lặp và body. Response items,total,limit,offset kèm alarm_output; no-store. Không có API ack/resolve thủ công.

Ví dụ `GET /api/v1/alerts?status=ACTIVE&limit=20&offset=0` khi chưa có alert/output:

```json
{"items":[],"total":0,"limit":20,"offset":0,"alarm_output":null}
```

List sắp created_at DESC, alert_id DESC. Helper count/page dùng hai SELECT; không có revision fence hoặc snapshot xuyên trang, và trên PostgreSQL READ COMMITTED chúng có thể thấy hai thời điểm khác nhau. Lỗi chính 401/403, 422, 429, 500, 503 setup/config/integrity/storage.

alert.updated báo tạo/resolve alert với resource_id=alert_id, version của alert; receipt output báo resource_id=gateway_id và alarm version. FE nên refresh cả list/alarm_output, không giả định mọi resource_id đều là UUID cảnh báo. Mặc định list ACTIVE không có row vừa RESOLVED; cần query RESOLVED nếu đang hiển thị lịch sử. [Events](../events/README.md) chỉ giao nhận best effort và yêu cầu HTTP resync.

## Kiểm chứng và chẩn đoán

| Cơ chế | Mục đích | File/symbol |
| --- | --- | --- |
| Active unique + guarded set | Không tạo trùng cảnh báo đang bật | [models.py](models.py), `uq_alerts_active_source`; [service.py](service.py), `set` |
| Watermark và quality | Mẫu cũ/lỗi không giải quyết SECURITY sai | [automation/service.py](../automation/service.py), `ingest`; `AlertService.sensor` |
| Durable desired/version | Giữ yêu cầu alarm qua reconnect, bỏ receipt cũ | `output/frame/receipt` |
| Status và delivery tách biệt | Không báo hardware success từ transport | [schemas.py](schemas.py), `AlarmOutputDTO` |
| Callback trong transaction | Tắt Away và resolve nguyên tử | `settings_changed`, [settings service](../system_settings/service.py) |

[Core flows](../../tests/integration/test_core_flows.py) kiểm SECURITY/fault/recovery, replay và old close không resolve; [core transport](../../tests/integration/test_core_transport.py) kiểm OFFLINE/ONLINE bằng socket. Điều kiện và lệnh tái lập ở [README package](../README.md).

SECURITY không resolve: kiểm cửa có mẫu VALID mới hơn watermark và Away hiện hành; null/replay không phải bằng chứng cửa đóng. SENSOR_FAULT còn ACTIVE dù dashboard giữ value cũ: xem error.source và quality, không chỉ value. Alarm PENDING: kiểm v3, current version receipt và queue; output SIMULATED nhưng không có âm thanh thật là đúng giới hạn hiện tại. UNKNOWN sau restart không tự resolve alert OFFLINE đã lưu.
