# Mi-chan Frontend – Backend Integration Status

Tài liệu này mô tả cách Frontend hiện tại chọn Mock/Backend và cách bật từng nhóm API. Contract HTTP của Backend được công bố tại [`src/backend/contracts/openapi.json`](../backend/contracts/openapi.json): version `1.1.0`, 20 operations. Hướng dẫn schema và WebSocket nằm trong [frontend-api-guide.md](../backend/contracts/frontend-api-guide.md).

## 1. API client hiện có

`src/api/client.js` cung cấp một API client dùng chung với các khả năng:

- Chọn Mock API hoặc HTTP Backend.
- Gắn Bearer session token cho request cần xác thực.
- Giữ token trong memory của trang; refresh tab sẽ yêu cầu đăng nhập lại.
- Xử lý JSON, response rỗng, lỗi Problem Details, timeout, network error, session expiry và `Retry-After`.
- Kiểm tra allowlist theo method/path và feature flag trước khi cho phép request tới Backend.
- Hỗ trợ hủy request qua `AbortSignal` ở các lời gọi phù hợp.

Auth endpoints được cho phép khi Backend mode bật. Những nhóm API khác cần feature flag riêng.

## 2. Chế độ chạy

### Mock API – mặc định

```env
VITE_USE_MOCK_API=true
VITE_API_BASE_URL=http://127.0.0.1:8000
VITE_API_TIMEOUT_MS=15000
```

Đây là chế độ phù hợp để phát triển UI hoặc demo độc lập. Data/command state được mô phỏng ở Frontend; không phản ánh thiết bị thật hay dữ liệu bền vững trong Backend.

### Backend mode

```env
VITE_USE_MOCK_API=false
VITE_API_BASE_URL=http://127.0.0.1:8000
VITE_API_TIMEOUT_MS=15000
```

Khi bật Backend mode, user cần đăng nhập qua Backend. Auth được mở sẵn; các feature còn lại mặc định vẫn tắt cho tới khi bật flag tương ứng và hoàn tất kiểm thử.

## 3. Feature flags hiện tại

Tất cả flag dưới đây được kiểm tra bằng chuỗi chính xác `true`. Nếu không đặt hoặc đặt giá trị khác `true`, nhóm API tương ứng vẫn tắt.

Hai biến tùy chọn `VITE_HISTORY_DHT_SENSOR_ID` (mặc định `dht-01`) và `VITE_HISTORY_LDR_SENSOR_ID` (mặc định `ldr-01`) chọn sensor ID dùng cho biểu đồ lịch sử. Chúng không bật API; cần `VITE_HISTORY_API_ENABLED=true` riêng.

| Biến | Route được API client cho phép | Phạm vi UI/service liên quan |
|---|---|---|
| `VITE_DASHBOARD_API_ENABLED` | `GET /api/v1/gateways`, `GET /api/v1/devices`, `GET /api/v1/sensors/latest` | Dashboard snapshot/read. |
| `VITE_HISTORY_API_ENABLED` | `GET /api/v1/sensor-logs`, `GET /api/v1/sensor-history/chart` | Sensor History logs/chart. |
| `VITE_COMMANDS_API_ENABLED` | `POST /api/v1/commands`, `GET /api/v1/commands/{cmd_id}`, `GET /api/v1/command-logs`; đồng thời cho phép GET gateways/devices | Devices & Commands, command reconciliation và Command Log. |
| `VITE_SETTINGS_API_ENABLED` | `GET/PATCH /api/v1/system-settings` | System Settings. |
| `VITE_ALERTS_SUGGESTIONS_API_ENABLED` | `GET /api/v1/alerts`, `GET /api/v1/suggestions`, `POST /api/v1/suggestions/{uuid}/decision` | Alerts và suggestion decisions. |
| `VITE_VOICE_API_ENABLED` | `POST /api/v1/voice-commands` | Voice Backend request. Nếu phải theo dõi command được tạo, bật thêm `VITE_COMMANDS_API_ENABLED`. |
| `VITE_USERS_API_ENABLED` | `GET/POST /api/v1/users`, `PATCH /api/v1/users/{uuid}/role` | User Management; UI chỉ hiện với user `ADMIN`. |
| `VITE_REALTIME_API_ENABLED` | WebSocket `/api/v1/events` | Realtime invalidation sau khi đã đăng nhập. |

Auth endpoints được cho phép trong Backend mode mà không cần feature flag riêng:

- `POST /api/v1/auth/login`
- `GET /api/v1/auth/me`
- `POST /api/v1/auth/logout`

### Thứ tự khuyến nghị khi bật API

Không bật toàn bộ flag cùng lúc. Với mỗi nhóm chức năng:

1. Đối chiếu method, path, query, body và response với OpenAPI/API guide hiện hành.
2. Kiểm tra service adapter và dữ liệu mà component đang sử dụng; không để component tự đoán field hoặc enum.
3. Bật một flag cho môi trường local/test.
4. Kiểm tra loading/empty/error, 401/403/409/422/429, timeout và dữ liệu thiếu/null.
5. Chỉ bật flag trên môi trường demo/deploy sau khi luồng trình duyệt thực tế đã được kiểm thử.

**Không dùng `VITE_API_INTEGRATION_READY` làm công tắc tích hợp.** Biến này có thể còn nằm trong `.env.example` cũ, nhưng `src/api/client.js` hiện không đọc biến đó. Cơ chế hiện tại là các feature flag theo nhóm ở trên.

## 4. Những nguyên tắc tích hợp quan trọng

- Backend HTTP contract hiện hành là [OpenAPI 1.1.0](../backend/contracts/openapi.json), gồm 20 operations. Các file draft/old baseline không phải nguồn tích hợp hiện tại.
- Không giả định Frontend có API alert acknowledge; contract hiện công bố `GET /api/v1/alerts` và suggestion decision, không có operation acknowledge.
- Settings API dùng `PATCH` với `expected_version`; phải xử lý version conflict `409` và trạng thái `gateway_sync` riêng với trạng thái đã lưu.
- Command `202 Accepted` không có nghĩa thiết bị đã thực thi xong. Cần đọc command state/evidence; khi kết quả chưa xác định không được tự tạo request ID mới để gửi lại một hành động có thể đã dispatch.
- Voice dùng Backend text endpoint. Speech Recognition/Synthesis vẫn chạy ở browser; Voice feature cần Commands flag nếu muốn theo dõi command result.
- Realtime WebSocket chỉ phát invalidation; page/service phải đọc lại snapshot HTTP. Reconnect/resync không phải event replay.
- Auth token Backend là opaque token, chỉ giữ trong memory của tab; không lưu vào `localStorage`/`sessionStorage`.
- Preferences như TTS, language và notifications được lưu local ở browser; chúng không phải Backend System Settings.

## 5. Cấu hình CORS và môi trường

Ví dụ local Frontend chạy ở `http://localhost:5173`; Backend cần cấu hình origin chính xác:

```env
CORS_ORIGINS=["http://localhost:5173"]
```

Khi deploy, bổ sung chính xác origin domain Frontend (ví dụ `https://<project>.vercel.app`). Không dùng wildcard `*`; Backend validator yêu cầu HTTP(S) origin đầy đủ, không có path/query.

Các biến `VITE_*` được đưa vào static bundle khi build. Không đặt password, `DATABASE_URL`, `GATEWAY_CREDENTIAL` hoặc `AI_CREDENTIAL` trong chúng. Thay đổi biến trên Vercel cần một build/deployment mới.

## 6. Vercel deployment

Trong Vercel, chọn monorepo và đặt:

| Setting | Value |
|---|---|
| Root Directory | `src/frontend` |
| Framework Preset | Vite |
| Install Command | `npm ci` |
| Build Command | `npm run build` |
| Output Directory | `dist` |
| Node.js | `22.x`, tối thiểu `22.12.0` |

`vercel.json` cung cấp SPA fallback về `index.html` để các màn hình trong React app vẫn mở được khi truy cập trực tiếp/refresh URL.

## 7. Checklist trước khi bật Backend APIs

- [ ] Backend đang chạy và migrations/bootstrap/catalog đã hoàn tất.
- [ ] `VITE_USE_MOCK_API=false`, `VITE_API_BASE_URL` trỏ đúng Backend.
- [ ] Backend `CORS_ORIGINS` chứa chính xác local/Vercel origin.
- [ ] Auth: login đúng/sai, `/me`, logout, token hết hạn, 401/403.
- [ ] Dashboard: gateway/device state, latest sensor, quality/freshness và trạng thái chưa có dữ liệu.
- [ ] History: time range, chart, logs, pagination/continuation, dữ liệu null/partial và CSV.
- [ ] Commands: admission, 202, command state/evidence, rejected/unknown/timeout và không gửi trùng ngoài ý muốn.
- [ ] Settings: GET/PATCH, `expected_version`, `409`, `gateway_sync` PENDING/SYNCED và quyền ADMIN.
- [ ] Alerts/Suggestions: ACTIVE/RESOLVED, paging, decision confirm/decline và role.
- [ ] Voice: quyền microphone, nhận dạng, Backend response, command follow-up và TTS browser.
- [ ] Users: list/create/change-role, validation, ADMIN restriction và session invalidation.
- [ ] Realtime: authenticate, reconnect, resync và HTTP refresh sau event.
- [ ] Các flag chỉ được bật sau khi nhóm UI tương ứng đạt kiểm thử browser.

## 8. Tài liệu tham khảo

- [Frontend README](README.md)
- [Backend OpenAPI 1.1.0](../backend/contracts/openapi.json)
- [Backend API guide/WebSocket](../backend/contracts/frontend-api-guide.md)
- [Backend ↔ Frontend handoff](../../docs/BACKEND_FE_INTEGRATION_HANDOFF.md)
- [Root SETUP](../../SETUP.md)
