# Mi-chan – Smart Home Assistant

**Mi-chan** là đồ án hệ thống nhà thông minh có trợ lý giọng nói tiếng Việt. Dự án kết hợp Web Dashboard, Backend API, dịch vụ AI và nền tảng IoT Gateway/firmware để giám sát môi trường, điều khiển thiết bị, quản lý cảnh báo và hỗ trợ tự động hóa.

> Đây là repository dạng **monorepo**: mã nguồn của các phân hệ và tài liệu tích hợp được quản lý chung. Mỗi phân hệ có môi trường chạy và hướng dẫn riêng.

## Sản phẩm làm gì?

- **Giám sát môi trường:** thu thập dữ liệu nhiệt độ, độ ẩm, ánh sáng và trạng thái cửa; hiển thị dữ liệu hiện tại, lịch sử và biểu đồ trên Web Dashboard.
- **Điều khiển thiết bị:** gửi lệnh tới quạt, servo/cửa và hệ thống LED; theo dõi kết quả dựa trên trạng thái xác nhận/bằng chứng thực thi.
- **Trợ lý giọng nói:** nhận diện câu lệnh tiếng Việt trên trình duyệt, chuyển nội dung tới Backend để xử lý và phản hồi bằng giọng nói khi trình duyệt hỗ trợ.
- **Cảnh báo và tự động hóa:** quản lý sự kiện an ninh, lỗi cảm biến, mất kết nối Gateway và các đề xuất điều khiển.
- **AI hỗ trợ:** phân loại intent cho câu lệnh tiếng Việt và phân tích lịch sử điều khiển để tạo đề xuất tự động hóa. Dịch vụ AI chỉ trả kết quả/đề xuất; Backend mới là thành phần quyết định thực thi.

Các tính năng được triển khai ở nhiều mức khác nhau giữa Mock API, API thật, mô phỏng và phần cứng. Xem [OVERVIEW.md](OVERVIEW.md) và [Frontend integration status](src/frontend/INTEGRATION-STATUS.md) trước khi bật một nhóm API thật hoặc triển khai.

## Kiến trúc ở mức cao

```mermaid
flowchart LR
    U[Người dùng] --> FE[React Web Dashboard]
    FE <-->|HTTP API / WebSocket events| BE[FastAPI Backend]
    BE <-->|WebSocket Gateway v3| GW[Python IoT Gateway]
    GW <-->|Serial UART / JSON + CRC| MCU[Yolo:Bit Firmware]
    MCU <--> DEV[Cảm biến và cơ cấu chấp hành]
    BE <-->|HTTP: NLP / Recommender| AI[FastAPI AI Service]
    BE <--> DB[(SQLite hoặc PostgreSQL)]
    GW <--> LEDGER[(SQLite Gateway Ledger)]
```

## Bắt đầu nhanh

Muốn chạy riêng giao diện để khám phá sản phẩm, bắt đầu bằng Frontend ở chế độ Mock API:

```bash
cd src/frontend
npm ci
npm run dev
```

Mở URL Vite in ra trong Terminal (mặc định `http://localhost:5173`). Cách chạy toàn bộ các dịch vụ, cấu hình môi trường, database, AI và Gateway được trình bày trong **[SETUP.md](SETUP.md)**.

## Các phân hệ

| Phân hệ | Vai trò | Tài liệu bắt đầu |
|---|---|---|
| Frontend | React Dashboard, trang quản lý, biểu đồ, Voice UI và API client | [Frontend README](src/frontend/README.md) · [Trạng thái tích hợp](src/frontend/INTEGRATION-STATUS.md) |
| Backend | FastAPI, xác thực/phân quyền, dữ liệu cảm biến, command lifecycle, settings, alerts và realtime | [Backend README](src/backend/README.md) · [Backend overview](docs/BACKEND_OVERVIEW.md) |
| Core AI | NLP Intent Classifier và Automation Recommender | [Core AI README](src/core-ai/README.md) · [AI Service README](src/core-ai/michan-ai/README.md) |
| Hardware & Gateway | Yolo:Bit firmware, Serial protocol, Python Gateway, SQLite ledger và simulator | [Hardware README](src/hardware/README.md) |

## Công nghệ chính

- **Frontend:** React 19, Vite 8, Tailwind CSS 4, Recharts 3, Web Speech API.
- **Backend:** Python 3.14, FastAPI, Pydantic, SQLAlchemy, Alembic, SQLite/PostgreSQL, HTTP và WebSocket.
- **Core AI:** Python, FastAPI, Underthesea, TF-IDF, Logistic Regression, calibrated Linear SVM, Pandas/NumPy và pipeline Recommender.
- **Hardware/Gateway:** MicroPython trên Yolo:Bit, Python 3.10+, Serial UART, WebSocket, SQLite WAL.

Phiên bản và dependency cụ thể nằm trong manifest/lockfile của từng phân hệ. Không dùng một virtual environment Python chung cho toàn repository vì yêu cầu phiên bản và dependency giữa Backend, AI và Hardware khác nhau.

## Tài liệu

- **[OVERVIEW.md](OVERVIEW.md):** kiến trúc toàn hệ thống, luồng dữ liệu, phạm vi từng phân hệ và bản đồ repository.
- **[SETUP.md](SETUP.md):** hướng dẫn cài đặt, cấu hình và chạy từng dịch vụ.
- **[docs/README.md](docs/README.md):** mục lục tài liệu kiến trúc, tích hợp và bàn giao.
- **[CONTRIBUTING.md](CONTRIBUTING.md):** quy trình branch, commit và Pull Request.
- **[Báo cáo đồ án](latex/main.pdf):** bản PDF báo cáo được lưu trong repository; mã nguồn LaTeX ở [`latex/`](latex/).

## Nhóm thực hiện

| Thành viên | Phân công chính |
|---|---|
| Hồ Quang Minh | Nhóm trưởng, QA, quản lý tiến độ và báo cáo |
| Võ Hoài Nam | AI Engineer – NLP Intent và Recommender |
| Trịnh Xuân Minh | Backend, cơ sở dữ liệu và hợp đồng API |
| Nguyễn Trần Trung Kiên | Phần cứng, firmware và IoT Gateway |
| Phạm Phùng Đăng Khoa | Frontend – UI/UX Web Dashboard |

## License

Mã nguồn repository được phát hành theo **MIT License**. Xem [LICENSE](LICENSE). Các thư viện, model hoặc tài nguyên bên thứ ba vẫn tuân theo giấy phép riêng của chúng.
