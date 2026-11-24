# Backend đáp ứng phản hồi Frontend — 2026-11-24

**Trạng thái sau hoàn tác Hardware ngày 24/11/2026:** theo yêu cầu tách phạm vi, ba file trong `src/hardware` đã trở về HEAD. **HW-04 chưa được sửa trong mã hiện tại; đang chờ nhóm HW xử lý.** Chạy lại ca LED sau resync: 1 FAIL với `409 GATEWAY_UNAVAILABLE`. Xem [bàn giao Hardware](HARDWARE_FRONTEND_FEEDBACK_HANDOFF.md). Code/test Backend, Chart API và Sensor Logs được giữ nguyên. Các số PASS/benchmark bên dưới là lịch sử trước hoàn tác, không phải một lượt nghiệm thu hiện trạng; chưa chạy lại toàn bộ suite sau hoàn tác.

HTTP contract hiện hành: [OpenAPI 1.1.0](../src/backend/contracts/openapi.json), 20 operations. Không sửa UI Frontend, không commit/push hoặc triển khai môi trường dùng chung. Thư mục `phản-hồi-của-frontend/` được giữ nguyên. Hướng dẫn FE: [frontend-api-guide](../src/backend/contracts/frontend-api-guide.md).

## HTTP 409 và trách nhiệm Gateway/Backend

Đã tái hiện HW-04 trước sửa với backend FastAPI thật, `GatewayService`, `VirtualSerialLink`, `VirtualYoloBit` và firmware/MockHAL: LED ON thành công; sau control resync, LED OFF nhận `409 GATEWAY_UNAVAILABLE`. `DurableStorage.bind_led_sync` lấy max revision LED/device, trùng revision evidence của command ACK. Backend loại `led.alert.state` xung đột; snapshot trước đó thuộc sync cũ nên LED không còn đủ bằng chứng an toàn hiện hành. Đây là lỗi Gateway; không phải lý do để bỏ kiểm tra revision ở backend.

Bản sửa thử nghiệm trước khi hoàn tác nằm trong Gateway storage/LED arbiter: giữ revision độc lập của cùng trạng thái LED nếu còn phù hợp, hoặc cấp revision mới khi cần một quan sát mới; không gán revision command ACK cho LED snapshot. Bản sửa này đã được gỡ khỏi working tree và hướng xử lý chuyển cho nhóm HW. Ledger ID, control_version, sync_id, clock, priority và trạng thái UNKNOWN vẫn được kiểm tra. Backend command admission/evidence không bị nới lỏng.

Phân biệt các nguyên nhân 409 theo `code`, không suy luận từ HTTP status:

| Code | Điều kiện cần điều tra |
| --- | --- |
| `GATEWAY_OFFLINE` | Gateway chưa có liveness ONLINE trong tiến trình backend hiện tại. |
| `GATEWAY_UNAVAILABLE` | Kết nối/control sync/ledger/clock hoặc overlay LED chưa đủ tin cậy; phải kiểm từng điều kiện và sync hiện hành. |
| `DEVICE_BUSY` | Thiết bị còn command PENDING. |
| `DEVICE_RESULT_UNRESOLVED` | Command UNKNOWN chưa có bằng chứng giải quyết. Không xóa UNKNOWN để mở khóa. |
| `PRIORITY_BLOCKED` | LED đang chịu ưu tiên DISCONNECT/SECURITY hoặc một ưu tiên điều khiển cao hơn. |
| `REQUEST_ID_CONFLICT` | Cùng client_request_id nhưng nội dung khác. |

Request đã REJECTED giữ nguyên kết quả khi retry cùng client_request_id, kể cả Gateway đã sẵn sàng. Chỉ một thao tác mới có chủ ý của người dùng mới tạo UUID mới. Không tự replay request bị từ chối, không giả evidence, không lấy ledger ID hardcode từ diagnostic.

Diagnostic trỏ `8001/test-gateway`; Gateway chính mặc định `8000/gateway-01`. Đây là hai cấu hình khác nhau. Việc diagnostic chạy được không chứng minh Simulator chính đang kết nối đúng backend/database, cũng không chứng minh ledger khớp. Không có bản ghi response/error code và cấu hình tiến trình đúng thời điểm Frontend gặp lỗi để quy toàn bộ lỗi quạt/cửa lịch sử cho HW-04. Kết quả cấu hình và kiểm thử thực tế được ghi ở phần kiểm chứng bên dưới.

## Chart API

`GET /api/v1/sensor-history/chart` yêu cầu Bearer session ADMIN hoặc HOME_USER. `from`, `to`, `sensor_id` bắt buộc; `point_count` tùy chọn mặc định 13, chỉ nhận 11/13/15. Timestamp RFC3339 có timezone, tối đa sáu chữ số thập phân; chuẩn hóa UTC. Khoảng `[from,to)` dương, tối đa 7 ngày. Backend giữ đúng hai thời điểm FE gửi. Sensor không có trong catalog hoặc REED trả 422 field `sensor_id`; REED vẫn có trong Sensor Logs.

```http
GET /api/v1/sensor-history/chart?from=2026-11-24T03:00:00Z&to=2026-11-24T14:00:00Z&sensor_id=dht-01&point_count=11
Authorization: Bearer <SESSION_TOKEN>
```

Gọi độc lập với `sensor_id=ldr-01` để lấy ánh sáng. Hai request không cần đồng bộ hoặc bổ sung protocol Gateway. “Hôm nay” do FE tính 00:00 Asia/Ho_Chi_Minh rồi đổi UTC; ví dụ đầu ngày 24/11 là `2026-11-23T17:00:00Z`.

Response `{query:{from,to,sensor_id,point_count},series:[...]}`. DHT11 có temperature/Cel và humidity/%, LDR có light/raw. Mỗi series có `sensor_id`, `sensor_type`, `quantity`, `unit`, `points`. Mỗi point có `bucket_at`, `measured_at`, `value`, `quality`, `sample_count`. [Response đầy đủ DHT11 và LDR với 11 điểm](../src/backend/contracts/examples/sensor-chart-responses.json) cũng nằm trong OpenAPI. Ví dụ hai point trích từ series temperature:

```json
[
  {"bucket_at":"2026-11-24T03:30:00Z","measured_at":"2026-11-24T03:29:00Z","value":26.5,"quality":"VALID","sample_count":2},
  {"bucket_at":"2026-11-24T04:30:00Z","measured_at":null,"value":null,"quality":"NO_DATA","sample_count":0}
]
```

Thuật toán:

1. Chia khoảng thành N bucket bằng nhau; trái đóng, phải mở; `bucket_at` là tâm bucket.
2. Xét từng quantity riêng: chỉ mẫu `quality=VALID`, chọn mẫu gần tâm nhất. Nếu bằng khoảng cách, chọn `measured_at` sớm hơn rồi `gateway_id`, `event_id` tăng dần theo collation ổn định của DB.
3. Giữ nguyên giá trị số và timestamp mẫu được chọn. Không nội suy, không lấy trung bình; sample_count đếm mọi mẫu VALID của quantity trong bucket đó. DHT11 hợp lệ một phần vẫn đóng góp cho series hợp lệ.
4. Không có mẫu VALID: `NO_DATA`, hai trường value/measured_at null, count=0. Không chuyển INVALID/null thành 0. Mỗi series luôn có đúng N điểm, kể cả hoàn toàn rỗng.
5. Tâm chính xác được dùng trong SQL bằng số nguyên theo microsecond; khi biểu diễn RFC3339, làm tròn tâm đến microsecond gần nhất, ties-to-even. Với khoảng rất ngắn, nhiều tâm có thể có cùng timestamp hiển thị; số điểm vẫn đủ N.

`chart_repository.py` dùng một statement SQL gồm lọc, bucket, `COUNT OVER`, `ROW_NUMBER` và chọn rank=1. Count và representative thuộc cùng snapshot PostgreSQL READ COMMITTED. Python chỉ nhận tối đa 30 hàng đại diện và điền bucket trống. SQLite local cũng chọn/đếm trong SQL. Dùng các index hiện có; không migration hoặc index mới chỉ dựa trên suy đoán.

## Sensor Logs và refresh

`GET /api/v1/sensor-logs?order=desc&page_size=100` lấy mới nhất trước. Mặc định vẫn `order=asc`. Cả ba khóa `(measured_at,gateway_id,event_id)` cùng chiều để phân xử timestamp trùng ổn định; event thô, quantity quality và pagination fence giữ nguyên.

Trang tiếp chỉ gửi `?continuation=<token>`, không gửi lại order, filter hoặc page_size. Cursor v2 ký kèm order/user/catalog/filter/page_size/fence/last key; cursor v1 cũ vẫn được chấp nhận là asc và lượt tiếp theo phát v2. Token sửa, user khác hoặc ghép token với filter/order trả 422. Token không có TTL riêng nhưng mỗi request phải có session hợp lệ. Telemetry mới và replay sau fence không chèn vào lượt đọc đang mở. Muốn thấy dữ liệu mới, bắt đầu query mới không có continuation.

Quota giữ nguyên: 120 reads/user, 300 requests/IP, 20 writes/user, 10 logins/IP trên cửa sổ trượt 60 giây; nhiều tab/session cùng user chia quota. Chart và logs dùng chung read budget với dashboard và command reads. `429 RATE_LIMITED` giữ `Retry-After` giây nguyên, được CORS expose.

FE nên refresh mỗi biểu đồ tối thiểu 30 giây/lần: hai biểu đồ khoảng 4 reads/phút; DHT11 có thể tải trước, LDR tiếp theo độc lập. WebSocket chỉ đánh dấu dirty, không refetch từng telemetry. Tối đa một request đang chạy cho mỗi bộ sensor/range/point_count; đổi range thì hủy hoặc bỏ response cũ. Không xóa chart hiện có trong lúc lấy snapshot mới. Không tự tải lại toàn bộ các trang logs mỗi chu kỳ; giữ cursor đang đọc, báo có dữ liệu mới hoặc lấy trang đầu desc trong một lượt mới. Khi 429, chờ Retry-After, gộp các refresh bị bỏ lỡ thành một request cần thiết; không replay hàng đợi request trùng.

## Khởi động thông thường bằng Gateway Simulator chính

Backend và Gateway phải dùng cùng gateway ID, credential, catalog và cặp database/ledger đã ghép. Backend đọc `.env`/environment; Gateway chỉ đọc environment/CLI, không tự đọc `.env` của backend. FE dùng đúng HTTP origin tương ứng với URL WebSocket Gateway. Không đổi gateway_id sang test-gateway chỉ để chạy diagnostic, không xóa ledger hay reset DB đã sử dụng.

Với database đã migrate/bootstrap/provision và cấu hình hợp lệ, từ root repository:

```powershell
# Terminal backend: DATABASE_URL, GATEWAY_ID=gateway-01, CORS_ORIGINS và
# GATEWAY_CREDENTIAL được cấp qua môi trường/.env riêng; không đưa key vào lệnh/log.
Set-Location .\src\backend
.\.venv\Scripts\python.exe -m michan_backend.gateway.runner --host 127.0.0.1 --port 8000
```

```powershell
# Terminal Gateway: cấp CÙNG GATEWAY_CREDENTIAL qua môi trường riêng.
# Dùng lại đúng ledger của Gateway này qua mọi restart.
Set-Location .\src\hardware
$env:GATEWAY_ID = 'gateway-01'
$env:MICHAN_WS_URL = 'ws://127.0.0.1:8000/ws/v1/gateway'
$env:MICHAN_GATEWAY_DB = Join-Path (Get-Location) 'ledger.db'
.\.venv\Scripts\python.exe -m gateway.runner --simulate
```

`--simulate` chạy Gateway/firmware chính với VirtualYoloBit/MockHAL. Không chạy `michan-command-peer-diagnostic.py`, `tests.fakes.command_peer` hoặc MockBackendV3 làm Gateway vận hành. Nếu 8000 bận, chọn port rảnh và đổi cùng lúc URL backend/FE/Gateway; không dừng tiến trình đang dùng của người khác. Có thể chạy Simulator và backend bằng interpreter riêng theo requirements của từng thư mục. Đây là mô phỏng, chưa nghiệm thu GPIO/thiết bị vật lý.

Môi trường mới hoàn toàn: theo [bootstrap database riêng](BACKEND_FE_INTEGRATION_HANDOFF.md#chạy-backend-local-database-riêng), dùng catalog `contracts/examples/dashboard-provisioning.mock.json` với gateway-01 và một ledger mới trong thư mục môi trường đó. Mỗi môi trường có cặp DB/ledger riêng; khởi động lại dùng lại cặp cũ. Head migration vẫn `0005_recommender`.

Chờ connection ONLINE, heartbeat, settings receipt, control.applied đúng ledger/sync/version/clock và LED overlay INACTIVE hiện hành trước thao tác. `alarm.applied=UNSUPPORTED` có thể là khả năng phần cứng đã khai báo, không được ngụy tạo `APPLIED`. Nếu ledger bị mất/khác binding, giữ trạng thái từ chối và điều tra quy trình phục hồi; không dùng ID hardcode thay bằng chứng.

## Kiểm chứng

### Cấu hình và nguyên nhân đã xác minh

Kiểm tra file cấu hình local (không in secret): `.env` backend khai báo `gateway-01`, SQLite `michan.db`, CORS `http://localhost:5173`, không khai báo `GATEWAY_CREDENTIAL`. Environment của tiến trình có thể ghi đè các giá trị này; không có snapshot môi trường tại thời điểm FE gặp lỗi. Gateway mặc định `8000/gateway-01`, diagnostic khai báo `8001/test-gateway`. Đây là các điểm phải đối chiếu khi chạy, chưa đủ để kết luận nguyên nhân của mọi 409 lịch sử.

Bằng chứng HW-04 trước sửa được giữ từ phiên trước tại `tmp/agent1-hw04-before.xml`: **1 FAIL** ở lệnh LED tiếp theo sau resync. Khi còn bản sửa Gateway thử nghiệm, ca đó **PASS**; ba chuỗi fan/LED/servo (mỗi thiết bị sáu lệnh, có resync và reconnect) đều PASS. Test chạy CLI công khai `gateway.runner --simulate` thực hiện sáu lệnh thành công, không diagnostic. Tests còn xác nhận ledger khác bị từ chối, PENDING/UNKNOWN chặn lệnh mới, retry không thực thi lần hai và REJECTED không tự đổi thành lệnh mới. Sau hoàn tác, chạy lại riêng HW-04 được **1 FAIL, 5 deselected, 20,42 giây**, LED OFF trả `409 GATEWAY_UNAVAILABLE`; artifact local `tmp/hw04-after-hardware-revert.xml`.

### Kết quả chạy ngày 24/11/2026 trước hoàn tác Hardware

Các số sau đếm case khác nhau trong từng nhóm, lấy kết quả chạy lại của đúng case sau sửa; **không phải một lượt full suite sạch** và không cộng trùng các lần chạy lại.

| Nhóm | Kết quả cuối | Artifact cục bộ trong `tmp/` |
| --- | --- | --- |
| Backend SQLite: cursor/query/quota, Chart, history, auth, LED/evidence, OpenAPI | **167 PASS, 2 SKIP** (hai ca chỉ dành cho PostgreSQL) | `feedback-regression-sqlite.xml` + `feedback-regression-retry.xml` |
| PostgreSQL thật: Chart/history/order, contract và OpenAPI | **80 PASS** | `feedback-final-postgres.xml` + `feedback-postgres-final-retry.xml` |
| Backend ↔ Gateway/firmware, cùng backend safety boundaries | **24 PASS, 5 XFAIL nghiêm ngặt** | `feedback-final-controls.xml` + `feedback-controls-final-retry.xml` |
| Toàn bộ `src/hardware/tests` | **58 PASS** | `feedback-final-hardware.xml` |
| Ruff backend | **PASS** | `python -m ruff check . --no-cache` |

Lượt đầu SQLite là 164 PASS / 3 FAIL / 2 SKIP; PostgreSQL là 78 PASS / 1 FAIL / 1 ERROR; nhóm tích hợp là 21 PASS / 3 FAIL / 5 XFAIL. Các lỗi được phân biệt và xử lý như sau:

- Test archive còn giả định contract hiện hành luôn là 1.0.0. Sửa test để giữ nguyên bản archive và mọi nội dung cũ, chỉ loại các delta Chart/order đã công bố khỏi phép so sánh. Không sửa archive cho khớp runtime mới.
- Test REJECTED so sánh cả `status_as_of` của hai lần đọc. Sửa test kiểm tra timestamp đọc tăng, toàn bộ dữ liệu command còn lại giữ nguyên.
- Test replay coi mọi record pending ở Gateway là chưa từng tới backend. Kiểm tra DB đã chứng minh có event live được commit nhưng mất receipt. Test mới kiểm tra batch có `attempts=0` phải vào backend với replay=true; event đã nhận giữ nguyên cờ gốc; mọi ID và measured_at được giữ nguyên, không tạo automation từ mẫu nóng gửi bù. Không thay payload, ledger hoặc cờ trong DB để làm test đạt.
- Có HTTP login ReadTimeout, một PostgreSQL connection timeout và hai test LED hết hạn bằng chứng ở lượt chạy song song. Chạy lại riêng các case đều PASS; không thay timeout, quota hay admission của sản phẩm. Đây là giới hạn ổn định của lượt test đồng thời, không phải bằng chứng hệ thống đạt stress/load test.

Năm XFAIL của lượt chạy trước hoàn tác là HW-01 (giờ thực thi ACK), HW-02 (ngưỡng offline), HW-03 (OFFLINE_RULE ingress), HW-05 (quality cảm biến cửa), HW-06 (deadline ở firmware). HW-04 đã được bỏ marker XFAIL khi thử bản sửa; test Backend được giữ nguyên nên ca này hiện FAIL sau hoàn tác. Xem [bàn giao hardware](HARDWARE_FRONTEND_FEEDBACK_HANDOFF.md); không tính XFAIL là đạt nghiệm thu. Các cảnh báo thư viện FastAPI/Starlette/Uvicorn được giữ trong log.

### Chạy lại kiểm thử

Từ `src/backend`, dùng các interpreter riêng theo hướng dẫn tích hợp. Chạy lần lượt để tránh nhiễu thời gian:

```powershell
$env:TEST_DATABASE_KIND = 'sqlite'
.\.venv\Scripts\python.exe -m pytest tests/unit/test_dashboard_continuation.py tests/unit/test_dashboard_queries.py tests/unit/test_abuse_control.py tests/integration/test_dashboard_chart.py tests/integration/test_dashboard_history.py tests/integration/test_dashboard_history_order.py tests/integration/test_dashboard_authorization.py tests/integration/test_command_led.py tests/integration/test_command_evidence_constraints.py tests/contract/test_dashboard_history_api.py tests/contract/test_command_candidate.py tests/contract/test_core_candidate.py tests/contract/test_openapi_consistency.py -q -p no:cacheprovider
.\.venv\Scripts\python.exe -m pytest tests/integration/test_frontend_control_hardware.py tests/integration/test_real_hardware.py tests/integration/test_real_hardware_gaps.py tests/integration/test_hardware_backend_boundaries.py -q -rxX -p no:cacheprovider
.\.venv\Scripts\python.exe -m ruff check . --no-cache

# Chỉ DB test riêng, tên test_* hoặc *_test; không dùng DATABASE_URL vận hành.
$env:TEST_DATABASE_KIND = 'postgresql'
# TEST_DATABASE_URL do môi trường riêng cung cấp. Fixture tạo schema riêng mỗi case.
.\.venv\Scripts\python.exe -m pytest tests/integration/test_dashboard_chart.py tests/integration/test_dashboard_history.py tests/integration/test_dashboard_history_order.py tests/contract/test_dashboard_history_api.py tests/contract/test_core_candidate.py tests/contract/test_openapi_consistency.py -q -p no:cacheprovider

$env:CHART_BENCHMARK = '1'
$env:CHART_BENCHMARK_REPORT = '../../tmp/chart-benchmark-rerun.json'
.\.venv\Scripts\python.exe -m pytest tests/integration/test_dashboard_chart_benchmark.py -q -s -p no:cacheprovider
$env:CHART_BENCHMARK = '0'
```

Từ `src/hardware`: `.\.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider`. Không tái dùng `--basetemp` chứa dữ liệu cần giữ. Các JUnit/log trong `tmp/` là artifact local; source test và lệnh trên dùng để tái lập.

Không chạy UI Frontend, thiết bị vật lý hoặc toàn bộ backend suite tới hoàn tất trong phiên này. Lượt full backend khởi chạy ban đầu đã được dừng để tập trung nhóm hồi quy bị ảnh hưởng; không dùng kết quả dở đó làm bằng chứng. Không reset DB vận hành, không sửa UI, không commit/push/deploy.

### Benchmark PostgreSQL và quyết định index

**1 PASS**, 192,48 giây cho toàn bộ seed/đo/cleanup (`tmp/feedback-chart-benchmark-final.xml`). PostgreSQL **18.4**, schema test riêng; dataset tổng hợp **60.480 event / 80.640 quantity**, ba sensor, 7 ngày với chu kỳ 30 giây, có INVALID/MISSING. Đo sau khi các lượt test khác đã kết thúc; ứng dụng benchmark không khởi chạy background scheduler. Không đổi planner, work_mem, index hoặc migration.

[Kết quả gốc, từng lần đo và EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)](evidence/frontend-feedback-chart-postgres.json) được lưu trong repository. Cột service là trung vị ba lần sau một lần warmup, gồm auth, readiness, truy vấn, projection và serialize JSON; **không phải HTTP latency hay SLA production**. Baseline đọc hết event bằng cursor thật, page_size=1000. Cột EXPLAIN là một lần đo execution ở server, không phải trung vị và không bao gồm serialize.

| Sensor / khoảng | Điểm mỗi series | Chart SQL EXPLAIN (ms) | Chart service (ms) | Toàn bộ logs service (ms) | JSON Chart / logs (byte) | Trang logs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| DHT11 / 24 giờ | 13 | 229,3 | 224,0 | 1.919,9 | 4.031 / 1.567.610 | 3 |
| DHT11 / 7 ngày | 15 | 1.214,8 | 1.247,0 | 13.881,9 | 4.441 / 10.976.338 | 21 |
| LDR / 24 giờ | 13 | 54,3 | 134,9 | 1.793,9 | 1.887 / 1.521.456 | 3 |
| LDR / 7 ngày | 15 | 427,7 | 344,4 | 12.964,8 | 2.062 / 10.653.409 | 21 |

Chart nhanh hơn đọc hết logs khoảng **8,6–37,6 lần** trong phép đo service này, payload giảm hơn 99,7%. Không dùng phép so sánh đó để nói Chart nhanh hơn một trang logs đơn lẻ.

Plan 24 giờ dùng `ix_sensor_events_sensor_history` qua Bitmap Index/Heap Scan. Plan 7 ngày chọn sequential scan/hash join với tập lọc lớn; riêng DHT11 sort bằng external merge khoảng **4.696 KiB trên disk**, LDR sort trong RAM. Đây là các chi tiết thực đo, không suy ra thiếu index chỉ từ việc planner chọn sequential scan. **Chưa thêm index/migration** trong gói này: index hiện hữu đã phục vụ khoảng chọn lọc; phép đo chưa chứng minh index mới xử lý được chi phí window/sort của khoảng 7 ngày.

Giới hạn: chỉ dataset tổng hợp chu kỳ 30 giây, không phải nghiệm thu bảy ngày ở tần suất 1 Hz hoặc tải nhiều người dùng. Nếu triển khai với dữ liệu dày hơn, cần đo lại trên thể tích thực, chú ý sort spill và latency DHT11 7 ngày; không hứa mọi request dưới một giây. FE vẫn dùng refresh tối thiểu 30 giây, hai chart khoảng 4 reads/phút trong quota 120 reads/user/60 giây. Bộ benchmark ban đầu lỗi render bind danh sách quantity; đã sửa phần EXPLAIN trong test, không sửa thuật toán SQL runtime để lấy số đo.
