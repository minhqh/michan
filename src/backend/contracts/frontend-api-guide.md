# Hướng dẫn API backend cho frontend

Ghi chú trạng thái Backend/HW tại ngày 2026-11-24: Chart API và Sensor Logs đang được theo dõi; bản sửa thử nghiệm Gateway LED resync đã hoàn tác; HW-04 được ghi nhận trong [bàn giao HW](../../../docs/HARDWARE_FRONTEND_FEEDBACK_HANDOFF.md). [Tài liệu triển khai và kiểm chứng](../../../docs/FRONTEND_FEEDBACK_IMPLEMENTATION.md) lưu lại kết quả theo thời điểm đó. Đây là ghi chú bàn giao theo mốc thời gian, không phải trạng thái xác nhận mới nhất của toàn bộ repository. Tài liệu này là nguồn tra cứu HTTP/WebSocket contract; trạng thái adapter và cấu hình Frontend hiện tại xem [Frontend README](../../frontend/README.md) và [Integration Status](../../frontend/INTEGRATION-STATUS.md).

## Bộ contract dùng để tích hợp

- **HTTP:** [openapi.json](openapi.json), **20 operations**, `info.version = 1.1.0`, `x-status = PUBLISHED`. Đây là nguồn HTTP contract chính thức duy nhất, gồm cả auth/settings/dashboard. Chuẩn OpenAPI vẫn là `3.1.0`; endpoint giữ `/api/v1`.
- **WebSocket FE:** mục [WebSocket](#websocket) bên dưới. OpenAPI chỉ mô tả HTTP; `x-websocket` dẫn tới phần này.
- **Ánh xạ từng page/service, chạy local và checklist FE:** [BACKEND_FE_INTEGRATION_HANDOFF.md](../../../docs/BACKEND_FE_INTEGRATION_HANDOFF.md).

HTTP contract được công bố theo quyết định người dùng ngày 2026-11-23, thay baseline 12 operations. Candidate core đã `SUPERSEDED`; không dùng để tích hợp hiện tại. Runtime `/openapi.json` và `/docs` có version 1.1.0 để kiểm tra drift, còn artifact chính thức giữ descriptions/examples và metadata công bố. Review FE/HW/AI và nghiệm thu tích hợp vẫn **pending**; publication không phải bằng chứng chấp thuận đối tác. Contract Gateway/AI không được promote. Không có offline ingress/Gateway v4 hoặc migration 0006 trong gói này.

## Thay đổi từ baseline

So với `0.5.0-draft` (12 operations tại Git `b0879a72b815d4c404f6c8377c424637ddefef57`), bản 1.0.0 đưa vào 7 operation **đã có ở runtime**: `createCommand`, `getCommand`, `listCommandLogs`, `createVoiceCommand`, `listSuggestions`, `decideSuggestion`, `listAlerts`. Bản 1.1.0 bổ sung `readSensorHistoryChart` và tùy chọn logs `order=asc|desc` (mặc định asc), cursor v2 có order; tiếp tục chấp nhận v1 là asc. Bảng bên dưới liệt kê đủ 20 method/path; `operationId` chính xác nằm trong artifact.

Ở lần công bố 1.0.0, trong 12 operation cũ, schema thành công GET devices bổ sung `last_updated_source` required nullable và `led_alert` required theo loại thiết bị (object với LED, null với loại khác); enum `confirmed_state` và ý nghĩa trạng thái lịch sử giữ nguyên. Các request, query, status codes, headers và wire constraints còn lại không đổi. Các examples dashboard ngoài OpenAPI được đồng bộ hai field này.

Bản chính thức bảo toàn examples/constraints của candidate, gồm DecisionInput chỉ một giá trị không-null và suggestion nhóm có `recommendation.actions[]`, các field nullable, `commands[]` cùng kết quả độc lập. Lần promotion 1.0.0 chỉ đổi artifact, metadata và nguồn đọc tài liệu/test; không mở rộng nghiệp vụ backend hoặc thay mock FE.

## Quy ước và danh mục HTTP

URL local: `http://127.0.0.1:8000`; mọi path dưới đây nối trực tiếp vào origin đó. Request JSON dùng `Content-Type: application/json`. Response thành công là DTO hoặc collection trực tiếp, **không có wrapper `success/data`**. Enum phân biệt hoa/thường. Không gửi `null` để thay cho trường không áp dụng trong request trừ khi schema cho phép; trường response `required` và nullable vẫn phải được đọc như hai thuộc tính độc lập.

Trong bảng, **U** = HOME_USER hoặc ADMIN, **A** = chỉ ADMIN. Các operation có session đều có thể trả 401; 429/500/503 áp dụng chung. Các status/error đầy đủ và từng trường required/nullable nằm trong contract chính thức, không suy luận từ một example đơn lẻ.

| Method/path | Quyền | Request / success response | Lỗi đặc thù đáng chú ý |
| --- | --- | --- | --- |
| `POST /api/v1/auth/login` | Công khai | `{username,password}` → 200 `{access_token,token_type,expires_at,user}` | 400 JSON, 401 INVALID_CREDENTIALS, 422 |
| `GET /api/v1/auth/me` | U | → 200 `{user_id,username,role,created_at}` | SESSION_INVALID |
| `POST /api/v1/auth/logout` | U | Không body → 204, không JSON | Logout lại → 401 |
| `GET /api/v1/users` | A | `limit,offset` → 200 `{items,total,limit,offset}` | 403, 422 |
| `POST /api/v1/users` | A | `{username,password,role}` → 201 user | 403, 409 USERNAME_CONFLICT, 422 |
| `PATCH /api/v1/users/{user_id}/role` | A | UUID; `{role}` → 200 user | 404 USER_NOT_FOUND, 409 LAST_ADMIN_CONFLICT |
| `GET /api/v1/system-settings` | U | → 200 settings và `gateway_sync` | 503 SETUP_REQUIRED |
| `PATCH /api/v1/system-settings` | A | `{expected_version,...trường thay đổi}` → 200 settings | 403, 409 SETTINGS_VERSION_CONFLICT, 422 |
| `GET /api/v1/gateways` | U | Không query → 200 `{items:[Gateway]}` | 403, 422 |
| `GET /api/v1/devices` | U | `gateway_id?` → 200 `{items:[Device]}` | 403, 422 |
| `GET /api/v1/sensors/latest` | U | `gateway_id?,sensor_id?` → 200 `{evaluated_at,max_sensor_age_seconds,items}` | 403, 422 |
| `GET /api/v1/sensor-logs` | U | Bộ lọc/cursor bên dưới → 200 `{query,items,next_continuation}` | 403, 422 cursor/query |
| `GET /api/v1/sensor-history/chart` | U | `from,to,sensor_id,point_count?` → 200 `{query,series}` | 422 query/sensor không hỗ trợ |
| `POST /api/v1/commands` | U | `{client_request_id,device_id,requested_state}` → 202/200 Command | 404 device, 409 CommandProblem, 422, 503 capacity |
| `GET /api/v1/commands/{cmd_id}` | U, owner hoặc A | UUID → 200 Command, kể cả PENDING/UNKNOWN/REJECTED | 404 nếu không tồn tại **hoặc không sở hữu** |
| `GET /api/v1/command-logs` | A | Bộ lọc/offset bên dưới → 200 `{items,total,limit,offset}` | HOME_USER → 403 |
| `POST /api/v1/voice-commands` | U | `{client_request_id,text}` → 202/200/409 `{kind:"COMMAND",command}` hoặc 200 `{kind:"ENV_STATUS",environment}` | 409 Problem hoặc COMMAND REJECTED; 422 nhận diện/validation |
| `GET /api/v1/suggestions` | U | `status?,limit?,offset?` → 200 `{items,total,limit,offset}` | 403, 422 |
| `POST /api/v1/suggestions/{suggestion_id}/decision` | U | UUID; `{decision:"CONFIRM"}` hoặc `{decision:"DECLINE"}` → 200 Suggestion | 404; 409 expired/conflict/admission; 422 |
| `GET /api/v1/alerts` | U | `status?,limit?,offset?` → 200 `{items,total,limit,offset,alarm_output}` | 403, 422 |

Không có GET device-detail riêng, endpoint nhận audio, alert acknowledge, API sở thích UI, API trực tiếp điều khiển Recommender từ FE hoặc endpoint thống kê hệ thống. `/docs`, `/redoc`, `/openapi.json` là tiện ích tài liệu, không tính vào 20 operations nghiệp vụ. `/ws/v1/gateway` dành cho Gateway với credential riêng, FE không kết nối vào đó.

## Đăng nhập, session và quyền

```http
POST /api/v1/auth/login
Content-Type: application/json

{"username":"Demo Admin","password":"<PASSWORD_FROM_LOCAL_BOOTSTRAP>"}
```

Thay placeholder bằng tài khoản local do người triển khai tạo. `token_type` là `bearer`; lưu `access_token`, `expires_at`, `user` trong **memory của trang**. Policy hiện có không cho lưu token trong localStorage/sessionStorage, URL, log hay telemetry; reload phải login lại. Không có cookie auth/JWT/refresh token. TTL cố định **3600 giây** từ login, không gia hạn theo hoạt động; tại đúng `expires_at` session đã hết hạn. Xem [policy identity](../michan_backend/identity/README.md) và [runtime identity](../michan_backend/identity/README.md).

Gửi `Authorization: Bearer <access_token>` cho mọi HTTP operation còn lại. Dùng `/auth/me` để đọc user/quyền; đừng suy ra role từ token opaque. Username trim và casefold để lookup, 1–64 ký tự sau trim; password 8–128 ký tự, **không trim/normalize password**. Role chỉ `HOME_USER`/`ADMIN`.

401 `SESSION_INVALID`: xóa session memory, đóng socket, đưa người dùng về màn đăng nhập; không tự replay hành động sau login. 401 `INVALID_CREDENTIALS` ở login: báo thông tin đăng nhập sai. 403: giữ session, báo thiếu quyền và khóa/ẩn control Admin; không lặp login để né quyền. Thay role thật thu hồi mọi phiên của user bị đổi; request kế tiếp có thể 401. Logout 204 thu hồi phiên hiện tại và đóng socket tương ứng; logout bị 429/503 chưa xác nhận thu hồi phía server. Không parse JSON bắt buộc ở 204. Frontend hiện có LoginPage/Auth service, giữ token trong memory và có role gate cho User Management; cần đối chiếu [Frontend Integration Status](../../frontend/INTEGRATION-STATUS.md) để biết nhóm API/Realtime nào được bật. Đây là mô tả contract/policy; không khẳng định mọi luồng UI đã được nghiệm thu browser.

## Command, voice và retry identity

Ví dụ gửi lệnh; dùng UUID mới cho **một ý định mới của người dùng**, không dùng lại UUID minh họa:

```json
{"client_request_id":"11111111-1111-4111-8111-111111111111","device_id":"fan-01","requested_state":"ON"}
```

Lấy device ID từ catalog, không hard-code `fan`, `door`, `warning_led`. FAN/LED dùng `ON/OFF`, SERVO dùng `OPEN/CLOSED`. Backend xác định intent/source; request không nhận `action`, `source`, `user_id`, `intent` hay `executed_status`. LED intent là `TURN_ON_LIGHT/TURN_OFF_LIGHT`, không phải `TURN_ON_LED/TURN_OFF_LED` trong mock.

Trước POST, FE giữ identity và payload trong bộ nhớ của thao tác. Khi mất HTTP response, chỉ cho phép thao tác kiểm tra lại bằng **cùng endpoint, cùng user, cùng UUID và cùng payload**; backend trả kết quả cũ, không tạo hành động thứ hai. Cùng UUID nhưng nội dung khác → 409 `REQUEST_ID_CONFLICT`. Không chuyển retry voice sang manual command. Không tự tạo UUID mới hoặc tự gửi lại action sau timeout/reconnect/401/429/503. Khi đã có `cmd_id`, ưu tiên GET detail. Nếu mất identity sau reload, cần đối soát kết quả/trạng thái trước một ý định mới; không hứa exactly-once nếu client tự đổi identity.

| Kết quả | Cách hiển thị và theo dõi |
| --- | --- |
| HTTP 202, `executed_status=PENDING` | Đã nhận, chờ xử lý/bằng chứng; chưa thay `confirmed_state`. |
| `UNKNOWN` | Chưa xác định kết quả; có thể thiết bị đã chạy. Hiển thị riêng, tiếp tục đọc detail; không coi là FAILED và không resend execution. Có thể kéo dài nếu không lấy lại được evidence. |
| `SUCCEEDED` | Backend đã chấp nhận evidence thành công. Đọc lại `/devices` để lấy trạng thái xác nhận hiện hành, có thể đã có observation mới hơn. |
| `FAILED` | Có kết quả lỗi, xem `error_code`; không giả định thiết bị đã chuyển về trạng thái trước đó. |
| `REJECTED` | Bị từ chối. Manual POST thường trả 409 Problem có `cmd_id`; GET ID đó trả 200 Command. `REQUEST_ID_CONFLICT` có `cmd_id:null`. |

HTTP 200 của GET/retry **không đồng nghĩa SUCCEEDED**. Command trả `result_version` 1 (pending hoặc từ chối lúc admission), 2 (unknown), 3 (kết quả sau xử lý, gồm cả rejected sau admission), cùng các timestamp nullable. Đọc executed_status để xác định trạng thái, không suy ra chỉ từ version. Gộp read/event bằng `cmd_id` và version, tránh response cũ đè mới. Poll detail có backoff và gộp event; quota đọc dùng chung cho toàn UI. Command detail chỉ owner/Admin; HOME_USER không đọc được lệnh tự động không có owner hoặc lệnh do người khác xác nhận, dù suggestion chung có `commands[]`. Khi gặp 404 theo quyền, hiển thị giới hạn truy cập, đọc snapshot device; không đoán outcome của command. Admin có thể kiểm tra qua command-logs.

Voice nhận **text sau speech recognition của browser**, không upload microphone/audio:

```json
{"client_request_id":"44444444-4444-4444-8444-444444444444","text":"bật quạt"}
```

Text 1–4096 ký tự, NFC/trim, cấm control/surrogate. Nhánh `COMMAND` chứa đầy đủ Command; nhánh `ENV_STATUS` chứa LatestSensorsResponse và không tạo command log. Retry ENV_STATUS giữ snapshot cũ của request; muốn dữ liệu mới dùng GET latest. NLP UNKNOWN hoặc confidence <0.6 → 422, không chạy fallback; chỉ khi NLP không khả dụng/response sai mới dùng exact fallback. Không có trường `executed` hay thông điệp TTS dựng sẵn như mock. FE tự tạo lời đọc đúng trạng thái, chỉ nói “đã bật” khi có SUCCEEDED phù hợp.

409 voice có **hai media types**: `application/json` = `{kind:"COMMAND",command:{executed_status:"REJECTED",...}}`; `application/problem+json` = `VOICE_IN_PROGRESS`, `VOICE_INTERRUPTED`, `REQUEST_ID_CONFLICT`. Đọc body/media type trước khi chuyển thành error. `VOICE_IN_PROGRESS` chờ và kiểm tra lại identity cũ theo thao tác có chủ đích; `VOICE_INTERRUPTED` không tự chạy lại nhận diện/hành động. Các examples đầy đủ có trong contract chính thức (named examples tại 200/202/409/422).

## Settings, optimistic concurrency và Gateway

GET lấy `settings_version` rồi PATCH **chỉ các trường cấu hình backend mà người dùng muốn thay đổi**:

```json
{"expected_version":1,"away_mode":true,"automation_mode":"Suggest","temperature_threshold":32.5}
```

`expected_version` bắt buộc là integer ≥1; ít nhất một trong sáu field sau phải có; không nhận null/trường lạ. Numeric string và integer viết dạng float như `30.0` cho trường strict integer bị từ chối; JSON Schema không diễn đạt hết lexical validation này.

| Field server | Miền / ý nghĩa |
| --- | --- |
| `away_mode` | boolean: Home=false, Away=true; độc lập automation_mode |
| `automation_mode` | `Suggest` hoặc `Auto`; quyết định gợi ý/xử lý tự động theo policy |
| `temperature_threshold` | JSON number 0–50°C, bội chính xác 0.1; mock giới hạn 20–40 không phải giới hạn server |
| `confirm_override_enabled` | boolean; confirmation có tạo/extend khóa manual hay không |
| `max_sensor_age_seconds` | integer 1–3600, freshness |
| `suggestion_ttl_seconds` | integer 1–3600, áp dụng cho suggestion mới |

409 `SETTINGS_VERSION_CONFLICT`: GET lại, cho người dùng so sánh và áp dụng lại thay đổi mong muốn với version mới. **Không tự đổi expected_version rồi retry**. Nếu response PATCH thất lạc, GET đối soát giá trị/version trước. No-op hợp lệ giữ version. 200 nghĩa **đã lưu database**; `gateway_sync.status=PENDING` vẫn phải hiển thị đang chờ Gateway. `SYNCED` nghĩa đã có receipt cho `desired_gateway_version`, không chứng minh thực thi thiết bị hay âm thanh. Version cấu hình Gateway có thể khác settings_version vì không phải mọi field đều thuộc projection Gateway. Đọc lại settings sau event hoặc poll chậm để lấy `acknowledged_gateway_version`/`last_ack_at` (nullable).

`voice.language`, TTS, và các cờ hiển thị notification chỉ là **local FE preferences**. Không gửi chúng trong PATCH, không đợi backend trả chúng, không thêm migration/API. Cờ notification chỉ ảnh hưởng hiển thị, không tắt detection SECURITY/SENSOR_FAULT/GATEWAY_OFFLINE hoặc alarm backend. Home/Away và Suggest/Auto là hai control riêng. UI HOME_USER chỉ đọc cấu hình server, nhưng vẫn có thể chỉnh sở thích local của mình.

## Alerts, suggestions và nhóm recommendation

Alert gồm `alert_id,kind,source_id,status,created_at,resolved_at,version`. `kind`: SECURITY/GATEWAY_OFFLINE/SENSOR_FAULT; `status`: **ACTIVE/RESOLVED**, resolved_at nullable. Không có acknowledge/acknowledged hay `recommendation` trong Alert. Tiêu đề, mô tả, icon/severity là mapping hiển thị FE, không phải field server. Badge lấy `total` của `status=ACTIVE`, không dùng độ dài một page.

Suggestion là nghiệp vụ riêng, có `source=TEMP_RULE/RECOMMENDER`, TTL và các trạng thái `PENDING/CONFIRMED/DECLINED/EXPIRED/AUTO_DISPATCHED/SKIPPED`. Backend Recommender đã có scheduler push lịch sử mỗi 5 phút khi cấu hình; FE không tự poll/gọi dịch vụ AI. TIME_AUTOMATION chờ lịch đến hạn theo Asia/Ho_Chi_Minh; ACTION_SCENARIO xác nhận cả nhóm. Cửa và requires_confirmation vẫn cần confirmation theo policy, kể cả Auto.

POST decision nhận đúng **một giá trị không-null**: `decision=CONFIRM/DECLINE` hoặc `text` gồm “đồng ý”, “xác nhận”, “không”, “không đồng ý”, “hủy” sau normalization. Trường còn lại được bỏ hoặc null; cả hai có giá trị/cả hai rỗng → 422. Decision đã được nhận có identity là suggestion ID + quyết định đã resolve; lặp cùng quyết định trả cùng suggestion, quyết định khác → 409. Không gọi manual command rồi acknowledge như mock hiện tại.

Với nhóm, `device_id`, `intent`, `cmd_id` trên suggestion có thể **null**. Đọc `recommendation.actions[]` để hiển thị toàn bộ thiết bị/intent; payload recommendation có type, reason, score/score_metric, support_count, signal_sources, requires_confirmation, schedule nullable. `score` không phải độ tin cậy thực thi. Decision trả `commands:[{device_id,cmd_id},...]`; GET từng command được phép đọc để hiển thị kết quả **từng action**. Có examples `pending_group`, `confirmed_group` trong contract chính thức. `recommendation` và `commands` là field có default trong DTO: consumer nên hỗ trợ null/[] khi vắng; projection runtime hiện trả chúng.

CONFIRMED/AUTO_DISPATCHED không phải SUCCEEDED. Đặc biệt suggestion một action có thể CONFIRMED nhưng command REJECTED; xem `reason` và command detail. Nhóm được admission nguyên tử: một action không nhận được thì rollback cả nhóm, trả lỗi và suggestion còn PENDING. Sau admission, các command thực thi độc lập; một action thành công, action khác lỗi/UNKNOWN là kết quả có thể xảy ra. Không tự dispatch lại phần còn lại. Suggestions dùng chung trong nhà; người xác nhận đầu tiên là decided_by, retry của user khác không chuyển ownership.

`alarm_output` có thể null; nếu có thì `desired=ACTIVE/INACTIVE`, `delivery_status=PENDING/SIMULATED/UNSUPPORTED/UNKNOWN`, `hardware_verified=false`. Receipt mô phỏng không được hiển thị như “loa đã phát thật”. LED có `led_alert` riêng: ACTIVE/INACTIVE/UNKNOWN, reasons và thời hạn. Overlay an toàn không phải ordinary ON/OFF; không suy ra LED hết cảnh báo thì đã trở về OFF.

## Sensor quality, freshness và trạng thái thiết bị

Latest trả mỗi sensor với `quantities.temperature/humidity/light/door_open`. Mỗi quantity có `value`, `unit`, `source` nullable, `freshness`, `freshness_reason`, `quality`, `error` nullable. `source` gồm event_id/measured_at/received_at; `evaluated_at` và max_sensor_age_seconds dùng chung snapshot.

- Freshness: FRESH/STALE/NO_DATA/UNKNOWN; FUTURE_CLOCK_ANOMALY có thể khiến freshness UNKNOWN.
- Quality latest: VALID/MISSING/INVALID/UNKNOWN/NOT_APPLICABLE. Có thể giữ giá trị hợp lệ cũ đồng thời `error` mô tả mẫu mới lỗi; không bỏ error chỉ vì value khác null.
- Error chứa source, quality MISSING/INVALID và reason MISSING/NULL_VALUE/WRONG_TYPE/NON_FINITE/OUT_OF_RANGE/NON_INTEGER.
- History giữ quality VALID/MISSING/INVALID/NOT_APPLICABLE mỗi quantity và quality_summary VALID/PARTIAL/ALL_INVALID, `is_replay`, hai timestamp; không tự tính quality lịch sử từ tuổi hiện tại.

Hiển thị “—/chưa có dữ liệu/lỗi/cũ” và thời điểm tương ứng; không dùng `Number(null)`, không fill null bằng 0 hoặc nội suy thành bằng chứng hợp lệ. Unit server: `Cel` → °C, `%`, **`raw` cho LDR (không phải lux)**, `state` cho reed (0/1). Không đồng nhất Gateway ONLINE với sensor FRESH, hoặc sensor cửa mở với confirmed_state của servo.

Device trả `confirmed_state=ON/OFF/OPEN/CLOSED/UNKNOWN`, `last_updated`, `last_command_id`, `manual_override_until`, `last_updated_source` nullable và `led_alert` (chỉ LED có object). Dữ liệu xác nhận có thể là lịch sử khi Gateway mất kết nối. Trạng thái kết nối nằm ở GET gateways (`connection.status=ONLINE/OFFLINE/UNKNOWN`, observed_at/last_seen nullable), không có field `online` trên từng device. Không lấy thời điểm nhấn nút làm `last_updated` xác nhận.

## Query, thời gian và pagination

Datetime filter là RFC3339 có timezone và tối đa 6 chữ số phần giây; FE dùng ISO UTC `Z` là thuận tiện. `from` và `to` phải cùng có hoặc cùng bỏ; `from < to`, tối đa **7 ngày** mỗi query. Mặc định là 24 giờ trước thời điểm backend xử lý, không phải “Today” từ đầu ngày địa phương. Hai lịch sử lọc khoảng **[from,to)**; sensor theo measured_at, command theo created_at. Encode query bằng URLSearchParams (dấu `+` timezone cần escape).

| Endpoint | Query hợp lệ và pagination |
| --- | --- |
| gateways | Không nhận query/body GET |
| devices | gateway_id tùy chọn; không phân trang |
| sensors/latest | gateway_id, sensor_id tùy chọn; không phân trang |
| sensor-logs | from, to, gateway_id, sensor_id, page_size 1–1000 (default 100), order asc (default) hoặc desc. Response query chứa bộ lọc đã resolve; next_continuation nullable. Trang sau chỉ gửi `?continuation=<opaque token>`, không kèm lại bộ lọc/page_size/order. |
| command-logs | from, to, device_id, status (5 executed_status); limit 1–100 default 20, offset 0–9223372036854775807 default 0. ADMIN only. Không có source, intent, search, range, device alias. |
| alerts | status ACTIVE (default) hoặc RESOLVED; limit 1–100 default 20, offset 0–1000000 default 0. Không hỗ trợ all. |
| suggestions | status mặc định PENDING hoặc một status suggestion; limit/offset như alerts. Không hỗ trợ all. |
| users | limit 1–100 default 20, offset ≥0 default 0; Admin |

Dashboard/command/suggestion/alert query từ chối field lạ, lặp field, body GET. Không gửi `status=all`, `range=today`, `source=voice`. Muốn xem cả hai trạng thái alert, dùng hai tập query phân trang riêng rồi merge/dedup theo alert_id; không coi một page là toàn bộ dữ liệu. Đối với users, router hiện chỉ đọc limit/offset; client vẫn chỉ nên gửi các field được công bố.

Sensor cursor v2 ràng buộc user, catalog, filter, page_size, order và revision fence. Cursor v1 hiện hành vẫn được đọc theo asc, lượt tiếp theo phát v2; không tự hết hạn. Append mỗi page một lần; token lỗi/tamper/sai user → 422, bắt đầu query mới. Dữ liệu mới/replay tới sau fence chỉ xuất hiện trong lượt query mới. History sensor sắp cả ba khóa measured_at, gateway_id, event_id theo order đã chọn; mặc định tăng dần. Timestamp trùng vẫn có thứ tự ổn định. Command sắp created_at/cmd_id giảm dần; alerts/suggestions created_at/ID giảm dần; users created_at/user_id tăng dần. Offset pages không có fence, có thể dịch khi dữ liệu đổi: reset/refresh và dedup khi cần. Không gửi integer dạng số thực/scientific notation trong query.

Chart dùng endpoint bên dưới; CSV vẫn là xử lý FE từ các event thô đã đọc, không có endpoint export. “Today” phải tính đầu ngày người dùng rồi chuyển UTC; “30 ngày/all time” của command mock không được gửi trực tiếp. Nếu muốn duyệt nhiều cửa sổ ≤7 ngày, FE cần quản lý từng cửa sổ/page và ghi rõ giới hạn dữ liệu; source/intent/search chỉ lọc trên dữ liệu đã tải, không giả lập tìm kiếm server toàn bộ lịch sử.

## Chart API và chu kỳ refresh

`GET /api/v1/sensor-history/chart?from=2026-11-24T03:00:00Z&to=2026-11-24T14:00:00Z&sensor_id=dht-01&point_count=11`. `from`, `to`, `sensor_id` bắt buộc. Timestamp phải có timezone, tối đa microsecond, được chuẩn hóa UTC; khoảng `[from,to)` dương và tối đa 7 ngày. `point_count` chỉ nhận 11, 13, 15, mặc định 13; decimal digits, không dấu/float/exponent. Field lạ/lặp/body GET bị từ chối sau admission/auth. Sensor không biết hoặc REED → 422 `VALIDATION_ERROR`, field `sensor_id`.

FE tính đầu ngày theo `Asia/Ho_Chi_Minh` rồi gửi UTC: đầu ngày 24/11 là `2026-11-23T17:00:00Z`. Backend không đổi khoảng FE yêu cầu. Gọi riêng DHT11 và LDR; tải DHT11 trước là lựa chọn FE, không cần protocol Gateway mới.

Response `{query:{from,to,sensor_id,point_count},series:[{sensor_id,sensor_type,quantity,unit,points}]}`. DHT11 có hai series theo thứ tự temperature/Cel, humidity/%; LDR có light/raw theo catalog. Không gắn nhãn lux. Mỗi series luôn đúng point_count, kể cả rỗng.

Mỗi point gồm bucket_at, measured_at, value, quality, sample_count. Chia đều khoảng thành N bucket trái đóng/phải mở, bucket_at là tâm. Theo từng quantity, SQL chọn mẫu VALID gần tâm nhất, hòa thì measured_at sớm hơn rồi gateway_id/event_id tăng dần. Giữ đúng giá trị và thời điểm mẫu thật; không nội suy/trung bình. Count và lựa chọn cùng một SQL snapshot PostgreSQL. Sample_count đếm mẫu VALID của riêng quantity; DHT11 hỏng một quantity vẫn giữ quantity kia. Bucket rỗng trả `quality=NO_DATA`, `value=null`, `measured_at=null`, `sample_count=0`; không đổi INVALID/null thành 0. Tâm hiển thị làm tròn microsecond gần nhất, ties-to-even, nhưng chọn mẫu dùng tâm chính xác chưa làm tròn.

[Hai response DHT11/LDR đầy đủ 11 điểm](examples/sensor-chart-responses.json) và named examples trong OpenAPI là contract để FE sử dụng. Ví dụ một point có dữ liệu và một gap (trích, không phải toàn response):

```json
[
  {"bucket_at":"2026-11-24T03:30:00Z","measured_at":"2026-11-24T03:29:00Z","value":26.5,"quality":"VALID","sample_count":2},
  {"bucket_at":"2026-11-24T04:30:00Z","measured_at":null,"value":null,"quality":"NO_DATA","sample_count":0}
]
```

Chart và logs cùng quota reads/user 120/60s; hai chart mỗi 30 giây dùng khoảng 4 reads/phút, chưa tính dashboard/command reads và các tab khác. WebSocket chỉ đánh dấu dirty; refresh tối thiểu 30 giây/lần, tránh request trùng cùng sensor/range/point_count và response cũ ghi đè range mới. Giữ chart hiện có trong lúc tải. DHT11/LDR/logs độc lập. Không tải lại toàn bộ pages logs theo chu kỳ: giữ lượt cursor hiện tại, báo có dữ liệu mới hoặc bắt đầu lượt mới với `order=desc&page_size=100`. Trang sau chỉ continuation. Khi 429, chờ Retry-After; không replay hàng đợi refresh bị chặn, không tăng quota.

## Lỗi và Retry-After

Problem dùng `application/problem+json`: `{type,title,status,detail,instance,code,request_id,errors?}`; errors nếu có gồm `{field,code}`. Nhánh manual command 409 bổ sung `cmd_id` required nullable. Không parse theo `error.message` của mock; giữ HTTP status, code, request_id, errors và Retry-After trong lớp API FE. Không log Authorization/password/text nhạy cảm khi chẩn đoán.

400 INVALID_JSON: sửa JSON. 422: sửa field/query hoặc giải thích lỗi nhận diện. 404 command có thể là quyền ownership. 409 phân nhánh theo code (identity, version, suggestion hay admission), không dùng retry chung. 503 SETUP_REQUIRED/DATA_INTEGRITY_ERROR/STORAGE_UNAVAILABLE/CONFIGURATION_ERROR/ABUSE_CONTROL_UNAVAILABLE cần xử lý vận hành; 500 không được suy ra write chưa commit.

Quota trượt 60s: global IP 300, login IP 10, reads/user 120, writes/user 20; nhiều tab/session cùng user chia quota. Admission/authorization chạy trước validation, nên 429/401/403 có thể xuất hiện trước lỗi body. 429 RATE_LIMITED luôn có `Retry-After` số giây nguyên; 503 COMMAND_CAPACITY_UNAVAILABLE cũng có Retry-After theo response contract. Header này được CORS expose. Countdown/backoff cho lần thử tiếp theo, không tự replay write hoặc tăng expected_version. Lỗi và các success snapshot hiện dùng `Cache-Control: no-store`.

## WebSocket

Endpoint browser: `ws://127.0.0.1:8000/api/v1/events` (triển khai HTTPS dùng WSS). Origin phải khớp chính xác một giá trị trong `CORS_ORIGINS`; không nhận thiếu Origin, origin lạ hoặc **bất kỳ query string nào**. Browser tự gửi Origin; WebSocket browser không có custom Authorization header. Trong 5 giây sau mở kết nối, gửi frame duy nhất:

```json
{"type":"authenticate","access_token":"<IN_MEMORY_SESSION_TOKEN>"}
```

Server trả `{"type":"ready","resync_required":true,"event_types":[...]}` và mặc định subscribe đủ bảy loại. Có thể thay tập subscription bằng:

```json
{"type":"subscribe","event_types":["sensor.updated","device.updated","command.updated","settings.updated","suggestion.updated","alert.updated","gateway.connection_changed"]}
```

Server trả `{"type":"subscribed","resync_required":true}`. Event envelope:

```json
{"event_id":"11111111-1111-4111-8111-111111111111:1","type":"command.updated","occurred_at":"2026-11-23T03:00:00+00:00","resource_id":"22222222-2222-4222-8222-222222222222","resource_version":2,"data":{"refresh":true}}
```

resource_version có thể null. event_id là epoch của process + sequence; không phải replay cursor. Sequence có thể khuyết do filter/ownership, không được coi mọi khoảng trống là mất event.

| Event | Snapshot cần invalidation/read lại |
| --- | --- |
| sensor.updated | latest; history query mới nếu cần thấy mẫu mới |
| gateway.connection_changed | gateways, và các snapshot phụ thuộc liveness/freshness đang hiển thị |
| device.updated | devices |
| command.updated | detail cmd_id; command-logs nếu Admin; devices khi cần |
| settings.updated | system-settings; freshness/nhãn UI phụ thuộc settings |
| suggestion.updated | các page suggestions đang mở |
| alert.updated | alerts/total badge và alarm_output |

Đăng ký handler **trước** GET snapshot. Nếu event tới trong lúc GET, đánh dấu dirty; chart chỉ lấy snapshot mới ở chu kỳ ít nhất 30 giây sau, không phát request trùng. Các snapshot khác gộp invalidation theo nhu cầu màn hình. Gộp/debounce invalidations để không vượt quota. Event không chứa state đầy đủ và publication best effort; reconnect/ready/đổi subscription luôn resync HTTP. Thực hiện refresh khi focus hoặc poll chậm phù hợp để bắt cả chuyển STALE theo thời gian và event bỏ lỡ. Không tự gửi command vì event bị mất.

Server gửi `{"type":"ping"}` mỗi 20 giây; trả đúng `{"type":"pong"}` trong 10 giây. Đây là JSON heartbeat ứng dụng. Frame text JSON object ≤16 KiB; giới hạn 32 kết nối tổng, 2/user, queue 64/subscriber. Kiểm session lại mỗi 5 giây và trước gửi event; logout thu hồi socket. command.updated chỉ owner hoặc ADMIN. Đóng 1008: phiên/protocol/origin/heartbeat không hợp lệ (quá giới hạn user cũng có thể 1008); 1013: quá tải/queue overflow, cần backoff và resync; 1011: service unavailable. Reconnect chỉ khi còn session hợp lệ, không loop nhanh; lỗi trước accept có thể hiện dưới dạng lỗi handshake thay vì close frame. Không đưa token vào URL trong bất kỳ trường hợp nào.

## CORS và URL phía FE

Backend `CORS_ORIGINS` là JSON array các **origin FE**, ví dụ `["http://localhost:5173","http://127.0.0.1:5173"]`; hai hostname khác nhau. Không wildcard, path hay slash cuối. HTTP cho GET/POST/PATCH, headers Authorization/Content-Type, expose Retry-After, không cookie credentials. Cùng allowlist được WebSocket kiểm tra độc lập; cấu hình CORS HTTP không tự xác thực socket.

Cấu hình Frontend hiện tại: đặt `VITE_API_BASE_URL=http://127.0.0.1:8000` (origin, không thêm `/api/v1` vì endpoint constants đã có prefix). Backend mode dùng `VITE_USE_MOCK_API=false`; Auth endpoints được API client cho phép mặc định, còn các nhóm chức năng cần feature flag riêng. Realtime service hiện tự đổi `http/https` thành `ws/wss` và nối `/api/v1/events` từ `VITE_API_BASE_URL`; không cần biến WebSocket URL riêng. Chỉ bật flag sau khi kiểm thử adapter/service và browser flow tương ứng. Không đưa Gateway/AI credential vào biến `VITE_*`—xem [Frontend README](../../frontend/README.md) và [Integration Status](../../frontend/INTEGRATION-STATUS.md) để biết danh sách flag hiện hành.

Triển khai sau: backend origin `https://<BACKEND_HOST>`, FE origin `https://<FRONTEND_HOST>`, event URL `wss://<BACKEND_HOST>/api/v1/events`; thay placeholder bằng cấu hình thật sau này. Chưa cần cloud URL/Vercel domain để kiểm thử local; chưa có deploy trong gói bàn giao.
