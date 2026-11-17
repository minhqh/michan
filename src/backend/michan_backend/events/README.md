# Events: thông báo realtime cho frontend

WebSocket `/api/v1/events` gửi invalidation, tức thông báo resource đã đổi và frontend cần đọc lại HTTP snapshot. Module không gửi toàn bộ dữ liệu nghiệp vụ, không lưu event trong DB và không phải event sourcing. [README package](../README.md) mô tả wiring; [Gateway WebSocket](../gateway/README.md) dùng endpoint/credential/protocol khác.

## Cấu trúc và trạng thái

```text
events/
├── hub.py       # TYPES, Subscriber, EventHub và chuyển callback sang loop
└── router.py    # Origin, auth frame, subscription, reauth, heartbeat, cleanup
```

`main.create_app` tạo EventHub, gắn vào session factory và identity; lifespan gọi start/close. [common/changes.py](../common/changes.py) publish DB changes sau commit. Gateway timer cũng publish connection/LED freshness từ RAM.

Hub giữ epoch UUID, sequence, set subscriber và pending_auth. Subscriber giữ user_id, token digest, type whitelist, queue tối đa 64 và cờ closed/overflow; không giữ raw token lâu dài. Tất cả mất sau restart; không có migration hoặc bảng event. AuthSession trong identity vẫn bền và có thể dùng lại nếu chưa hết hạn/thu hồi.

## Kết nối, auth và subscription

Client phải có Origin khớp CORS_ORIGINS, không có query parameters. Khác Gateway native, Origin vắng cũng bị từ chối. Không truyền token trên URL hoặc dùng GATEWAY_CREDENTIAL.

Sau accept, gửi text frame authenticate trong 5 giây. Router chỉ nhận object đúng hai key type/access_token, tính SHA-256 digest, xóa object hello rồi tra AuthSession/User trong threadpool. HOME_USER/ADMIN được mở socket. JSON parser FE là json.loads thông thường, không dùng parser duplicate-key nghiêm ngặt của Gateway.

Chuỗi message ví dụ, từng block là một frame riêng:

Client → BE:

```json
{"type":"authenticate","access_token":"<SESSION_TOKEN>"}
```

BE → client sau auth, mặc định subscribe tất cả bảy loại:

```json
{"type":"ready","resync_required":true,"event_types":["alert.updated","command.updated","device.updated","gateway.connection_changed","sensor.updated","settings.updated","suggestion.updated"]}
```

Client có thể đổi toàn bộ tập subscription (các loại event muốn nhận):

```json
{"type":"subscribe","event_types":["sensor.updated","command.updated"]}
```

BE trả:

```json
{"type":"subscribed","resync_required":true}
```

event_types phải là list không quá bảy phần tử, từng tên thuộc whitelist. List rỗng hợp lệ; tên lặp được gộp thành set. Không có response chứa lịch sử đã bỏ lỡ khi subscribe.

## Envelope, quyền và snapshot tương ứng

Ví dụ event do backend phát:

```json
{"event_id":"11111111-1111-4111-8111-111111111111:42","type":"sensor.updated","occurred_at":"2026-11-15T08:00:00+00:00","resource_id":"dht-01","resource_version":123,"data":{"refresh":true}}
```

event_id là epoch:sequence trong process, không phải mutation_guard revision hoặc resume cursor. Sequence có thể nhảy đối với một subscriber vì filter/quyền, và reset với epoch mới khi restart. occurred_at là UTC lúc hub dựng envelope, không phải giờ thiết bị thực thi hay timestamp DB commit.

resource_version tùy nguồn: sensor dùng ingest_revision, command dùng result_version, suggestion/alert dùng version riêng, settings PATCH dùng settings_version. Nó có thể null cho receipt/reset/connection/LED changes; không có thứ tự version chung giữa module. Metadata command có thể đổi mà result_version không đổi. data chỉ có refresh=true, không chứa raw_text hoặc token.

| Type | HTTP cần đọc lại | Quyền/nội dung |
| --- | --- | --- |
| sensor.updated | /api/v1/sensors/latest | Current/error đổi; không báo mọi history insert hoặc tự báo lúc STALE do thời gian |
| gateway.connection_changed | /api/v1/gateways | Status RAM đổi; không bảo đảm last_seen đã flush |
| device.updated | /api/v1/devices | Command/control/observation/LED; resource_id đôi khi là Gateway ID để báo refresh cả nhóm |
| command.updated | /api/v1/commands/{cmd_id} | Chỉ owner hoặc Admin; system command owner=null chỉ Admin |
| settings.updated | /api/v1/system-settings | PATCH hoặc receipt/reset |
| suggestion.updated | /api/v1/suggestions | Đọc status đang theo dõi; mặc định PENDING sẽ không chứa row đã terminal |
| alert.updated | /api/v1/alerts | Có thể là alert ID hoặc Gateway ID khi alarm receipt đổi; refresh cả list/alarm_output |

Hub xếp envelope cùng owner vào queue subscriber phù hợp type. Router xác thực lại DB trước mỗi event rồi mới lọc command owner/Admin; filtering quyền không xảy ra tại publish. Event của owner khác có thể chiếm queue rồi bị bỏ khi lấy ra, nên queue overflow không đồng nghĩa client đã nhận 64 event được phép xem.

## Mutation tới frontend

```mermaid
sequenceDiagram
    participant S as Service trong DB worker
    participant DB as Database
    participant CH as common.changes
    participant H as EventHub trên event loop
    participant R as events.router
    participant FE as Frontend
    S->>DB: Guard và mutation
    S->>CH: changed hoặc after_flush track_models
    S->>DB: COMMIT
    S->>CH: publish_committed
    CH->>H: publish, call_soon_threadsafe
    H->>H: Tạo envelope và enqueue
    H-->>R: Queue item và owner
    R->>DB: valid_session và role hiện hành
    R->>R: Kiểm subscription và quyền owner/Admin
    R-->>FE: Event refresh=true
    FE->>S: HTTP GET snapshot có auth
    S-->>FE: Dữ liệu hiện hành
```

Việc gộp cùng (type,resource_id) thực hiện trong changes của transaction trước publish; hub không gộp các transaction với nhau. Rollback/retry/no-op không publish thay đổi của lần thử thất bại. Publish lỗi sau commit không đảo DB; helper log EVENT_DELIVERY_UNAVAILABLE. Không có durable outbox, subscriber ACK, retry delivery, replay log hoặc endpoint resume. Queue giữ thứ tự callback mà loop nhận được; không hứa mọi thread publish theo đúng thứ tự commit DB. Chi tiết ở [common](../common/README.md).

## Reauth, heartbeat và giới hạn

`authorize` tra session chưa revoked, expires_at > now và role hiện tại. Router kiểm lúc auth đầu, định kỳ khoảng 5 giây, trước mỗi event và khi subscribe. Logout commit rồi identity gọi hub.revoke(digest), đánh dấu đúng subscriber để đóng; role change thu hồi mọi session của target trong DB, được router phát hiện qua các điểm reauth, không có callback đóng tức thì riêng.

| Giới hạn | Hành vi |
| --- | --- |
| Auth pending + subscriber toàn process | Tối đa 32; từ chối sớm code 1013 |
| Socket/user | Tối đa 2; subscribe vượt giới hạn rơi vào nhánh đóng 1008 |
| Queue/subscriber | 64; đầy đặt overflow, router đóng 1013 RESYNC_REQUIRED |
| Frame nhận | Tối đa 16.384 byte UTF-8, dạng text/object |
| Ping/pong | BE gửi ping mỗi 20 giây, đợi pong tối đa 10 giây |
| Send event/ping | wait_for 5 giây; ready/subscribed hiện gửi trực tiếp, không có wait_for riêng |
| Vòng kiểm cờ | asyncio.wait timeout 0,25 giây; không phải deadline tuyệt đối khi DB/loop bận |

BE → FE:

```json
{"type":"ping"}
```

FE → BE:

```json
{"type":"pong"}
```

Pong không chứa challenge ID như Gateway. Frame không thuộc authenticate/subscribe/pong đúng giai đoạn bị từ chối. Mở socket debit global/IP; auth xong debit global và reads/user lần nữa; mỗi frame nhận sau auth, kể cả pong, cũng debit frontendEvents trong nhóm reads. Quota 300/IP/60 giây, 120 reads/user/60 giây dùng chung HTTP. Khi bị limiter chặn trong vòng socket, router đóng theo nhánh Problem, không trả HTTP 429/Retry-After trên socket đã upgrade.

Close chính: 1008 cho auth/protocol/quota/session/heartbeat; 1013 khi quá tải/resync; 1011 SERVICE_UNAVAILABLE khi lỗi backend chưa được xử lý ở nhánh khác. Auth lỗi trước upgrade cũng có thể hiện thành lỗi handshake ở client. `finally` remove subscriber và cancel/await task receive/queue; hub.close đánh dấu overflow và xóa subscriber khi app shutdown.

## Reconnect và vận hành frontend

Frontend giữ token hợp lệ rồi mở socket mới, authenticate lại. Sau ready hoặc subscribed:

1. Đăng ký handler và đánh dấu các nhóm đang hiển thị cần resync.
2. GET HTTP snapshot tương ứng với quyền của user.
3. Nếu event đến trong lúc GET, đánh dấu dirty và tải lại nhóm đó sau GET.
4. Gộp nhiều invalidation, chia sẻ quota với các tab; HTTP 429 phải đợi Retry-After.

Không dùng event_id để yêu cầu replay hoặc resource_version để bỏ qua mọi DTO có cùng version. Sau mất socket/overflow, không giả định snapshot còn mới. HOME_USER không gọi command-logs để thay thế resync vì endpoint đó chỉ Admin.

| Cơ chế | Mục đích | File/symbol |
| --- | --- | --- |
| call_soon_threadsafe | Đưa publish từ SQL worker sang loop | [hub.py](hub.py), `publish/revoke` |
| Bounded queue | Đóng client cần resync thay vì tăng RAM vô hạn | `Subscriber`, `EventHub._publish` |
| DB reauth và owner filter | Thu hồi phiên/quyền và tránh lộ command | [router.py](router.py), `authorize/events` |
| HTTP resync | Khôi phục dữ liệu khi mất event | ready/subscribed resync_required, các HTTP API |

[Test hub](../../tests/unit/test_event_hub.py) kiểm queue64/per-user bound; [core security](../../tests/integration/test_core_security.py) kiểm Origin/query token, auth/subscription, owner/Admin, logout và expiry event; [core flows](../../tests/integration/test_core_flows.py) kiểm settings invalidation/cleanup. Điều kiện/lệnh ở [README package](../README.md). Mô hình nhiều worker cần cơ chế phối hợp khác; hub RAM hiện tại không hỗ trợ pub/sub phân tán.
