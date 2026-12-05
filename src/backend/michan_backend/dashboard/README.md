# `dashboard`: tiếp nhận và đọc dữ liệu quan sát

Dashboard phục vụ `HOME_USER/ADMIN` xem catalog Gateway/thiết bị, giá trị cảm biến hợp lệ gần nhất và lịch sử thô. Luồng ghi đến từ CLI provisioning, telemetry qua automation và evidence command được transport tin cậy gọi; HTTP chỉ có bốn GET. Không có HTTP ingest, API sửa catalog, command điều khiển, moving average, Kalman filter, nội suy hay ML trong module này.

Ba loại thông tin độc lập: connection là bằng chứng kết nối Gateway; confirmed state là trạng thái thiết bị từ nguồn xác nhận; freshness/quality là độ mới/chất lượng của từng đại lượng đo. Gateway `ONLINE` không làm mẫu cũ thành `FRESH`; telemetry nhiệt độ/cửa từ không xác nhận servo đã mở.

## Cấu trúc và quan hệ

```text
dashboard/
├── router.py              # bốn GET, admission trước parse
├── schemas.py             # DTO và parser query
├── service.py             # DashboardService: auth/session/transaction
├── repository.py          # readiness, SQL đọc/ghi và constraint liên module
├── models.py              # catalog, events, quantities, current, observations
├── provisioning.py        # validate toàn manifest, chuẩn hóa thứ tự
├── canonical.py           # JSON strict, số/timestamp/ID, so sánh có tag
├── ingestion.py           # prepare_ingestion và ingest trong guard
├── domain.py              # classify, freshness, validate_observation
├── snapshot.py            # ghép current/error từng đại lượng
├── history.py             # resolve cursor, dựng history response
├── continuation.py        # ký/kiểm token HMAC
├── responses.py           # JSON number chính xác từ Decimal
├── ports.py               # TelemetryEvent, observation/connection interfaces
└── connection_memory.py   # nguồn connection trong RAM khi không có transport
```

[`DashboardService`](service.py) gọi [identity](../identity/README.md) để kiểm phiên và dùng [common](../common/README.md) cho clock/transaction/lỗi. Readiness đi qua `system_settings.repository.read_snapshot`; `max_sensor_age_seconds` là settings hiện tại. [`GatewayAdapter`](../gateway/adapter.py) gọi ingress sau xác thực Gateway; [`main.create_app`](../main.py) nối adapter vào observation port khi cấu hình credential. Các hàm `trusted_*` là bypass auth nội bộ, không được dùng bởi router HTTP.

[`repository.readiness`](repository.py) gọi `commands.repository.validate_controls`; provisioning tạo DeviceControl và observation dùng control/ledger chung. [Commands](../commands/README.md) đã có HTTP router, dispatch và evidence qua Gateway v2/v3. `CommandRuntime.recover` gọi readiness khi transport khởi động hoặc producer nhận lệnh; không phát lại execution khi restart.

Ingress runtime là `GatewayAdapter.ingest -> AutomationService.ingest -> dashboard.ingestion.ingest`. `DashboardService.ingest/ingest_prepared` vẫn là đường nội bộ chỉ ghi dashboard, không tự chạy rule/alert. Khi tích hợp phải chọn đúng caller; một test gọi trực tiếp dashboard không chứng minh automation đã chạy.

## Dữ liệu bền vững và trong RAM

Trong bảng, PK là khóa chính, FK là khóa ngoại. Constraint là ràng buộc DB kiểm khi ghi; invariant là điều kiện dữ liệu mà model/repository yêu cầu luôn đúng.

| Bảng / model | Khóa, quan hệ và ý nghĩa |
| --- | --- |
| `dashboard_catalog` / `DashboardCatalog` | Singleton `catalog_key=1`; marker chưa provision có metadata null. Khi ready có `catalog_id`, `manifest_version=1`, canonical manifest, SHA-256 fingerprint, `cursor_key` 32 byte và thời điểm provision. |
| `dashboard_gateways` / `DashboardGateway` | PK `gateway_id`, FK catalog, unique catalog key: một Gateway cho catalog. |
| `dashboard_devices` / `DashboardDevice` | PK `device_id`, FK Gateway; loại `FAN/SERVO/LED`; unique `(gateway_id,device_id)`. |
| `dashboard_sensors` / `DashboardSensor` | PK `sensor_id`, FK Gateway; `DHT11/LDR/REED`; unique `(gateway_id,sensor_id)`. |
| `dashboard_quantity_definitions` / `QuantityDefinition` | PK `(sensor_id,quantity)`; unit/kind/min/max. Min/max là text số thập phân chuẩn hóa. |
| `sensor_events` / `SensorEvent` | PK `(gateway_id,event_id)`, FK `(gateway_id,sensor_id)`; metadata đo/nhận/replay, canonical content v1, quality summary, unique `ingest_revision>0`. Một event là một phần tử history. |
| `sensor_event_quantities` / `SensorEventQuantity` | PK `(gateway_id,event_id,quantity)`, FK event; `VALID` yêu cầu value text khác null/reason null; `MISSING/INVALID` yêu cầu value null/reason có giá trị. |
| `sensor_quantity_current` / `SensorQuantityCurrent` | PK `(sensor_id,quantity)`; FK definition; hai cặp pointer tới quantity của event: `current_*` cho giá trị hợp lệ, `error_*` cho lỗi. Mỗi cặp cùng null hoặc cùng có giá trị. |
| `telemetry_diagnostics` / `TelemetryDiagnostic` | PK attempt UUID; loại lỗi, received time, ID hợp lệ liên kết được và JSON path/reason. Không lưu raw packet trong diagnostic. |
| `device_confirmed_observations` / `DeviceConfirmedObservation` | PK/FK device; state, observed time, source revision/kind/time source, command ID và hạn override. Không có row nghĩa là chưa xác nhận. |
| `gateway_last_seen` / `GatewayLastSeen` | PK/FK Gateway, mốc UTC quan sát đã lưu; không chứa cờ online bền vững. |

Model/constraint ở [`models.py`](models.py); migration nền ở [0002](../../migrations/versions/0002_dashboard.py), observation/control hiện tại còn chịu [0003](../../migrations/versions/0003_device_control.py). Head kiểm tương thích là [0004_core_flows](../../migrations/versions/0004_core_flows.py), có thêm watermark cho rule/alert. ID dùng collation `BINARY`/`C` để thứ tự rõ trên hai engine. Service kiểm thêm tính đầy đủ catalog/pointer/quan hệ/quality, không chỉ dựa vào FK.

```mermaid
erDiagram
    DASHBOARD_CATALOG ||--|| DASHBOARD_GATEWAYS : registers
    DASHBOARD_GATEWAYS ||--o{ DASHBOARD_DEVICES : owns
    DASHBOARD_GATEWAYS ||--o{ DASHBOARD_SENSORS : owns
    DASHBOARD_SENSORS ||--|{ QUANTITY_DEFINITIONS : defines
    DASHBOARD_SENSORS ||--o{ SENSOR_EVENTS : produces
    SENSOR_EVENTS ||--|{ SENSOR_EVENT_QUANTITIES : contains
    QUANTITY_DEFINITIONS ||--|| SENSOR_QUANTITY_CURRENT : tracks
    SENSOR_EVENT_QUANTITIES o|--o{ SENSOR_QUANTITY_CURRENT : current_or_error
    DASHBOARD_DEVICES ||--o| DEVICE_CONFIRMED_OBSERVATIONS : confirms
```

Sơ đồ rút gọn dùng tên khái niệm; tên bảng SQL đầy đủ ở bảng trên. Connection status, context/epoch, heartbeat deadline, pending last_seen và queue nằm trong RAM. Catalog/cursor key/event/dedup/current/error/diagnostic/confirmed observation/last_seen đã commit nằm trong DB.

## Provisioning catalog: đầu vào của người triển khai

[`cli.main`](../cli.py) đọc file bằng `strict_json`, gọi [`DashboardService.provision`](service.py); không qua HTTP auth/quota. Quyền là quyền vận hành CLI/DB. Điều kiện: migration head hiện tại, bootstrap identity/settings thành công, Gateway ID manifest khớp cấu hình.

[`provisioning.validate`](provisioning.py) yêu cầu đủ và đúng field; kiểm ID, name, loại, quan hệ, trùng ID và tập đại lượng. ID giữ nguyên hoa/thường/Unicode, không trim; 1 tới 64 ký tự cho Gateway, 1 tới 128 cho device/sensor/event, cấm edge whitespace, control/surrogate. Name 1 tới 128 ký tự, cấm NUL/surrogate, không tự trim. Manifest `schema_version` có giá trị số 1, nên `1.0` được chuẩn hóa về 1; boolean/string bị từ chối. Điều này khác telemetry cần integer token 1.

| Sensor | Đại lượng bắt buộc | Unit / kind / domain |
| --- | --- | --- |
| DHT11 | `temperature`, `humidity` | `Cel`, `%`; kind `number`; min/max hữu hạn do manifest khai báo, min≤max |
| LDR | `light` | `raw`, kind `integer`, miền đúng `[0,1023]` |
| REED | `door_open` | `state`, kind `integer`, miền đúng `[0,1]`; số 0/1, không JSON boolean |

[Manifest mẫu](../../contracts/examples/dashboard-provisioning.mock.json) dùng nhiệt độ `[-20,80]` và độ ẩm `[0,100]`; đây là miền mock, không phải cam kết độ chính xác/miền vật lý DHT11. Schema ở [`dashboard-provisioning.schema.json`](../../contracts/dashboard-provisioning.schema.json).

Sau validate, các list device/sensor/quantity được sort theo ID/tên quantity, rồi `canonical` toàn manifest. Trong guard, `readiness(allow_empty=True)` kiểm DB: nếu đã provision thì cùng nội dung trả `NO_CHANGE`, khác bất kỳ tên/miền/loại/ID trả `CATALOG_CONFLICT`, cả hai rollback no-op. Lần đầu tạo UUID catalog, fingerprint, key ngẫu nhiên 32 byte, registry, pointer rỗng và `DeviceControl` cho từng device trong cùng transaction. Không sinh sample/confirmed state. Danh sách devices/sensors rỗng được phép; catalog vẫn có một Gateway.

CLI exit 0 cho `CREATED/NO_CHANGE`, 1 cho conflict/lỗi nghiệp vụ, 2 cho input sai. Lặp manifest chỉ đổi thứ tự list vẫn no-op, giữ catalog ID và signing key. Không có đường tự cập nhật/thay catalog trong feature; `SETUP_REQUIRED` khác `DATA_INTEGRITY_ERROR`, không tự seed lại khi GET. Lệnh theo đúng thứ tự ở [README package](../README.md).

## Luồng tiếp nhận telemetry

Primitive ghi là `ingestion.ingest(session, attempt, gateway_id)`. `DashboardService.ingest(payload)` và `ingest_prepared(attempt)` tự mở guarded transaction cho caller nội bộ; runtime Gateway dùng `AutomationService.ingest` để ghép rule/alert trong cùng transaction, không phải HTTP endpoint. Bản tin nội bộ có đúng bảy field: `schema_version`, `gateway_id`, `event_id`, `sensor_id`, `measured_at`, `is_replay`, `measurements`. WebSocket thêm `type:"telemetry.event"`; router transport kiểm direction/Gateway ID, bỏ field `type` và chuyển schema_version đã thương lượng về 1 cho ingress dashboard; không bỏ các field lạ khác.

```mermaid
flowchart TD
    W[Gateway WebSocket: auth và current connection] --> P[protocol.parse và rate admission]
    P --> V[validate_direction, bỏ type]
    V --> Q[Scheduler submit_prepared: giữ received_at lúc đọc frame]
    I[Trusted internal ingest] --> IR[prepare_ingestion của caller nội bộ]
    Q --> R
    R[prepare_ingestion] --> G[Adapter business gate nếu qua WebSocket]
    IR --> T
    G --> T[write_transaction: lấy mutation guard]
    T --> B[readiness catalog, settings và controls]
    B --> C{Envelope, sensor, owner, timestamp hợp lệ?}
    C -->|Không| D[Store diagnostic rồi commit]
    C -->|Có| K[Lookup gateway_id + event_id, canonical comparison]
    K --> E{Đã có event?}
    E -->|Có và cùng content| N[without_mutation: DUPLICATE, metadata gốc]
    E -->|Có và khác content| F[Diagnostic EVENT_ID_CONFLICT rồi commit]
    E -->|Chưa có| L[Classify từng quantity, store event và quantities]
    L --> M[Ghi QUALITY_ERROR nếu có]
    M --> X{Live và FRESH lúc nhận?}
    X -->|Có| Y[Xét measured_at so current từng quantity, đổi pointer]
    X -->|Không| Z[Hoàn tất ingestion, giữ history và pointer phù hợp]
    Y --> Z
    Z --> U{Caller là runtime automation?}
    U -->|Có| A[Automation caller xét current_samples và watermark]
    U -->|Không| O2[Dashboard commit, trả ACCEPTED]
    A --> O[Commit telemetry, rule, alert rồi trả ACCEPTED]
```

Nhánh internal bỏ qua adapter gate; người gọi phải là nguồn tin cậy. `prepare_ingestion` parse/deepcopy và giữ `received_at`, UUID `attempt_id`, lỗi parse cùng ID liên kết an toàn. Trong transport, received time được chụp lúc reader nhận frame; không dời timestamp sau khi đợi queue/SQL. Attempt giữ nguyên khi retry transaction. Xem [`ingestion.py`](ingestion.py), [`GatewayAdapter.ingest`](../gateway/adapter.py), [`Connection.reader`](../gateway/router.py), [`JobScheduler.submit_prepared`](../gateway/scheduler.py).

Trong guarded callback `ingestion.ingest`, thứ tự chính xác:

1. `repository.readiness` kiểm schema, settings, registry, manifest fingerprint/canonical, pointer và controls; DB/setup hỏng có thể trả lỗi trước diagnostic cho payload.
2. Nếu parse lỗi, lưu diagnostic. Nếu parse đúng, tìm sensor trước (`UNKNOWN_ID` nếu chưa đăng ký), so Gateway owner (`RELATION_MISMATCH`), rồi từ chối timestamp tương lai quá 2 s.
3. Mới lookup `(gateway_id,event_id)` và so nội dung chuẩn hóa. Duplicate hợp lệ rollback toàn mutation; conflict chỉ commit diagnostic.
4. Event mới: classify các quantity thuộc sensor, tính summary, lưu event cùng quantities và `ingest_revision` bằng guard revision hiện tại. Nếu phần đo lỗi, ghi thêm `QUALITY_ERROR` trong cùng transaction.
5. Chỉ live không replay và fresh lúc nhận mới xét cập nhật current/error, ghi quantity đủ điều kiện vào `session.info["current_samples"]` và gom `sensor.updated` theo sensor với ingest_revision. Caller runtime tiếp tục xét automation/alerts rồi commit; direct dashboard caller commit ngay sau ingestion. Lỗi giữa chừng rollback event/key/quantity/diagnostic/pointer và các thay đổi cùng transaction.

Transport có thể từ chối ở lớp ngoài trước khi dashboard thấy input: JSON syntax/duplicate keys, version/type/Gateway không hợp lệ, quota/backpressure. Khi đó không có diagnostic dashboard chỉ vì đã nhận frame. Internal service không tự xác thực Gateway; `trusted_*` và ingress không phải đường public để bỏ auth.

### Canonical comparison: so toàn nội dung, không chỉ hash

[`canonical.strict_json`](canonical.py) cấm khóa JSON trùng, NaN/Infinity literal; số nguyên dùng parser integer, số phần lẻ/exponent đi qua `json_number` dùng `Decimal`. Số mũ vượt khả năng Decimal được giữ bằng `UnrepresentableNumber` dạng hệ số/exponent gọn để so sánh, rồi classify `OUT_OF_RANGE`. Typed adapter có thể truyền sentinel NaN/Infinity để test `NON_FINITE`; các literal đó không phải JSON hợp lệ trên wire.

[`tagged/canonical`](canonical.py) tạo cây có tag `number/bool/string/null/array/object/nonfinite`. Object sort key, array giữ thứ tự; số chuẩn hóa bằng `decimal_text`, 0 và −0 cùng `"0"`, bỏ trailing zero; số có `abs(adjusted exponent)>1024` giữ dạng gọn để tránh bung thành chuỗi khổng lồ. Đây là chuẩn hóa nội bộ v1, không có căn cứ gọi nó là một triển khai RFC 8785/JCS.

[`ingestion.comparison`](ingestion.py) so `sensor_id`, `measured_at` UTC chuẩn hóa, mọi field measurements được cung cấp và được biết, kể cả không thuộc sensor. Không so `is_replay`, received time hay attempt ID. Khóa event/Gateway dùng để lookup, `comparison_version=1` lưu cùng canonical text. Duplicate quyết định bằng equality toàn chuỗi canonical, không dùng hash thay thế. Fingerprint SHA-256 chỉ dùng cho manifest catalog.

| Hai đầu vào cùng event key | Kết quả so sánh |
| --- | --- |
| `25`, `25.0`, `2.5e1` | Cùng số |
| `true` và `1`; `"25"` và `25` | Khác type, conflict |
| Không có humidity và `humidity:null` | Khác presence, conflict |
| `-999` và `-998` đều bị lỗi miền | Vẫn khác canonical, conflict dù response đều null |
| Đổi thứ tự key trong object | Không đổi nội dung |
| Cùng instant `03:00Z` và `10:00+07:00` | Cùng timestamp |
| Chỉ đổi `is_replay` khi gửi lại | Duplicate, giữ metadata replay gốc |

Timestamp cần RFC3339 có timezone, `T`, 0 tới 6 chữ số phần lẻ; parser kiểm lịch và offset, chuyển UTC. Không truncate quá 6 chữ số hoặc tự gán timezone. Vì validation/registry/future check xảy ra trước dedup, một bản gửi lại không hợp lệ không đương nhiên được trả `DUPLICATE` chỉ vì key đã có.

### Chất lượng từng quantity và freshness

[`domain.classify`](domain.py) là bộ quy tắc validation nghiệp vụ, không lọc nhiễu hay dự đoán:

| Input của quantity áp dụng | Quality / reason | Value lưu/xuất |
| --- | --- | --- |
| Thiếu field | `MISSING/MISSING` | null |
| Null | `INVALID/NULL_VALUE` | null |
| Bool/string/array/object | `INVALID/WRONG_TYPE` | null |
| NaN/Infinity từ typed adapter | `INVALID/NON_FINITE` | null |
| Ngoài miền, sentinel DHT11 `-999`, số không biểu diễn được | `INVALID/OUT_OF_RANGE` | null |
| Có phần lẻ trong miền integer | `INVALID/NON_INTEGER` | null |
| Số hữu hạn đúng miền/kind | `VALID`, reason null | Decimal text chính xác |
| Quantity không thuộc sensor | `NOT_APPLICABLE` ở response | null, unit null; không tạo row quantity cho nó |

`quality_summary` là `VALID` nếu mọi quantity áp dụng valid, `PARTIAL` nếu có ít nhất một valid, `ALL_INVALID` nếu không có quantity valid (kể cả thiếu tất cả). Envelope hợp lệ với `measurements:{}` vẫn ACCEPTED, chiếm key và có một event history toàn null. Muốn sửa nội dung đo phải dùng event ID mới, không sửa bằng replay cùng key.

[`freshness(measured,evaluated,max_age)`](domain.py): không có measured → `NO_DATA`; measured đi trước evaluated hơn 2 s → `UNKNOWN/FUTURE_CLOCK_ANOMALY`; tuổi lớn hơn max_age → `STALE`; còn lại `FRESH`. Đúng +2 s tương lai và đúng max_age đều được `FRESH`. Code so timedelta trực tiếp, không xuất trường age; trong dung sai kết quả tương đương quy tắc tuổi hiệu dụng 0 của spec.

Lúc nhận, timestamp tương lai >2 s bị loại khỏi history/current và lưu diagnostic `INVALID_TIMESTAMP`. Mẫu quá cũ vẫn có thể được nhận vào history nhưng không đổi current/error. Lúc GET, wall clock có thể lùi khiến nguồn đang lưu trở thành `UNKNOWN` mà không xóa value. Threshold lấy settings hiện tại; tăng/giảm threshold ảnh hưởng freshness lúc đọc, không tự chọn lại một event history trước đây không đủ điều kiện cập nhật current.

### Latest, sự kiện sai thứ tự và pointer lỗi

`SensorQuantityCurrent` giữ riêng value hợp lệ và error. Điều kiện cập nhật ở `ingestion.ingest` là: event không replay, fresh tại received time, và `measured_at` lớn hơn current hợp lệ của quantity (hoặc chưa có current).

- Quantity valid đủ điều kiện: pointer current sang event mới, xóa pointer error.
- Quantity missing/invalid đủ điều kiện: giữ current/value/time cũ, đổi pointer error.
- Replay, stale, measured bằng hoặc cũ hơn current: giữ cả hai pointer; history vẫn lưu.

Không có watermark theo timestamp của error (mốc chặn riêng của lỗi). [`read_current_time`](repository.py) chỉ đọc thời điểm current hợp lệ. Ví dụ current humidity t10; lỗi humidity t12; sau đó mẫu hợp lệ t11 đến và vẫn fresh: t11>t10 nên thành current và xóa lỗi t12. Temperature đã valid ở t12 thì không bị t11 thay. Nếu current chưa tồn tại, event lỗi đủ fresh khác cũng có thể thay error dù measured time nhỏ hơn error trước. Error pointer vì vậy có thể trỏ tới lỗi cũ hơn lỗi đã từng nhận. Test [`test_mixed_sources_recovery_and_no_error_watermark`](../../tests/integration/test_dashboard_current.py) và [internal contract, Quantity classifications and current](README.md) xác nhận quy tắc dựa trên current này.

[`snapshot.latest`](snapshot.py) dựng cả bốn quantity cho mỗi sensor. Quantity không áp dụng có `NOT_APPLICABLE/NO_DATA`; áp dụng chưa có current có value/source null và `UNKNOWN/NO_DATA`, hoặc quality lỗi nếu có error. Nếu current valid cũ còn tồn tại và error mới có, response vừa trả value/source cũ, freshness theo current, vừa trả quality lỗi và `error.source` riêng. Không đổi timestamp value cũ thành timestamp lỗi. [`DashboardResponse`](responses.py) serialize Decimal thành JSON number không có dấu ngoặc kép, tránh ép float ở bước xuất.

### Bốn ví dụ và các nhánh biên

Giả sử đã provision manifest mẫu, backend nhận tại `2026-11-15T03:00:00Z`, max age 30 s, mỗi case bắt đầu độc lập trừ dòng duplicate/conflict:

```json
{"schema_version":1,"gateway_id":"gateway-01","event_id":"evt-demo-001","sensor_id":"dht-01","measured_at":"2026-11-15T02:59:59Z","is_replay":false,"measurements":{"temperature":25.5,"humidity":50}}
```

| Biến thể | Kết quả và tác động |
| --- | --- |
| Bản mới ở trên | `ACCEPTED/VALID`; một event, hai quantity, cập nhật cả current, freshness `FRESH`. |
| Gửi lại cùng key, nhiệt độ viết `25.50`, `is_replay:true` | `DUPLICATE`, metadata gốc với `is_replay:false`; không event/diagnostic telemetry mới, không đổi guard do ingress. |
| Cùng key đổi humidity thành 51 | `EVENT_ID_CONFLICT`, chỉ diagnostic đường `measurements.humidity`, giữ bản đầu. |
| Event ID mới, humidity `"bad"` | `ACCEPTED/PARTIAL`; nhiệt độ valid, humidity null/`WRONG_TYPE`; đủ điều kiện thì chỉ nhiệt độ đổi current, humidity giữ value cũ + lỗi. |
| Event ID mới, timestamp `2026-11-15T03:00:03Z` | `INVALID_TIMESTAMP`, diagnostic; không giữ event key hay current. |
| Event ID mới, measured `2026-11-15T02:59:29Z` | Tuổi 31 s: nhận vào history, không đổi current. Nếu một current đang có tuổi 31 s khi GET, freshness của nó là `STALE`. |
| Event ID mới, measured đúng `02:59:30Z` | Đúng ngưỡng 30 s vẫn fresh; có thể cập nhật nếu mới hơn current. |

Để gửi qua WebSocket, thêm `"type":"telemetry.event"`; response wire là `telemetry.result` chứa disposition/event hoặc attempt/issues theo [`gateway.protocol.telemetry_result`](../gateway/protocol.py). Disposition nội bộ không phải mã lỗi HTTP. `ACCEPTED` chỉ trả sau commit; `DUPLICATE` sau đọc và rollback no-op. Qua adapter thật, duplicate/conflict hợp lệ còn có thể cập nhật Gateway observation/last_seen, dù ingress telemetry không thêm event.

## Connection và confirmed observation

### Gateway connection

`DashboardService._gateways` đọc catalog/last_seen DB rồi gọi `connections.snapshot`; nếu port báo `ConnectionObservationUnavailable`, status `UNKNOWN`, observed null. Có `observation_high_water` thì kết hợp max với last_seen để response thấy bằng chứng RAM chưa flush. Điều đó không bảo đảm phần last_seen mới nhất đã bền nếu process crash.

Nguồn mặc định [`InMemoryConnectionObservations`](connection_memory.py) bắt đầu `UNKNOWN`, chỉ nhận observation có UTC timestamp mới hơn trước. `record_connection` dùng helper này sau khi persist last_seen. Adapter production dùng [`GatewayState`](../gateway/session.py) khác: epoch/generation, object context hiện hành, sequence và monotonic deadline; không dùng UTC để quyết định ai có quyền thay thế ai.

Sau ready → `ONLINE`; challenge heartbeat mỗi 20 s, reply đúng/chưa dùng/trước deadline gia hạn 60 s; tại deadline đã hết hiệu lực. Close/timeout → `OFFLINE`; process mới → `UNKNOWN`. Telemetry/receipt được adapter chấp nhận có thể cập nhật last_seen, chỉ heartbeat response hợp lệ mới gia hạn liveness. `GatewayLastSeen` là max mốc quan sát, gồm close/timeout tin cậy, không đồng nghĩa “lần nhận telemetry cuối”. Bằng chứng bị invalid không tự refresh kết nối.

### Trạng thái thiết bị

GET devices đọc registry LEFT JOIN observation theo một statement. Chưa có observation trả `confirmed_state:"UNKNOWN"`, last_updated/last_command_id/last_updated_source null. manual_override_until đọc từ DeviceControl nên có thể đã có hạn dù chưa có confirmed observation, chẳng hạn command accepted đang chờ ACK. `SERVO` chỉ `OPEN/CLOSED`; `FAN/LED` chỉ `ON/OFF`. Không suy trạng thái từ telemetry hoặc Gateway online.

[`DashboardService.record_confirmed`](service.py) là wrapper nội bộ có guard; [`record_confirmed_in_session`](repository.py) dùng transaction caller đang giữ. `validate_observation` kiểm aware timestamps, revision integer `[0,2^63−1]`, state/type, ID, source kind và time source. Revision nhỏ hơn trước → `IGNORED`; bằng revision, cùng nội dung (bỏ `manual_override_until` khỏi identity) → `NO_CHANGE`; bằng nhưng khác nội dung → `SOURCE_CONFLICT`; revision lớn hơn → `RECORDED`. Timestamp không quyết định thay thế revision.

Code hiện cho `source_kind=DRAFT_MOCK/FUTURE_VERIFIED/COMMAND_ACK`, `observed_time_source=LEGACY/SOURCE_APPLIED/BACKEND_RECEIVED`. `DeviceControl` phải tồn tại; public mock wrapper không được giả `COMMAND_ACK` hoặc ghi sau khi `bound_ledger_id` đã có. Nguồn mock chưa bind cập nhật source floor/highest revision và chỉ gia hạn override tới max của hạn cũ/hạn mới; observation lấy hạn từ control. `command_evidence=True` là helper nội bộ cho caller có thẩm quyền, không phải endpoint. Kiểu `ConfirmedObservation` trong [`ports.py`](ports.py) hiện đã có COMMAND_ACK và observed_time_source tùy chọn, phù hợp validator/model. FUTURE_VERIFIED là giá trị cho seam tin cậy, không tự chứng minh một nguồn phần cứng riêng đã được nối.

Các thay đổi này có test [`test_command_observations.py`](../../tests/integration/test_command_observations.py); không áp nội dung contract 002 cũ cho ledger/control mới mà bỏ qua migration 0003. Các GET và direct dashboard ingestion không phát command. Runtime telemetry qua automation có thể nhận Auto command, cập nhật active control trong cùng transaction.

### Evidence command, LED overlay và realtime

[`ExecutionService.accept_evidence`](../commands/execution.py) kiểm dispatch gốc, ledger, identity và source revision trước khi commit kết quả. APPLIED chỉ cập nhật observation khi revision lớn hơn barrier của confirmed observation và LED alert; evidence cũ vẫn có thể kết thúc command lịch sử mà không kéo lùi trạng thái hiện tại. Nếu applied_at có clock TRUSTED, dùng SOURCE_APPLIED; thiếu/không tin cậy hoặc mốc thời gian lùi thì dùng BACKEND_RECEIVED theo quy tắc trong [commands](../commands/README.md).

DTO device hiện thêm `last_updated_source` và `led_alert`. FAN/SERVO có led_alert=null; LED có ACTIVE/INACTIVE/UNKNOWN cùng reasons và hạn. Overlay cảnh báo độc lập ON/OFF đã xác nhận: active không thay confirmed_state thành BLINK, clear không phát lệnh khôi phục. Hạn projection LED là observed_at + 8 giây, chỉ có hiệu lực trong phiên/sync/process hiện hành và khi clock tin cậy.

```mermaid
sequenceDiagram
    participant G as Gateway hiện hành
    participant C as commands
    participant DB as Database
    participant H as EventHub
    participant FE as Frontend
    participant D as DashboardService
    G->>C: command.evidence qua business gate
    C->>DB: Guard, kiểm identity/ledger/revision
    C->>DB: Lưu evidence, settle command, clear active slot
    opt APPLIED và revision mới hơn barrier
        C->>DB: Ghi confirmed observation
    end
    C->>DB: COMMIT
    C->>H: command.updated và device.updated
    C-->>G: command.receipt
    H-->>FE: refresh=true
    FE->>D: GET devices qua router và auth
    D->>DB: Đọc observation, control và LED projection
    D-->>FE: Device DTO hiện hành
```

`sensor.updated` chỉ phát khi ingestion xét đổi current/error; event chỉ thêm history như replay/stale không tự phát sensor notification. Mẫu lỗi được dùng để báo SENSOR_FAULT, không trở thành giá trị số hợp lệ. Automation/alerts còn dùng watermark bền theo sensor:quantity, khác quy tắc error pointer của dashboard. Chúng kiểm tuổi tại lúc xử lý `0 <= now - measured_at <= max_sensor_age_seconds`; timestamp tương lai trong dung sai 2 giây của dashboard vẫn bị bỏ qua cho rule/alert. Chi tiết ở [automation](../automation/README.md).

Connection status đổi và projection LED hết hạn được timer Gateway phát invalidation từ RAM. Cảm biến chuyển FRESH sang STALE chỉ do thời gian trôi không có timer sensor.updated riêng; FE cần tính lịch refresh thích hợp và resync sau reconnect. [Events](../events/README.md) không bảo đảm giao nhận; snapshot HTTP là nguồn dữ liệu để hiển thị.

## Luồng đọc HTTP và snapshot

```mermaid
sequenceDiagram
    participant C as Client
    participant R as dashboard.router
    participant I as identity và AbuseControl
    participant S as DashboardService
    participant DB as Database
    participant P as ConnectionObservationPort
    C->>R: GET với Bearer token
    R->>I: admit_request và role HOME_USER hoặc ADMIN
    I-->>R: Token đã qua admission/auth
    R->>R: Kiểm query/body, digest token
    R->>S: gateways/devices/latest/history trong threadpool
    S->>DB: _authorize đọc lại session và role
    S->>DB: readiness settings, catalog, pointer, controls
    alt GET gateways
        S->>DB: read_last_seen
        S->>P: snapshot và high_water nếu có
    else GET devices hoặc latest
        S->>DB: Joined observation hoặc current/error/settings SELECT
        S->>S: Validate và dựng response
    else GET sensor-logs
        S->>DB: committed revision, lấy page theo fence và last key
        S->>DB: Đọc quantities của các event trong page
        S->>S: Validate, ký next_continuation nếu còn trang
    end
    S-->>R: Response data
    R-->>C: DashboardResponse, 200 JSON và no-store
```

History parse query trong service sau `_authorize`, trước readiness; các route còn lại parse filter tại router trước service. Router history kiểm query key/body trước, rồi service mới xét interval/page size. Validation query được chia giữa router và service theo thứ tự này.

`latest` chụp `evaluated_at` một lần trước readiness. [`read_latest_rows`](repository.py) join current, event valid/error, quantity valid/error và settings threshold trong một statement, để không ghép value mới với threshold của bản cũ. Catalog rỗng dùng SELECT threshold riêng và trả `items:[]`. Devices join registry và observation, sau đó đọc control và projection LED; vì vậy không coi toàn device response là một statement snapshot. Settings có joined snapshot riêng. PostgreSQL là `READ COMMITTED`, không hứa mọi statement trong HTTP request cùng snapshot; dữ liệu event bất biến và fence giải quyết yêu cầu history thay vì mở transaction kéo dài qua nhiều request.

### History và ổn định khi có event mới

[`schemas.history_query`](schemas.py) nhận `from/to` cùng có hoặc cùng bỏ; bỏ cả hai lấy `[now−24h,now)`. Khoảng phải `from<to`, dài tối đa 7 ngày; không giới hạn cửa sổ phải gần hiện tại. `page_size` chuỗi chữ số nguyên 1 tới 1000, default 100. Lọc theo `measured_at` trong `[from,to)`; tùy chọn `gateway_id/sensor_id`. ID hợp lệ nhưng không khớp trả mảng rỗng sau readiness, không che DB hỏng bằng tập rỗng.

[`history.history`](history.py) đọc `mutation_guard.revision` đã commit làm revision fence (mốc chặn revision): chỉ event có `ingest_revision<=fence` thuộc lượt duyệt. Mốc này được lấy khi xử lý truy vấn đầu, sau auth/readiness; không phải timestamp HTTP vừa đến. Writer dùng guard rồi mới ghi event trong cùng transaction, nên writer chưa commit không lọt vào tập của fence cũ. Revision có thể có khoảng trống do mutation khác.

[`repository.read_history_page`](repository.py) sắp `(measured_at,gateway_id,event_id)` cùng chiều `order=asc|desc` (mặc định asc), lấy `page_size+1` để biết còn trang rồi bỏ row dư. Trang tiếp dùng so sánh lexicographic sau khóa cuối (keyset pagination), không OFFSET/total. Còn trang thì ký token; hết trang `next_continuation:null`. Quantity đọc theo key của các event vừa chọn; mỗi event nhiều quantity hoặc toàn null vẫn tính một phần tử.

Ví dụ fence=100, trang đầu trả A/B. Event C commit revision=101 dù measured time nằm trước B cũng không chèn vào trang 2 của lượt này. Truy vấn mới lấy fence mới sẽ thấy C. Điều kiện ổn định dựa trên event đã chấp nhận không bị sửa/xóa bởi code hiện tại và tất cả writer liên quan tuân guard. Không có retention/job tự xóa event trong module; giới hạn 7 ngày là khoảng một query, không phải thời gian lưu.

SQLite có timestamp text cũ không đủ trailing zero; query dùng `substr/replace` đệm tới microsecond cho mọi predicate/order, không dùng float date function, không rewrite row. PostgreSQL dùng timestamp native. Index history được khai báo trong model/migration; khai báo index chưa đủ để xác định độ phức tạp hay throughput của truy vấn.

### Continuation token

[`continuation.encode`](continuation.py) tạo `base64url(payload).base64url(mac)`, bỏ padding. Payload JSON sort key, separator gọn, UTF-8; MAC là HMAC-SHA256 (mã xác thực thông điệp dùng khóa bí mật) trên `b"michan-dashboard-history-v1:" + raw_payload`. Đây là token phân trang được ký, không phải JWT/session token, cũng không mã hóa: người cầm token có thể đọc nội dung.

Payload mới có `v=2`, `order` (asc/desc), `subject` (user ID bền, không session ID), `catalog_id`, `from`, `to`, `gateway_id`, `sensor_id`, `page_size`, `fence`, `last:{measured_at,gateway_id,event_id}`. Key ngẫu nhiên 32 byte lưu trong catalog, không sinh lại mỗi restart. Decoder vẫn chấp nhận payload v1 không có order là asc; cursor tiếp theo phát v2 với cùng fence.

[`decode`](continuation.py) kiểm chiều dài 1 tới 8192, alphabet/dấu chấm/base64 canonical, `hmac.compare_digest`, strict JSON, đúng field và cách đóng gói canonical, version/types/ranges, `0<=fence<=revision hiện tại`, subject/catalog, timestamp UTC canonical, interval ≤7 ngày, ID/page size và cấu trúc last. Repository còn kiểm last key thật sự thuộc tập filter/fence trước khi query trang sau. Sai bất cứ điều kiện nào → 422 `VALIDATION_ERROR`, field `continuation`.

Request continuation chỉ được chứa một tham số `continuation`, không kèm lại filter/page size/order; query đã ký trong token được phục hồi. Token không có TTL riêng. Đăng nhập lại cùng user có thể tiếp tục khi catalog/key/data còn hợp lệ; vẫn phải có session HTTP hợp lệ ở mỗi trang. User khác, catalog khác, token sửa, DB rollback về revision thấp hơn fence hoặc mất row last đều bị chặn. Không lưu danh sách kết quả trong RAM; cursor tiếp tục qua restart nhờ key/catalog/revision/event bền vững.

## Endpoint, internal port và ví dụ response

Mọi HTTP ở đây yêu cầu Bearer session `HOME_USER/ADMIN`, admission chung `reads` rồi `_authorize` kiểm DB lại. Lỗi chung: 401 session, 403 role, 422 query/body/cursor, 429 quota, 500 unexpected, 503 setup/integrity/config/storage/limiter. Không có GET tự sửa DB nghiệp vụ.

| Method | Path | Query cho phép | Tác dụng |
| --- | --- | --- | --- |
| GET | `/api/v1/gateways` | Không có | Catalog Gateway và connection; HTTP không nhận `gateway_id` dù internal method có filter. |
| GET | `/api/v1/devices` | `gateway_id` | Thiết bị và confirmed observation. |
| GET | `/api/v1/sensors/latest` | `gateway_id`, `sensor_id` | Snapshot mỗi quantity, nguồn/freshness/error riêng. |
| GET | `/api/v1/sensor-logs` | `from`, `to`, `gateway_id`, `sensor_id`, `page_size`, `order`; hoặc chỉ `continuation` | History thô, ổn định theo fence. |
| GET | `/api/v1/sensor-history/chart` | `from`, `to`, `sensor_id` bắt buộc; `point_count` 11/13/15, mặc định 13 | Series có số điểm cố định, mẫu VALID gần tâm bucket, đếm/chọn trong cùng SQL statement. |

Query lạ, key lặp hoặc body GET khác rỗng đều 422. `provision-dashboard` là CLI; `ingest/ingest_prepared`, `record_confirmed`, `record_connection/persist_last_seen`, `trusted_*` là internal port/helper. Các hàm này không có route HTTP. Contract chính thức [`openapi.json`](../../contracts/openapi.json) phiên bản 1.1.0 đã gồm Chart, logs order và delta device (`last_updated_source`, `led_alert`), khớp runtime. Nguồn ví dụ hiện hành: [response dashboard](../../contracts/examples/dashboard-responses.json), [response Chart](../../contracts/examples/sensor-chart-responses.json), [internal contract](README.md).

Ví dụ `GET /api/v1/sensors/latest?sensor_id=dht-01` sau event mới ở trên, tại `03:00:00Z`:

```json
{
  "evaluated_at": "2026-11-15T03:00:00Z",
  "max_sensor_age_seconds": 30,
  "items": [{
    "sensor_id": "dht-01", "gateway_id": "gateway-01",
    "name": "Nhiệt độ / độ ẩm", "type": "DHT11",
    "quantities": {
      "temperature": {
        "value": 25.5, "unit": "Cel",
        "source": {"event_id":"evt-demo-001","measured_at":"2026-11-15T02:59:59Z","received_at":"2026-11-15T03:00:00Z"},
        "freshness":"FRESH", "freshness_reason":null, "quality":"VALID", "error":null
      },
      "humidity": {
        "value": 50, "unit": "%",
        "source": {"event_id":"evt-demo-001","measured_at":"2026-11-15T02:59:59Z","received_at":"2026-11-15T03:00:00Z"},
        "freshness":"FRESH", "freshness_reason":null, "quality":"VALID", "error":null
      },
      "light": {"value":null,"unit":null,"source":null,"freshness":"NO_DATA","freshness_reason":null,"quality":"NOT_APPLICABLE","error":null},
      "door_open": {"value":null,"unit":null,"source":null,"freshness":"NO_DATA","freshness_reason":null,"quality":"NOT_APPLICABLE","error":null}
    }
  }]
}
```

History request: `/api/v1/sensor-logs?from=2026-11-15T00:00:00Z&to=2026-11-16T00:00:00Z&sensor_id=dht-01&page_size=100`. Nếu không có event khớp, response hợp lệ:

```json
{
  "query": {"from":"2026-11-15T00:00:00Z","to":"2026-11-16T00:00:00Z","gateway_id":null,"sensor_id":"dht-01","page_size":100},
  "items": [],
  "next_continuation": null
}
```

Nếu còn trang, dùng `/api/v1/sensor-logs?continuation=<CONTINUATION_TOKEN>` với Bearer session; token giữ query gốc. Response history có `quantities.value/unit/quality/reason` cho cả bốn quantity, không có freshness/error/source như latest; metadata event nằm ở cấp event.

## Kiểm chứng, chẩn đoán và phạm vi tích hợp

| Cơ chế / quy tắc | Mục đích | Triển khai và test tiêu biểu |
| --- | --- | --- |
| Whole-manifest validation + canonical equality | Catalog nguyên tử, lặp idempotent | [`provisioning.validate`](provisioning.py), `DashboardService.provision`; [`test_dashboard_provisioning.py`](../../tests/integration/test_dashboard_provisioning.py) |
| Typed canonicalization v1 | Duplicate/conflict chính xác cả input lỗi | [`canonical.py`](canonical.py), `ingestion.comparison/differences`; [`test_dashboard_canonical.py`](../../tests/unit/test_dashboard_canonical.py), [`test_dashboard_ingestion.py`](../../tests/contract/test_dashboard_ingestion.py) |
| Classify + freshness | Phân biệt giá trị hợp lệ, lỗi và độ mới | [`domain.py`](domain.py); [`test_dashboard_quality.py`](../../tests/unit/test_dashboard_quality.py), [`test_dashboard_current.py`](../../tests/integration/test_dashboard_current.py) |
| Guarded event transaction | Atomic event/key/diagnostic/current | [`ingestion.ingest`](ingestion.py); [`test_dashboard_atomicity.py`](../../tests/integration/test_dashboard_atomicity.py), [`test_dashboard_races.py`](../../tests/integration/test_dashboard_races.py) |
| Joined latest read | Nguồn current/error/threshold nhất quán | [`repository.read_latest_rows`](repository.py), [`snapshot.latest`](snapshot.py); `test_snapshot_sources_and_settings_are_one_statement` trong current tests |
| Keyset + revision fence | Tập history cố định khi có insert mới | [`history.py`](history.py), `repository.read_history_page`; [`test_dashboard_history.py`](../../tests/integration/test_dashboard_history.py) |
| HMAC continuation và persisted key | Chống sửa cursor/ràng buộc user/query/catalog | [`continuation.py`](continuation.py); [`test_dashboard_continuation.py`](../../tests/unit/test_dashboard_continuation.py), history membership test |
| Observation revision và connection authority | Không dùng event cũ/phiên cũ làm bằng chứng mới | [`repository.record_confirmed_in_session`](repository.py), [`gateway/session.py`](../gateway/session.py); [`test_dashboard_observations.py`](../../tests/integration/test_dashboard_observations.py), [`test_command_observations.py`](../../tests/integration/test_command_observations.py) |

[`test_dashboard_restart.py`](../../tests/integration/test_dashboard_restart.py) kiểm persistence/cursor; [`test_dashboard_diagnostics.py`](../../tests/integration/test_dashboard_diagnostics.py) kiểm trace lỗi; [`test_dashboard_authorization.py`](../../tests/integration/test_dashboard_authorization.py) kiểm session/quyền; [`test_gateway_telemetry_ingestion.py`](../../tests/integration/test_gateway_telemetry_ingestion.py) nối HTTP và WebSocket thật với peer mô phỏng. Lệnh chạy theo nhóm và điều kiện DB ở [README package](../README.md).

Sau restart giữ catalog/key/events/diagnostics/pointers/confirmed state/last_seen đã commit; connection bắt đầu `UNKNOWN`, freshness tính theo giờ mới, queue/hint/pending RAM mất. Latest không tự quét history để “tìm mẫu gần nhất” thay pointer. Không có retention, downsample, nội suy hoặc điểm giả cho khoảng trống.

Chẩn đoán thường gặp:

- `SETUP_REQUIRED`: kiểm bootstrap rồi provisioning; `NO_DATA` thành công chỉ có khi sensor đã đăng ký nhưng chưa có current.
- `DATA_INTEGRITY_ERROR`: kiểm schema/marker/canonical registry/pointer và `device_controls`; code không tự sửa khi GET.
- Mẫu đã có trong history nhưng không thành latest: kiểm replay, tuổi lúc nhận và measured time so current riêng từng quantity.
- Value còn hiển thị nhưng quality lỗi: đọc `source` và `error.source`; đó là giữ mẫu valid cũ để không biến dữ liệu lỗi thành số đo.
- Event bị sửa cùng ID: tìm diagnostic qua [`repository.inspect_diagnostics`](repository.py), internal/deployer-only, không có route công khai. Diagnostic trả ID/path/reason, không raw value; raw canonical evidence của event có thể chứa measurement được gửi nên không dump tùy tiện.
- Cursor 422: dùng đúng user/catalog, chỉ truyền continuation, không sửa token hoặc tái dùng sau restore DB không còn fence/last key tương ứng.

Runtime đã nối [Gateway](../gateway/README.md), [commands](../commands/README.md) và core flows. Contract observation 002 cũ chỉ có hai nguồn; code hiện có COMMAND_ACK và nguồn timestamp. HTTP OpenAPI 1.1.0 đã công bố các field device hiện có theo quyết định người dùng; contract Gateway giữ trạng thái review riêng. Peer kiểm thử không thay nghiệm thu mapping FE/HW, timestamp sensor, durability Gateway hoặc ACK thiết bị thật.

## Chart API (1.1.0)

`chart_router.py` → `DashboardService.chart` → `chart.py`/`chart_repository.py`. Cùng auth/reads budget/readiness. SQL một statement chọn/count VALID theo quantity, N bucket, nearest center và stable tie; trả tối đa 30 đại diện, Python chỉ điền gap. Xem [contract/refresh](../../contracts/frontend-api-guide.md#chart-api-và-chu-kỳ-refresh) và [benchmark thực tế](../../../../docs/FRONTEND_FEEDBACK_IMPLEMENTATION.md). Không thay semantics event thô/fence của logs.
