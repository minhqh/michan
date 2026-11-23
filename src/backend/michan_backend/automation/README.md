# Automation: rule nhiệt độ và suggestion

Module dùng telemetry mới để tạo gợi ý bật quạt hoặc nhận command tự động, quản lý quyết định và TTL của suggestion. Recommender push mỗi 5 phút, lưu lịch tương lai và scenario xác nhận nhóm; xem [contract tích hợp AI](../../../../docs/BACKEND_AI_INTEGRATION.md). Không có API lịch sử riêng cho AI. TEMP_RULE giữ identity theo event cũ.

## Cấu trúc, caller và dữ liệu

```text
automation/
├── service.py     # AutomationService: ingest, suggest, allowed, expire, decide
├── router.py      # GET suggestions, POST decision và text context
├── schemas.py     # DTO/status
└── models.py      # Suggestion, FlowWatermark
```

GatewayAdapter gọi ingest sau auth/current-connection gate. Ingest dùng dashboard.ingestion, AlertService và CommandRuntime trong một transaction. HTTP router xét admission/auth rồi chạy service trong threadpool. Timer Gateway hoặc task expiry HTTP-only gọi expire/sweep_expired; không có vòng quét sensor định kỳ để chạy rule.

Bảng suggestions ở [0004](../../migrations/versions/0004_core_flows.py) giữ suggestion_id UUID, source, trigger_key, device_id, intent, created_at/expires_at, status/version, decided_by/at, cmd_id và reason. FK nối device/user/command; cmd_id unique; tuple (source,trigger_key,device_id,intent) unique. expires_at > created_at và version >=1. Không có request ID riêng cho decision: trạng thái của suggestion là điểm tuần tự hóa quyết định.

flow_watermarks có PK source_id dạng sensor_id:quantity và measured_at. Đây là mốc đã xét bền, tách khỏi pointer current/error của dashboard. Suggestions/watermark tồn tại qua restart; timer khởi động lại và materialize expiry còn tồn. Callback/resource reservation chỉ nằm trong RAM.

## Telemetry nào được dùng

Primitive dashboard nhận/lưu event, phân loại quantity rồi thêm `current_samples` trong session cho các quantity đủ điều kiện đổi current/error. Automation chỉ xử lý tiếp khi disposition=ACCEPTED; duplicate rollback no-op, conflict/validation diagnostic không kích rule.

Mẫu phải live (is_replay=false), FRESH tại received_at và measured_at lớn hơn current hợp lệ của quantity (hoặc chưa có current), theo [dashboard](../dashboard/README.md). Sau đó automation kiểm thêm ở thời điểm xử lý: `0 <= now - measured_at <= max_sensor_age_seconds`. Mẫu vừa nằm trong dung sai tương lai 2 giây của dashboard vẫn không chạy rule/alert nếu tuổi âm. Queue chậm cũng có thể làm mẫu hết hạn ở bước này dù đã cập nhật current.

Với mỗi current_sample, nếu measured_at <= watermark thì bỏ qua; nếu lớn hơn thì cập nhật watermark và gọi alerts.sensor, kể cả quantity INVALID/MISSING. Watermark chỉ tiến trong transaction đã commit. Ví dụ error t12 rồi value t11 có thể thay pointer dashboard khi current cũ ở t10, nhưng watermark t12 ngăn t11 tác động lại rule/alert. Dashboard vẫn áp dụng quy tắc pointer riêng, không có error watermark.

Mẫu replay/stale/cũ không tạo hoặc resolve sensor/security alert. Việc không nhận thêm mẫu không tự tạo SENSOR_FAULT; lỗi dữ liệu và mất freshness là hai điều kiện khác nhau.

## Rule nhiệt độ và chế độ hoạt động

Rule hiện tại là quy tắc ngưỡng, không phải model học máy hoặc bộ điều khiển hysteresis:

1. Quantity là temperature, quality VALID.
2. So Decimal(value_text) với temperature_threshold_tenths/10; chỉ `temperature > threshold` kích hoạt. Đơn vị °C, default threshold 32, bước cấu hình 0,1.
3. Xét từng device type FAN trong catalog: phải có confirmed observation OFF, không active_cmd_id và không manual override còn hiệu lực.
4. Gọi suggest với intent TURN_ON_FAN, source TEMP_RULE, trigger=gateway_id:event_id.

Ở đúng 32°C với threshold 32 không tạo gợi ý; 32,1°C có thể tạo khi các điều kiện còn lại đạt. FAN UNKNOWN/ON không được suy thành OFF. Rule không tự tắt quạt khi nhiệt độ giảm và không tự mở cửa/bật đèn. Nếu nhiều quạt OFF, vòng ingest có thể xét từng quạt; nhánh Auto còn có điều kiện snapshot nhiệt độ duy nhất phía dưới.

`suggest` kiểm source/intent/device type, tìm tuple trigger đã có rồi áp cooldown: cùng source/device/intent còn expires_at > now trả row cũ, bất kể status đã DECLINED/CONFIRMED/SKIPPED. Không kéo dài hạn khi có mẫu mới. Hết hạn cooldown cho phép trigger mới; cùng trigger cũ vẫn trả identity cũ vĩnh viễn.

Suggestion mới lấy TTL hiện hành (default 60 giây, cấu hình 1 tới 3600), PENDING/version=1. Trong Suggest mode chỉ lưu gợi ý. Trong Auto, intent không phải cửa được xét allowed rồi admit:

- Policy không đạt: SKIPPED/POLICY_BLOCKED, không command.
- Hết semaphore capacity: SKIPPED/COMMAND_CAPACITY_UNAVAILABLE, không command.
- Admission tạo REJECTED: SKIPPED kèm cmd_id/reason.
- Accepted: AUTO_DISPATCHED kèm cmd_id; vẫn phải đợi command result.

Các nhánh Auto kết thúc bước tạo với version=2. Door intent OPEN_DOOR/CLOSE_DOOR luôn giữ PENDING chờ người dùng, kể cả mode Auto.

```mermaid
sequenceDiagram
    participant G as GatewayAdapter
    participant A as AutomationService
    participant D as dashboard.ingestion
    participant DB as Database
    participant AL as AlertService
    participant C as CommandService
    G->>A: ingest(attempt) dưới current business gate
    A->>C: commit callback
    C->>DB: Authority và mutation guard
    A->>D: ingest trong cùng session
    D->>DB: Event/quantity/current/diagnostic và changes
    alt ACCEPTED và current_sample đủ tuổi, vượt watermark
        A->>DB: Tiến watermark
        A->>AL: sensor(quantity, settings)
        AL->>DB: Alert/alarm thay đổi nếu cần
        opt Temperature nóng, fan OFF và không bị chặn
            A->>DB: Dedup/cooldown rồi tạo suggestion
            alt Suggest hoặc intent cửa
                A->>DB: Giữ PENDING
            else Auto và allowed
                A->>C: admit TEMP_RULE, không gia hạn override
                C->>DB: Command/control/dispatch
            end
        end
    end
    C->>DB: COMMIT tất cả
    C->>C: Publish changes và enqueue command nếu accepted
    A-->>G: Ingestion result
```

Nếu mutation lỗi, telemetry và quyết định cùng rollback; không gọi socket/NLP trong callback. Result ACCEPTED trả sau commit. Direct DashboardService.ingest không gọi automation; caller dùng sai đường này sẽ chỉ có dashboard data.

## Policy Auto và thời điểm kiểm lại

`allowed` đọc settings, confirmed observation và manual lock hiện tại. Nó yêu cầu mode Auto, state đã xác nhận ON/OFF, khác target, không khóa và không intent cửa. `temperature` đọc latest, yêu cầu đúng một quantity temperature áp dụng trong toàn catalog, quality VALID, freshness FRESH và error=null.

Với TEMP_RULE, nhiệt độ phải lớn hơn ngưỡng, fan OFF và intent TURN_ON_FAN. Với RECOMMENDER tự động tắt quạt, chỉ cho khi nhiệt độ duy nhất hợp lệ/fresh và `temperature <= threshold`. Các recommendation ON/OFF cho FAN/LED khác qua policy trạng thái/lock; LED priority nằm tại admission/dispatch. Lịch gọi AI không thực thi TIME_AUTOMATION ngay; timer lịch mới gọi policy lúc đến hạn.

`ExecutionService.start_dispatch` gọi allowed lại cho approval_mode=AUTOMATIC trước marker. RECOMMENDER đã CONFIRMED dùng ưu tiên Manual và wire SUGGESTION_CONFIRM; command_source trong DB vẫn RECOMMENDER. PENDING/UNKNOWN vẫn chặn manual mới; “manual ưu tiên” không hủy command bất định.

## Suggestion state machine và decision

```mermaid
stateDiagram-v2
    [*] --> PENDING: Suggest hoặc intent cửa
    [*] --> AUTO_DISPATCHED: Auto admission accepted
    [*] --> SKIPPED: Auto policy hoặc admission từ chối
    PENDING --> CONFIRMED: CONFIRM và commit quyết định/command
    PENDING --> DECLINED: DECLINE
    PENDING --> EXPIRED: now >= expires_at, sweep hoặc list
    CONFIRMED --> CONFIRMED: Retry CONFIRM, no-op
    DECLINED --> DECLINED: Retry DECLINE, no-op
```

Decision chạy qua commands.commit với authority/guard, xác thực lại user rồi đọc row. Không có owner riêng của suggestion: cả HOME_USER và ADMIN đều có thể quyết định. ID không có trả 404. Cùng quyết định đã terminal CONFIRMED/DECLINED trả no-op ngay, kể cả sau expires_at; quyết định khác hoặc trạng thái Auto/Skipped trả 409 conflict.

Nếu PENDING đã tới hạn hoặc EXPIRED, trả SUGGESTION_EXPIRED. Nhánh decision này ném lỗi và rollback, không tự persist EXPIRED; timer/list sẽ materialize sau. `expire` chuyển PENDING có expires_at <= now sang EXPIRED/version+1. `sweep_expired` no-op nếu không có row; timer khoảng 1 giây không thay kiểm deadline chính xác tại decision.

CONFIRM gọi admit với approval_mode=CONFIRMED, source RECOMMENDER cho gợi ý AI hoặc SUGGESTION_CONFIRM cho TEMP_RULE, user_id người quyết định, recognition_source=CONTEXT và suggestion_id. Đọc confirm_override_enabled ngay lúc quyết định: true gia hạn manual lock theo quy tắc 30 phút; false giữ hạn đang có. Row suggestion thành CONFIRMED, lưu commands/reason/actor/time và tăng version cùng command transaction; cmd_id cấp ngoài chỉ có cho một action. Với gợi ý một action, admission REJECTED vẫn hoàn tất quyết định và retry trả cùng receipt. Với nhóm, bất kỳ action nào bị từ chối đều rollback toàn bộ admission; suggestion còn PENDING. Lỗi như hết capacity cũng rollback.

Điểm khác với Auto: `decide` không gọi allowed, không kiểm lại nhiệt độ/freshness/mode hoặc chặn bởi manual lock của Auto. Nó coi CONFIRM là hành động của người dùng, chỉ qua common admission (connection/control/active slot/LED) và setting khóa. Vì vậy nhiệt độ đã giảm không tự làm CONFIRM hết hiệu lực trước TTL. Code hiện không có bước tự rút suggestion cũ khi đổi settings; cần hiểu giới hạn này khi hiển thị và xác nhận gợi ý trên UI.

Hai quyết định đồng thời được guard tuần tự hóa. Người vào sau thấy state đã đổi: cùng quyết định no-op, khác quyết định conflict. Migration 0005 dùng unique (suggestion_id, device_id), tối đa một command cho mỗi thiết bị trong một suggestion; test rollback kiểm row suggestion, toàn bộ commands và reservations.

## Giao diện và ví dụ

| HTTP | Quyền/đầu vào | Kết quả/lỗi |
| --- | --- | --- |
| GET /api/v1/suggestions | HOME_USER/ADMIN; status, limit, offset | 200 list; có write transaction để expire trước khi đọc |
| POST /api/v1/suggestions/{suggestion_id}/decision | HOME_USER/ADMIN; UUID, không query; một dạng decision hoặc text | 200 SuggestionDTO; 404 ID, 409 expired/conflict, 422 input |

Status gồm PENDING (default), CONFIRMED, DECLINED, EXPIRED, AUTO_DISPATCHED, SKIPPED. Limit mặc định 20, từ 1 tới 100; offset mặc định 0, tối đa 1.000.000. Query lạ/lặp và GET body bị từ chối. Sắp created_at DESC, suggestion_id DESC; offset không cố định tập kết quả xuyên trang. Mọi endpoint còn có lỗi auth/quota/storage chung và no-store.

Body decision giả:

```json
{"decision":"CONFIRM"}
```

Hoặc text context, vẫn phải có suggestion_id trên path:

```json
{"text":"không đồng ý"}
```

Normalize dùng NFC/lowercase/dấu câu/whitespace của voice. “đồng ý”, “xác nhận” thành CONFIRM; “không”, “không đồng ý”, “hủy” thành DECLINE. Không gọi NLP và không suy suggestion từ câu nói tự do. Model yêu cầu đúng một giá trị không null trong decision/text, cấm extra field.

## Vận hành và kiểm chứng

| Cơ chế | Mục đích | File/symbol |
| --- | --- | --- |
| current_samples + watermark | Chỉ tác động từ mẫu mới đủ tuổi, giữ qua restart | [service.py](service.py), `ingest`; [models.py](models.py), `FlowWatermark` |
| Ngưỡng Decimal | So nhiệt độ chính xác với integer tenths settings | `ingest/temperature/allowed` |
| Unique trigger + TTL cooldown | Giữ identity và hạn chế gợi ý lặp | `suggest`, `Suggestion` |
| Guard và linked command | Quyết định nguyên tử, tối đa một command | `decide`, [commands](../commands/README.md) |
| Materialized expiry | Persist trạng thái hết hạn và phát event | `expire/sweep_expired/read` |

[Core flows](../../tests/integration/test_core_flows.py), core security và core transport kiểm regression rule/command. [Recommender](../../tests/integration/test_recommender.py) kiểm lịch/cooldown/history; [loopback thật](../../tests/integration/test_real_ai_loopback.py) mở hai service/process với model hiện có và peer Gateway mô phỏng.

Không thấy suggestion thì kiểm đúng ingress, current_samples, tuổi lúc xử lý, watermark, nhiệt độ, confirmed fan OFF, active command, override và cooldown. PENDING biến mất khỏi list có thể đã EXPIRED/CONFIRMED, hãy lọc status tương ứng. AUTO_DISPATCHED/CONFIRMED phải tra cmd_id; không hiển thị “đã bật” chỉ theo suggestion status. [Events](../events/README.md) phát suggestion.updated sau commit, nhưng FE vẫn cần resync HTTP khi reconnect.
