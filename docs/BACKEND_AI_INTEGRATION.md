# Backend ↔ michan-ai integration

Backend Python 3.14 và AI Python 3.12 chạy trong hai process/environment riêng, giao tiếp HTTP. Backend không import package AI. Gateway vẫn là đường ghi thiết bị duy nhất. Implementation candidate này chưa phải nghiệm thu FE/HW/AI hay production.

## Chạy local

Chuẩn bị môi trường AI Python 3.12 riêng theo bàn giao của đội AI. Checkout hiện tại chưa có `src/core-ai/michan-ai/requirements.txt`; dependency manifest thuộc phạm vi đội AI. Môi trường `.venv` local đã tạo vẫn có thể dùng, nhưng không được coi là môi trường tái lập từ repository.

Cài dependency backend từ repository root:

```powershell
src/backend/.venv/Scripts/python.exe -m pip install -r src/backend/requirements.lock
```

Hai artifact hiện có đều chứa `_sklearn_version=1.9.1`; môi trường AI cần dependency tương thích do đội AI xác nhận. Phần tích hợp backend không sửa hoặc huấn luyện lại artifact.

Terminal AI, từ `src/core-ai/michan-ai`:

```powershell
# Inject AI_CREDENTIAL qua môi trường, cùng giá trị với backend.
$env:MODEL_NAME = 'logistic_regression'
.venv/Scripts/python.exe -m uvicorn src.api.main:app --host 127.0.0.1 --port 9000 --no-access-log
```

Terminal backend, từ `src/backend`, dùng DB dev riêng đã cấu hình và catalog đã provision theo README backend:

```powershell
$env:NLP_URL = 'http://127.0.0.1:9000/nlp'
$env:RECOMMEND_URL = 'http://127.0.0.1:9000/recommend'
$env:NLP_TIMEOUT_SECONDS = '2'
$env:RECOMMEND_TIMEOUT_SECONDS = '5'
.venv/Scripts/python.exe -m alembic upgrade head
.venv/Scripts/python.exe -m uvicorn michan_backend.main:create_app --factory --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

Không ghi đè `.env`. `GET http://127.0.0.1:9000/health` phải trả model đã nạp. Cả hai POST dùng Bearer `AI_CREDENTIAL`; AI bỏ auth nếu credential rỗng trong dev. Thiếu RECOMMEND_URL chỉ tắt producer gọi AI; NLP, rule nhiệt độ và backend khác vẫn hoạt động. Lịch đã lưu tiếp tục được kiểm tra tới hết hạn.

## NLP

`POST /nlp` giữ `{text} → {intent, confidence}`. Backend giới hạn tổng thời gian tối đa 2 giây, response 16 KiB, confidence hữu hạn trong [0,1]. UNKNOWN hoặc confidence <0.6 bị từ chối; fallback exact grammar chỉ áp dụng khi service lỗi hoặc response sai.

Trong lượt tích hợp trước, model gốc từng trả OPEN_DOOR cho câu ngắn “không mở cửa”. Thay đổi guard và các chỉnh sửa trong `michan-ai` đã được hoàn tác để giữ phạm vi công việc của đội AI. Vấn đề phủ định cần đội AI xử lý; backend giữ nguyên kiểm tra contract/confidence và kỳ vọng UNKNOWN trong test tích hợp. Kết quả kiểm thử trước đó có dùng guard không chứng nhận hành vi NLP sau hoàn tác; chưa chạy lại test model thật trên trạng thái này.

## Push history và response

Một lượt chạy ngay khi startup có cấu hình, sau đó mỗi 300 giây. Chỉ một lượt phân tích đang chạy; không catch-up các lượt bỏ lỡ. Read/apply SQL chạy trong worker; HTTP async nằm ngoài transaction. Shutdown drain HTTP có deadline và worker trước khi đóng Gateway/engine.

Lớp dữ liệu nội bộ gửi command_history, observation_days=14, max_recommendations=10. Không xây API lịch sử riêng cho AI. Cửa sổ UTC là [now−14 ngày, now). Chỉ xuất command SUCCEEDED với bằng chứng MICROBIT_ACK/APPLIED, clock TRUSTED và applied_at nằm trong cửa sổ. Không dùng created_at, completed_at hoặc thời điểm backend nhận ACK thay thời điểm thực thi. UTCDateTime phục hồi timezone UTC khi đọc SQL; AI chuyển sang Asia/Ho_Chi_Minh.

Mỗi phần tử chứa command_id, device_id, intent, timestamp ISO có timezone, status, source. RECOMMENDER/TEMP_RULE được giữ để AI loại khỏi học. SUGGESTION_CONFIRM cũ liên kết suggestion RECOMMENDER được ánh xạ thành RECOMMENDER **chỉ trong payload xuất**; DB lịch sử không đổi.

Truy vấn tối đa 5.001 hàng để phát hiện cửa sổ vượt 5.000. Request tối đa 2 MiB, response 128 KiB, 10 recommendations, 8 actions/nhóm. Vượt giới hạn thì bỏ toàn bộ lượt và log mã lỗi; không cắt danh sách rồi coi là đã phân tích đủ. Log không chứa credential, lịch sử, raw voice text hay exception body.

COLD_START, INSUFFICIENT_DATA, NO_PATTERNS và EMPTY phải rỗng, total=0, has_recommendations=false. EMPTY sinh từ ResultFormatter khi đầu vào None hoặc sequence rỗng; API hiện dùng EngineResult nên thường trả ba status rỗng còn lại. READY phải có dữ liệu, total/flag/metadata/rank nhất quán, ID và law không trùng; xử lý rank tăng dần. Schema, action_key, score, schedule và toàn bộ catalog/intent được kiểm trước khi ghi. Response mâu thuẫn bị từ chối toàn bộ. Kết quả rỗng/lỗi không sửa rule hiện có.

## Lịch, scenario và identity

Ngữ nghĩa được người dùng xác nhận cho tích hợp này:

- TIME_AUTOMATION lưu lịch **tương lai** theo Asia/Ho_Chi_Minh, giữ giờ/phút và ALL_DAYS/WEEKDAYS/WEEKENDS. Không phát lệnh lúc nhận response. Đến giờ mới tạo occurrence và áp Suggest/Auto.
- Timer kiểm mỗi giây, chỉ nhận occurrence trong phút đến hạn. Downtime bỏ lỡ phút đó thì chuyển sang lần tương lai, không chạy bù. Cursor/occurrence ghi cùng transaction; restart/retry không replay execution.
- ACTION_SCENARIO giữ toàn bộ actions, device_id/intent cấp ngoài có thể null. Luôn là suggestion nhóm cần xác nhận kể cả Auto. Không suy trigger có hướng từ quan hệ đồng xuất hiện.
- Admission nhóm là một transaction: mọi action được nhận hoặc không action nào được enqueue. Sau admission, thiết bị thực thi độc lập; không có transaction vật lý. Tra từng command; không tự retry/compensate nhóm khi thất bại/UNKNOWN.
- Cửa (catalog SERVO, OPEN_DOOR/CLOSE_DOOR) và requires_confirmation=true luôn chờ xác nhận ở Auto. Automatic vẫn kiểm manual lock, LED overlay, trạng thái và nhiệt độ khi tắt quạt tại admission/dispatch. PENDING/UNKNOWN giữ active slot.

Identity law là hash của type, tập action và (với lịch) hour/day_scope; độc lập rank, reason, recommendation_id, phút ước lượng. Payload vẫn giữ recommendation_id để audit. Thay phút cập nhật lịch tương lai. Scenario có generation/cooldown bền vững: sau suggestion_ttl_seconds mới được tạo suggestion/trigger mới. Lịch dùng law + ngày địa phương, tối đa một occurrence/law/ngày kể cả đổi phút sau lần đã chạy. TEMP_RULE giữ dedupe theo event cũ.

Rule hiệu lực 14 ngày từ READY gần nhất chứa law đó; hết hạn không phát lệnh. READY mới có thể gia hạn. Kết quả rỗng không kéo dài thời hạn. Tối đa 500 law lưu bền; đầy thì bỏ lượt với RECOMMENDER_RULE_CAPACITY, không âm thầm loại rule. Chưa có màn hình/API quản trị riêng cho lịch trong phạm vi này.

## Provenance và Gateway v3

Migration mới 0005_recommender thêm approval_mode, dữ liệu nhóm và recommendation_rules. Không sửa migration cũ. Unique command theo (suggestion_id, device_id) cho phép nhóm, vẫn chặn lặp action. Migration giữ nguồn lịch sử và backfill cách thực thi từ semantics nguồn cũ.

| Trường hợp | DB command_source | DB approval_mode | Wire v3 command_source |
| --- | --- | --- | --- |
| AI tự động tới lịch | RECOMMENDER | AUTOMATIC | RECOMMENDER |
| Người dùng xác nhận AI | RECOMMENDER | CONFIRMED | SUGGESTION_CONFIRM |
| Xác nhận rule nhiệt độ | SUGGESTION_CONFIRM | CONFIRMED | SUGGESTION_CONFIRM |

User_id, recognition_source=CONTEXT, suggestion_id và decided_by/decided_at bảo toàn người xác nhận. Authorization kiểm tại decision. Retry trả receipt cũ, không gia hạn khóa lần nữa. confirm_override_enabled đọc tại decision, áp riêng từng thiết bị.

Wire source biểu thị **ưu tiên thực thi**; nguồn gốc AI đối chiếu bằng cmd_id tại backend. Gateway giữ source wire trong ledger; không thể suy nguồn học từ ledger Gateway một mình. Không thêm field/token vào v3 đã đóng, không đổi AUTO_SOURCES. SUGGESTION_CONFIRM khiến Gateway áp Manual, không tự chặn bởi khóa của chính command; automatic RECOMMENDER vẫn bị khóa chặn. Không downgrade v1/v2 để chạy nguồn mới.

## Contract và kiểm chứng

[HTTP OpenAPI chính thức 1.1.0](../src/backend/contracts/openapi.json) hiện PUBLISHED, đủ 20 operations; version 1.0.0 là publication ban đầu trước khi bổ sung sensor-history chart và query order; candidate core giữ lịch sử với SUPERSEDED. Bản chính thức bảo toàn suggestion.recommendation, commands[] và device_id/intent nullable cho nhóm; cmd_id cấp ngoài chỉ có cho một action. FE review nhóm, AI/HW review mapping provenance và nghiệm thu tích hợp vẫn pending. Quyết định publication chỉ áp dụng HTTP API cho FE; contract AI/Gateway không được promote hoặc đổi trong nhiệm vụ này.

```powershell
# src/backend
.venv/Scripts/python.exe -m pytest -q tests/unit/test_recommender_client.py tests/unit/test_recommender_scheduler.py tests/integration/test_recommender.py
.venv/Scripts/python.exe -m pytest -q tests/integration/test_recommender_transport.py tests/integration/test_real_ai_loopback.py
# src/core-ai/michan-ai
.venv/Scripts/python.exe -m pytest -q tests/test_api.py tests/test_api_recommend.py tests/test_classifier.py
```

Phạm vi PR backend không thêm hoặc sửa test trong `src/hardware`. `test_recommender_transport.py` kiểm dữ liệu wire backend phát ra và kết quả command qua peer mô phỏng; kiểm chứng hành vi thực thi, khóa và chống lặp bên trong Gateway thuộc phía đội hardware.

Test loopback mở AI Python 3.12/Logistic Regression và backend Python 3.14/DB riêng, qua HTTP/WebSocket thật, CommandPeer mô phỏng ACK. Kiểm health, Bearer, NLP adapter thật, push lịch sử thực thi mô phỏng, lịch tương lai, nhóm hai actions, confirmation/retry/provenance/SUCCEEDED. Kỳ vọng phủ định của test vẫn được giữ để phát hiện vấn đề phía AI, không nới assertion sau hoàn tác. Không dùng phần cứng thật; kiểm nghiệm local không thay accuracy rộng hay UAT thiết bị.
