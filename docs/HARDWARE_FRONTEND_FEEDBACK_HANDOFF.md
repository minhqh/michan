# Bàn giao Hardware — lỗi LED 409 sau control resync (HW-04)

Ngày: **24/11/2026**. Phụ trách sửa: **nhóm Hardware/Gateway**. Backend cung cấp ca tái hiện, kiểm tra contract và phối hợp nghiệm thu.

**Trạng thái hiện tại: CHỜ HW XỬ LÝ.** Theo yêu cầu tách phạm vi Backend/Hardware, bản sửa thử nghiệm Gateway của phiên trước đã được hoàn tác. Ba file dưới đây đã trở về nội dung tại `HEAD` (`ab1222ef5101f3086be03542255fce777cc7d442`); `git diff HEAD -- src/hardware` không có thay đổi:

- `src/hardware/gateway/storage.py`
- `src/hardware/gateway/led_arbiter.py`
- `src/hardware/tests/test_led_arbiter.py`

Code và test Backend được giữ nguyên khi hoàn tác. Chart API và Sensor Logs vẫn thuộc phần Backend. Các kết quả PASS với bản Gateway thử nghiệm trong tài liệu cũ là bằng chứng lịch sử, không phải kết quả của mã Hardware hiện tại.

## 1. Hiện tượng và phạm vi đã chứng minh

Frontend phản ánh điều khiển thiết bị nhận HTTP 409; việc chạy script diagnostic riêng khiến điều khiển hoạt động. Backend đã tái hiện được một nguyên nhân cụ thể cho LED bằng FastAPI thật ↔ GatewayService ↔ VirtualSerialLink ↔ VirtualYoloBit ↔ firmware/MockHAL:

1. Gateway kết nối protocol v3, hoàn tất control sync ban đầu với ledger hợp lệ.
2. Gửi lệnh LED ON; lệnh thực thi thành công và có ACK/evidence.
3. Backend gửi control sync mới; Gateway xác nhận và gửi báo cáo trạng thái LED.
4. Gửi lệnh LED OFF với `client_request_id` mới.
5. Backend từ chối bằng `409 GATEWAY_UNAVAILABLE` thay vì chấp nhận lệnh mới.

Kết quả chạy lại **sau hoàn tác**, trong phiên này: `test_led_remains_command_ready_after_manual_control_resync` **1 FAIL, 5 deselected, 20,42 giây**. Lỗi tại assertion nghiệp vụ của lệnh LED thứ hai, không phải lỗi khởi tạo môi trường. Các trường trích từ response thực:

```json
{
  "status": 409,
  "code": "GATEWAY_UNAVAILABLE",
  "detail": "Gateway is not ready for this command.",
  "instance": "/api/v1/commands"
}
```

JUnit cục bộ: `tmp/hw04-after-hardware-revert.xml` (artifact local, không cần đưa vào PR). Chưa chạy lại toàn bộ backend/hardware suite sau hoàn tác; chưa thử thiết bị vật lý.

HW-04 giải thích chuỗi LED trên. Chưa đủ response và cấu hình của phiên Frontend gặp lỗi để quy mọi lỗi quạt/cửa lịch sử về cùng nguyên nhân. Diagnostic mặc định dùng `8001/test-gateway`, Gateway chính mặc định `8000/gateway-01`; phải đối chiếu cấu hình thực tế, không kết luận chỉ từ khác biệt mặc định.

## 2. Nguyên nhân và trách nhiệm

Điểm cần sửa ở Gateway:

- `gateway/storage.py::DurableStorage.bind_led_sync` đang lấy `max(led_snapshot.source_revision, device_control_state.source_revision, 1)` rồi gán cho snapshot LED.
- Sau một command, revision mới nhất của device có thể đã thuộc evidence của command ACK. Khi resync, snapshot LED bị gán chính revision đó.
- `gateway/led_arbiter.py::LedArbiter.bind_sync` dùng snapshot này để phát `led.alert.state` cho sync mới.

Backend tại `michan_backend/commands/control.py::ControlService.alert_state` từ chối một revision đã thuộc `CommandEvidence` của cùng device/ledger, cùng các kiểm tra thứ tự và nội dung evidence. Snapshot LED cũ còn thuộc sync trước nên không chứng minh trạng thái LED cho sync hiện hành. LED chưa đủ điều kiện nhận lệnh; Backend trả 409. Command ON trước đó vẫn giữ kết quả SUCCEEDED.

Đây là lỗi quản lý revision/bằng chứng ở **Gateway**. Backend giữ nguyên validation; không bỏ kiểm tra collision, ledger, sync/version, clock hoặc priority để cho lệnh đi qua. Chưa có căn cứ yêu cầu thay đổi giao thức hay firmware để sửa riêng HW-04.

## 3. Yêu cầu bản sửa của HW

Hướng đã được thử trong phiên trước, hiện chỉ bàn giao để HW review và triển khai trong phạm vi của mình:

1. Giữ danh tính revision riêng cho cùng trạng thái LED (`state` và `reasons`) nếu revision đó còn hợp lệ; không thay bằng revision mới nhất của command chỉ vì có resync.
2. Nếu cần tạo quan sát mới, trạng thái khôi phục đã thay đổi, hoặc snapshot cũ trùng revision command, cấp revision mới vượt mọi revision đã cấp/đã được Backend thông báo qua floor. Không làm giảm bộ đếm chung của device.
3. Ghi nhất quán revision, trạng thái, reasons và sync trong transaction của durable storage. Không làm mất hoặc sửa evidence của command đã thực thi.
4. Khi chuyển sync, bắt đầu lại report sequence theo contract; refresh cùng trạng thái không tự biến thành một quan sát có semantics khác. Giữ timestamp đúng và tăng theo quy tắc hiện tại.
5. Kiểm tra ledger cũ từng bị collision và restart/reconnect với ledger đó. Không yêu cầu xóa ledger, reset database hoặc hardcode ledger ID để né lỗi.

Các ca unit test HW cần có:

- Bind đầu với revision floor đã có phải cấp revision mới phù hợp, không chiếm revision cũ.
- Command làm tăng bộ đếm, resync cùng trạng thái LED vẫn giữ revision độc lập hợp lệ.
- Sau restore, state/reasons thay đổi phải có revision mới.
- Snapshot lưu từ phiên lỗi có revision trùng command phải được xử lý mà vẫn giữ command record.
- Đổi trạng thái thật sau resync cấp revision lớn hơn bộ đếm hiện hành; refresh giữ revision, report sequence đúng.

Backend không cung cấp script diagnostic làm giải pháp vận hành. Không giả ACK/evidence, không xóa UNKNOWN, không tự tạo request mới để retry một yêu cầu đã REJECTED.

## 4. Chạy tái hiện và nghiệm thu

Giữ môi trường Python riêng cho Backend và Hardware theo requirements của từng thư mục; hai bộ có ràng buộc websockets khác nhau. Test dùng interpreter `src/hardware/.venv/Scripts/python.exe` mặc định; nếu đặt nơi khác thì cấu hình `HARDWARE_PYTHON`.

Từ `src/backend`, chạy riêng ca tái hiện:

```powershell
$env:TEST_DATABASE_KIND = 'sqlite'
.\.venv\Scripts\python.exe -m pytest tests/integration/test_real_hardware_gaps.py -k led_remains --runxfail -q -p no:cacheprovider --junitxml=../../tmp/hw04-after-hardware-revert.xml
```

Fixture tự tạo database/ledger tạm và cổng loopback, sinh credential cho test. Không dùng database hay ledger vận hành. Ca này hiện không còn marker XFAIL từ đợt thử bản sửa trước, nên sẽ FAIL với Hardware đã hoàn tác; `--runxfail` cũng cho phép dùng lệnh trên với bản test cũ còn marker. Không đổi assertion hoặc đánh dấu PASS để che lỗi.

Sau khi HW có bản sửa, chạy lần lượt:

```powershell
# Từ src/hardware: unit tests của HW
.\.venv\Scripts\python.exe -m pytest tests/test_led_arbiter.py tests/test_gateway_storage.py -q -p no:cacheprovider

# Chuyển sang src/backend, dùng interpreter Backend
Set-Location ..\backend
$env:TEST_DATABASE_KIND = 'sqlite'
.\.venv\Scripts\python.exe -m pytest tests/integration/test_real_hardware_gaps.py -k led_remains --runxfail -q -p no:cacheprovider
.\.venv\Scripts\python.exe -m pytest tests/integration/test_frontend_control_hardware.py -q -p no:cacheprovider
.\.venv\Scripts\python.exe -m pytest tests/integration/test_hardware_backend_boundaries.py -q -p no:cacheprovider
```

Điều kiện nghiệm thu:

- LED ON/OFF liên tiếp qua nhiều control resync; chạy lại sau reconnect/restart với cùng ledger, không cần diagnostic.
- Quạt ON/OFF, cửa OPEN/CLOSED vẫn hoạt động; test CLI `gateway.runner --simulate` qua các thiết bị đạt.
- LED vẫn chịu ưu tiên SECURITY/DISCONNECT đúng contract; thiếu bằng chứng tin cậy vẫn bị chặn.
- Retry cùng request giữ danh tính và kết quả, không thực thi lần hai; request đã REJECTED không tự thành command mới khi Gateway sẵn sàng.
- PENDING/UNKNOWN và ledger không khớp vẫn chặn lệnh mới theo contract.

Các test trong `test_frontend_control_hardware.py` là tiêu chí nghiệm thu giữ lại để HW/BE phối hợp; chưa chạy lại cả file sau hoàn tác và không được coi là đang PASS. Thiết bị vật lý cần nghiệm thu riêng.

## 5. Dữ liệu cần gửi lại Backend

HW cung cấp commit/PR của bản sửa, kết quả các ca trên và trace đã loại credential/session token: `request_id`, `cmd_id`, `client_request_id`, gateway/device, ledger ID, sync ID, control version, source revision/floor, report sequence, clock status và thời điểm sự kiện. Đối chiếu command evidence với `led.alert.state` trước/sau resync của cùng device/ledger.

Khi chạy cùng FE, thống nhất HTTP origin và WebSocket URL/port, gateway ID, catalog, credential được cấp riêng và cặp database/ledger. Gateway đọc environment/CLI, không tự đọc `.env` của Backend. Khởi động lại phải dùng lại đúng ledger, không thay bằng ledger của diagnostic.

Backend sẽ review evidence và chạy lại nghiệm thu khi nhận bản sửa HW. Các lỗi HW-01/02/03/05/06 vẫn theo [bàn giao mô phỏng trước](BACKEND_HW_SIMULATION_HANDOFF.md); tài liệu này không tuyên bố giải quyết các lỗi đó. [Báo cáo triển khai phản hồi FE](FRONTEND_FEEDBACK_IMPLEMENTATION.md) giữ lịch sử thử nghiệm và phần Chart/Logs, với ghi chú rõ việc hoàn tác HW.
