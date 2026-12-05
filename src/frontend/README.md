# Mi-chan – Frontend

Frontend là ứng dụng Web Dashboard của Mi-chan, xây dựng bằng React và Vite. Giao diện cho phép người dùng giám sát môi trường, điều khiển thiết bị, dùng trợ lý giọng nói, xem cảnh báo/lịch sử và cấu hình hệ thống.

> **Chế độ mặc định:** Frontend chạy bằng Mock API (`VITE_USE_MOCK_API=true`). Khi chạy với Backend thật, Auth được hỗ trợ qua `/api/v1/auth/*`; các nhóm API chức năng còn lại được bật độc lập bằng feature flag. Không đồng nghĩa mọi service/page đã được nghiệm thu end-to-end chỉ vì Backend có endpoint tương ứng. Xem [INTEGRATION-STATUS.md](INTEGRATION-STATUS.md).

## 1. Vai trò trong kiến trúc

Frontend thuộc Application Layer. Trình duyệt giao tiếp với Backend qua HTTP API và WebSocket events; không kết nối trực tiếp tới Gateway, Yolo:Bit, Serial, cơ sở dữ liệu hoặc AI service.

```mermaid
flowchart TB
    USER[Người dùng] --> PAGE[Pages]
    PAGE --> COMPONENT[Components]
    PAGE --> SERVICE[Services]
    COMPONENT --> SERVICE
    SERVICE --> CLIENT[API Client]
    CLIENT -->|Mock mode| MOCK[Mock API]
    CLIENT -->|Backend mode| HTTP[HTTP Backend]
    HTTP <-->|Events WebSocket| REALTIME[Realtime Service]
```

Các page không nên tự gọi `fetch()` hoặc phụ thuộc trực tiếp vào schema transport. Service chịu trách nhiệm gom lời gọi API, kiểm tra dữ liệu và chuyển kết quả cho giao diện.

## 2. Các trang và chức năng

Các mục được hiển thị trên Sidebar trong source hiện tại:

| Trang | Mục đích |
|---|---|
| **Dashboard** | Tổng quan Gateway/thiết bị, số đo môi trường mới nhất và các thông tin giám sát. |
| **Devices** | Danh sách thiết bị và giao diện gửi lệnh điều khiển; khi dùng Backend thật, trạng thái cuối phải dựa trên command result/evidence chứ không chỉ dựa vào HTTP response tiếp nhận. |
| **Voice Assistant** | Nhận diện giọng nói qua Web Speech API, hiển thị transcript và kết quả xử lý; dùng Speech Synthesis để đọc phản hồi nếu trình duyệt hỗ trợ. |
| **Alerts** | Xem cảnh báo và đề xuất; quyết định với suggestion qua flow xác nhận/từ chối tương ứng. Backend contract hiện có API list alerts và decisions cho suggestions, không có API acknowledge riêng. |
| **Sensor History** | Xem biểu đồ/nhật ký cảm biến theo khoảng thời gian và xuất dữ liệu CSV. |
| **Command Log** | Xem, tìm kiếm/lọc và xuất CSV lịch sử điều khiển. |
| **User Management** | Quản trị tài khoản/role; chỉ hiển thị khi chạy Backend mode, Users API được bật và user hiện tại có role `ADMIN`. |
| **Settings** | Cấu hình nghiệp vụ hệ thống; các tùy chọn giọng nói và thông báo phía trình duyệt được lưu riêng dưới local preferences. |

`SystemPage.jsx` còn trong source nhưng đang bị ẩn khỏi Sidebar, không được tính là trang hoạt động trong điều hướng mặc định.

## 3. Voice và local preferences

- Speech-to-Text dựa trên `SpeechRecognition` hoặc `webkitSpeechRecognition`, ngôn ngữ mặc định `vi-VN`.
- Hỗ trợ nhận diện giọng nói phụ thuộc browser, OS, microphone và quyền truy cập. Nên thử Chrome/Edge mới; giao diện có xử lý trường hợp không hỗ trợ hoặc chưa được cấp quyền.
- Text nhận diện đi qua `voiceService`. Trong Mock mode, xử lý được mô phỏng; trong Backend mode, Frontend gửi text tới endpoint Voice của Backend khi `VITE_VOICE_API_ENABLED=true`.
- Backend có thể trả command cần theo dõi tiếp; luồng theo dõi kết quả command cũng cần `VITE_COMMANDS_API_ENABLED=true`.
- Text-to-Speech dùng `SpeechSynthesis` của trình duyệt. TTS không phải tính năng phát audio từ Backend.
- Ngôn ngữ giọng nói, bật/tắt TTS và nhóm thông báo được lưu qua `localStorage` bởi `localPreferencesService`; đây không phải sáu system settings được lưu trong Backend.

## 4. Công nghệ

| Công nghệ | Vai trò |
|---|---|
| React 19 | Component và UI state. |
| Vite 8 | Dev server và build. |
| Tailwind CSS 4 | Styling. |
| Recharts 3 | Biểu đồ cảm biến. |
| Web Speech API | Speech Recognition/Speech Synthesis trên trình duyệt. |
| JavaScript ES Modules | Ngôn ngữ và module system. |

Phiên bản cụ thể xem [`package.json`](package.json), [`package-lock.json`](package-lock.json), [`.nvmrc`](.nvmrc) và [`.env.example`](.env.example). `package.json` yêu cầu Node `>=22.12.0`.

## 5. Cấu trúc thư mục

```text
src/frontend/
├── public/                         # Favicon và static assets
├── src/
│   ├── api/
│   │   ├── authEndpoints.js        # Auth routes
│   │   ├── client.js               # Mock/HTTP selection, auth, timeout, allowlist
│   │   ├── endpoints.js            # Route constants; có cả legacy Mock routes
│   │   └── mockApi.js              # Mock handlers và dữ liệu mô phỏng
│   ├── assets/                     # Hình ảnh và asset giao diện
│   ├── components/
│   │   ├── common/                 # Component dùng chung
│   │   ├── icons/                  # Icon components
│   │   └── layout/                 # Header, Sidebar và layout
│   ├── data/mockData.js            # Seed data cho Mock mode
│   ├── hooks/                      # Reusable React hooks
│   ├── pages/                      # Các trang Dashboard/Devices/Voice/...
│   ├── services/                   # Auth, dashboard, command, history, settings,...
│   ├── App.jsx                     # Điều phối page và session
│   ├── App.css
│   ├── index.css
│   └── main.jsx                    # React entry point
├── .env.example
├── INTEGRATION-STATUS.md
├── index.html
├── package.json
├── package-lock.json
├── vercel.json                     # SPA fallback khi deploy Vercel
├── vite.config.js
└── eslint.config.js
```

### Nguyên tắc tổ chức

- `pages/`: tổ chức từng màn hình và state liên quan.
- `components/`: các thành phần UI dùng lại.
- `services/`: API/business adapter cho từng domain.
- `api/client.js`: điểm đi qua chung cho HTTP/Mock, token, timeout, error mapping và feature allowlist.
- `api/mockApi.js`: môi trường mô phỏng độc lập, không phải Backend thật.
- `services/realtimeService.js`: WebSocket event invalidation; page/service đọc lại snapshot HTTP để lấy dữ liệu chuẩn.
- `services/localPreferencesService.js`: lưu các tuỳ chọn giao diện/giọng nói tại browser.

## 6. Cài đặt và chạy local

Mở Terminal tại `src/frontend` (nơi có `package.json`). Cần Node `>=22.12.0` và npm.

```bash
npm ci
```

Có thể tạo file `.env.local` từ `.env.example`:

**Windows PowerShell**

```powershell
Copy-Item .env.example .env.local
```

**macOS / Linux**

```bash
cp .env.example .env.local
```

Để chạy giao diện độc lập, đặt:

```env
VITE_USE_MOCK_API=true
VITE_API_BASE_URL=http://127.0.0.1:8000
VITE_API_TIMEOUT_MS=15000
```

Khởi động Vite:

```bash
npm run dev
```

Mở URL local được hiển thị trong Terminal (mặc định `http://localhost:5173`). Các lệnh kiểm tra/build:

```bash
npm run lint
npm run build
npm run preview
```

Hướng dẫn chạy backend, AI và Gateway ở [SETUP.md](../../SETUP.md).

## 7. Cấu hình API và feature flags

Các biến được đọc tại thời điểm Vite build/dev startup. Hai biến sensor ID là tùy chọn và có thể thêm vào `.env.local` khi catalog Backend dùng ID khác mặc định. Sau khi thay đổi `.env`, cần restart dev server; trên Vercel cần build/deploy lại.

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `VITE_USE_MOCK_API` | `true` nếu không đặt `false` | `true`: dùng Mock API. Chỉ giá trị chính xác `false` mới chuyển sang chế độ Backend. |
| `VITE_API_BASE_URL` | `http://127.0.0.1:8000` | Base URL Backend. |
| `VITE_API_TIMEOUT_MS` | `15000` | Timeout HTTP tính bằng milliseconds; giá trị thực thi tối thiểu 1000 ms. |
| `VITE_HISTORY_DHT_SENSOR_ID` | `dht-01` | Sensor ID dùng cho chuỗi biểu đồ nhiệt độ/độ ẩm trong Sensor History. |
| `VITE_HISTORY_LDR_SENSOR_ID` | `ldr-01` | Sensor ID dùng cho chuỗi biểu đồ ánh sáng trong Sensor History. |
| `VITE_DASHBOARD_API_ENABLED` | `false` | Bật GET gateways, devices, latest sensors. |
| `VITE_HISTORY_API_ENABLED` | `false` | Bật GET sensor logs và chart history. |
| `VITE_COMMANDS_API_ENABLED` | `false` | Bật device reads, command create/read và command logs. |
| `VITE_SETTINGS_API_ENABLED` | `false` | Bật GET/PATCH system settings. |
| `VITE_ALERTS_SUGGESTIONS_API_ENABLED` | `false` | Bật list alerts/suggestions và submit suggestion decision. |
| `VITE_VOICE_API_ENABLED` | `false` | Bật POST voice command tới Backend. |
| `VITE_USERS_API_ENABLED` | `false` | Bật User Management API. UI vẫn yêu cầu ADMIN. |
| `VITE_REALTIME_API_ENABLED` | `false` | Bật WebSocket `/api/v1/events`. |

### Auth và feature gating

Khi `VITE_USE_MOCK_API=false`, Auth routes `/api/v1/auth/login`, `/api/v1/auth/me` và `/api/v1/auth/logout` được API client cho phép mà không cần feature flag riêng. Token opaque của Backend được giữ trong memory của tab, không được ghi vào `localStorage`/`sessionStorage`; refresh trang sẽ yêu cầu đăng nhập lại.

Các nhóm API khác phải bật flag riêng. Khi chưa bật, một số service tiếp tục Mock hoặc trả lỗi `API_FEATURE_NOT_INTEGRATED`/lỗi module tương ứng. Không bật flag cho tới khi endpoint, payload, response schema và luồng browser đã được đối chiếu với [OpenAPI v1.1.0](../backend/contracts/openapi.json) và [API guide](../backend/contracts/frontend-api-guide.md).

**Lưu ý tương thích:** `VITE_API_INTEGRATION_READY` còn xuất hiện trong `.env.example`/tài liệu cũ nhưng không được `src/api/client.js` hiện tại đọc. Cơ chế hiện tại dùng các feature flag liệt kê ở trên; không dùng biến cũ này làm bằng chứng rằng toàn bộ API đã tích hợp.

### Lưu ý về bảo mật

- Không commit `.env`, token hoặc secret.
- Không đặt password, Gateway credential, AI credential hoặc database URL trong biến `VITE_*`; các biến này được đóng gói vào JavaScript phía browser.
- Không lưu session token Backend vào localStorage/sessionStorage nếu chưa thay đổi chính sách xác thực và threat model.
- CORS Backend phải liệt kê origin Frontend chính xác, ví dụ `http://localhost:5173`; không sử dụng wildcard.

## 8. Vercel deployment

Frontend là ứng dụng Vite static. Khi tạo project Vercel:

| Thiết lập | Giá trị |
|---|---|
| Root Directory | `src/frontend` |
| Framework Preset | Vite |
| Install Command | `npm ci` |
| Build Command | `npm run build` |
| Output Directory | `dist` |
| Node.js | `22.x` (tối thiểu `22.12.0`) |

[`vercel.json`](vercel.json) định tuyến URL ứng dụng về `index.html` để hỗ trợ SPA fallback khi mở trực tiếp hoặc refresh.

Environment Variables phải được đặt theo môi trường deploy. Khi dùng Backend thật, cấu hình `VITE_USE_MOCK_API=false`, `VITE_API_BASE_URL` là HTTPS URL của Backend và chỉ bật các feature flag đã được đối chiếu/nghiệm thu. Backend cần thêm domain Vercel vào `CORS_ORIGINS`. Sau khi đổi bất kỳ `VITE_*` nào, cần tạo deployment/build mới.

Xem [INTEGRATION-STATUS.md](INTEGRATION-STATUS.md) để biết checklist trước khi bật API thật.

## 9. Giới hạn và điểm cần lưu ý

- Mock state được mô phỏng ở phía Frontend; không chứng minh phần cứng đã nhận lệnh hoặc dữ liệu đã được lưu vào Backend.
- Các API allowlist trong `api/client.js` và các feature flags là cổng bảo vệ request, không thay thế kiểm thử mapping giữa service và contract. Một page có thể chứa cả thao tác Mock và Backend tùy feature đã bật.
- `VITE_VOICE_API_ENABLED` bật request voice; theo dõi command phát sinh từ voice cần cả `VITE_COMMANDS_API_ENABLED`.
- Realtime WebSocket gửi invalidation/resource updates; nó không phải nguồn dữ liệu snapshot thay cho HTTP.
- Alert contract hiện dùng trạng thái `ACTIVE`/`RESOLVED` và suggestion decision; không giả định có API acknowledge tùy ý.
- Speech Recognition/Synthesis phụ thuộc browser và thiết bị đầu vào/đầu ra.

## 10. Kiểm thử và tài liệu tiếp theo

```bash
npm run lint
npm run build
```

- [INTEGRATION-STATUS.md](INTEGRATION-STATUS.md) – API allowlist, feature flags, triển khai và checklist tích hợp.
- [Backend HTTP OpenAPI contract](../backend/contracts/openapi.json) – contract HTTP chính thức.
- [Backend Frontend API guide](../backend/contracts/frontend-api-guide.md) – query, payload, error, Auth và WebSocket events.
- [Backend ↔ Frontend handoff](../../docs/BACKEND_FE_INTEGRATION_HANDOFF.md) – mapping và lưu ý tích hợp theo giai đoạn.
- [CONTRIBUTING.md](../../CONTRIBUTING.md) – quy trình Git/PR toàn repository.
