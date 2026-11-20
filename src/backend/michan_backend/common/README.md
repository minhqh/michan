# `common`: hạ tầng dùng chung

`common` cung cấp cấu hình, thời gian, nền tảng SQLAlchemy, transaction ghi (giao dịch DB), giới hạn request, thông báo thay đổi sau commit (xác nhận lưu giao dịch), phân trang và ánh xạ lỗi cho backend. Module không có HTTP endpoint, CLI riêng hay quy tắc điều khiển thiết bị. Điểm wiring là [`create_app`](../main.py); hướng dẫn chạy ở [README package](../README.md).

```text
common/
├── config.py          # Settings và hạn mức cố định
├── db.py              # Base, UTCDateTime, MutationGuard, transaction
├── clock.py           # Clock/SystemClock và UTC RFC3339
├── abuse_control.py   # admission HTTP trong một process
├── errors.py          # Problem và exception handlers
├── schema.py          # kiểm tương thích schema đã migrate
├── changes.py         # gom invalidation theo transaction, publish sau commit
└── listing.py         # query/filter/offset page cho suggestions và alerts
```

## Cấu hình tiến trình: `Settings`

[`config.Settings`](config.py) dùng Pydantic Settings để đọc tham số constructor, môi trường, `.env` tương đối theo working directory, rồi default; giá trị truyền trực tiếp có ưu tiên cao hơn môi trường, môi trường cao hơn `.env`. `Settings(_env_file=None, ...)` bỏ `.env` trong test, không tự vô hiệu hóa môi trường. Model `frozen=True`, bỏ qua trường cấu hình không biết (`extra="ignore"`) và ẩn input trong thông báo validation. `SecretStr` che giá trị khi biểu diễn; không phải mã hóa dữ liệu lưu trữ.

| Trường / biến môi trường | Default | Validation / tác dụng |
| --- | --- | --- |
| `database_url` / `DATABASE_URL` | Bắt buộc | Chỉ `sqlite+pysqlite` với file, không `:memory:`, host/query; hoặc `postgresql+psycopg` có host/database. |
| `gateway_id` / `GATEWAY_ID` | Bắt buộc | 1 tới 64 ký tự, không rỗng/khoảng trắng hai đầu. Validator này không đầy đủ bằng `dashboard.canonical.identifier`; provisioning/adapter còn kiểm ID riêng. |
| `cors_origins` / `CORS_ORIGINS` | Bắt buộc | JSON array origin `http/https`, không wildcard, userinfo, path (kể cả `/` cuối), query, fragment; kiểm port hợp lệ. Tuple rỗng được chấp nhận. |
| `session_ttl_seconds` | 3600 s | Chỉ integer `3600` hoặc chuỗi `"3600"`; không nhận bool/float/giá trị khác. |
| `forwarded_allow_ips` | `""` | Danh sách IP/network phân cách phẩy; từ chối `*`, mạng `/0`, mục không hợp lệ. Runner bật proxy headers khi khác rỗng. |
| `web_concurrency`, `uvicorn_workers` | 1 | Chỉ integer `1` hoặc chuỗi `"1"`. |
| `db_busy_timeout_ms` | 5000 ms | Integer dương; timeout chờ SQLite/lock PostgreSQL, không phải deadline toàn HTTP request. |
| `db_tx_max_attempts` | 3 | Integer ≥1, tính cả lần đầu; không backoff trong `write_transaction`. |
| `log_level` | `INFO` | `CRITICAL/ERROR/WARNING/INFO/DEBUG`, đúng hoa/thường. |
| `bootstrap_admin_username` | `None` | CLI dùng nếu có; policy username ở identity, không ở `Settings`. |
| `bootstrap_admin_password` | `None` | `SecretStr`; CLI dùng hoặc prompt ẩn, policy password ở identity. |
| `gateway_credential` | `None` | `SecretStr`; `Settings` không kiểm định dạng key. [`GatewayAdapter.__init__`](../gateway/adapter.py) chỉ bật credential nếu base64url canonical không padding, giải mã ≥32 byte. |
| `nlp_url` / `NLP_URL` | `None` | URL HTTP/HTTPS có hostname, không user/password hoặc fragment; path/query được phép. Không URL thì voice dùng fallback. |
| `nlp_timeout_seconds` | 2.0 s | `>0`, `<=10`; timeout tổng và HTTP client của NLP adapter. |
| `ai_credential` | `None` | `SecretStr`; nếu có gửi Authorization Bearer tới NLP, không dùng để auth frontend/Gateway. |

Các giới hạn HTTP là `ClassVar`, không phải biến môi trường có thể tùy chỉnh: cửa sổ 60 s, global/IP 300, login/IP 10, reads/user 120, writes/user 20. Ví dụ đặt `LOGIN_LIMIT_REQUESTS=999` không đổi policy; test [`test_environment_policy_and_proxy`](../../tests/unit/test_configuration.py) kiểm điều này. Nguồn sử dụng: [`.env.example`](../../.env.example), [`main.py`](../main.py), [`runner.options`](../gateway/runner.py).

Giới hạn vận hành là một instance/worker. Validator chỉ kiểm giá trị cấu hình của process hiện tại, không khóa toàn hệ thống để ngăn người vận hành mở hai server. `Settings` không tự tạo thư mục DB, migrate hoặc seed dữ liệu.

## Engine, session và mô hình dữ liệu chung

[`db.Base`](db.py) dùng metadata chung, quy ước tên constraint/index trong `NAMING`. `session_factory(engine)` trả `sessionmaker(expire_on_commit=False)`; mỗi use case mở session riêng. SQLAlchemy session ở đây là ngữ cảnh làm việc với DB, khác phiên đăng nhập `AuthSession`.

| Thành phần | Trạng thái / invariant |
| --- | --- |
| `mutation_guard` / `MutationGuard` | Singleton `guard_id=1`, `revision>=0`, `initialized_at` nullable. Migration 0001 tạo `(1,0,NULL)`; bootstrap đánh dấu khởi tạo thành công. |
| `Base.metadata` | Trong bộ nhớ; đăng ký model, không chứng minh DB đã migrate. |
| Engine / session factory | Trong bộ nhớ; connection và transaction do SQLAlchemy/driver quản lý. |
| `alembic_version` | Trong DB, do Alembic quản lý; `schema.py` yêu cầu đúng một head. |

`revision` của guard là thứ tự mutation đã commit dùng chung, không phải số event, `settings_version` hay revision nguồn thiết bị. Login, đổi role, receipt và diagnostic cũng có thể tăng revision. Dashboard lấy revision này làm `ingest_revision`/fence để đóng tập lịch sử.

### Các khác biệt SQLite/PostgreSQL được code xử lý

| Nội dung | SQLite | PostgreSQL |
| --- | --- | --- |
| Engine | `autocommit=False`, `check_same_thread=False`, timeout `db_busy_timeout_ms/1000` | Isolation `READ COMMITTED`; `connect_timeout=ceil(ms/1000)`, tối thiểu 1 s |
| Khóa ngoại | Bật `PRAGMA foreign_keys=ON` trên mỗi connection, tạm bật autocommit khi cấu hình | Driver/DB thực thi FK; đặt `lock_timeout` riêng, giữ `PGOPTIONS` như test `search_path` |
| Retry lock | Mã SQLite gốc `BUSY/LOCKED`, kể cả extended code qua `code & 0xFF` | SQLSTATE `40P01` deadlock, `40001` serialization failure, `55P03` lock unavailable |
| Thời gian | `UTCDateTime` kiểm text giây với 0 tới 6 chữ số phần lẻ trước khi parse | Driver trả datetime; repository còn bắt lỗi chuyển đổi timestamp ngoài miền Python |
| So sánh ID | Model identity/dashboard chọn collation `BINARY` | Model tương ứng chọn collation `C` |

`hide_parameters=True`, `echo=False` hạn chế lộ tham số SQL. Không có cấu hình WAL trong `create_database_engine`; không suy ra hiệu năng hay isolation mạnh hơn những gì code đặt. Chuẩn hóa timestamp cho history SQLite nằm ở [`dashboard.repository.read_history_page`](../dashboard/repository.py), không phải một tùy chọn engine toàn cục.

## Transaction ghi, guard và retry

[`write_transaction`](db.py) dùng một transaction mới cho mỗi lần thử. Câu SQL đầu tiên tăng `mutation_guard.revision`; nếu không cập nhật đúng một row thì báo `DataIntegrityError`. Việc UPDATE row dùng chung tuần tự hóa các writer tuân theo helper qua khóa DB. Đây là cơ chế khóa ghi và mẫu transaction callback, không phải một thuật toán phân tán.

```mermaid
flowchart TD
    A[write_transaction] --> B[Mở session mới và begin]
    B --> C[UPDATE mutation_guard revision + 1]
    C --> D[Callback kiểm lại session, quyền, version và dữ liệu]
    D --> E{Kết quả}
    E -->|Return bình thường| F[Commit, publish_committed rồi trả kết quả]
    E -->|without_mutation| G[Rollback toàn bộ rồi trả kết quả no-op]
    E -->|Exception| H[Rollback]
    C -->|Exception| H
    H --> I{DBAPIError lock tạm thời?}
    I -->|Có và còn lượt| B
    I -->|Có, hết lượt| J[StorageUnavailable]
    I -->|Không| K[Đưa lỗi cho caller/HTTP handler]
```

`write_transaction` giữ kết quả callback, thoát context để commit, sau đó gọi `publish_committed(session)` rồi mới trả kết quả: commit lỗi không được báo thành công. Callback bị gọi lại toàn bộ nếu lock retry; phải đọc lại session đăng nhập, role, version và các invariant trên mỗi lần gọi. Không tái sử dụng auth read session, không gửi network request trong callback vì side effect có thể lặp trong khi DB rollback.

`without_mutation(result)` ném `_NoMutation` nội bộ để rollback cả increment guard, sau đó helper trả `result`. Chỉ `return result` thông thường vẫn commit increment, dù callback chưa sửa row nghiệp vụ. Các ví dụ có thật: cùng role, PATCH cùng giá trị, bootstrap/provision lặp, duplicate telemetry và receipt stale/duplicate. Ngược lại, telemetry bị từ chối nhưng cần lưu diagnostic return bình thường để commit diagnostic; đó không phải no-op.

Ví dụ hai Admin sửa settings version 7: writer A giữ guard, đọc 7 và commit 8. Writer B lấy guard sau đó phải đọc lại, thấy `expected_version=7` đã cũ và trả 409. Hai request không được cùng tin bản đọc trước guard. Lợi ích quan sát từ code là có một nơi tuần tự hóa invariant liên module; đánh đổi là các mutation dùng chung một row khóa. Thiết kế này chưa đủ để suy ra số request/s hoặc chi phí truy vấn.

`transient_lock_error` chỉ retry các mã đã liệt kê; unique/FK violation hoặc `Problem` nghiệp vụ không được retry. Hết lượt lock chuyển thành `StorageUnavailable`; DBAPIError khác truyền lên handler. Rollback của context manager áp dụng cả khi callback hay commit thất bại.

## Đồng hồ và biểu diễn thời gian

[`Clock`](clock.py) là `Protocol` cho hai trục thời gian:

- `utcnow()` là wall clock: thời gian lịch UTC có thể bị chỉnh. Identity dùng cho TTL/thu hồi; settings dùng metadata/receipt; dashboard dùng measured/received/evaluated và freshness; Gateway lưu thời điểm observation.
- `monotonic_ns()` tăng theo thời gian chạy, không chịu việc chỉnh đồng hồ lịch. `AbuseControl` dùng nanosecond; [`GatewayState.now`](../gateway/session.py) đổi sang giây để kiểm deadline/heartbeat/rate và scheduler retry.

`UTCDateTime` yêu cầu datetime aware (có múi giờ), đổi sang UTC rồi bỏ tzinfo khi lưu trên cả hai engine; đọc gắn UTC trở lại. SQLite kiểm text không nhận date-only hay offset bị giấu trong storage. `utc_rfc3339` xuất UTC với hậu tố `Z`; không tự giả định timezone cho datetime naive.

Ví dụ `2026-11-15T07:00:00+07:00` xuất `2026-11-15T00:00:00Z`. Clock lùi không kéo lùi cửa sổ limiter, nhưng có thể làm latest thành `UNKNOWN/FUTURE_CLOCK_ANOMALY`; TTL phiên dựa trên wall clock thật sự. [`FakeClock`](../../tests/fakes/clock.py) tách hai trục để kiểm các biên này.

## Admission HTTP: exact rolling window

[`AbuseControl`](abuse_control.py) triển khai cửa sổ trượt chính xác bằng `deque` (hàng đợi hai đầu), mỗi bucket giữ timestamp của request được nhận trong `(now−60s, now]`. Không dùng fixed window, token bucket hay Redis. `threading.Lock` bảo vệ toàn bộ prune/check/commit trong một process.

| Bucket | Khóa | Giới hạn / 60 s | Phạm vi |
| --- | --- | --- | --- |
| `global` | IP kết nối | 300 | Tất cả operation HTTP đã đăng ký |
| `login` | IP | 10 | `login` |
| `reads` | `user_id` | 120 | `getCurrentUser`, `listUsers`, `readSystemSettings`, `listGateways`, `listDevices`, `readLatestSensors`, `listSensorLogs`, `getCommand`, `listCommandLogs`, `listSuggestions`, `listAlerts`, `frontendEvents` |
| `writes` | `user_id` | 20 | `logout`, `createUser`, `changeUserRole`, `patchSystemSettings`, `createCommand`, `createVoiceCommand`, `decideSuggestion` |

Các session của cùng tài khoản dùng chung bucket user. IP lấy từ `request.client.host`; sự tin cậy forwarded header do runner/proxy cấu hình. Limiter này không áp vào CLI, internal port, HTTP 404 tùy ý hay Gateway WebSocket; Gateway có budget riêng trong `gateway/`. WebSocket FE gọi `admit` lúc mở (global), sau auth (global + reads/user), và với từng frame nhận như pong/subscribe. Nó chia sẻ bucket reads với HTTP, không được tính như một kết nối miễn quota.

Thứ tự thực tế ở [`identity.router.admit_request`](../identity/router.py):

1. Lấy controller, `None` trả `ABUSE_CONTROL_UNAVAILABLE`.
2. `precheck(ip, operation)` prune và xét IP/login, chưa debit (chưa trừ ngân sách).
3. Với API cần auth, đọc Bearer và gọi `identity.authenticate`; giữ lỗi auth lại tạm thời.
4. `admit` kiểm lại toàn bộ bucket áp dụng, gồm user nếu xác thực được; copy các deque thay đổi rồi thay dictionary một lần.
5. Mới phát lỗi auth, kiểm role, rồi router parse body/query.

Vì vậy request sai quyền/validation vẫn tiêu ngân sách sau admission; auth thất bại hoặc lỗi DB xác thực vẫn tính IP. Request 429 không thêm timestamp, không tiêu một phần các bucket, không kéo dài thời gian chặn. `precheck` chỉ là kiểm sớm; `admit` kiểm lại dưới lock nên hai request cạnh tranh không cùng vượt hạn mức.

`_prune` xóa timestamp `<= now−window` và bỏ cả bucket rỗng. `_check` lấy thời gian chờ lớn nhất trong các bucket đầy, rồi làm tròn lên thành giây `Retry-After`. Ví dụ login thứ 11 ở `t=0.2s` sau 10 lần ở `t=0`: chờ `ceil(59.8)=60s`; tại đúng `t=60s`, các timestamp cũ hết cửa sổ. Không có request mới thì header đủ để biết lúc cả các ngân sách liên quan có chỗ.

Nếu thao tác clock/dictionary/commit lỗi bất ngờ, `_unavailable=True`: lần này và các lần sau trả 503 thay vì bỏ qua bảo vệ, gọi là fail-closed. `Problem` bình thường như 429 không làm controller bị đánh dấu hỏng. `snapshot()` chỉ phục vụ chẩn đoán/test, trả bản sao tuple không chứa token/credential; không có endpoint debug công khai.

Chi phí có thể đọc trực tiếp từ code: pop trái deque được amortized O(1) mỗi timestamp; mỗi lần xét vẫn quét các bucket để prune và lần admit copy dictionary/deque liên quan. Vì vậy toàn thao tác không có chi phí O(1). Bộ đếm mất khi restart; worker/instance khác có bộ đếm khác, nên không phải rate limiter phân tán. Khóa và ngưỡng admission không chặn request chưa có operation hay giới hạn kích thước body HTTP.

## Lỗi HTTP và kiểm schema

[`errors.Problem`](errors.py) chỉ nhận mã trong `CODES`; `problem_response` sinh `application/problem+json`, message cố định, không đưa giá trị đầu vào, SQL hoặc exception text ra client. `errors[]` chỉ giữ tên field và mã lỗi trong allowlist.

```json
{
  "type": "about:blank",
  "title": "Too Many Requests",
  "status": 429,
  "detail": "Request budget exceeded; retry after the indicated delay.",
  "instance": "/api/v1/auth/login",
  "code": "RATE_LIMITED",
  "request_id": "11111111-1111-4111-8111-111111111111"
}
```

Response này có `Retry-After: 60`, `Cache-Control: no-store`. Lỗi 401 có `WWW-Authenticate: Bearer`. `problem_response` hiện đặt `Cache-Control: no-store` cho mọi Problem Details; các success router tự đặt header riêng. Không phải mọi 503 đều có Retry-After.

| HTTP | Các mã / mapping chính |
| --- | --- |
| 400 / 422 | `INVALID_JSON` / `VALIDATION_ERROR` |
| 401 / 403 | `SESSION_INVALID`, `INVALID_CREDENTIALS` / `FORBIDDEN` |
| 404 / 405 | `USER_NOT_FOUND`, `NOT_FOUND` / `METHOD_NOT_ALLOWED` |
| 409 | Conflict username/role/settings; request ID, command admission, voice in-progress/interrupted, suggestion expiry/decision |
| 429 | `RATE_LIMITED`, bắt buộc retry_after integer dương |
| 503 | `ABUSE_CONTROL_UNAVAILABLE`, `SETUP_REQUIRED`, `DATA_INTEGRITY_ERROR`, `STORAGE_UNAVAILABLE`, `CONFIGURATION_ERROR` |
| 500 | `INTERNAL_ERROR`, log an toàn kèm request ID |

`install_error_handlers` ánh xạ `StorageUnavailable` và `DBAPIError` sang lỗi storage; `DataIntegrityError` sang lỗi dữ liệu; `RequestValidationError` là lớp dự phòng của framework. Parser nghiệp vụ được router gọi sau admission. `CommandProblem` chỉ bổ sung cmd_id nullable cho các conflict command cho phép; REQUEST_ID_CONFLICT có null, rejection đã lưu có ID. Voice command REJECTED dùng envelope `kind=COMMAND` với HTTP 409; lỗi voice khác dùng Problem. Không dùng chung một response shape cho mọi 409. [`problem_responses`](errors.py) tạo mô tả OpenAPI cho cùng wire format, không thực hiện validation nghiệp vụ. WebSocket denial/protocol error do [`gateway.protocol`](../gateway/protocol.py) và router Gateway định nghĩa riêng, không dùng Problem Details HTTP này.

[`schema.check_schema`](schema.py) là kiểm tương thích DB, không phải Pydantic request schema: kiểm đủ `REQUIRED_TABLES`, rồi `alembic_version` đúng `["0004_core_flows"]`. Thiếu bảng → `DataIntegrityError`; head khác → `CONFIGURATION_ERROR`. Hàm không tự kiểm mọi column/index/row hay sửa schema. Settings gọi nó trong `read_snapshot`, dashboard đi qua settings readiness; các đường đọc identity không phải lúc nào cũng kiểm toàn schema bằng helper này.

## Gom thay đổi và publish sau commit

[`changes.changed`](changes.py) lưu vào `session.info["changes"]` theo khóa `(type, resource_id)`. Gọi nhiều lần cho cùng resource trong transaction giữ bản cuối, gồm owner và resource_version. Đây là invalidation (thông báo dữ liệu cần đọc lại), không phải bản ghi đầy đủ mọi chuyển trạng thái.

`main.create_app` gắn `track_models` vào hook SQLAlchemy `after_flush`. Hook duyệt ORM object new/dirty: command phát command.updated và device.updated; control/confirmed/LED observation phát device.updated; suggestion và alert phát loại tương ứng. Những đường dùng Core SQL như settings/telemetry tự gọi `changed`; hook không bắt mọi SQL UPDATE/INSERT, cũng không theo dõi delete.

```mermaid
sequenceDiagram
    participant S as Service trong worker
    participant T as write_transaction
    participant DB as Database
    participant H as EventHub
    S->>T: Callback mutation
    T->>DB: BEGIN và tăng guard
    T->>T: Callback, flush, gom changes trong session
    alt Rollback, no-op hoặc retry
        T->>DB: ROLLBACK
        T->>T: Bỏ session và changes của lần thử
    else Commit thành công
        T->>DB: COMMIT
        T->>H: publish_committed từng resource
        H->>H: call_soon_threadsafe tới event loop
        T-->>S: Kết quả đã commit
    end
```

Mỗi lần retry mở session mới nên thông báo của transaction thất bại không đi sang lần thử sau. `without_mutation` thoát qua rollback và không publish. Chỉ publish sau khi commit xong; nếu publisher ném lỗi, helper ghi `EVENT_DELIVERY_UNAVAILABLE`, tiếp tục với resource còn lại và vẫn trả thành công. DB đã commit không thể rollback vì gửi event lỗi.

Nếu loop chưa start/đã đóng, EventHub bỏ thông báo; nếu process chết giữa commit và publish thì không có bản ghi để phát lại. Callback `_publish` chạy sau khi được xếp lịch trên loop, ngoài phạm vi bắt lỗi của transaction helper. Không có durable outbox, ACK subscriber hoặc bảo đảm delivery/order toàn DB. Frontend cần [resync HTTP](../events/README.md).

Gateway còn phát connection/LED freshness invalidation từ trạng thái trong RAM ở timer; những thông báo này không chứng minh `last_seen` đã flush xuống DB. Phân biệt chúng với thay đổi dữ liệu qua `write_transaction`.

Ví dụ callback thay command hai lần rồi flush nhiều lần: bộ gom chỉ giữ một command.updated cho cmd_id cùng device.updated. FE đọc DTO mới nhất; không được dùng số event để đếm lần thiết bị thực thi.

## Query và các kiểu phân trang

[`listing.page_query`](listing.py) dùng `dashboard.schemas.singleton_query` để từ chối query lạ/lặp và GET body. Nó chỉ nhận status thuộc danh sách feature, limit/offset là chữ số ASCII: limit 1 tới 100, mặc định 20; offset 0 tới 1.000.000, mặc định 0. Status mặc định là phần tử đầu: PENDING cho suggestions, ACTIVE cho alerts.

`listing.page` lọc đúng status, đếm total bằng một SELECT, rồi lấy trang theo `created_at DESC, khóa ID DESC`. Không có cursor/fence. Suggestion read dùng guard vì cần materialize expiry trước khi query; alert read là read session thông thường nên count/page có thể thấy hai thời điểm khác nhau trên PostgreSQL READ COMMITTED.

| Danh sách | Cơ chế và thứ tự | Bảo đảm/giới hạn |
| --- | --- | --- |
| Users | Offset, created_at/user_id tăng; count/page riêng | Limit 20 mặc định, tối đa 100; không snapshot xuyên trang |
| Suggestions/alerts | Helper listing, created_at/ID giảm | Offset tối đa 1.000.000; filter status bắt buộc có giá trị mặc định |
| Command logs | Offset, created_at/cmd_id giảm; CTE count/page trong một statement | Offset tối đa int64; status filter dùng UNKNOWN hiệu dụng theo deadline |
| Sensor logs | Keyset (tiếp sau khóa cuối), measured_at/gateway_id/event_id tăng | HMAC continuation ràng buộc user/query/catalog và revision fence; page_size tối đa 1000 |

Ví dụ `?status=ACTIVE&limit=20&offset=20` là trang alert tiếp theo theo dữ liệu hiện tại. Alert mới xen vào có thể làm row lặp/bỏ giữa hai trang; không áp bảo đảm ổn định của sensor history cho helper này.

## Dùng hạ tầng này cho feature mới

Theo các mẫu đang có, một HTTP feature cần thêm operation vào `OPERATION_GROUPS`, gọi `admit_request` trước parse, dùng role thật từ DB; mutation mở `write_transaction` và xác thực/version lại trong callback. Dùng `without_mutation` chỉ khi toàn bộ thao tác thực sự không cần ghi; network notification đặt sau khi helper trả thành công như `SettingsService.patch`. Callback có thể retry nên không phát side effect ngoài DB bên trong. Gọi `changed` trong cùng session cho đường Core SQL; dùng publisher đã cấu hình của app. Nếu producer tạo command, đi qua `CommandService.commit/admit` để giữ thứ tự Gateway authority trước DB guard và giải phóng reservation đúng khi rollback.

Model dùng `Base`, FK/constraint và `UTCDateTime`, kèm migration; thêm yêu cầu schema chỉ khi revision tương ứng tồn tại. Read mở session riêng; những dữ liệu cần nhất quán cùng thời điểm nên join một statement như settings/latest dashboard, không mặc định `READ COMMITTED` cố định toàn request. Inject `Clock` để test boundary; chọn wall/monotonic theo mục đích. Lỗi công khai thêm vào allowlist và contract cùng test; không truyền exception thô ra HTTP.

## Bản đồ cơ chế và kiểm chứng

| Cơ chế | Mục đích | File / symbol |
| --- | --- | --- |
| Cấu hình bất biến + validation | Từ chối topology/URL/origin không hỗ trợ | [`config.py`](config.py), `Settings` |
| Guard + transaction callback + retry | Giữ invariant và rollback toàn mutation | [`db.py`](db.py), `write_transaction`, `without_mutation`, `transient_lock_error` |
| Hai trục thời gian | Tách timestamp bền vững khỏi đo khoảng chạy | [`clock.py`](clock.py), `Clock`, `SystemClock` |
| Exact rolling window | Giới hạn request nguyên tử theo IP/user/operation | [`abuse_control.py`](abuse_control.py), `_evaluate`, `_prune`, `_check` |
| Problem Details và allowlist | Wire lỗi ổn định, không lộ input | [`errors.py`](errors.py), `problem_response`, `install_error_handlers` |
| Kiểm compatibility schema | Không đọc với schema thiếu/sai head | [`schema.py`](schema.py), `check_schema` |
| Gom invalidation theo resource | Tránh publish trước commit, gộp nhiều flush | [`changes.py`](changes.py), `changed`, `track_models`, `publish_committed` |
| Query/offset chung | Validation và thứ tự cho suggestion/alert | [`listing.py`](listing.py), `page_query`, `page` |

Các test core bổ sung: [`test_event_hub.py`](../../tests/unit/test_event_hub.py) kiểm queue/connection bound; [`test_core_security.py`](../../tests/integration/test_core_security.py) kiểm expiry publication và rollback quyết định/command; [`test_core_candidate.py`](../../tests/contract/test_core_candidate.py) kiểm query/DTO mới. Các test tiêu biểu khác: [`test_configuration.py`](../../tests/unit/test_configuration.py) kiểm default/validation và hai clock; [`test_abuse_control.py`](../../tests/unit/test_abuse_control.py) kiểm biên 60 s, ceil/max Retry-After, race và fail-closed; [`test_database_infrastructure.py`](../../tests/integration/test_database_infrastructure.py) kiểm guard là statement đầu, rollback/no-op, lock retry và cấu hình connection; [`test_auth_policy.py`](../../tests/contract/test_auth_policy.py) kiểm thứ tự admission và lỗi ở HTTP; [`test_dashboard_storage_and_input_validation.py`](../../tests/integration/test_dashboard_storage_and_input_validation.py) kiểm dữ liệu lưu/đầu vào hỏng.

Khi 503, phân biệt mất DB, thiếu bootstrap/catalog và DB hỏng; không đổi chúng thành tập rỗng. Khi 429 xuất hiện ở nhiều session, kiểm bucket user dùng chung trước khi nghĩ token lỗi. Khi restart, dữ liệu DB giữ nguyên nhưng limiter, connection status, queue và các cache process mất; xem [dashboard](../dashboard/README.md) và [settings](../system_settings/README.md). Các bài test hiện có không chứng minh một deployment nhiều host đã đáp ứng singleton.
