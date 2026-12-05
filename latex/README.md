# Latex

``` tree
latex/
├── main.tex                         # Giữ nguyên gốc, thêm \input{frontmatter/doc_history} & bibliography
├── preamble.tex                     # Gói tiếng Việt, listings, booktabs, longtable, fancyhdr, hyperref
├── cover.tex                        # Sửa ngay bảng phân công thành viên (xóa chữ placeholder!)
├── frontmatter/
│   ├── doc_history.tex              # Bảng Lịch sử tài liệu (Date, Ver, Changes, Author) - ăn điểm quátrình
│   └── glossary.tex                 # Danh mục từ viết tắt (CRC, HAL, WAL, NLP, TTS, JWT, RBAC...)
├── chapters/
│   ├── 01_GioiThieu.tex             # Chương 1: Giới thiệu, Yêu cầu, Use-case & Phân công (30% nội dung)
│   ├── 02_CongNghe.tex              # Chương 2: Thiết bị & So sánh lựa chọn công nghệ (20% nội dung)
│   ├── 03_ThietKe.tex               # Chương 3: Kiến trúc, Biểu đồ UML, CSDL & Mockup (20% nội dung)
│   ├── 04_ChiTiet.tex               # Chương 4: Wrapper gọi 4 file con trong sections/ (20% nội dung)
│   ├── 05_KetQua.tex                # Chương 5: Kiểm thử 3 lớp, Thực nghiệm AI & Sản phẩm hoàn thiện
│   └── 06_MoRong.tex                # Chương 6: Kết luận, Tự đánh giá 5 thành viên & Hướng phát triển
├── sections/                        # Chia file Chương 4 cho từng kỹ sư phụ trách (tránh git conflict)
│   ├── 04_1_hardware_gateway.tex    # Module 1, 2 (edge), 3: Yolo:Bit HAL + Gateway v3 + SQLite WAL
│   ├── 04_2_backend_core.tex        # Module 2 (rule), 4: FastAPI Orchestrator, Evidence, Override, Alerts
│   ├── 04_3_core_ai_nlp.tex         # Tính năng đặc trưng AI: Underthesea + TF-IDF + LR/SVM
│   └── 04_4_frontend_dashboard.tex  # Module 4, 5: React 19 Dashboard, Web Speech API + TTS, Charts
├── tables/
│   ├── tbl_work_distribution.tex    # Bảng phân công 5 thành viên (có tỷ lệ % & sản phẩm bàn giao)
│   ├── tbl_tech_comparison.tex      # Bảng so sánh công nghệ (WS v3 vs MQTT, FastAPI vs Express, LR/SVM DL)
│   ├── tbl_usecase_specs.tex        # Bộ bảng Use-case Detail chuẩn mẫu Report_1 / Report_2
│   └── tbl_module_mapping.tex       # Ma trận đối chiếu 5 Module Demo + Tính năng AI với mã nguồn
├── figures/
│   ├── bk_logo.png                  # Logo BK TP.HCM cho bìa và header (theo mẫu Report_1, Report_2)
│   ├── uml/                         # Use-case, Activity (theo từng Use-case), Deployment, Class/Module
│   ├── db/                          # ERD & Relation Schema (Backend DB + Edge SQLite ledger.db)
│   ├── hw/                          # Ảnh mạch Yolo:Bit + Yolo:Home Kit thật, sơ đồ đấu nối chân
│   ├── ui/                          # Mockup (Ch.3) và Ảnh chụp Web Dashboard chạy thật (Ch.5)
│   └── ai/                          # Confusion Matrix, bảng so sánh LR vs Linear SVM từ michan-ai/reports/
└── references/
    └── refs.bib                     # Tài liệu tham khảo (Underthesea, scikit-learn, Yolo:Bit, FastAPI...)
```

## Đọc và biên dịch

- Mở [`main.pdf`](main.pdf) để xem bản báo cáo hiện được lưu trong repository.
- `main.tex` là file gốc để biên dịch; các chương được tách trong `chapters/` và hình đặt trong `figures/`.
- Cài LaTeX distribution có hỗ trợ XeLaTeX và các package được khai báo trong `preamble.tex` nếu muốn biên dịch lại. Chạy lệnh từ thư mục `latex/` và kiểm tra log nếu thiếu package/font.

Bản PDF được commit là hiện vật báo cáo; thay đổi mã nguồn LaTeX không tự cập nhật file PDF cho tới khi biên dịch và thay thế bản PDF.