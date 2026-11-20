# Recommender System

## 1. Tổng quan & Phạm vi hoạt động

Recommender là phân hệ trong `michan-ai` dùng lịch sử lệnh điều khiển (`command_history`) để tìm các hành vi lặp lại và tạo gợi ý tự động hóa nhà thông minh. Kết quả hiện gồm hai loại:

- `TIME_AUTOMATION`: gợi ý hành động thiết bị theo giờ và phạm vi ngày.
- `ACTION_SCENARIO`: gợi ý nhóm hành động thường xuất hiện cùng nhau.

Pipeline không lưu lịch sử học riêng và không tự cập nhật mô hình giữa các lần gọi. Mỗi lần chạy xử lý dữ liệu được truyền vào, trả về đề xuất, điểm xếp hạng và giải thích tiếng Việt. Recommender không gửi lệnh điều khiển phần cứng. Đề xuất liên quan đến cửa được gắn `requires_confirmation = True`; đầu ra không có cờ `auto_execute` hoặc `executed`.

Các thành phần và API Recommender được xuất qua [`__init__.py`](./__init__.py). Endpoint HTTP `POST /recommend` được triển khai trong [`src/api/main.py`](../api/main.py), với request/response contract tại [`src/integration/contract.py`](../integration/contract.py).

## Cấu trúc dự án

Các đường dẫn trong cây dưới đây tính từ thư mục gốc `michan-ai`:

```text
michan-ai/
├── requirements.txt
├── data/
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
├── scripts/
│   └── generate_recommender_data.py
├── src/
│   ├── api/
│   │   └── main.py
│   ├── integration/
│   │   └── contract.py
│   └── recommender/
│       ├── __init__.py
│       ├── association_analyzer.py
│       ├── data_processor.py
│       ├── frequency_analyzer.py
│       ├── recommendation_engine.py
│       ├── result_formatter.py
│       ├── time_pattern_analyzer.py
│       └── README.md
└── tests/
    ├── test_recommender_units.py
    ├── test_recommender_analyzers.py
    ├── test_recommender_datasets.py
    ├── test_recommender_e2e.py
    ├── test_recommendation_engine.py
    ├── test_result_formatter.py
    └── test_api_recommend.py
```

| Đường dẫn | Mục đích |
| --- | --- |
| [`data_processor.py`](./data_processor.py) | Làm sạch lịch sử lệnh, chuẩn hóa thời gian và tạo transaction. |
| [`frequency_analyzer.py`](./frequency_analyzer.py) | Tạo thống kê tần suất và đánh giá mức độ đủ dữ liệu. |
| [`time_pattern_analyzer.py`](./time_pattern_analyzer.py) | Phát hiện hành vi lặp theo giờ và phạm vi ngày. |
| [`association_analyzer.py`](./association_analyzer.py) | Khai phá association rules trên các transaction. |
| [`recommendation_engine.py`](./recommendation_engine.py) | Hợp nhất, lọc xung đột và xếp hạng ứng viên. |
| [`result_formatter.py`](./result_formatter.py) | Chuẩn hóa và xác thực kết quả đầu ra. |
| [`../api/main.py`](../api/main.py) | Cung cấp endpoint `/recommend` và điều phối pipeline cho request HTTP. |
| [`../integration/contract.py`](../integration/contract.py) | Định nghĩa Pydantic request/response contract cho `/recommend`. |
| [`../../data/recommender_samples/command_history.csv`](../../data/recommender_samples/command_history.csv) | Lịch sử lệnh mẫu dùng trong kiểm thử analyzer và End-to-End. |
| [`../../data/recommender/`](../../data/recommender/) | Sáu bộ dữ liệu mô phỏng và `expectations.json` để đối chiếu kết quả. |
| [`../../scripts/generate_recommender_data.py`](../../scripts/generate_recommender_data.py) | Tạo bộ dữ liệu mô phỏng và expectations tương ứng. |
| [`../../tests/test_recommender_units.py`](../../tests/test_recommender_units.py), [`../../tests/test_recommender_analyzers.py`](../../tests/test_recommender_analyzers.py) | Kiểm thử xử lý dữ liệu và các analyzer. |
| [`../../tests/test_recommender_datasets.py`](../../tests/test_recommender_datasets.py), [`../../tests/test_recommender_e2e.py`](../../tests/test_recommender_e2e.py) | Kiểm thử bộ dữ liệu mô phỏng và pipeline End-to-End. |
| [`../../tests/test_recommendation_engine.py`](../../tests/test_recommendation_engine.py), [`../../tests/test_result_formatter.py`](../../tests/test_result_formatter.py) | Kiểm thử Engine, lifecycle, conflict handling và formatter. |
| [`../../tests/test_api_recommend.py`](../../tests/test_api_recommend.py) | Kiểm thử contract HTTP và endpoint `/recommend`. |

## 2. Kiến trúc Pipeline 6 bước

```text
command_history (DataFrame, danh sách bản ghi hoặc CSV)
                         |
                         v
1. DataProcessor -- clean DataFrame + transactions + processing report
        |                                      |
        +------------------+-------------------+
        |                  |
        v                  v
2. FrequencyAnalyzer   3. TimePatternAnalyzer       4. AssociationAnalyzer
   FrequencySummary       time patterns                association rules
        |                  |                              ^
        +------------------+------------------------------+
                           |
                           v
                  5. RecommendationEngine
                         EngineResult
                           |
                           v
                    6. ResultFormatter
              FormattedRecommendationResult
```

| Thành phần | Đầu vào → đầu ra | Quy tắc xử lý |
| --- | --- | --- |
| `DataProcessor` (`data_processor.py`) | `DataFrame`, `Sequence[Mapping]` hoặc `None` → clean `DataFrame`, danh sách transaction, report | Yêu cầu các cột `device_id`, `intent`, `timestamp`, `status`; chỉ giữ `SUCCEEDED` và intent trong `VALID_CONTROL_INTENTS` (vì vậy `GET_ENV_STATUS` bị loại). Mặc định loại các nguồn `AUTO`, `AUTOMATION`, `TEMP_RULE`, `RECOMMENDER`, `SYSTEM`, `SYSTEM_RULE`. Chuẩn hóa thời gian về `Asia/Ho_Chi_Minh`; mặc định từ chối timestamp naive. Khử trùng theo cột ID đầu tiên hiện diện trong `cmd_id`, `command_id`, `log_id`, `id`, `request_id`; nếu không có ID thì dùng `(device_id, intent, timestamp, source)`. Gom hành động trong cùng ngày khi khoảng cách không quá 10 phút và tổng thời lượng phiên không quá 15 phút. |
| `FrequencyAnalyzer` (`frequency_analyzer.py`) | Clean `DataFrame` → `FrequencySummary` | Thống kê theo thiết bị, intent và `action_key`, gồm số lần, tỷ lệ chia sẻ và ngày hoạt động; đánh dấu `is_sufficient` theo mặc định ít nhất 10 lệnh và 3 ngày có dữ liệu. `get_frequent_actions()` mặc định yêu cầu ít nhất 3 lần và `active_day_ratio >= 0.4`. |
| `TimePatternAnalyzer` (`time_pattern_analyzer.py`) | Clean `DataFrame` → danh sách `AttrDict` pattern | Nhóm theo thiết bị, intent và giờ; tính số ngày xuất hiện duy nhất chia cho số ngày lịch trong phạm vi quan sát. Xét `ALL_DAYS`, `WEEKDAYS`, `WEEKENDS` riêng biệt và chỉ trả về scope tốt nhất cho mỗi nhóm hành động/giờ. Mặc định yêu cầu consistency `>= 0.6`, ít nhất 3 lần xuất hiện; lịch sử tối thiểu là 3 ngày, riêng mẫu weekday/weekend yêu cầu tối thiểu lần lượt 3/2 ngày lịch tương ứng. |
| `AssociationAnalyzer` (`association_analyzer.py`) | Danh sách transaction → danh sách `AssociationRule` | Dùng Apriori để tính `support`, `confidence`, `lift` trên các hành động đồng xuất hiện trong cùng transaction; đây không phải suy luận thứ tự hay quan hệ nhân quả. Tách `device_id` và intent tại dấu `:` cuối cùng để hỗ trợ ID có dấu `:`. Mặc định loại luật có consequent và antecedent cùng thiết bị. |
| `RecommendationEngine` (`recommendation_engine.py`) | `FrequencySummary` và danh sách time patterns/association rules → `EngineResult` | Tạo ứng viên, loại xung đột, gộp scenario có cùng tập hành động, xếp hạng giảm dần theo điểm rồi `support_count`, và giới hạn số kết quả. Với cùng thiết bị, intent đối nghịch, cùng giờ và scope giao nhau, loại điểm thấp hơn; nếu chênh lệch nhỏ hơn `conflict_score_margin`, loại cả hai. |
| `ResultFormatter` (`result_formatter.py`) | `EngineResult`, danh sách đề xuất hoặc `None` → `FormattedRecommendationResult` | Chuẩn hóa schema `INTERNAL_FORMATTER_V1`, xác thực action, score hữu hạn trong `[0, 1]`, rank liên tục và các số hữu hạn trong payload. Tạo action mới, deep-copy schedule/metadata, giữ thứ tự từ Engine và không mutate dữ liệu đầu vào. Gắn `requires_confirmation` cho hành động cửa. |

### Quy ước đầu vào thời gian

`DataProcessor` dùng `pandas.Timestamp` để đọc timestamp; định dạng ISO-8601 có múi giờ là định dạng đầu vào nên dùng. Mặc định timestamp không có timezone bị loại và được tính trong `dropped_invalid_timestamp`. Có thể cho phép gán timezone mặc định bằng `assume_naive_timezone=True`, nhưng không nên dùng tùy chọn này nếu nguồn dữ liệu không xác định rõ múi giờ.

Endpoint `POST /recommend` kiểm tra chặt hơn tại request contract: `CommandHistoryItem.timestamp` phải là ISO-8601 timezone-aware, ví dụ `2026-11-10T07:15:00+07:00` hoặc timestamp kết thúc bằng `Z`.

### Điểm và xếp hạng

- Time pattern dùng `pattern_score = consistency * (1 - 0.15 / occurrences)` (làm tròn 4 chữ số thập phân).
- Scenario dùng `confidence` làm điểm chính; giá trị score hiển thị được chặn trong `[0, 1]`.
- Engine xếp hạng theo điểm giảm dần, sau đó `support_count` giảm dần và `recommendation_id` tăng dần. Formatter chỉ đánh số `rank` theo thứ tự nhận được, không tự sắp xếp lại.

## 3. Vòng đời trạng thái dữ liệu (Lifecycle States)

Với `EngineConfig.min_commands` mặc định là `10`, Engine tạo các trạng thái sau:

| Trạng thái | Điều kiện trong Engine | Kết quả |
| --- | --- | --- |
| `COLD_START` | Không trích xuất được lệnh hợp lệ nào (`total_commands <= 0`) | Không có đề xuất; yêu cầu tiếp tục thu thập lịch sử. |
| `INSUFFICIENT_DATA` | Có lệnh nhưng ít hơn `min_commands` (mặc định 1–9) | Không tạo đề xuất để tránh kết luận từ lượng dữ liệu nhỏ. |
| `NO_PATTERNS` | Đạt ngưỡng lệnh nhưng không còn đề xuất sau phân tích, lọc xung đột và giới hạn kết quả | Trả về danh sách rỗng cùng `status_reason`. |
| `READY` | Còn ít nhất một đề xuất sau các bước trên | Trả về danh sách đề xuất đã xếp hạng. |

Các ngưỡng 1–9 và 10 ở bảng trên áp dụng cho cấu hình mặc định. `RecommendationEngine.generate()` quyết định lifecycle theo số lệnh và `min_commands`; trường `EngineConfig.min_active_days` hiện có nhưng không được dùng làm điều kiện trong hàm này. Việc đánh giá số ngày tối thiểu diễn ra trong `FrequencyAnalyzer` và `TimePatternAnalyzer`.

`ResultFormatter.format()` giữ nguyên trạng thái từ `EngineResult`. Khi nhận trực tiếp một danh sách, formatter trả `READY` nếu danh sách có phần tử và `EMPTY` nếu danh sách rỗng; đầu vào `None` cũng cho trạng thái `EMPTY`.

## 4. Biên an toàn & Chống vòng lặp tự khuếch đại

### Đề xuất liên quan đến cửa

`RecommendationEngine` gắn `requires_confirmation = True` nếu `device_id` bắt đầu bằng `door` (không phân biệt hoa/thường) hoặc intent có chứa `DOOR`. `ResultFormatter` tiếp tục áp dụng quy tắc này trên từng action và giữ cờ trong `FormattedRecommendation`/`to_dict()`. Do đó, consumers phải kiểm tra `requires_confirmation` trước khi yêu cầu người dùng xác nhận; đây là metadata an toàn, không phải lệnh thực thi.

### Không tự thực thi

`IntermediateRecommendation` và schema kết quả formatter không sinh các cờ `auto_execute`, `auto_executed`, `executed` hoặc `executed_status`. Phân hệ chỉ trả dữ liệu gợi ý; việc chấp nhận, xác nhận và thực thi (nếu có) thuộc trách nhiệm của thành phần tích hợp khác.

### Chống feedback loop

Mặc định, `DataProcessor` loại các lệnh có `source` thuộc `AUTOMATED_SOURCES`, bao gồm `RECOMMENDER` và `TEMP_RULE`. Điều này ngăn lịch sử lệnh do chính hệ thống gợi ý hoặc quy tắc tự động tạo ra bị xem như hành vi người dùng trong lần phân tích sau. Nếu bật `exclude_automated_sources=False`, pipeline sẽ không áp dụng bộ lọc này.

## 5. Cấu hình & Ví dụ sử dụng nhanh (Configuration & Quickstart)

### `EngineConfig`

| Tham số | Mặc định | Tác dụng hiện tại |
| --- | ---: | --- |
| `min_commands` | `10` | Ngưỡng lệnh để chuyển từ `INSUFFICIENT_DATA` sang phân tích pattern. |
| `min_active_days` | `1` | Có trong cấu hình nhưng hiện chưa được `RecommendationEngine.generate()` sử dụng. |
| `max_recommendations` | `10` | Số đề xuất tối đa trả về sau xếp hạng. |
| `conflict_score_margin` | `0.05` | Nếu hai đề xuất xung đột có chênh lệch điểm nhỏ hơn giá trị này, Engine loại cả hai; nếu không, giữ đề xuất điểm cao hơn. |
| `min_scenario_confidence` | `0.6` | Confidence tối thiểu để tạo `ACTION_SCENARIO`. |
| `min_scenario_lift` | `1.0` | Lift tối thiểu để tạo `ACTION_SCENARIO`. |
| `time_weight` | `0.6` | Trường cấu hình hiện chưa được dùng trong phép tính/xếp hạng. |
| `scenario_weight` | `0.4` | Trường cấu hình hiện chưa được dùng trong phép tính/xếp hạng. |

`RecommendationEngine` cũng nhận các override keyword-only `min_commands`, `max_recommendations` và `conflict_score_margin`.

Các analyzer có cấu hình độc lập:

| Thành phần | Tham số mặc định chính |
| --- | --- |
| `DataProcessor` | `timezone="Asia/Ho_Chi_Minh"`, `transaction_window_minutes=10`, `max_session_duration_minutes=15`, `assume_naive_timezone=False`, `exclude_automated_sources=True`. |
| `FrequencyAnalyzer` | `min_total_commands=10`, `min_active_days=3`, `min_device_share=0.2`. |
| `TimePatternAnalyzer` | `min_consistency=0.6`, `min_occurrences=3`, `min_history_days=3`, `min_weekday_history_days=3`, `min_weekend_history_days=2`. |
| `AssociationAnalyzer` | `min_support=0.1`, `min_confidence=0.6`, `min_lift=1.1`, `min_support_count=3`, `max_itemset_size=3`, `exclude_same_device=True`. |

### Quickstart từ danh sách bản ghi

Chạy từ thư mục dự án chứa `requirements.txt`. Ví dụ tạo 10 lệnh `SUCCEEDED`, mỗi ngày một lần ở cùng giờ:

```python
from datetime import datetime, timedelta

from src.recommender import (
    AssociationAnalyzer,
    DataProcessor,
    FrequencyAnalyzer,
    RecommendationEngine,
    ResultFormatter,
    TimePatternAnalyzer,
)

start = datetime.fromisoformat("2026-11-01T07:15:00+07:00")
command_history = [
    {
        "command_id": f"cmd-{day:02d}",
        "device_id": "fan-01",
        "intent": "TURN_ON_FAN",
        "timestamp": (start + timedelta(days=day)).isoformat(),
        "status": "SUCCEEDED",
        "source": "VOICE",
    }
    for day in range(10)
]

processor = DataProcessor()
clean_df, transactions, report = processor.process(command_history)

frequency = FrequencyAnalyzer().analyze(clean_df)
time_patterns = TimePatternAnalyzer().analyze(clean_df)
association_rules = AssociationAnalyzer().analyze(transactions)

engine_result = RecommendationEngine().generate(
    frequency,
    time_patterns,
    association_rules,
)
formatted_result = ResultFormatter().format(engine_result)

payload = formatted_result.to_dict()
print(payload)
```

Với dữ liệu ví dụ trên, time pattern được phát hiện trên khoảng lịch 10 ngày. Để đọc CSV thay cho danh sách bản ghi, dùng `DataProcessor().load_csv("data/recommender_samples/command_history.csv")` rồi truyền DataFrame đó vào `process()`.

Trên Windows, nếu `ZoneInfo("Asia/Ho_Chi_Minh")` không tìm thấy cơ sở dữ liệu múi giờ, cài `tzdata` vào `.venv` bằng `.\.venv\Scripts\python.exe -m pip install tzdata`.

### Tích hợp `POST /recommend`

Request contract là `RecommendRequest` với:

- `command_history`: danh sách bản ghi; có thể để trống.
- `observation_days`: tùy chọn, số ngày từ 1 đến 365.
- `max_recommendations`: mặc định 10, giới hạn từ 1 đến 50.

Endpoint trả `RecommendResponse`, gồm `status`, `recommendations`, `total`, `has_recommendations`, `schema_scope`, `metadata` và `requires_confirmation` trên mỗi đề xuất. Khi `AI_CREDENTIAL` được cấu hình, endpoint dùng xác thực Bearer giống `/nlp`; ở chế độ local khi credential rỗng, kiểm tra này được bỏ qua.

## 6. Kiểm thử & Hiệu năng (Testing & Benchmarks)

Tạo môi trường `.venv` theo hướng dẫn của [`src/classifier/README.md`](../classifier/README.md), cài các dependency trong `requirements.txt`, rồi chạy từ thư mục dự án:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_recommender_units.py tests/test_recommender_analyzers.py tests/test_recommender_datasets.py tests/test_recommender_e2e.py tests/test_recommendation_engine.py tests/test_result_formatter.py
```

Sáu tệp trên có **57 test case** sau khi tính các trường hợp của `pytest.mark.parametrize`. Có thể chạy theo nhóm:

```powershell
# Unit, analyzer, Engine và formatter
.\.venv\Scripts\python.exe -m pytest -q tests/test_recommender_units.py tests/test_recommender_analyzers.py tests/test_recommendation_engine.py tests/test_result_formatter.py

# Sáu bộ dữ liệu mô phỏng
.\.venv\Scripts\python.exe -m pytest -q tests/test_recommender_datasets.py

# Kiểm thử End-to-End từ CSV đến kết quả chuẩn hóa
.\.venv\Scripts\python.exe -m pytest -q tests/test_recommender_e2e.py
```

Các test endpoint `/recommend` nằm riêng trong `tests/test_api_recommend.py` và không thuộc tổng 57 test case nêu trên. Chạy riêng bằng:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_api_recommend.py
```

Benchmark trong [`test_recommender_e2e.py`](../../tests/test_recommender_e2e.py) chạy pipeline 10 lần trên CSV mẫu, tính và in `p50`/`p95`, đồng thời yêu cầu `p95 < 500 ms`. Test tải trong [`test_recommendation_engine.py`](../../tests/test_recommendation_engine.py) tạo 1.500 bản ghi trên 30 ngày, chạy toàn pipeline và yêu cầu thời gian dưới 500 ms. Các test này không đo bộ nhớ.

Repository định nghĩa cách đo và ngưỡng kiểm thử nhưng không lưu một bộ số `p50`/`p95` cố định; kết quả phụ thuộc môi trường và được in ra khi chạy test. Vì vậy, không nên coi các ngưỡng trên là số đo production hay cam kết hiệu năng khi chưa benchmark trên máy triển khai.
