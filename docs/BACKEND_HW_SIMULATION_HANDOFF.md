# Bàn giao backend #1 — tích hợp bằng mô phỏng

Cập nhật 24/11/2026 sau quyết định tách phạm vi: bản sửa thử nghiệm Gateway cho HW-04 đã được hoàn tác; `src/hardware` trở về HEAD và **HW-04 đang chờ nhóm HW xử lý**. Ca LED sau resync đã chạy lại và FAIL với `409 GATEWAY_UNAVAILABLE`. Xem [bàn giao HW-04 hiện hành](HARDWARE_FRONTEND_FEEDBACK_HANDOFF.md) để tái hiện và nghiệm thu. Các kết quả PASS với Gateway thử nghiệm trong [báo cáo phản hồi Frontend](FRONTEND_FEEDBACK_IMPLEMENTATION.md), cùng số liệu/XFAIL ngày 23/11 bên dưới, là lịch sử; chưa chạy lại toàn bộ suite sau hoàn tác. HW-01/02/03/05/06 vẫn là các giới hạn riêng.

Ngày: **23/11/2026**. Nền sau merge AI: `739c751` (`origin/main` tại lần fetch của nhiệm vụ). Nhánh làm việc: `feat/backend-gateway-integration`. Working tree ban đầu sạch; tree của HEAD cũ `9a1a1ea` trùng nền squash. Đã tạo `backup/backend-gateway-before-squash-20261123`, cập nhật nhánh tính năng sang nền mới, không phát lại commit cũ. Không commit, push hoặc tạo PR.

## Phạm vi hoàn thành

Bổ sung bộ kiểm thử tái lập trong backend, chạy **FastAPI thật ↔ GatewayService nguyên bản ↔ VirtualSerialLink ↔ VirtualYoloBit ↔ FirmwareController/MockHAL**. Chỉ thêm/sửa test, đăng ký fixture/marker và tài liệu backend. Không sửa runtime/protocol/migration để chấp nhận bằng chứng sai, không sửa `src/hardware`, core-ai, frontend hay contract draft.

Các bảo đảm backend đã có sau merge được kiểm tra lại: receipt không thay bằng chứng thực thi; ACK timeout giữ UNKNOWN; retry/reconnect/restart không dựng lại execution queue; replay/cũ không kích hoạt rule; thiếu execution time không tự điền giờ; cảnh báo mô phỏng không trở thành hardware verified. Các lỗi tái hiện bên dưới thuộc Gateway/firmware hoặc cần thống nhất extension giữa hai đội.

**Phần kiểm thử và bàn giao backend đã được triển khai; nghiệm thu toàn hệ thống còn bị chặn.** Đặc biệt không thể tuyên bố hỗ trợ đầy đủ OFFLINE_RULE, lịch sử AI theo thời điểm thực thi, LED liên tiếp sau resync, chất lượng cảm biến cửa hay deadline tại firmware.

## Cách chạy lại

Hai môi trường riêng: backend Python 3.14.7 / websockets 16.1.1; hardware Python 3.12.16 / websockets 13.1 trong lần chạy này. Backend yêu cầu websockets >=15; hardware yêu cầu >=10.4,<14. Không cài chung hai bộ dependency. Dùng các môi trường sẵn có; nếu chưa có, dựng riêng theo `src/backend/requirements.lock` và `src/hardware/requirements.txt`. Test không tự tải/cài package.

Từ `src/backend`:

```powershell
$env:TEST_DATABASE_KIND = 'sqlite'
# Nếu môi trường hardware không nằm ở src/hardware/.venv:
# $env:HARDWARE_PYTHON = 'D:/path/to/hardware-python.exe'
.\.venv\Scripts\python.exe -m pytest tests/integration/test_real_hardware.py tests/integration/test_real_hardware_gaps.py -q -rxX -p no:cacheprovider --junitxml=.cache/hardware-simulation.xml
.\.venv\Scripts\python.exe -m pytest tests/integration/test_hardware_backend_boundaries.py -q -p no:cacheprovider --junitxml=.cache/hardware-boundaries.xml
```

Để xem lỗi nghiệm thu hardware thay vì XFAIL:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/integration/test_real_hardware_gaps.py --runxfail -q -p no:cacheprovider
# Có thể chọn từng lỗi, ví dụ HW-04:
.\.venv\Scripts\python.exe -m pytest tests/integration/test_real_hardware_gaps.py -k led_remains --runxfail -q -p no:cacheprovider
```

Mỗi case tự migrate/provision database tạm mới; Gateway có ledger riêng. Cổng backend do OS cấp trên loopback, credential Gateway sinh ngẫu nhiên qua environment, không đặt trong argv/log. `Settings(_env_file=None)` ở host test; không đọc/ghi đè `.env` vận hành, không dùng/reset DB đang chạy. PostgreSQL chỉ được dùng nếu chủ động chọn test DB theo guard của fixture hiện có; không fallback âm thầm sang SQLite.

`hardware_process.py` chạy trong môi trường hardware và import trực tiếp source trong repo. Không dùng `MockBackendV3`, không sao chép implementation Gateway. IPC chỉ đặt sensor MockHAL, đọc snapshot/ledger, đóng/mở kết nối và giữ/thả **nguyên bytes** Serial để gây lỗi. Không sửa payload, ACK, timestamp hay revision. Firmware và Gateway vẫn thực hiện toàn bộ xử lý. Ngừng process có cleanup trong `finally`; crash test gọi `os._exit(97)` trong chính interpreter mô phỏng qua IPC, bỏ qua cleanup để mất ACK ring volatile, rồi chờ process thoát trước restart. Cách này cũng chấm dứt interpreter con của Windows venv redirector; không dừng Python khác.

Backend host là `tests.fakes.gateway_process`: dù tên thư mục là `fakes`, host khởi tạo `create_app` và chạy Uvicorn/HTTP/WebSocket thật, migration/transaction thật. Đồng hồ chạy thời gian thật trong bộ hardware. Private IPC có sẵn dùng để đưa **đề xuất AI giả** trong bước chuẩn bị Suggest/Auto; không giả ACK hay trạng thái quạt. Khi cần quạt OFF không khóa, test xác nhận scenario fan OFF + servo CLOSED với `confirm_override_enabled=false`; cả hai lệnh đi qua Gateway/firmware thật. Không xóa hoặc sửa khóa trong DB/ledger để làm test đạt. Đây không phải kiểm chứng model AI.

Logs/DB tạm do pytest giữ dưới temporary directory để điều tra; JUnit dưới `.cache` (gitignored). Không dùng lại một `--basetemp` chứa dữ liệu cần giữ vì pytest có thể dọn nó.

## Ma trận bằng chứng

| Luồng | Bằng chứng mới | Giới hạn |
| --- | --- | --- |
| Auth/v3/heartbeat | Gateway thật negotiate v3; credential sai bị 401 không thay phiên; challenge 20s thực được trả lời | Chưa WSS/proxy, mất mạng một chiều, tải lớn hoặc rotation vận hành |
| Settings/telemetry | PATCH ngưỡng tới firmware, settings SYNCED; temperature/humidity/light/door từ VirtualYoloBit vào backend | `measured_at` hiện do Gateway tạo lúc nhận Serial, không có timestamp lấy mẫu tại firmware |
| Quạt/cửa | ON/OFF, OPEN/CLOSED; trạng thái backend đối chiếu MockHAL; history và ACK gốc được lưu | Không chứng minh cơ cấu vật lý chuyển động |
| LED | ON và OFF trên phiên mới; ưu tiên SECURITY; clear tắt LED/buzzer và không restore lệnh cũ | LED liên tiếp sau control resync còn HW-04 |
| Mất ACK/retry | HAL đã thực thi nhưng backend UNKNOWN; retry HTTP không tăng Serial starts; ACK gốc muộn giải quyết UNKNOWN | Thời điểm thực thi trong evidence Gateway còn HW-01 |
| Reconnect/restart | Mất ACK, reconnect rồi crash/restart Gateway+firmware và restart backend; giữ ledger/UNKNOWN, không Serial lần hai, lệnh mới bị chặn | Không bao quát mọi điểm cắt nguồn SQLite/flash; firmware ACK ring volatile |
| Manual/Suggest/Auto | Khóa manual được đồng bộ và chặn Auto online/offline; Suggest cần xác nhận; Auto chỉ bật khi > ngưỡng | Bước seed đề xuất AI là mock, còn execution là chuỗi thật; equality offline sai HW-02 |
| Away/alarm | Cửa mở mới + Away kích SECURITY, buzzer MockHAL có nhịp; Away off clear; `SIMULATED` và `hardware_verified=false` | Không đo âm thanh/GPIO/PWM vật lý; cảm biến cửa lỗi còn HW-05 |
| Gửi bù | Offline Suggest buffer; reconnect gửi lại ID/thời gian gốc, history `is_replay=true`, không tạo gợi ý từ mẫu nóng gửi bù | Offline Auto có thực thi tại firmware nhưng chưa ingress báo nguồn/state HW-03 |
| Backend safety riêng | Mock input: replay, mẫu 31s cũ, mẫu chờ queue 31s không sinh action; ACK thiếu applied_at vẫn SUCCEEDED, observation BACKEND_RECEIVED, không xuất AI history | Không đại diện Gateway hiện tại đã gửi đúng applied_at |

Kết quả chạy cụ thể được ghi ở phần kiểm chứng cuối tài liệu. XFAIL chỉ áp dụng cho `HardwareGap` tại assertion nghiệp vụ cuối; lỗi setup/assertion khác vẫn FAIL. `strict=True` làm một lỗi hardware đã được sửa thành XPASS/FAIL để buộc cập nhật bàn giao. Không giảm kỳ vọng hoặc xem XFAIL là nghiệm thu.

## Các việc cần đội hardware xử lý

### HW-01 — Thời điểm thực thi bị thay bằng giờ nhận ACK

- Tái hiện: `test_ack_without_execution_time_keeps_applied_at_absent`; đối chiếu Serial ACK và durable evidence của cùng cmd_id.
- Mong đợi: firmware không cung cấp execution time thì `applied_at=null`; `gateway_ack_received_at` giữ thời gian Gateway nhận. Không suy execution time từ receipt.
- Thực tế: `firmware/controller.py::_make_ack` chỉ gửi cmd_id/dev/outcome/state/err; `gateway/service.py::_handle_ack` gán now cho cả hai timestamp và dùng clock TRUSTED.
- Tác động: backend tin field nguồn theo contract; history học AI có thể dùng sai giờ, đặc biệt ACK bị trễ. Backend không thể phân biệt hai sự kiện cùng timestamp trên wire và không được tự sửa bằng chứng.
- Phụ trách **Gateway**, firmware tham gia nếu bổ sung clock thực. Cách sửa không cần đổi v3: dùng null nếu nguồn không có; test backend đã chứng minh hỗ trợ. Chưa nghiệm thu lịch sử thực thi/AI từ Gateway hiện tại.

### HW-02 — Offline Auto dùng >= thay vì >

- Tái hiện: `test_offline_temperature_equal_to_threshold_does_not_turn_on`, Auto, ngưỡng 32, mất mạng rồi đặt nhiệt độ đúng 32.
- Mong đợi: quạt vẫn OFF; chỉ bật khi vượt ngưỡng và không khóa.
- Thực tế: `FirmwareController._apply_offline_auto` dùng `temperature >= temp_threshold`, MockHAL bật quạt. Backend online dùng `>` và đã kiểm bằng cả Suggest/Auto.
- Phụ trách **firmware**. Sửa điều kiện và kiểm tại ngưỡng, trên/dưới ngưỡng, khóa và sensor lỗi; chưa nghiệm thu thống nhất Auto online/offline.

### HW-03 — Chưa có báo cáo thực thi OFFLINE_RULE

- Tái hiện: `test_offline_fan_execution_is_reported_after_reconnect`, Auto offline 33°C bật fan; hạ 25°C, reconnect. MockHAL vẫn ON nhưng command history không có OFFLINE_RULE và backend không có confirmed observation từ hành động đó.
- Mong đợi: một sự kiện thực thi gốc, có identity/order/provenance, gửi bù idempotent; không phát lại hành động.
- Thực tế: firmware chỉ đổi HAL/state; telemetry không có actuator/source/event thực thi. Gateway v3 và backend chưa có ingress cho sự kiện ngoài lệnh BE. Không thể gửi command.evidence với cmd_id BE chưa biết.
- Phụ trách **firmware + Gateway**, **backend cùng review extension**. Chưa nghiệm thu đồng bộ trạng thái/lịch sử offline; không giả nguồn OFFLINE_RULE từ telemetry hoặc mở HW_BUTTON theo suy đoán.

Đề xuất bàn giao, **chưa phải contract được duyệt**: thống nhất event identity bền qua replay, ledger/boot identity và source_revision theo từng device; source=OFFLINE_RULE, intent/state thực, reason/sensor/config version làm căn cứ; execution time nullable và chất lượng clock; Gateway receipt/durable dedup; reset/power-loss/lost-event semantics. Backend sẽ cần bảng event/ingress có xác thực, ghi lịch sử source-order và receipt atomic; không cấp lệnh mới, không gia hạn manual lock từ replay. Chỉ đưa event vào AI history khi có thời điểm thực thi đáng tin. Phải chốt cách nhận biết không mất sự kiện trước khi lên kế hoạch migration. Chưa tạo migration hay endpoint giả khi hai đội chưa chốt dữ liệu nguồn.

### HW-04 — LED resync dùng lại revision ACK

Trạng thái cập nhật 24/11: bản sửa tại `gateway/storage.py::bind_led_sync` và `gateway/led_arbiter.py` giữ revision riêng cho overlay không đổi, cấp revision mới khi cần và phục hồi collision đã lưu; bỏ XFAIL của ca HW-04. Xem [kiểm chứng hiện hành](FRONTEND_FEEDBACK_IMPLEMENTATION.md#kiểm-chứng) trước khi dùng kết quả nghiệm thu. Phần sau mô tả lỗi gốc ngày 23/11.

- Tái hiện: `test_led_remains_command_ready_after_manual_control_resync`: LED ON thành công, chờ control sync đổi khóa và LED report mới, gửi LED OFF.
- Mong đợi: snapshot độc lập không trùng revision evidence; backend có overlay INACTIVE hiện hành và cho phép OFF.
- Thực tế: `DurableStorage.bind_led_sync` lấy max(LED revision, device revision), có thể lấy chính revision của command ACK. Backend `ControlService.alert_state` loại xung đột; snapshot cũ không còn thuộc sync mới, OFF nhận 409 GATEWAY_UNAVAILABLE. Receipt của command đầu vẫn SUCCEEDED.
- Phụ trách **Gateway**: bảo toàn revision riêng của cùng trạng thái hoặc cấp revision mới khi semantics thực sự đổi; không tái dùng revision của command evidence. Backend giữ nguyên kiểm tra collision; không bỏ validation để cho LED chạy.

### HW-05 — Mất chất lượng lỗi cảm biến cửa

- Tái hiện: `test_failed_door_sensor_is_not_reported_as_valid_closed`, bật Away rồi `MockHAL.fail_distance(True)`.
- Mong đợi: sensor error/UNKNOWN được biểu diễn bằng giá trị lỗi hợp lệ theo contract; không tạo hoặc clear SECURITY dựa trên một giá trị cửa giả.
- Thực tế: firmware telemetry có `door.ok=false` nhưng vẫn mang open 0 hoặc trạng thái cũ; `_on_serial_telemetry` bỏ cờ ok, chuyển thành door_open 0/1 hợp lệ. Backend không có căn cứ nhận ra lỗi, không báo SENSOR_FAULT.
- Phụ trách **Gateway + firmware**. Cần giữ quality/error qua Serial → v3 (v3 measurements đã phân loại null thành lỗi); không đổi số lỗi thành 0. Chưa nghiệm thu cảnh báo cửa khi sensor hỏng.

### HW-06 — Deadline chưa tới firmware

- Tái hiện: `test_serial_backlog_cannot_start_execution_after_deadline`, giữ nguyên bytes lệnh tại Serial, đợi backend ACK_TIMEOUT/UNKNOWN, rồi thả bytes.
- Mong đợi: firmware không bắt đầu áp dụng sau execute_before.
- Thực tế mô phỏng: backend đã chuyển UNKNOWN/ACK_TIMEOUT và fan còn OFF; thả nguyên bytes lệnh bị giữ thì firmware vẫn bật fan. `SerialLink.send_command` chỉ gửi t/cmd_id/dev/state; firmware không biết deadline. Gateway kiểm hạn trước ghi Serial nhưng không ngăn được bytes chờ trên đường truyền.
- Phụ trách **Gateway + firmware**, backend phối hợp review clock/expiry semantics. Cần ràng buộc deadline tại nơi bắt đầu tác động với uncertainty được xác minh. Không biến timeout backend thành FAILED hoặc tự phát lại lệnh. Kết quả tái hiện được ghi cùng kiểm chứng cuối.

### Các quyết định/kiểm tra còn mở

- **HW_BUTTON:** chưa có nghiệp vụ nút nào, action/device nào, quyền/khóa ra sao; enum HTTP không chứng minh tính năng có ingress. Cần PM/người phụ trách nghiệp vụ + hardware + backend chốt; không tự thêm.
- **Gateway network recovery:** source hiện coi mọi HTTP 503 là fatal, chưa phân biệt STORAGE_UNAVAILABLE có Retry-After với lỗi setup; cần Gateway sửa/chứng minh denial/backoff theo draft. Chỉ đọc source, chưa fault-test 503 trong bộ mới.
- **Tuổi mẫu trước Gateway:** firmware telemetry chưa có timestamp lấy mẫu; Gateway dùng giờ nhận Serial. Backend đã chặn mẫu cũ/replay theo timestamp nhận được, nhưng không thể phát hiện sample bị giữ lâu trước Gateway rồi được gắn giờ mới. Cần hardware chốt timestamp/clock/age transport; chưa nghiệm thu backlog Serial cho sensor.
- **Thiết bị thật:** GPIO/PWM, âm thanh, flash/power-loss, storage full/corrupt, WSS/proxy, stress/race matrix vẫn chưa có bằng chứng. Tại checkpoint mô phỏng này, contract v3/core giữ **draft**. Cập nhật publication HTTP riêng ngày 2026-11-23: [OpenAPI 1.0.0](../src/backend/contracts/openapi.json) đã PUBLISHED; Gateway v3 vẫn draft, các kết quả và giới hạn kiểm thử lịch sử ở đây không đổi.

## Kiểm chứng cuối

Các lệnh regression đã dùng (từ `src/backend`, SQLite):

```powershell
.\.venv\Scripts\python.exe -m pytest tests/integration/test_core_flows.py tests/integration/test_recommender.py tests/integration/test_command_override.py tests/integration/test_command_recovery.py tests/integration/test_command_evidence_constraints.py tests/contract/test_command_gateway_wire.py tests/contract/test_core_candidate.py -q -p no:cacheprovider --junitxml=.cache/hardware-regression-sqlite.xml
.\.venv\Scripts\python.exe -m ruff check . --no-cache
```

- Regression chọn lọc: **45 PASS**; không phải full suite.
- Backend boundaries mới: **5 PASS**; mock inputs được phân biệt với chuỗi hardware.
- Lint backend: **PASS**.
- Chuỗi hardware: **11 PASS + 6 XFAIL nghiêm ngặt** (sáu tiêu chí HW-01…HW-06 chưa đạt). Lượt chính `.cache/hardware-simulation.xml`: 11 PASS + 5 XFAIL, 303,28s; bổ sung HW-06 bằng `-k serial_backlog`, `.cache/hardware-deadline.xml`: 1 XFAIL, 23,83s. Không tính XFAIL là đạt nghiệm thu.
- Tổng selection đã chạy: **61 test PASS khác nhau**, sáu tiêu chí hardware chưa đạt. JUnit backend boundaries: `.cache/hardware-boundaries.xml` (34,53s); regression: `.cache/hardware-regression-sqlite.xml` (195,76s). Các artifact cục bộ nằm trong `.cache` gitignored; test source và lệnh trên là cách tái lập.
- Kiểm lại sau sửa helper crash trên Windows: `test_ack_loss_reconnect_and_both_process_restarts_never_reexecute` **1 PASS**, 37,87s (`.cache/hardware-process-cleanup.xml`). Một lượt trước đó lỗi do sandbox chặn `taskkill /T`; đã thay đường gây crash bằng IPC `os._exit`, xác nhận exit code 97 và chạy lại thành công. Không cộng ca chạy lại vào 61 test khác nhau.
- HW-01 kiểm lại với assertion so sánh trực tiếp execution time của ACK gốc và durable evidence: **1 XFAIL**, 12,09s (`.cache/hardware-ack-time.xml`); không cộng trùng vào sáu gap. Lint đã chạy lại sau các thay đổi helper/test và PASS. Có cảnh báo deprecation từ thư viện FastAPI/SQLAlchemy/Uvicorn ở các selection; không phải lỗi assertion.
- Kiểm tra tiến trình cuối bằng `Get-CimInstance Win32_Process`: không còn host backend, `hardware_process.py` hoặc pytest thuộc các lượt kiểm thử của nhiệm vụ. `git diff --check` PASS; working tree chỉ có thay đổi backend/tài liệu nêu trên, chưa commit/push/PR.
- Không sửa migration/transaction runtime; PostgreSQL chưa chạy lại trong đợt này. Số PostgreSQL của checkpoint 15/11 chỉ là lịch sử. Không chạy full suite, model AI thật hoặc thiết bị vật lý trong nhiệm vụ này.
