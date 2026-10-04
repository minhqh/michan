# Trợ lý ảo Mi-chan - Hệ thống Nhà thông minh (Smart Home)

![Version](https://img.shields.io/badge/version-1.0.0-blue.svg)
![Status](https://img.shields.io/badge/status-Active-success.svg)
![Course](https://img.shields.io/badge/course-Đồ_án_Đa_ngành-orange.svg)

**Mi-chan** là dự án hệ thống nhà thông minh tích hợp trợ lý ảo điều khiển bằng giọng nói tiếng Việt. Dự án kết hợp toàn diện giữa nền tảng Phần cứng (IoT/Edge), Trạm trung chuyển (Gateway), Đám mây (Cloud/Backend), Giao diện người dùng (Web Frontend) và Trí tuệ nhân tạo (Xử lý ngôn ngữ tự nhiên - NLP).

---

## Tính năng nổi bật

- **Điều khiển bằng giọng nói tiếng Việt:** Tích hợp Web Speech API và mô hình AI (NLP) nhận diện ý định (Intent Classification) với độ chính xác >90%.
- **Tự động hóa (Rule Engine):** Tự động điều khiển thiết bị dựa trên điều kiện môi trường (VD: Nhiệt độ > 32°C tự động gợi ý/bật quạt).
- **Hệ thống an ninh cơ bản:** Cảnh báo chống trộm theo thời gian thực khi phát hiện mở cửa trái phép.
- **Giám sát thời gian thực:** Web Dashboard hiển thị trạng thái thiết bị và biểu đồ cảm biến (Nhiệt độ, Độ ẩm, Ánh sáng).
- **Cơ chế xử lý ngoại lệ (Edge Cases):** Hỗ trợ chế độ Offline Mode (Mất kết nối Internet vẫn chạy theo rule phần cứng), chống spam request, và bỏ qua dữ liệu nhiễu từ cảm biến.

---

## Kiến trúc hệ thống

Hệ thống được chia làm 4 lớp chính:

1. **Lớp Thiết bị (Edge/Hardware Layer):** Mạch Microbit V2, Cảm biến (DHT11, Cửa từ, LDR), Cơ cấu chấp hành (Quạt, RC Servo, Đèn LED).
2. **Lớp Trạm trung chuyển (IoT Gateway):** Script Python giao tiếp Serial với Microbit và đóng vai trò MQTT Client giao tiếp với Cloud.
3. **Lớp Đám mây (Cloud/Server Layer):** Sử dụng Adafruit IO làm MQTT Broker. Backend xử lý logic nghiệp vụ và lưu trữ dữ liệu (MySQL/MongoDB).
4. **Lớp Giao diện (Application Layer):** Web Dashboard tương tác trực tiếp với người dùng và thu âm lệnh giọng nói.

---

## Cấu trúc thư mục

```text
michan/
├── docs/                 # Chứa tài liệu đặc tả (SRS), Use-Case, Sequence Diagram, Kịch bản test.
├── latex/                # Chứa mã nguồn LaTeX dùng để biên dịch quyển báo cáo cuối kỳ.
├── scripts/
├── src/
|   ├── backend/          # Chứa source code API Server, giao tiếp DB và xử lý MQTT (Node.js/Python).
|   ├── frontend/         # Chứa source code Web Dashboard, tích hợp Web Speech API & Chart.
|   ├── core-ai/          # Chứa Dataset, mã nguồn tiền xử lý NLP, Model training và AI API.
|   └── hardware/         # Chứa code Makecode/Python cho Microbit và Python Gateway script.
├── .gitignore            # Cấu hình bỏ qua các file không cần thiết khi push lên Git.
├── CONTRIBUTE.md         # Hướng dẫn quy trình làm việc nhóm, commit code và review chéo.
└── README.md             # Tài liệu tổng quan dự án (File này).
```

## Công nghệ sử dụng (Tech Stack)

- IoT & Hardware: Microbit V2, Python/Makecode, MQTT (Adafruit IO), Giao thức UART.

- Backend: Node.js (Express) / Python (FastAPI), MySQL / MongoDB.

- Frontend: HTML/CSS/JS (Hoặc ReactJS/VueJS), Chart.js/Echarts, Web Speech API, Text-to-Speech.

- AI / NLP: Python, Underthesea (Tách từ), TF-IDF, Logistic Regression / SVM / FFNN.

## Hướng dẫn đóng góp (Contributing)

Dự án này áp dụng mô hình Agile/Cross-functional. Các thành viên trong nhóm bắt buộc phải làm việc chéo (pair-programming) để hiểu rõ luồng hệ thống.
Vui lòng đọc kỹ file CONTRIBUTE.md để biết thêm về:

Chuẩn đặt tên biến, tên API.

Quy định viết commit message.

Quy trình tạo Pull Request (PR) và Code Review.

## Nhóm phát triển

- [Tên thành viên 1] - BA, QA & Scrum Master

- [Tên thành viên 2] - Kỹ sư Phần cứng & Edge

- [Tên thành viên 3] - Kỹ sư Backend & IoT Gateway

- [Tên thành viên 4] - Kỹ sư Frontend (UI/UX)

- [Tên thành viên 5] - Kỹ sư Trí tuệ Nhân tạo (AI/NLP)