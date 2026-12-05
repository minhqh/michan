# Backend Mi-chan

Backend phục vụ một nhà, một Gateway và một tiến trình với một worker (đơn vị chạy ứng dụng). Runtime hiện có 20 HTTP operations (mỗi cặp method/path là một thao tác), WebSocket frontend tại `/api/v1/events` và WebSocket Gateway tại `/ws/v1/gateway`. Identity, dashboard, settings, command, voice text, rule nhiệt độ, suggestion và cảnh báo đã được nối trong [`create_app`](main.py).

NLP và Recommender chạy trong dịch vụ AI riêng qua HTTP. Backend push lịch sử có bằng chứng thực thi mỗi 5 phút, lưu lịch tương lai và suggestion nhóm. [Tích hợp AI](../../../docs/BACKEND_AI_INTEGRATION.md) mô tả môi trường riêng, provenance và kiểm chứng model thật; peer Gateway mô phỏng không chứng minh phần cứng hay giao diện đã nghiệm thu.

## Kiến trúc và nơi đọc tiếp

### Quy ước annotations và tài liệu trong code

Mã ứng dụng và migration đều khai báo kiểu tham số,
giá trị trả về và docstrings cho module, lớp, hàm. Docstrings dùng tiếng Anh
theo quy ước sẵn có của mã nguồn; giải thích trách nhiệm, kết quả và các điều
kiện quan trọng như quyền sở hữu transaction, callback, connection và queue credit.
Các test giữ cách viết fixture hiện tại và được miễn các quy tắc `ANN`/`D`.

Callback và transaction dùng kiểu generic để giữ kiểu kết quả qua các lớp gọi.
`Any` dành cho dữ liệu JSON/SQL có cấu trúc động hoặc hàng đợi chứa nhiều loại
kết quả; dùng model, `TypedDict` hoặc kiểu cụ thể khi cấu trúc đã được xác định.
Import chỉ phục vụ typing và gây phụ thuộc vòng được đặt trong `TYPE_CHECKING`.
Serializer trả timestamp dạng chuỗi vẫn giữ metadata `date-time` của OpenAPI.

Tại `src/backend`, chạy `ruff check michan_backend migrations tests` để
kiểm tra lint và độ đầy đủ của annotations/docstrings. Đây là kiểm tra khai báo;
không thay thế static type checking hay các test hành vi. Contract tests so sánh
ràng buộc dữ liệu độc lập với phần mô tả được sinh từ docstrings.

```mermaid
flowchart LR
    FE[Frontend] --> HTTP[HTTP routers]
    FE <-->|WebSocket events| EV[EventHub]
    HTTP --> ID[identity]
    HTTP --> SS[system_settings]
    HTTP --> DS[dashboard]
    HTTP --> VO[voice]
    HTTP --> AU[automation]
    HTTP --> AL[alerts]
    HTTP --> CM[commands]
    VO <-->|HTTP ngoài transaction| NLP[NLP service]
    VO --> CM
    AU --> CM
    GW[Gateway] <-->|WebSocket v1, v2, v3| GA[gateway]
    GA --> AU
    AU --> DS
    AU --> AL
    GA --> CM
    GA --> SS
    AL --> GA
    SS --> AL
    CM --> GA
    CM --> DS
    DB[(Database)] --> CH[changes sau commit]
    CH --> EV
    ID --> DB
    SS --> DB
    DS --> DB
    AU --> DB
    AL --> DB
    CM --> DB
    VO --> DB
```

| Module | Trách nhiệm | Entry point và dependency chính |
| --- | --- | --- |
| [identity](identity/README.md) | Bootstrap Admin, tài khoản, phiên, role | HTTP auth/users; CLI bootstrap; DB, clock, events khi logout |
| [system_settings](system_settings/README.md) | Sáu cấu hình, version và receipt Gateway | GET/PATCH; callback Gateway; identity, alerts, common |
| [dashboard](dashboard/README.md) | Catalog, telemetry, quality/freshness, latest/history, confirmed state | Bốn GET, CLI provisioning, ingress nội bộ; settings, commands, Gateway |
| [gateway](gateway/README.md) | Auth WebSocket, quyền phiên, heartbeat, queue và một writer | WebSocket, timer; dashboard, settings, commands, automation, alerts |
| [commands](commands/README.md) | Admission chung, dispatch, evidence, UNKNOWN/recovery, manual override | Ba HTTP operations; producer voice/rule/confirmation; Gateway và DB |
| [events](events/README.md) | Thông báo frontend cần đọc lại snapshot | WebSocket FE; identity, changes, limiter; không có bảng event |
| [voice](voice/README.md) | Request ledger, gọi NLP/fallback, chọn thiết bị hoặc đọc môi trường | POST voice-commands; commands, dashboard, NLP HTTP |
| [automation](automation/README.md) | Rule nhiệt độ, Suggest/Auto, TTL và quyết định suggestion | Telemetry, GET/POST suggestions, timer expiry; commands, dashboard, alerts |
| [alerts](alerts/README.md) | SECURITY, SENSOR_FAULT, GATEWAY_OFFLINE và alarm desired/receipt | GET alerts, telemetry/settings/liveness callbacks; commands, Gateway |
| [common](common/README.md) | Config, DB/guard, clock, limiter, lỗi, changes và listing | Helper được các module gọi; không có endpoint riêng |

```text
michan_backend/
├── main.py                 # tạo app, nối service, middleware và lifecycle
├── cli.py                  # bootstrap-admin, provision-dashboard
├── identity/               # tài khoản và phiên
├── system_settings/        # settings và đồng bộ Gateway
├── dashboard/              # catalog và dữ liệu quan sát
├── gateway/                # WebSocket, worker và scheduler
├── commands/               # vòng đời lệnh và bằng chứng
├── events/                 # thông báo frontend
├── voice/                  # điều phối text/NLP
├── automation/             # rule và suggestion
├── alerts/                 # cảnh báo và alarm output
└── common/                 # hạ tầng dùng chung
```

## Wiring, startup và shutdown

[`main.create_app`](main.py) nhận `Settings`, engine, `Clock` và các port tùy chọn cho test. Port là giao diện nội bộ do adapter triển khai. App tạo session factory, EventHub và AbuseControl; đăng ký `track_models` vào `after_flush`, đặt publisher trong `session.info`. Service nhận cùng DB/clock/config. `CommandRuntime` dùng Gateway; voice/automation/alerts dùng chung command service, không có writer điều khiển riêng.

`GatewayAdapter.bind` nối settings/dashboard. Khi không inject settings port, Gateway thật nhận hint sau PATCH. Dashboard dùng connection adapter khi cấu hình có `gateway_credential`; nếu không, mặc định là `InMemoryConnectionObservations`. `settings_service.on_change` gọi `AlertService.settings_changed` ngay trong transaction. Gateway ingress gọi `AutomationService.ingest`, bên trong mới gọi dashboard ingestion.

Lifespan thực hiện:

1. `events.start()` giữ event loop đang chạy.
2. Nếu credential Gateway hợp lệ, thử `commands.recover()` trong threadpool rồi khởi động scheduler/timer Gateway. Các lỗi setup/storage được bắt để identity vẫn phục vụ bootstrap; command admission sẽ thử recovery lại.
3. Nếu transport Gateway không bật, tạo task mỗi 1 giây để materialize suggestion hết hạn. Khi Gateway bật, việc này nằm trong flow tick của adapter, cùng cập nhật cảnh báo liveness; rule nhiệt độ vẫn do telemetry kích hoạt.
4. Shutdown hủy task expiry riêng nếu có; Gateway đóng phiên, xử lý xong công việc SQL đang chạy, bỏ công việc còn chờ và thử flush last_seen cuối. Sau đó đóng hub; dispose engine nếu app tự tạo engine.

App không tự migrate, bootstrap, provision hay phát lại execution đã lưu. Recovery phân loại lệnh cũ theo dispatch marker; xem [commands](commands/README.md).

Lớp ngoài là `CORSMiddleware`, tiếp đến `RequestBoundary` rồi FastAPI. CORS (Cross-Origin Resource Sharing) chỉ cho origin chính xác trong cấu hình, method GET/POST/PATCH, header Authorization/Content-Type và expose Retry-After; không dùng cookie credential. RequestBoundary gán request ID cho HTTP, tránh log lại traceback của lỗi 500 đã xử lý. Router xét quota/auth/quyền trước parse; service kiểm lại quyền trong transaction khi ghi. SQL/hash đồng bộ đi qua threadpool; Gateway có worker SQL riêng.

Swagger UI tại `/docs` cho phép xem và thử các HTTP API; `/redoc` hiển thị tài liệu và `/openapi.json` trả schema runtime. Khi chạy local trên cổng 8000, mở `http://127.0.0.1:8000/docs`. Gọi `POST /api/v1/auth/login` bằng **Try it out**, sao chép `access_token` từ kết quả rồi dán vào **Authorize** (chỉ token, không thêm tiền tố `Bearer`) để thử các API cần đăng nhập. Sau khi sửa code, dừng và chạy lại runner vì runner không tự reload. `application.api.openapi()` vẫn sinh schema nội bộ. Runner tắt access log vì URL có thể chứa dữ liệu nhạy cảm; lỗi công khai dùng thông điệp cố định và request ID.

## Các luồng xuyên module

### Đăng nhập, realtime và đồng bộ lại

```mermaid
sequenceDiagram
    participant FE as Frontend
    participant ID as identity
    participant EV as events
    participant API as HTTP snapshot
    FE->>ID: POST auth/login
    ID->>ID: Verify password, commit session
    ID-->>FE: Opaque token và expires_at
    FE->>EV: Mở WebSocket với Origin hợp lệ
    FE->>EV: authenticate frame trong 5 giây
    EV->>ID: Kiểm phiên trong DB
    EV-->>FE: ready, resync_required=true
    FE->>API: GET snapshot với Bearer token
    API-->>FE: Dữ liệu hiện hành
    EV-->>FE: resource.updated, refresh=true
    FE->>API: Gộp thông báo và đọc lại nhóm bị đổi
```

FE đăng ký handler trước khi GET snapshot; nếu có event đến trong lúc GET, đánh dấu nhóm dữ liệu cần tải lại sau GET. Reconnect hoặc đổi subscription luôn resync bằng HTTP. Event không có replay log/resume cursor; chi tiết quyền owner/Admin và heartbeat ở [events](events/README.md).

### Telemetry tới dashboard, rule và cảnh báo

```mermaid
sequenceDiagram
    participant G as Gateway
    participant A as GatewayAdapter
    participant F as AutomationService
    participant DB as Database
    participant EV as EventHub
    G->>A: telemetry.event
    A->>A: Parse, rate/queue, current-connection gate
    A->>F: ingest(attempt)
    F->>DB: Guard, dashboard ingestion, dedup và current
    F->>DB: Watermark, alert, suggestion và command nếu đủ điều kiện
    F->>DB: COMMIT
    F->>EV: Publish thay đổi đã gộp
    F->>A: Enqueue command đã nhận sau commit
    A-->>G: telemetry.result
```

Cùng transaction giữ telemetry và quyết định từ mẫu đó nhất quán. Duplicate rollback no-op; lỗi đại lượng có thể vẫn được lưu vào history và tạo SENSOR_FAULT. Mẫu replay/cũ hoặc không đủ freshness không kích rule. [Dashboard](dashboard/README.md) giải thích quality/current; [automation](automation/README.md) giải thích watermark và ngưỡng, [alerts](alerts/README.md) giải thích vòng đời cảnh báo.

### Voice tới confirmed state

```mermaid
sequenceDiagram
    participant FE as Frontend
    participant V as voice
    participant NLP as NLP bên ngoài
    participant C as commands
    participant G as Gateway
    participant D as dashboard
    FE->>V: Text và client_request_id
    V->>V: Commit claim PROCESSING
    V->>NLP: POST text ngoài transaction
    NLP-->>V: intent/confidence hoặc lỗi
    V->>V: Validate hoặc fallback khi unavailable
    V->>C: Reauth, admission và kết quả voice cùng transaction
    C-->>V: Kết quả nhận command
    V-->>FE: COMMAND PENDING hoặc kết quả/từ chối
    C->>C: Commit dispatch marker trước send
    C->>G: command.execute
    G-->>C: Evidence gốc sau xử lý thiết bị
    C->>D: Commit kết quả và observation nếu revision đủ mới
```

HTTP 202 và socket send thành công chưa xác nhận thiết bị thực thi. Timeout sau marker thành UNKNOWN; backend chỉ query kết quả, không gửi lại execution. [Voice](voice/README.md) mô tả NLP/fallback và ledger; [commands](commands/README.md) mô tả evidence/order, thời hạn và khóa manual.

### Settings và các tác động

```mermaid
sequenceDiagram
    participant FE as Admin
    participant S as SettingsService
    participant A as AlertService
    participant DB as Database
    participant G as GatewayAdapter
    participant E as EventHub
    FE->>S: PATCH expected_version
    S->>DB: Guard, reauth, kiểm version và cập nhật
    S->>A: settings_changed trong transaction
    A->>DB: Resolve SECURITY nếu Away off, cập nhật alarm desired
    S->>DB: COMMIT
    S->>E: settings.updated và các thay đổi liên quan
    S->>G: Hint nếu projection đổi
    G->>DB: Đọc snapshot mới nhất
    G-->>G: Gửi settings và alarm theo lịch riêng
    S-->>FE: 200 snapshot đã lưu
```

No-op giữ version và không gọi callback/hint. Đổi Away sang true không quét lại mẫu cửa cũ. Threshold/mode/freshness được đọc ở lần xử lý kế tiếp; TTL mới chỉ áp dụng suggestion mới. PATCH không sửa khóa manual đã tồn tại. Xem [system_settings](system_settings/README.md).

## Stack và cấu hình

Nguồn phiên bản là [pyproject.toml](../pyproject.toml) và [requirements.lock](../requirements.lock).

| Thành phần | Khai báo dự án |
| --- | --- |
| Python / package | `>=3.14,<3.15`; `michan-backend 0.1.0` |
| HTTP/model/config | FastAPI `>=0.115,<1`, Pydantic `>=2,<3`, pydantic-settings `>=2,<3` |
| DB/migration | SQLAlchemy `>=2.0,<2.1`, Alembic `>=1.16,<2`, psycopg[binary] `>=3,<4` |
| HTTP client/password | httpx `>=0.28,<1`, pwdlib[argon2] `>=0.2,<1` |
| Server/transport | Uvicorn `>=0.34,<1`, websockets `>=15,<17` |
| Kiểm tra | pytest `>=8,<10`, jsonschema `>=4,<5`, openapi-spec-validator `>=0.7,<1`, Ruff `0.16.1` |

Cài theo lock để dùng đúng tập dependency. SQLite phải là file; PostgreSQL dùng driver psycopg và database đã tạo. `DATABASE_URL`, `GATEWAY_ID`, `CORS_ORIGINS` bắt buộc. `SESSION_TTL_SECONDS=3600`, `WEB_CONCURRENCY=1`, `UVICORN_WORKERS=1` là giới hạn được validator cưỡng chế. [Common](common/README.md) có toàn bộ default và validation.

`GATEWAY_CREDENTIAL` là key riêng dạng base64url canonical không padding, giải mã ít nhất 32 byte ngẫu nhiên. Thiếu/sai key làm Gateway không xác thực được; HTTP và FE events vẫn hoạt động. V1 dùng telemetry/settings; v2 thêm UI command; v3 cần cho voice, rule và suggestion confirmation, cùng alarm receipt ban đầu. `NLP_URL` tùy chọn; thiếu URL hoặc dịch vụ lỗi dùng exact fallback. `NLP_TIMEOUT_SECONDS` mặc định và tối đa 2 giây. `RECOMMEND_URL` tùy chọn, `RECOMMEND_TIMEOUT_SECONDS` mặc định 5 giây. Cả hai dùng chung Bearer `AI_CREDENTIAL`. Thay cấu hình tiến trình cần restart.

## Cài và chạy bằng PowerShell

Từ repository root, tạo môi trường nếu chưa có rồi cài dependency. Cần Python 3.14 và `uv` trên máy:

```powershell
Set-Location .\src\backend
if (-not (Test-Path .\.venv\Scripts\python.exe)) {
    uv venv --python 3.14 .venv
}
uv pip install --python .venv/Scripts/python.exe -r requirements.lock
uv pip install --python .venv/Scripts/python.exe --no-deps -e .
uv pip check --python .venv/Scripts/python.exe
```

Tại `src/backend`, trong terminal dùng cho môi trường phát triển riêng:

```powershell
New-Item -ItemType Directory -Force -Path .\data | Out-Null
$env:DATABASE_URL = 'sqlite+pysqlite:///./data/michan-demo.db'
$env:GATEWAY_ID = 'gateway-01'
$env:CORS_ORIGINS = '["http://localhost:5173"]'
$env:SESSION_TTL_SECONDS = '3600'
$env:WEB_CONCURRENCY = '1'
$env:UVICORN_WORKERS = '1'
$env:FORWARDED_ALLOW_IPS = ''
```

Có thể dùng `.env` riêng dựa trên [.env.example](../.env.example); biến môi trường ưu tiên hơn file. Inject credential Gateway/AI qua kênh riêng trước startup. Bootstrap prompt mật khẩu ẩn hoặc nhận `BOOTSTRAP_ADMIN_USERNAME/PASSWORD` từ môi trường; CLI không có cờ password trên argv.

Tại `src/backend`, cùng terminal đã cấu hình, chạy theo thứ tự:

```powershell
python -m alembic upgrade head
python -m alembic current
python -m michan_backend.cli bootstrap-admin
python -m michan_backend.cli provision-dashboard --file contracts/examples/dashboard-provisioning.mock.json
python -m michan_backend.gateway.runner --host 127.0.0.1 --port 8000
```

Head là `0005_recommender`: [0001](../migrations/versions/0001_identity_settings.py) tạo identity/settings/guard; [0002](../migrations/versions/0002_dashboard.py) tạo dashboard; [0003](../migrations/versions/0003_device_control.py) thêm command/control/evidence; [0004](../migrations/versions/0004_core_flows.py) thêm voice/suggestion/alert/watermark và cho phép nonmanual command không có khóa; [0005](../migrations/versions/0005_recommender.py) bảo toàn nguồn lệnh, thêm approval_mode, nhóm actions và lịch/cooldown bền vững. Migration không tạo tài khoản hay số đo. Với DB đang dùng, dừng backend và sao lưu trước upgrade; downgrade bị giới hạn cho DB test dùng một lần, không được làm mất core history.

[`cli.py`](cli.py) có đúng hai command. Bootstrap lặp kiểm toàn vẹn và no-op; không reset mật khẩu. Provision nhận manifest JSON, trả CREATED/NO_CHANGE với exit 0, conflict/lỗi nghiệp vụ exit 1, đầu vào sai exit 2. Manifest mẫu dùng gateway-01, dht-01, ldr-01, reed-01, fan-01, servo-01, led-01; đây là DRAFT-MOCK. Provision xong, sensor chưa có current và device chưa có confirmed observation.

Runner dùng một worker, không reload, WebSocket 16 KiB/message, queue Uvicorn 16, tắt compression và protocol ping của Uvicorn để dùng heartbeat ứng dụng. WSS ngoài loopback cần TLS termination ở reverse proxy; runner không có CLI TLS. `FORWARDED_ALLOW_IPS` chỉ liệt kê proxy tin cậy. Dừng hẳn tiến trình cũ trước khi khởi động tiến trình mới.

## Kiểm thử backend

HTTP contract tests đọc [OpenAPI chính thức 1.1.0](../contracts/openapi.json), đủ 20 operations. Peer WebSocket vẫn dùng [draft Gateway](../contracts/drafts/README.md); các candidate HTTP chỉ còn phục vụ kiểm tra tương thích lịch sử. Publication HTTP không chứng nhận review/nghiệm thu FE/HW/AI hoặc promote Gateway/AI.

Các lệnh dưới chạy tại `src/backend` để kiểm tra từng nhóm chức năng trên môi trường test riêng.

```powershell
python -m openapi_spec_validator contracts/openapi.json
python -m pytest tests/unit/test_identity_security.py tests/unit/test_abuse_control.py tests/unit/test_configuration.py tests/unit/test_dashboard_canonical.py tests/unit/test_dashboard_quality.py tests/unit/test_dashboard_continuation.py tests/unit/test_event_hub.py -q -p no:cacheprovider
```

Tại `src/backend`, fixture SQLite tạo DB test riêng:

```powershell
$env:TEST_DATABASE_KIND = 'sqlite'
python -m pytest tests/integration/test_bootstrap.py tests/integration/test_auth_sessions.py tests/integration/test_settings_races.py tests/integration/test_dashboard_current.py tests/integration/test_dashboard_history.py -q -p no:cacheprovider
python -m pytest tests/integration/test_core_flows.py tests/integration/test_core_security.py tests/contract/test_core_candidate.py -q -p no:cacheprovider
```

Tại `src/backend`, nhóm sau cần quyền mở socket loopback và subprocess; NLP và Microbit là peer giả:

```powershell
$env:TEST_DATABASE_KIND = 'sqlite'
python -m pytest tests/unit/test_nlp_adapter.py tests/integration/test_core_transport.py -q -p no:cacheprovider
```

PostgreSQL cần `TEST_DATABASE_KIND=postgresql` và `TEST_DATABASE_URL` riêng, tên DB bắt đầu `test_` hoặc kết thúc `_test`, khác DATABASE_URL. [Fixture](../tests/conftest.py) tạo schema UUID cho từng case rồi dọn schema đó, không fallback SQLite khi PostgreSQL lỗi. Marker `gateway_mock` chỉ port giả; `gateway_transport` dùng HTTP/WebSocket thật trên loopback, vẫn chưa là phần cứng thật.

## Contract, chẩn đoán và giới hạn

[OpenAPI chính thức 1.1.0](../contracts/openapi.json), trạng thái **PUBLISHED**, là nguồn HTTP duy nhất cho 20 operations hiện có. Đọc [API guide/WebSocket](../contracts/frontend-api-guide.md), [delta baseline](../contracts/frontend-api-guide.md#thay-đổi-từ-baseline) và [bàn giao FE/mock, kết quả promotion](../../../docs/BACKEND_FE_INTEGRATION_HANDOFF.md). Candidate core đã SUPERSEDED; candidate 004 là lịch sử. Review FE/HW/AI và nghiệm thu tích hợp vẫn pending, tách biệt với publication theo quyết định người dùng. Frontend hiện có API client, Auth adapter và realtime service; mapping từng nhóm API và browser acceptance vẫn cần nghiệm thu theo feature flag. Gateway/AI contract không đổi.

| Dấu hiệu | Hướng kiểm tra |
| --- | --- |
| SETUP_REQUIRED | Migration, bootstrap, provisioning đúng thứ tự và cùng DB/Gateway ID |
| CONFIGURATION_ERROR / DATA_INTEGRITY_ERROR | Head, singleton marker, catalog/pointer/control rows; không seed lại để che dữ liệu hỏng |
| STORAGE_UNAVAILABLE | Quyền file/DB, lock timeout và retry; lỗi trả an toàn không chứa SQL |
| GATEWAY_UNAVAILABLE | Transport version, current connection, control sync, clock, ledger, alarm receipt v3, LED overlay |
| DEVICE_RESULT_UNRESOLVED | Command UNKNOWN còn active; cần evidence gốc, không có force-unlock API |
| 429 | Gộp request/event refresh, dùng Retry-After; các session cùng user chia sẻ quota |
| Không có event / socket 1013 | Resync HTTP; kiểm subscriber queue, heartbeat, Origin và phiên đăng nhập |
| Settings SYNCED nhưng Gateway UNKNOWN/OFFLINE | Receipt đã lưu và liveness hiện tại là hai dữ liệu khác nhau |

Connection authority, queue, limiter và EventHub nằm trong RAM, không phối hợp nhiều process. DB giữ request identity, history, khóa và evidence; không có retention tự động cho các ledger này. Event publication là best effort, không durable outbox. UNKNOWN có thể chặn thiết bị vô thời hạn nếu mất bằng chứng. Code chưa cung cấp ingress hoàn chỉnh cho mọi enum HW_BUTTON/OFFLINE_RULE/SECURITY của command.

Contract tích hợp: [FE/events](events/README.md), [AI/NLP](voice/README.md), [Gateway/phần cứng](gateway/README.md). Các kết quả kiểm thử lịch sử không chứng nhận checkout hiện tại. Các ma trận race/crash/clock/load mở rộng, review contract, firmware/âm thanh, model accuracy và UAT thật còn cần kiểm chứng riêng. `hardware_verified` của alarm hiện luôn false.

Người mới nên đọc trang này, tiếp đến common và identity; theo luồng dữ liệu qua gateway/dashboard/settings, rồi commands, events và các producer voice/automation/alerts. Mỗi README con dẫn tới symbol và test tương ứng.
