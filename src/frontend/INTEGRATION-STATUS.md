# Mi-chan Frontend – trạng thái chuẩn bị tích hợp FE/BE

Ngày rà soát: 23/11/2026

## 1. Phần đã chuẩn bị trong Frontend

- API client dùng chung hỗ trợ GET/POST/PATCH/PUT/DELETE.
- Gắn `Authorization: Bearer <token>` khi có phiên đăng nhập.
- Token giữ trong bộ nhớ của trang, không ghi vào localStorage/sessionStorage. Refresh trang sẽ yêu cầu đăng nhập lại, khớp chính sách Auth hiện tại của Backend.
- Đọc response JSON, response rỗng HTTP 204 và lỗi `application/problem+json`.
- Chuẩn hóa lỗi có `status`, `code`, `detail`, `requestId`, `errors`, `Retry-After`.
- Có timeout và thông báo riêng cho lỗi timeout, lỗi mạng, phiên hết hạn.
- Hỗ trợ PATCH để dùng với contract Backend.
- Có màn hình đăng nhập cho chế độ API thật. Đăng nhập gọi `POST /api/v1/auth/login`; các route `/me` và `/logout` được định nghĩa trong shared OpenAPI baseline.
- Có `vercel.json` cho SPA fallback và `.nvmrc`/Node engine để build Vite 8 nhất quán.

## 2. Vì sao chưa bật các API chức năng

Shared OpenAPI baseline hiện công bố nhóm Auth, User, System Settings và bốn GET Dashboard. Backend README xác nhận runtime có 19 HTTP operations nhưng shared OpenAPI vẫn là baseline 12 operations; contract mới còn ở trạng thái draft/chờ review-promotion.

Các service FE hiện tại vẫn chứa một số endpoint/shape cũ (ví dụ `/api/sensors/current`, `/api/devices/{id}/command`, `/api/settings`, và acknowledge alert). Không được bật gọi chúng sang Backend vì có thể gây nhầm lẫn hoặc tạo request sai contract.

Vì vậy có biến khóa:

```env
VITE_API_INTEGRATION_READY=false
```

Khi biến này là `false`, Auth endpoints vẫn hoạt động để kiểm tra login/session, nhưng các request chức năng khác bị chặn ở API client với mã `API_CONTRACT_PENDING`. Chỉ đặt `true` sau khi Backend phát hành contract cuối và FE hoàn thành mapping toàn bộ endpoint/schema liên quan.

## 3. Cấu hình môi trường FE

### Local – tiếp tục demo bằng Mock API

Tạo `.env.local` trong `src/frontend`:

```env
VITE_USE_MOCK_API=true
VITE_API_BASE_URL=http://localhost:8000
VITE_API_TIMEOUT_MS=15000
VITE_API_INTEGRATION_READY=false
```

### Local – kiểm thử Auth với Backend

Chỉ dùng khi Backend đang chạy và CORS cho phép `http://localhost:5173`:

```env
VITE_USE_MOCK_API=false
VITE_API_BASE_URL=http://localhost:8000
VITE_API_TIMEOUT_MS=15000
VITE_API_INTEGRATION_READY=false
```

Sau khi đăng nhập thành công, các trang chức năng hiện vẫn chưa được nối với contract cuối; các request đó sẽ bị chặn rõ ràng, không gửi endpoint draft.

## 4. Deploy Frontend lên Vercel

Trong Vercel, chọn repository của nhóm và đặt Root Directory là `src/frontend`.

| Thiết lập | Giá trị |
|---|---|
| Framework preset | Vite |
| Install command | `npm ci` |
| Build command | `npm run build` |
| Output directory | `dist` |
| Node.js | 22.x (>=22.12) |

Environment Variables sau khi Backend có URL Render:

```env
VITE_USE_MOCK_API=false
VITE_API_BASE_URL=https://<backend-service>.onrender.com
VITE_API_TIMEOUT_MS=15000
VITE_API_INTEGRATION_READY=false
```

Để `VITE_API_INTEGRATION_READY=false` cho đến khi FE hoàn thành mapping contract chốt. Các biến `VITE_*` được đóng gói vào static bundle khi build; đổi giá trị trên Vercel phải tạo deployment/build mới. Không đặt mật khẩu, database URL, Gateway credential hoặc AI credential trong biến `VITE_*`.

Sau khi có domain Vercel chính thức, Backend phải đưa chính xác origin đó vào `CORS_ORIGINS`, ví dụ:

```env
CORS_ORIGINS=["https://<frontend-project>.vercel.app","http://localhost:5173"]
```

Không dùng wildcard `*` vì Backend validator yêu cầu danh sách origin HTTPS/HTTP chính xác.

## 5. Những việc còn chờ API contract cuối

1. Thay `API_ENDPOINTS` draft bằng endpoint chính thức.
2. Viết adapters chuyển snake_case response của Backend thành view model FE hoặc điều chỉnh component theo contract; không để các trang tự đoán field.
3. Dashboard: gateways, latest sensors, devices; render ONLINE/OFFLINE/UNKNOWN độc lập với freshness/quality của từng đại lượng.
4. Devices/Commands: gửi command theo API chính thức; không cập nhật confirmed state chỉ vì HTTP 202; poll/subscribe tới kết quả command theo contract.
5. History: chuyển bộ lọc ngày thành `from` inclusive / `to` exclusive, phân trang bằng continuation và chart theo `measured_at`.
6. Settings: mapping sáu Backend settings; `expected_version`; xử lý 409; hiển thị riêng đã lưu và `gateway_sync` PENDING/SYNCED. TTS/ngôn ngữ/notifications hiện cần quyết định lưu local hay bổ sung vào Backend.
7. Voice, Suggestions, Alerts, Command Log và WebSocket events theo contract được promote. Không tự tạo acknowledge endpoint nếu Backend chưa cung cấp.

## 6. Ranh giới triển khai hệ thống

- Browser/FE gọi HTTPS API và WSS events tới Backend; không kết nối thẳng tới Gateway hoặc AI-core.
- Gateway chạy local chủ động mở kết nối WebSocket outbound tới `wss://<backend-host>/ws/v1/gateway`; cấu hình `MICHAN_WS_URL`, `GATEWAY_ID`, `GATEWAY_CREDENTIAL`. Luồng outbound này thường không cần ngrok cho Gateway.
- Backend gọi AI-core qua `NLP_URL` và `RECOMMEND_URL`. Nếu AI-core chạy local trong khi Backend ở Render, máy AI cần HTTPS tunnel public (ví dụ ngrok); cấu hình URL tunnel ở Backend, không đưa URL/credential vào FE.
- Backend hiện được thiết kế single-worker. Khi deploy cần giữ `WEB_CONCURRENCY=1`, `UVICORN_WORKERS=1`; dùng PostgreSQL persistent, chạy Alembic migrations và bootstrap admin theo hướng dẫn Backend trước khi đưa người dùng vào.
- `GATEWAY_CREDENTIAL`, `AI_CREDENTIAL`, bootstrap admin password và `DATABASE_URL` chỉ cấu hình ở Backend/Gateway/AI; không commit và không đưa vào bundle FE.

## 7. Checklist trước khi bật API thật

- [ ] Backend phát hành OpenAPI/contract cuối, đánh dấu version/revision.
- [ ] FE/BE cùng chốt endpoint, role, request, response, lỗi, command lifecycle và event semantics.
- [ ] FE cập nhật service/adapters và loại bỏ đường dẫn draft cũ.
- [ ] Test Auth: login sai/đúng, `/me`, logout, 401, 403, 429.
- [ ] Test dashboard: UNKNOWN/OFFLINE/ONLINE, null/partial quality, replay, stale data.
- [ ] Test command: 202 không đồng nghĩa thiết bị đã thực thi; kết quả cuối phải theo evidence của Backend/Gateway.
- [ ] Test settings: PATCH, version conflict, PENDING/SYNCED, Gateway offline/restart.
- [ ] Test refresh, reconnect, API timeout, Render restart, CORS từ domain Vercel.
- [ ] Chỉ sau đó đặt `VITE_API_INTEGRATION_READY=true` và deploy build mới.
