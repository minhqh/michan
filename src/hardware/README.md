# Mi-chan – Lớp Phần cứng (Yolo:Home Kit / Yolo:Bit) & Trạm trung chuyển IoT Gateway (`michan.gateway.v3`)

Tài liệu này là **đặc tả kỹ thuật, tài liệu kiến trúc và báo cáo triển khai chi tiết** cho toàn bộ phân hệ **Phần cứng (Edge/Firmware)** và **Trạm trung chuyển (IoT Gateway)** của dự án **Hệ thống Nhà thông minh và Trợ lý ảo Mi-chan** (nằm tại thư mục `src/hardware/`).

Nội dung trong tài liệu này được biên soạn chi tiết để:
1. Giúp các thành viên trong nhóm (Backend, Frontend, AI/NLP) nắm rõ cơ chế hoạt động, giao thức và cách tích hợp với lớp phần cứng.
2. Làm tài liệu tham chiếu trực tiếp để tổng hợp vào **Báo cáo Đồ án Đa ngành (Chương 2, Chương 3, Chương 4 và Chương 5)**.
3. Hướng dẫn đầy đủ cách đấu nối mạch thật trên **bộ kit Yolo:Home (mạch Yolo:Bit ESP32)** cũng như cách chạy **bộ giả lập phần cứng (Hardware-in-the-Loop Simulator)** và **55 bài kiểm thử tự động** khi không có mạch vật lý.

---

## Mục lục

1. [Tổng quan & Vai trò trong Kiến trúc Hệ thống](#1-tổng-quan--vai-trò-trong-kiến-trúc-hệ-thống)
2. [Cấu trúc Thư mục & Mô tả từng File mã nguồn](#2-cấu-trúc-thư-mục--mô-tả-từng-file-mã-nguồn)
3. [Thiết kế Phần cứng & Sơ đồ Đấu nối (Yolo:Home Kit + Yolo:Bit)](#3-thiết-kế-phần-cứng--sơ-đồ-đấu-nối-yolohome-kit--yolobit)
4. [Giao thức Truyền thông Serial UART (`JSON Compact + CRC-8-CCITT`)](#4-giao-thức-truyền-thông-serial-uart-json-compact--crc-8-ccitt)
5. [Thiết kế Chi tiết Firmware Yolo:Bit (`src/hardware/firmware/`)](#5-thiết-kế-chi-tiết-firmware-yolobit-srchardwarefirmware)
6. [Thiết kế Chi tiết IoT Gateway Chuẩn `michan.gateway.v3` (`src/hardware/gateway/`)](#6-thiết-kế-chi-tiết-iot-gateway-chuẩn-michangatewayv3-srchardwaregateway)
7. [Thiết kế Cơ sở dữ liệu Bền vững SQLite tại Biên (`ledger.db`)](#7-thiết-kế-cơ-sở-dữ-liệu-bền-vững-sqlite-tại-biên-ledgerdb)
8. [Hệ thống Giả lập Phần cứng (Hardware-in-the-Loop Simulator)](#8-hệ-thống-giả-lập-phần-cứng-hardware-in-the-loop-simulator)
9. [Kịch bản Kiểm thử & Kết quả Thực nghiệm (55 Test Cases)](#9-kịch-bản-kiểm-thử--kết-quả-thực-nghiệm-55-test-cases)
10. [Hướng dẫn Cài đặt, Chạy Mô phỏng & Nạp Mạch Thật](#10-hướng-dẫn-cài-đặt-chạy-mô-phỏng--nạp-mạch-thật)
11. [Biến Môi trường & Tham số Cấu hình](#11-biến-môi-trường--tham-số-cấu-hình)
12. [Bảng Đối chiếu & Xác nhận Tích hợp với Backend (`BACKEND_HW_INTEGRATION.md`)](#12-bảng-đối-chiếu--xác-nhận-tích-hợp-với-backend-backend_hw_integrationmd)

---

## 1. Tổng quan & Vai trò trong Kiến trúc Hệ thống

Trong kiến trúc 4 lớp của dự án **Mi-chan**, phân hệ `src/hardware/` đảm nhiệm 2 lớp nền tảng dưới cùng:
1. **Lớp Thiết bị Vật lý (Edge / Hardware Layer):** Vi điều khiển **Yolo:Bit (dựa trên vi xử lý ESP32 chạy MicroPython)** kết nối với các cảm biến và cơ cấu chấp hành thuộc bộ **Yolo:Home Kit**. Lớp này có nhiệm vụ thu thập số đo môi trường theo thời gian thực, lọc nhiễu phần cứng, hiển thị thông số tại chỗ qua màn hình LCD 16x2, thực thi tín hiệu điện (GPIO/PWM/I2C/One-Wire) và chạy quy tắc tự động hóa dự phòng khi mất kết nối mạng.
2. **Lớp Trạm trung chuyển (IoT Gateway Layer):** Ứng dụng Python chạy trên máy tính trạm hoặc Raspberry Pi. Gateway nối với Yolo:Bit qua đường truyền nối tiếp **UART Serial (`115200 8N1`)** và nối với Backend Server qua giao thức **WebSocket (`michan.gateway.v3`, `schema_version: 3`)**.

### Sơ đồ Kiến trúc Kết nối Tổng thể

```mermaid
flowchart TB
    subgraph HW["1. Lớp Thiết bị (Yolo:Home Kit + Mạch Yolo:Bit ESP32)"]
        direction TB
        Sensors["Cảm biến Đầu vào:<br/>- DHT20/DHT11 (Nhiệt độ, Độ ẩm)<br/>- LDR (Ánh sáng Analog)<br/>- Siêu âm (Khoảng cách cửa)"]
        Controller["FirmwareController (MicroPython)<br/>- Lọc nhiễu Hysteresis & Debounce<br/>- Ring-buffer 16 cmd_id (Idempotency)<br/>- Offline Auto Rule Engine"]
        Actuators["Cơ cấu Chấp hành & Hiển thị:<br/>- Quạt Mini (PWM P10)<br/>- Chốt cửa Servo SG90 (PWM P16)<br/>- 4 LED RGB NeoPixel (P14)<br/>- Màn hình LCD 16x2 (I2C)<br/>- Loa Buzzer báo động"]
        Sensors --> Controller --> Actuators
    end

    subgraph GW["2. Lớp Trạm trung chuyển (Python IoT Gateway v3)"]
        direction TB
        SerialLink["SerialLink (115200 8N1)<br/>Đóng gói JSON + CRC-8-CCITT<br/>Correlation theo cmd_id"]
        GWService["GatewayService + LedArbiter<br/>- Kiểm tra hạn lệnh (execute_before)<br/>- Khóa ưu tiên Manual Override & LED Alert<br/>- Phân tách 3 kênh cảm biến"]
        SQLite[("SQLite Durable Ledger (ledger.db)<br/>WAL + synchronous=FULL<br/>- settings_state / alarm_state<br/>- device_control_state<br/>- command_ledger (append-only)<br/>- telemetry_buffer (5000 mẫu)")]
        WsClient["WsClient (michan.gateway.v3)<br/>- Single Writer Coroutine<br/>- Ưu tiên Heartbeat (20s/60s)<br/>- Rate Limit: 20 ctrl/s, 10 tel/s<br/>- Reconnect Backoff U(0, min(30, 2^n))"]
        SerialLink <--> GWService
        GWService <--> SQLite
        GWService <--> WsClient
    end

    subgraph BE["3. Lớp Đám mây / Máy chủ (Backend FastAPI)"]
        BackendWS["WebSocket Endpoint<br/>/ws/v1/gateway<br/>(Subprotocol: michan.gateway.v3)"]
    end

    Controller <-->|"UART Serial (USB / PTY)<br/><JSON_COMPACT>*<CRC8>\n"| SerialLink
    WsClient <-->|"WebSocket (ws:// hoặc wss://)<br/>schema_version: 3"| BackendWS
```

### Nguyên tắc Thiết kế Cốt lõi (Design Principles)

Để đáp ứng trọn vẹn hợp đồng tích hợp khắt khe từ phía Backend (`docs/BACKEND_HW_INTEGRATION.md`), hệ thống được thiết kế theo 5 nguyên tắc bất biến:
1. **Không bao giờ báo thành công giả (True Hardware Confirmation):** Vi điều khiển Yolo:Bit chỉ sinh gói tin `ACK` (`outcome: "APPLIED"`) **sau khi** lời gọi phần cứng (xuất xung PWM cho quạt/servo hoặc ghi dữ liệu ra đèn NeoPixel) đã hoàn tất mà không phát sinh lỗi. Việc gửi thành công byte qua cổng Serial tuyệt đối không được coi là thiết bị đã thực thi.
2. **Bền vững trước khi phản hồi (Persist-Before-Acknowledge):** Tại Gateway, mọi trạng thái quan trọng (`settings.snapshot`, `control.sync`, `alarm.desired`, dấu `MAY_SEND` trước khi phát lệnh Serial, bằng chứng `MICROBIT_ACK` / `NEVER_FORWARDED`, và mẫu đo `telemetry.event`) đều được commit nguyên tử (`BEGIN IMMEDIATE ... COMMIT` với `PRAGMA synchronous = FULL`) vào SQLite `ledger.db` trước khi phát bản tin lên mạng hoặc xuống mạch.
3. **Tính lũy đẳng xuyên suốt (End-to-End Idempotency):** Mỗi lệnh điều khiển mang một định danh `cmd_id` (UUID) duy nhất xuyên từ Backend → Gateway → Serial UART → Yolo:Bit → Serial ACK → `command.evidence`. Cả Gateway (qua bảng `command_ledger` append-only) và Yolo:Bit (qua bộ nhớ vòng 16 `cmd_id`) đều chặn việc thực thi lặp lại cùng một lệnh khi mạng hoặc đường truyền Serial bị retry.
4. **Phân quyền ưu tiên rõ ràng (Strict Priority Arbitration):** Cảnh báo an ninh (`SECURITY`) và cảnh báo mất kết nối (`DISCONNECT`) nắm quyền điều khiển tối cao đối với cụm 4 đèn LED RGB. Mọi lệnh bật/tắt đèn thông thường trong lúc đang có cảnh báo đều bị từ chối ngay tại Gateway (`NEVER_FORWARDED` / `PRIORITY_BLOCKED`) và bị chặn lần hai tại Firmware (`LED_ALERT_ACTIVE`). Tương tự, các lệnh tự động (`TEMP_RULE`, `RECOMMENDER`) bị chặn nếu thiết bị đang trong thời hạn khóa thủ công (`manual_override_until`).
5. **Tách biệt hoàn toàn Logic và Phần cứng vật lý (Hardware Abstraction Layer - HAL):** Toàn bộ logic điều khiển của Yolo:Bit không phụ thuộc cứng vào thư viện `machine` của MicroPython mà gọi qua giao diện `HALBase`. Nhờ đó, cùng một mã nguồn `FirmwareController` chạy được trên cả mạch Yolo:Bit thật lẫn môi trường giả lập trên máy tính.

---

## 2. Cấu trúc Thư mục & Mô tả từng File mã nguồn

```text
src/hardware/
├── README.md                          # Tài liệu kiến trúc, báo cáo kỹ thuật và hướng dẫn sử dụng (File này)
├── pyproject.toml                     # Cấu hình đóng gói Python package (michan-hardware) và cấu hình pytest
├── requirements.txt                   # Danh sách thư viện phụ thuộc (pyserial, websockets, pytest, pytest-asyncio)
│
├── firmware/                          # Mã nguồn MicroPython nạp lên vi điều khiển Yolo:Bit (ESP32)
│   ├── __init__.py                    # Khởi tạo package firmware
│   ├── config.py                      # Định nghĩa toàn bộ sơ đồ chân GPIO/I2C/PWM, ngưỡng siêu âm, chu kỳ đo, hằng số LCD
│   ├── serial_protocol.py             # Bộ mã hóa/giải mã khung truyền JSON + CRC-8-CCITT (*XX\n) và bộ tách dòng LineFramer
│   ├── hal_base.py                    # Lớp cơ sở trừu tượng HALBase và ngoại lệ phần cứng HALError
│   ├── hal_yolobit.py                 # Driver phần cứng thực tế trên mạch Yolo:Bit (I2C DHT20/LCD1602, PWM Fan/Servo, NeoPixel, ADC, Ultrasonic, Buzzer)
│   ├── hal_mock.py                    # Driver phần cứng giả lập trong bộ nhớ (MockHAL) lưu vết lịch sử tác động để kiểm thử
│   ├── controller.py                  # Trái tim của Firmware (FirmwareController): đọc cảm biến, debounce cửa, xử lý lệnh, trả ACK, cập nhật LCD 16x2, chạy Offline Auto
│   └── main.py                        # Điểm khởi chạy (Entry point) khi nạp lên mạch Yolo:Bit (quét vòng lặp UART & tick 50ms)
│
├── gateway/                           # Mã nguồn Trạm trung chuyển IoT Gateway chạy trên PC / Raspberry Pi
│   ├── __init__.py                    # Khởi tạo package gateway
│   ├── config.py                      # Lớp GatewayConfig đọc cấu hình từ biến môi trường (ẩn hoàn toàn credential khi log/repr)
│   ├── models.py                      # Bộ kiểm tra cú pháp (Strict Validator) và khởi tạo khung bản tin chuẩn michan.gateway.v3 (schema_version: 3)
│   ├── storage.py                     # Lớp lưu trữ bền vững SQLite (DurableStorage): quản lý 6 bảng dữ liệu nguyên tử qua restart
│   ├── serial_link.py                 # Luồng đọc/ghi cổng Serial bất đồng bộ (SerialLink), ghép cặp lệnh - ACK theo cmd_id
│   ├── led_arbiter.py                 # Bộ phân xử trạng thái LED cảnh báo (LedArbiter): quản lý SECURITY/DISCONNECT, source_revision & report_sequence
│   ├── ws_client.py                   # WebSocket v3 Client (WsClient): handshake, single-writer, ưu tiên heartbeat, rate-limit, reconnect backoff
│   ├── service.py                     # Bộ điều phối trung tâm (GatewayService): kết nối SerialLink, DurableStorage, LedArbiter và WsClient
│   └── runner.py                      # Giao diện dòng lệnh (CLI) khởi chạy Gateway ở chế độ mạch thật hoặc chế độ giả lập (--simulate)
│
├── simulator/                         # Bộ công cụ Giả lập Phần cứng & Demo trực quan không cần mạch thật
│   ├── __init__.py                    # Khởi tạo package simulator
│   ├── virtual_serial.py              # Tạo đường truyền Serial ảo bằng cặp Linux Pseudo-Terminal (pty.openpty) hoặc ống dẫn trong bộ nhớ (VirtualSerialLink)
│   ├── virtual_yolobit.py             # Luồng chạy mạch Yolo:Bit ảo (VirtualYoloBit) thực thi đúng FirmwareController + MockHAL qua cổng Serial ảo
│   ├── mock_backend_v3.py             # Máy chủ WebSocket Backend v3 giả lập (MockBackendV3) phục vụ kiểm thử tích hợp độc lập
│   └── demo_visual.py                 # Kịch bản chạy mô phỏng trực quan từng bước, vẽ màn hình LCD 16x2 và trạng thái vật lý ngay trên Terminal
│
└── tests/                             # Bộ 55 bài kiểm thử tự động (Unit Tests + Integration Tests + Fault Injection)
    ├── __init__.py
    ├── conftest.py                    # Cấu hình đường dẫn sys.path tự động cho pytest
    ├── support.py                     # Fixture dựng nhanh tổ hợp VirtualYoloBit + VirtualSerial + GatewayService + MockBackendV3
    ├── test_serial_protocol.py        # 10 test kiểm tra CRC-8-CCITT, đóng gói/giải mã JSON, chống nhiễu và tràn bộ đệm UART
    ├── test_firmware_controller.py    # 16 test kiểm tra logic Yolo:Bit: PWM quạt/servo, NeoPixel, debounce siêu âm, lỗi DHT -999, LCD 16x2, Offline Auto
    ├── test_gateway_storage.py        # 11 test kiểm tra SQLite: cố định ledger_id, versioning, merge monotonic, command ledger, telemetry buffer
    ├── test_led_arbiter.py            # 9 test kiểm tra bộ phân xử ưu tiên LED: chuyển trạng thái, bảo toàn source_revision, tăng report_sequence
    └── test_e2e_v3_integration.py     # 9 kịch bản kiểm thử toàn trình (End-to-End): Handshake, Command/ACK, Refusal, Timeout, Telemetry Replay, Reconnect
```

---

## 3. Thiết kế Phần cứng & Sơ đồ Đấu nối (Yolo:Home Kit + Yolo:Bit)

### 3.1. Danh mục Thiết bị Phần cứng sử dụng

Hệ thống phần cứng được xây dựng dựa trên bộ **Yolo:Home Kit (OhStem)** với bo mạch trung tâm là **Yolo:Bit (ESP32)** gắn trên **Shield mở rộng Yolo:Home**:

| STT | Tên thiết bị trong bộ Kit | Loại tín hiệu / Giao thức | Vai trò trong ngôi nhà thông minh | Ánh xạ vào Catalog Backend |
| :-: | :--- | :--- | :--- | :--- |
| 1 | **Mạch Yolo:Bit (ESP32)** | Vi điều khiển trung tâm (MicroPython, USB Serial 115200 bps) | Đọc cảm biến, xử lý chống nhiễu, điều khiển thiết bị, hiển thị LCD, giao tiếp với Gateway | Thuộc phạm vi `gateway-01` |
| 2 | **Cảm biến Nhiệt độ & Độ ẩm (DHT20 / DHT11)** | Giao tiếp số I2C (`0x38`) hoặc One-Wire | Đo nhiệt độ phòng (`-20..80 °C`) và độ ẩm không khí (`0..100 %`) | `dht-01`<br/>(`temperature`, `humidity`) |
| 3 | **Cảm biến Ánh sáng (Light Sensor)** | Tín hiệu tương tự (Analog ADC) | Đo cường độ ánh sáng môi trường, quy đổi về miền nguyên `0..1023` | `ldr-01`<br/>(`light`) |
| 4 | **Cảm biến Siêu âm (Ultrasonic Sensor)** | Xung số Trigger / Echo | Đặt tại khung cửa để đo khoảng cách tới cánh cửa (`cm`), phát hiện trạng thái cửa Đóng (`0`) hay Mở (`1`) | `reed-01`<br/>(`door_open`: `0` hoặc `1`) |
| 5 | **Động cơ Quạt Mini (DC Fan Motor)** | Xung điều rộng PWM (1 kHz) | Bật quạt làm mát phòng (`ON` = 80% công suất) hoặc tắt quạt (`OFF` = 0%) | `fan-01`<br/>(`FAN`: `ON` / `OFF`) |
| 6 | **Động cơ RC Servo SG90** | Xung điều rộng PWM (50 Hz, chu kỳ 20ms) | Làm chốt đóng/mở cửa tự động (`CLOSED` = góc `0°`, `OPEN` = góc `90°`) | `servo-01`<br/>(`SERVO`: `OPEN` / `CLOSED`) |
| 7 | **Cụm 4 Đèn LED RGB (WS2812B NeoPixel)** | Truyền nối tiếp 1 dây (One-Wire RGB) | Chiếu sáng thông thường (trắng ấm) và chớp nháy cảnh báo ưu tiên cao (Đỏ/Xanh khi báo động an ninh, Vàng cam khi mất kết nối) | `led-01`<br/>(`LED`: `ON` / `OFF` + `led.alert.state`) |
| 8 | **Màn hình LCD 16x2 I2C** | Giao tiếp I2C (`0x21` / `0x27` / `0x3E`) | Hiển thị trực tiếp tại chỗ (Local Monitor) nhiệt độ, độ ẩm, ánh sáng, trạng thái quạt/cửa và thông điệp cảnh báo | *(Thiết bị hiển thị tại biên)* |
| 9 | **Loa Buzzer trên mạch Yolo:Bit** | Xung âm tần PWM (2200 Hz) | Phát âm thanh còi hú ngắt quãng khi có cảnh báo an ninh (`alarm.desired`) | Điều khiển qua `alarm.desired` (`sound_requested`) |

### 3.2. Sơ đồ Cắm dây Chi tiết (Pinout Mapping)

Toàn bộ cấu hình chân cắm dưới đây được khai báo tập trung tại [`src/hardware/firmware/config.py`](file:///media/kien/Data/Học tập/hoc_tren_truong/HK261/Đồ án đa ngành/michan/src/hardware/firmware/config.py):

```text
                        +---------------------------------------+
                        |     SHIELD MỞ RỘNG YOLO:HOME KIT      |
                        |         (Gắn mạch Yolo:Bit)           |
                        +---------------------------------------+
                          |       |       |       |       |   |
     +--------------------+       |       |       |       |   +------------------+
     | (Cổng I2C 1 & 2)           | (P1)  | (P2/  | (P10) | (P14)                | (P16 / S1)
     v                            v       |  P12) v       v                      v
+---------+  +----------+    +---------+  |  +--------+ +------------+    +-------------+
|  DHT20  |  | LCD 16x2 |    | Cảm biến|  |  | Động cơ| | 4 LED RGB  |    | Servo SG90  |
| Temp/Hum|  | (0x21)   |    | Ánh sáng|  |  | Quạt   | | (NeoPixel) |    | (Chốt cửa)  |
+---------+  +----------+    +---------+  |  +--------+ +------------+    +-------------+
 (SCL: P19, SDA: P20)         (ADC P1)    |  (PWM P10)   (Data P14)        (PWM 50Hz P16)
                                          v
                                   +--------------+
                                   | Cảm biến     |
                                   | Siêu âm      |
                                   +--------------+
                                  (Trig:P2, Echo:P12)
```

| Thiết bị | Cổng trên Shield | Chân Yolo:Bit | Cấu hình Điện / Tín hiệu trong Code |
| :--- | :--- | :--- | :--- |
| **DHT20 / DHT11** | Cổng **I2C 1** | `P19` (SCL), `P20` (SDA) | Bus I2C số 1, tần số `400 kHz`. Tự động nhận diện driver `dht20` hoặc fallback sang `dht.DHT11`. |
| **LCD 16x2 I2C** | Cổng **I2C 2** | `P19` (SCL), `P20` (SDA) | Bus I2C số 2, tần số `400 kHz`, địa chỉ mặc định `0x21` (hỗ trợ cả module `lcd1602` và `lcd_i2c`). |
| **Cảm biến Ánh sáng** | Cổng **P1** | `P1` (ADC) | Cấu hình suy hao `ADC.ATTN_11DB` (đo toàn dải `0..3.3V`), chuẩn hóa về số nguyên `0..1023`. |
| **Cảm biến Siêu âm** | Cổng **P2 / P12** | `P2` (OUT), `P12` (IN) | Phát xung kích `10 µs` tại `P2`, đo độ rộng xung phản hồi tại `P12` với timeout `30,000 µs`, chia `58.0` ra `cm`. |
| **Quạt Mini (Motor)** | Cổng **P10** | `P10` (PWM) | Xung PWM tần số `1000 Hz`. Khi `ON`: hệ số lấp đầy `FAN_ON_DUTY = 0.80` (80%); khi `OFF`: `0.0`. |
| **Servo SG90 (Cửa)** | Cổng **P16 (S1)** | `P16` (PWM) | Xung PWM tần số `50 Hz` (chu kỳ `20 ms`). Góc `0°` (`CLOSED`) tương ứng độ rộng xung `0.5 ms`; góc `90°` (`OPEN`) tương ứng `2.5 ms`. |
| **4 LED RGB** | Cổng **P14** | `P14` (Digital) | Chuỗi `NEOPIXEL_COUNT = 4` bóng WS2812B. |
| **Loa Buzzer** | *On-board* | Chân Buzzer nội bộ | Sử dụng đối tượng `yolobit.buzzer` tích hợp sẵn hoặc PWM tần số `2200 Hz` trên chân Buzzer nội bộ. |
| **Cổng Giao tiếp PC** | Cổng **Micro-USB** | UART1 (`P17`/`P18`) hoặc USB CDC | Tốc độ Baud `115200`, 8 data bits, không parity, 1 stop bit (`115200 8N1`). |

---

## 4. Giao thức Truyền thông Serial UART (`JSON Compact + CRC-8-CCITT`)

Bởi vì đường truyền cáp nối tiếp (Serial UART) trong môi trường thực tế có thể bị nhiễu điện từ khi động cơ Quạt hoặc Servo khởi động, chúng tôi đã thiết kế một giao thức khung truyền riêng biệt tại [`src/hardware/firmware/serial_protocol.py`](file:///media/kien/Data/Học tập/hoc_tren_truong/HK261/Đồ án đa ngành/michan/src/hardware/firmware/serial_protocol.py) dùng chung cho cả Yolo:Bit và Gateway.

### 4.1. Định dạng Khung truyền (Frame Format)

Mỗi bản tin trên đường UART là một dòng văn bản UTF-8 kết thúc bằng ký tự xuống dòng `\n`, có cấu trúc:

```text
<JSON_COMPACT>*<CRC8_HEX_2_CHARS>\n
```

- **`<JSON_COMPACT>`:** Chuỗi JSON biểu diễn một Object (`dict`), đã loại bỏ mọi khoảng trắng thừa (`separators=(",", ":")`), không chứa `NaN` hay `Infinity`.
- **`*`:** Ký tự phân tách giữa phần thân JSON và mã kiểm tra lỗi.
- **`<CRC8_HEX_2_CHARS>`:** 2 ký tự thập lục phân in hoa (`00` đến `FF`) biểu diễn giá trị **CRC-8-CCITT** tính trên mảng byte UTF-8 của `<JSON_COMPACT>`.
- **Thông số thuật toán CRC-8-CCITT:**
  - Đa thức sinh (Polynomial): $x^8 + x^2 + x + 1$ (`0x07`)
  - Giá trị khởi tạo (Init): `0x00`
  - Không đảo bit đầu vào/đầu ra (No input/output reflection), XOR cuối: `0x00`
  - Vector kiểm chuẩn quốc tế: `crc8_ccitt(b"123456789") == 0xF4`

### 4.2. Cơ chế Chống nhiễu & Chống tràn bộ đệm (`LineFramer`)

- Khi nhận dữ liệu từ UART, lớp `LineFramer` ghép từng mảnh byte rời rạc theo dấu `\n` với giới hạn cứng `max_line_bytes = 16384`.
- Nếu xuất hiện một dòng rác dài quá `16384` byte mà không có `\n`, bộ đệm tự động xả bỏ và tăng biến đếm `framing_errors` để bảo vệ bộ nhớ RAM hạn chế của vi điều khiển.
- Hàm `decode_frame(line, strict_crc=True)` kiểm tra đối chiếu mã CRC8; nếu sai lệch dù chỉ 1 bit, gói tin bị loại bỏ an toàn (trả về `None`) và tuyệt đối không ném ngoại lệ làm dừng luồng đọc.

### 4.3. Đặc tả 5 loại Bản tin trên đường Serial UART

| Loại (`"t"`) | Chiều truyền | Cấu trúc JSON mẫu (trước khi gắn `*CRC8`) | Ý nghĩa & Quy tắc xử lý |
| :---: | :---: | :--- | :--- |
| **`"tel"`** | Yolo:Bit → Gateway | `{"t":"tel","seq":1,"dht":{"temp":29.5,"hum":72.0,"ok":true},"ldr":{"light":450,"ok":true},"door":{"open":0,"dist_cm":8.0,"ok":true}}` | Gửi định kỳ mỗi **2.0 giây** hoặc **gửi ngay lập tức** khi trạng thái cửa (`door.open`) vừa thay đổi. Nếu DHT lỗi: `"temp":-999,"hum":-999,"ok":false`. |
| **`"cmd"`** | Gateway → Yolo:Bit | `{"t":"cmd","cmd_id":"44444444-4444-4444-8444-444444444444","dev":"fan-01","state":"ON"}` | Lệnh điều khiển cơ cấu chấp hành (`fan-01`: `ON`/`OFF`, `servo-01`: `OPEN`/`CLOSED`, `led-01`: `ON`/`OFF`). Mang theo `cmd_id` gốc từ Backend. |
| **`"ack"`** | Yolo:Bit → Gateway | `{"t":"ack","cmd_id":"44444444-4444-4444-8444-444444444444","dev":"fan-01","outcome":"APPLIED","state":"ON","err":null}` | Phản hồi kết quả thực thi lệnh khớp `cmd_id`. Nếu lỗi phần cứng trả `"outcome":"FAILED","state":null,"err":"DEVICE_FAILURE"`. |
| **`"ovl"`** | Gateway → Yolo:Bit | `{"t":"ovl","seq":1,"led_alert":"ACTIVE","reasons":["SECURITY"],"sound":true,"offline_auto":false,"temp_threshold":32.0,"fan_locked":false}` | Đồng bộ trạng thái ưu tiên đèn cảnh báo (`SECURITY`/`DISCONNECT`), còi hú và cấu hình tự động hóa Offline xuống Yolo:Bit. |
| **`"ovl_ack"`** | Yolo:Bit → Gateway | `{"t":"ovl_ack","seq":1,"ok":true}` | Xác nhận Yolo:Bit đã áp dụng gói cấu hình overlay thứ `seq`. |

---

## 5. Thiết kế Chi tiết Firmware Yolo:Bit (`src/hardware/firmware/`)

Mã nguồn lõi của vi điều khiển nằm tại [`src/hardware/firmware/controller.py`](file:///media/kien/Data/Học tập/hoc_tren_truong/HK261/Đồ án đa ngành/michan/src/hardware/firmware/controller.py) (`FirmwareController`). Dưới đây là các giải thuật quan trọng đã được cài đặt:

### 5.1. Giải thuật Hysteresis & Debounce cho Cảm biến Siêu âm Cửa (`reed-01`)

Cảm biến siêu âm đo khoảng cách từ khung cửa tới cánh cửa. Nếu chỉ dùng một ngưỡng đơn (ví dụ `12 cm`), khi cánh cửa dừng ở vị trí mấp mé hoặc có sóng phản xạ nhiễu, trạng thái cửa sẽ bị nhảy liên tục giữa Đóng (`0`) và Mở (`1`), gây báo động giả lên Backend.

Để giải quyết triệt để, hàm `_update_door(distance_cm)` kết hợp 2 kỹ thuật:
1. **Vùng trễ (Hysteresis Band `12.0 cm .. 15.0 cm`):**
   - Nếu `distance_cm <= 12.0 cm` → mục tiêu là **Đóng (`0`)**.
   - Nếu `distance_cm > 15.0 cm` → mục tiêu là **Mở (`1`)**.
   - Nếu `12.0 < distance_cm <= 15.0 cm` → nằm trong vùng trễ, **giữ nguyên trạng thái hiện tại** và xóa bộ đếm debounce.
2. **Chống dội (Debounce `DOOR_DEBOUNCE_SAMPLES = 2` mẫu liên tiếp):**
   - Chu kỳ lấy mẫu cảm biến là `0.2 giây`. Khi phát hiện trạng thái mục tiêu khác với trạng thái hiện tại, hệ thống đòi hỏi phải đo được **2 mẫu liên tiếp** cùng xác nhận trạng thái mới thì mới chính thức chuyển đổi `self.door_open` và bật cờ `self._door_changed = True` để phát bản tin telemetry tức thời.

### 5.2. Cơ chế Chống lặp lệnh (Ring-Buffer Idempotency) & Bảo toàn ACK gốc

- `FirmwareController` duy trì danh sách `self._ack_ring` lưu tối đa **16 cặp `(cmd_id, ack_dict)`** gần nhất.
- Khi nhận một frame `"cmd"` từ Gateway:
  1. Kiểm tra xem `cmd_id` đã có trong `_ack_ring` chưa. Nếu đã có, **trả lại ngay bản tin ACK cũ** mà không gọi xuống `self.hal` lần thứ hai.
  2. Kiểm tra tính hợp lệ của `dev` và `state`. Nếu sai, trả ACK `FAILED` (`INVALID_COMMAND`).
  3. Nếu `dev == "led-01"` mà `self.led_alert == "ACTIVE"`, từ chối ngay với ACK `FAILED` (`LED_ALERT_ACTIVE`).
  4. Gọi phương thức tương ứng trên `self.hal` (`set_fan`, `set_servo_open`, `set_led_color`). Nếu phát sinh `HALError`, bắt ngoại lệ và trả ACK `FAILED` (`DEVICE_FAILURE`).
  5. Chỉ khi hàm `self.hal` thực thi thành công mới tạo bản tin ACK `APPLIED`, lưu vào `_ack_ring`, cập nhật màn hình LCD và gửi trả về Gateway.

### 5.3. Thiết kế Hiển thị Màn hình LCD 16x2 (Đúng 16 ký tự/dòng)

Màn hình LCD 16x2 được cập nhật tự động mỗi khi giá trị cảm biến, trạng thái quạt/cửa hoặc chế độ cảnh báo thay đổi (chỉ ghi I2C khi nội dung 2 dòng thực sự khác lần hiển thị trước để tránh nhấp nháy màn hình):

| Chế độ hoạt động | Nội dung Dòng 1 (16 ký tự) | Nội dung Dòng 2 (16 ký tự) | Giải thích hiển thị |
| :--- | :--- | :--- | :--- |
| **1. Bình thường** (`INACTIVE`) | `T:29.5C H:72%   ` | `L:0450 F:1 D:CLS` | `T`: Nhiệt độ, `H`: Độ ẩm, `L`: Ánh sáng (4 chữ số), `F`: Quạt (`1`=Bật, `0`=Tắt), `D`: Cửa (`CLS`=Đóng, `OPN`=Mở). |
| **2. Lỗi cảm biến DHT** | `T:ERR   H:ERR   ` | `L:0450 F:0 D:CLS` | Báo lỗi trực quan trên dòng 1 khi cảm biến DHT20/DHT11 bị tuột dây hoặc hỏng. |
| **3. Cảnh báo An ninh** (`SECURITY`) | `! CANH BAO AN ! ` | `CUA MO TRAI PHEP` | Ưu tiên hiển thị cảnh báo khẩn cấp khi phát hiện mở cửa trái phép ở chế độ Away. |
| **4. Mất kết nối** (`DISCONNECT`) | `! MAT KET NOI ! ` | `T:35.5 F:1 D:CLS` | Báo trạng thái mất kết nối Cloud nhưng vẫn hiển thị nhiệt độ, quạt và cửa ở dòng 2. |

### 5.4. Điều khiển 4 Đèn LED RGB, Còi Buzzer & Quy tắc Offline Auto

- **4 Đèn LED RGB (`_apply_led`):**
  - Khi `led_alert == "ACTIVE"` và có `"SECURITY"` trong `reasons`: chớp nháy luân phiên **Đỏ `(255, 0, 0)`** và **Xanh dương `(0, 0, 255)`** theo chu kỳ `500 ms`.
  - Khi `led_alert == "ACTIVE"` và chỉ có `"DISCONNECT"`: chớp nháy **Vàng cam `(255, 140, 0)`** và **Tắt `(0, 0, 0)`** theo chu kỳ `500 ms`.
  - Khi `led_alert` chuyển từ `"ACTIVE"` về `"INACTIVE"`: tuân thủ đúng quy định §8 của Backend — **tự động đưa `self.led_on = False` (tắt đèn `(0, 0, 0)`)**, tuyệt đối không tự ý khôi phục lại trạng thái bật/tắt cũ trước lúc xảy ra cảnh báo.
- **Loa Buzzer (`_apply_buzzer`):**
  - Khi `self.sound == True` và có `"SECURITY"` trong `reasons`: băm xung âm thanh tần số `2200 Hz` ngắt quãng mỗi `500 ms`.
- **Tự động hóa Ngoại tuyến (`_apply_offline_auto`):**
  - Khi Gateway mất kết nối với Backend và cấu hình lưu cuối cùng là `automation_mode == "Auto"` (Gateway truyền cờ `offline_auto = True` xuống Yolo:Bit): nếu cảm biến DHT hoạt động tốt (`dht_ok == True`), quạt chưa bị khóa thủ công (`fan_locked == False`), quạt đang tắt (`fan_on == False`) và nhiệt độ `temperature >= temp_threshold`, Yolo:Bit sẽ **tự động bật quạt làm mát ngay tại biên**.

---

## 6. Thiết kế Chi tiết IoT Gateway Chuẩn `michan.gateway.v3` (`src/hardware/gateway/`)

Gateway được xây dựng trên nền tảng `asyncio` của Python, tuân thủ 100% đặc tả giao thức `michan.gateway.v3` (`schema_version: 3`).

### 6.1. Quản lý Phiên WebSocket, Handshake, Heartbeat & Rate Limit (`ws_client.py`)

1. **Handshake & Xác thực:**
   - Kết nối tới `ws_url` với header `Authorization: Bearer <GATEWAY_CREDENTIAL>` (nếu có) và chỉ đề xuất subprotocol `michan.gateway.v3`. Nếu Server không chọn `michan.gateway.v3`, Gateway đóng kết nối với mã `1002` và dừng hẳn.
   - Đợi bản tin đầu tiên từ Server trong thời gian `handshake_timeout = 5.0s`. Bản tin đầu tiên bắt buộc phải là `connection.ready`.
2. **Kiến trúc Một Luồng Ghi Duy Nhất (Single Writer) & Phân cấp Ưu tiên:**
   - Mọi bản tin gửi lên Backend đều đi qua một coroutine `_writer_loop` duy nhất (timeout mỗi lần gửi `5.0s`, giới hạn kích thước `16,384 bytes`).
   - Hàng đợi điều khiển (`_control_queue`) là một `PriorityQueue` với thứ tự ưu tiên:
     - Mức `0` (Cao nhất): `heartbeat.response` (đảm bảo phản hồi nhịp tim không bao giờ bị trễ dù đang đẩy hàng loạt bản tin lịch sử cảm biến).
     - Mức `1..6`: `settings.applied`, `control.applied`, `alarm.applied`, `led.alert.state`, `command.evidence`, `command.query_result`.
   - Bộ điều tiết tốc độ trượt (Sliding-window Throttler) kiểm soát độc lập: tối đa **20 bản tin điều khiển/giây** và **10 bản tin telemetry/giây**.
3. **Heartbeat Watchdog & Reconnect Backoff:**
   - Mỗi khi nhận `heartbeat.request`, Gateway kiểm tra định dạng 32 ký tự hex của `heartbeat_id`, cập nhật mốc `_last_heartbeat_ok` và xếp ngay `heartbeat.response` vào đầu hàng đợi.
   - Nếu quá `60.0 giây` không nhận được heartbeat hợp lệ, Watchdog chủ động đóng socket với mã `4000` và kích hoạt trạng thái `DISCONNECT`.
   - Khi mất kết nối mạng hoặc gặp mã đóng `1000`, `1001`, `1011`, `1013`, `4000`, Gateway chờ thời gian ngẫu nhiên theo công thức `U(0, min(30, 2^n))` giây trước khi kết nối lại (`n` tăng dần và được reset về `0` sau khi duy trì kết nối ổn định đủ `60 giây`).
   - Nếu gặp mã đóng `4001` (`SESSION_SUPERSEDED` - có Gateway khác thay thế) hoặc bị từ chối HTTP `401`, `403`, `426`, `503` hay lỗi giao thức `1003`, `1007`, `1008`, `1009`: Gateway **dừng tự động kết nối lại** để bảo vệ toàn vẹn hệ thống.

### 6.2. Luồng Xử lý Lệnh Điều khiển & Bằng chứng Gốc (`service.py`)

```mermaid
sequenceDiagram
    autonumber
    participant BE as Backend (FastAPI)
    participant GW as GatewayService
    participant DB as SQLite (ledger.db)
    participant YB as Yolo:Bit (Firmware)

    BE->>GW: command.execute (cmd_id, device_id, requested_state, execute_before, ...)
    GW->>DB: Kiểm tra trùng cmd_id trong command_ledger
    alt Trùng cmd_id + khác payload bất biến
        GW-->>BE: protocol.error (COMMAND_ID_CONFLICT) + Close 1008
    else Trùng cmd_id + cùng payload + đã có evidence
        GW-->>BE: Gửi lại command.evidence gốc (Không gửi Serial)
    else Lệnh mới hợp lệ
        GW->>DB: Cập nhật manual_override_until = max(cũ, mới)
        alt Vi phạm Clock / Quá hạn execute_before / Đang khóa Manual hoặc LED Alert
            GW->>DB: Lưu bền vững NEVER_FORWARDED (CLOCK_UNTRUSTED / COMMAND_EXPIRED / PRIORITY_BLOCKED)
            GW-->>BE: command.evidence (kind: NEVER_FORWARDED)
        else Đủ điều kiện thực thi
            GW->>DB: Cấp source_revision mới + Lưu bền vững trạng thái MAY_SEND
            GW->>YB: UART Frame: {"t":"cmd","cmd_id":...,"dev":...,"state":...}*CRC8
            YB->>YB: Thực thi GPIO/PWM (Quạt / Servo / LED) & Cập nhật LCD
            YB-->>GW: UART Frame: {"t":"ack","cmd_id":...,"outcome":"APPLIED","state":...}*CRC8
            GW->>DB: Lưu bền vững evidence MICROBIT_ACK (APPLIED / FAILED)
            GW-->>BE: command.evidence (kind: MICROBIT_ACK)
            BE->>GW: command.receipt (ACCEPTED / DUPLICATE)
            GW->>DB: Đánh dấu receipt_status = ACCEPTED (Giữ vĩnh viễn bản ghi)
        end
    end
```

### 6.3. Bộ Phân xử Ưu tiên Đèn Cảnh báo (`led_arbiter.py`)

Lớp `LedArbiter` quản lý bản tin `led.alert.state` cho thiết bị `led-01` theo đúng quy tắc của Backend:
- Tập lý do `reasons` là mảng sắp xếp theo bảng chữ cái của hai nguồn độc lập: `"DISCONNECT"` (khi mất kết nối WS) và `"SECURITY"` (khi `alarm.desired.security == True`).
- Khi `reasons` khác rỗng → `state = "ACTIVE"`; khi rỗng → `state = "INACTIVE"`.
- **Quy tắc tăng bộ đếm:**
  - `source_revision` (chung với không gian revision của `led-01`) **chỉ tăng thêm 1 khi có sự chuyển đổi trạng thái hoặc thay đổi tập `reasons`**.
  - `report_sequence` tăng thêm 1 cho **mọi bản tin `led.alert.state` được phát ra** (bao gồm cả bản tin làm tươi định kỳ mỗi `4.0 giây`), và được **đặt lại về `1`** mỗi khi nhận `control.sync` mới cho `led-01`.
  - Trường `observed_at` được đảm bảo tăng nghiêm ngặt (`strict_ts_now_after`) ngay cả khi 2 sự kiện xảy ra trong cùng một micro-giây.

---

## 7. Thiết kế Cơ sở dữ liệu Bền vững SQLite tại Biên (`ledger.db`)

Lớp [`DurableStorage`](file:///media/kien/Data/Học tập/hoc_tren_truong/HK261/Đồ án đa ngành/michan/src/hardware/gateway/storage.py) quản lý cơ sở dữ liệu SQLite với cấu hình `PRAGMA journal_mode = WAL` và `PRAGMA synchronous = FULL`, bọc mọi thao tác ghi trong giao dịch `BEGIN IMMEDIATE`.

```mermaid
erDiagram
    meta {
        TEXT key PK "ledger_id"
        TEXT value "UUID v4 cố định suốt đời Gateway"
    }
    settings_state {
        INTEGER id PK "Luôn bằng 1"
        INTEGER version "config_version đơn điệu"
        TEXT automation_mode "Suggest | Auto"
        REAL temperature_threshold "0.0 .. 50.0 (bước 0.1)"
        TEXT updated_at "RFC3339 UTC"
    }
    device_control_state {
        TEXT device_id PK "fan-01 | servo-01 | led-01"
        INTEGER source_revision "Tăng đơn điệu theo mọi tác động"
        INTEGER control_version "Max control_version đã sync"
        TEXT manual_override_until "Thời hạn khóa thủ công (nullable)"
        TEXT last_sync_id "UUID sync_id gần nhất"
        TEXT confirmed_state "ON | OFF | OPEN | CLOSED"
        TEXT updated_at "RFC3339 UTC"
    }
    alarm_state {
        INTEGER id PK "Luôn bằng 1"
        INTEGER version "version đơn điệu"
        INTEGER security "0 | 1"
        INTEGER sound_requested "0 | 1"
        TEXT updated_at "RFC3339 UTC"
    }
    command_ledger {
        TEXT cmd_id PK "UUID lệnh (Append-only, không bao giờ xóa)"
        TEXT device_id "Thiết bị đích"
        INTEGER device_sequence "Thứ tự lệnh từ Backend"
        TEXT intent "TURN_ON_FAN | OPEN_DOOR | ..."
        TEXT requested_state "ON | OFF | OPEN | CLOSED"
        TEXT accepted_at "RFC3339 UTC"
        TEXT dispatch_started_at "RFC3339 UTC"
        TEXT execute_before "Hạn chót thực thi"
        TEXT manual_override_until "Nullable"
        TEXT original_connection_id "UUID phiên phát lệnh gốc"
        TEXT command_source "UI_BUTTON | VOICE | TEMP_RULE | ..."
        INTEGER source_revision "Revision đã cấp (Nullable nếu NEVER_FORWARDED)"
        TEXT status "MAY_SEND | EVIDENCE | NEVER_FORWARDED"
        TEXT evidence_json "Toàn bộ JSON object evidence gốc"
        TEXT receipt_status "NULL | ACCEPTED | DUPLICATE | CONFLICT"
        INTEGER result_version "Version kết quả từ Backend"
    }
    telemetry_buffer {
        TEXT event_id PK "Định danh mẫu đo duy nhất"
        TEXT sensor_id "dht-01 | ldr-01 | reed-01"
        TEXT measured_at "Thời điểm đo gốc (không đổi khi replay)"
        TEXT payload_json "Gói telemetry.event gốc"
        TEXT status "PENDING | QUARANTINED"
        INTEGER attempts "Số lần đã gửi"
        REAL next_retry_at "Mốc epoch được phép gửi lại (>= 10s)"
    }
    led_state {
        INTEGER id PK "Luôn bằng 1"
        TEXT sync_id "UUID sync hiện hành của led-01"
        INTEGER report_sequence "Tăng mỗi lần báo cáo, reset về 1 khi sync mới"
        INTEGER source_revision "Tăng khi đổi trạng thái/reasons"
        TEXT state "INACTIVE | ACTIVE"
        TEXT reasons "JSON array sorted"
        TEXT observed_at "RFC3339 tăng nghiêm ngặt"
    }
```

---

## 8. Hệ thống Giả lập Phần cứng (Hardware-in-the-Loop Simulator)

Để phát triển và kiểm thử toàn diện khi không có mạch Yolo:Bit vật lý, gói `src/hardware/simulator/` cung cấp môi trường giả lập phần cứng sát thực tế:

1. **Cổng Serial ảo qua Nhân Linux (`open_pty_pair` trong `virtual_serial.py`):**
   - Sử dụng lời gọi hệ thống `pty.openpty()` của Linux để tạo một cặp thiết bị đầu cuối giả lập thực thụ (ví dụ `/dev/pts/4`) ở chế độ Raw TTY (`tty.setraw`), hoặc dùng `VirtualSerialLink` (ống dẫn có khóa đồng bộ đa luồng trong bộ nhớ).
   - Gateway giao tiếp với đầu bên này hoàn toàn bằng byte dòng lệnh `<JSON>*<CRC8>\n` y hệt như đang cắm cáp USB vào mạch Yolo:Bit thật.
2. **Mạch Yolo:Bit Ảo (`VirtualYoloBit` trong `virtual_yolobit.py`):**
   - Chạy một luồng nền độc lập thực thi chính lớp `FirmwareController` gắn với `MockHAL`.
   - Cho phép kịch bản kiểm thử thay đổi nhiệt độ, độ ẩm, ánh sáng, khoảng cách siêu âm, hoặc bơm lỗi đứt dây cảm biến (`fail_dht()`, `fail_light()`, `fail_distance()`) theo thời gian thực và quan sát phản ứng trên màn hình LCD 16x2, 4 LED RGB, góc quay Servo SG90, tốc độ PWM Quạt và loa Buzzer.
3. **Kịch bản Mô phỏng Trực quan (`demo_visual.py`):**
   - Hiển thị trực tiếp khung màn hình LCD 16x2 và bảng thông số vật lý của bộ Yolo:Home Kit qua 4 giai đoạn vận hành tiêu biểu ngay trên màn hình Terminal.

---

## 9. Kịch bản Kiểm thử & Kết quả Thực nghiệm (55 Test Cases)

Toàn bộ phân hệ đã được kiểm chứng bằng **55 bài kiểm thử tự động** (`pytest`), đạt tỷ lệ **55/55 PASS (100%)** trong thời gian **~2.95 giây**. Bảng dưới đây tổng hợp chi tiết các nhóm kiểm thử (có thể trích dẫn trực tiếp vào **Chương 5: Thử nghiệm và Đánh giá** của báo cáo):

| Nhóm Kiểm thử (File Test) | Số lượng Test | Các kịch bản & Trường hợp biên (Edge Cases) được kiểm chứng | Kết quả |
| :--- | :-: | :--- | :-: |
| **1. Giao thức UART & CRC8**<br/>(`test_serial_protocol.py`) | **10** | - Kiểm tra vector chuẩn `crc8_ccitt("123456789") == 0xF4`.<br/>- Đóng gói JSON compact + hậu tố `*XX\n` và giải mã chuỗi tiếng Việt Unicode.<br/>- Từ chối frame thiếu CRC, sai CRC (đảo bit), JSON hỏng, hoặc không phải JSON object.<br/>- Chặn mã hóa giá trị `NaN`/`Infinity`.<br/>- Kiểm tra `LineFramer` ghép dòng bị cắt mảnh và tự động xả bỏ khi gặp dòng rác vượt quá giới hạn bộ đệm. | **10/10 PASS** |
| **2. Logic Firmware Yolo:Bit**<br/>(`test_firmware_controller.py`) | **16** | - Điều khiển Quạt (`fan-01` PWM 80%/0%), Chốt cửa (`servo-01` góc 90°/0°), Đèn (`led-01` RGB).<br/>- Tính lũy đẳng (Idempotency) với ring-buffer 16 `cmd_id`: gửi lặp `cmd_id` trả đúng ACK cũ, không kích phần cứng lần 2.<br/>- Chặn lệnh không hợp lệ (`INVALID_COMMAND`) và bắt lỗi phần cứng `HALError` trả `DEVICE_FAILURE`.<br/>- Giải thuật **Hysteresis (12..15cm) + Debounce (2 mẫu)** cho cảm biến siêu âm cửa.<br/>- Hiển thị chính xác 16 ký tự/dòng trên **LCD 16x2** ở cả 4 chế độ (Bình thường, Lỗi DHT `-999`, Cảnh báo `SECURITY`, Mất mạng `DISCONNECT`).<br/>- Chớp LED Đỏ/Xanh + còi Buzzer khi báo động; xóa cảnh báo không tự khôi phục màu LED cũ.<br/>- **Offline Auto Mode**: tự bật quạt khi mất mạng + nhiệt độ vượt ngưỡng, và tôn trọng khóa `fan_locked`. | **16/16 PASS** |
| **3. Lưu trữ Bền vững SQLite**<br/>(`test_gateway_storage.py`) | **11** | - Bảo toàn `ledger_id` cố định qua các lần đóng/mở database.<br/>- Versioning cho `settings_state`: chấp nhận version mới, báo `duplicate` khi trùng, báo `conflict` khi cùng version khác nội dung, bỏ qua `stale`.<br/>- Validate chặt miền giá trị `temperature_threshold` (`0..50`, bước `0.1`).<br/>- Gộp đơn điệu (`max`) cho `source_revision`, `control_version` và so sánh thời điểm thực (instant) cho `manual_override_until` ở các múi giờ khác nhau.<br/>- Từ chối `control.sync` khi `expected_ledger_id` không khớp.<br/>- Vòng đời `command_ledger` (`MAY_SEND` → `EVIDENCE` → `ACCEPTED`) và giới hạn dung lượng, quarantine, retry của `telemetry_buffer`. | **11/11 PASS** |
| **4. Bộ Phân xử LED Cảnh báo**<br/>(`test_led_arbiter.py`) | **9** | - Khởi tạo `INACTIVE`, tăng `source_revision` đúng 1 lần khi chuyển trạng thái (`SECURITY` / `DISCONNECT`), giữ nguyên `source_revision` khi refresh định kỳ.<br/>- Sắp xếp thứ tự từ điển `["DISCONNECT", "SECURITY"]`.<br/>- Reset `report_sequence = 1` khi nhận `control.sync` mới cho `led-01` nhưng vẫn bảo toàn `source_revision` cao nhất.<br/>- Đảm bảo `observed_at` luôn tăng nghiêm ngặt (`current > previous`). | **9/9 PASS** |
| **5. Tích hợp Toàn trình E2E v3**<br/>(`test_e2e_v3_integration.py`) | **9** | - Chạy toàn luồng `VirtualYoloBit ↔ Serial ↔ GatewayService ↔ MockBackendV3`.<br/>- Handshake v3, đồng bộ `control.sync` (3 thiết bị), `settings.snapshot`, `alarm.desired`, thực thi lệnh Quạt/Servo, nhận `command.evidence` (`MICROBIT_ACK`), `command.receipt` và truy vấn `command.query` (`EVIDENCE`).<br/>- Từ chối lệnh ngay tại Gateway (`NEVER_FORWARDED`) không chạm tới Yolo:Bit khi: quá hạn `execute_before` (`COMMAND_EXPIRED`), vướng khóa thủ công (`PRIORITY_BLOCKED`), đèn đang cảnh báo (`PRIORITY_BLOCKED`), hoặc đồng hồ không tin cậy (`CLOCK_UNTRUSTED`).<br/>- Khi Yolo:Bit mất phản hồi Serial ACK: giữ trạng thái `MAY_SEND`, trả `UNRESOLVED` khi bị query, không bịa ACK.<br/>- Đệm telemetry khi mất mạng và phát lại với `is_replay: true` sau khi kết nối lại; xử lý `RATE_LIMITED` và gửi lại `command.evidence` chưa nhận receipt sau khi reconnect. | **9/9 PASS** |
| **TỔNG CỘNG** | **55** | **Bao phủ toàn bộ luồng nghiệp vụ và xử lý ngoại lệ phần cứng + Gateway v3** | **55/55 PASS** |

---

## 10. Hướng dẫn Cài đặt, Chạy Mô phỏng & Nạp Mạch Thật

### 10.1. Cài đặt Môi trường trên Máy tính (Linux / macOS / Windows)

Từ thư mục gốc của dự án (`michan/`):

```bash
# 1. Cài đặt các thư viện cần thiết (nếu chưa cài)
python3 -m pip install -r src/hardware/requirements.txt
```

### 10.2. Chạy Kiểm thử & Mô phỏng Trực quan (Không cần mạch thật)

Bạn có thể kiểm tra ngay toàn bộ hoạt động của hệ thống bằng 2 câu lệnh sau tại thư mục gốc `michan/`:

**Cách 1 — Chạy bộ 55 bài kiểm thử tự động (Unit + E2E Integration):**
```bash
python3 -m pytest src/hardware -v
```

**Cách 2 — Chạy kịch bản Demo Trực quan (Xem màn hình LCD 16x2, LED RGB, Quạt, Servo, Còi hú qua từng bước):**
```bash
PYTHONPATH=src/hardware python3 -m simulator.demo_visual
```

Kết quả hiển thị mẫu của `demo_visual.py`:
```text
Khoi tao thanh cong he thong mo phong Mi-chan Hardware (v3)!
  - WebSocket Backend : ws://127.0.0.1:36319/ws/v1/gateway (subprotocol: michan.gateway.v3)
  - Serial Transport  : Linux PTY (/dev/pts/4) @ 115200 8N1 (JSON + CRC8)
  - Durable SQLite DB : /tmp/michan-hw-demo-.../ledger.db

====================================================================
  BUOC 1: Khoi dong, Dong bo Settings/Control & Doc Cam bien ban dau
====================================================================
  +------------------+   [Yolo:Home Kit Physical State]
  | T:29.5C H:72%    |   * DHT20      : 29.5°C, 72% (ok=True)
  | L:0450 F:0 D:CLS |   * Light (LDR): 450 raw (0..1023)
  +------------------+   * Ultrasonic : 8.0 cm (door_open=0)
       LCD 16x2 (I2C)    * Mini Fan   : OFF (0% PWM)
                         * SG90 Servo : CLOSED (0°)
                         * 4x RGB LED : RGB(0, 0, 0) | Arbiter=INACTIVE []
                         * Buzzer     : SILENT
```

**Cách 3 — Chạy Gateway kết nối trực tiếp vào Backend thật nhưng dùng mạch Yolo:Bit giả lập (`--simulate`):**
Khi bạn muốn ghép nối với server FastAPI của nhóm Backend trên máy mà chưa cắm mạch Yolo:Bit:
```bash
cd src/hardware
export GATEWAY_ID="gateway-01"
export GATEWAY_CREDENTIAL="<khóa-bí-mật-do-backend-cấp>"
python3 -m gateway.runner --ws-url ws://127.0.0.1:8000/ws/v1/gateway --db ledger.db --simulate
```

### 10.3. Hướng dẫn Nạp Firmware lên Mạch Yolo:Bit Thật & Chạy Thực tế

Khi có bộ **Yolo:Home Kit + Mạch Yolo:Bit**:
1. **Cắm dây phần cứng:** Cắm đúng các module vào Shield mở rộng theo **Bảng Pinout tại Mục 3.2**.
2. **Nạp các file MicroPython lên mạch Yolo:Bit:**
   Sử dụng công cụ `mpremote` (hoặc Thonny IDE chọn interpreter `MicroPython (ESP32)` trên cổng `/dev/ttyUSB0` hoặc `/dev/ttyACM0`) để chép các file trong `src/hardware/firmware/` lên thư mục gốc của Yolo:Bit:
   ```bash
   cd src/hardware/firmware
   mpremote connect /dev/ttyUSB0 cp config.py serial_protocol.py hal_base.py hal_yolobit.py timing.py controller.py main.py :
   mpremote connect /dev/ttyUSB0 reset
   ```
   Nếu gặp lỗi thiếu `monotonic`, nạp lại `main.py`, `controller.py` và file mới `timing.py`, rồi reset mạch. Firmware dùng `ticks_ms()`/`ticks_diff()` trên MicroPython để tính thời gian và xử lý bộ đếm quay vòng; simulator trên CPython tiếp tục dùng `time.monotonic()`.
3. **Khởi chạy IoT Gateway kết nối với cổng Serial thật:**
   ```bash
   cd src/hardware
   export GATEWAY_ID="gateway-01"
   export GATEWAY_CREDENTIAL="<khóa-bí-mật-do-backend-cấp>"
   python3 -m gateway.runner \
     --ws-url ws://127.0.0.1:8000/ws/v1/gateway \
     --serial-port /dev/ttyUSB0 \
     --baudrate 115200 \
     --db ledger.db
   ```

---

## 11. Biến Môi trường & Tham số Cấu hình

Gateway đọc cấu hình tự động qua `GatewayConfig.from_env()` tại [`src/hardware/gateway/config.py`](file:///media/kien/Data/Học tập/hoc_tren_truong/HK261/Đồ án đa ngành/michan/src/hardware/gateway/config.py):

| Biến môi trường | Giá trị mặc định | Mô tả chi tiết |
| :--- | :--- | :--- |
| `MICHAN_WS_URL` | `ws://127.0.0.1:8000/ws/v1/gateway` | Địa chỉ WebSocket của Backend (`ws://` cho local, `wss://` cho môi trường triển khai). |
| `GATEWAY_ID` | `gateway-01` | Định danh của Gateway đã được provision trong Catalog của Backend. |
| `GATEWAY_CREDENTIAL` | *(Rỗng)* | Khóa xác thực Bearer Token (ít nhất 32 byte ngẫu nhiên base64url). Được ẩn hoàn toàn khỏi `repr` và log. |
| `MICHAN_SERIAL_PORT` | `/dev/ttyUSB0` | Đường dẫn cổng UART nối với mạch Yolo:Bit. |
| `MICHAN_SERIAL_BAUD` | `115200` | Tốc độ truyền UART (`115200 8N1`). |
| `MICHAN_GATEWAY_DB` | `ledger.db` | Đường dẫn file SQLite lưu trữ bền vững của Gateway. |
| `MICHAN_STRICT_CRC` | `true` | Bật kiểm tra bắt buộc mã CRC-8-CCITT trên từng dòng UART. |
| `MICHAN_HANDSHAKE_TIMEOUT` | `5.0` | Thời gian tối đa (giây) chờ frame `connection.ready` sau khi mở WebSocket. |
| `MICHAN_HEARTBEAT_TIMEOUT` | `60.0` | Thời hạn liveness (giây); quá hạn không có `heartbeat.request` hợp lệ sẽ đóng socket với mã `4000`. |
| `MICHAN_SEND_TIMEOUT` | `5.0` | Timeout (giây) cho mỗi thao tác gửi frame qua WebSocket writer. |
| `MICHAN_RECONNECT_MAX` | `30.0` | Trần thời gian chờ kết nối lại tối đa (giây) trong công thức `U(0, min(30, 2^n))`. |
| `MICHAN_RECONNECT_RESET_AFTER` | `60.0` | Thời gian duy trì `ONLINE` liên tục (giây) để đặt lại bậc backoff `n = 0`. |
| `MICHAN_TELEMETRY_RATE` | `10.0` | Giới hạn tốc độ gửi bản tin cảm biến tối đa (messages/giây). |
| `MICHAN_CONTROL_RATE` | `20.0` | Giới hạn tốc độ gửi bản tin điều khiển/receipt tối đa (messages/giây). |
| `MICHAN_TELEMETRY_INFLIGHT` | `32` | Số lượng bản tin `telemetry.event` tối đa được phép chờ `telemetry.result` cùng lúc. |
| `MICHAN_TELEMETRY_RETRY` | `10.0` | Khoảng thời gian tối thiểu (giây) trước khi thử gửi lại cùng một `event_id` chưa nhận được phản hồi. |
| `MICHAN_TELEMETRY_RETRY_FLOOR` | `10.0` | Sàn thời gian chờ tối thiểu (giây) khi bị `RATE_LIMITED` / `BACKPRESSURE`. |
| `MICHAN_TELEMETRY_BUFFER` | `5000` | Sức chứa tối đa của bảng `telemetry_buffer` trong SQLite. |
| `MICHAN_SERIAL_ACK_TIMEOUT` | `3.0` | Thời gian tối đa (giây) chờ bản tin `ack` từ Yolo:Bit qua cáp Serial. |
| `MICHAN_CLOCK_UNCERTAINTY` | `0.5` | Độ bất định đồng hồ/đường truyền (giây) trừ lùi khi xét hạn `execute_before`. |
| `MICHAN_CLOCK_TRUSTED` | `true` | Trạng thái tin cậy của đồng hồ hệ thống (`TRUSTED` / `UNTRUSTED`). |
| `MICHAN_LED_REFRESH` | `4.0` | Chu kỳ phát bản tin làm tươi `led.alert.state` (giây), nhỏ hơn ngưỡng hết hạn 8s của Backend. |

---

## 12. Bảng Đối chiếu & Xác nhận Tích hợp với Backend (`BACKEND_HW_INTEGRATION.md`)

Dưới đây là phần trả lời chính thức của nhóm Phần cứng / Gateway cho mẫu đối chiếu ở mục **§12** của tài liệu [`docs/BACKEND_HW_INTEGRATION.md`](file:///media/kien/Data/Học tập/hoc_tren_truong/HK261/Đồ án đa ngành/michan/docs/BACKEND_HW_INTEGRATION.md):

```text
Người phản hồi / ngày / firmware / phiên bản tài liệu:
  - Thành viên 2 (Kỹ sư Phần cứng & IoT Gateway) — Ngày 15/11/2026
  - Firmware: michan-yolobit-micropython v3.0.0 | Gateway: michan-hardware v3.0.0 | Tài liệu: 15/11/2026

WSS/v3/heartbeat/reconnect:
  - Đồng ý 100%. Đã triển khai subprotocol michan.gateway.v3 (schema_version: 3 integer), chờ connection.ready đầu tiên, single writer, ưu tiên heartbeat.response đầu hàng đợi, watchdog 60s đóng 4000, backoff U(0, min(30, 2^n)) và dừng reconnect khi nhận 4001 / 401 / 403 / 426 / 503.

Catalog/Serial/timestamp/buffer:
  - Đồng ý 100%. Giữ nguyên các ID trong catalog của Backend (dht-01, ldr-01, reed-01, fan-01, servo-01, led-01).
  - Cảm biến siêu âm của bộ Yolo:Home Kit được chuẩn hóa thành reed-01 (door_open: 0|1) với giải thuật Hysteresis (12..15cm) + Debounce (2 mẫu).
  - Giao thức Serial dùng <JSON_COMPACT>*<CRC8_CCITT>\n ở 115200 8N1.
  - Telemetry buffer lưu bền vững tối đa 5000 mẫu trong SQLite, giữ nguyên event_id và measured_at gốc khi replay (is_replay: true), tuân thủ sàn retry >= 10s.

Durable settings/control/ledger/original ACK:
  - Đồng ý 100%. SQLite cấu hình WAL + synchronous=FULL.
  - ledger_id được khởi tạo một lần duy nhất và bảo toàn qua mọi lần restart; kiểm tra nghiêm ngặt expected_ledger_id.
  - Lưu MAY_SEND trước khi phát lệnh Serial; Yolo:Bit chỉ phát ACK sau khi hàm GPIO/PWM thực thi xong; Gateway lưu bền vững MICROBIT_ACK trước khi gửi command.evidence.

Deadline/no-late execution/UNKNOWN:
  - Đồng ý 100%. Kiểm tra now + clock_uncertainty < execute_before cả trước khi ghi MAY_SEND và ngay trước khi ghi Serial; quá hạn sinh NEVER_FORWARDED (COMMAND_EXPIRED).
  - Khi Serial timeout chưa có ACK, giữ nguyên trạng thái MAY_SEND và trả UNRESOLVED khi nhận command.query, tuyệt đối không tạo ACK giả.

Manual/Auto/offline/LED/âm thanh:
  - Đồng ý 100%. Khóa manual_override_until giữ max() qua restart và chặn các lệnh TEMP_RULE / RECOMMENDER (PRIORITY_BLOCKED).
  - LedArbiter tổng hợp SECURITY và DISCONNECT, tăng source_revision đúng khi chuyển trạng thái, tăng report_sequence mỗi lần báo cáo (chu kỳ refresh 4.0s).
  - Chế độ Offline Auto hoạt động độc lập tại Yolo:Bit (chỉ kích quạt tại chỗ khi mất kết nối, mode Auto, vượt ngưỡng nhiệt và không bị khóa), không tự chế command.evidence lạ gửi lên Backend.
  - Âm thanh báo động phát qua Buzzer trên mạch Yolo:Bit và phản hồi alarm.applied với delivery_status="SIMULATED" đúng chuẩn schema v3 hiện hành.

Đã thử phần nào? Expected/actual, phiên bản, log không secret:
  - Đã kiểm thử tự động 55/55 test cases (pytest 9.1.1 trên Python 3.14.8, Linux) bao gồm Unit Tests, SQLite Durability Tests, LED Arbiter Tests, Fault Injection Tests và End-to-End Integration Tests qua Linux PTY (/dev/pts/*): Expected = 55 PASS, Actual = 55 PASS (2.95s).
```
