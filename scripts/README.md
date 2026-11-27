# Scripts — Cài đặt & Vận hành Local (Mi-chan)

Thư mục `scripts/` chứa các công cụ tự động hóa giúp cài đặt đồng bộ 4 phân hệ bằng `uv` + `npm` và khởi chạy toàn bộ hệ thống trong một cửa sổ terminal duy nhất.

## 1. Yêu cầu tiên quyết

- **[uv](https://docs.astral.sh/uv/):** Công cụ quản lý Python và môi trường ảo (tự tải đúng Python 3.14 cho Backend và Python 3.12 cho Core-AI).
- **Node.js 22.x** (`>= 22.12`) và `npm` cho Frontend.
- Trình duyệt **Chrome** hoặc **Edge** (nếu kiểm thử tính năng thu âm giọng nói Web Speech API).

> **Lưu ý:** Không cài gộp chung 1 `.venv` cho cả dự án vì Backend yêu cầu `websockets >= 15` (Python 3.14), trong khi Hardware Gateway yêu cầu `websockets < 14` và Core-AI dùng artifact khớp `scikit-learn==1.9.1` (Python 3.12).

---

## 2. Cài đặt lần đầu (`setup.py`)

Chạy từ **thư mục gốc `michan/`**:

```powershell
uv run scripts/setup.py
```

Script tự động thực hiện tuần tự:

1. Tạo `scripts/.env.local` (nếu chưa có) kèm khóa `GATEWAY_CREDENTIAL` 32-byte chuẩn base64url (không chứa `=`).
2. Tạo `src/frontend/.env.local` (nếu chưa có) với `VITE_USE_MOCK_API=false` và bật đủ 8 cờ `VITE_*_API_ENABLED=true`.
3. Dựng `.venv` riêng và cài gói cho **Backend** (`requirements.lock`), **Hardware** (`uv sync`), **Core-AI** (`requirements.txt`), và chạy `npm install` cho **Frontend**.
4. Chạy `alembic upgrade head`, nạp danh mục thiết bị mẫu (`provision-dashboard`) và khởi tạo tài khoản `ADMIN` đầu tiên (`bootstrap-admin`).

### Tùy chọn dòng lệnh của `setup.py`

| Cờ | Tác dụng |
| :--- | :--- |
| `--skip-ai` | Bỏ qua cài đặt môi trường Core-AI |
| `--skip-hw` | Bỏ qua cài đặt môi trường Hardware |
| `--skip-fe` | Bỏ qua `npm install` của Frontend |
| `--skip-db` | Bỏ qua migrate, provision và bootstrap DB |
| `--no-bootstrap-admin` | Không hỏi mật khẩu khởi tạo Admin (dùng khi DB đã có tài khoản) |

---

## 3. Chạy đồng thời cả 4 phân hệ (`run_local.py`)

Chạy từ **thư mục gốc `michan/`**:

```powershell
uv run scripts/run_local.py
```

Thứ tự khởi động tự động:

1. **[AI]** Chạy Uvicorn tại `http://127.0.0.1:9000` và đợi `GET /health` trả `200 OK`.
2. **[BE]** Chạy Backend tại `http://127.0.0.1:8000` và đợi `/openapi.json` trả `200 OK`.
3. **[HW]** Chạy Gateway nối vào `ws://127.0.0.1:8000/ws/v1/gateway` ở chế độ giả lập `--simulate`.
4. **[FE]** Chạy Vite dev server tại `http://localhost:5173`.

Nhấn **`Ctrl + C`** để dừng và dọn sạch toàn bộ 4 tiến trình con (kể cả cây tiến trình `node.exe` trên Windows).

### Tùy chọn dòng lệnh của `run_local.py`

```powershell
# Chạy kèm mạch Yolo:Bit thật cắm qua cổng Serial (thay COM3 bằng cổng thực tế)
uv run scripts/run_local.py --real-hw --serial-port COM3

# Chạy không cần Core-AI (Voice dùng chế độ exact fallback 7 câu mẫu)
uv run scripts/run_local.py --no-ai

# Chỉ chạy AI + Backend + Hardware (bỏ Frontend)
uv run scripts/run_local.py --no-fe
```

---

## 4. Cấu trúc file cấu hình `scripts/.env.local`

File này nằm trong `.gitignore` (không commit lên Git). Mẫu chuẩn:

```env
DATABASE_URL=sqlite+pysqlite:///./data/michan_local.db
GATEWAY_ID=gateway-01
GATEWAY_CREDENTIAL=<chuỗi-43-ký-tự-sinh-từ-secrets.token_urlsafe(32)>
CORS_ORIGINS=["http://localhost:5173","[http://127.0.0.1:5173](http://127.0.0.1:5173)"]
SESSION_TTL_SECONDS=3600
WEB_CONCURRENCY=1
UVICORN_WORKERS=1
FORWARDED_ALLOW_IPS=
NLP_URL=[http://127.0.0.1:9000/nlp](http://127.0.0.1:9000/nlp)
NLP_TIMEOUT_SECONDS=2
RECOMMEND_URL=[http://127.0.0.1:9000/recommend](http://127.0.0.1:9000/recommend)
RECOMMEND_TIMEOUT_SECONDS=5
AI_CREDENTIAL=
MODEL_NAME=logistic_regression
BOOTSTRAP_ADMIN_USERNAME=admin
MICHAN_GATEWAY_DB=ledger_local.db
```

> **Lưu ý về cặp DB và Ledger:** Backend lưu định danh `ledger_id` của Gateway trong DB. Nếu cậu xóa file SQLite trong `src/backend/data/` để làm sạch dữ liệu, hãy xóa luôn file `ledger_local.db` tương ứng trong `src/hardware/` trước khi chạy lại để tránh lỗi `LedgerMismatch`.

---

## 5. Công cụ gom mã nguồn (`export_code.py`)

Dùng để xuất nhanh danh sách thư mục/file được chỉ định ra một file văn bản duy nhất (tự bỏ qua `.venv`, `node_modules`, ảnh, CSV, `.gitignore`):

```powershell
python scripts/export_code.py <file_hoac_thu_muc_1> <file_2> -o exports/output.txt
```
