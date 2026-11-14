# Backend API Contract

openapi.json là contract đã review của toàn bộ backend. Các API từ feature tiếp theo được bổ sung vào cùng tài liệu này.

- Feature mới cập nhật contract chung cùng code/test trong PR.
- Thay đổi contract cần review trước khi cập nhật bản chuẩn.
- Tests đối chiếu runtime với contract đã review. Tests chỉ đọc bản chuẩn và báo semantic drift để reviewer xử lý.
- Khi mở rộng API, cập nhật security, response/error, CORS và policy limiter tương ứng, cùng các kiểm tra operation inventory.

Chạy từ src/backend với dependencies trong requirements.lock

```powershell
.venv/Scripts/python.exe -m pytest tests/contract tests/unit/test_abuse_control.py -q -p no:cacheprovider
```
