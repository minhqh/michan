# Mi-chan — Hướng dẫn API cho Frontend và kế hoạch tích hợp

## 1. Trạng thái hiện tại

Backend đã triển khai **12 HTTP operations trên 10 đường dẫn**, được liệt kê ở phần 2.
Base URL local mẫu là `http://localhost:8000`, prefix nghiệp vụ là `/api/v1`.

Để FE gọi từ máy khác hoặc môi trường deploy, BE cần cung cấp URL truy cập được và
cấu hình origin của FE trong `CORS_ORIGINS`. Trạng thái triển khai code được ghi ở đây
chưa xác nhận một server dev đang chạy hay URL chung của nhóm.

Các API có thể tích hợp trước phục vụ login, thông tin tài khoản, user administration
và system settings, danh mục Gateway/thiết bị, snapshot cảm biến và lịch sử đo. Gateway settings hiện có port và mock. Kênh Gateway thực, command,
voice, suggestion, alert và WebSocket FE thuộc các đợt tiếp theo ở phần 5.

[OpenAPI](openapi.json) mô tả schema, mã trạng thái và quy tắc validation của từng operation.
Metadata `draft-requires-FE-review` đánh dấu việc review/tích hợp FE còn cần thực hiện.
Ứng dụng hiện tắt route tài liệu tự động `/docs`, `/redoc` và `/openapi.json`;
FE dùng file contract được cung cấp cùng source.

## 2. Danh sách 12 API đã triển khai

Mỗi dòng là một cặp method + path. Quyền được xét với session hợp lệ và sau admission
của limiter. `HOME_USER` và `ADMIN` là hai role hiện có.

| # | Method | Path | Quyền | Request | Thành công |
| --- | --- | --- | --- | --- | --- |
| 1 | POST | /api/v1/auth/login | Cho phép thử đăng nhập | JSON `username, password` | 200, `access_token, token_type, expires_at, user` |
| 2 | GET | /api/v1/auth/me | HOME_USER, ADMIN | Bearer token | 200, `User` |
| 3 | POST | /api/v1/auth/logout | HOME_USER, ADMIN | Bearer token, body rỗng | 204, body rỗng |
| 4 | GET | /api/v1/users | ADMIN | `?limit=20&offset=0` | 200, `items, limit, offset, total` |
| 5 | POST | /api/v1/users | ADMIN | JSON `username, password, role` | 201, `User` |
| 6 | PATCH | /api/v1/users/{user_id}/role | ADMIN | UUID trong path, JSON `role` | 200, `User` |
| 7 | GET | /api/v1/system-settings | HOME_USER, ADMIN | Bearer token | 200, đủ sáu settings, metadata và `gateway_sync` |
| 8 | PATCH | /api/v1/system-settings | ADMIN | `expected_version` và ít nhất một setting | 200, đầy đủ settings sau xử lý |
| 9 | GET | /api/v1/gateways | HOME_USER, ADMIN | Bearer token; không query/body | 200, `GatewaysResponse.items` |
| 10 | GET | /api/v1/devices | HOME_USER, ADMIN | Bearer token; `gateway_id` tùy chọn; không body | 200, `DevicesResponse.items` |
| 11 | GET | /api/v1/sensors/latest | HOME_USER, ADMIN | `gateway_id`, `sensor_id` tùy chọn | 200, `LatestSensorsResponse` |
| 12 | GET | /api/v1/sensor-logs | HOME_USER, ADMIN | filter và khoảng thời gian, hoặc riêng `continuation` | 200, `SensorLogsResponse` |

### Bốn API dashboard đang chờ phản hồi FE

**Bốn route dashboard đã khả dụng theo contract `0.5.0-draft`. FE review và UAT vẫn PENDING.** Dữ liệu mẫu dùng nguồn DRAFT-MOCK. Nhóm HW còn cần xác nhận ánh xạ thiết bị, đơn vị, đồng hồ và nguồn xác nhận trạng thái.

Môi trường chạy cần migrate đến `0002_dashboard`, bootstrap tài khoản và provision
catalog bằng `python -m michan_backend.cli provision-dashboard --file <manifest.json>`.
Manifest mẫu tại `examples/dashboard-provisioning.mock.json` dùng cho DRAFT-MOCK;
`gateway_id` phải khớp cấu hình. Khi chưa provision, request có token hợp lệ trả
503 `SETUP_REQUIRED`; catalog đã provision trả 200. Thiếu token trả 401 `SESSION_INVALID`.

- Gateway gồm `gateway_id`, `name`, `connection: {status, observed_at, last_seen}`.
  `status` là `ONLINE`, `OFFLINE` hoặc `UNKNOWN`; `last_seen` có thể còn giá trị khi
  trạng thái về `UNKNOWN` sau restart. Request HTTP không chứng minh Gateway online.
- Device gồm `device_id`, `gateway_id`, `name`, `type`, `confirmed_state`,
  `last_updated`, `last_command_id`, `manual_override_until`. FAN/LED dùng ON/OFF/UNKNOWN;
  SERVO dùng OPEN/CLOSED/UNKNOWN. UNKNOWN không phải OFF/CLOSED; các nguồn chưa có là null.
  Gateway offline không xóa trạng thái xác nhận hoặc gia hạn khóa manual override.
- Danh sách chỉ có `items`, sắp xếp theo ID; không phân trang. Bộ lọc `gateway_id`
  hợp lệ nhưng không khớp trả `items: []`. Query lạ/lặp/rỗng/sai ID hoặc GET có body
  trả 422 sau admission/auth. `/gateways` không nhận bộ lọc.
- Cả bốn route trả `Cache-Control: no-store`, dùng chung ngân sách 120 reads/user/60s
  với API đọc hiện có và 300 requests/IP/60s. Xử lý 429 theo `Retry-After`;
  lỗi dùng `application/problem+json`, CORS theo origin được cấu hình.

Schema chi tiết nằm trong `openapi.json` phiên bản `0.5.0-draft`; response mẫu
`GatewaysResponse` và `DevicesResponse` nằm trong `examples/dashboard-responses.json`.
FE còn cần xác nhận tên trường/enums, cách hiển thị UNKNOWN/null/timestamp và
trạng thái offline, bộ lọc/empty list, xử lý session/lỗi/limiter, cùng kết quả tích hợp
và UAT trên giao diện thật. Nguồn trạng thái DRAFT-MOCK chưa chứng minh thiết bị thật.

### Đọc snapshot và lịch sử cảm biến

Hai role `HOME_USER` và `ADMIN` gọi được cả hai API với cùng Bearer token. Mỗi query parameter xuất hiện tối đa một lần. Sau khi xác thực, BE trả 422 cho body của GET, tham số lạ hoặc ID sai cú pháp. Filter hợp lệ nhưng không khớp trả 200 với `items: []`. Cả hai API dùng ngân sách `reads` và trả `Cache-Control: no-store`.

**Snapshot**. Gọi `GET /api/v1/sensors/latest?sensor_id=dht-01`; có thể lọc thêm bằng `gateway_id`. Mỗi sensor có bốn trường `temperature`, `humidity`, `light`, `door_open`. Đọc từng trường theo `value`, `unit`, `source`, `freshness`, `quality` và `error`.

- `value` là JSON number hoặc null. Với giá trị cần giữ độ chính xác thập phân vượt khả năng của JavaScript Number, đọc response text bằng parser hỗ trợ decimal trước khi làm tròn để hiển thị.
- `source.measured_at` và `source.received_at` thuộc mẫu cung cấp **giá trị**. Một mẫu mới thiếu độ ẩm có thể làm `quality=MISSING` trong khi giá trị cũ vẫn `FRESH`. Đọc nguyên nhân và thời điểm của mẫu lỗi tại `error.reason` và `error.source`.
- `evaluated_at` và `max_sensor_age_seconds` áp dụng cho cả snapshot. Tuổi bằng ngưỡng vẫn `FRESH`, vượt ngưỡng là `STALE`. `NO_DATA` đi cùng giá trị null khi chưa có mẫu hợp lệ. `UNKNOWN` với `FUTURE_CLOCK_ANOMALY` báo lệch đồng hồ. Đại lượng ngoài loại sensor có `quality=NOT_APPLICABLE`. Trạng thái kết nối Gateway được đọc riêng qua `/gateways`.

**Lịch sử**. Gọi `GET /api/v1/sensor-logs?page_size=100&sensor_id=dht-01`. Bộ lọc ban đầu gồm `gateway_id`, `sensor_id`, cặp `from`/`to` và `page_size`. Timestamp phải có múi giờ và tối đa sáu chữ số thập phân. Khoảng lấy dữ liệu là `[from, to)` và dài tối đa bảy ngày. Bỏ cả hai mốc để đọc 24 giờ gần nhất. Trang mặc định có 100 sự kiện, cho phép 1–1000.

Mỗi item là một sự kiện tại `measured_at` gốc, kể cả replay, sự kiện thiếu một phần và sự kiện toàn null. Vẽ khoảng trống cho đại lượng null. Kết quả sắp theo `measured_at`, `gateway_id`, rồi `event_id`. Dữ liệu đến sau trang đầu sẽ xuất hiện ở truy vấn mới nếu khớp khoảng thời gian.

```javascript
async function readPage(baseUrl, accessToken, continuation = null) {
  const query = new URLSearchParams(continuation === null
    ? { sensor_id: "dht-01", page_size: "100" }
    : { continuation });
  const response = await fetch(`${baseUrl}/api/v1/sensor-logs?${query}`, {
    headers: { Authorization: `Bearer ${accessToken}` },
  });
  if (!response.ok) throw await response.json();
  return response.json();
}

const first = await readPage(baseUrl, accessToken);
const next = first.next_continuation === null
  ? null
  : await readPage(baseUrl, accessToken, first.next_continuation);
```

Dừng khi `next_continuation` là null. Gọi lại cùng cursor trả cùng trang, nên chỉ nối trang thành công một lần. Với 401, đăng nhập lại **cùng tài khoản** rồi gửi lại cursor cũ, chỉ với tham số `continuation`. Với 422 do cursor sai hoặc không còn khớp catalog, cho người dùng bắt đầu truy vấn mới. Với 429, chờ số giây trong `Retry-After`. Cursor v1 không có TTL riêng và dùng lại được qua restart bình thường với cùng database, catalog và khóa.

HTTP 200 với `UNKNOWN`, `NO_DATA` hoặc `items: []` là dữ liệu có thể hiển thị. Khi nhận 503, hiển thị trạng thái lỗi dịch vụ và giữ `code`, `request_id` để tra cứu. Nếu tiếp tục hiển thị bản đọc thành công trước đó, giữ nguyên timestamp và đánh dấu dữ liệu cũ. Request đã qua admission nhưng trả 422 hoặc 503 ở bước đọc dữ liệu vẫn tính vào ngân sách chung của các phiên cùng tài khoản.

[Response mẫu](examples/dashboard-responses.json) có `LatestSensorsResponse`, `SensorLogsResponse` và `history_all_invalid`. FE cần xác nhận hiển thị nguồn giá trị/lỗi, các trạng thái freshness, khoảng trống trên biểu đồ, nối trang, retry và khôi phục sau 401/429 trên giao diện thật.

### Chạy thử từ bản clone

Từ `src/backend`, dùng Python 3.14, file cấu hình mẫu và một database phát triển mới. `GATEWAY_ID=gateway-01` khớp manifest ví dụ. Đặt `CORS_ORIGINS` theo đúng origin của FE. Bootstrap sẽ yêu cầu thông tin admin qua terminal.

```powershell
py -3.14 -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.lock
.venv/Scripts/python.exe -m pip install --no-deps -e .
if (!(Test-Path .env)) { Copy-Item .env.example .env }
New-Item -ItemType Directory -Force data | Out-Null
.venv/Scripts/python.exe -m alembic upgrade head
.venv/Scripts/python.exe -m michan_backend.cli bootstrap-admin
.venv/Scripts/python.exe -m michan_backend.cli provision-dashboard --file contracts/examples/dashboard-provisioning.mock.json
.venv/Scripts/python.exe -m uvicorn michan_backend.main:create_app --factory --workers 1 --no-proxy-headers --no-access-log
```

Đăng nhập qua `POST /api/v1/auth/login`, rồi gửi `Authorization: Bearer <access_token>` tới bốn route dashboard. Catalog mới provision có sensor với giá trị null và lịch sử rỗng. Dùng [response mẫu](examples/dashboard-responses.json) để xem dữ liệu minh họa và `python -m pytest tests/integration/test_dashboard_mock_flow.py` trong virtualenv để chạy luồng DRAFT-MOCK với thời gian cố định.

### Tài khoản

`User` gồm `user_id, username, role, created_at`.
GET users mặc định `limit=20`, cho phép 1–100, `offset>=0`.
Admin đầu tiên được BE cấp qua bootstrap CLI và bàn giao credential riêng.
API tạo tài khoản phục vụ màn hình quản trị.

### Session và credential

- Login trả opaque token. FE gửi `Authorization: Bearer <access_token>`.
- FE lưu token trong bộ nhớ trang. Reload trang yêu cầu đăng nhập lại.
- Session hết hạn tuyệt đối sau 3600 giây. FE dùng `expires_at` cho giao diện và xử lý 401 khi server từ chối.
- Logout thu hồi phiên hiện tại. FE xử lý response 204 trực tiếp, bỏ bước parse JSON.
- Đổi role thực sự thu hồi mọi phiên của tài khoản đích. Tài khoản đó đăng nhập lại để nhận quyền mới.
- Gửi lại cùng role trả 200. Hạ Admin cuối cùng trả 409 `LAST_ADMIN_CONFLICT`.
- Username có 1–64 Unicode code point sau trim. Lookup và uniqueness dùng trim + casefold.
- Password dài 8–128 Unicode code point. FE chuyển nguyên nội dung password, kể cả khoảng trắng.

### Sáu setting FE có thể hiển thị

| Field | Kiểu / giá trị | Giá trị khởi tạo | Gợi ý UI |
| --- | --- | --- | --- |
| automation_mode | `"Suggest" \| "Auto"` | Suggest | Select chế độ |
| temperature_threshold | JSON number, 0–50, bước chính xác 0.1 | 32 | Input nhiệt độ °C |
| away_mode | boolean | false | Switch vắng nhà |
| confirm_override_enabled | boolean | true | Switch khóa tự động hóa 30 phút sau khi xác nhận gợi ý |
| max_sensor_age_seconds | integer, 1–3600 | 30 | Input độ tuổi dữ liệu cảm biến |
| suggestion_ttl_seconds | integer, 1–3600 | 60 | Input thời hạn gợi ý |

Đây là giá trị khi bootstrap DB mới. FE lấy giá trị hiện hành bằng GET.
Các trường số gửi dưới dạng JSON number. Hai trường thời lượng yêu cầu JSON integer,
ví dụ `30`. PATCH hỗ trợ cập nhật một phần và giữ các trường bị bỏ qua.
Unknown field, null hoặc body chỉ có `expected_version` trả 422.

FE dùng `settings_version` từ GET làm `expected_version` khi lưu.
Với 409 `SETTINGS_VERSION_CONFLICT`, tải lại settings rồi để người dùng xem và xác nhận
thay đổi. PATCH cùng giá trị với version hiện tại trả 200 và giữ version, metadata.
Version cũ vẫn bị 409.

`gateway_sync.status` nhận `PENDING` hoặc `SYNCED`. UI nên dùng hai thông tin
“Đã lưu cấu hình” và “Đồng bộ Gateway”. `SYNCED` mô tả receipt cấu hình theo contract
Gateway đang review. Tình trạng online và kết quả thực thi thiết bị cần API/event riêng.

## 3. Ví dụ cho FE

Các ID, timestamp, token và giá trị credential dưới đây là dữ liệu minh họa.
Password trong ví dụ là placeholder do FE thay bằng dữ liệu người dùng nhập.

### Đăng nhập

POST `/api/v1/auth/login`, Content-Type `application/json`.

```json
{
  "username": "home-user",
  "password": "<password-entered-by-user>"
}
```

Response 200.

```json
{
  "access_token": "<opaque-session-token-from-successful-login>",
  "token_type": "bearer",
  "expires_at": "2026-11-11T10:00:00Z",
  "user": {
    "user_id": "00000000-0000-4000-8000-000000000001",
    "username": "home-user",
    "role": "HOME_USER",
    "created_at": "2026-11-11T08:00:00Z"
  }
}
```

### Tạo user và đổi role

POST `/api/v1/users` với Bearer của Admin.

```json
{
  "username": "home-user",
  "password": "<password-entered-by-admin>",
  "role": "HOME_USER"
}
```

PATCH `/api/v1/users/{user_id}/role` với Bearer của Admin.

```json
{
  "role": "ADMIN"
}
```

### Lưu cấu hình

PATCH `/api/v1/system-settings` với Bearer của Admin.

```json
{
  "expected_version": 1,
  "automation_mode": "Auto",
  "temperature_threshold": 33.5
}
```

Response 200 minh họa một cập nhật thực sự.

```json
{
  "automation_mode": "Auto",
  "temperature_threshold": 33.5,
  "away_mode": false,
  "confirm_override_enabled": true,
  "max_sensor_age_seconds": 30,
  "suggestion_ttl_seconds": 60,
  "settings_version": 2,
  "updated_by": "00000000-0000-4000-8000-000000000002",
  "updated_at": "2026-11-11T09:00:00Z",
  "gateway_sync": {
    "gateway_id": "gateway-01",
    "status": "PENDING",
    "desired_gateway_version": 2,
    "acknowledged_gateway_version": null,
    "last_ack_at": null
  }
}
```

## 4. Quy ước tích hợp hiện có

- Request có body dùng `Content-Type: application/json`. Thời gian dùng UTC RFC3339,
  FE chuyển sang múi giờ hiển thị.
- Origin FE cần khớp allowlist chính xác, gồm scheme và port. CORS cho GET/POST/PATCH,
  header Authorization/Content-Type và expose Retry-After. Auth dùng Bearer tường minh.
- Response lỗi nghiệp vụ dùng `application/problem+json`. FE xử lý theo `code` và
  giữ `request_id` để BE tra log. Field errors nằm trong `errors[{field,code}]`.
- Các request còn chịu limiter trước auth/RBAC/validation. FE cần xử lý 429/503 trên mọi API.

| HTTP | Code tiêu biểu | FE xử lý |
| --- | --- | --- |
| 400 | INVALID_JSON | Kiểm tra JSON gửi đi |
| 401 | INVALID_CREDENTIALS, SESSION_INVALID | Báo credential sai hoặc chuyển về đăng nhập |
| 403 | FORBIDDEN | Hiển thị giới hạn quyền của tài khoản |
| 404 | USER_NOT_FOUND | Tải lại danh sách user |
| 409 | USERNAME_CONFLICT, LAST_ADMIN_CONFLICT, SETTINGS_VERSION_CONFLICT | Hiển thị lý do và cho người dùng điều chỉnh |
| 422 | VALIDATION_ERROR | Gắn lỗi vào field hoặc form |
| 429 | RATE_LIMITED | Đọc Retry-After, hiển thị thời gian chờ và để người dùng gửi lại |
| 503 | ABUSE_CONTROL_UNAVAILABLE, SETUP_REQUIRED, DATA_INTEGRITY_ERROR, CONFIGURATION_ERROR, STORAGE_UNAVAILABLE | Hiển thị lỗi dịch vụ và request_id để BE kiểm tra |
| 500 | INTERNAL_ERROR | Hiển thị lỗi chung và request_id |

Policy hiện tại là rolling window 60 giây, global 300 request/IP, login 10 request/IP,
GET 120 request/user và write/logout 20 request/user. Các phiên cùng user chia ngân sách.
Request bị 429 giữ nguyên dữ liệu nghiệp vụ. FE cần tránh tự động replay mutation.
Khi thiết kế polling, dùng chung scheduler cho dashboard và command tracking để quản lý
tổng số request của tài khoản. FE bật loading/debounce cho thao tác gửi lệnh.

## 5. Danh sách API đề xuất cho các đợt tiếp theo

**Trạng thái của toàn bộ phần này là ĐỀ XUẤT, CHƯA TRIỂN KHAI.**
Tên path, payload, quyền bổ sung và mã lỗi cần review FE/BE trước khi triển khai.
Theo phương án này sẽ có thêm **7 HTTP operations**, đưa tổng lên **19 HTTP operations**,
và **1 WebSocket endpoint cho FE**.

Các tài nguyên dùng ID do BE cấp. Với API mới, đề xuất dùng `items, limit, offset, total`
cho danh sách có phân trang. Time-range dùng UTC với `from` bao gồm và `to` loại trừ.

| Ưu tiên | Method | Path đề xuất | Quyền đề xuất | Input chính | Output / mục đích |
| --- | --- | --- | --- | --- | --- |
| P2 | POST | /api/v1/commands | HOME_USER, ADMIN | client_request_id, device_id, requested_state | 202, Command đang PENDING cho nút điều khiển |
| P2 | GET | /api/v1/commands/{cmd_id} | Chủ lệnh, ADMIN | cmd_id | 200, trạng thái xử lý và kết quả command để polling |
| P2 | GET | /api/v1/command-logs | ADMIN | from, to, device_id/status tùy chọn, limit, offset | 200, lịch sử lệnh có nguồn và kết quả |
| P3 | POST | /api/v1/voice-commands | HOME_USER, ADMIN | client_request_id, text | 202 với command điều khiển, 200 với truy vấn môi trường hoàn tất, 422 với nhận diện bị từ chối |
| P4 | GET | /api/v1/suggestions | HOME_USER, ADMIN | status=PENDING, limit, offset | 200, gợi ý, thiết bị/hành động, nguồn, created_at/expires_at, status |
| P4 | POST | /api/v1/suggestions/{suggestion_id}/decision | HOME_USER, ADMIN | Một trong decision hoặc text | 200, suggestion sau xử lý và cmd_id nếu có |
| P5 | GET | /api/v1/alerts | HOME_USER, ADMIN | status=ACTIVE, limit, offset | 200, cảnh báo để dashboard đọc lúc mở trang/reconnect |

Quyền “Chủ lệnh, ADMIN” trên GET command là đề xuất bảo vệ raw_text và lịch sử riêng.
Command hệ thống/command của người khác được dashboard phản ánh qua trạng thái thiết bị.
Admin có quyền đọc toàn bộ command logs. Nếu FE cần Home User xem lịch sử cá nhân,
cần chốt filter server-side trước khi mở quyền cho màn hình đó.

GET alerts đề xuất cần dữ liệu cảnh báo và vòng đời ACTIVE/RESOLVED để đọc lại sau reconnect.
BE/FE/HW cần chốt tiêu chí tạo, kết thúc và retention cảnh báo. Đây là phần thiết kế thêm
để phục vụ dashboard. Thiết bị và tiêu chí xác nhận báo động âm thanh còn cần HW xác nhận.

### Payload đề xuất cho nút điều khiển

POST `/api/v1/commands`.

```json
{
  "client_request_id": "00000000-0000-4000-8000-000000000010",
  "device_id": "fan-01",
  "requested_state": "ON"
}
```

FE tính trạng thái đích từ thao tác người dùng. BE kiểm tra hành động hợp lệ theo loại
thiết bị. BE lấy user từ session và xác định nguồn UI_BUTTON từ endpoint.
Đề xuất chống gửi trùng bằng khóa `(user_id, operation, client_request_id)` lưu bền vững.
Cùng khóa và cùng payload trả lại kết quả đã nhận. Cùng khóa với payload khác trả 409.
Thời hạn lưu khóa, xử lý request đang chạy và policy retry cần chốt trước P2.

Response tiếp nhận mẫu.

```json
{
  "cmd_id": "00000000-0000-4000-8000-000000000011",
  "device_id": "fan-01",
  "requested_state": "ON",
  "executed_status": "PENDING",
  "created_at": "2026-11-11T09:10:00Z"
}
```

GET command dự kiến bổ sung sent_at/completed_at, error_code, command_source,
recognition_source và confidence_score khi áp dụng. Endpoint này là fallback polling
khi kênh realtime bị gián đoạn.

### Payload đề xuất cho giọng nói

POST `/api/v1/voice-commands`.

```json
{
  "client_request_id": "00000000-0000-4000-8000-000000000012",
  "text": "Bật quạt giúp tôi"
}
```

FE nhận text từ Web Speech API rồi chuyển BE. BE gọi NLP, kiểm quyền, điều kiện thực thi
và tạo command. Khi intent là GET_ENV_STATUS, response 200 mang snapshot môi trường,
timestamp và trạng thái dữ liệu để FE tạo phản hồi TTS.

Đề xuất response voice có discriminator `kind=COMMAND|ENV_STATUS`, đi cùng `command`
hoặc `environment`. Mã lỗi riêng cho câu không hiểu, confidence thấp, dịch vụ AI lỗi,
thiết bị offline và policy timeout cần review trước P3. Nhận diện UNKNOWN hoặc
confidence < 0.6 bị từ chối. Fallback luật dành cho lỗi/timeout NLP và chỉ nhận intent
khớp duy nhất. confidence_score từ fallback để null.

### Payload đề xuất cho quyết định gợi ý

POST `/api/v1/suggestions/{suggestion_id}/decision`.

Qua nút bấm.

```json
{
  "decision": "CONFIRM"
}
```

Qua giọng nói.

```json
{
  "text": "đồng ý"
}
```

Đề xuất decision nhận CONFIRM hoặc DECLINE. Hai dạng payload loại trừ nhau.
BE lấy hành động từ suggestion đã lưu và kiểm trạng thái/expiry tại thời điểm xử lý.
Các câu xác nhận hiện có gồm “đồng ý”, “xác nhận”. Từ chối gồm “không”, “không đồng ý”,
“hủy”. Câu được chuẩn hóa và khớp toàn bộ.
Mỗi suggestion chỉ liên kết tối đa một command. Gửi lại cùng quyết định trả kết quả
đã có. Quyết định mâu thuẫn cần phản hồi conflict rõ ràng.

## 6. Kênh realtime FE đề xuất

Endpoint dự kiến là `/api/v1/events`, dùng WebSocket. Đây là một kênh kết nối,
các event bên dưới là loại bản tin truyền trên kênh.

| Event đề xuất | FE cập nhật |
| --- | --- |
| gateway.connection_changed | Badge online/offline và last_seen_at |
| sensor.updated | Số liệu/biểu đồ với thời điểm đo và freshness |
| device.updated | Trạng thái thiết bị đã xác nhận, revision và manual_override_until |
| command.updated | Loading/kết quả của command được phép xem |
| suggestion.updated | Popup, countdown và trạng thái quyết định |
| alert.updated | Cảnh báo an ninh, mất kết nối hoặc lỗi cảm biến |
| settings.updated | Làm mới cấu hình hoặc thông báo version đã thay đổi |

Đề xuất envelope gồm event_id, type, occurred_at, resource_id, resource_version và data.
BE/FE cần chốt authentication trong trình duyệt, kiểm origin, heartbeat, backoff reconnect,
phiên hết hạn/revoked và quyền lọc event. Phương án có thể review là gửi Bearer qua
bản tin authentication đầu tiên, rồi subscribe sau khi BE xác thực. Timeout xác thực và
redaction cần được triển khai cùng kênh này.

Khi reconnect, FE cần resync snapshot qua GET và đối chiếu revision để tránh ghi đè
trạng thái mới bằng event cũ. BE/FE cần thống nhất cách kết hợp subscribe, buffer event
và snapshot nhằm xử lý race lúc đồng bộ. Chọn cơ chế replay/cursor nếu thực sự cần
bảo đảm nhận lại mọi sự kiện trong thời gian mất kết nối.

WebSocket cho Gateway và HTTP nội bộ với AI là phần phụ thuộc BE/HW/AI cần thiết để
triển khai các luồng trên. Danh sách bàn giao FE ở đây tập trung vào giao tiếp FE–BE.

## 7. Trạng thái UI cần thống nhất sớm

- Device `confirmed_state` phản ánh trạng thái đã được xác nhận. Quạt ON/OFF,
  servo OPEN/CLOSED, LED ON/OFF, UNKNOWN khi chưa biết. Cảm biến cửa từ có dữ liệu riêng.
- Command dùng PENDING, SUCCEEDED, FAILED, REJECTED, UNKNOWN. Sau HTTP 202,
  FE hiển thị “Đang bật…”/“Đang tắt…” bên cạnh trạng thái đã xác nhận gần nhất.
  FE đổi trạng thái thiết bị và nói TTS thành công khi BE báo ACK thực thi thành công.
- Timeout ACK chuyển kết quả sang UNKNOWN khi thiếu bằng chứng. UI cho biết kết quả
  chưa xác định. ACK đến muộn được xử lý theo cmd_id và thứ tự cập nhật thiết bị.
- Dữ liệu sensor thiếu được biểu diễn bằng null/NO_DATA. Dữ liệu quá cũ được đánh dấu
  STALE, dữ liệu lỗi INVALID. Các enum quality/freshness đã có trong OpenAPI và đang chờ FE review.
  measured_at và received_at được giữ riêng, replay giữ thời điểm gốc.
- Lệnh thủ công trực tiếp tạo/gia hạn khóa tự động hóa 30 phút theo device_id.
  Lệnh từ xác nhận gợi ý đọc confirm_override_enabled tại thời điểm xử lý.
  Popup dùng cấu hình chung từ màn hình settings.
- Recommendation OPEN_DOOR/CLOSE_DOOR luôn qua xác nhận, kể cả Auto.
  Cảnh báo nháy LED có ưu tiên cao hơn điều khiển LED thông thường.
- Chính sách limiter cho API mới, polling và WebSocket phải được review và bổ sung
  vào contract cùng implementation. Các giới hạn ở phần 4 mô tả 12 operation hiện tại.

## 8. Thứ tự bàn giao đề xuất

| Đợt | BE bàn giao | FE có thể tích hợp | Điều kiện kiểm chứng |
| --- | --- | --- | --- |
| 0 — Hiện tại | 12 operation, contract và tài khoản dev riêng | Login, phân quyền, quản trị user, settings và dashboard đọc | URL dev/CORS đúng, 401/403/409/422/429, settings version và logout |
| 1 — Tích hợp dashboard | 4 GET dashboard đã khả dụng | Danh mục, snapshot và lịch sử | FE review và UAT với UNKNOWN/null, freshness và continuation |
| 2 — Điều khiển | 3 API P2, command/device events | Nút điều khiển, loading, lịch sử Admin | Gateway command/ACK, duplicate request, timeout, late ACK, manual override |
| 3 — Giọng nói | POST voice-commands | Micro, kết quả nhận diện, TTS | NLP/fallback, confidence thấp, truy vấn môi trường |
| 4 — Gợi ý | 2 API P4, suggestion events | Popup xác nhận/từ chối và expiry | Rule/recommender, đồng thời, replay quyết định, tối đa một command |
| 5 — Cảnh báo | GET alerts và alert events | Banner an ninh/lỗi phần cứng, phục hồi sau reconnect | Vòng đời cảnh báo, ưu tiên LED, protocol âm thanh với HW |

Thứ tự này là kế hoạch phụ thuộc kỹ thuật. Lịch theo ngày cần nhóm chốt theo khả năng
cung cấp Gateway/AI và môi trường tích hợp. FE có thể dùng mock theo các payload đề xuất
trong lúc review. Mỗi đợt cần chốt schema/error/quyền, cập nhật contract, triển khai và
kiểm thử tích hợp trước khi gắn trạng thái đã sẵn sàng.

### Những thông tin cần nhóm chốt để bắt đầu

1. URL BE dev truy cập được từ máy FE, origin local/deploy của FE và cách cấp credential dev.
2. FE xác nhận bảng 12 operation hiện có và các màn hình ưu tiên ở đợt 0.
3. BE/FE thống nhất các path/schema đề xuất, phạm vi đọc lịch sử và command theo user.
4. BE/HW chốt protocol sensor/command/ACK, trạng thái kết nối và báo động âm thanh.
5. BE/AI chốt NLP, recommender, timeout và lịch sử phục vụ AI.
6. BE/FE chốt WebSocket authentication/reconnect, polling budget, idempotency và hạn mức payload.
