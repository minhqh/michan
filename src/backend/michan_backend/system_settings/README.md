# System settings và Gateway synchronization port

Module cung cấp GET/PATCH sáu settings, lưu metadata/version và trạng thái receipt của Gateway. Checkpoint này dùng port và mock; chưa có WebSocket, scheduler transport hoặc callback events/alerts. Contract Gateway vẫn là DRAFT-MOCK, chờ BE/HW review.

## Dữ liệu và HTTP

| Trường | Giá trị hợp lệ | Mặc định bootstrap |
| --- | --- | --- |
| `automation_mode` | `Suggest` hoặc `Auto` | `Suggest` |
| `temperature_threshold` | JSON number 0–50, bội chính xác 0.1 | 32.0 |
| `away_mode` | Boolean | false |
| `confirm_override_enabled` | Boolean | true |
| `max_sensor_age_seconds` | Integer 1–3600 | 30 |
| `suggestion_ttl_seconds` | Integer 1–3600 | 60 |

`GET /api/v1/system-settings` yêu cầu phiên `HOME_USER` hoặc `ADMIN`. `PATCH` yêu cầu Admin, `expected_version` integer ≥1 và ít nhất một trường settings. Cả hai dùng quota chung với auth/users và trả `Cache-Control: no-store` khi thành công. Trường bỏ qua được giữ nguyên, null và trường lạ bị từ chối. Metadata `updated_by` lấy từ actor; client không được tự gửi metadata.

[`router.read_patch`](router.py) đọc raw JSON với `Decimal`; [`schemas.temperature_tenths`](schemas.py) kiểm miền và độ chính xác trước khi đổi sang integer phần mười °C. `32.10` và `3.21e1` hợp lệ; `32.15` bị từ chối, không làm tròn. Integer như version hoặc TTL không nhận boolean, string hay `30.0`. JSON hỏng trả 400; input không hợp lệ trả 422, không cập nhật một phần.

[`repository.read_snapshot`](repository.py) đọc settings, sync và bootstrap metadata trong một joined query, kiểm schema và tính toàn vẹn trước khi trả response. Dữ liệu thiếu/hỏng sau bootstrap trả 503; service không tự seed hoặc reset defaults.

## PATCH và version

[`SettingsService.patch`](service.py) xác thực lại phiên/quyền Admin dưới mutation guard, đọc snapshot rồi so `expected_version`. Version cũ trả 409 `SETTINGS_VERSION_CONFLICT`, kể cả khi giá trị gửi bằng giá trị đang lưu. Client cần GET lại để quyết định thay đổi mới.

Với version đúng, no-op trả 200 và rollback cả guard increment: giữ values, version, metadata, sync state và không notify. Thay đổi thật dùng conditional UPDATE theo version, tăng `settings_version` một lần và cập nhật actor/time. Lỗi ghi settings hoặc sync rollback toàn transaction. Retry do lock tạm thời vẫn giữ `expected_version` gốc.

Chỉ thay đổi mode hoặc nhiệt độ làm `desired_gateway_version` nhận settings version mới. Bốn trường còn lại tăng settings version nhưng không tạo thêm Gateway sync work. Sau commit, service gọi `notify_settings_available(gateway_id)` nếu projection đổi và có port. Đây là best-effort hint; lỗi notify được log bằng thông báo cố định và không làm mất dữ liệu đã commit.

| Version / trạng thái | Ý nghĩa |
| --- | --- |
| `settings_version` | Tăng với mọi thay đổi thực sự của sáu trường. |
| `desired_gateway_version` | Version của projection hai trường Gateway cần nhận; có thể nhảy số. |
| `config_version` | Tên trong snapshot/receipt của desired version. |
| `acknowledged_gateway_version` | Version đã được current connection xác nhận và backend lưu. |
| `PENDING` / `SYNCED` | `SYNCED` khi ack bằng desired; đây là trạng thái receipt, không phải trạng thái online hay thực thi thiết bị. |

## Port và receipt

[`gateway_port.py`](gateway_port.py) định nghĩa hai chiều giao tiếp. Composition nhận `create_app(..., gateway_port=adapter)`; adapter bind với `app.state.settings_service` sau khi tạo app.

| Giao diện | Trách nhiệm |
| --- | --- |
| `read_latest_gateway_snapshot(gateway_id)` | Đọc projection immutable của đúng Gateway đã cấu hình. |
| `gateway_connection_ready(context)` | Dưới current-connection gate, xóa receipt cũ và trả snapshot hiện hành sau transaction. |
| `record_gateway_receipt(context, payload)` | Validate schema/Gateway/version và ghi acknowledgement nếu hợp lệ. |
| `current_connection(context)` | Adapter kiểm context do nó cấp và giữ quyền xuyên suốt callback/commit. |
| `notify_settings_available(gateway_id)` | Hint sau commit; adapter đọc latest lúc gửi. |

`GatewaySnapshot` gồm `type=settings.snapshot`, `schema_version=1`, `gateway_id`, `config_version` và đúng hai settings mode/nhiệt độ. `GatewayReceipt` gồm `type=settings.applied` và các field envelope tương ứng. Cả hai strict, closed, frozen; JSON output của nhiệt độ vẫn là number.

Receipt sai schema/Gateway/context hoặc version tương lai trả `invalid`; version cũ trả `stale`; version desired đã ACK trả `duplicate`, giữ nguyên timestamp; version desired chưa ACK trả `accepted` và ghi UTC receipt time. No-op receipt rollback cả guard. Lỗi storage không được đổi thành thành công. Khi không có adapter, các callback cần connection context bị từ chối.

Reconnect xóa ACK cũ và cần receipt của context mới. Backend restart giữ settings/desired/ack bền trong DB; lần adapter kết nối lại sẽ xác nhận lại. Nếu offline qua nhiều thay đổi, adapter đọc latest, không replay từng bản trung gian.

[`FakeGatewayAdapter`](../../tests/fakes/gateway.py) dùng lock và object identity để mô phỏng quyền current connection. Test điều khiển retry bằng fake clock với khoảng đề xuất 5 giây; app không tự chạy socket hoặc scheduler. `FakeGateway.persisted` là dữ liệu trong bộ nhớ của mock, không chứng minh lưu vật lý trên Gateway.

## Ví dụ và coverage

PATCH với Bearer Admin:

```json
{"expected_version":1,"automation_mode":"Auto","temperature_threshold":33.5}
```

Thành công trả đủ sáu trường, version mới, actor/time và `gateway_sync`. Nếu chưa nhận receipt của desired mới, sync là `PENDING`. Gửi lại body trên sau khi version đã tăng trả 409. Gửi đúng version hiện hành với nhiệt độ `33.50` là no-op; `33.51` trả 422.

Contract HTTP ở [`openapi.json`](../../contracts/openapi.json); boundary Gateway ở [gateway-settings.md](README.md). Các file [`test_settings_validation.py`](../../tests/contract/test_settings_validation.py), [`test_settings_races.py`](../../tests/integration/test_settings_races.py), [`test_settings_persistence.py`](../../tests/integration/test_settings_persistence.py), [`test_gateway_settings_sync.py`](../../tests/integration/test_gateway_settings_sync.py) và [`test_gateway_settings_receipts.py`](../../tests/integration/test_gateway_settings_receipts.py) chứa các case tương ứng. Kết quả lịch sử không chứng minh checkpoint này đã được chạy tests hoặc được HW chấp thuận.
