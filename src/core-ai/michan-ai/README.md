# Mi-chan AI Service

`michan-ai` là dịch vụ AI độc lập cung cấp REST API cho hệ thống nhà thông minh Mi-chan. Service nhận request từ Backend, xử lý trong bộ nhớ và trả kết quả; nó không kết nối trực tiếp tới Gateway hoặc phần cứng, cũng không tự thực thi lệnh thiết bị.

Tài liệu này hướng dẫn cài đặt và sử dụng chung. Chi tiết từng phân hệ:

- [NLP Intent Classifier](src/classifier/README.md)
- [Automation Recommender](src/recommender/README.md)

## 1. Tổng quan hệ thống (Overview)

Service cung cấp hai năng lực qua FastAPI:

1. **NLP Intent Classifier:** chuẩn hóa và phân loại câu tiếng Việt thành một trong tám intent: `TURN_ON_FAN`, `TURN_OFF_FAN`, `TURN_ON_LIGHT`, `TURN_OFF_LIGHT`, `OPEN_DOOR`, `CLOSE_DOOR`, `GET_ENV_STATUS`, `UNKNOWN`. Response gồm `intent` và `confidence`.
2. **Automation Recommender:** phân tích lịch sử `command_history` để đề xuất quy tắc theo giờ (`TIME_AUTOMATION`) và kịch bản phối hợp thiết bị (`ACTION_SCENARIO`).

Các request không làm thay đổi lịch sử hay trạng thái thiết bị trong service. NLP model được nạp và cache trong RAM; cache model này không phải trạng thái hội thoại hoặc dữ liệu người dùng. Backend chịu trách nhiệm quyết định có chấp nhận kết quả, yêu cầu xác nhận và thực hiện lệnh hay không.

## 2. Cấu trúc dự án (Project Structure)

```text
michan-ai/
├── .env                              # Cấu hình local; không commit secrets
├── .gitignore
├── config.py
├── data/
│   ├── commands.csv
│   ├── intents.csv                   # Dataset train/evaluate NLP
│   ├── intents(800).csv
│   ├── recommender_samples/
│   │   └── command_history.csv
│   └── recommender/
│       ├── dataset_01_stable.csv
│       ├── dataset_02_noisy.csv
│       ├── dataset_03_variable.csv
│       ├── dataset_04_association.csv
│       ├── dataset_05_frequency.csv
│       ├── dataset_06_random.csv
│       └── expectations.json
├── docs/
│   └── AI_BACKEND_INTEGRATION.md
├── models/
│   ├── logistic_regression.joblib
│   └── svm.joblib
├── reports/
│   ├── confusion_matrix_logistic_regression.png
│   ├── confusion_matrix_svm.png
│   └── model_comparison.png
├── scripts/
│   └── generate_recommender_data.py
├── src/
│   ├── __init__.py
│   ├── api/
│   │   ├── __init__.py
│   │   └── main.py
│   ├── classifier/
│   │   ├── __init__.py
│   │   ├── train.py
│   │   ├── predict.py
│   │   ├── evaluate.py
│   │   └── README.md
│   ├── integration/
│   │   ├── __init__.py
│   │   ├── contract.py
│   │   └── backend_adapter.py
│   ├── preprocessing/
│   │   ├── __init__.py
│   │   └── text_processor.py
│   └── recommender/
│       ├── __init__.py
│       ├── data_processor.py
│       ├── frequency_analyzer.py
│       ├── time_pattern_analyzer.py
│       ├── association_analyzer.py
│       ├── recommendation_engine.py
│       ├── result_formatter.py
│       └── README.md
└── tests/
    ├── test_api.py
    ├── test_api_recommend.py
    ├── test_classifier.py
    ├── test_recommender_units.py
    ├── test_recommender_analyzers.py
    ├── test_recommender_datasets.py
    ├── test_recommender_e2e.py
    ├── test_recommendation_engine.py
    └── test_result_formatter.py
```

`models/` chứa artifact đã huấn luyện; `reports/` chứa biểu đồ do lệnh đánh giá tạo ra. Các file trong `data/recommender/` dùng cho kiểm thử dữ liệu mô phỏng. Thư mục `.venv/`, cache và các file sinh khi chạy không được liệt kê trong cây.

## 3. Yêu cầu & Cài đặt môi trường (Installation)

- Khuyến nghị Python **3.12**; các module sử dụng cú pháp Python 3.10 trở lên.
- Snapshot repository hiện tại không chứa `requirements.txt` hoặc lockfile riêng cho AI service. Cài dependencies trong virtual environment riêng như hướng dẫn dưới đây; các package chính được suy ra từ imports của service, training và tests.
- Recommender dùng `ZoneInfo("Asia/Ho_Chi_Minh")`. Trên Windows, nếu môi trường thiếu cơ sở dữ liệu múi giờ, cài thêm `tzdata` vào virtual environment.

Tạo môi trường và cài dependencies từ thư mục gốc `michan-ai`:

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install fastapi uvicorn pydantic numpy pandas scikit-learn joblib underthesea matplotlib python-dotenv pytest httpx tzdata
```

**macOS / Linux**

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install fastapi uvicorn pydantic numpy pandas scikit-learn joblib underthesea matplotlib python-dotenv pytest httpx
```

API khởi động sẽ warm-up NLP model. Repository snapshot có hai artifact `models/logistic_regression.joblib` và `models/svm.joblib`; nếu artifact bị thiếu hoặc cần huấn luyện lại, xem lệnh ở phần 7.

## 4. Cấu hình biến môi trường (Configuration)

`config.py` gọi `load_dotenv()` nếu `python-dotenv` được cài, sau đó đọc các biến sau từ môi trường:

| Biến | Mặc định | Ý nghĩa |
| --- | --- | --- |
| `MODEL_NAME` | `logistic_regression` | Chọn model NLP: `logistic_regression` hoặc `svm`. Giá trị được chuẩn hóa thành chữ thường. |
| `CONFIDENCE_THRESHOLD` | `0.6` | Ngưỡng được dùng khi gọi `predict_intent(..., apply_threshold=True)` và trong đánh giá. API `/nlp` hiện không bật `apply_threshold`; Backend không nên giả định điểm dưới ngưỡng tự đổi intent thành `UNKNOWN`. |
| `API_HOST` | `127.0.0.1` | Host dùng khi khởi chạy bằng `python -m src.api.main`. |
| `API_PORT` | `9000` | Port dùng khi khởi chạy bằng `python -m src.api.main`. |
| `AI_CREDENTIAL` | chuỗi rỗng | Khi khác rỗng, `POST /nlp` và `POST /recommend` yêu cầu `Authorization: Bearer <AI_CREDENTIAL>`. Khi rỗng, kiểm tra xác thực được bỏ qua (chế độ local/dev). |

Không ghi credential thật vào source control hoặc log. `DATA_PATH` và `MODEL_DIR` trong `config.py` là đường dẫn được xác định từ project root, không phải biến môi trường.

## 5. Khởi chạy API Service (Running the Server)

Sau khi cài dependencies và có model artifacts, chạy từ thư mục gốc:

```powershell
python -m src.api.main
```

Lệnh này dùng `API_HOST`/`API_PORT` (mặc định `127.0.0.1:9000`). Có thể chạy Uvicorn trực tiếp, nhưng cần truyền host/port rõ ràng nếu muốn dùng cùng địa chỉ:

```powershell
uvicorn src.api.main:app --host 127.0.0.1 --port 9000
```

Khi server đang chạy:

- Swagger UI: `http://127.0.0.1:9000/docs`
- ReDoc: `http://127.0.0.1:9000/redoc`
- Health check: `http://127.0.0.1:9000/health`

## 6. Đặc tả API Endpoints (API Reference)

Các endpoint `POST` dùng Bearer authentication khi `AI_CREDENTIAL` được cấu hình. `GET /health` không gắn dependency xác thực này.

### `GET /health`

Kiểm tra NLP model đã được nạp trong RAM chưa.

```json
{
  "status": "ok",
  "model": "logistic_regression"
}
```

- `200`: model đã được nạp.
- `503`: NLP model chưa sẵn sàng.

### `POST /nlp`

Request có một trường `text` với độ dài 1–4096 ký tự:

```json
{
  "text": "Bật quạt giúp tôi"
}
```

Response gồm đúng hai trường:

```json
{
  "intent": "TURN_ON_FAN",
  "confidence": 0.97
}
```

`intent` thuộc tập `TURN_ON_FAN`, `TURN_OFF_FAN`, `TURN_ON_LIGHT`, `TURN_OFF_LIGHT`, `OPEN_DOOR`, `CLOSE_DOOR`, `GET_ENV_STATUS`, `UNKNOWN`. Response chỉ minh họa cấu trúc; intent và confidence thực tế phụ thuộc model và dữ liệu.

### `POST /recommend`

Request nhận `command_history`; mỗi item yêu cầu `device_id`, `intent`, `timestamp`. `timestamp` phải là ISO-8601 có timezone, ví dụ:

```json
{
  "command_history": [
    {
      "command_id": "cmd-001",
      "device_id": "door-01",
      "intent": "OPEN_DOOR",
      "timestamp": "2026-11-10T07:15:00+07:00",
      "status": "SUCCEEDED",
      "source": "VOICE"
    }
  ],
  "observation_days": 14,
  "max_recommendations": 10
}
```

`command_history` mặc định là danh sách rỗng; `observation_days` tùy chọn trong khoảng 1–365; `max_recommendations` mặc định là 10 và trong khoảng 1–50. `status` mặc định là `SUCCEEDED`, `source` mặc định là `VOICE`, `command_id` có thể bỏ qua.

Response có các trạng thái lifecycle chính `COLD_START`, `INSUFFICIENT_DATA`, `NO_PATTERNS`, `READY`. Contract cũng chấp nhận `EMPTY`. Mỗi recommendation có `rank`, `type`, `actions`, `score`, `reason`, cùng `requires_confirmation`. Ví dụ minh họa:

```json
{
  "status": "READY",
  "status_reason": null,
  "recommendations": [
    {
      "rank": 1,
      "recommendation_id": "time:door-01:OPEN_DOOR:7:ALL_DAYS",
      "type": "TIME_AUTOMATION",
      "device_id": "door-01",
      "intent": "OPEN_DOOR",
      "actions": [
        {
          "device_id": "door-01",
          "intent": "OPEN_DOOR",
          "action_key": "door-01:OPEN_DOOR"
        }
      ],
      "score": 0.985,
      "score_metric": "pattern_score",
      "reason": "Bạn thường mở cửa (door-01) hằng ngày vào khoảng 07:15 (10/10 ngày, độ ổn định 100%).",
      "schedule": {
        "hour": 7,
        "suggested_minute": 15,
        "suggested_time": "07:15",
        "day_scope": "ALL_DAYS"
      },
      "signal_sources": ["TIME_PATTERN", "FREQUENCY"],
      "support_count": 10,
      "requires_confirmation": true
    }
  ],
  "total": 1,
  "has_recommendations": true,
  "schema_scope": "INTERNAL_FORMATTER_V1",
  "metadata": {
    "valid_command_count": 10,
    "active_days": 10,
    "max_recommendations": 10
  }
}
```

Response trên chỉ minh họa schema và một trường hợp cửa; nội dung, score và lịch thực tế phụ thuộc lịch sử đầu vào.

### Mã lỗi HTTP

| Mã | Khi nào |
| --- | --- |
| `200` | Request hợp lệ và endpoint trả kết quả. |
| `401` | Thiếu hoặc sai Bearer credential khi `AI_CREDENTIAL` đang được cấu hình. |
| `422` | Request không đạt schema/constraint; `/nlp` nhận text rỗng sau trim; hoặc dữ liệu Recommender không hợp lệ, gồm timestamp thiếu timezone. |
| `500` | Lỗi inference nội bộ không thuộc nhóm validation đã xử lý. |
| `503` | `/health` không tìm thấy NLP model đã nạp. |

## 7. Huấn luyện NLP & Kiểm thử toàn hệ thống (Training & Testing)

Lệnh từ thư mục gốc:

```powershell
python -m src.classifier.train
python -m src.classifier.evaluate
```

`train` đọc `data/intents.csv`, huấn luyện Logistic Regression và calibrated Linear SVM, sau đó lưu cả hai artifact vào `models/`. Chạy lệnh này sẽ ghi đè các artifact cùng tên. `evaluate` dùng các model đã lưu và tạo confusion matrix/model comparison trong `reports/`.

Toàn bộ test suite:

```powershell
python -m pytest -v
```

Tại thời điểm viết tài liệu, `pytest --collect-only` thu được **98 test case**:

| Nhóm | Số case | Lệnh |
| --- | ---: | --- |
| Classifier | 31 | `python -m pytest -v tests/test_classifier.py` |
| NLP API | 5 | `python -m pytest -v tests/test_api.py` |
| Recommender (6 file) | 57 | `python -m pytest -v tests/test_recommender_units.py tests/test_recommender_analyzers.py tests/test_recommender_datasets.py tests/test_recommender_e2e.py tests/test_recommendation_engine.py tests/test_result_formatter.py` |
| Recommender API | 5 | `python -m pytest -v tests/test_api_recommend.py` |

Khi chạy test Recommender, bộ dữ liệu mô phỏng sẽ được tạo nếu thiếu `data/recommender/expectations.json`. Test benchmark đo pipeline E2E và kiểm tra xử lý lịch sử 1.500 dòng; thời gian thực tế phụ thuộc môi trường.

## 8. Ranh giới an toàn khi tích hợp Backend (Safety & Integration Notes)

1. **AI chỉ phân loại/đề xuất.** Không endpoint nào gửi lệnh trực tiếp đến Gateway hoặc phần cứng. Backend quyết định hành động tiếp theo.
2. **Luôn chờ xác nhận người dùng với cửa.** Các đề xuất có `device_id` bắt đầu bằng `door` hoặc intent chứa `DOOR` được đánh dấu `requires_confirmation: true`. Backend cần kiểm tra cờ này trước khi thực thi đề xuất.
3. **Ghi nguồn để chống feedback loop.** Nếu Backend thực thi một đề xuất sau khi được người dùng chấp thuận, ghi `source = "RECOMMENDER"` vào lịch sử; Recommender mặc định loại nguồn này ở các lần phân tích sau.

Với `/nlp`, `confidence` là thông tin để Backend áp dụng chính sách chấp nhận phù hợp; API hiện không tự đổi dự đoán thành `UNKNOWN` theo `CONFIDENCE_THRESHOLD` vì không bật `apply_threshold`.
