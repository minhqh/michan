# Backend Mi-chan Overview

Backend là trung tâm điều phối giữa **người dùng, thiết bị và AI**: nhận dữ liệu, quyết định hành động, lưu kết quả và cập nhật Dashboard.

## 1. Features

| Feature | Backend  |
| --- | --- |
| Identity & Access | Đăng nhập/đăng xuất; phân quyền Admin và người dùng; quản lý tài khoản. |
| System Settings | Lưu Suggest/Auto, ngưỡng nhiệt độ, Away mode và thời hạn liên quan; đồng bộ phần cấu hình Gateway cần dùng. |
| Dashboard & History | Danh mục thiết bị, trạng thái xác nhận, số đo mới nhất, chất lượng dữ liệu và lịch sử cảm biến. |
| Gateway Connectivity | Xác thực, nhận số đo, heartbeat, phát hiện mất kết nối, nhận dữ liệu gửi bù và xác nhận cấu hình. |
| Device Control | Xử lý nút bấm trên web/phần cứng, gửi lệnh, nhận ACK và ghi lịch sử kết quả. |
| Voice Commands | Nhận text từ FE, gọi NLP lấy ý định; điều khiển thiết bị hoặc trả thông tin môi trường. |
| Automation & Suggestions | Rule nhiệt độ; gọi AI Recommender mỗi 5 phút; quản lý xác nhận/từ chối/hết hạn gợi ý và khóa tự động hóa. |
| Security & Alerts | Cửa mở khi Away mode bật → yêu cầu báo động âm thanh, nháy LED và cảnh báo Dashboard. |
| Frontend Realtime Updates | Đẩy cập nhật cảm biến, kết nối, thiết bị, lệnh, gợi ý và cảnh báo qua WebSocket. |
| AI Data Access | Cấp lịch sử cảm biến và lệnh qua HTTP để AI phân tích thói quen. |

## 2. Overall Architecture

```mermaid
flowchart LR
    FE["Frontend"] <-->|HTTP / WebSocket| BE["Backend FastAPI"]
    BE <-->|WebSocket| GW["Gateway"]
    GW <-->|Serial UART| HW["Microbit và thiết bị"]
    BE <-->|HTTP: NLP, gợi ý, lịch sử| AI["AI service"]
    BE <--> DB[("SQLite / PostgreSQL")]
```


## 3. Main Flows

- **Giám sát:** cảm biến → Gateway → BE kiểm tra và lưu → Dashboard. Dữ liệu hợp lệ, mới và còn hạn mới cập nhật hiện tại/kích hoạt rule; dữ liệu gửi bù chỉ bổ sung lịch sử, dữ liệu trùng không lưu thêm.
- **Điều khiển:** nút bấm hoặc text giọng nói → kiểm quyền, nhận diện khi cần → tạo lệnh → Gateway → Microbit → ACK → cập nhật kết quả và FE. Chỉ báo thành công khi có ACK tương ứng; đã gửi nhưng hết hạn chờ ACK thì kết quả là `UNKNOWN`. Hỏi môi trường chỉ đọc dữ liệu tại BE.
- **Tự động hóa:** nhiệt độ vượt ngưỡng, quạt OFF → Suggest tạo gợi ý chờ xác nhận; Auto phát lệnh nếu đủ điều kiện. Recommender chạy mỗi 5 phút độc lập; gợi ý mở/đóng cửa luôn cần xác nhận. Mỗi gợi ý tạo tối đa một lệnh.
- **Ưu tiên:** thao tác thủ công trực tiếp khóa tự động hóa thông thường **30 phút trên đúng thiết bị**; xác nhận gợi ý chỉ tạo khóa khi tùy chọn bật. Với quạt: Manual > rule nhiệt độ > recommendation. Nháy LED cảnh báo luôn ưu tiên hơn điều khiển LED thông thường.
- **An ninh và offline:** cửa mở mới, hợp lệ khi Away bật → âm thanh + LED + cảnh báo FE. Khi mất mạng, Gateway giữ cấu hình/khóa đã nhận, chạy rule offline theo Suggest/Auto; reconnect gửi bù dữ liệu và đồng bộ cấu hình.
- **AI lỗi:** NLP lỗi/timeout mới dùng mẫu dự phòng; ý định không hiểu hoặc confidence < 0,6 thì từ chối. Recommender lỗi thì bỏ lượt, chờ lịch tiếp theo.

## 4. ERD

Sơ đồ thể hiện các thực thể nghiệp vụ và quan hệ chính.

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
