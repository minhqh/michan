# Core AI

Thư mục này chứa dịch vụ AI độc lập của Mi-chan tại [`michan-ai/`](michan-ai/). AI service cung cấp hai năng lực qua FastAPI:

- **NLP Intent Classifier** – nhận văn bản tiếng Việt và trả về intent cùng confidence.
- **Automation Recommender** – phân tích lịch sử command để sinh đề xuất tự động hóa theo thời gian/tần suất/liên kết hành động.

AI service không kết nối trực tiếp tới Gateway hoặc phần cứng và không tự thực thi lệnh. Backend gọi AI qua HTTP, sau đó áp dụng chính sách nghiệp vụ, xác nhận và thực thi nếu phù hợp.

## Tài liệu chính

- [AI Service README](michan-ai/README.md) – cấu trúc, môi trường Python, cấu hình, API endpoints, training và testing.
- [NLP Classifier README](michan-ai/src/classifier/README.md) – pipeline tiền xử lý, huấn luyện và đánh giá model.
- [Recommender README](michan-ai/src/recommender/README.md) – pipeline phân tích và vòng đời đề xuất.
- [AI ↔ Backend Integration](michan-ai/docs/AI_BACKEND_INTEGRATION.md) – HTTP contract và cách Backend sử dụng kết quả AI.

Xem hướng dẫn chạy tích hợp trong [SETUP.md ở repository root](../../SETUP.md).
