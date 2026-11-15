# Identity: tài khoản, phiên và phân quyền

Module hỗ trợ bootstrap Admin đầu tiên, đăng nhập bằng username/password, đọc danh tính hiện tại, logout và quản trị tài khoản. Có hai role `HOME_USER` và `ADMIN`; các API quản trị tài khoản yêu cầu Admin. Contract HTTP hiện tại ở [`openapi.json`](../../contracts/openapi.json) vẫn là draft, chờ FE review.

## Thành phần

| File | Trách nhiệm |
| --- | --- |
| [`router.py`](router.py) | Admission, xác thực, kiểm role và chuyển HTTP sang service. |
| [`schemas.py`](schemas.py) | Strict input, response công khai, UTC timestamp và secret serialization. |
| [`security.py`](security.py) | Username policy, Argon2 password hashing, token và digest. |
| [`service.py`](service.py) | Bootstrap, authentication và các mutation dưới guard chung. |
| [`repository.py`](repository.py) | Truy vấn user/session và thao tác ghi trong transaction của caller. |
| [`models.py`](models.py) | `User` và `AuthSession` trên schema `0001_identity_settings`. |

## Bootstrap và credential

Sau khi chạy migration, deployer dùng `python -m michan_backend.cli bootstrap-admin`. CLI lấy `BOOTSTRAP_ADMIN_USERNAME` và `BOOTSTRAP_ADMIN_PASSWORD` từ cấu hình riêng hoặc hỏi qua prompt; password được nhập ẩn. CLI không nhận password qua argv và từ chối đọc nếu terminal phải chuyển sang nhập có echo.

Bootstrap tạo Admin, singleton settings mặc định và Gateway sync state trong cùng transaction. Các giá trị mặc định gồm mode `Suggest`, ngưỡng nhiệt 32.0, `away_mode=False`, `confirm_override_enabled=True`, tuổi sensor tối đa 30 giây và TTL suggestion 60 giây. Settings được tạo để hoàn chỉnh dữ liệu khởi tạo; checkpoint này chưa cung cấp settings HTTP.

Lần bootstrap tiếp theo kiểm tính toàn vẹn rồi trả `Already initialized.` mà không reset dữ liệu. Trạng thái khởi tạo dở dang, thiếu settings/sync/Admin hoặc Gateway ID không khớp bị từ chối. Các mutation dùng guard trong [`common/db.py`](../common/db.py).

Username được trim hai đầu, giới hạn 1–64 ký tự trước casefold, cấm Unicode control/surrogate. Khóa lookup dùng `casefold()` và unique constraint; `Straße` và `STRASSE` cùng khóa, `Mình` và `Minh` khác khóa. Password dài 8–128 ký tự, giữ nguyên khoảng trắng và Unicode. [`security.py`](security.py) hash password bằng `PasswordHash.recommended()` với dependency Argon2; login verify ngoài write guard rồi đọc lại account/hash trong transaction trước khi tạo phiên.

## Phiên đăng nhập

Login sinh opaque token ngẫu nhiên; database chỉ lưu SHA-256 digest. Raw token chỉ được serialize trong response login. Khi username không tồn tại, service vẫn verify password với dummy hash trước khi trả `INVALID_CREDENTIALS`.

`authenticate` join session với user hiện tại, yêu cầu chưa thu hồi và `expires_at > now`. Role luôn lấy từ database. TTL là 3600 giây; hoạt động và restart không gia hạn phiên. `/me` trả projection công khai, không có password hash hoặc token digest.

Logout kiểm lại phiên dưới guard và lưu `revoked_at` cho đúng phiên đó. Response thành công là 204 không body; các phiên khác của cùng user còn hiệu lực. Token thiếu, sai, hết hạn hoặc đã thu hồi trả 401, kể cả logout lần hai.

## Quản trị tài khoản

`create_user` kiểm Admin trước khi parse body. Service hash password ngoài guard, sau đó xác thực lại actor trong transaction và kiểm username chuẩn hóa trước khi insert. Unique constraint bảo vệ khi có yêu cầu đồng thời; xung đột trả 409 `USERNAME_CONFLICT`.

`list_users` kiểm lại quyền Admin và trả `items`, `total`, `limit`, `offset`. Limit mặc định 20, phạm vi 1–100; offset mặc định 0 và không âm. Thứ tự là `created_at`, rồi `user_id`; offset vượt tổng trả mảng rỗng. Các trang được đọc độc lập.

`change_role` kiểm Admin trước parse UUID/body rồi xác thực lại actor dưới guard:

- Target không tồn tại: 404 `USER_NOT_FOUND`.
- Role giữ nguyên: 200, rollback increment guard và giữ nguyên session.
- Hạ Admin cuối cùng: 409 `LAST_ADMIN_CONFLICT`.
- Role thay đổi: cập nhật role và thu hồi toàn bộ session chưa bị revoke của target trong cùng transaction.

Admin có thể tự hạ khi còn Admin khác. Request đổi role trả 200, nhưng token vừa dùng bị revoke nên request kế tiếp trả 401. Hai Admin đồng thời hạ quyền phải kiểm lại session và số Admin sau khi lấy guard; không được làm mất Admin cuối. Nếu transaction thất bại, role, revocation và guard đều rollback.

## HTTP và quota

| Method | Path | Quyền | Thành công |
| --- | --- | --- | --- |
| POST | `/api/v1/auth/login` | Không cần phiên | 200, token và user |
| GET | `/api/v1/auth/me` | Phiên hợp lệ | 200, current user |
| POST | `/api/v1/auth/logout` | Phiên hợp lệ | 204 |
| GET | `/api/v1/users` | Admin | 200, danh sách user |
| POST | `/api/v1/users` | Admin | 201, user mới |
| PATCH | `/api/v1/users/{user_id}/role` | Admin | 200, user sau đổi/no-op |

Response thành công dùng `Cache-Control: no-store`; lỗi theo [`Problem Details`](../common/errors.py). Admission chạy trước kiểm role và validation. [`AbuseControl`](../common/abuse_control.py) áp cửa sổ trượt 60 giây: 300 request/IP, 10 login/IP, 120 reads/user và 20 writes/user. `/me` và list users chia sẻ reads; logout, create user và change role chia sẻ writes. Phiên không hợp lệ chỉ tiêu IP budget. Vượt quota trả 429 với `Retry-After`; admission hỏng trả 503 và chặn xử lý. Restart reset counters trong bộ nhớ, còn dữ liệu phiên được giữ trong database.

Ví dụ tạo tài khoản, với `Authorization: Bearer <SESSION_TOKEN>` và `Content-Type: application/json`:

```json
{"username":"Lan Demo","password":"Demo-only-456!","role":"HOME_USER"}
```

Đổi role dùng body `{"role":"ADMIN"}`. Các ví dụ là dữ liệu minh họa; không log password, hash hoặc token khi chẩn đoán. Dùng `request_id` để đối chiếu lỗi.

## Coverage trong repository

[`test_users_api.py`](../../tests/contract/test_users_api.py) mô tả contract, quyền và quota. [`test_user_roles.py`](../../tests/integration/test_user_roles.py) mô tả revoke sessions, restart và rollback. [`test_identity_races.py`](../../tests/integration/test_identity_races.py) mô tả race username, hạ Admin và kiểm lại quyền sau hashing. [`test_bootstrap.py`](../../tests/integration/test_bootstrap.py) và [`test_auth_sessions.py`](../../tests/integration/test_auth_sessions.py) chứa các case bootstrap, TTL và session persistence. Việc có test trong repository không thay thế kết quả chạy test của từng checkpoint.
