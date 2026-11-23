# Backend API Contract

## HTTP contract chính thức 1.0.0

**[openapi.json](openapi.json)** là nguồn HTTP contract chính thức duy nhất: **19 operations**, `info.version = 1.0.0`, `x-status = PUBLISHED`. Trường `openapi = 3.1.0` là phiên bản chuẩn OpenAPI, không phải phiên bản API. Các endpoint vẫn dưới `/api/v1`.

Ngày 2026-11-23, người dùng quyết định promote trong repository và thay thế yêu cầu cũ giữ baseline 12 operations. `x-publication` ghi phạm vi và nguồn candidate; không có reviewer/chữ ký đối tác được tạo. Công bố contract và nghiệm thu tích hợp là hai trạng thái riêng: **review FE/HW/AI và nghiệm thu bên ngoài vẫn pending**. Không promote contract Gateway/AI, không tạo Git release hay deploy.

FE đọc [API guide](frontend-api-guide.md) và [bàn giao/mock mapping](../../../docs/BACKEND_FE_INTEGRATION_HANDOFF.md). WebSocket FE `/api/v1/events` có [hướng dẫn riêng theo runtime](frontend-api-guide.md#websocket), không tính vào 19 HTTP operations. FE vẫn cần adapter, auth/session, realtime và browser acceptance.

## Thay đổi so với baseline 0.5.0-draft

- Thêm mô tả 7 operation đã có ở runtime: `createCommand`, `getCommand`, `listCommandLogs`, `createVoiceCommand`, `listSuggestions`, `decideSuggestion`, `listAlerts`. Không thêm endpoint hoặc nghiệp vụ runtime.
- `Device` bổ sung hai field required: `last_updated_source` nullable và `led_alert` theo loại thiết bị (object với LED, null với loại khác); giữ enum và ý nghĩa lịch sử của `confirmed_state`.
- Giữ auth/roles, Problem errors/headers, quota, settings PATCH với `expected_version`, pagination, request identity, retry và manual lock. Alerts vẫn ACTIVE/RESOLVED; không có acknowledge hoặc API preferences.
- Đưa vào bản chính thức các descriptions, constraints, examples và metadata đã đối chiếu: DecisionInput chỉ một giá trị không-null; suggestion nhóm có trường nullable, `recommendation.actions[]`, `commands[]` và kết quả từng command độc lập. Không sửa hành vi để khớp mock FE.

Baseline 12 operations được lưu trong Git tại `b0879a72b815d4c404f6c8377c424637ddefef57`; [candidate core](drafts/core/openapi.core.draft.json) giữ schema/examples lịch sử, trạng thái `SUPERSEDED`, trỏ về bản chính thức. [Các draft Gateway](drafts/README.md) và [tích hợp AI](../../../docs/BACKEND_AI_INTEGRATION.md) giữ phạm vi review riêng.

## Danh mục 19 HTTP operations

| Method/path | operationId |
| --- | --- |
| `POST /api/v1/auth/login` | `login` |
| `GET /api/v1/auth/me` | `getCurrentUser` |
| `POST /api/v1/auth/logout` | `logout` |
| `GET /api/v1/users` | `listUsers` |
| `POST /api/v1/users` | `createUser` |
| `PATCH /api/v1/users/{user_id}/role` | `changeUserRole` |
| `GET /api/v1/system-settings` | `readSystemSettings` |
| `PATCH /api/v1/system-settings` | `patchSystemSettings` |
| `GET /api/v1/gateways` | `listGateways` |
| `GET /api/v1/devices` | `listDevices` |
| `GET /api/v1/sensors/latest` | `readLatestSensors` |
| `GET /api/v1/sensor-logs` | `listSensorLogs` |
| `POST /api/v1/commands` | `createCommand` |
| `GET /api/v1/commands/{cmd_id}` | `getCommand` |
| `GET /api/v1/command-logs` | `listCommandLogs` |
| `POST /api/v1/voice-commands` | `createVoiceCommand` |
| `GET /api/v1/suggestions` | `listSuggestions` |
| `POST /api/v1/suggestions/{suggestion_id}/decision` | `decideSuggestion` |
| `GET /api/v1/alerts` | `listAlerts` |

## Ví dụ và kiểm chứng

- [Response mẫu](examples/dashboard-responses.json) minh họa kết quả đọc Gateway, thiết bị, snapshot cảm biến và lịch sử đo bằng dữ liệu `DRAFT-MOCK`.
- [Manifest mẫu](examples/dashboard-provisioning.mock.json) và [schema provisioning](dashboard-provisioning.schema.json) mô tả dữ liệu khởi tạo catalog dashboard.
- ID dashboard phân biệt hoa thường và giữ nguyên Unicode, kể cả tiếng Việt, CJK và emoji. Backend từ chối ID có khoảng trắng đầu hoặc cuối, ký tự điều khiển U+0000–U+001F hoặc U+007F–U+009F, hoặc surrogate U+D800–U+DFFF. Tên Gateway, thiết bị và cảm biến trong manifest chứa U+0000 hoặc surrogate đơn lẻ cũng bị từ chối trước khi ghi trên SQLite và PostgreSQL; Unicode hợp lệ ngoài BMP được giữ nguyên.
- Provisioning dùng giá trị số nguyên phiên bản 1 theo JSON Schema: `schema_version: 1` và `1.0` đều được chấp nhận và chuẩn hóa thành 1. Không có quy tắc riêng về cách viết số; boolean, chuỗi và phiên bản khác bị từ chối. CLI trả exit 2 cho manifest không hợp lệ và không thay đổi catalog.
- DHT11 dành riêng `-999` để báo lỗi nhiệt độ/độ ẩm. Backend phân loại `INVALID/OUT_OF_RANGE` ngay cả khi miền manifest chứa giá trị này. Số JSON có số mũ vượt khả năng biểu diễn của Decimal cũng được phân loại `INVALID/OUT_OF_RANGE` theo từng đại lượng. Lịch sử trả `null` cho đại lượng lỗi, giữ số đo hiện tại hợp lệ trước đó và lưu đại lượng hợp lệ còn lại cùng event. Bằng chứng so sánh số được giữ chính xác ở dạng gọn để phân biệt duplicate/conflict, không đưa số lỗi vào HTTP response.
- Lỗi query lịch sử trả `errors[].field` theo tham số cần sửa (`page_size`, `from`, `to`, `gateway_id`, `sensor_id`). Thiếu một mốc chỉ tên mốc còn thiếu; khoảng đảo ngược hoặc quá bảy ngày chỉ cả `from` và `to`. Lỗi cursor dùng `continuation`; tên query không được hỗ trợ dùng `query` và không phản chiếu tên/giá trị đầu vào.

Từ `src/backend`, dùng môi trường đã cài `requirements.lock` để kiểm tra OpenAPI và đối chiếu các operation, schema, quyền truy cập, phản hồi lỗi, CORS và hạn mức với backend.

```powershell
python -m openapi_spec_validator contracts/openapi.json
python -m pytest tests/contract tests/unit/test_abuse_control.py -q -p no:cacheprovider
```
