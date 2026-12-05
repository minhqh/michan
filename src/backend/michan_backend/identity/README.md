# `identity`: tài khoản, phiên và phân quyền

Module phục vụ người triển khai tạo Admin đầu tiên, Admin cấp tài khoản/quản lý role, và người dùng đăng nhập để sử dụng HTTP API cùng WebSocket frontend. `HOME_USER` và `ADMIN` cùng đọc settings/dashboard; chỉ Admin quản lý user và PATCH settings. Không có đăng ký công khai, reset/đổi mật khẩu, xóa user hoặc trạng thái khóa tài khoản trong model hiện tại. Gateway dùng credential riêng ở [`gateway/adapter.py`](../gateway/adapter.py), không dùng phiên người dùng này.

## Thành phần và dữ liệu

```text
identity/
├── router.py       # admission HTTP, đọc body, auth/users endpoints
├── schemas.py      # request/response Pydantic
├── security.py     # chuẩn hóa, password hash, token/digest
├── service.py      # IdentityService, Principal, LoginResult
├── repository.py   # truy vấn/readiness/revocation trong session của caller
└── models.py       # User, AuthSession
```

| Thành phần | Vai trò |
| --- | --- |
| [`router.admit_request`](router.py) | Xét quota, gọi `authenticate`, ghi nhận quota, kiểm role; được settings/dashboard dùng chung. |
| [`schemas.LoginRequest/CreateUserRequest`](schemas.py) | Strict type, cấm trường lạ, validation username/password; response chỉ chứa user công khai. |
| [`service.IdentityService`](service.py) | Bootstrap, login/logout, quản lý user; tất cả mutation đi qua guard chung. |
| [`repository.valid_session`](repository.py) | Join session với user hiện tại theo digest, hạn và trạng thái thu hồi. |
| [`security.py`](security.py) | Hàm thuần xử lý credential, không truy cập DB/network. |

```mermaid
erDiagram
    USERS ||--o{ AUTH_SESSIONS : owns
    USERS ||--o{ SYSTEM_SETTINGS : updated_by
    USERS {
        string user_id PK
        string username
        string username_normalized UK
        string password_hash
        string role
        datetime created_at
    }
    AUTH_SESSIONS {
        string session_id PK
        string user_id FK
        string token_hash UK
        datetime created_at
        datetime expires_at
        datetime revoked_at
    }
```

[`User`](models.py) dùng UUID string làm PK (primary key: khóa chính), role có CHECK chỉ `HOME_USER/ADMIN`. `username_normalized` unique (duy nhất), collation `BINARY` trên SQLite / `C` trên PostgreSQL để so sánh không lệ thuộc locale DB. Cột normalized dài 256 vì `casefold` có thể dài hơn tên hiển thị 64 ký tự. `AuthSession` có FK (foreign key: khóa ngoại) tới user, unique digest và CHECK `expires_at > created_at`; FK dùng `RESTRICT`.

User/session lưu bền trong DB; `Principal` là ảnh chụp danh tính trong bộ nhớ của một lần xác thực, không phải quyền được đảm bảo vĩnh viễn. `_dummy_hash` chỉ ở instance service; raw access token tồn tại ở response/client, DB chỉ giữ digest. Limiter ở bộ nhớ được giải thích trong [common](../common/README.md).

## Username và password

[`display_username`](security.py) nhận chuỗi, `.strip()` khoảng trắng hai đầu, kiểm chiều dài sau trim 1 tới 64 ký tự Python và cấm Unicode category `Cc` (control) / `Cs` (surrogate). `normalize_username` gọi hàm này rồi `.casefold()` để so khớp không phân biệt hoa/thường. Không có NFC/NFKC hoặc bỏ dấu.

Ví dụ `"  MINH "` và `"minh"` cùng khóa; `"Straße"` và `"STRASSE"` cùng khóa `strasse`; `"Mình"` khác `"Minh"`; `"Ａ"` khác `"A"`. Giới hạn áp trước casefold: `ß` lặp 64 lần hợp lệ dù normalized dài 128. Tên hiển thị được giữ ở dạng đã trim, không casefold.

[`validate_password`](security.py) yêu cầu chuỗi 8 tới 128 ký tự, encode UTF-8 được; giữ nguyên khoảng trắng, Unicode và độ dài, không trim/normalize/cắt ngắn hay bắt buộc tổ hợp ký tự. Vì vậy 8 dấu cách qua policy hiện tại, và `é` khác `e` + dấu kết hợp. Đây là quy tắc đầu vào, không phải thuật toán hash.

### Password hashing và tham số thư viện

[`hash_password`](security.py) gọi `PasswordHash.recommended().hash(...)`; [`verify_password`](security.py) gọi `.verify(...)`, không gọi `verify_and_update`, nên chưa có tự rehash khi đăng nhập. [`pyproject.toml`](../../pyproject.toml) khai báo `pwdlib[argon2]`, [`requirements.lock`](../../requirements.lock) khóa pwdlib 0.3.1 và argon2-cffi 25.1.0.

Với dependency đã khóa, chuỗi gọi là `PasswordHash.recommended` → `Argon2Hasher()` → `argon2.PasswordHasher`, Argon2id, version 19, `m=65536 KiB` (64 MiB), `t=3`, `p=4`, salt ngẫu nhiên 16 byte, digest 32 byte. Các tham số này là default của dependency, không được hard-code trong source Mi-chan; đổi dependency/platform cần kiểm lại. Hash encoded chứa thuật toán/tham số/salt/digest, không phải mật khẩu có thể giải mã.

Argon2id là hàm dẫn xuất/hash mật khẩu có chi phí bộ nhớ: đầu vào password nguyên vẹn và salt do thư viện sinh, đầu ra chuỗi hash. Verify đọc tham số trong hash rồi kiểm password. Ví dụ hash hai lần cùng password có salt khác nên không dùng so sánh chuỗi hash để xác thực; phải gọi verify. Phân tích từ code: chi phí hash giúp tăng chi phí dò mật khẩu, nhưng đồng thời tốn CPU/RAM; vì vậy service thực hiện hash/verify ngoài write guard. Không có benchmark hay khẳng định thời gian xử lý cố định ở đây.

`IdentityService.__init__` tạo `_dummy_hash` từ token ngẫu nhiên. Khi username không tồn tại, login vẫn verify password với hash này một lần, rồi trả `INVALID_CREDENTIALS`. Bước này tránh bỏ hẳn việc Argon2 chỉ vì không tìm thấy username, giảm chênh lệch dễ quan sát; không đảm bảo chống mọi timing attack hoặc hai nhánh có thời gian bằng nhau. Hash không nhận diện được/`ValueError` được wrapper đổi thành `DataIntegrityError`; lỗi verify mà thư viện đã chuyển thành `False` đi theo nhánh sai credential, nên không nên khẳng định mọi hash hỏng đều trả 503.

## Bootstrap Admin

Entrypoint là [`cli.main`](../cli.py), use case [`IdentityService.bootstrap_admin`](service.py). Điều kiện: migration đã chạy, `mutation_guard` tồn tại, Gateway ID cấu hình hợp lệ. CLI dùng biến `BOOTSTRAP_ADMIN_USERNAME/PASSWORD` riêng hoặc prompt; không nhận credential trên argv.

1. Validate/normalize username và hash password trước transaction, kể cả lần bootstrap lặp.
2. `write_transaction` tăng guard và giữ khóa; `initialize` đọc `initialized_at`.
3. Nếu marker đã có: `check_bootstrap_integrity` kiểm settings/sync/Admin, miền/version/receipt và Gateway ID; dùng `without_mutation(False)`, CLI in `Already initialized.`. Không đổi password hoặc tạo thêm Admin.
4. Nếu marker chưa có nhưng có user/session/settings/sync: lỗi `DATA_INTEGRITY_ERROR`, không tự sửa trạng thái khởi tạo dở dang.
5. Nếu rỗng hợp lệ: tạo Admin UUID, settings mặc định `Suggest/32°C/false/true/30s/60s`, `settings_version=1`, sync `desired_gateway_version=1`, ACK null; đặt marker rồi commit tất cả. CLI in `Admin created.`.

Hai bootstrap đồng thời tuần tự hóa bằng guard: một tạo, một kiểm trạng thái hoàn chỉnh rồi no-op. Đây là idempotency (chạy lại không lặp tác động) có kiểm tra tính toàn vẹn, không phải lệnh khôi phục mật khẩu. Khi marker chưa initialized và dữ liệu sạch, `ensure_identity_ready` trả `SETUP_REQUIRED`; khi đã initialized mà không còn Admin, trả lỗi dữ liệu. Xem [bootstrap tests](../../tests/integration/test_bootstrap.py), nhất là `test_two_cli_processes_initialize_only_once` và `test_bootstrap_rejects_partial_or_damaged_state_without_repair`.

## Login từ HTTP đến session đã commit

```mermaid
sequenceDiagram
    participant C as Client
    participant R as identity.router.login
    participant A as AbuseControl
    participant S as IdentityService
    participant DB as Database
    C->>R: POST /api/v1/auth/login
    R->>A: precheck rồi admit IP + login
    A-->>R: Cho phép hoặc 429/503
    R->>R: read_body(LoginRequest)
    R->>S: login(username, password) trong threadpool
    S->>DB: ensure_identity_ready và user_by_username
    DB-->>S: user/hash hoặc không tìm thấy
    S->>S: Đóng read session, verify hash thật hoặc dummy
    alt Sai password hoặc không có user
        S-->>R: INVALID_CREDENTIALS
        R-->>C: 401
    else Verify thành công
        S->>DB: BEGIN, UPDATE mutation_guard
        S->>DB: Kiểm readiness, đọc lại user/username/hash/role
        alt Dữ liệu vẫn hợp lệ
            S->>S: issued UTC, expiry + 3600s, sinh token và digest
            S->>DB: INSERT auth_sessions, COMMIT
            S-->>R: LoginResult
            R-->>C: 200 token + expires_at + user, no-store
        else User/hash đổi hoặc trạng thái hỏng
            S->>DB: ROLLBACK
            S-->>R: Lỗi tương ứng
            R-->>C: 401 hoặc 503
        end
    end
```

`read_body` dùng JSON UTF-8, từ chối NaN/Infinity và syntax lỗi → 400 `INVALID_JSON`; body thiếu/trường lạ/sai policy → 422 `VALIDATION_ERROR`. Parser identity này dùng `json.loads` thường, không có duplicate-key rejection như telemetry; khóa JSON lặp theo hành vi parser giữ giá trị cuối. Mỗi router có parser và policy riêng.

Sau verify, callback `create` kiểm lại user tồn tại, normalized username và hash đúng bản vừa verify; đọc role mới nhất. Nếu role đổi trong khoảng giữa verify và guard, phiên mới dùng role mới. Nếu phiên login đã commit trước đổi role, transaction đổi role thu hồi phiên đó. Những race này được kiểm trong [`test_identity_races.py`](../../tests/integration/test_identity_races.py). TTL được lấy tại thời điểm `issued` trong callback sau khi giữ guard, không tại lúc nhận HTTP request.

Nhánh lỗi đáng chú ý: quota hết có thể trả 429 trước body/sai credential; chưa bootstrap 503 `SETUP_REQUIRED`; mất Admin/marker lỗi 503 `DATA_INTEGRITY_ERROR`; DB lỗi hoặc lock retry hết 503 `STORAGE_UNAVAILABLE`. Callback/commit lỗi rollback session mới, không trả token thành công.

### Token phiên, TTL và thu hồi

[`new_token`](security.py) dùng `secrets.token_urlsafe(32)`: 32 byte ngẫu nhiên mã hóa URL-safe, thông thường 43 ký tự. [`token_digest`](security.py) lấy SHA-256 trên UTF-8 và lưu hex 64 ký tự ở `auth_sessions.token_hash`, unique. SHA-256 ở đây phục vụ lookup token entropy cao, không được dùng để hash password.

Đây là opaque session token (chuỗi bí mật client không cần giải mã), không phải JWT (JSON Web Token chứa claims được ký). Không có claims/role/expiry nhúng trong token, không có refresh token. Server tra DB để xác thực và thu hồi; response login là nơi duy nhất serialize raw token. Dữ liệu ví dụ luôn là giả/placeholder.

`authenticate` tính digest rồi `valid_session` join user với điều kiện `revoked_at IS NULL` và `expires_at > now`. Tại đúng `expires_at`, phiên không hợp lệ. Nó kiểm role thuộc enum rồi trả `Principal`; role không lấy từ client. `/me` trả user từ principal này, không mở write transaction. Không có sliding expiration (gia hạn khi hoạt động), restart không đặt lại TTL, và code chưa có job dọn session hết hạn.

`logout` lại kiểm phiên trong guarded transaction và đặt `revoked_at` cho session hiện tại. Thành công 204 không body; phiên khác cùng user vẫn dùng được. Token thiếu/sai/hết hạn/đã thu hồi → 401, gồm logout lần hai; logout không trả thành công idempotent với token đã vô hiệu. Header Bearer được parse trước, token chứa whitespace bị từ chối; policy quota chung ở [common](../common/README.md).

## Phiên đăng nhập và kết nối realtime

Sau khi transaction logout commit, `IdentityService.logout` gọi `events.revoke(digest)`. [EventHub](../events/README.md) chuyển callback sang event loop, đánh dấu subscriber có cùng digest để router đóng với code 1008. Các session khác của cùng user vẫn còn hiệu lực. Identity không trực tiếp gửi frame hoặc đóng socket.

`change_role` thu hồi toàn bộ session của target trong DB nhưng không gọi `EventHub.revoke`. Router events phát hiện qua lần xác thực định kỳ mỗi 5 giây, trước khi gửi từng event và khi đổi subscription. Socket đóng khi router phát hiện phiên đã bị thu hồi. Role luôn được đọc lại từ DB; command event chỉ gửi owner hoặc Admin hiện hành.

Token hợp lệ tại admission chưa bảo đảm còn hợp lệ sau một lời gọi ngoài: [voice](../voice/README.md) xác thực lại sau NLP. Command đã được chấp nhận trước logout/đổi role vẫn tiếp tục vòng đời; thu hồi phiên không hủy execution đã nhận.

## Quản lý user và race condition

`create_user`: router kiểm Admin rồi validate body; service validate role, hash password ngoài khóa, sau đó lấy guard và `_require_admin_session` để đọc lại phiên/quyền tại thời điểm ghi. Check username trước INSERT; unique constraint là lớp bảo vệ thêm, `is_username_conflict` ánh xạ đúng constraint sang 409 `USERNAME_CONFLICT`. Nếu Admin bị hạ quyền/thu hồi lúc đang hash, lần đọc lại chặn mutation.

`list_users`: chỉ Admin, default `limit=20`, `offset=0`, nhận limit 1 tới 100, offset ≥0 theo chữ số ASCII; service xác thực lại nhưng không giữ write guard. Sắp `created_at`, rồi `user_id` tăng dần; trả `items,total,limit,offset`, offset ngoài tổng trả mảng rỗng. Đây là offset pagination, không có continuation/fence cố định giữa các trang; không áp bảo đảm của lịch sử dashboard cho danh sách user.

`change_role`: router xác thực Admin trước parse UUID/body; trong guard service lại kiểm actor, tìm target, rồi:

- Không thấy target → 404 `USER_NOT_FOUND`.
- Role giữ nguyên → no-op 200, rollback increment guard, không thu hồi session.
- Hạ Admin khi `admin_count<=1` → 409 `LAST_ADMIN_CONFLICT`, rollback.
- Thay đổi thật → lưu role và đặt `revoked_at` cho mọi session của target còn `revoked_at IS NULL` (kể cả row đã hết TTL), commit nguyên tử.

Admin có thể tự hạ nếu còn Admin khác: request trả user mới 200, token đang gọi cũng bị thu hồi nên request kế tiếp 401. Hai Admin đồng thời hạ vai trò không được làm mất hết Admin: người vào guard sau phải kiểm session/role/count lại; có thể 409 hoặc 401 nếu phiên actor vừa bị thu hồi. Đây là quy tắc nghiệp vụ dựa trên transaction chung, không phải chỉ đếm trước ở router. Xem [`test_two_admin_demotion_race_preserves_one_admin`](../../tests/integration/test_identity_races.py), [`test_failed_role_write_rolls_back_role_revocations_and_guard`](../../tests/integration/test_user_roles.py).

## Giao diện HTTP, CLI và ví dụ

Tất cả HTTP thành công ở đây dùng `Cache-Control: no-store`. Ngoài lỗi riêng trong bảng, mỗi endpoint có thể 429, 500, 503; lỗi dùng [Problem Details](../common/README.md). Contract tích hợp hiện hành: [OpenAPI chính thức 1.1.0](../../contracts/openapi.json), PUBLISHED / 20 operations, và [API guide/session policy](../../contracts/frontend-api-guide.md). Review/nghiệm thu FE vẫn pending.

| Method | Path | Quyền | Tác dụng / lỗi chính |
| --- | --- | --- | --- |
| POST | `/api/v1/auth/login` | Chưa cần phiên | 200 tạo phiên; 400 JSON, 401 credential, 422 input |
| GET | `/api/v1/auth/me` | Phiên hợp lệ | 200 current user; 401 session |
| POST | `/api/v1/auth/logout` | Phiên hợp lệ | 204 thu hồi phiên; 401 session |
| GET | `/api/v1/users` | Admin | 200 danh sách; 401/403, 422 query |
| POST | `/api/v1/users` | Admin | 201 tạo user; 400/401/403/422, 409 username |
| PATCH | `/api/v1/users/{user_id}/role` | Admin | 200 đổi/no-op; 400/401/403/422, 404 user, 409 Admin cuối |

CLI `bootstrap-admin` là thao tác deployer, không mang Bearer session. `authenticate`, `Principal`, `_require_admin_session` là giao diện/helper nội bộ; không có callback Gateway trong identity. Callback logout tới events chỉ chạy sau commit.

Ví dụ login giả, `POST /api/v1/auth/login` với `Content-Type: application/json`:

```json
{"username":"  Minh Demo ","password":"Demo-only-123!"}
```

Response minh họa (token placeholder, không dùng để đăng nhập):

```json
{
  "access_token": "<OPAQUE_SESSION_TOKEN_PLACEHOLDER_43_CHARS_OR_MORE>",
  "token_type": "bearer",
  "expires_at": "2026-11-15T04:00:00Z",
  "user": {
    "user_id": "11111111-1111-4111-8111-111111111111",
    "username": "Minh Demo",
    "role": "ADMIN",
    "created_at": "2026-11-15T02:00:00Z"
  }
}
```

Token trong ví dụ là placeholder, không phải credential thật. Các request kế tiếp gửi `Authorization: Bearer <SESSION_TOKEN>`. Tạo user bằng body `{"username":"Lan Demo","password":"Demo-only-456!","role":"HOME_USER"}`; đổi role bằng `{"role":"ADMIN"}`. Không gửi role vào login hoặc `/me`; body model login sẽ từ chối trường lạ. GET users ví dụ `/api/v1/users?limit=20&offset=0`; timezone response luôn UTC `Z`.

## Bản đồ cơ chế và kiểm chứng

| Loại cơ chế | Mục đích | Triển khai |
| --- | --- | --- |
| Quy tắc trim + Unicode casefold | Khóa username nhất quán | [`security.py`](security.py): `display_username`, `normalize_username` |
| Argon2id | Hash/verify password có salt | [`security.py`](security.py): `_password_hash`, `hash_password`, `verify_password` |
| Sinh token ngẫu nhiên + SHA-256 digest | Phiên có thể thu hồi, không lưu raw token | [`security.py`](security.py): `new_token`, `token_digest`; [`repository.py`](repository.py): `valid_session` |
| Dummy hash | Username không có vẫn qua verify | [`service.py`](service.py): `__init__`, `login` |
| Guard và kiểm lại quyền | Chặn race sau auth/Argon2 | [`service.py`](service.py): `create_user`, `change_role`, `logout`; [common](../common/README.md) |
| Bootstrap idempotent, bảo vệ Admin cuối | Duy trì cấu hình/quyền quản trị | [`repository.py`](repository.py): `check_bootstrap_integrity`, `admin_count` |

Test tiêu biểu: [`test_identity_security.py`](../../tests/unit/test_identity_security.py) xác minh Argon2id/Unicode/token; [`test_auth_sessions.py`](../../tests/integration/test_auth_sessions.py) kiểm biên TTL, logout riêng, restart, hash ngoài guard và recheck hash; [`test_identity_races.py`](../../tests/integration/test_identity_races.py) kiểm tạo trùng/role race; [`test_bootstrap.py`](../../tests/integration/test_bootstrap.py) kiểm rollback, CLI và khởi tạo lặp; [`test_auth_api.py`](../../tests/contract/test_auth_api.py), [`test_users_api.py`](../../tests/contract/test_users_api.py), [`test_auth_policy.py`](../../tests/contract/test_auth_policy.py) kiểm wire/quyền/admission. Lệnh chạy theo nhóm ở [README package](../README.md). [`test_core_security.py`](../../tests/integration/test_core_security.py) kiểm logout/owner filter và xác thực lại sau NLP; cơ chế kiểm định kỳ khi đổi role nằm ở [`events.router.events`](../events/router.py).

Chẩn đoán: 401 ngay sau đổi role là hành vi thu hồi đúng; 409 tên dù khác hoa/thường cần xem normalized key; 503 bootstrap không nên xử lý bằng chạy lặp để reset; 429 login dùng chung IP, không phải khóa từng username. Không log password/hash/token/Authorization khi điều tra; dùng request ID và state test riêng.

Model hiện không có disabled/locked flag. Phiên hợp lệ phải tồn tại, chưa hết hạn, chưa thu hồi và có role hợp lệ.
