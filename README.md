# Trợ lý ảo Mi-chan — Hệ thống Nhà thông minh (Smart Home)

![Version](https://img.shields.io/badge/version-1.1.0-blue.svg)
![Course](https://img.shields.io/badge/course-Đồ_án_Đa_ngành_CO3107-orange.svg)
![License](https://img.shields.io/badge/license-MIT-green.svg)

**Mi-chan** là hệ thống nhà thông minh tích hợp trợ lý ảo điều khiển bằng giọng nói tiếng Việt và gợi ý tự động hóa theo thói quen, được xây dựng cho môn Đồ án Đa ngành (Trường Đại học Bách Khoa — ĐHQG TP.HCM). Hệ thống kết hợp đầy đủ 4 phân hệ độc lập: **Phần cứng & IoT Gateway**, **Backend Orchestrator**, **Core AI (NLP & Recommender)** và **Web Dashboard**.

---

## Tính năng chính

- **Giám sát môi trường thời gian thực:** Thu thập dữ liệu nhiệt độ, độ ẩm (`dht-01`), ánh sáng (`ldr-01`) và trạng thái cửa (`reed-01`), hiển thị biểu đồ lịch sử (`GET /api/v1/sensor-history/chart`) và bảng log cảm biến phân trang cursor.
- **Điều khiển thiết bị có xác nhận phần cứng:** Điều khiển Quạt PWM (`fan-01`), Chốt cửa Servo SG90 (`servo-01`) và Đèn LED RGB (`led-01`); trạng thái chỉ cập nhật khi có bằng chứng thực thi gốc (`MICROBIT_ACK`) từ mạch/mô phỏng.
- **Trợ lý ảo giọng nói tiếng Việt:** Thu âm qua Web Speech API, phân loại 8 ý định tiếng Việt bằng mô hình NLP (Underthesea + TF-IDF + Logistic Regression / Calibrated Linear SVM) kèm phản hồi giọng nói (Text-to-Speech) và cơ chế fallback khi AI ngoại tuyến.
- **Tự động hóa, gợi ý thói quen & an ninh:** Hỗ trợ chế độ `Suggest` / `Auto` theo ngưỡng nhiệt độ, cơ chế khóa ghi đè thủ công (`Manual Override`), gợi ý lịch/kịch bản từ lịch sử lệnh (`POST /recommend`), cảnh báo mở cửa khi bật chế độ Vắng nhà (`Away Mode`) và phân xử ưu tiên LED/còi báo động (`LedArbiter`).
- **Bền vững biên & chế độ mô phỏng HIL:** Gateway lưu sổ cái SQLite WAL (`ledger.db`), đệm dữ liệu cảm biến khi mất mạng để phát lại (`is_replay: true`), đồng thời tích hợp sẵn bộ giả lập mạch `VirtualYoloBit` (`--simulate`) để chạy đủ 4 phân hệ không cần cắm mạch vật lý.

---

## Kiến trúc hệ thống (4 lớp)

```text
Web Browser (React + Vite)
   │  HTTP REST (20 APIs /api/v1/*) & WebSocket (/api/v1/events)
   ▼
Backend Orchestrator (FastAPI, Python 3.14, SQLite / PostgreSQL)
   ├── HTTP POST /nlp & /recommend ──► Core-AI Service (FastAPI, Python 3.12)
   └── WebSocket (michan.gateway.v3) ──► IoT Gateway (Python, SQLite WAL)
                                              │  Serial UART (JSON + CRC-8-CCITT)
                                              ▼
                                         Yolo:Bit + Yolo:Home Kit (hoặc VirtualYoloBit)
```

---

## Cấu trúc thư mục

```text
michan/
├── docs/                 # Tài liệu đặc tả, bàn giao tích hợp (FE/HW/AI) và bằng chứng kiểm thử
├── latex/                # Mã nguồn LaTeX biên dịch quyển báo cáo cuối kỳ
├── scripts/              # Script tự động cài đặt (setup.py), chạy local (run_local.py) và xuất code
├── src/
│   ├── backend/          # FastAPI API Server, Rule Engine, Auth/RBAC, WebSocket v3 & Alembic migrations
│   ├── core-ai/          # Dịch vụ AI độc lập (NLP Intent Classifier + Automation Recommender)
│   ├── frontend/         # React + Vite + Tailwind + Recharts Web Dashboard & Web Speech API
│   └── hardware/         # Firmware MicroPython cho Yolo:Bit, Python Gateway v3 & bộ giả lập HIL
├── CONTRIBUTING.md       # Quy ước nhánh, commit message và quy trình Pull Request
├── LICENSE               # Giấy phép sử dụng (MIT)
└── README.md             # Tài liệu tổng quan dự án
```

---

## Cài đặt & Khởi chạy nhanh (Local)

Dự án yêu cầu **3 môi trường Python tách biệt** (do ràng buộc phiên bản Python và `websockets`) cùng **Node.js 22.x**, toàn bộ đã được tự động hóa bằng `uv` và `npm`.

👉 **Xem hướng dẫn cài đặt môi trường, cấu hình `.env.local` và chạy đồng thời cả 4 phân hệ tại: [`scripts/README.md`](scripts/README.md).**

Lệnh chạy nhanh sau khi đã cài đặt `uv` và Node.js:

```powershell
uv run scripts/setup.py
uv run scripts/run_local.py
```

---

## Tài liệu kỹ thuật liên quan

- Quy trình làm việc nhóm & commit: [`CONTRIBUTING.md`](CONTRIBUTING.md)
- Tổng quan Backend & hợp đồng HTTP 1.1.0: [`docs/BACKEND_OVERVIEW.md`](docs/BACKEND_OVERVIEW.md), [`src/backend/contracts/frontend-api-guide.md`](src/backend/contracts/frontend-api-guide.md)
- Tích hợp Backend ↔ Core-AI: [`docs/BACKEND_AI_INTEGRATION.md`](docs/BACKEND_AI_INTEGRATION.md), [`src/core-ai/michan-ai/README.md`](src/core-ai/michan-ai/README.md)
- Kiến trúc & Tích hợp Phần cứng / Gateway v3: [`docs/HARDWARE_ARCHITECTURE_SPEC.md`](docs/HARDWARE_ARCHITECTURE_SPEC.md), [`docs/BACKEND_HW_INTEGRATION.md`](docs/BACKEND_HW_INTEGRATION.md)

---

## Nhóm phát triển (Lớp L01 — HK261)

- **GVHD:** ThS. Mai Xuân Toàn
- **Thành viên:**
  - Hồ Quang Minh (`2412047`)
  - Võ Hoài Nam (`2412204`)
  - Trịnh Xuân Minh (`2412130`)
  - Nguyễn Trần Trung Kiên (`2411759`)
  - Phạm Phùng Đăng Khoa (`2433156`)

## Giấy phép

Dự án được phát hành theo giấy phép **MIT** — xem chi tiết tại file [`LICENSE`](LICENSE).
