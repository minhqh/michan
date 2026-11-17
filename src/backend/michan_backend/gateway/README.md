# Gateway: transport và quyền kết nối

Gateway kết nối backend qua WebSocket để gửi telemetry (số đo cảm biến), nhận cấu hình và trao đổi command/evidence. Module quản lý transport (lớp truyền tải), quyền của phiên hiện hành và lịch chạy công việc; nghiệp vụ lưu dữ liệu nằm ở dashboard, settings, commands, automation và alerts. [README package](../README.md) có trình tự cài/chạy.

## Thành phần và trạng thái

```text
gateway/
├── adapter.py      # GatewayAdapter: nối service, callback và timer
├── protocol.py     # parse JSON, version/direction, encode và lỗi
├── session.py      # GatewayState: authority, liveness, rate và last_seen
├── scheduler.py    # Mailbox, Worker, JobScheduler, SocketWriter, SettingsSchedule
├── router.py       # handshake và Connection reader/writer
└── runner.py       # entrypoint Uvicorn một worker
```

| Cơ chế | Mục đích | File/symbol |
| --- | --- | --- |
| Credential riêng và readiness DB | Chỉ nhận đúng Gateway đã provision | [adapter.py](adapter.py), `valid_key`, `authenticate` |
| Quyền theo object context | Chặn callback/socket cũ ghi cho phiên mới | [session.py](session.py), `business`, `current_connection`, `replace` |
| Deadline monotonic | Không dùng chỉnh giờ UTC để gia hạn liveness | [session.py](session.py), `heartbeat`, `_expire` |
| Queue hữu hạn và credit kết quả | Giới hạn công việc nhận và response chưa gửi | [scheduler.py](scheduler.py), `Mailbox`, `JobScheduler` |
| Một socket writer | Tuần tự hóa mọi send, kể cả dispatch | [scheduler.py](scheduler.py), `SocketWriter`; [router.py](router.py), `Connection.writer` |
| Poll latest và hint | Khôi phục đồng bộ settings khi hint mất | [adapter.py](adapter.py), `_tick`; `SettingsSchedule` |

Module không có bảng riêng. DB giữ catalog/last_seen ở dashboard, desired/receipt ở settings, ledger/control/evidence ở commands và alarm ở alerts. RAM giữ current context, epoch/generation, heartbeat challenges, queues, subscriber publisher, lịch retry và command readiness từng phiên. Restart đưa connection về UNKNOWN; không phục hồi quyền socket từ last_seen hoặc ACK cũ.

## Handshake và phiên bản wire

Endpoint luôn là `/ws/v1/gateway`, kể cả khi thương lượng v2/v3. Peer gửi đúng một header `Authorization: Bearer <GATEWAY_CREDENTIAL>`, không có query string; key phải bằng key startup qua `hmac.compare_digest`. Đây không phải token người dùng. Origin có thể vắng với Gateway native; nếu gửi thì phải thuộc CORS_ORIGINS. FE events có yêu cầu Origin khác, xem [events](../events/README.md).

Router chọn version cao nhất trong các subprotocol được peer chào: v3, v2, rồi v1. Không có version được hỗ trợ thì HTTP 426 trước upgrade. Mỗi frame phải có schema_version là JSON integer token đúng version đã chọn; 2.0, string hoặc boolean không được chấp nhận. Settings/telemetry được adapter chuyển về schema nội bộ 1, command input dùng validator nền 2; frame gửi ra được writer đặt lại version của socket.

| Subprotocol | Chức năng | Điều kiện điều khiển |
| --- | --- | --- |
| `michan.gateway.v1` | Telemetry, heartbeat, settings | Không command |
| `michan.gateway.v2` | Thêm control sync, command execute/query/evidence/receipt và LED overlay | UI_BUTTON; proof command phải có stored_manual_override_until |
| `michan.gateway.v3` | Thêm command_source, cho phép lock null của nonmanual, alarm desired/applied | Voice, rule, confirmation; cần alarm receipt ban đầu của phiên |

V2/v3 ready có wire connection_id UUID và bốn capability: durable-command-v1, source-order-v1, override-sync-v1, led-alert-v1. Đây là công bố giao thức backend, không phép đo khả năng phần cứng. Cả ba vẫn là draft: [v1](../../contracts/drafts/gateway/gateway-wire.schema.json), [v2](../../contracts/drafts/commands/gateway-wire-v2.schema.json), [v3](../../contracts/drafts/core/gateway-wire-v3.schema.json).

Handshake chỉ có một candidate, giới hạn 20/IP/60 giây và 60/toàn process/60 giây. Candidate hoặc retiring connection đang tồn tại cũng chặn lượt mới. Deadline auth 5 giây tính cả chờ read worker và readiness DB; timeout không hủy được SQL đồng bộ, nên candidate slot chỉ được trả sau khi read đã xử lý xong.

Lỗi trước upgrade dùng JSON `{schema_version:1,error:{code}}`, no-store; 401 có WWW-Authenticate, 429/503 có Retry-After:10. Mã chính: GATEWAY_AUTH_FAILED (401), ORIGIN_FORBIDDEN (403), UNSUPPORTED_PROTOCOL (426), AUTH_TIMEOUT (408), HANDSHAKE_LIMITED (429), setup/config/integrity/storage (503). Server không hỗ trợ WebSocket HTTP denial extension thì đóng 1008.

## Vòng đời kết nối

```mermaid
sequenceDiagram
    participant G as Gateway peer
    participant R as router và Connection
    participant W as Read/data worker
    participant S as GatewayState
    participant DB as Database
    G->>R: Upgrade, Bearer, subprotocol, Origin nếu có
    R->>R: Handshake quota, credential, version và Origin
    R->>W: authenticate với deadline 5 giây
    W->>DB: Dashboard/settings/schema readiness
    W-->>R: Ready về dữ liệu
    R-->>G: Accept WebSocket
    R->>W: ready job
    W->>S: authority, replace context sang PREPARING
    W->>DB: Guard, reset settings receipt, COMMIT hoặc no-op
    S->>S: ONLINE, deadline +60s, heartbeat +20s
    W-->>R: Context hiện hành
    R-->>G: connection.ready là frame đầu
    opt v2 hoặc v3
        R->>W: control_sync trong transaction
        R-->>G: control.sync từng device
    end
    R-->>G: settings.snapshot; v3 thêm alarm.desired theo timer
    G-->>R: applied theo từng loại
    loop Trong phiên hiện hành
        R-->>G: heartbeat.request
        G-->>R: heartbeat.response đúng challenge
        S->>S: Gia hạn deadline và cập nhật observation
    end
    alt Có phiên mới hợp lệ
        S->>S: Thay context dưới authority
        R-->>G: Đóng phiên cũ 4001 SESSION_SUPERSEDED
    else Disconnect hoặc hết deadline
        S->>S: OFFLINE, lưu pending last_seen
    end
```

Settings/control/alarm có thể xen kẽ sau ready, tùy lịch queue; không giả định chúng có thứ tự cố định. `connection.ready` chỉ mở transport. Command cần thêm control.applied đúng sync, ledger binding, clock TRUSTED, liveness; v3 cần alarm_version khác 0. LED còn cần overlay INACTIVE đủ mới. Settings SYNCED không phải command-ready.

`GatewayState.epoch` đổi mỗi process; generation tăng mỗi replace. Context nội bộ chứa epoch:generation, nhưng kiểm quyền bằng identity của object (`is`), không chỉ chuỗi ID. `Connection.wire_id` UUID dùng liên kết dispatch/evidence và khác context này.

Worker vào `business(context)` phải thấy context hiện hành, ONLINE và chưa hết hạn. Khóa `authority` giữ tới khi nghiệp vụ/commit xong; operation đã được nhận có thể hoàn tất trước replacement. Frame còn trong queue từ phiên cũ bị từ chối khi tới worker. Lock order là authority trước mutation guard. Event loop chỉ dùng mutex ngắn của state; không giữ mutex khi chờ SQL. Candidate lỗi sau khi bắt đầu replace không làm sống lại phiên cũ.

## Heartbeat và last_seen

Challenge phát mỗi 20 giây bằng token_hex(16), tối đa ba challenge đang giữ. Chỉ response đúng challenge chưa dùng, đúng phiên và đến trước hạn mới gia hạn liveness thêm 60 giây. Tại đúng deadline, phiên đã hết hạn. Telemetry đều đặn không thay heartbeat.

Timer adapter kiểm khoảng 0,1 giây; công việc thực tế còn phụ thuộc event loop/worker. ONLINE được công bố sau readiness; disconnect/timeout đưa OFFLINE; process mới UNKNOWN. `observed_at` là mốc UTC của observation trong process. `high_water` giữ max timestamp và pending sequence để flush last_seen không lùi; dashboard có thể trả high_water chưa commit. Flush lỗi lùi lịch thử 5 giây; crash trước flush có thể mất mốc RAM cuối.

Code gọi `state.observe` sau telemetry ACCEPTED/DUPLICATE/EVENT_ID_CONFLICT và settings accepted/duplicate/stale. Heartbeat và close/timeout cũng tạo observation. Các handler command/control/LED/alarm hiện không gọi observe. Không dùng last_seen để đếm ACK hoặc coi mọi frame hợp lệ đều gia hạn kết nối.

## Các loại message và ranh giới nghiệp vụ

| Chiều | Message | Xử lý |
| --- | --- | --- |
| BE → Gateway | connection.ready, heartbeat.request, protocol.error | Vòng đời transport |
| Gateway → BE | heartbeat.response | Kiểm challenge trên loop; không SQL |
| Gateway → BE | telemetry.event | Parse, giữ received_at tại reader, rate/queue, business gate, automation + dashboard transaction |
| BE → Gateway | telemetry.result | ACCEPTED sau commit, DUPLICATE theo dữ liệu gốc; không là command ACK |
| BE → Gateway / ngược lại | settings.snapshot / settings.applied | Latest desired; receipt đúng phiên/version mới ghi SYNCED |
| BE → Gateway / ngược lại | control.sync / control.applied | Bind ledger, source floor, manual lock và clock; không xác nhận ON/OFF |
| BE → Gateway | command.execute, command.query, command.receipt | Dispatch một lần, query chỉ đọc, receipt xác nhận backend đã xử lý evidence |
| Gateway → BE | command.evidence, command.query_result | [Commands](../commands/README.md) kiểm bằng chứng gốc và settle |
| Gateway → BE | led.alert.state | Overlay ACTIVE/INACTIVE/UNKNOWN riêng với confirmed ON/OFF |
| BE → Gateway / ngược lại | alarm.desired / alarm.applied | V3, desired và delivery riêng; [alerts](../alerts/README.md) |

Telemetry giữ received_at trước khi chờ queue/DB. `submit_prepared` giữ credit trước khi tạo attempt; retry DB giữ attempt/time đó. Ingress runtime gọi automation để sensor/rule/alert/command cùng transaction. Bản tin replay/duplicate không tạo command mới. Settings dùng hint sau commit và poll khoảng 5 giây; cùng version chưa ACK gửi lại cách ít nhất 5 giây từ send-start. Snapshot version mới có thể gửi sớm hơn.

Command dispatch giữ writer trước khi commit marker MAY_HAVE_SENT, rồi kiểm lại điều kiện ngay trước socket send. Send hoàn tất chỉ ghi sent_at. Evidence thiết bị mới được dùng cho kết quả. Query, control sync, settings snapshot và alarm desired có thể gửi lại; execution bất định không được dựng lại từ DB để gửi lại.

Ví dụ v3, mỗi block là một message giả; khi thử live phải dùng timestamp hiện tại và ID trong catalog:

```json
{"type":"telemetry.event","schema_version":3,"gateway_id":"gateway-01","event_id":"sample-demo-001","sensor_id":"dht-01","measured_at":"2026-11-15T08:00:00Z","is_replay":false,"measurements":{"temperature":33.5,"humidity":60}}
```

```json
{"type":"heartbeat.response","schema_version":3,"gateway_id":"gateway-01","heartbeat_id":"0123456789abcdef0123456789abcdef"}
```

Heartbeat ID phải sao chép từ challenge thực tế; chuỗi ví dụ không tự tạo được quyền gia hạn. Tham khảo [protocol draft](README.md) và [ví dụ frame](../../contracts/drafts/gateway/examples.json).

## Queue, backpressure và ưu tiên

Backpressure là giới hạn nhận/gửi khi phía xử lý hoặc peer không theo kịp. Các ngưỡng dưới nằm trong code, không cấu hình qua .env:

| Tài nguyên | Giới hạn |
| --- | --- |
| Frame UTF-8 | 16.384 byte; không binary; JSON duplicate key bị từ chối |
| Telemetry rolling window | 10 frame được nhận/1 giây, gồm replay/duplicate |
| Control inbound rolling window | 20 frame/1 giây; dùng chung các loại ngoài telemetry |
| Mailbox | Telemetry 64, receipt 16, evidence 16; tổng credit công việc + kết quả chưa trả tối đa 64 |
| Control response queue của connection | 8 |
| Command execution reservation | Semaphore 8 dùng chung producer; khác mailbox credit |
| Outbound query | 8; một query outstanding cho mỗi command |
| Socket send/close | Timeout 5 giây, một writer chung |
| Uvicorn | ws_max_queue=16, ws_max_size=16384, compression và protocol ping tắt |

Hai worker đều một thread: data worker tuần tự mutation, read worker phục vụ auth và latest settings. Ready job ưu tiên trước mailbox; receipt/evidence luân phiên, tối đa bốn control job trước một telemetry nếu telemetry đang chờ. Auth ưu tiên trước settings read. Callback SQL bị cancel vẫn phải xử lý xong trước khi trả worker slot.

Writer xét close, control frame, command dispatch trước; sau đó settings/sync có lượt khi không có result hoặc đã gửi 10 result liên tiếp, rồi result và cuối cùng query. Credit kết quả chỉ trả khi writer gửi hoặc bỏ kết quả; không chỉ tính độ dài input queue. Settings hint và sync cùng loại/device được gộp để không tích lũy mọi bản trung gian.

Telemetry vượt rate trả RATE_LIMITED với retry_after_seconds=10; queue đầy hoặc control quá rate đóng 1013 BACKPRESSURE. Protocol sai đóng 1008; JSON lỗi 1007, frame quá lớn 1009, binary 1003. Liveness timeout đóng 4000, superseded 4001; shutdown 1001. Trong khi PREPARING chưa gửi ready, frame nghiệp vụ sớm bị PROTOCOL_STATE. Socket đã hỏng có thể khiến protocol.error không gửi được.

## Reconnect, shutdown và chẩn đoán

Reconnect xác thực lại, tạo context/wire ID mới, reset settings ACK, đồng bộ control và alarm hiện hành. Evidence gốc có thể đi qua socket mới với original_connection_id cũ; quyền forwarding lấy từ socket mới. Mất ledger không tự được bind lại khi DeviceControl đã bound ledger khác. Không dùng reconnect để bỏ UNKNOWN/manual lock.

Shutdown yêu cầu đóng current/retiring, đợi connection writer xong, bỏ queue chưa chạy và drain worker đang chạy trước khi dispose engine. Synchronous transaction đã bắt đầu không bị rollback chỉ vì coroutine bị cancel. Kết quả đã commit nhưng chưa gửi có thể mất trên wire; Gateway cần replay telemetry/evidence đúng identity. Flush last_seen cuối là nỗ lực có thể thất bại.

| Dấu hiệu | Kiểm tra |
| --- | --- |
| HTTP chạy nhưng Gateway 401 | Credential startup canonical/đủ entropy, header đúng và không dùng human token |
| Auth 503 | Head 0004, bootstrap, catalog/control đầy đủ và Gateway ID |
| ONLINE nhưng command bị từ chối | Version, control.applied/clock/ledger, alarm receipt v3, LED overlay |
| Telemetry vẫn đến nhưng OFFLINE | Heartbeat đúng challenge/deadline; telemetry không gia hạn |
| Settings PENDING kéo dài | Desired/ACK, receipt current version, lỗi worker/storage; không PATCH lặp để tăng version |
| 4001 | Peer đã bị thay thế; dừng kết nối cũ thay vì liên tục tranh quyền |
| 1013 | Frame rate, queue và tốc độ đọc socket; giữ identity của dữ liệu cần gửi lại |

Test tiêu biểu: [handshake/authentication](../../tests/integration/test_gateway_authentication.py), [session races](../../tests/integration/test_gateway_session_races.py), [atomicity](../../tests/integration/test_gateway_atomicity.py), [settings transport](../../tests/integration/test_gateway_settings_transport.py), [backpressure](../../tests/integration/test_gateway_backpressure.py), [shutdown](../../tests/integration/test_gateway_shutdown.py), [scheduler](../../tests/unit/test_gateway_scheduler.py), [core v3 transport](../../tests/integration/test_core_transport.py). Lệnh và điều kiện SQLite/PostgreSQL/socket ở [README package](../README.md). Các test này dùng peer giả; contract approval, WSS/proxy thật, Serial/clock/power-loss và firmware vẫn cần nghiệm thu riêng.
