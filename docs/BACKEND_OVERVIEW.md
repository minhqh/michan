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
| Recommender và AI Data Access | **Hoãn, chưa triển khai** lịch gọi Recommender mỗi 5 phút và API lịch sử riêng cho AI. |

Runtime có 19 HTTP operations; shared OpenAPI vẫn là baseline 12 operations. [Candidate core](../src/backend/contracts/drafts/core/openapi.core.draft.json) giữ trạng thái draft, chưa hoàn tất promotion/FE/HW approval. Các nguồn command `HW_BUTTON`, `OFFLINE_RULE`, `SECURITY` chưa có đầy đủ ingress trong backend.

## 2. Overall Architecture

```mermaid
flowchart LR
    FE["Frontend"] <-->|HTTP / WebSocket| BE["Backend FastAPI"]
    BE <-->|WebSocket| GW["Gateway"]
    GW -.->|Tích hợp phần cứng cần nghiệm thu| HW["Microbit và thiết bị"]
    BE <-->|HTTP: text / intent| AI["NLP service"]
    BE <--> DB[("SQLite / PostgreSQL")]
```

Backend chạy một tiến trình, một worker. Peer Gateway và NLP stub hỗ trợ kiểm thử tích hợp; không chứng nhận firmware, âm thanh, model AI hay UAT thật.

## 3. Main Flows

- **Giám sát:** cảm biến → Gateway → backend kiểm tra và lưu → Dashboard. Dữ liệu hợp lệ, mới và còn hạn mới cập nhật hiện tại/kích hoạt rule; dữ liệu gửi bù bổ sung lịch sử, dữ liệu trùng không lưu thêm.
- **Điều khiển:** nút bấm trên web hoặc text giọng nói → kiểm quyền/nhận diện → tạo lệnh → Gateway → evidence → cập nhật kết quả và FE. HTTP 202 chưa phải thành công; timeout sau dispatch marker thành `UNKNOWN`. Recovery query kết quả, không gửi lại execution. Hỏi môi trường chỉ đọc dữ liệu tại backend.
- **Tự động hóa:** nhiệt độ vượt ngưỡng, quạt OFF → Suggest tạo gợi ý; Auto phát lệnh nếu đủ điều kiện. Mỗi gợi ý tạo tối đa một lệnh. Seam recommendation nội bộ đã có, nhưng chưa có lịch gọi Recommender hay public API cho producer AI.
- **Ưu tiên:** thao tác thủ công trực tiếp khóa tự động hóa thông thường 30 phút trên đúng thiết bị; xác nhận gợi ý chỉ tạo khóa khi tùy chọn bật. Nháy LED cảnh báo ưu tiên hơn điều khiển LED thông thường.
- **An ninh và mất kết nối:** mẫu cửa mở mới, hợp lệ khi Away bật tạo SECURITY và yêu cầu alarm; Gateway mất kết nối tạo cảnh báo liveness. Reconnect hỗ trợ gửi bù và đồng bộ cấu hình/control/alarm. Rule chạy offline trên phần cứng là ranh giới tích hợp riêng, chưa được chuỗi commit này nghiệm thu. Receipt alarm mô phỏng không chứng minh thiết bị đã phát âm thanh; `hardware_verified` vẫn false.
- **NLP lỗi:** dịch vụ không khả dụng hoặc response sai contract mới dùng mẫu dự phòng; ý định UNKNOWN hoặc confidence dưới 0,6 bị từ chối. Recommender định kỳ chưa được nối nên chưa có flow retry theo lịch.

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
