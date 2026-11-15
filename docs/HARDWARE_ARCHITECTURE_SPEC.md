# Đặc tả Kiến trúc & Triển khai Phần cứng + IoT Gateway (Mi-chan Hardware Spec)

> **Phiên bản:** 1.0 (Tương thích `michan.gateway.v3` - `schema_version: 3`)  
> **Đối tượng:** Thành viên 2 (Hardware & IoT Gateway Engineer) & Coding Agent (OpenCode)  
> **Tài liệu tham chiếu bắt buộc:** `docs/BACKEND_HW_INTEGRATION.md`

---

## 1. Mục tiêu & Phạm vi

Module `src/hardware/` chịu trách nhiệm cho 2 lớp dưới cùng của hệ thống Nhà thông minh Mi-chan:
1. **Lớp Thiết bị (Edge / Firmware Yolo:Bit):** Chạy MicroPython trên mạch **Yolo:Bit (ESP32)** gắn với bộ **Yolo:Home Kit** (DHT20/DHT11, Cảm biến ánh sáng, Cảm biến siêu âm làm cảm biến cửa, Quạt Mini Motor, Servo SG90 chốt cửa, 4 LED RGB NeoPixel, Màn hình LCD 16x2 I2C, Loa Buzzer tích hợp).
2. **Lớp Trạm trung chuyển (IoT Gateway Python):** Giao tiếp UART Serial với Yolo:Bit và nối WebSocket subprotocol `michan.gateway.v3` (`schema_version: 3`) với Backend FastAPI, có cơ sở dữ liệu bền vững SQLite (`ledger.db`) xử lý đầy đủ: Heartbeat, Telemetry Buffering & Replay, Settings Sync, Control Sync, Durable Command Ledger, Original ACK Evidence, LED Alert Arbiter (`SECURITY` / `DISCONNECT`), Alarm v3 và Offline Auto Rule.
3. **Lớp Mô phỏng Phần cứng (Hardware-in-the-Loop Simulator):** Cho phép chạy và kiểm thử tự động **100% logic của Firmware Yolo:Bit + Serial UART (qua Linux `pty` hoặc in-memory bridge) + Gateway v3 + Mock Backend v3** trên máy tính mà không cần cắm mạch Yolo:Bit vật lý.

---

## 2. Cấu trúc thư mục `src/hardware/`

```text
src/hardware/
├── README.md                        # Hướng dẫn cài đặt, sơ đồ chân, cách chạy thật & chạy giả lập
├── pyproject.toml                   # Khai báo dependencies (websockets, pyserial, pytest, pytest-asyncio)
├── requirements.txt                 # Danh sách package cố định cho môi trường Python
├── firmware/                        # Mã nguồn MicroPython nạp lên mạch Yolo:Bit
│   ├── __init__.py
│   ├── config.py                    # Cấu hình chân GPIO (Pinout), ngưỡng siêu âm, chu kỳ đo, I2C addr
│   ├── serial_protocol.py           # Đóng gói / giải mã khung truyền JSON-CRC8 trên UART
│   ├── hal_base.py                  # Interface trừu tượng (Hardware Abstraction Layer)
│   ├── hal_yolobit.py               # Driver thật trên Yolo:Bit (machine.Pin/PWM/ADC/I2C, neopixel, dht20, lcd1602)
│   ├── hal_mock.py                  # Driver giả lập trên PC (lưu trạng thái LCD, LED, Fan, Servo, Buzzer, bơm sensor)
│   ├── controller.py                # Logic lõi của Yolo:Bit (đọc sensor, debounce, xử lý cmd, trả ACK, LCD, offline)
│   └── main.py                      # Entry point chạy trên mạch Yolo:Bit
├── gateway/                         # Mã nguồn Python IoT Gateway (chạy trên PC / Raspberry Pi)
│   ├── __init__.py
│   ├── config.py                    # Cấu hình Gateway (WS URL, Credential, Serial port, SQLite path, timing)
│   ├── models.py                    # Dataclasses / Validators cho toàn bộ bản tin michan.gateway.v3
│   ├── storage.py                   # Durable SQLite Ledger (settings, control_sync, command_ledger, telemetry_buffer, alarm)
│   ├── serial_link.py               # Giao tiếp PySerial bất đồng bộ / thread-safe với Yolo:Bit + correlation cmd_id
│   ├── led_arbiter.py               # Bộ phân xử ưu tiên LED (SECURITY / DISCONNECT) & phát snapshot led.alert.state
│   ├── ws_client.py                 # WebSocket v3 client (1 writer, heartbeat ưu tiên, rate-limiter, reconnect backoff)
│   ├── service.py                   # Điều phối trung tâm giữa SerialLink, DurableStorage, LedArbiter và WsClient
│   └── runner.py                    # CLI khởi chạy Gateway (hỗ trợ cả cổng Serial thật và Virtual Yolo:Bit pty)
├── simulator/                       # Công cụ giả lập mạch Yolo:Bit & kịch bản demo không cần mạch thật
│   ├── __init__.py
│   ├── virtual_serial.py            # Tạo cặp cổng Serial ảo bằng pty.openpty() (Linux) hoặc Pipe/Socket bridge
│   ├── virtual_yolobit.py           # Tiến trình chạy firmware/controller.py với hal_mock.py nối qua cổng Serial ảo
│   └── mock_backend_v3.py           # Mock WebSocket Server chuẩn michan.gateway.v3 để test độc lập toàn luồng
└── tests/                           # Bộ kiểm thử tự động (Unit + Integration + Fault Injection)
    ├── conftest.py
    ├── test_serial_protocol.py      # Test đóng gói, CRC8, chống nhiễu rác trên đường Serial
    ├── test_firmware_controller.py  # Test đọc cảm biến (-999, debounce siêu âm), điều khiển thiết bị, LCD 16x2, ACK
    ├── test_gateway_storage.py      # Test tính bền vững SQLite qua restart, idempotency, conflict, ledger binding
    ├── test_led_arbiter.py          # Test ưu tiên LED (SECURITY/DISCONNECT), chặn lệnh thường, report_sequence
    └── test_e2e_v3_integration.py   # Test toàn trình: Virtual Yolo:Bit <-> Serial <-> Gateway <-> Mock Backend v3
```

---

## 3. Sơ đồ cắm dây chuẩn (Pinout) trên Yolo:Home Kit & Ánh xạ Catalog

| Thiết bị Yolo:Home Kit | Cổng trên Shield | Chân GPIO Yolo:Bit | Ánh xạ Catalog (`gateway-01`) | Quy ước dữ liệu & Trạng thái |
| :--- | :--- | :--- | :--- | :--- |
| **DHT20 (hoặc DHT11)** | Cổng **I2C 1** | `P19 (SCL)`, `P20 (SDA)` | `dht-01` | `temperature` (`-20..80` °C, làm tròn 1 chữ số thập phân), `humidity` (`0..100` %). Khi lỗi cảm biến trả `-999`. |
| **Màn hình LCD 16x2** | Cổng **I2C 2** | `P19 (SCL)`, `P20 (SDA)` | *(Local Display)* | Địa chỉ I2C `0x21` (hoặc `0x27`/`0x3E`). Hiển thị 2 dòng x 16 ký tự tại chỗ. |
| **Cảm biến Ánh sáng** | Cổng **P1** | `P1` (ADC) | `ldr-01` | Đọc ADC và quy đổi ra số nguyên `light` trong miền `0..1023` (`unit: raw`). |
| **Cảm biến Siêu âm** | Cổng **P2/P12** | `Trig: P2`, `Echo: P12` | `reed-01` | Đo khoảng cách `dist_cm` tới cánh cửa. `dist_cm <= 12.0` cm → Cửa đóng (`door_open: 0`); `dist_cm > 15.0` cm → Cửa mở (`door_open: 1`). Giữa 12..15 cm giữ trạng thái cũ (hysteresis) + debounce 2 mẫu liên tiếp. |
| **Động cơ Quạt (Motor)** | Cổng **P10** | `P10` (PWM) | `fan-01` (`FAN`) | `ON` → PWM duty 80% (quạt quay); `OFF` → PWM duty 0% (quạt dừng). |
| **Servo SG90 (Chốt cửa)** | Cổng **P16 (S1)** | `P16` (PWM 50Hz) | `servo-01` (`SERVO`) | `OPEN` → Góc `90°`; `CLOSED` → Góc `0°`. |
| **4 LED RGB (NeoPixel)** | Cổng **P14** | `P14` (WS2812B 4 bóng) | `led-01` (`LED`) | - Bình thường (`overlay=INACTIVE`): `ON` → 4 LED sáng trắng ấm `(255, 240, 200)`; `OFF` → `(0, 0, 0)`.<br>- Cảnh báo (`overlay=ACTIVE`): nếu có `SECURITY` → chớp nháy Đỏ/Xanh `(255,0,0)` / `(0,0,255)`; nếu chỉ có `DISCONNECT` → chớp Vàng cam `(255,140,0)`. Khi hết cảnh báo, **không tự khôi phục màu cũ**, chuyển về tắt `(0,0,0)` trừ khi có lệnh mới (đúng §8). |
| **Loa Buzzer tích hợp** | Trên mạch Yolo:Bit | Pin Buzzer nội bộ | `alarm.desired` | Khi `sound_requested=True` → phát âm báo động ngắt quãng; `False` → tắt âm. |

### Quy ước hiển thị LCD 16x2 (đúng 16 ký tự mỗi dòng, pad khoảng trắng):
- **Khi bình thường (`overlay == INACTIVE`):**
  - Dòng 1: `T:29.5C H:72%   ` (Nếu DHT lỗi: `T:ERR   H:ERR   `)
  - Dòng 2: `L:0450 F:1 D:CLS` (`F:1`/`F:0` là trạng thái quạt, `D:OPN`/`D:CLS` là trạng thái cửa từ cảm biến siêu âm)
- **Khi có cảnh báo (`overlay == ACTIVE`):**
  - Nếu có `SECURITY` trong `reasons`:
    - Dòng 1: `! CANH BAO AN ! `
    - Dòng 2: `CUA MO TRAI PHEP`
  - Nếu chỉ có `DISCONNECT`:
    - Dòng 1: `! MAT KET NOI ! `
    - Dòng 2: `T:29.5C F:1 D:CLS`

---

## 4. Giao thức Serial UART giữa Gateway ↔ Yolo:Bit

- **Tốc độ Baud:** `115200`, `8N1`, UTF-8, phân tách bản tin bằng ký tự xuống dòng `\n`.
- **Khung truyền (Framing & Checksum):**
  - Mỗi dòng có dạng: `<JSON_COMPACT>*<CRC8_HEX_2_CHARS>\n` (hoặc hỗ trợ chế độ chấp nhận JSON thuần khi debug nếu cấu hình `strict_crc=False`, nhưng mặc định luôn phát kèm `*XX` với CRC-8-CCITT polynomial `0x07` tính trên chuỗi UTF-8 của `<JSON_COMPACT>`).
  - Nếu bên nhận thấy sai CRC8 hoặc JSON hỏng: bỏ qua dòng đó, tăng bộ đếm lỗi framing, tuyệt đối không làm treo luồng đọc.

### Các loại gói tin Serial:

1. **Telemetry (`Yolo:Bit -> Gateway`)** — gửi định kỳ mỗi `2.0s` (hoặc gửi ngay khi `door.open` vừa chuyển trạng thái):
   ```json
   {"t":"tel","seq":101,"dht":{"temp":29.5,"hum":70.0,"ok":true},"ldr":{"light":420,"ok":true},"door":{"open":0,"dist_cm":8.5,"ok":true}}
   ```
   - Nếu cảm biến DHT lỗi: `{"temp":-999,"hum":-999,"ok":false}`.
   - Nếu cảm biến LDR hoặc Siêu âm lỗi: `"ok":false` và giá trị `-1`.

2. **Lệnh điều khiển Actuator (`Gateway -> Yolo:Bit`)**:
   ```json
   {"t":"cmd","cmd_id":"44444444-4444-4444-8444-444444444444","dev":"fan-01","state":"ON"}
   ```
   - `dev`: `"fan-01"` (`state`: `"ON"`|`"OFF"`), `"servo-01"` (`state`: `"OPEN"`|`"CLOSED"`), `"led-01"` (`state`: `"ON"`|`"OFF"`).
   - **Idempotency tại Yolo:Bit:** Yolo:Bit giữ bộ nhớ vòng (ring buffer 16 `cmd_id` gần nhất đã thực thi xong). Nếu nhận lại đúng `cmd_id` vừa thực thi (do lỗi truyền ACK trên cáp Serial), Yolo:Bit trả lại kết quả ACK cũ mà không kích lại phần cứng.
   - Nếu `dev == "led-01"` mà Yolo:Bit đang ở chế độ `led_alert == "ACTIVE"`, Yolo:Bit từ chối thực thi và trả:
     ```json
     {"t":"ack","cmd_id":"...","dev":"led-01","outcome":"FAILED","state":null,"err":"LED_ALERT_ACTIVE"}
     ```

3. **Phản hồi ACK gốc (`Yolo:Bit -> Gateway`)** — **CHỈ gửi sau khi hàm HAL xuất tín hiệu GPIO/PWM đã hoàn tất**:
   ```json
   {"t":"ack","cmd_id":"44444444-4444-4444-8444-444444444444","dev":"fan-01","outcome":"APPLIED","state":"ON","err":null}
   ```
   - Nếu phần cứng báo lỗi (`HALError` / ngoại lệ GPIO):
     ```json
     {"t":"ack","cmd_id":"44444444-4444-4444-8444-444444444444","dev":"fan-01","outcome":"FAILED","state":null,"err":"DEVICE_FAILURE"}
     ```

4. **Cập nhật Overlay Cảnh báo & Cấu hình Offline (`Gateway -> Yolo:Bit`)**:
   ```json
   {"t":"ovl","seq":5,"led_alert":"ACTIVE","reasons":["SECURITY"],"sound":true,"offline_auto":false,"temp_threshold":32.0,"fan_locked":false}
   ```
   - Yolo:Bit phản hồi xác nhận ngắn:
     ```json
     {"t":"ovl_ack","seq":5,"ok":true}
     ```

---

## 5. Đặc tả chi tiết IoT Gateway (`michan.gateway.v3`)

Gateway phải tuân thủ nghiêm ngặt mọi quy tắc trong `docs/BACKEND_HW_INTEGRATION.md`:

### 5.1. Kết nối WebSocket, Handshake & Heartbeat (§2, §3)
- Kết nối tới `ws_url` (mặc định `ws://127.0.0.1:8000/ws/v1/gateway`) với:
  - Header `Authorization: Bearer <GATEWAY_CREDENTIAL>` (đọc từ biến môi trường, không bao giờ in ra log).
  - Subprotocol: `michan.gateway.v3`. Nếu server không chọn `michan.gateway.v3`, đóng kết nối ngay và dừng.
- Sau khi upgrade 101, đợi frame đầu tiên là `connection.ready` (timeout 5s). Lưu `connection_id` của phiên hiện hành. Chưa gửi bất kỳ bản tin nghiệp vụ nào trước khi nhận `connection.ready`.
- **Single Writer & Rate Limiting:**
  - Mọi frame gửi đi đều có `"schema_version": 3` (kiểu `int`, tuyệt đối không phải `3.0` hay chuỗi) và `"gateway_id": "<gateway_id>"`.
  - Kích thước UTF-8 mỗi message $\le 16384$ bytes.
  - Có 2 hàng đợi ưu tiên đẩy qua **1 coroutine writer duy nhất** (timeout mỗi lần send 5s):
    1. **Control Queue (tối đa 20 msg/s):** ưu tiên cao nhất là `heartbeat.response` (luôn đứng đầu hàng đợi để không bao giờ bị nghẽn bởi telemetry/replay), tiếp theo là `settings.applied`, `control.applied`, `alarm.applied`, `led.alert.state`, `command.evidence`, `command.query_result`.
    2. **Telemetry Queue (tối đa 10 msg/s, tối đa 32 in-flight chưa có `telemetry.result`):** gửi `telemetry.event`.
- **Heartbeat:** Khi nhận `heartbeat.request`, kiểm tra `gateway_id` và `heartbeat_id` (32 ký tự hex thường), lập tức xếp `heartbeat.response` vào đầu Control Queue. Theo dõi deadline 60s; nếu quá 60s không có heartbeat hợp lệ từ BE, chủ động đóng socket với code `4000` và chuyển sang trạng thái `DISCONNECT`.
- **Reconnect Backoff:**
  - Khi rớt mạng hoặc nhận close `1000`, `1001`, `1011`, `1013`, `4000`: chuyển LED Arbiter sang có lý do `DISCONNECT`, chờ ngẫu nhiên `U(0, min(30, 2^n))` giây rồi kết nối lại. Reset `n = 0` sau khi duy trì `ONLINE` và có heartbeat hợp lệ đủ 60s.
  - Nếu nhận close `4001` (`SESSION_SUPERSEDED`) hoặc HTTP denial `401`, `403`, `426`, hoặc `503` (`SETUP_REQUIRED` / `CONFIGURATION_ERROR` / `DATA_INTEGRITY_ERROR`): **dừng hẳn auto-reconnect**, giữ nguyên dữ liệu trong SQLite.

### 5.2. Telemetry Buffering, Tiếp nhận & Replay (§4, §5)
- Mỗi bản tin `"tel"` từ Yolo:Bit được tách thành 3 sự kiện cảm biến chuẩn theo catalog:
  1. `sensor_id = "dht-01"`: `measurements = {"temperature": ..., "humidity": ...}` (nếu DHT báo lỗi `-999`, vẫn gửi `-999` hoặc theo đúng giá trị cảm biến để Backend ghi nhận `SENSOR_FAULT` / quality `ALL_INVALID` như §4 & §5 quy định).
  2. `sensor_id = "ldr-01"`: `measurements = {"light": ...}` (kiểu `int` `0..1023`).
  3. `sensor_id = "reed-01"`: `measurements = {"door_open": 0 | 1}` (kiểu `int` `0` hoặc `1`, không gửi boolean).
- Mỗi sự kiện được cấp `event_id` duy nhất (ví dụ `f"{gateway_id}-{sensor_id}-{seq}-{uuid4().hex[:8]}"`), lấy `measured_at` là RFC3339 UTC (`YYYY-MM-DDTHH:MM:SS.ffffffZ`) ngay lúc nhận mẫu từ Serial, và **lưu vào bảng `telemetry_buffer` trong SQLite trước khi gửi mạng**.
- Khi gửi lần đầu lúc đang `ONLINE` trực tiếp: `is_replay: false`. Nếu mẫu đã nằm chờ do mất mạng/reconnect hoặc gửi lại: gửi với `is_replay: true`, **giữ nguyên `event_id`, `measured_at` và `measurements` gốc**.
- Xử lý `telemetry.result`:
  - `ACCEPTED` / `DUPLICATE`: kiểm tra khớp `gateway_id` và `event_id` (cả ngoài envelope lẫn trong `event`), xóa bản ghi khỏi `telemetry_buffer`.
  - `EVENT_ID_CONFLICT` / `INVALID_ENVELOPE` / `INVALID_TIMESTAMP` / `UNKNOWN_ID` / `RELATION_MISMATCH`: đánh dấu `QUARANTINED`, dừng tự động gửi lại.
  - `RATE_LIMITED` / `BACKPRESSURE` / `STORAGE_UNAVAILABLE`: giữ `PENDING`, đặt `next_retry_at = now + max(10, retry_after_seconds)`.
  - `SETUP_REQUIRED` / `CONFIGURATION_ERROR` / `DATA_INTEGRITY_ERROR`: giữ `PENDING`, tạm dừng gửi telemetry cho tới khi phiên mới được khôi phục.
  - Nếu sau `10s` kể từ lúc gửi mà chưa nhận được `telemetry.result`, mới được phép retry cùng `event_id`.
- **Giới hạn bộ nhớ đệm (Buffer Capacity Policy):** Giới hạn tối đa `5000` mẫu trong SQLite. Nếu đầy hoàn toàn, từ chối nhận mẫu định kỳ mới (báo cảnh báo local log) nhưng không bao giờ âm thầm xóa mẫu cũ chưa được ACK.

### 5.3. Settings, Control Sync & Alarm v3 (§6, §8)
- **`settings.snapshot` → `settings.applied`:**
  - Kiểm tra `settings` chỉ có đúng 2 key `automation_mode` (`"Suggest"` | `"Auto"`) và `temperature_threshold` (`0..50`).
  - Nếu `config_version < stored_version`: bỏ qua.
  - Nếu `config_version == stored_version`: nếu cùng payload thì gửi lại `settings.applied`; nếu khác payload thì giữ bản cũ, log lỗi, không gửi receipt.
  - Nếu `config_version > stored_version`: lưu bền vững vào SQLite (`fsync`/commit), đồng bộ xuống Yolo:Bit, rồi gửi `settings.applied`.
- **`control.sync` → `control.applied`:**
  - Nếu `expected_ledger_id` khác `null` và khác `ledger_id` đang lưu trong SQLite: **tuyệt đối không tự tạo hay ghi đè `ledger_id`**, đánh dấu device chưa sync (`UNTRUSTED`/blocked) và log lỗi nghiêm trọng.
  - Ngược lại, cập nhật nguyên tử (atomic transaction) cho `device_id`:
    - `source_revision = max(local_source_revision, incoming.source_revision_floor)`
    - `manual_override_until = max(local_manual_override_until, incoming.manual_override_until)` (nếu incoming là `null`, giữ nguyên `local_manual_override_until`).
    - `control_version = max(local_control_version, incoming.control_version)`
    - `last_sync_id = incoming.sync_id`
  - Gửi `control.applied` chứa `stored_manual_override_until`, `source_revision_floor` (= `local_source_revision`), `ledger_id`, `clock_status`.
  - Riêng với `device_id == "led-01"`, ngay sau khi gửi `control.applied`, phải chụp và gửi bản tin `led.alert.state` với `sync_id` vừa nhận và `report_sequence = 1`.
- **`alarm.desired` → `alarm.applied`:**
  - Lưu bền vững `version`, `security`, `sound_requested` (nếu `version > stored_version`; nếu bằng version và cùng payload thì chỉ gửi lại receipt; nếu bằng version khác payload thì bỏ qua).
  - Cập nhật lý do `SECURITY` trong `LedArbiter` và gửi frame `"ovl"` xuống Yolo:Bit để bật/tắt còi Buzzer + nháy 4 LED RGB.
  - Gửi `alarm.applied` với `version` và `"delivery_status": "SIMULATED"`.

### 5.4. LED Overlay Arbiter (`led.alert.state`) (§8)
- Quản lý tập `reasons` gồm `"SECURITY"` (khi `alarm.security == True`) và `"DISCONNECT"` (khi WebSocket mất kết nối với Backend).
- Nếu `reasons` khác rỗng → `state = "ACTIVE"`, `reasons` được sắp xếp theo thứ tự bảng chữ cái (`["DISCONNECT"]`, `["SECURITY"]`, hoặc `["DISCONNECT", "SECURITY"]`).
- Nếu `reasons` rỗng → `state = "INACTIVE"`, `reasons = []`.
- Mỗi khi `(state, reasons)` thay đổi:
  - Tăng bền vững `source_revision` của `led-01` thêm `1` trong SQLite.
  - Tăng `report_sequence` thêm `1` (trong phạm vi `sync_id` hiện hành của `led-01`).
  - Đẩy ngay frame `"ovl"` xuống Yolo:Bit và gửi ngay `led.alert.state` lên Backend (nếu đang kết nối).
- Định kỳ mỗi **4.0 giây** (nhỏ hơn ngưỡng 5s của Backend), gửi bản tin refresh `led.alert.state` (tăng `report_sequence` thêm 1, nhưng **giữ nguyên `source_revision`** nếu trạng thái không đổi, đảm bảo `observed_at` luôn mới và tăng nghiêm ngặt).

### 5.5. Thực thi Lệnh (`command.execute`), Bằng chứng ACK gốc (`command.evidence`) & Truy vấn (`command.query`) (§7)
- Mỗi `device_id` có một lock tuần tự hóa (serialize gate).
- Khi nhận `command.execute`:
  1. **Kiểm tra trùng `cmd_id` trong `command_ledger`:**
     - So sánh toàn bộ các trường bất biến (`device_id`, `device_sequence`, `intent`, `requested_state`, `accepted_at`, `dispatch_started_at`, `execute_before`, `manual_override_until`, `original_connection_id`, `command_source`).
     - Nếu khác bất kỳ trường nào: giữ bản ghi cũ, đóng WebSocket với code `1008` (`COMMAND_ID_CONFLICT`).
     - Nếu giống hệt và đã có `evidence`: gửi lại đúng `command.evidence` gốc (không gửi Serial lại).
     - Nếu giống hệt và đang ở trạng thái `MAY_SEND` (chưa có ACK): không gửi Serial lại, giữ nguyên `UNRESOLVED`.
  2. **Cập nhật khóa Manual Override (nếu có):**
     - Nếu `command.manual_override_until` khác `null`, cập nhật bền vững `stored_manual_override_until = max(local_lock, command.manual_override_until)` cho `device_id` đó (kể cả khi lệnh sau đó bị từ chối hoặc thất bại).
  3. **Kiểm tra điều kiện từ chối trước Serial (`NEVER_FORWARDED`):**
     - Nếu `clock_status != "TRUSTED"` → tạo và lưu bền vững evidence `NEVER_FORWARDED` với `error_code = "CLOCK_UNTRUSTED"`.
     - Nếu `now + clock_uncertainty_seconds >= execute_before` (mặc định `clock_uncertainty_seconds = 0.5` cho cáp USB Serial local, có thể cấu hình tới `2.0`) → tạo và lưu bền vững evidence `NEVER_FORWARDED` với `error_code = "COMMAND_EXPIRED"`.
     - Nếu `device_id == "led-01"` và `LedArbiter.state != "INACTIVE"` → tạo và lưu bền vững evidence `NEVER_FORWARDED` với `error_code = "PRIORITY_BLOCKED"`.
     - Nếu `command_source in ("TEMP_RULE", "RECOMMENDER")` và `stored_manual_override_until != null` và `now < stored_manual_override_until` → tạo và lưu bền vững evidence `NEVER_FORWARDED` với `error_code = "PRIORITY_BLOCKED"`.
     - Với mọi trường hợp `NEVER_FORWARDED`: `source_revision = null`, `confirmed_state = null`, `applied_at = null`, `gateway_ack_received_at = null`. Lưu vào `command_ledger` rồi gửi `command.evidence`.
  4. **Ghi `MAY_SEND` và chuyển xuống Yolo:Bit qua Serial:**
     - Cấp `source_revision = local_source_revision + 1` cho `device_id`.
     - Lưu bền vững trạng thái `MAY_SEND` + `source_revision` vào SQLite **trước khi ghi ra cổng Serial**.
     - Kiểm tra lại `now + clock_uncertainty_seconds < execute_before` ngay sát lúc ghi Serial.
     - Gửi gói `{"t":"cmd","cmd_id":...,"dev":...,"state":...}` xuống Yolo:Bit và chờ ACK khớp `cmd_id` (timeout chờ Serial ACK mặc định 3.0s, nhưng không vượt quá `execute_before`).
  5. **Khi nhận ACK từ Yolo:Bit:**
     - Nếu `outcome == "APPLIED"` và `state == requested_state`:
       - Tạo evidence `kind = "MICROBIT_ACK"`, `outcome = "APPLIED"`, `confirmed_state = requested_state`, `error_code = null`, `applied_at = gateway_ack_received_at`, `durably_stored_at`.
       - Cập nhật `confirmed_state` của thiết bị trong SQLite, lưu evidence vào `command_ledger`, rồi gửi `command.evidence`.
     - Nếu `outcome == "FAILED"`:
       - Tạo evidence `kind = "MICROBIT_ACK"`, `outcome = "FAILED"`, `confirmed_state = null`, `error_code = "DEVICE_FAILURE"`.
       - Lưu evidence vào `command_ledger`, rồi gửi `command.evidence`.
     - Nếu hết thời gian chờ Serial mà Yolo:Bit không phản hồi: giữ nguyên trạng thái `MAY_SEND` trong SQLite (không bịa ACK, để Backend chuyển sang `UNKNOWN`). Nếu ACK đến muộn sau đó, vẫn lưu evidence và forward lên Backend.
  6. **Khi nhận `command.receipt` từ Backend:**
     - Đánh dấu evidence đã được Backend xác nhận (`ACCEPTED` / `DUPLICATE` / `CONFLICT`), không gửi lại nữa, nhưng **không bao giờ xóa bản ghi khỏi `command_ledger`** để phục vụ `command.query` về sau.
  7. **Khi nhận `command.query` từ Backend:**
     - Chỉ đọc `command_ledger` trong SQLite (tuyệt đối không gửi Serial):
       - Nếu đã có `evidence` → trả `command.query_result` với `lookup_status = "EVIDENCE"` và nguyên bản `evidence`.
       - Nếu đang là `MAY_SEND` → trả `lookup_status = "UNRESOLVED"`, `evidence = null`.
       - Nếu chưa từng thấy `cmd_id` → trả `lookup_status = "NOT_SEEN"`, `evidence = null`.

---

## 6. Yêu cầu Kiểm thử bắt buộc (Acceptance Tests)

Trong `src/hardware/tests/`, phải có đầy đủ các bài test chạy qua `pytest` (toàn bộ phải PASS 100%):
1. **`test_serial_protocol.py`**: Kiểm tra đóng gói/giải mã frame JSON + CRC8, phát hiện bit flip, bỏ qua dòng nhiễu/rác trên UART mà không crash.
2. **`test_firmware_controller.py`**:
   - Đọc cảm biến bình thường và khi DHT lỗi (`-999`).
   - Hysteresis & Debounce cảm biến siêu âm (`reed-01` chuyển `0 <-> 1`).
   - Điều khiển `fan-01`, `servo-01`, `led-01` cập nhật đúng trạng thái trong `hal_mock`, cập nhật đúng nội dung 2 dòng x 16 ký tự trên LCD 16x2, và trả ACK đúng `cmd_id`.
   - Idempotency trên Yolo:Bit khi nhận trùng `cmd_id`.
3. **`test_gateway_storage.py`**:
   - Khởi tạo `ledger_id` cố định qua nhiều lần đóng/mở DB.
   - `settings.snapshot` và `control.sync` giữ đúng `max(version)`, `max(source_revision)`, `max(manual_override_until)`, từ chối khi `expected_ledger_id` lệch.
   - `command_ledger` xử lý trùng `cmd_id` (cùng payload vs khác payload `COMMAND_ID_CONFLICT`), khôi phục evidence chưa nhận receipt sau khi Gateway restart.
4. **`test_led_arbiter.py`**:
   - Tổng hợp `SECURITY` và `DISCONNECT`, sắp xếp `reasons`, tăng `source_revision` chỉ khi chuyển trạng thái, tăng `report_sequence` mỗi lần gửi, reset `report_sequence = 1` khi có `control.sync` mới cho `led-01`.
5. **`test_e2e_v3_integration.py`**:
   - Dựng `VirtualYoloBit` (chạy trên `hal_mock`) nối qua `VirtualSerial` (`pty` hoặc pipe bridge) vào `GatewayService`, và nối WebSocket tới `MockBackendV3`.
   - Kiểm chứng trọn vẹn 8 bước trong mục §9 của `docs/BACKEND_HW_INTEGRATION.md`:
     1. Handshake `michan.gateway.v3` -> `connection.ready`
     2. `settings.snapshot` -> `settings.applied`
     3. `control.sync` (cho `fan-01`, `servo-01`, `led-01`) -> `control.applied` + `led.alert.state`
     4. `alarm.desired` -> `alarm.applied` + kiểm tra Yolo:Bit bật/tắt còi & LED nháy + LCD hiển thị cảnh báo
     5. Telemetry từ Yolo:Bit -> `telemetry.event` -> `telemetry.result` (`ACCEPTED`)
     6. `command.execute` (`UI_BUTTON`, `TEMP_RULE`) -> Serial -> Yolo:Bit áp dụng GPIO -> Serial ACK -> `command.evidence` (`MICROBIT_ACK` / `APPLIED`) -> `command.receipt`
     7. Test từ chối `NEVER_FORWARDED` khi hết hạn `execute_before`, khi vướng `manual_override_until`, và khi `led-01` đang `ACTIVE` cảnh báo
     8. Test mất ACK / Reconnect / `command.query` -> trả đúng `EVIDENCE` gốc hoặc `UNRESOLVED`, và Replay telemetry với `is_replay: true`.
