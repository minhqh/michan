# Setup & Run Guide

Hướng dẫn này dành cho người mới clone repository và muốn chạy Mi-chan tại máy cá nhân. Mi-chan là hệ thống nhiều tiến trình; Frontend, Backend, AI và Hardware/Gateway có môi trường Python/Node riêng. Không tạo một Python virtual environment dùng chung cho tất cả phân hệ.

## 1. Yêu cầu môi trường

| Thành phần | Yêu cầu | Khi nào cần |
|---|---|---|
| Git | Bản hiện hành | Clone và làm việc với repository. |
| Node.js | `>=22.12.0` (repo có `.nvmrc` major `22`) và npm | Frontend. |
| Python cho Backend | `>=3.14,<3.15` | Backend FastAPI. |
| `uv` | Bản hiện hành | Tạo môi trường và cài dependency Backend theo lockfile. |
| Python cho AI | Khuyến nghị Python `3.12` theo README của AI service | NLP/Recommender service và huấn luyện model. |
| Python cho Hardware | `>=3.10` | Gateway, simulator và test phần cứng. |
| Board/tooling | Yolo:Bit, driver/cổng Serial và `mpremote` hoặc Thonny | Chỉ cần khi nạp firmware/chạy board thật. |

Các dịch vụ có thể chạy độc lập. Muốn khám phá giao diện thì chỉ cần Frontend ở Mock API mode; muốn chạy luồng tích hợp thì cần khởi động các dịch vụ tương ứng.

> Repository hiện không có `docker-compose.yml` hoặc lệnh khởi động một lần cho toàn hệ thống. Hãy chạy từng phân hệ theo các mục dưới đây.

## 2. Chạy nhanh Frontend (Mock API)

Đây là cách nhanh nhất để mở giao diện mà không cần Backend, AI, Gateway hay phần cứng.

```bash
cd src/frontend
npm ci
npm run dev
```

Mở địa chỉ Vite hiển thị trong Terminal, mặc định thường là `http://localhost:5173`.

Tạo `.env.local` nếu cần ghi đè cấu hình mẫu. Tối thiểu để chạy Mock API:

```env
VITE_USE_MOCK_API=true
VITE_API_BASE_URL=http://127.0.0.1:8000
VITE_API_TIMEOUT_MS=15000
```

Mock API dùng dữ liệu giả lập; dữ liệu này không đại diện cho trạng thái cảm biến/thiết bị vật lý và không phải dữ liệu Backend lưu bền vững.

Các lệnh Frontend:

```bash
npm run dev
npm run lint
npm run build
npm run preview
```

Chi tiết từng trang, cấu trúc code, API client, feature flags và Vercel: [Frontend README](src/frontend/README.md) và [Frontend Integration Status](src/frontend/INTEGRATION-STATUS.md).

## 3. Cài đặt và chạy Backend

### 3.1 Tạo môi trường và cài dependency

Backend yêu cầu Python `3.14.x` và `uv`. Từ thư mục repository:

```bash
cd src/backend
uv venv --python 3.14 .venv
```

Cài dependency theo lockfile và cài package local:

**Windows PowerShell**

```powershell
uv pip install --python .venv/Scripts/python.exe -r requirements.lock
uv pip install --python .venv/Scripts/python.exe --no-deps -e .
uv pip check --python .venv/Scripts/python.exe
.\.venv\Scripts\Activate.ps1
```

**macOS / Linux**

```bash
uv pip install --python .venv/bin/python -r requirements.lock
uv pip install --python .venv/bin/python --no-deps -e .
uv pip check --python .venv/bin/python
source .venv/bin/activate
```

### 3.2 Tạo file cấu hình

Từ `src/backend`, sao chép `.env.example` thành `.env`:

**Windows PowerShell**

```powershell
Copy-Item .env.example .env
New-Item -ItemType Directory -Force -Path .\data | Out-Null
```

**macOS / Linux**

```bash
cp .env.example .env
mkdir -p data
```

Cấu hình local mặc định trong `.env.example` dùng SQLite file:

```env
DATABASE_URL=sqlite+pysqlite:///./data/michan.db
GATEWAY_ID=gateway-01
CORS_ORIGINS=["http://localhost:5173"]
SESSION_TTL_SECONDS=3600
WEB_CONCURRENCY=1
UVICORN_WORKERS=1
```

Có thể dùng PostgreSQL thay SQLite bằng `DATABASE_URL` theo định dạng `postgresql+psycopg://...`; database phải được tạo trước. Không dùng SQLite in-memory. Backend hiện yêu cầu một process/một worker; không tăng `WEB_CONCURRENCY` hoặc `UVICORN_WORKERS`.

Các biến tùy chọn quan trọng:

| Biến | Mục đích |
|---|---|
| `GATEWAY_CREDENTIAL` | Secret riêng xác thực WebSocket Gateway; phải được cấp/cấu hình khớp ở Backend và Gateway. |
| `NLP_URL` | URL endpoint NLP, ví dụ `http://127.0.0.1:9000/nlp`. Không khai báo hoặc AI không khả dụng thì Backend dùng fallback theo thiết kế. |
| `RECOMMEND_URL` | URL Recommender, ví dụ `http://127.0.0.1:9000/recommend`. |
| `AI_CREDENTIAL` | Bearer secret dùng chung giữa Backend và AI service nếu bật xác thực ở AI. |
| `NLP_TIMEOUT_SECONDS` | Timeout NLP; tối đa 2 giây theo validator Backend. |
| `RECOMMEND_TIMEOUT_SECONDS` | Timeout Recommender. |
| `LOG_LEVEL` | Mức log của Backend. |

Không commit `.env`, password, Gateway credential, AI credential hoặc database credentials. Các file `.env.example` chỉ là giá trị mẫu.

### 3.3 Migration, bootstrap và seed catalog demo

Vẫn đứng tại `src/backend`, sau khi `.env` đã có cấu hình phù hợp:

```bash
python -m alembic upgrade head
python -m alembic current
python -m michan_backend.cli bootstrap-admin
python -m michan_backend.cli provision-dashboard --file contracts/examples/dashboard-provisioning.mock.json
```

`bootstrap-admin` sẽ yêu cầu thông tin đăng nhập qua prompt nếu chưa cấu hình biến bootstrap trong môi trường. `provision-dashboard` dùng manifest mẫu `DRAFT-MOCK` để tạo catalog Gateway/device/sensor cho môi trường phát triển; thao tác này không tạo ra telemetry thật. Thiết bị và cảm biến chỉ có dữ liệu hiện hành sau khi Gateway gửi dữ liệu hợp lệ.

### 3.4 Khởi động Backend

```bash
python -m michan_backend.gateway.runner --host 127.0.0.1 --port 8000
```

Mở Swagger UI tại `http://127.0.0.1:8000/docs`, ReDoc tại `/redoc` hoặc schema runtime tại `/openapi.json`.

Chi tiết module, cấu hình và test: [Backend README](src/backend/README.md) và [Backend module README](src/backend/michan_backend/README.md).

## 4. Cài đặt và chạy AI Service (tùy chọn)

AI service nằm trong `src/core-ai/michan-ai` và có môi trường độc lập. README của package ghi nhận Python `3.12` là phiên bản khuyến nghị. Tại snapshot repository này, package **không có `requirements.txt` hoặc lockfile riêng**, dù README cũ từng tham chiếu tới `requirements.txt`; do đó cài các package trực tiếp trong virtual environment như dưới đây.

**Windows PowerShell**

```powershell
cd src/core-ai/michan-ai
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install fastapi uvicorn pydantic numpy pandas scikit-learn joblib underthesea matplotlib python-dotenv pytest httpx
```

**macOS / Linux**

```bash
cd src/core-ai/michan-ai
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install fastapi uvicorn pydantic numpy pandas scikit-learn joblib underthesea matplotlib python-dotenv pytest httpx
```

Hai model artifact `models/logistic_regression.joblib` và `models/svm.joblib` đã nằm trong repository snapshot. Nếu cần huấn luyện lại/đánh giá, chạy từ `src/core-ai/michan-ai`:

```bash
python -m src.classifier.train
python -m src.classifier.evaluate
```

Khởi động API:

```bash
python -m src.api.main
```

Mặc định service lắng nghe `http://127.0.0.1:9000`. Kiểm tra `http://127.0.0.1:9000/health`; Swagger tại `/docs`. Biến cấu hình: `MODEL_NAME`, `CONFIDENCE_THRESHOLD`, `API_HOST`, `API_PORT`, `AI_CREDENTIAL`. `python-dotenv` cho phép đọc `.env`; nếu không cài package này, các giá trị cần được truyền qua môi trường hệ điều hành.

Để Backend gọi AI service, đặt trong `src/backend/.env`:

```env
NLP_URL=http://127.0.0.1:9000/nlp
RECOMMEND_URL=http://127.0.0.1:9000/recommend
```

Nếu bật `AI_CREDENTIAL`, phải cấu hình cùng secret cho cả AI service và Backend. Xem [AI Service README](src/core-ai/michan-ai/README.md) và [AI ↔ Backend Integration](src/core-ai/michan-ai/docs/AI_BACKEND_INTEGRATION.md).

## 5. Cài đặt và chạy Hardware/Gateway

### 5.1 Cài dependencies

Từ repository root:

```bash
python -m venv .venv-hardware
```

Kích hoạt môi trường vừa tạo rồi cài dependency:

```bash
python -m pip install -r src/hardware/requirements.txt
```

Hoặc dùng môi trường riêng trong `src/hardware`. Hardware package yêu cầu Python `>=3.10`; tránh dùng chung môi trường Backend Python 3.14 nếu muốn tách dependency rõ ràng.

### 5.2 Chạy test và mô phỏng trực quan (không cần board thật)

Từ repository root:

```bash
python -m pytest src/hardware -v
```

Mô phỏng trực quan sử dụng virtual serial/Yolo:Bit:

**Windows PowerShell**

```powershell
$env:PYTHONPATH = "src/hardware"
python -m simulator.demo_visual
```

**macOS / Linux**

```bash
PYTHONPATH=src/hardware python -m simulator.demo_visual
```

### 5.3 Kết nối Gateway simulator với Backend

Khởi động Backend trước. Sau đó mở terminal riêng:

```bash
cd src/hardware
python -m gateway.runner --ws-url ws://127.0.0.1:8000/ws/v1/gateway --db ledger.db --simulate
```

Nếu Backend đã bật xác thực Gateway, cấu hình cùng `GATEWAY_ID` và `GATEWAY_CREDENTIAL` theo thông tin được cấp. Không dùng credential của user đăng nhập Web; Gateway có secret riêng.

### 5.4 Board thật

Để nạp firmware và kết nối board thật, cần Yolo:Bit, driver/serial port phù hợp với hệ điều hành và công cụ `mpremote` hoặc Thonny. Tham khảo mục **Hướng dẫn nạp Firmware** trong [Hardware README](src/hardware/README.md); thay `/dev/ttyUSB0` bằng cổng Serial thực tế (ví dụ `COMx` trên Windows).

## 6. Chạy nhiều dịch vụ cùng lúc

Mỗi tiến trình cần một terminal riêng. Thứ tự tham khảo khi muốn thử toàn chuỗi:

1. (Tùy chọn) AI Service tại cổng `9000`.
2. Backend tại cổng `8000`, sau khi migration/bootstrap/provision hoàn tất.
3. Hardware Gateway simulator hoặc Gateway kết nối board thật.
4. Frontend tại cổng `5173`.

Frontend ở Mock API mode vẫn có thể chạy khi không có Backend/Gateway. Để Frontend đọc dữ liệu từ Backend, phải cấu hình `VITE_USE_MOCK_API=false`, API base URL, feature flags phù hợp và CORS origin chính xác. Tham khảo [Frontend Integration Status](src/frontend/INTEGRATION-STATUS.md); không bật đồng loạt các flag chỉ để thử vì mỗi luồng còn phụ thuộc mapping và kiểm thử.

## 7. Kiểm tra trước khi báo lỗi

- Đã chạy đúng terminal tại thư mục có `package.json` hoặc `pyproject.toml` tương ứng.
- Frontend dùng Node `>=22.12.0`; Backend dùng Python `3.14.x`; AI khuyến nghị Python `3.12`; Hardware dùng Python `>=3.10`.
- Đã kích hoạt đúng virtual environment cho terminal hiện tại.
- Backend có thư mục `src/backend/data/`, `.env` hợp lệ và đã chạy Alembic migration.
- `GATEWAY_ID`, `GATEWAY_CREDENTIAL`, `AI_CREDENTIAL` được cấu hình ở đúng phân hệ nếu bật xác thực/tích hợp.
- Backend `CORS_ORIGINS` chứa đúng origin Frontend (không dùng wildcard `*`).
- Không nhầm HTTP `202 Accepted` với việc thiết bị đã thực thi thành công; xem command status/evidence.
- Khi chỉ cần chạy giao diện độc lập, đặt `VITE_USE_MOCK_API=true`.

## 8. Tài liệu liên quan

- [Project Overview](OVERVIEW.md)
- [Frontend README](src/frontend/README.md)
- [Backend README](src/backend/README.md)
- [AI Service README](src/core-ai/michan-ai/README.md)
- [Hardware README](src/hardware/README.md)
- [Documentation Index](docs/README.md)
