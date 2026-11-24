# Mi-chan – Frontend

Ứng dụng Web Dashboard cho dự án **Trợ lý ảo Mi-chan – Nhà thông minh**, cung cấp giao diện giám sát môi trường, điều khiển thiết bị, tương tác bằng giọng nói tiếng Việt và quản lý lịch sử/cảnh báo/cấu hình hệ thống.

> **Trạng thái hiện tại:** Frontend đã được tổ chức theo mô hình `pages → services → apiClient`. Mặc định ứng dụng sử dụng **Mock API** để phát triển và kiểm thử độc lập. Nhóm Auth đã được nối theo shared OpenAPI baseline của Backend; các API chức năng còn lại chỉ được bật sau khi Backend phát hành contract tích hợp cuối và FE cập nhật adapters tương ứng. Xem [INTEGRATION-STATUS.md](./INTEGRATION-STATUS.md).

---

## 1. Vai trò trong kiến trúc Mi-chan

Frontend thuộc lớp **Application Layer**. Ứng dụng giao tiếp với Backend thông qua HTTP API; trình duyệt không kết nối trực tiếp tới Microbit, MQTT Broker hoặc cơ sở dữ liệu.

Luồng tổng quát:

```text
Người dùng
    │
    ▼
React Web Dashboard
    │
    ▼
Pages / Components
    │
    ▼
Services
    │
    ▼
API Client
    ├── Mock API (mặc định)
    └── HTTP Backend (khi cấu hình)
```

Trong kiến trúc tổng thể, Backend/Gateway chịu trách nhiệm xử lý nghiệp vụ và giao tiếp với các lớp IoT/Hardware. Frontend chỉ gửi yêu cầu và hiển thị dữ liệu/kết quả do lớp dịch vụ trả về.

## 2. Chức năng

| Trang | Chức năng chính |
|---|---|
| **Dashboard** | Hiển thị nhiệt độ, độ ẩm, ánh sáng, biểu đồ môi trường và trạng thái thiết bị. |
| **Devices** | Theo dõi và gửi lệnh điều khiển quạt, cửa và đèn cảnh báo. |
| **Voice Assistant** | Nhận diện câu lệnh tiếng Việt bằng Web Speech API, gửi nội dung nhận diện đến `voiceService`, hiển thị intent/kết quả và phản hồi bằng TTS. |
| **Alerts** | Hiển thị cảnh báo, lọc theo trạng thái, xác nhận cảnh báo và chấp nhận/từ chối đề xuất điều khiển thiết bị. |
| **Sensor History** | Xem biểu đồ và nhật ký cảm biến theo khoảng thời gian; hỗ trợ xuất CSV. |
| **Command Log** | Xem, tìm kiếm, lọc và xuất CSV lịch sử lệnh; ghi nhận các nguồn lệnh như Manual, Voice và Alert. |
| **Settings** | Cấu hình Home/Away Mode, ngưỡng nhiệt độ, ngôn ngữ nhận diện, TTS và các nhóm thông báo. |
| **System Status** | Có component `SystemPage.jsx` trong source. Trang hiện đang tạm ẩn khỏi điều hướng trong `App.jsx`, chưa được tính là chức năng đang hoạt động trên giao diện. |

### Voice Assistant

- Speech-to-Text sử dụng `SpeechRecognition` hoặc `webkitSpeechRecognition` nếu trình duyệt cung cấp.
- Ngôn ngữ nhận diện được cấu hình là `vi-VN`.
- Text sau nhận diện được gửi qua `voiceService.processCommand()`.
- Tại chế độ Mock API, việc phân loại intent và thực thi lệnh được mô phỏng trong `mockApi.js`; đây chưa phải mô hình NLP chạy trên Backend.
- Text-to-Speech sử dụng `SpeechSynthesis`.
- Tùy chọn `voice.ttsEnabled` trong Settings điều khiển cả phản hồi tự động và nút **Phát lại phản hồi** trên Voice Assistant.

> Khả năng Speech Recognition phụ thuộc trình duyệt, hệ điều hành, quyền microphone và dịch vụ nhận diện mà trình duyệt sử dụng. Giao diện có xử lý trường hợp trình duyệt không hỗ trợ hoặc người dùng chưa cấp quyền microphone.

## 3. Công nghệ sử dụng

| Công nghệ | Vai trò |
|---|---|
| React 19 | Xây dựng giao diện theo component và quản lý trạng thái. |
| Vite 8 | Công cụ phát triển và build ứng dụng. |
| Tailwind CSS 4 | Thiết kế giao diện. |
| Recharts 3 | Biểu đồ dữ liệu cảm biến. |
| Web Speech API | Speech Recognition và Speech Synthesis trên trình duyệt. |
| JavaScript ES Modules | Ngôn ngữ và hệ thống module của ứng dụng. |

Các phiên bản package cụ thể được quản lý trong `package.json` và `package-lock.json`.

## 4. Cấu trúc thư mục

```text
frontend/
├── public/                       # Tài nguyên tĩnh
├── src/
│   ├── api/
│   │   ├── client.js             # Chọn Mock API hoặc HTTP Backend
│   │   ├── endpoints.js          # Khai báo các endpoint đề xuất
│   │   └── mockApi.js            # Mô phỏng phản hồi và trạng thái API
│   │
│   ├── assets/                   # Hình ảnh, SVG và tài nguyên giao diện
│   │
│   ├── components/
│   │   ├── common/               # Component dùng chung
│   │   ├── icons/                # Icon
│   │   └── layout/               # Header, Sidebar và layout
│   │
│   ├── data/
│   │   └── mockData.js           # Dữ liệu mẫu ban đầu
│   │
│   ├── pages/                    # Các trang chức năng
│   │   ├── DashboardPage.jsx
│   │   ├── DevicesPage.jsx
│   │   ├── VoicePage.jsx
│   │   ├── AlertsPage.jsx
│   │   ├── HistoryPage.jsx
│   │   ├── CommandHistoryPage.jsx
│   │   ├── SettingsPage.jsx
│   │   └── SystemPage.jsx
│   │
│   ├── services/                 # Lớp nghiệp vụ/gọi API
│   │   ├── sensorService.js
│   │   ├── deviceService.js
│   │   ├── voiceService.js
│   │   ├── alertService.js
│   │   ├── historyService.js
│   │   ├── commandHistoryService.js
│   │   └── settingsService.js
│   │
│   ├── App.jsx                   # Điều phối trang và Sidebar
│   ├── App.css
│   ├── index.css
│   └── main.jsx                  # Điểm khởi chạy React
│
├── .env.example                  # Mẫu biến môi trường
├── index.html
├── package.json
├── package-lock.json
├── vite.config.js
├── eslint.config.js
└── README.md
```

**Nguyên tắc tổ chức code:**

- `pages/` chịu trách nhiệm hiển thị trang và quản lý trạng thái giao diện.
- `services/` đóng gói nghiệp vụ và lời gọi API theo từng nhóm chức năng.
- `api/client.js` quyết định sử dụng Mock API hay gửi HTTP request.
- `api/mockApi.js` mô phỏng phản hồi Backend để Frontend có thể phát triển trước khi Backend hoàn tất.
- `data/mockData.js` chứa dữ liệu mẫu ban đầu; trạng thái mô phỏng có thể được quản lý tiếp trong `mockApi.js`.

## 5. Yêu cầu môi trường

- Node.js và npm tương thích với các phiên bản package trong `package.json`.
- Trình duyệt hiện đại. Nên sử dụng phiên bản Chrome hoặc Edge mới để kiểm thử Speech Recognition.
- Microphone và quyền truy cập microphone của trình duyệt nếu kiểm thử Voice Assistant.

Không cần cài đặt `node_modules` hoặc đưa thư mục này lên Git. Mỗi thành viên cài dependencies tại máy của mình theo hướng dẫn bên dưới.

## 6. Cài đặt và chạy dự án

Mở Terminal tại **thư mục Frontend** (thư mục chứa `package.json`).

### Bước 1 – Cài dependencies

Khuyến nghị dùng `npm ci` khi repository có `package-lock.json`:

```bash
npm ci
```

Nếu đang thiết lập dự án lần đầu và chưa có lockfile, có thể dùng:

```bash
npm install
```

### Bước 2 – Tạo file môi trường

macOS/Linux:

```bash
cp .env.example .env
```

Windows PowerShell:

```powershell
Copy-Item .env.example .env
```

### Bước 3 – Kiểm tra cấu hình `.env`

```env
VITE_USE_MOCK_API=true
VITE_API_BASE_URL=http://localhost:3000
```

### Bước 4 – Khởi chạy môi trường phát triển

```bash
npm run dev
```

Mở URL local được Vite hiển thị trong Terminal (thông thường là `http://localhost:5173`).

### Bước 5 – Kiểm tra build và lint

```bash
npm run build
npm run lint
```

Có thể xem thử bản build bằng:

```bash
npm run preview
```

## 7. Biến môi trường

| Biến | Giá trị mẫu | Ý nghĩa |
|---|---|---|
| `VITE_USE_MOCK_API` | `true` | Dùng Mock API. Mọi giá trị khác `"false"` cũng được xử lý là bật Mock API. |
| `VITE_API_BASE_URL` | `http://localhost:3000` | Địa chỉ gốc của Backend khi dùng HTTP API. |

### Chuyển từ Mock API sang Backend

Khi Backend đã sẵn sàng và hai nhóm thống nhất endpoint/response:

```env
VITE_USE_MOCK_API=false
VITE_API_BASE_URL=http://localhost:3000
```

Sau khi thay đổi `.env`, cần khởi động lại Vite dev server để nạp lại biến môi trường.

> Không đưa file `.env` thật lên Git. Chỉ commit `.env.example`; không đặt mật khẩu, token, API key hoặc thông tin nhạy cảm trong biến `VITE_*`, vì các biến này được đưa vào bundle phía trình duyệt.

## 8. API contract dự kiến

Các endpoint dưới đây được khai báo trong `src/api/endpoints.js` và được gọi thông qua các service. Đây là **contract đề xuất từ phía Frontend**, chưa mặc định là API đã được Backend triển khai. Nhóm cần thống nhất method, query, payload và response trước khi chuyển `VITE_USE_MOCK_API=false`.

| Chức năng | Method | Endpoint |
|---|---|---|
| Dữ liệu cảm biến hiện tại | GET | `/api/sensors/current` |
| Lịch sử cảm biến | GET | `/api/sensors/history?range={range}` |
| Nhật ký cảm biến | GET | `/api/sensors/logs?range={range}` |
| Danh sách thiết bị | GET | `/api/devices` |
| Chi tiết thiết bị | GET | `/api/devices/{deviceId}` |
| Gửi lệnh điều khiển | POST | `/api/devices/{deviceId}/command` |
| Xử lý câu lệnh giọng nói | POST | `/api/voice-command` |
| Lịch sử lệnh | GET | `/api/commands/history` |
| Danh sách cảnh báo | GET | `/api/alerts?status={status}` |
| Xác nhận cảnh báo | POST | `/api/alerts/{alertId}/acknowledge` |
| Lấy cấu hình | GET | `/api/settings` |
| Cập nhật cấu hình | PUT | `/api/settings` |

Một số payload dự kiến:

**Gửi lệnh thiết bị**

```json
{
  "action": "turn_on",
  "source": "manual"
}
```

Các action phụ thuộc thiết bị, ví dụ:

- `fan`: `turn_on`, `turn_off`
- `door`: `open`, `close`
- `warning_led`: `turn_on`, `turn_off`

**Gửi câu lệnh giọng nói**

```json
{
  "text": "Bật quạt giúp tôi"
}
```

**Cập nhật Settings**

```json
{
  "operationMode": "home",
  "temperatureThreshold": 32,
  "voice": {
    "language": "vi-VN",
    "ttsEnabled": true
  },
  "notifications": {
    "temperatureAlerts": true,
    "securityEvents": true,
    "deviceOffline": true,
    "aiRecommendations": true
  }
}
```

Response thực tế cần được thống nhất với Backend. Frontend hiện đang sử dụng response dạng bao gồm `success` và `data` trong Mock API.

## 9. Dữ liệu Mock và giới hạn hiện tại

- Mock API mô phỏng dữ liệu cảm biến, thiết bị, cảnh báo, lịch sử lệnh và Settings.
- Một số thao tác thay đổi trạng thái được giữ trong bộ nhớ JavaScript khi ứng dụng đang chạy.
- Dữ liệu mô phỏng trong bộ nhớ sẽ trở về trạng thái khởi tạo khi tải lại toàn bộ trang hoặc khởi động lại ứng dụng.
- Intent và confidence trong Mock API được xác định bằng logic mô phỏng, không phải kết quả dự đoán từ mô hình NLP thực tế.
- Frontend chưa kết nối trực tiếp Microbit, MQTT, Gateway hoặc Database.
- Chưa có cam kết rằng dữ liệu Mock phản ánh trạng thái phần cứng thật.

## 10. Kiểm thử chức năng đề xuất

Sau khi chạy ứng dụng, nên kiểm tra các luồng liên trang sau:

| Luồng | Thao tác | Kết quả mong đợi |
|---|---|---|
| Manual control | Điều khiển thiết bị trong Devices | Dashboard cập nhật trạng thái; Command Log ghi nhận lệnh. |
| Voice control | Nói câu lệnh bật/tắt thiết bị | Hiển thị transcript, intent và kết quả; trạng thái thiết bị cập nhật; Command Log ghi nhận lệnh. |
| TTS Settings | Tắt TTS, lưu cấu hình rồi sang Voice Assistant | Không tự đọc phản hồi và nút Phát lại bị vô hiệu hóa. |
| TTS Settings | Bật lại TTS và lưu | Có thể tự đọc và phát lại phản hồi. |
| Alerts | Xác nhận một cảnh báo | Danh sách và badge số cảnh báo chưa xử lý được cập nhật. |
| Alert recommendation | Chấp nhận đề xuất điều khiển | Gửi lệnh thiết bị và cập nhật trạng thái cảnh báo. |
| Sensor History | Đổi khoảng thời gian, tải lại, xuất CSV | Giao diện cập nhật theo response của service; tải được CSV. |
| Command Log | Tìm kiếm, lọc và xuất CSV | Hiển thị các bản ghi phù hợp với điều kiện lọc. |
| Settings | Thay đổi và lưu cấu hình | Hiển thị kết quả lưu; các trang liên quan sử dụng cấu hình mới. |

## 11. Xử lý một số lỗi thường gặp

**Không chạy được `npm run dev`**

- Kiểm tra Terminal đang ở đúng thư mục có `package.json`.
- Chạy lại `npm ci`.
- Kiểm tra thông báo lỗi và phiên bản Node.js/npm.

**Không gọi được Backend**

- Kiểm tra `VITE_USE_MOCK_API` trong `.env`.
- Nếu đặt là `false`, kiểm tra `VITE_API_BASE_URL` và Backend có đang chạy hay không.
- Đối chiếu endpoint, payload và response với Backend.
- Nếu chỉ muốn chạy giao diện độc lập, đặt `VITE_USE_MOCK_API=true`.

**Microphone không hoạt động**

- Kiểm tra trình duyệt có hỗ trợ Speech Recognition không.
- Cấp quyền microphone cho trang web.
- Kiểm tra microphone hệ điều hành và thiết bị đầu vào.
- Thử Chrome hoặc Edge phiên bản mới.

**Settings hoặc trạng thái thiết bị trở về mặc định sau khi refresh**

Đây là giới hạn hiện tại của Mock API vì dữ liệu mô phỏng được giữ trong bộ nhớ. Khi Backend và cơ sở dữ liệu được tích hợp, dữ liệu mới có thể được lưu bền vững theo thiết kế của Backend.

## 12. Quy tắc đóng góp

- Tuân thủ quy tắc commit, branch, Pull Request và review được quy định trong `CONTRIBUTE.md` ở repository gốc.
- Không commit `node_modules/`, `dist/`, file `.env` hoặc thông tin bí mật.
- Khi bổ sung API, cập nhật endpoint và adapter/service tương ứng; tránh gọi `fetch()` trực tiếp rải rác trong các page.
- Chỉ đặt `VITE_API_INTEGRATION_READY=true` sau khi Backend promote contract cuối và FE hoàn tất mapping; nếu chưa, API client chủ động chặn request chức năng thay vì gọi endpoint draft.
- Token phiên Backend chỉ lưu trong bộ nhớ trang; không chuyển token sang localStorage/sessionStorage nếu không thay đổi chính sách Auth với Backend.
- Khi thay đổi response/payload, thống nhất với nhóm Backend và cập nhật contract/tài liệu.
- Giữ dữ liệu Mock tách biệt khỏi UI để có thể chuyển sang HTTP Backend mà không phải viết lại các page.

## 13. Tích hợp Backend và triển khai Vercel

- [INTEGRATION-STATUS.md](./INTEGRATION-STATUS.md): trạng thái phần đã chuẩn bị, biến môi trường, checklist API contract và hướng dẫn cấu hình Vercel.
- `vercel.json` cung cấp SPA fallback để các URL nội bộ của React vẫn hoạt động khi refresh.
- Dùng Node.js `>=22.12` (xem `.nvmrc` và `package.json`).

---

**Mi-chan – Smart Home Assistant**  
Frontend module – React, Vite, Tailwind CSS, Recharts và Web Speech API.
