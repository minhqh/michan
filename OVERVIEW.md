# Mi-chan – Project Overview

Tài liệu này là điểm bắt đầu để người mới hiểu **Mi-chan gồm những thành phần nào, các thành phần trao đổi với nhau ra sao và nên đọc mã nguồn ở đâu**. Hướng dẫn cài đặt và chạy nằm trong [SETUP.md](SETUP.md); tài liệu chi tiết theo module được liên kết ở cuối trang.

## 1. Mục tiêu sản phẩm

Mi-chan là hệ thống nhà thông minh có Web Dashboard và trợ lý giọng nói tiếng Việt. Hệ thống hướng tới bốn nhóm tác vụ:

1. **Observe:** tiếp nhận dữ liệu cảm biến và trạng thái Gateway/thiết bị; lưu trữ và hiển thị dữ liệu hiện tại, lịch sử.
2. **Control:** tiếp nhận lệnh thủ công hoặc lệnh đã qua xử lý nghiệp vụ; gửi lệnh tới Gateway và theo dõi evidence/receipt trước khi xác nhận kết quả.
3. **Assist:** chuyển văn bản giọng nói sang AI service để nhận diện intent; phân tích lịch sử điều khiển để đưa ra đề xuất tự động hóa.
4. **Notify & automate:** phát hiện sự kiện an ninh, lỗi cảm biến, Gateway offline và điều phối rule/đề xuất theo cấu hình hệ thống.

## 2. Kiến trúc tổng thể

```mermaid
flowchart TB
    subgraph Application[Application layer]
        USER[Người dùng]
        FE[React Web Dashboard]
        USER --> FE
    end

    subgraph Cloud[Cloud / Server layer]
        BE[FastAPI Backend]
        DB[(Application DB<br/>SQLite hoặc PostgreSQL)]
        AI[FastAPI AI Service<br/>NLP + Recommender]
        BE <--> DB
        BE <-->|HTTP| AI
    end

    subgraph Edge[Edge / IoT layer]
        GW[Python IoT Gateway]
        LEDGER[(SQLite WAL Ledger)]
        FW[Yolo:Bit Firmware]
        IO[Cảm biến và cơ cấu chấp hành]
        GW <--> LEDGER
        GW <-->|Serial UART<br/>JSON + CRC-8| FW
        FW <--> IO
    end

    FE <-->|HTTP API| BE
    FE <-->|WebSocket events| BE
    BE <-->|Authenticated WebSocket<br/>Gateway protocol v3| GW
```

### Kênh giao tiếp

| Kết nối | Giao thức | Mục đích |
|---|---|---|
| Browser ↔ Backend | HTTP REST `/api/v1` | Đăng nhập, đọc dữ liệu, gửi lệnh, settings, alerts và các nghiệp vụ được công bố. |
| Browser ↔ Backend | WebSocket `/api/v1/events` | Nhận thông báo resource thay đổi; Frontend đọc lại snapshot qua HTTP. |
| Backend ↔ Gateway | WebSocket `/ws/v1/gateway` | Heartbeat, telemetry, đồng bộ settings/control, command và evidence/receipt. |
| Backend ↔ AI Service | HTTP `/nlp`, `/recommend` | Phân loại intent và tạo đề xuất tự động hóa. |
| Gateway ↔ Yolo:Bit | Serial UART, 115200 8N1 | Truyền frame JSON có CRC-8 và nhận phản hồi firmware. |

Frontend không kết nối trực tiếp tới cơ sở dữ liệu, AI service, MQTT broker hoặc cổng Serial. AI service không gửi lệnh tới Gateway; Backend giữ quyền kiểm tra, xác nhận và điều phối hành động.

## 3. Trách nhiệm từng phân hệ

### 3.1 Frontend

React/Vite cung cấp Dashboard, Devices, Voice Assistant, Alerts, Sensor History, Command Log, Settings và User Management (phụ thuộc cấu hình/quyền). Cấu trúc chính là `pages → services → api/client`; API client phân luồng Mock API và HTTP Backend, có allowlist/feature flag cho từng nhóm chức năng.

- [README và hướng dẫn phát triển Frontend](src/frontend/README.md)
- [Trạng thái tích hợp FE/BE, biến môi trường và deploy](src/frontend/INTEGRATION-STATUS.md)

**Lưu ý:** `VITE_USE_MOCK_API=true` là chế độ mặc định. Khi chuyển sang Backend thật, từng nhóm API phải được bật bằng feature flag tương ứng và cần kiểm tra mapping request/response cùng luồng trình duyệt; không suy luận rằng tất cả màn hình đã tích hợp chỉ từ việc Backend có endpoint.

### 3.2 Backend

Backend FastAPI là nơi xử lý xác thực/phân quyền, trạng thái settings, catalog và telemetry, command lifecycle, voice command, automation, suggestions, alerts và WebSocket events. Application DB hỗ trợ SQLite dạng file hoặc PostgreSQL. Runtime hiện được thiết kế cho một process/một worker vì authority/connection state được quản lý trong bộ nhớ tiến trình.

- [Backend module README](src/backend/michan_backend/README.md)
- [Backend overview, module map và các luồng xuyên module](docs/BACKEND_OVERVIEW.md)
- [HTTP OpenAPI contract được công bố](src/backend/contracts/openapi.json) – version `1.1.0`, 20 operations.
- [API guide và WebSocket cho Frontend](src/backend/contracts/frontend-api-guide.md)

### 3.3 Core AI

AI service chạy độc lập bằng FastAPI và cung cấp:

- `POST /nlp`: phân loại văn bản tiếng Việt thành intent cùng confidence.
- `POST /recommend`: phân tích lịch sử lệnh và tạo đề xuất theo mẫu thời gian/tần suất/liên kết hành động.

Các model/artifact được nạp trong AI service. AI không tự điều khiển thiết bị; Backend quyết định có chấp nhận kết quả, yêu cầu xác nhận và thực thi hay không.

- [Core AI entry point](src/core-ai/README.md)
- [AI service setup/API](src/core-ai/michan-ai/README.md)
- [NLP Classifier](src/core-ai/michan-ai/src/classifier/README.md)
- [Recommender](src/core-ai/michan-ai/src/recommender/README.md)
- [AI ↔ Backend integration notes](src/core-ai/michan-ai/docs/AI_BACKEND_INTEGRATION.md)

### 3.4 Hardware & IoT Gateway

Hardware gồm firmware MicroPython cho Yolo:Bit, Python Gateway chạy trên máy tính/edge host, lớp Serial protocol và simulator. Thiết kế phần cứng trong tài liệu hiện tại sử dụng cảm biến DHT20, LDR, cảm biến siêu âm được ánh xạ thành trạng thái cửa; cơ cấu chấp hành gồm quạt, servo, LED RGB và buzzer. Gateway duy trì SQLite ledger để lưu trạng thái/buffer bền vững và kết nối Backend qua WebSocket.

- [Hardware, firmware, Gateway, protocol, simulator và hướng dẫn nạp mạch](src/hardware/README.md)
- [Hardware architecture specification](docs/HARDWARE_ARCHITECTURE_SPEC.md)
- [Backend ↔ Hardware integration handoff](docs/BACKEND_HW_INTEGRATION.md)

## 4. Các luồng nghiệp vụ chính

### Telemetry và Dashboard

`Sensor → Yolo:Bit → Serial → Gateway → WebSocket → Backend → Application DB → HTTP snapshot → Frontend`.

Gateway có cơ chế buffer/replay khi mất kết nối. Backend kiểm tra tính hợp lệ, timestamp, freshness và chất lượng số đo trước khi cập nhật trạng thái hiện tại hoặc dùng dữ liệu cho rule; lịch sử đo được lưu riêng.

### Điều khiển thiết bị

`User/Voice/Automation → Frontend hoặc Backend producer → command admission → Gateway → Serial → Firmware → ACK/evidence → Backend → Frontend`.

HTTP `202 Accepted` chỉ cho biết Backend đã tiếp nhận/yêu cầu xử lý, không tự nó chứng minh thiết bị đã thực thi thành công. Kết quả cần dựa trên command state và evidence theo contract.

### Voice và AI

Trình duyệt nhận dạng giọng nói qua Web Speech API (nếu được hỗ trợ), sau đó gửi văn bản tới Backend. Backend gọi NLP service để phân loại intent hoặc sử dụng fallback theo quy tắc khi AI không khả dụng. Backend mới quyết định đọc trạng thái môi trường hay tạo command. Speech synthesis/TTS được thực hiện ở trình duyệt.

### Alerts và automation

Telemetry, trạng thái cửa/Away, lỗi cảm biến và liveness Gateway có thể tạo alerts. Rule/AI recommendation đi qua Backend; một số hành động (đặc biệt liên quan đến cửa) cần xác nhận người dùng theo policy. Recommender tạo đề xuất, không tự thực thi.

### Realtime UI

Backend WebSocket events thông báo nhóm tài nguyên thay đổi. Frontend dùng event để invalidate/refresh dữ liệu HTTP; event channel không thay thế API snapshot hay là một lịch sử sự kiện có thể replay.

## 5. Dữ liệu và trạng thái lưu trữ

| Nơi lưu | Dữ liệu | Ghi chú |
|---|---|---|
| Backend DB | User/session, settings, catalog, sensor logs, commands, suggestions, alerts và các ledger nghiệp vụ | Mặc định local trong `.env.example` là SQLite file; PostgreSQL cũng được hỗ trợ. |
| Gateway `ledger.db` | Trạng thái bền vững của Gateway, telemetry buffer và dữ liệu điều khiển cần phục hồi | SQLite WAL; giữ cùng ledger identity khi restart/reconnect. |
| AI service | Model artifact trong `models/` được nạp vào RAM | Dataset và reports nằm trong package AI; không thay DB nghiệp vụ của Backend. |
| Browser | Local preferences như ngôn ngữ giọng nói, TTS và nhóm thông báo | Lưu trong `localStorage`; session token Backend giữ trong bộ nhớ trang, refresh sẽ yêu cầu đăng nhập lại. |
| Frontend Mock API | Trạng thái dữ liệu giả lập khi bật Mock mode | Không phải dữ liệu thiết bị thật hoặc kho dữ liệu bền vững. |

## 6. Repository map

```text
michan/
├── README.md                         # Giới thiệu ngắn và đường dẫn tài liệu
├── OVERVIEW.md                       # Tổng quan kiến trúc toàn dự án (file này)
├── SETUP.md                          # Cài đặt/chạy toàn bộ phân hệ
├── LICENSE                           # MIT License
├── CONTRIBUTING.md                   # Quy trình làm việc Git
├── docs/                             # Kiến trúc, API/FE/HW/AI handoff và tài liệu tích hợp
├── src/
│   ├── frontend/                     # React + Vite Web Dashboard
│   ├── backend/                      # FastAPI application và OpenAPI contract
│   ├── core-ai/michan-ai/             # NLP + Recommender API, models, data, tests
│   └── hardware/                     # Yolo:Bit firmware, Gateway, simulator, tests
├── scripts/                          # Công cụ hỗ trợ repository
└── latex/                            # Mã nguồn và PDF báo cáo đồ án
```

## 7. Lộ trình đọc tài liệu

| Bạn cần tìm hiểu | Đọc tài liệu |
|---|---|
| Chạy sản phẩm lần đầu | [SETUP.md](SETUP.md) |
| Hiểu toàn bộ kiến trúc | [README.md](README.md) → [OVERVIEW.md](OVERVIEW.md) |
| Hiểu API Backend và data flow | [Backend overview](docs/BACKEND_OVERVIEW.md) → [Backend module README](src/backend/michan_backend/README.md) |
| Làm việc với Frontend | [Frontend README](src/frontend/README.md) → [Integration status](src/frontend/INTEGRATION-STATUS.md) |
| Làm việc với NLP/Recommender | [AI service README](src/core-ai/michan-ai/README.md) |
| Làm việc với firmware/Gateway | [Hardware README](src/hardware/README.md) |
| Tra cứu biên tích hợp | [docs/README.md](docs/README.md) |

## 8. Phạm vi và lưu ý khi nghiệm thu

- OpenAPI HTTP `1.1.0` là contract Backend được công bố trong `src/backend/contracts/openapi.json`; WebSocket Gateway và AI có tài liệu/protocol riêng, không tự động được bao phủ bởi việc công bố HTTP contract.
- Frontend mặc định chạy Mock. Các feature flag API thật phải được cấu hình và kiểm thử tương ứng; tài liệu [INTEGRATION-STATUS](src/frontend/INTEGRATION-STATUS.md) ghi rõ trạng thái theo mã nguồn.
- Bộ test mô phỏng/peer kiểm thử giúp xác minh logic ở ranh giới phần mềm nhưng không thay thế nghiệm thu trên board, sensor, actuator và môi trường triển khai thật.
- Các tài liệu `HANDOFF`, `SPEC` và `IMPLEMENTATION` là tài liệu kỹ thuật/bàn giao theo từng giai đoạn. Với contract đang chạy, ưu tiên `openapi.json`, API guide và README module hiện hành.

---

**Mi-chan – Smart Home Assistant | Interdisciplinary Project**
