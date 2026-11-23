# MiChan — Bàn giao tích hợp Backend cho Gateway / firmware

Ngày đối chiếu: **23/11/2026**, sau squash merge PR AI (#11), nền `739c751`. Người nhận: thành viên làm Gateway Python, Serial và firmware Yolo:Bit. Backend hiện phục vụ một nhà/một Gateway, một process/một worker. Gateway nối WebSocket với backend và Serial với vi điều khiển; FE/AI không trực tiếp điều khiển Serial.

**Bằng chứng mới và các luồng chưa đạt:** [Bàn giao mô phỏng backend ↔ Gateway ↔ firmware](BACKEND_HW_SIMULATION_HANDOFF.md). Bộ mới chạy backend FastAPI thật với nguyên bản `src/hardware/gateway/service.py`, `VirtualSerialLink`, `VirtualYoloBit`, `firmware/controller.py` và `MockHAL`; không dùng `MockBackendV3`. Không được coi các test peer giả hay checkpoint trước PR AI là nghiệm thu Gateway hiện tại.

## 1. Trạng thái và phiên bản cần dùng

| Phần | Trạng thái |
| --- | --- |
| Transport, telemetry, settings, command/ACK, control sync, LED overlay, alarm v3 | **Đã kiểm thử chuỗi phần mềm với Gateway/firmware hiện có**, phạm vi và lỗi còn mở ở bàn giao mô phỏng. Chưa nghiệm thu toàn luồng hoặc GPIO/PWM/âm thanh thật. |
| Wire v1/v2/v3 | **Contract draft chờ HW/BE review và promotion**. Capability được khai báo không phải chứng cứ phần cứng đáp ứng. |
| Bằng chứng lịch sử | Checkpoint 15/11/2026 07:54 UTC: **227 SQLite PASS / 31 PostgreSQL PASS**; **không phải full suite**, không phải kết quả chạy lại sau merge. Kết quả mới ghi riêng trong bàn giao mô phỏng. |
| Demo cũ | `tools.core_demo`: HTTP/WebSocket thật nhưng Gateway/Microbit là simulator phía backend; 3 serial starts/3 ACK gốc, NLP stub. Không thay cho kiểm thử với `src/hardware`. |
| Còn chờ | Review exact contract, promotion phối hợp, triển khai WSS/singleton thật, UAT thiết bị; ma trận crash/race/clock/storage/load đầy đủ. Recommender push và model thật đã có kiểm chứng local riêng trong [bàn giao AI](BACKEND_AI_INTEGRATION.md); không thay thế checkpoint HW ở trên. |

| Subprotocol | schema_version trên wire | Khả năng hiện có |
| --- | --- | --- |
| `michan.gateway.v1` | integer token `1` | Heartbeat, telemetry, settings; không command. |
| `michan.gateway.v2` | integer token `2` | Thêm command ledger/order/control/LED; backend chỉ gửi source UI_BUTTON theo semantics manual v2. |
| **`michan.gateway.v3`** | integer token **`3`** | Giữ shapes telemetry/settings, thêm `command_source`, cho phép lock null ở nonmanual, thêm alarm desired/applied. Dùng phiên bản này cho tích hợp 004–008. |

URL vẫn `/ws/v1/gateway` cho cả ba; `v1` trong path không quyết định version message. Server chọn v3 rồi v2 rồi v1 trong các subprotocol client offer. Client muốn v3 phải offer v3 và kiểm protocol được chọn; không tự hạ xuống v1 rồi mong nhận command. Trên socket v3, **mọi application frame**, kể cả telemetry/settings/heartbeat/protocol.error, mang schema_version 3. Backend chuyển về model telemetry/settings v1 ở bên trong; không gửi lẫn 1 và 3 trên cùng socket. HTTP denial trước upgrade vẫn có `schema_version:1`.

## 2. Kết nối, credential và chạy local

Local: `ws://127.0.0.1:8000/ws/v1/gateway`. Ngoài loopback: `wss://<host>/ws/v1/gateway`. Không query string. Opening request có:

```http
Authorization: Bearer <gateway-key-delivered-privately>
Sec-WebSocket-Protocol: michan.gateway.v3
```

Khóa là `GATEWAY_CREDENTIAL` của backend, ít nhất **32 byte ngẫu nhiên**, base64url không padding, gắn `GATEWAY_ID` đã provision. Không phải human session token, không TTL 3600s. Nhận khóa riêng qua BE/người triển khai; không đưa vào argv, URL, repo, log hay mẫu phản hồi. Backend đọc khóa khi startup: rotation/revocation cần stop → xác nhận process/socket đã dừng → start. Native Gateway không cần Origin; nếu có thì phải khớp chính xác `CORS_ORIGINS`.

Từ root repo, với Python 3.14 và **DB local mới**:

```powershell
Set-Location src/backend
$python314 = 'D:\Apps\Python\Python314\python.exe'
if (-not (Test-Path .venv/Scripts/python.exe)) { & $python314 -m venv .venv }
.\.venv\Scripts\python.exe -m ensurepip --upgrade
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
New-Item -ItemType Directory -Force data | Out-Null
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

`$python314` là Python 3.14.7 trên máy bàn giao; máy khác thay path bằng Python 3.14 của mình. Launcher `py -3.14` không tìm được interpreter trong môi trường đối chiếu. Có `.venv`/dependencies đầy đủ thì bỏ bước tạo/cài lại; ensurepip bổ sung pip nếu môi trường chưa có. Chỉnh `.env` private: `DATABASE_URL=sqlite+pysqlite:///./data/michan.db`, `GATEWAY_ID=gateway-01`, `CORS_ORIGINS=["http://localhost:5173"]`, `WEB_CONCURRENCY=1`, `UVICORN_WORKERS=1`, `FORWARDED_ALLOW_IPS=`; bổ sung GATEWAY_CREDENTIAL qua kênh riêng.

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m michan_backend.cli bootstrap-admin
.\.venv\Scripts\python.exe -m michan_backend.cli provision-dashboard --file contracts/examples/dashboard-provisioning.mock.json
.\.venv\Scripts\python.exe -m michan_backend.gateway.runner --host 127.0.0.1 --port 8000
```

Manifest mẫu dùng gateway-01; migration head hiện tại `0005_recommender`. Với DB đang dùng, phối hợp BE dừng và backup trước migration. Runner không có TLS CLI flags, không reload và chỉ một worker. WSS do reverse proxy của môi trường cung cấp; `FORWARDED_ALLOW_IPS` chỉ các IP/network proxy tin cậy cụ thể, không `*`. Người triển khai phải xác nhận không còn backend/Gateway owner khác cùng nhà/DB; mở hai Gateway hợp lệ sẽ thay phiên nhau.

**Handshake:** tối đa 5s để xác thực và đọc catalog từ khi nhận đủ opening request. Sau 101, chờ `connection.ready` là **frame đầu** rồi mới gửi business; giai đoạn chuẩn bị ready có thể chờ transaction phiên cũ, không phải auth timeout được kéo dài. Phiên hợp lệ mới thay phiên cũ; auth thất bại không thay phiên đang chạy.

| Denial | code | Xử lý |
| --- | --- | --- |
| 401 | GATEWAY_AUTH_FAILED | Sửa key/config; không auth loop nhanh. |
| 403 | ORIGIN_FORBIDDEN | Sửa Origin/allowlist. |
| 408 | AUTH_TIMEOUT | Backoff rồi thử lại. |
| 426 | UNSUPPORTED_PROTOCOL | Sửa subprotocol. |
| 429 | HANDSHAKE_LIMITED | Đợi ít nhất Retry-After=10s. |
| 503 | STORAGE_UNAVAILABLE | Giữ dữ liệu, backoff ≥10s. |
| 503 | SETUP_REQUIRED / CONFIGURATION_ERROR / DATA_INTEGRITY_ERROR | Giữ dữ liệu, dừng tự thử đến khi vận hành sửa. |

Denial JSON `{schema_version:1,error:{code:...}}`, no-store; 401 thêm WWW-Authenticate, 429/503 thêm Retry-After. Handshake giới hạn một candidate đang chuẩn bị, **60/phút toàn process, 20/phút/source IP**; không dùng quota HTTP human. Runner hiện hỗ trợ typed denial; proxy/thư viện thật phải kiểm lại.

## 3. Heartbeat, reconnect và giới hạn

BE gửi `heartbeat.request` mỗi **20s** từ ready; Gateway echo gateway_id/heartbeat_id bằng `heartbeat.response`. ID challenge là 32 hex lowercase. Chỉ challenge đúng, chưa dùng, còn hạn, trên phiên hiện hành mới gia hạn liveness thêm **60s**. Tối đa 3 challenge outstanding. Tại/sau deadline không được hồi sinh phiên; OFFLINE được công bố trong tối đa **1s** tiếp theo, close **4000**. Telemetry, receipts, WebSocket pong hoặc send thành công không gia hạn heartbeat.

Reconnect theo profile draft `U(0,min(30,2^n))` giây, n bắt đầu 0; reset sau 60s ONLINE có heartbeat hợp lệ. Tôn trọng Retry-After. **4001 SESSION_SUPERSEDED: client cũ dừng auto reconnect**, tránh hai owner tranh nhau. Heartbeat phải tiếp tục trong lúc replay, ghi flash/DB, Serial hoặc chờ ACK.

| Giới hạn / close | Hành vi cần đáp ứng |
| --- | --- |
| Một JSON text object/message, không batch | UTF-8 tối đa **16384 byte** toàn message kể cả whitespace/envelope/fragment đã ghép; compression tắt. |
| JSON strict | Không field thừa, duplicate key, NaN/Infinity; schema_version phải integer token, không 3.0/3e0/boolean/string. |
| Telemetry | **10 message/s/Gateway**, gồm live/replay/retry/duplicate; reconnect không reset quota. |
| Control input | **20 message/s** riêng, dùng chung heartbeat/settings/control/evidence/query/LED/alarm receipts. |
| Queue backend | Receive 16; telemetry pending 64; settings receipt 16; command evidence 16; tổng result credits 64 dùng chung, không cộng thành 80; outbound control 8, dispatch 8, query 8. |
| Writer | Một writer, tối đa một send cùng lúc, timeout **5s**; coalesce latest settings/control/alarm. Không thể chen heartbeat giữa một send đang chạy. |
| 1000/1001, network abnormal | Reconnect theo backoff; 1006 chỉ client quan sát, không gửi làm close code. |
| 1003 / 1007 / 1008 / 1009 | Binary / JSON-UTF8 / protocol-identity / quá lớn: sửa client hoặc cách ly payload, không retry payload hỏng vô hạn. |
| 1011 / 1013 | Dịch vụ/storage hoặc backpressure/send timeout: giữ pending/evidence; retry theo code, không suy đã lưu. |

Các code lỗi ứng dụng thường gặp: `INVALID_JSON`, `INVALID_ENVELOPE`, `UNSUPPORTED_VERSION`, `UNSUPPORTED_TYPE`, `GATEWAY_MISMATCH`, `PROTOCOL_STATE`, `HEARTBEAT_INVALID`, `SETTINGS_STALE`, `SETTINGS_INVALID`, `BACKPRESSURE`. `protocol.error` không phải receipt cho event/command bất kỳ. Khi lỗi không thể gửi trước close, client vẫn phải giữ pending.

## 4. Catalog, ID, timestamp và bảng bản tin

ID Gateway 1–64 ký tự; device/sensor/event 1–128, phân biệt hoa thường/Unicode, không trim, không khoảng trắng đầu/cuối, C0/C1 hoặc surrogate. UUID command/evidence/query/sync/ledger/connection dạng canonical lowercase 8-4-4-4-12. Counter sequence/revision dùng integer, giới hạn signed int64 (9223372036854775807); floor có thể 0, sequence/version tương ứng thường ≥1. Không reset counter hoặc tự đổi ledger khi restart.

Timestamp RFC3339 có timezone, ≤6 chữ số phần giây; BE thường trả UTC `Z`. `measured_at` do nguồn đo cấp, `received_at` do BE cấp; Gateway không gửi received_at trong telemetry. Telemetry tương lai >2s bị từ chối; không sửa timestamp khi replay. Clock thực, uncertainty và khả năng chặn thực thi trễ cần HW đo/chốt.

Mapping mẫu dưới đây là **DRAFT-MOCK**, không cam kết pin/miền đo phần cứng thật:

| Catalog ID / loại | Payload / đơn vị / miền mẫu | Mapping cần HW chốt |
| --- | --- | --- |
| `dht-01` DHT11 | temperature number −20..80 `Cel`; humidity number 0..100 `%` | Serial T/H → đúng hai đại lượng. DHT `-999` luôn là lỗi, kể cả manifest cho miền chứa nó. |
| `ldr-01` LDR | light integer 0..1023 `raw` | ADC và calibration; chưa chuyển thành lux. |
| `reed-01` REED | door_open integer 0..1 `state` | Catalog giữ tên cũ; firmware hiện suy trạng thái từ cảm biến khoảng cách siêu âm. 0 đóng, 1 mở, không boolean; lỗi `door.ok=false` chưa được Gateway truyền đúng (HW-05). |
| `fan-01` FAN | ON/OFF → TURN_ON_FAN/TURN_OFF_FAN | Relay/GPIO thật. |
| `led-01` LED | ON/OFF → TURN_ON_LIGHT/TURN_OFF_LIGHT | LED arbiter SECURITY/DISCONNECT; BLINK không là requested_state. |
| `servo-01` SERVO | OPEN/CLOSED → OPEN_DOOR/CLOSE_DOOR | Góc/PWM do HW mapping; backend không nhận góc tùy ý. Cảm biến cửa từ độc lập servo. |

Mỗi frame dưới có `type,schema_version,gateway_id`, trừ protocol.error không có gateway_id. Các field được liệt kê đều bắt buộc trừ khi ghi tùy chọn; nullable vẫn phải có key.

| Hướng / type | Các field ngoài envelope | Ý nghĩa |
| --- | --- | --- |
| BE→G `connection.ready` | server_time, connection_id, capabilities | Phiên transport hiện hành; chưa đảm bảo command-ready. |
| BE→G `heartbeat.request`; G→BE `heartbeat.response` | heartbeat_id | Challenge/echo. |
| G→BE `telemetry.event` | event_id,sensor_id,measured_at,is_replay,measurements | Một sự kiện đo. measurements chỉ các key temperature/humidity/light/door_open; giá trị được phân loại theo catalog. |
| BE→G `telemetry.result` | event_id,disposition; event/issues/attempt_id/received_at/retry_after_seconds tùy disposition | §5. |
| BE→G `settings.snapshot` | config_version,settings | settings đúng hai key automation_mode/temperature_threshold. |
| G→BE `settings.applied` | config_version | Đã lưu bền settings; không ACK actuator. |
| BE→G `control.sync` | sync_id,device_id,control_version,manual_override_until nullable,source_revision_floor,expected_ledger_id nullable | Đồng bộ khóa/thứ tự/binding theo device. |
| G→BE `control.applied` | sync_id,device_id,control_version,stored_manual_override_until nullable,source_revision_floor,ledger_id,clock_status | Durable receipt; clock_status TRUSTED/UNTRUSTED. |
| BE→G `command.execute` | cmd_id,device_id,device_sequence,intent,requested_state,accepted_at,dispatch_started_at,execute_before,manual_override_until nullable,original_connection_id,command_source | Source v3: UI_BUTTON/VOICE/SUGGESTION_CONFIRM/TEMP_RULE/RECOMMENDER. |
| G→BE `command.evidence` | evidence | ACK gốc hoặc bằng chứng NEVER_FORWARDED, đầy đủ shape ở §9. |
| BE→G `command.receipt` | cmd_id,evidence_id,disposition,result_version | ACCEPTED/DUPLICATE/CONFLICT; chỉ sau xử lý bền vững. Không cho phép xóa ledger. |
| BE→G `command.query` | query_id,cmd_id,device_id,device_sequence | Chỉ đọc ledger. |
| G→BE `command.query_result` | query_id,cmd_id,device_id,device_sequence,lookup_status,evidence nullable | EVIDENCE có object gốc; UNRESOLVED/NOT_SEEN có evidence null. |
| G→BE `led.alert.state` | device_id,ledger_id,sync_id,report_sequence,source_revision,state,reasons,observed_at,clock_status | Snapshot ưu tiên LED, không ACK thực thi command. |
| BE→G `alarm.desired` | version,security,sound_requested | Trạng thái SECURITY/âm thanh mong muốn; hai boolean hiện cùng bật/tắt. |
| G→BE `alarm.applied` | version,delivery_status | SIMULATED/UNSUPPORTED/UNKNOWN; không có trạng thái hardware-verified hiện tại. |
| BE→G `protocol.error` | code; retry_after_seconds tùy chọn | Thông báo lỗi an toàn; không thay receipt. |

## 5. Telemetry: buffering, tiếp nhận và replay

Gateway tạo stable `(gateway_id,event_id)` cho **mỗi mẫu**, lưu payload/thời điểm gốc trước khi phụ thuộc mạng. ID không nhất thiết UUID; không tái sử dụng ID cho mẫu đã sửa. Backend so nội dung sensor_id, measured_at và các measurements; bỏ qua khác biệt is_replay/received_at khi dedup. `is_replay=true` cho gửi bù, giữ nguyên ID/giá trị/thời điểm gốc. Replay chỉ vào lịch sử; không cập nhật current hay kích hoạt rule/cảnh báo. Mẫu live đủ mới và mới hơn từng đại lượng mới cập nhật current.

Các đại lượng thiếu/sai có thể vẫn được **ACCEPTED**: backend lưu quality riêng, null cho lỗi; hợp lệ còn lại vẫn được lưu. `quality_summary=VALID|PARTIAL|ALL_INVALID`. Đừng retry cùng ID với giá trị “đã sửa”; đó là EVENT_ID_CONFLICT. Lỗi envelope/ID/quan hệ/timestamp thì không là số đo được chấp nhận.

| disposition | Field bổ sung | Gateway làm gì |
| --- | --- | --- |
| ACCEPTED | event, issues (có thể []) | Kiểm gateway/event ID cả ngoài và event; bỏ pending, kể cả ALL_INVALID. |
| DUPLICATE | event | Metadata của lần commit đầu; bỏ pending. Không sửa received_at/replay gốc. |
| EVENT_ID_CONFLICT / INVALID_ENVELOPE / INVALID_TIMESTAMP / UNKNOWN_ID / RELATION_MISMATCH | attempt_id,received_at,issues | Cách ly bản lỗi, dừng auto retry; xử lý nguyên nhân. |
| RATE_LIMITED / BACKPRESSURE | retry_after_seconds=10 | Giữ pending, chờ. |
| STORAGE_UNAVAILABLE | retry_after_seconds=10; attempt_id nếu có | Giữ pending vì chưa có xác nhận bền vững. |
| SETUP_REQUIRED / CONFIGURATION_ERROR / DATA_INTEGRITY_ERROR | attempt_id nếu có | Giữ pending, pause đến khi vận hành sửa. |

`event` gồm gateway_id,event_id,sensor_id,measured_at,received_at,is_replay,quality_summary. Issues chỉ path/reason, không raw giá trị. Không có correlation đúng thì không xóa pending, kể cả nhận protocol.error hoặc socket close.

Retry **cùng event cách nhau ít nhất 10s**, và không sớm hơn retry_after_seconds; mất result sau 10s mới thử lại. Reconnect không bỏ floor. Restart không biết monotonic lần gửi trước thì chờ ít nhất 10s trước resend. Profile simulator đã dùng 1000 buffered + live 1/s + replay ≤8/s, ≤32 in-flight; đây là profile test, không phải dung lượng thiết bị đã nghiệm thu. HW cần cung cấp dung lượng/thời gian buffer, cơ chế đầy bộ nhớ và cách tránh mất dữ liệu; không âm thầm drop để báo PASS.

## 6. Settings và control sync

`settings.snapshot.settings` chỉ có `automation_mode=Suggest|Auto` và `temperature_threshold` JSON number 0–50, bước chính xác 0.1. Bốn setting HTTP khác (Away, confirm override, sensor age, suggestion TTL) ở backend, không tự thêm vào wire. `config_version` của Gateway độc lập settings_version HTTP.

- Version thấp hơn durable version: bỏ. Cùng version/cùng payload: có thể applied lại. Cùng version/khác payload: giữ cũ, lỗi local, không applied.
- Version cao hơn: validate → **atomic durable commit version + payload** → settings.applied. Cho phép nhảy version; không cần nhận mọi version trung gian. Ghi thất bại không gửi receipt thành công.
- Backend gửi latest, pending retry ít nhất **5s từ lần bắt đầu gửi trước**, poll phục hồi notify mỗi 5s. Không chờ receipt cũ mới gửi version mới. Không có settings.error từ client trong protocol hiện tại.
- Chỉ receipt current session/current desired version làm SYNCED; duplicate không đổi last_ack_at; stale/future trả lỗi. Khi kết nối mới ready, xác nhận lại latest, dù Gateway đã lưu từ trước. Thiếu receipt không tự thành FAILED; send timeout 5s là lỗi transport riêng.

**Control sync** không phải settings: theo từng device, đồng bộ manual lock, source revision floor và ledger UUID. Gateway atomic giữ `max(local_revision,floor)` và `max(local_lock,incoming_lock)`; null không xóa khóa local tương lai. Phải gửi control.applied đúng sync_id/control_version mới nhất, cùng ledger đã bind, floor ≥ yêu cầu và lock ≥ yêu cầu. BE expected_ledger_id null chỉ là lần bind ban đầu; khi đã bind mà file/ledger mất hoặc UUID khác thì không tự thay để tiếp tục command. Phối hợp BE điều tra, giữ UNKNOWN.

Sync gửi khi ready, khi khóa đổi và retry mất receipt ≥5s. Clock UNTRUSTED hoặc chưa durable sync thì chưa command-ready. V3 còn cần receipt alarm ban đầu của phiên; LED cần overlay INACTIVE đủ mới. Transport vẫn có thể nhận telemetry/settings khi chưa command-ready. Không báo “đã sẵn sàng điều khiển” chỉ vì connection.ready/ONLINE.

## 7. Command, ACK gốc, deadline và restart

**Các định danh có nhiệm vụ khác nhau:** cmd_id là identity lệnh suốt đời dữ liệu; BE device_sequence tăng theo command accepted của một device; Gateway source_revision tăng bền vững theo **mọi nguồn tác động cùng device**, gồm command và chuyển ưu tiên LED. connection_id do BE cấp cho từng phiên; original_connection_id trong evidence giữ phiên đã phát lệnh, không thay bằng phiên reconnect đang chuyển ACK. Backend tự xác định quyền phiên forwarding từ socket.

Trình tự Gateway cần thực hiện:

1. Kiểm schema/catalog/binding/clock/deadline/source/priority tại gate serialize của device. Cùng cmd_id so **toàn bộ nội dung bất biến**, không chỉ hash.
2. Nếu là lệnh mới được phép: lưu bền cmd_id, payload, source_revision đã cấp, hạn khóa và dấu **MAY_SEND trước Serial**. Lưu lỗi thì không gửi Serial.
3. Recheck điều kiện ngay trước Serial, giữ thứ tự thực thi; đưa cmd_id xuyên Serial tới firmware. Serial write thành công chưa là execution ACK.
4. Firmware áp dụng GPIO/PWM rồi trả ACK liên kết đúng cmd_id; FAILED phải là kết thúc chắc chắn, không có tác động trễ sau đó. Gateway lưu **ACK gốc bền vững trước khi forward** command.evidence.
5. Backend kiểm identity/order/provenance, lưu kết quả rồi trả command.receipt. Mất receipt thì chuyển lại cùng evidence; không cấp evidence_id/revision/timestamp mới.

| Tình huống | Xử lý bắt buộc |
| --- | --- |
| Trùng cmd_id + cùng payload, có evidence | Trả lại evidence gốc; không Serial lần nữa. |
| Trùng cmd_id + MAY_SEND chưa ACK | UNRESOLVED; không thực thi lại, kể cả chưa chắc lần đầu đã gửi. |
| Cùng cmd_id khác payload | Giữ bản cũ, lỗi `COMMAND_ID_CONFLICT`, close 1008 theo draft/simulator; không tạo ACK từ chối giả để kết thúc lệnh gốc. |
| Không thể lưu refusal vĩnh viễn | Không Serial, close 1011 `LEDGER_STORAGE_UNAVAILABLE`; không bịa NEVER_FORWARDED thiếu bản ghi. |
| Storage full | Giữ dữ liệu cũ, từ chối lệnh mới trước Serial nếu lưu được refusal; không xóa ledger/dedup để nhường chỗ. |
| Backend/Gateway restart | Giữ DB/ledger/lock/source_revision/ACK; tái auth, control sync, forward proof cũ qua phiên mới; không khôi phục queue execution bất định. |

Thời hạn đã chốt ở backend:

- First dispatch phải bắt đầu **trước accepted_at+5s**. BE ghi marker trước send. Chắc chưa bắt đầu phát thì REJECTED; có khả năng đã phát thì UNKNOWN, kể cả sent_at null.
- `execute_before=dispatch_started_at+10s`. Yêu cầu Gateway/firmware không bắt đầu áp dụng tại/sau hạn. Simulator cũ phía backend dùng uncertainty 2s; Gateway hiện có mặc định 0.5s (giới hạn tối đa 2s) và kiểm trước ghi Serial. Serial chưa mang deadline tới firmware: backlog có thể thực thi muộn, xem HW-06. Chưa nghiệm thu bảo đảm no-late execution.
- ACK timeout chuyển UNKNOWN trong tối đa 1s tiếp theo. ACK hợp lệ đến muộn vẫn có thể kết thúc command; không dùng timeout làm bằng chứng chưa thực thi.
- Đối soát UNKNOWN qua command.query cách nhau **≥15s**, một query outstanding/command, query timeout **15s**. Query **chỉ đọc ledger**, không Serial. NOT_SEEN/UNRESOLVED không giải phóng thiết bị.

**UNKNOWN chỉ được giải quyết bằng:** ACK gốc MICROBIT_ACK/APPLIED → SUCCEEDED; ACK gốc FAILED/DEVICE_FAILURE chắc chắn kết thúc → FAILED; hoặc bản ghi gốc NEVER_FORWARDED được lưu trước mọi khả năng gửi, ngăn mọi duplicate thực thi về sau → REJECTED. Không có bằng chứng thì tiếp tục chặn device, có thể vô thời hạn. Không có Admin-force-unlock/reset endpoint. Reconnect, hết khóa, đọc GPIO hiện tại, “Serial đã ghi”, MAY_SEND, mất ledger hoặc NOT_SEEN không đủ.

Schema `evidence` có đủ: evidence_id,cmd_id,gateway_id,device_id,device_sequence,ledger_id,original_connection_id,kind,source_revision,intent,requested_state,outcome,confirmed_state,error_code,applied_at,gateway_ack_received_at,clock_quality,durably_stored_at,stored_manual_override_until. Key nullable vẫn phải gửi.

| kind / outcome | Ràng buộc |
| --- | --- |
| MICROBIT_ACK / APPLIED | source_revision >0; confirmed_state đúng requested_state; error_code null; gateway_ack_received_at có thời gian. |
| MICROBIT_ACK / FAILED | source_revision >0; confirmed_state null; error_code DEVICE_FAILURE; gateway_ack_received_at có thời gian. |
| NEVER_FORWARDED / NEVER_FORWARDED | source_revision/confirmed_state/applied_at/gateway_ack_received_at null; error_code COMMAND_EXPIRED/PRIORITY_BLOCKED/STORAGE_FULL/CLOCK_UNTRUSTED. |

`clock_quality=TRUSTED|UNTRUSTED|ABSENT`; applied_at có thể null nếu nguồn không cung cấp. Backend không bịa giờ áp dụng: Device.last_updated_source cho biết SOURCE_APPLIED hoặc BACKEND_RECEIVED. ACK cũ có thể kết thúc lịch sử command nhưng chỉ cập nhật confirmed_state nếu source_revision đủ mới; không cấp revision mới cho replay. Payload APPLIED sai target là conflict, không biến thành FAILED. Receipt CONFLICT giữ bằng chứng đầu, cần điều tra.

**Sai lệch hiện tại HW-01:** ACK firmware không có thời điểm thực thi, nhưng Gateway `_handle_ack` đặt cả `applied_at` và `gateway_ack_received_at` bằng giờ nhận ACK. Backend không có thông tin trên wire để phân biệt giá trị này với thời gian thực do nguồn cung cấp. Cần Gateway gửi `applied_at=null` khi nguồn không có; backend đã hỗ trợ thành công với ACK như vậy, gắn `BACKEND_RECEIVED` cho observation và loại khỏi lịch sử học AI. Không sửa timestamp trong adapter test hoặc coi thời gian Gateway hiện gửi là đã được xác minh.

## 8. Manual override, LED và alarm

Manual UI/VOICE accepted đặt khóa đúng device đến `max(hạn cũ,accepted_at+30 phút)`; khóa giữ khi FAILED/UNKNOWN/REJECTED sau acceptance, không gia hạn bởi retry/ACK/query. Suggestion confirm phụ thuộc setting backend tại lúc quyết định. DB giữ nguồn RECOMMENDER và approval_mode=CONFIRMED cho AI được xác nhận; wire v3 gửi SUGGESTION_CONFIRM để Gateway áp ưu tiên Manual, kể cả khi command vừa đặt khóa. TEMP_RULE/RECOMMENDER tự động không gia hạn khóa, wire vẫn giữ nguồn tự động và lock có thể null hoặc giữ hạn cũ. Gateway lưu hạn trước ACK thành công, tái đồng bộ khi reconnect; trước khi nhận/lưu thì backend không thể khẳng định Auto offline đã bị chặn. Shape v3 và AUTO_SOURCES không đổi; đối chiếu nguồn gốc AI qua cmd_id trong backend, không suy từ source của ledger Gateway.

Nguồn Auto phải kiểm khóa trước áp dụng. Manual không hủy PENDING/UNKNOWN hiện có và không bỏ ưu tiên cảnh báo. Offline Auto theo yêu cầu sản phẩm chỉ bật quạt nếu Auto, nhiệt độ vượt ngưỡng cuối đã lưu, quạt OFF, không lock; Suggest không tự bật. **Nguồn offline/button thực, thứ tự và báo cáo trạng thái của chúng chưa được nghiệm thu**; enum HW_BUTTON/OFFLINE_RULE trong HTTP không có nghĩa đã có public ingress đầy đủ cho HW tự gửi. Không tự chế command.evidence cho lệnh BE không biết; cần chốt extension nếu dùng nguồn này.

**LED overlay** do Gateway arbiter tổng hợp `SECURITY` và `DISCONNECT`, độc lập confirmed ON/OFF. `led.alert.state`:

- ACTIVE: reasons sorted unique, không rỗng, gồm DISCONNECT và/hoặc SECURITY. INACTIVE/UNKNOWN: reasons `[]`.
- Chuyển state/reasons cấp source_revision bền vững chung với command; refresh cùng trạng thái giữ revision. Không dùng cùng revision cho ACK và transition.
- Sau control.applied, chụp snapshot **sau sync** với sync_id hiện tại; report_sequence bắt đầu 1 và cùng observed_at tăng nghiêm ngặt trong sync. Refresh ≤5s, gửi ngay khi transition.
- Profile tuổi 10s trừ uncertainty 2s: BE tính `valid_until=observed_at+8s`, yêu cầu now < valid_until; observed_at ≤ received_at+2s và ≥ sync_sent_at−2s. Mất liveness, restart BE, clock không tin cậy, source UNKNOWN hoặc stale → overlay UNKNOWN.
- LED command chỉ qua khi INACTIVE đủ mới; ACTIVE → PRIORITY_BLOCKED, UNKNOWN → GATEWAY_UNAVAILABLE. Kiểm lại trước marker/send và tại Gateway trước Serial. Cảnh báo vẫn được ưu tiên dù có manual lock.
- Clear SECURITY không clear DISCONNECT. Clear không restore ON/OFF/lệnh cũ; confirmed_state cũ chỉ là lịch sử. ACTIVE không là bằng chứng LED vật lý đang nháy.

Alarm v3: BE duy trì desired/version, gửi lại latest tối đa mỗi **1s** qua writer chung. Gateway lưu version/payload bền; version trùng khác payload không ghi đè. Receipt đúng current version/phiên mới mở readiness ban đầu; receipt cũ không đủ. Hardware đã có đường `alarm.desired` → overlay `sound`/`SECURITY` → `FirmwareController._apply_buzzer` → `MockHAL.set_buzzer` (và driver Yolo:Bit). Bộ mô phỏng quan sát được buzzer bật/tắt và LED ưu tiên. Gateway vẫn trả **SIMULATED**, HTTP **hardware_verified=false**. Âm thanh vật lý và ACK xác nhận đường vật lý chưa được kiểm chứng; muốn báo hardware success cần review contract mới, không tự thêm delivery_status.

SECURITY được BE bật bởi mẫu cửa mở live mới, đủ tuổi và Away; clear bởi mẫu đóng mới hoặc Away off. SENSOR_FAULT từ đại lượng lỗi live mới; GATEWAY_OFFLINE từ liveness. Bật Away không tự quét lại mẫu cửa cũ. Ingestion cho phép timestamp tương lai ≤2s là FRESH, nhưng automation/alert chỉ kích khi `0 <= now-measured_at <= max_sensor_age_seconds`; mẫu đi trước clock dù trong dung sai không kích rule/alert trong lần xử lý đó. Đây là hành vi code hiện tại cần lưu ý khi chốt clock.

## 9. Ví dụ phiên v3 hoàn chỉnh

Các UUID/timestamp/credential đều giả. Timestamps cố định chỉ để đọc/schema-check; khi thử live phải dùng thời gian thật. Mỗi JSON block dưới là **một message**, không gửi cả transcript thành batch. Ví dụ điều khiển fan; hệ thống đồng bộ riêng từng device khác tương tự. Settings/control/alarm có thể xen kẽ sau ready; chỉ frame ready bắt buộc đầu tiên.

**1 — BE→G, sau handshake v3:**

```json
{"type":"connection.ready","schema_version":3,"gateway_id":"gateway-01","server_time":"2026-11-15T08:00:00Z","connection_id":"11111111-1111-4111-8111-111111111111","capabilities":["durable-command-v1","source-order-v1","override-sync-v1","led-alert-v1"]}
```

**2 — BE→G settings, G lưu bền rồi trả:**

```json
{"type":"settings.snapshot","schema_version":3,"gateway_id":"gateway-01","config_version":1,"settings":{"automation_mode":"Suggest","temperature_threshold":32}}
```

```json
{"type":"settings.applied","schema_version":3,"gateway_id":"gateway-01","config_version":1}
```

**3 — BE→G control, G atomic bind/floor/lock rồi trả:**

```json
{"type":"control.sync","schema_version":3,"gateway_id":"gateway-01","sync_id":"22222222-2222-4222-8222-222222222222","device_id":"fan-01","control_version":1,"manual_override_until":null,"source_revision_floor":0,"expected_ledger_id":null}
```

```json
{"type":"control.applied","schema_version":3,"gateway_id":"gateway-01","sync_id":"22222222-2222-4222-8222-222222222222","device_id":"fan-01","control_version":1,"stored_manual_override_until":null,"source_revision_floor":0,"ledger_id":"33333333-3333-4333-8333-333333333333","clock_status":"TRUSTED"}
```

LED sẽ có control.sync riêng; một snapshot LED hợp lệ sau sync của led-01 ví dụ dưới đây. sync_id này phải là ID BE vừa gửi cho **led-01**, không dùng sync của fan:

```json
{"type":"led.alert.state","schema_version":3,"gateway_id":"gateway-01","device_id":"led-01","ledger_id":"33333333-3333-4333-8333-333333333333","sync_id":"aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa","report_sequence":1,"source_revision":1,"state":"INACTIVE","reasons":[],"observed_at":"2026-11-15T08:00:00.200000Z","clock_status":"TRUSTED"}
```

**4 — BE→G trạng thái alarm ban đầu, G→BE receipt:**

```json
{"type":"alarm.desired","schema_version":3,"gateway_id":"gateway-01","version":1,"security":false,"sound_requested":false}
```

```json
{"type":"alarm.applied","schema_version":3,"gateway_id":"gateway-01","version":1,"delivery_status":"SIMULATED"}
```

**5 — G→BE telemetry; BE trả sau commit:**

```json
{"type":"telemetry.event","schema_version":3,"gateway_id":"gateway-01","event_id":"mock-sample-001","sensor_id":"dht-01","measured_at":"2026-11-15T08:00:01Z","is_replay":false,"measurements":{"temperature":25.5,"humidity":60}}
```

```json
{"type":"telemetry.result","schema_version":3,"gateway_id":"gateway-01","event_id":"mock-sample-001","disposition":"ACCEPTED","event":{"gateway_id":"gateway-01","event_id":"mock-sample-001","sensor_id":"dht-01","measured_at":"2026-11-15T08:00:01Z","received_at":"2026-11-15T08:00:01.100000Z","is_replay":false,"quality_summary":"VALID"},"issues":[]}
```

**6 — Một manual command do FE gửi tới BE, BE→G:**

```json
{"type":"command.execute","schema_version":3,"gateway_id":"gateway-01","cmd_id":"44444444-4444-4444-8444-444444444444","device_id":"fan-01","device_sequence":1,"intent":"TURN_ON_FAN","requested_state":"ON","accepted_at":"2026-11-15T08:00:02Z","dispatch_started_at":"2026-11-15T08:00:02.100000Z","execute_before":"2026-11-15T08:00:12.100000Z","manual_override_until":"2026-11-15T08:30:02Z","original_connection_id":"11111111-1111-4111-8111-111111111111","command_source":"UI_BUTTON"}
```

Gateway lưu MAY_SEND/revision/lock → Serial mang cmd_id → firmware ACK sau GPIO → Gateway lưu ACK. Serial format/pin là phần HW phải thống nhất, JSON dưới là **WS evidence, không là Serial wire đã chốt**.

**7 — G→BE proof gốc, BE→G receipt:**

```json
{"type":"command.evidence","schema_version":3,"gateway_id":"gateway-01","evidence":{"evidence_id":"55555555-5555-4555-8555-555555555555","cmd_id":"44444444-4444-4444-8444-444444444444","gateway_id":"gateway-01","device_id":"fan-01","device_sequence":1,"ledger_id":"33333333-3333-4333-8333-333333333333","original_connection_id":"11111111-1111-4111-8111-111111111111","kind":"MICROBIT_ACK","source_revision":1,"intent":"TURN_ON_FAN","requested_state":"ON","outcome":"APPLIED","confirmed_state":"ON","error_code":null,"applied_at":"2026-11-15T08:00:02.400000Z","gateway_ack_received_at":"2026-11-15T08:00:02.500000Z","clock_quality":"TRUSTED","durably_stored_at":"2026-11-15T08:00:02.600000Z","stored_manual_override_until":"2026-11-15T08:30:02Z"}}
```

```json
{"type":"command.receipt","schema_version":3,"gateway_id":"gateway-01","cmd_id":"44444444-4444-4444-8444-444444444444","evidence_id":"55555555-5555-4555-8555-555555555555","disposition":"ACCEPTED","result_version":3}
```

**8 — Heartbeat vẫn chạy độc lập:**

```json
{"type":"heartbeat.request","schema_version":3,"gateway_id":"gateway-01","heartbeat_id":"0123456789abcdef0123456789abcdef"}
```

```json
{"type":"heartbeat.response","schema_version":3,"gateway_id":"gateway-01","heartbeat_id":"0123456789abcdef0123456789abcdef"}
```

**Nhánh mất ACK:** nếu frame evidence ở bước 7 không tới BE, command thành UNKNOWN. Sau reconnect connection.ready cấp connection_id mới, Gateway giữ ledger và forward **nguyên evidence cũ** qua socket mới, original_connection_id không đổi. Hoặc BE query:

```json
{"type":"command.query","schema_version":3,"gateway_id":"gateway-01","query_id":"66666666-6666-4666-8666-666666666666","cmd_id":"44444444-4444-4444-8444-444444444444","device_id":"fan-01","device_sequence":1}
```

Có ACK thì query_result EVIDENCE chứa đúng object ở bước 7. Nếu crash trước khi lưu ACK và chỉ còn MAY_SEND, trả:

```json
{"type":"command.query_result","schema_version":3,"gateway_id":"gateway-01","query_id":"66666666-6666-4666-8666-666666666666","cmd_id":"44444444-4444-4444-8444-444444444444","device_id":"fan-01","device_sequence":1,"lookup_status":"UNRESOLVED","evidence":null}
```

Trường hợp này BE vẫn UNKNOWN; tuyệt đối không gửi Serial thêm để “kiểm tra lại”. Cùng evidence đã commit thì receipt DUPLICATE, giữ kết quả/version/time cũ.

## 10. Trách nhiệm và khả năng HW cần xác nhận

| Bên | Trách nhiệm |
| --- | --- |
| Backend | Auth/RBAC, catalog, command identity/admission/lock, deadline/UNKNOWN, lọc bằng chứng/thứ tự, history/snapshot/realtime, rule/alert, settings desired. Chỉ một writer đến Gateway. |
| Gateway | WSS/key/heartbeat/reconnect; telemetry buffer; atomic settings/ledger/lock/source order; deadline và arbiter trước Serial; correlation và lưu ACK gốc; replay bằng chứng qua phiên hợp lệ; không thực thi trùng. |
| Microbit / firmware | Đọc sensor với semantics lỗi rõ ràng; nhận identity command xuyên Serial; serialize và chặn thực thi trễ; ACK sau áp dụng GPIO/PWM hoặc terminal failure xác định. Không dùng “đã nhận bytes” làm ACK success. |
| HW + BE | Chốt Serial frame/CRC/framing, mapping pin/đơn vị, clock/expiry/no-late guarantee, offline/button source, âm thanh và giới hạn lưu trữ. |

Hiện không giả định Microbit có durable command-result query qua restart. Nếu thiết bị đã áp dụng rồi Gateway chết trước khi lưu ACK, không có bằng chứng phục hồi thì phải giữ UNKNOWN. ACK firmware chỉ chứng minh tín hiệu đã được áp dụng; muốn chứng minh quạt quay/cửa chuyển động/LED nháy cần phép đo khác. Đây là giới hạn cần HW xác nhận, không được simulator che đi.

## 11. Đối chiếu simulator và nghiệm thu thật sau bàn giao

**Bộ mới dùng Gateway hiện có:** chạy `tests/integration/test_real_hardware.py` và `test_real_hardware_gaps.py` theo [hướng dẫn tái lập](BACKEND_HW_SIMULATION_HANDOFF.md). Các gap giữ kỳ vọng đúng với `xfail(strict=True)` giới hạn ở lỗi nghiệm thu đã đặt tên; chạy `--runxfail` để thấy lỗi thực. XFAIL không phải PASS. Không sửa hardware hoặc dùng Gateway đã chỉnh sửa để làm test đạt.

Các lệnh bên dưới là **demo cũ phía backend**, vẫn hữu ích kiểm backend nhưng không chứng minh tương thích với Gateway/firmware hiện tại. `src/hardware/gateway.runner --simulate` là entry point v3 riêng của hardware; không nhầm với CLI simulator v1/v2 ở `src/backend/tools`.

Chạy demo v3 độc lập trên test DB mới, từ `src/backend`:

```powershell
$env:TEST_DATABASE_KIND='sqlite'
$demoTemp = '../../tmp/hw-handoff-demo-' + [guid]::NewGuid().ToString('N')
.\.venv\Scripts\python.exe -m pytest tests/integration/test_core_demo.py -q -p no:cacheprovider --basetemp=$demoTemp
```

Fixture tự provision test-gateway, quạt OFF không lock trước runtime, NLP stub và fake Microbit; báo cáo `core-demo.json`, `microbit-*.jsonl` dưới test directory. Dùng thư mục mới vì pytest có thể dọn basetemp. Không đụng DB/ledger dev đang hoạt động.

CLI v3 trực tiếp cũng đã có, nhưng cần **server demo riêng đã provision**, Suggest mode, fan có observation OFF không manual lock; inject riêng `DEMO_USERNAME`, `DEMO_PASSWORD`, `GATEWAY_CREDENTIAL`. Ví dụ khi catalog dùng gateway-01:

```powershell
.\.venv\Scripts\python.exe -m tools.core_demo --http-url http://127.0.0.1:8000 --ws-url ws://127.0.0.1:8000/ws/v1/gateway --gateway-id gateway-01 --state-file ../../tmp/hw-core-demo/ledger.db --report-dir ../../tmp/hw-core-demo/report
```

CLI thực sự sửa telemetry/settings/commands trong môi trường được chỉ định, không seed hoặc reset lock; không mặc định rerun cùng DB là trạng thái sạch. Dùng test wrapper cho demo tái lập. `tools.gateway_simulator --protocol` hiện chỉ nhận **v1/v2**, không có `--protocol v3`; v3 dùng `tools.core_demo`/test transport. Các scenario command-smoke/command-lost-ack/command-led-priority của CLI cũ vẫn là v2.

Khi đối chiếu: đếm riêng command frames, Serial starts, firmware applies, original ACKs và evidence forwards; retry có thể tăng forwards nhưng không tăng applies. Kiểm event/status HTTP từ phía FE để khớp timeline; simulator PASS không đóng các mục dưới:

| Phép thử thật cần làm | Bằng chứng mong đợi / HW cần cung cấp |
| --- | --- |
| WSS/key/handshake | Thư viện header/subprotocol/typed denial, hostname/chain/proxy, rotation sau restart, log không secret. |
| Mất mạng một chiều/im lặng, thay phiên | Heartbeat/offline timing, backoff, 4001 dừng reconnect, pending vẫn còn. |
| Serial/sensor/clock | Framing/cmd_id/ACK correlation, mapping và đơn vị, -999/null/partial, measured_at/uncertainty ≤ profile; test timestamp tương lai. |
| Cắt nguồn khi lưu settings/control | Không applied trước durable commit; giữ version/lock/floor/ledger qua reboot; stale/duplicate/conflict đúng. |
| Cắt nguồn trước/sau MAY_SEND và trước/sau lưu ACK | Không lặp execution; proof gốc sau reboot hoặc UNKNOWN đúng; không suy từ current GPIO. |
| Deadline/Serial backlog/source ordering | Lệnh cũ không áp dụng sau lệnh/transition mới; expired không bắt đầu; FAILED không có tác động trễ. |
| Storage full/corrupt/lost ledger | Không xóa dedup; refusal bền vững hoặc fail closed; mất ledger không tự bind lại. |
| Replay + live + settings + command | Tốc độ/queue đúng, heartbeat không nghẽn, latest không lùi, buffer đầy có policy rõ. |
| Manual/Auto/offline và LED/âm thanh | Khóa giữ qua restart, ưu tiên SECURITY/DISCONNECT, clear không restore, sound hardware path/ACK còn phải chốt. |

Ghi firmware/backend version, môi trường, thời gian có timezone, bước, expected/actual, log đã bỏ secret. Các test mở rộng chưa chạy đầy đủ không được đánh dấu đã nghiệm thu chỉ vì có một smoke PASS.

## 12. Nguồn và điểm khác biệt cần chốt

Ghi nhận **lịch sử ngày 15/11/2026**: 17 JSON message mẫu hợp lệ theo schema v3; inbound frames còn được kiểm bằng parser/direction validator thực. Checkpoint đó chỉ sửa tài liệu và tái sử dụng bằng chứng cũ. Đợt 23/11 đã chạy kiểm thử mới theo bàn giao mô phỏng; không kế thừa số PASS cũ thành kết quả mới. Schema-check không thay kiểm chuỗi phiên/thời gian/storage.

- [Wire v3 JSON Schema](../specs/005-008-backend-core/contracts/gateway-wire-v3.schema.json), [wire v2 lịch sử](../specs/004-backend-device-control/contracts/gateway-wire-v2.schema.json), [wire v1 lịch sử](../specs/003-backend-gateway-connectivity/contracts/gateway-wire.schema.json). Schema kiểm shape; không tự chứng minh commit, deadline, thứ tự, durable storage hoặc hardware.
- [Review HW trước đây](GATEWAY_HW_REVIEW.md) giữ quyết định transport/telemetry/settings v1; bản này bổ sung wire cụ thể và v3. Header v2 cũ “simulator NOT IMPLEMENTED” là lịch sử thiết kế; code/simulator đã có, nhưng **HW NOT APPROVED** vẫn đúng.
- [Router/protocol](../src/backend/michan_backend/gateway/router.py), [command wire](../src/backend/michan_backend/commands/wire.py), [simulator ledger](../src/backend/tools/gateway_simulator/storage.py), [core demo](../src/backend/tools/core_demo.py), [checkpoint](../specs/005-008-backend-core/evidence/backend-checkpoint.json).

**Cần chốt:** thiết bị/firmware/thư viện thật; catalog và Serial format; storage fsync/power-loss/full policy; clock và no-late Serial guarantee; offline/button ingress; âm thanh; người phụ trách và lịch UAT. WSS/proxy/mạng/flash/GPIO/PWM thực chưa xác minh trong phiên tài liệu. Shared contract chưa promotion; đồng ý tài liệu không đồng nghĩa thử thiết bị thành công.

```text
Người phản hồi / ngày / firmware / phiên bản tài liệu: 15/11/2026
WSS/v3/heartbeat/reconnect: Đồng ý / Cần đổi / Cần giải thích — ...
Catalog/Serial/timestamp/buffer: Đồng ý / Cần đổi / Cần giải thích — ...
Durable settings/control/ledger/original ACK: Đồng ý / Cần đổi / Cần giải thích — ...
Deadline/no-late execution/UNKNOWN: Đồng ý / Cần đổi / Cần giải thích — ...
Manual/Auto/offline/LED/âm thanh: Đồng ý / Cần đổi / Cần giải thích — ...
Giới hạn thiết bị, người nhận key riêng, lịch thử thật: ...
Đã thử phần nào? Expected/actual, phiên bản, log không secret: ...
```
