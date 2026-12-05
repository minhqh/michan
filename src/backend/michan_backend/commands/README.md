# Commands: nhận lệnh, thực thi và đối soát

Module quản lý lệnh tới FAN, SERVO và LED từ UI, voice, rule nhiệt độ hoặc xác nhận suggestion. Tất cả producer (thành phần tạo lệnh) dùng `CommandService.commit/admit`, chung active slot theo thiết bị (chỗ giữ lệnh chưa có kết quả cuối), manual override (khóa tạm thời ngăn tự động hóa) và writer Gateway (thành phần gửi qua socket). [README package](../README.md) có cách chạy; [Gateway](../gateway/README.md) chịu trách nhiệm socket và quyền phiên.

Command SUCCEEDED cần evidence (bằng chứng kết quả) gốc được backend chấp nhận. HTTP 202, socket send hay control.applied không đủ. Khi không biết execution đã xảy ra chưa, command giữ UNKNOWN và chặn lệnh mới của thiết bị.

## Thành phần và dependency

```text
commands/
├── router.py       # POST command, GET detail và lịch sử
├── schemas.py      # request/DTO, intent, canonical UUID, projection và query
├── service.py      # CommandService, admission/transaction/clock/capacity
├── execution.py    # dispatch marker, transport result, evidence settlement
├── control.py      # control sync, manual lock handover và LED overlay
├── recovery.py     # CommandRuntime: startup recovery, tick và query
├── repository.py   # readiness controls và history một statement
├── models.py       # command, control, dispatch, evidence và diagnostic
├── wire.py         # closed schema cho input Gateway v2/v3
└── ports.py        # Reservation: quyền giữ/trả credit
```

HTTP gọi service qua threadpool sau admission/auth. Voice/automation gọi `commit/admit` nội bộ; người gọi chịu trách nhiệm xác thực người dùng hoặc nguồn hệ thống. Gateway timer gọi `tick`; writer gọi `start_dispatch/transport_result`; data worker gọi `accept_evidence` dưới business gate. Common cung cấp guard/clock/events; dashboard cung cấp catalog, readiness và nơi lưu confirmed observation.

Enum DTO còn có HW_BUTTON, SECURITY, OFFLINE_RULE. `admit` hiện chỉ nhận UI_BUTTON, VOICE, TEMP_RULE, SUGGESTION_CONFIRM, RECOMMENDER; không có producer/HTTP ingress đầy đủ cho các nguồn enum còn lại. RECOMMENDER đã có [scheduler](../recommender/scheduler.py) push history mỗi 5 phút, lịch tương lai và confirmation nhóm; xem [tích hợp AI](../../../../docs/BACKEND_AI_INTEGRATION.md). Offline execution/ingress không thuộc gói bàn giao FE hiện tại.

## Dữ liệu và invariant

Các bảng được tạo ở [0003](../../migrations/versions/0003_device_control.py); [0004](../../migrations/versions/0004_core_flows.py) cho phép khóa nullable với nonmanual command.

| Bảng/model | Khóa và ràng buộc có ảnh hưởng |
| --- | --- |
| commands / Command | cmd_id UUID; unique identity UI (user_id,operation,client_request_id); unique device_sequence/device và suggestion_id; target-intent phải đúng loại |
| device_controls / DeviceControl | Một row/device, FK catalog; active_cmd_id trỏ đúng command của device; counter/floor/ledger/manual_override_until |
| command_dispatches / CommandDispatch | Một row/accepted command; process/connection admission, phase và marker/payload/digest phải đủ cùng nhau |
| command_evidence / CommandEvidence | evidence_id duy nhất; unique cmd_id/kind và gateway/device/ledger/source_revision; nội dung gốc và metadata forwarding |
| command_reconciliations / CommandReconciliation | Một row/command; query ID, process/connection, deadline, next-query và outcome |
| command_diagnostics / CommandDiagnostic | ID, reason, timestamp, liên kết và SHA-256; không dump raw proof vào diagnostic |
| led_alert_observations / LedAlertObservation | Một row/LED; ledger/revision/sync/report_sequence, state/reasons, thời hạn và process |

Partial unique index `uq_commands_unresolved_device` chỉ cho tối đa một PENDING/UNKNOWN mỗi device. Readiness đối chiếu tập đó với active_cmd_id; thiếu hoặc lệch control trả DATA_INTEGRITY_ERROR. Các counter dùng miền int64 tới 9223372036854775807; hết miền là lỗi dữ liệu, không wrap về 0.

Command/evidence/identity/control/override tồn tại qua restart, không có job xóa/TTL identity. RAM giữ semaphore 8, process_id, mốc monotonic theo command gần nhất mỗi device, query floor và readiness của connection. Queue execution mất sau restart; DB dispatch marker quyết định recovery.

## API và request identity

| HTTP | Quyền | Đầu vào/kết quả |
| --- | --- | --- |
| POST /api/v1/commands | HOME_USER/ADMIN | Đúng client_request_id, device_id, requested_state; 202 PENDING, 200 kết quả cũ không REJECTED, 409 conflict/rejection |
| GET /api/v1/commands/{cmd_id} | Owner hoặc Admin | 200 DTO; non-owner và ID không tồn tại cùng 404 COMMAND_NOT_FOUND |
| GET /api/v1/command-logs | Chỉ Admin | Filter/time/limit/offset; 200 items,total,limit,offset |

Router xét quota, auth/quyền, rồi query/body. POST không nhận query; detail không nhận query/body. UUID nhận dạng có dấu gạch nối, hex hoa/thường rồi chuyển lowercase; device ID giữ nguyên Unicode/case và không trim. Body không chấp nhận user_id/source/role do client gửi. FAN và LED nhận ON/OFF; SERVO nhận OPEN/CLOSED, map sang sáu intent trong `schemas.INTENTS`.

Ví dụ request giả với `Authorization: Bearer <SESSION_TOKEN>`:

```json
{"client_request_id":"11111111-1111-4111-8111-111111111111","device_id":"fan-01","requested_state":"ON"}
```

Identity UI là `(user_id, "UI_DEVICE_CONTROL", client_request_id)`, không phụ thuộc session. Canonical content JSON gồm device_id/requested_state, sort key và separator cố định; so toàn nội dung, không chỉ hash.

- Cùng ID và nội dung: trả command hiện có, không tạo sequence, gia hạn khóa hoặc enqueue lại. REJECTED vẫn trả 409 và cùng cmd_id kể cả Gateway đã sẵn sàng trở lại.
- Cùng ID khác nội dung: REQUEST_ID_CONFLICT 409, cmd_id=null.
- Request mới đúng schema nhưng bị policy/connection/active slot chặn: lưu REJECTED và identity, trả 409 có cmd_id; accepted_at/sequence/override null.
- Auth/schema/device không tồn tại hoặc hết capacity trước commit: không giữ identity mới. Nếu mất response quanh commit, client retry cùng ID/nội dung để xác định kết quả.

`CommandProblem` dùng Problem Details với cmd_id nullable. Voice có envelope riêng `kind=COMMAND` cho command REJECTED; không dùng hình dạng lỗi POST commands cho mọi producer. Lỗi chung gồm 400 INVALID_JSON, 401, 403, 404 DEVICE_NOT_FOUND, 422 VALIDATION_ERROR, 429 và 503 setup/config/storage/capacity.

## Admission và transaction

`commit` hoàn tất recovery trước, lấy Gateway authority rồi mới mở `write_transaction` với mutation guard. Callback có thể retry; nó trả lại reservation của lần thử cũ trước khi làm lại. Sau DB commit, common publish changes; service ghi mốc timing, nhả authority rồi chuyển reservation sang queue Gateway. `finally` trả mọi credit còn do caller giữ.

Trong `admit`:

1. Kiểm schema/catalog/control; tìm device, map target-intent và xác nhận source được hỗ trợ.
2. Kiểm connection ONLINE/current, version 2/3, control sync applied, clock TRUSTED, ledger đã bound. V3 cần alarm receipt ban đầu; source khác UI_BUTTON cần v3.
3. LED bị chặn khi alarm SECURITY desired ACTIVE hoặc overlay ACTIVE; overlay UNKNOWN/stale trả GATEWAY_UNAVAILABLE. Auto còn kiểm manual lock.
4. Nếu active command hiệu dụng UNKNOWN, reason là DEVICE_RESULT_UNRESOLVED; còn PENDING là DEVICE_BUSY. Điều kiện này có thể ghi đè reason connection trước đó.
5. Nếu được nhận, giữ semaphore credit không blocking (tối đa 8); hết credit trả 503 COMMAND_CAPACITY_UNAVAILABLE, không tạo rejection row.
6. Tạo command. Accepted command có sequence tăng, dispatch_deadline_at=accepted_at+5 giây, active slot, lock và dispatch NEVER_STARTED cùng transaction. Rejection trước acceptance không đổi sequence/lock.

Lệnh trùng target với confirmed state, hoặc confirmed UNKNOWN, vẫn có thể được nhận nếu các gate khác đạt. Backend không tự biến thao tác ON/OFF thành toggle. Login/role được kiểm lại ở callback tạo lệnh; lệnh đã được nhận trước khi session bị thu hồi không bị hủy tại dispatch.

```mermaid
sequenceDiagram
    participant UI as UI hoặc producer
    participant C as CommandService
    participant DB as Database
    participant W as Singleton writer
    participant G as Gateway
    UI->>C: create hoặc commit/admit
    C->>DB: Authority rồi guard#59; reauth/identity/policy
    C->>DB: Command + active slot + lock + NEVER_STARTED
    C->>DB: COMMIT
    C->>C: Publish changes, enqueue reservation
    C-->>UI: 202 PENDING hoặc kết quả đã lưu
    W->>W: Giữ writer lock
    W->>C: start_dispatch trong data worker
    C->>DB: Recheck, ghi MAY_HAVE_SENT + payload + deadline ACK
    C->>DB: COMMIT marker
    C-->>W: Payload
    W->>W: can_initiate kiểm lại phiên/deadline/clock/LED
    W->>G: command.execute
    W->>C: transport_result(sent)
    C->>DB: Ghi sent_at hoặc UNKNOWN
    G->>C: Evidence gốc qua current business gate
    C->>DB: Validate, lưu proof, settle, clear slot, observation nếu đủ mới
    C->>DB: COMMIT
    C-->>G: command.receipt
```

Side effect network nằm sau commit, nhưng DB và enqueue/socket không nguyên tử với nhau. Crash trong khoảng đó được xử lý bảo thủ bởi recovery, không cam kết execution exactly-once.

## State machine, dispatch và deadline

```mermaid
stateDiagram-v2
    [*] --> REJECTED: Bị từ chối trước acceptance, version 1
    [*] --> PENDING: Accepted, version 1
    PENDING --> REJECTED: Chưa marker và không dispatch được, version 3
    PENDING --> UNKNOWN: Có marker, timeout hoặc transport bất định, version 2
    PENDING --> SUCCEEDED: Evidence APPLIED, version 3
    PENDING --> FAILED: Evidence FAILED, version 3
    PENDING --> REJECTED: Evidence NEVER_FORWARDED, version 3
    UNKNOWN --> SUCCEEDED: Evidence gốc APPLIED
    UNKNOWN --> FAILED: Evidence gốc FAILED
    UNKNOWN --> REJECTED: Evidence gốc NEVER_FORWARDED
    UNKNOWN --> UNKNOWN: Query NOT_SEEN, UNRESOLVED hoặc timeout
```

`start_dispatch` chỉ xử lý PENDING/NEVER_STARTED của đúng process và connection đã nhận lệnh. Nó kiểm lại gate và deadline; TEMP_RULE/RECOMMENDER còn gọi `automation.allowed` để kiểm mode, dữ liệu và manual lock hiện tại. Không đủ điều kiện khi chưa marker thì REJECTED/COMMAND_NOT_DISPATCHED, clear slot nhưng giữ khóa đã tạo lúc acceptance.

Marker ghi phase MAY_HAVE_SENT, payload chính xác, SHA-256, dispatch process/connection, dispatch_started_at và ack_deadline_at=dispatch_started_at+10 giây. Writer chỉ gọi socket sau khi marker commit, và `can_initiate` vẫn yêu cầu trước accepted_at+5 giây. Nếu marker đã có mà validate/send thất bại, backend giữ UNKNOWN/TRANSPORT_UNCERTAIN ngay cả khi sent_at còn null.

Tại ACK deadline, `schemas.project` trả UNKNOWN/ACK_TIMEOUT ngay khi GET, không đợi timer ghi DB. Timer materialize trạng thái, giữ active slot và completed_at=null. Vì vậy status_as_of giúp diễn giải snapshot; result_version là revision kết quả (1/2/3), không đổi với mọi metadata như sent_at.

`effective_now` so wall clock UTC với mốc monotonic của process; lệch tuyệt đối hơn 2 giây đặt clock_trusted=false và không tự bật lại trong process đó. `command_now` dùng thêm mốc monotonic acceptance/dispatch để clock lùi không kéo dài deadline. Khi không tin clock, admission mới bị chặn; proof lịch sử vẫn có thể giải quyết command.

## Evidence, ledger và thứ tự

Ledger là sổ bền phía Gateway giữ identity, quyền đã gửi và evidence gốc; backend lưu bound_ledger_id của từng device. `control.sync` gửi expected ledger, source_revision_floor=highest_source_revision và hạn manual hiện có. `control.applied` phải khớp sync_id/control_version, không hạ floor/lock và không thay ledger đã bind. Clock status được giữ theo phiên; sync chưa applied thử lại sau 5 giây.

Hai thứ tự riêng:

- device_sequence do backend cấp cho command accepted theo device.
- source_revision do nguồn Gateway cấp cho tác động trên device; dùng chung với LED alert transition. Forward lại ACK không cấp revision mới.

`wire.OriginalEvidence` kiểm schema/shape trước khi vào worker. MICROBIT_ACK/APPLIED có revision >0, confirmed_state đúng requested_state, error null và gateway_ack_received_at. MICROBIT_ACK/FAILED có confirmed_state null, error DEVICE_FAILURE. NEVER_FORWARDED không có revision/state/applied_at/ACK time; error thuộc COMMAND_EXPIRED, PRIORITY_BLOCKED, STORAGE_FULL, CLOCK_UNTRUSTED. Các key nullable vẫn phải có.

`accept_evidence` chuẩn hóa timestamp rồi so identity với dispatch payload: cmd/device/gateway/sequence/intent/target/original_connection_id, ledger và stored lock không thấp hơn lock lúc acceptance. Current socket xác định forwarding connection; original_connection_id có thể là phiên cũ. Bản chưa có dispatch marker không được settle.

Cùng cmd/proof canonical trả DUPLICATE; khác proof hoặc evidence_id dùng lại trả CONFLICT và diagnostic. Revision bị chặn nếu trùng evidence khác/LED revision hoặc không vượt source_floor. Không yêu cầu mọi proof phải vượt highest_source_revision: evidence cũ hợp lệ vẫn có thể kết thúc lịch sử command. Riêng cập nhật confirmed observation cần revision lớn hơn max revision của observation/LED hiện có.

APPLIED chuyển SUCCEEDED, FAILED chuyển FAILED, NEVER_FORWARDED chuyển REJECTED; result_version=3, clear active slot và đóng dispatch trong cùng transaction lưu proof. ACK đến muộn vẫn có thể kết thúc UNKNOWN. Observation dùng applied_at khi clock_quality TRUSTED và có timestamp; trường hợp còn lại dùng backend received time. Nếu mốc nguồn làm observation lùi, chọn max(previous observed_at,received_at), đánh dấu BACKEND_RECEIVED và ghi CLOCK_ANOMALY.

`command.receipt` ACCEPTED chỉ được trả sau commit. DUPLICATE không thay proof/kết quả/override gốc nhưng callback hiện vẫn có thể commit guard revision; đây không phải no-op toàn DB. Query_result có evidence được xét như proof gốc; query_id chủ yếu liên kết nhánh không có evidence. Không dùng NOT_SEEN làm bằng chứng chưa từng thực thi.

Ví dụ query không có kết quả chắc chắn, theo v3:

```json
{"type":"command.query_result","schema_version":3,"gateway_id":"gateway-01","query_id":"22222222-2222-4222-8222-222222222222","cmd_id":"33333333-3333-4333-8333-333333333333","device_id":"fan-01","device_sequence":1,"lookup_status":"UNRESOLVED","evidence":null}
```

Các UUID phải khớp phiên/query/command thực tế. Ví dụ này giữ UNKNOWN, không clear slot.

## Recovery và manual override

`CommandRuntime.recover` chạy một lần thành công mỗi process dưới authority. Với PENDING/UNKNOWN của process cũ: không marker thì REJECTED/COMMAND_NOT_DISPATCHED; có marker thì UNKNOWN và giữ slot. Nó reset query đang dở, đặt lần query mới không sớm hơn 15 giây sau recovery và không enqueue execution.

Timer `tick` kiểm command unresolved. Query outstanding có timeout 15 giây; lần query tiếp cách ít nhất 15 giây, cả mốc UTC và monotonic. Mỗi lượt tối đa 8 frame query; writer `query_started` làm mới deadline ngay trước send. Peer offline thì đợi. NOT_SEEN, UNRESOLVED, TIMEOUT không kết thúc command. Không có endpoint Admin force-unlock.

UI_BUTTON và VOICE accepted đặt `manual_override_until=max(hạn cũ, accepted_at+30 phút)`; override_version chỉ tăng nếu hạn đổi. TEMP_RULE/RECOMMENDER không gia hạn, có thể giữ hạn cũ hoặc null. SUGGESTION_CONFIRM dùng confirm_override_enabled tại lúc quyết định. Duplicate, receipt, query, success/failure và reconnect không gia hạn hay rút khóa.

Ví dụ khóa cũ tới 08:20, lệnh manual được nhận lúc 08:00 giữ tới 08:30; retry lúc 08:05 vẫn 08:30. Lệnh rejected trước acceptance không tạo khóa; lệnh accepted rồi không dispatch hoặc FAILED/UNKNOWN vẫn giữ khóa. Auto bị chặn khi effective_now < hạn, tại đúng hạn không còn bị khóa. Active PENDING/UNKNOWN vẫn chặn kể cả khóa hết; manual mới không preempt command bất định.

Gateway phải nhận/lưu control sync hoặc execute chứa khóa trước khi có thể thực thi policy tương ứng ở phía nó. Backend lưu hạn không tự chứng minh phần cứng/offline logic đã biết hạn đó.

## LED overlay và lịch sử

LED command chỉ được nhận khi overlay INACTIVE đủ mới, đúng current sync/process/connection, clock TRUSTED và liveness. `led.alert.state` phải có revision/ledger hợp lệ, reasons sorted unique từ DISCONNECT/SECURITY; ACTIVE có reason, INACTIVE/UNKNOWN không có.

Trong cùng sync, report_sequence và observed_at phải tăng nghiêm ngặt; timestamp không vượt received_at+2 giây hoặc thấp hơn sync_sent_at−2 giây. valid_until=observed_at+8 giây, tại đúng hạn trở thành UNKNOWN. Revision cùng nội dung có thể refresh với report/time mới; revision đụng command evidence bị loại. Overlay không thay confirmed ON/OFF; clear không phát lệnh khôi phục. [Alerts](../alerts/README.md) giải thích alarm desired và giới hạn phần cứng.

Command history dùng [from,to) trên created_at, mặc định 24 giờ, tối đa 7 ngày; limit 20 mặc định (1 tới 100), offset 0 tới int64, tùy chọn device_id/status. `repository.history` dùng CTE và LEFT JOIN để total/page cùng một statement kể cả trang rỗng; filter status áp UNKNOWN hiệu dụng theo deadline. Sắp created_at DESC, cmd_id DESC. Không có snapshot xuyên trang hoặc HMAC cursor như sensor history.

## Kiểm chứng và chẩn đoán

| Cơ chế | Mục đích | File/symbol và test |
| --- | --- | --- |
| Identity + guard + reservation | Không nhận lặp, rollback cả slot/lock | [service.py](service.py), `create/commit/admit`; [idempotency](../../tests/integration/test_command_idempotency.py), [admission](../../tests/integration/test_command_admission.py) |
| Marker trước send | Phân biệt chắc chưa phát với có thể đã phát | [execution.py](execution.py), `start_dispatch/stop_dispatch`; [acceptance edges](../../tests/integration/test_command_acceptance_edges.py) |
| Deadline monotonic/projection | Trả UNKNOWN đúng biên dù DB timer chậm | [schemas.py](schemas.py), `project`; [deadlines](../../tests/unit/test_command_deadlines.py) |
| Evidence/order | Settle nguyên tử, không kéo lùi confirmed state | `accept_evidence`; [evidence order](../../tests/integration/test_command_evidence_order.py), [evidence constraints](../../tests/integration/test_command_evidence_constraints.py) |
| Recovery/query | Không phát lại execution sau restart | [recovery.py](recovery.py); [recovery tests](../../tests/integration/test_command_recovery.py) |
| Manual/LED policy | Giữ khóa, ưu tiên cảnh báo riêng ON/OFF | [control.py](control.py); [override](../../tests/integration/test_command_override.py), [LED](../../tests/integration/test_command_led.py) |

Điều kiện test ở [README package](../README.md); transport test cần loopback/subprocess và peer giả. [HTTP contract chính thức 1.1.0](../../contracts/openapi.json) mô tả schema request/response hiện hành; candidate commands chỉ là lịch sử. HW approval và ma trận mở rộng vẫn chưa được xác nhận.

Khi 409, đọc code/cmd_id: DEVICE_BUSY đợi command hiện tại; DEVICE_RESULT_UNRESOLVED cần proof gốc; GATEWAY_UNAVAILABLE kiểm readiness từng gate. Khi source revision conflict, kiểm ledger và original proof trước khi nghĩ tới sửa dữ liệu. Không xóa ledger/control/UNKNOWN để thử lại: code không cung cấp thao tác đó. Recovery giữ trạng thái bất định để đối soát bằng chứng; code không bảo đảm tác động vật lý đúng một lần trong mọi sự cố.
