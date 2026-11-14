# Backend API Contract

[OpenAPI](openapi.json) phiên bản `0.5.0-draft` mô tả 12 operation. Bốn GET dashboard đã khả dụng và dùng chung hạn mức `reads` với các API đọc khác. FE review và UAT đang chờ. [Hướng dẫn tích hợp cho Frontend](frontend-api-guide.md).

- [Response mẫu](examples/dashboard-responses.json) minh họa kết quả đọc Gateway, thiết bị, snapshot cảm biến và lịch sử đo bằng dữ liệu `DRAFT-MOCK`.
- [Manifest mẫu](examples/dashboard-provisioning.mock.json) và [schema provisioning](dashboard-provisioning.schema.json) mô tả dữ liệu khởi tạo catalog dashboard.
- ID dashboard phân biệt hoa thường và giữ nguyên Unicode, kể cả tiếng Việt, CJK và emoji. Backend từ chối ID có khoảng trắng đầu hoặc cuối, ký tự điều khiển U+0000–U+001F hoặc U+007F–U+009F, hoặc surrogate U+D800–U+DFFF. Tên Gateway, thiết bị và cảm biến trong manifest chứa U+0000 hoặc surrogate đơn lẻ cũng bị từ chối trước khi ghi trên SQLite và PostgreSQL; Unicode hợp lệ ngoài BMP được giữ nguyên.
- Provisioning dùng giá trị số nguyên phiên bản 1 theo JSON Schema: `schema_version: 1` và `1.0` đều được chấp nhận và chuẩn hóa thành 1. Không có quy tắc riêng về cách viết số; boolean, chuỗi và phiên bản khác bị từ chối. CLI trả exit 2 cho manifest không hợp lệ và không thay đổi catalog.
- DHT11 dành riêng `-999` để báo lỗi nhiệt độ/độ ẩm. Backend phân loại `INVALID/OUT_OF_RANGE` ngay cả khi miền manifest chứa giá trị này. Số JSON có số mũ vượt khả năng biểu diễn của Decimal cũng được phân loại `INVALID/OUT_OF_RANGE` theo từng đại lượng. Lịch sử trả `null` cho đại lượng lỗi, giữ số đo hiện tại hợp lệ trước đó và lưu đại lượng hợp lệ còn lại cùng event. Bằng chứng so sánh số được giữ chính xác ở dạng gọn để phân biệt duplicate/conflict, không đưa số lỗi vào HTTP response.
- Lỗi query lịch sử trả `errors[].field` theo tham số cần sửa (`page_size`, `from`, `to`, `gateway_id`, `sensor_id`). Thiếu một mốc chỉ tên mốc còn thiếu; khoảng đảo ngược hoặc quá bảy ngày chỉ cả `from` và `to`. Lỗi cursor dùng `continuation`; tên query không được hỗ trợ dùng `query` và không phản chiếu tên/giá trị đầu vào.

Từ `src/backend`, dùng môi trường đã cài `requirements.lock` để kiểm tra OpenAPI và đối chiếu các operation, schema, quyền truy cập, phản hồi lỗi, CORS và hạn mức với backend.

```powershell
.venv/Scripts/python.exe -m openapi_spec_validator contracts/openapi.json
.venv/Scripts/python.exe -m pytest tests/contract tests/unit/test_abuse_control.py -q -p no:cacheprovider
```
