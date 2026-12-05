# Backend Mi-chan Overview

Backend điều phối giữa **người dùng, Gateway và dịch vụ NLP**: nhận dữ liệu, quyết định hành động, lưu kết quả và cập nhật Dashboard. Trang này mô tả phạm vi source hiện có; chi tiết vận hành nằm trong [README backend](../src/backend/michan_backend/README.md).

## 1. Features

| Feature | Phạm vi hiện có |
| --- | --- |
| Identity & Access | Bootstrap Admin, đăng nhập/đăng xuất, phân quyền và quản lý tài khoản. |
| System Settings | Lưu Suggest/Auto, ngưỡng nhiệt độ, Away mode và thời hạn liên quan; đồng bộ cấu hình Gateway bằng version/receipt. |
| Dashboard & History | Catalog, trạng thái xác nhận, số đo mới nhất, chất lượng dữ liệu và lịch sử cảm biến. |
| Gateway Connectivity | WebSocket xác thực, heartbeat, xử lý số đo và dữ liệu gửi bù, đồng bộ cấu hình. |
| Device Control | Nhận lệnh web và các producer nội bộ; admission, dispatch, ACK/evidence, recovery và lịch sử lệnh. |
| Voice Commands | Nhận text từ FE, gọi NLP lấy ý định hoặc fallback khi dịch vụ không khả dụng; điều khiển thiết bị hoặc đọc môi trường. |
| Automation & Suggestions | Rule nhiệt độ, Suggest/Auto, xác nhận/từ chối/hết hạn gợi ý và khóa tự động hóa theo thiết bị. |
| Security & Alerts | SECURITY, SENSOR_FAULT, GATEWAY_OFFLINE; đồng bộ yêu cầu âm thanh/LED qua Gateway v3. |
| Frontend Realtime Updates | WebSocket báo nhóm dữ liệu đã đổi để FE đọc lại snapshot HTTP. |
| Recommender | Push lịch sử nội bộ mỗi 5 phút; lưu lịch tương lai và scenario nhóm. Không có API lịch sử riêng cho AI. [Chi tiết tích hợp](BACKEND_AI_INTEGRATION.md). |

[HTTP OpenAPI chính thức 1.1.0](../src/backend/contracts/openapi.json) đã PUBLISHED, khớp 20 operations runtime và thay baseline 12 operations theo quyết định người dùng. Candidate core đã SUPERSEDED. Review FE/HW/AI và nghiệm thu tích hợp vẫn pending; Gateway/AI contract không được promote. Các nguồn command `HW_BUTTON`, `OFFLINE_RULE`, `SECURITY` chưa có đầy đủ ingress trong backend.

FE hiện có API client, Auth adapter, service adapters và feature flags riêng cho Dashboard, History, Commands, Settings, Alerts/Suggestions, Voice, Users và Realtime. Mặc định Frontend vẫn chạy Mock API; mỗi nhóm chỉ gọi Backend khi được bật, và cần kiểm thử browser/mapping tương ứng trước khi triển khai. Đội FE dùng [API guide hiện hành](../src/backend/contracts/frontend-api-guide.md) cùng OpenAPI chính thức; [bảng bàn giao FE/mock và chạy local](BACKEND_FE_INTEGRATION_HANDOFF.md) giữ các khác biệt theo giai đoạn. Offline execution/ingress và Gateway v4 ngoài phạm vi bàn giao này.

## 2. Overall Architecture

```mermaid
flowchart LR
    FE["Frontend"] <-->|HTTP / WebSocket| BE["Backend FastAPI"]
    BE <-->|WebSocket| GW["Gateway"]
    GW -.->|Tích hợp phần cứng cần nghiệm thu| HW["Microbit và thiết bị"]
    BE <-->|HTTP: text / intent| AI["NLP service"]
    BE <--> DB[("SQLite / PostgreSQL")]
```

Backend chạy một tiến trình, một worker; AI chạy process/environment riêng. Có kiểm chứng loopback bằng artifact AI thật và peer Gateway mô phỏng; chưa chứng nhận firmware, âm thanh hoặc UAT thật.

## 3. Main Flows

- **Giám sát:** cảm biến → Gateway → backend kiểm tra và lưu → Dashboard. Dữ liệu hợp lệ, mới và còn hạn mới cập nhật hiện tại/kích hoạt rule; dữ liệu gửi bù bổ sung lịch sử, dữ liệu trùng không lưu thêm.
- **Điều khiển:** nút bấm trên web hoặc text giọng nói → kiểm quyền/nhận diện → tạo lệnh → Gateway → evidence → cập nhật kết quả và FE. HTTP 202 chưa phải thành công; timeout sau dispatch marker thành `UNKNOWN`. Recovery query kết quả, không gửi lại execution. Hỏi môi trường chỉ đọc dữ liệu tại backend.
- **Tự động hóa:** rule nhiệt độ giữ semantics cũ. TIME_AUTOMATION đến giờ mới qua Suggest/Auto; cửa và requires_confirmation luôn chờ xác nhận. ACTION_SCENARIO xác nhận cả nhóm, mỗi action tối đa một command. Admission nhóm atomic, execution thiết bị độc lập.
- **Ưu tiên:** thao tác thủ công trực tiếp khóa tự động hóa thông thường 30 phút trên đúng thiết bị; xác nhận gợi ý chỉ tạo khóa khi tùy chọn bật. Nháy LED cảnh báo ưu tiên hơn điều khiển LED thông thường.
- **An ninh và mất kết nối:** mẫu cửa mở mới, hợp lệ khi Away bật tạo SECURITY và yêu cầu alarm; Gateway mất kết nối tạo cảnh báo liveness. Reconnect hỗ trợ gửi bù và đồng bộ cấu hình/control/alarm. Rule chạy offline trên phần cứng là ranh giới tích hợp riêng, chưa được chuỗi commit này nghiệm thu. Receipt alarm mô phỏng không chứng minh thiết bị đã phát âm thanh; `hardware_verified` vẫn false.
- **AI lỗi:** NLP không khả dụng/response sai mới dùng fallback; UNKNOWN hoặc confidence dưới 0,6 bị từ chối. Recommender lỗi chỉ bỏ lượt, tiếp tục cadence; không tạo hành động thay thế hoặc replay execution.

## 4. ERD

Sơ đồ rút gọn các thực thể nghiệp vụ và quan hệ chính; các ledger/control/receipt chi tiết nằm trong README từng module.

```mermaid
erDiagram
    Users ||--o{ Sessions : "đăng nhập"
    Users ||--o| Settings : "người sửa gần nhất"
    Gateway ||--o{ Devices : "quản lý"
    Gateway ||--o{ Sensors : "quản lý"
    Devices ||--o| DeviceStatus : "trạng thái xác nhận"
    Sensors ||--o{ SensorLogs : "lịch sử đo"
    Users o|--o{ Commands : "người yêu cầu"
    Devices ||--o{ Commands : "lệnh điều khiển"
    Devices ||--o{ Suggestions : "gợi ý hành động"
    Suggestions o|--o| Commands : "tối đa một lệnh"
```
