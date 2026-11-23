# Voice: điều phối text, NLP và command

Endpoint nhận text đã có từ frontend; module không nhận audio, không chạy speech recognition hoặc TTS (Text-to-Speech: chuyển văn bản thành giọng nói). Backend gọi dịch vụ NLP (xử lý ngôn ngữ tự nhiên) bên ngoài, kiểm intent (ý định)/confidence (điểm tin cậy) rồi đọc môi trường hoặc tạo command qua luồng nhận lệnh chung. Adapter chỉ định nghĩa giao diện HTTP; source không chứa model TF-IDF, SVM hay LLM. [README package](../README.md) có cấu hình/chạy; [contract NLP](README.md) mô tả contract tích hợp.

## Thành phần và dữ liệu

```text
voice/
├── router.py     # POST /api/v1/voice-commands
├── schemas.py    # VoiceInput, normalize và hai envelope response
├── adapter.py    # NLPAdapter HTTP và NLPUnavailable
├── service.py    # VoiceService, claim/complete, fallback và chọn device
└── models.py     # VoiceRequest ledger bền
```

`main.create_app` nối VoiceService với CommandRuntime, DashboardService và NLPAdapter. Router gọi execute trong threadpool. Voice không trực tiếp gọi Gateway hay tạo writer riêng; accepted command cần Gateway v3.

Bảng voice_requests là request ledger (sổ lưu bền từng yêu cầu), tạo ở [0004](../../migrations/versions/0004_core_flows.py), PK ghép (user_id,request_id), FK user và cmd_id nếu có. Row (bản ghi) giữ text sau validation, state PROCESSING/COMPLETE, process_id, created_at/completed_at, status_code và response JSON. CHECK giới hạn text 1 tới 4096 ký tự. process_id ngẫu nhiên trong mỗi VoiceService dùng phân biệt request còn chạy ở process hiện tại với request bị gián đoạn từ process cũ.

Request identity không hết TTL và không bị xóa khi session hết hạn. Text/response nằm trong DB; không có job retention hoặc mã hóa nội dung riêng của module. NLP result đang xử lý chỉ ở RAM cho đến transaction complete.

## API, input và kết quả

`POST /api/v1/voice-commands` yêu cầu Bearer session HOME_USER/ADMIN, thuộc bucket writes. Không nhận query, model strict và cấm extra field. Body giả:

```json
{"client_request_id":"11111111-1111-4111-8111-111111111111","text":"bật quạt"}
```

UUID dùng quy tắc của commands, chuyển lowercase. Text có giới hạn input 1 tới 4096 ký tự Python, sau đó NFC (chuẩn Unicode dạng hợp thành) và strip hai đầu, từ chối rỗng/ký tự control Cc/surrogate Cs. Không lowercase hoặc gộp khoảng trắng nội bộ cho identity. Vì thế retry “Bật quạt” thay cho “bật quạt” cùng ID có thể conflict, dù fallback hiểu cùng intent.

| Kết quả | HTTP/envelope |
| --- | --- |
| Command mới accepted hoặc retry còn PENDING | 202, kind=COMMAND và command DTO |
| Retry command UNKNOWN/SUCCEEDED/FAILED | 200, kind=COMMAND; 200 không đồng nghĩa execution success |
| Command REJECTED | 409, vẫn kind=COMMAND và command DTO |
| GET_ENV_STATUS | 200, kind=ENV_STATUS và environment snapshot |
| ID khác text, còn xử lý hoặc bị gián đoạn | 409 Problem: REQUEST_ID_CONFLICT, VOICE_IN_PROGRESS, VOICE_INTERRUPTED |
| Intent không dùng được | 422 Problem: VOICE_UNKNOWN, VOICE_LOW_CONFIDENCE, VOICE_UNRECOGNIZED, VOICE_DEVICE_AMBIGUOUS |

Các lỗi JSON/auth/quota/storage/capacity dùng common Problem Details. Success/Problem đều no-store. Command con có client_request_id=null vì identity voice nằm ở ledger riêng, không dùng operation UI_DEVICE_CONTROL.

## Claim, duplicate và restart

Transaction claim xác thực lại user, kiểm schema/catalog và tìm (user_id,client_request_id):

- Chưa có: INSERT PROCESSING với text/process_id, commit rồi mới gọi NLP.
- Có row nhưng text khác sau NFC/trim: REQUEST_ID_CONFLICT, không gọi NLP.
- COMPLETE: rollback no-op và trả kết quả cũ. Nếu có cmd_id, đọc lại command để status/HTTP code phản ánh trạng thái hiện tại; ENV_STATUS trả snapshot đã lưu của request cũ.
- PROCESSING cùng process_id: VOICE_IN_PROGRESS; không khởi chạy nhận diện lần hai.
- PROCESSING từ process khác: lưu COMPLETE với VOICE_INTERRUPTED 409, không gọi lại NLP hoặc phát lại command.

Không có startup sweep mọi VoiceRequest. Nhánh interrupted được xử lý khi retry request đó sau restart. Khi complete transaction lỗi, service thử một transaction riêng để ghi VOICE_INTERRUPTED rồi ném lại lỗi gốc; nếu DB vẫn hỏng, bước này cũng có thể không ghi được. PROCESSING còn trong cùng process không có timeout thu hồi riêng ngoài timeout adapter; ledger không tự thu hồi mọi request treo.

## Luồng xử lý và transaction boundary

```mermaid
sequenceDiagram
    participant FE as Frontend
    participant V as VoiceService
    participant DB as Database
    participant NLP as NLP HTTP
    participant C as CommandService
    FE->>V: Text và request ID sau admission
    V->>DB: Guard, authorize, claim PROCESSING
    V->>DB: COMMIT claim
    V->>NLP: POST text ngoài transaction
    alt Response đúng contract
        NLP-->>V: intent và confidence
        V->>V: UNKNOWN hoặc confidence nhỏ hơn 0.6 thì từ chối
    else Không URL, timeout, lỗi HTTP hoặc response sai
        NLP-->>V: NLPUnavailable
        V->>V: Normalize và exact fallback
    end
    V->>C: commit callback complete
    C->>DB: Authority, guard, reauth session và role
    alt GET_ENV_STATUS
        V->>DB: Dashboard latest và lưu response
    else Intent điều khiển
        V->>DB: Chọn đúng một device theo type
        V->>C: admit source VOICE, metadata nhận diện
        C->>DB: Command/control/dispatch và VoiceRequest COMPLETE
    else Intent lỗi hoặc target mơ hồ
        V->>DB: VoiceRequest COMPLETE với error_code
    end
    C->>DB: COMMIT
    C->>C: Publish và enqueue accepted command
    V-->>FE: Envelope hoặc Problem
```

NLP chạy sau claim commit, trước transaction complete, không giữ SQL session/guard trong thời gian chờ HTTP. `NLPAdapter.recognize` dùng asyncio.run trong threadpool để chạy client async. Sau NLP, complete xác thực lại digest và role; logout/role change trong lúc chờ có thể khiến request trả 401 dù nhận diện đã xong.

Complete dùng `commands.commit` nên recovery/authority/guard/reservation theo [commands](../commands/README.md). Row COMPLETE, cmd_id, command và active slot/lock cùng commit; lỗi trước commit rollback toàn phần nhận lệnh đó. Command đã commit không được chạy lại chỉ vì client mất response.

## NLP adapter và ngưỡng confidence

Cấu hình NLP_URL là URL HTTP/HTTPS đầy đủ, không chứa user/password hoặc fragment. Không URL thì adapter ném NLPUnavailable. AI_CREDENTIAL tùy chọn chỉ gửi outbound `Authorization: Bearer <AI_CREDENTIAL>`; không gửi human token, user ID, catalog hoặc history.

BE → NLP:

```json
{"text":"bật quạt"}
```

NLP → BE:

```json
{"intent":"TURN_ON_FAN","confidence":0.94}
```

Response phải đúng hai key intent/confidence; intent thuộc sáu điều khiển, GET_ENV_STATUS hoặc UNKNOWN. Confidence là JSON int/float hữu hạn trong [0,1], không bool/string. Thêm entities, model_version hoặc wrapper làm response không hợp lệ.

NLP_TIMEOUT_SECONDS mặc định 2 giây, miền >0 và <=10: có timeout tổng qua asyncio.timeout và timeout HTTP client. Adapter đọc stream body tối đa 16.384 byte; HTTP error/redirect, timeout, JSON/schema/number lỗi hoặc quá cỡ đi nhánh unavailable. Không follow redirect, không dùng proxy môi trường (`trust_env=False`), không retry HTTP tự động.

UNKNOWN hợp lệ luôn trả VOICE_UNKNOWN, kể cả confidence cao. Intent khác nhưng confidence <0.6 trả VOICE_LOW_CONFIDENCE; đúng 0.6 được nhận. Hai nhánh này không dùng fallback. Confidence chỉ là điểm do model trả, không xác nhận quyền hoặc đảm bảo thiết bị thực thi.

## Exact fallback, intent và chọn thiết bị

Fallback (cách nhận diện dự phòng) là phép khớp toàn câu với bảng cố định: NFC, lowercase, đổi ký tự Unicode category P (dấu câu) thành khoảng trắng, gộp whitespace rồi lookup dictionary. Không bỏ dấu tiếng Việt, không fuzzy match, không tìm keyword trong câu dài.

| Câu sau normalize | Intent | Target |
| --- | --- | --- |
| bật quạt / tắt quạt | TURN_ON_FAN / TURN_OFF_FAN | FAN ON/OFF |
| bật đèn / tắt đèn | TURN_ON_LIGHT / TURN_OFF_LIGHT | LED ON/OFF |
| mở cửa / đóng cửa | OPEN_DOOR / CLOSE_DOOR | SERVO OPEN/CLOSED |
| xem môi trường | GET_ENV_STATUS | Dashboard latest tất cả sensor |

“Bật quạt!” khớp; “bật quạt giúp tôi” hoặc “bat quat” không khớp, trả VOICE_UNRECOGNIZED khi NLP unavailable. Nếu NLP trả UNKNOWN/0.59 cho chính “bật quạt”, backend vẫn từ chối theo NLP, không chuyển qua bảng fallback.

Với intent điều khiển, query catalog theo type và yêu cầu đúng một device. Không có hoặc nhiều hơn một trả VOICE_DEVICE_AMBIGUOUS; không chọn row đầu, không suy phòng/target từ text vì contract NLP chưa có entity. REED là sensor, không phải SERVO actuator.

GET_ENV_STATUS gọi dashboard._latest, không tạo command/override và không cần actuator online; snapshot có thể NO_DATA/STALE/quality lỗi. Với command, AI ghi recognition_source=AI và confidence thật; fallback ghi RULE_FALLBACK/confidence=null, đều source=VOICE và lưu raw_text đã validate. Admission VOICE luôn gia hạn manual lock khi accepted, cần v3/control/clock/alarm/LED gates giống [commands](../commands/README.md). Voice “mở cửa” là thao tác manual trực tiếp, không có bước confirm riêng của endpoint này.

Xác nhận suggestion bằng text đi qua endpoint decision gắn suggestion_id, không đi qua NLP/voice tự do; xem [automation](../automation/README.md).

## Kiểm chứng, chẩn đoán và giới hạn

| Cơ chế | Mục đích | File/symbol |
| --- | --- | --- |
| Ledger claim/complete | Không nhận diện hoặc tạo lệnh lặp theo request ID | [service.py](service.py), `execute/result/finish`; [models.py](models.py) |
| NFC/trim và exact normalize | Tách identity request khỏi matching fallback | [schemas.py](schemas.py), `VoiceInput/normalize` |
| Timeout/size/closed response | Giới hạn lời gọi ngoài và chuyển lỗi thành fallback | [adapter.py](adapter.py), `NLPAdapter` |
| Reauth sau NLP | Không dùng quyền đã bị thu hồi khi đang chờ | `VoiceService.execute.complete` |
| Common admission | Dùng chung slot, override, dispatch và evidence | [commands/service.py](../commands/service.py), `commit/admit` |

[Test adapter](../../tests/unit/test_nlp_adapter.py) dùng HTTP stub để kiểm schema, confidence lỗi và timeout tổng; [core flows](../../tests/integration/test_core_flows.py) kiểm ENV_STATUS retry/conflict và các nhánh reject; [core security](../../tests/integration/test_core_security.py) kiểm claim đồng thời và logout trong khi NLP chờ; [core transport](../../tests/integration/test_core_transport.py) kiểm confirmation, Auto/manual và cảnh báo kết nối qua Gateway v3. Điều kiện/lệnh ở [README package](../README.md).

VOICE_UNRECOGNIZED cần kiểm NLP có bị unavailable rồi rơi vào exact grammar không; không kết luận ngay model không hiểu. VOICE_LOW_CONFIDENCE/UNKNOWN là response NLP hợp lệ bị từ chối. VOICE_DEVICE_AMBIGUOUS cần kiểm catalog theo type. GATEWAY_UNAVAILABLE trong command response là gate thực thi, không lỗi NLP. VOICE_INTERRUPTED không tự retry bằng ID mới để né ledger; đó phải là ý định mới có chủ đích của người dùng.

[HTTP contract chính thức 1.0.0](../../contracts/openapi.json) đã PUBLISHED; review/nghiệm thu tích hợp vẫn pending. Không có model huấn luyện, benchmark accuracy, audio input, Web Speech hay TTS được xác nhận bởi các test backend này. Recommender/history push đã được triển khai ở [module riêng](../recommender/service.py), không thuộc NLP adapter này; xem [tích hợp AI](../../../../docs/BACKEND_AI_INTEGRATION.md). FE dùng [API guide](../../contracts/frontend-api-guide.md), tự quản lý speech recognition/TTS và local preferences.
