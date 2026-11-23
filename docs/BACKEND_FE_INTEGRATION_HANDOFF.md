# Hoàn thiện phía backend và bàn giao tích hợp FE

Ngày đối chiếu: 2026-11-23. Checkout kiểm tra: `main`, `b0879a72b815d4c404f6c8377c424637ddefef57`; không chuyển branch/reset. Các bổ sung thuộc contract/test/tài liệu backend và metadata OpenAPI của DecisionInput, không đổi nghiệp vụ API. Frontend vẫn mock; chưa triển khai hoặc nghiệm thu FE thật. Không có review/chấp thuận FE/HW/AI được suy ra từ kết quả backend.

## Tài liệu và contract hiện hành

1. [Frontend API guide](../src/backend/contracts/frontend-api-guide.md): danh mục **19 HTTP operations**, auth, errors, async command, settings, quality/pagination, **WebSocket `/api/v1/events`** và cấu hình CORS/URL.
2. [OpenAPI chính thức 1.0.0](../src/backend/contracts/openapi.json): **PUBLISHED, 19 operations**, schema request/response/required/nullable/enums, roles và named examples dùng cho toàn bộ HTTP tích hợp. [Delta từ baseline](../src/backend/contracts/frontend-api-guide.md#thay-đổi-từ-baseline).
3. Trang này: đối chiếu FE/mock, cách chạy local và đầu việc của người phụ trách FE.

Người dùng đã cho phép **promote HTTP contract trong repository ngày 2026-11-23**, thay yêu cầu cũ giữ baseline 12 operations. `openapi.json` là nguồn chính thức duy nhất; candidate core giữ lịch sử với `SUPERSEDED`. Candidate commands 15 operations và các bản trong `specs/` là tài liệu theo giai đoạn. Server `/openapi.json` có version 1.0.0 để kiểm tra drift; artifact chính thức giữ descriptions/examples và metadata. `openapi: 3.1.0` là chuẩn schema, không đổi `/api/v1`. Review FE/HW/AI và nghiệm thu bên ngoài vẫn pending; contract Gateway/AI không được promote. Recommender đã có scheduler, history push, lịch tương lai và group confirmation: [source](../src/backend/michan_backend/recommender/service.py), [tích hợp AI](BACKEND_AI_INTEGRATION.md).

## Bảng ánh xạ FE hiện tại → backend

Đã đọc `src/frontend/src/api/{client,endpoints,mockApi}.js`, toàn bộ services, App, các pages Dashboard/Devices/Voice/History/CommandHistory/Alerts/Settings và SystemPage. Các đường dẫn FE trong bảng chỉ là vị trí bàn giao; không có thay đổi ở frontend trong nhiệm vụ này. Response liệt kê là JSON trực tiếp, không có `success/data`.

| FE hiện tại / lời gọi | Backend: method/path, payload, response | FE cần chỉnh | Client-only / ngoài phạm vi |
| --- | --- | --- | --- |
| `api/client.js`, endpoints `/api/...`; `VITE_API_BASE_URL` fallback localhost:3000; mock bật trừ khi env là `false` | Origin local :8000; tất cả API `/api/v1/...`; thành công DTO, lỗi Problem | Đổi endpoint constants; thêm Bearer/HTTP PATCH; giữ status, media type, code, request_id, Retry-After và body của lỗi; 204 không body. Không coi chỉ đổi env là tích hợp xong. | Không thêm route alias/wrapper vào backend. |
| App hiện không có login/session/role guards | POST auth/login `{username,password}`; GET auth/me; POST auth/logout → 204 | UI login/logout; token memory-only, expires_at 1h; reload login lại; 401 hết phiên, 403 thiếu quyền; role guards cho settings write/command logs/users. | Chưa có signup/reset/đổi password công khai; user do Admin cấp. |
| Dashboard `sensorService.getCurrent()` → `/api/sensors/current` và flat temperature/humidity/light/updatedAt/sensorStatus | GET `/api/v1/sensors/latest` → `{evaluated_at,max_sensor_age_seconds,items:[{sensor_id,type,quantities,...}]}`; GET gateways → connection | Map quantity theo catalog; hiển thị quality/error/freshness riêng, không gộp vào `sensorStatus`. Timestamp nguồn của từng đại lượng; ngưỡng đọc settings. | LDR `raw`, không gắn nhãn lux; không tự lấy 0 cho missing. |
| Dashboard `sensorService.getHistory('today')` | GET `/api/v1/sensor-logs?from=...&to=...&page_size=...` → `{query,items,next_continuation}` | Tính Today theo ngày địa phương rồi UTC; flatten thành chart ở FE, giữ gap/quality; đọc đủ page cần thiết. | Không có `range`/biểu đồ tổng hợp server. `sensorService.getHistory` hiện còn không truyền range vào mockMethod; chuyển sang real query rõ ràng. |
| Dashboard/Devices `deviceService.getAll()`; ID `fan/door/warning_led` | GET `/api/v1/devices` → `{items:[{device_id,type,confirmed_state,last_updated,last_updated_source,manual_override_until,led_alert,...}]}` | Dùng ID catalog, example `fan-01/servo-01/led-01`; lookup gateway_id vào GET gateways. Không mặc định `online=true` khi thiếu field. | Không có health từng actuator; connection là của Gateway. |
| `deviceService.getById(id)` → `/api/devices/{id}` (service có, các page đang đọc collection) | GET devices rồi chọn device_id | Bỏ call detail không tồn tại hoặc implement lookup/cache tại FE. | Không thêm GET device detail chỉ để giữ service mock. |
| Devices `sendCommand(id,action,'manual')`, POST `/api/devices/{id}/command`, cập nhật status ngay khi success | POST `/api/v1/commands` `{client_request_id,device_id,requested_state}` → 202/200 Command hoặc 409 CommandProblem | Map turn_on/off/open/close → ON/OFF/OPEN/CLOSED theo type; bỏ source; giữ UUID qua retry; hiển thị pending/unknown; GET `/commands/{cmd_id}` và đọc devices khi có kết quả. | Không optimistic update thành confirmed_state, không lấy `new Date()` làm bằng chứng thiết bị đã đổi. |
| Voice `voiceService.processCommand(text)` → `/api/voice-command` `{text}`; UI đọc executed/message/intent/deviceId | POST `/api/v1/voice-commands` `{client_request_id,text}` → `{kind:"COMMAND",command}` hoặc `{kind:"ENV_STATUS",environment}` | Phân nhánh kind, status và content-type (409 có cả COMMAND lẫn Problem); giữ request identity; theo dõi command. Đổi LED intents thành LIGHT. | Mic/Web Speech, ngôn ngữ, TTS và câu đọc là FE. Không upload audio, không đọc “đã chạy” khi mới 202. |
| History `historyService.getSensorHistory/getSensorLogs(range)` gọi hai endpoint và mong hai array khác nhau | Một GET `/api/v1/sensor-logs` cho cả table/chart, có sensor_id/gateway_id/from/to/page_size và cursor | Chia sẻ một tập event thay vì request trùng; map measured_at/quantities/quality_summary/is_replay; cursor tiếp theo chỉ có continuation; đổi filter thì reset cursor. | CSV/export, chart aggregation thuộc FE; rõ “dữ liệu đã tải” hoặc đọc hết page trước export. |
| CommandHistory `getAll({range,source,intent,device,status,search})` → `/api/commands/history` | ADMIN GET `/api/v1/command-logs` với from/to/device_id/status/limit/offset → `{items,total,limit,offset}` | Đổi device→device_id, range→cặp thời gian ≤7 ngày; bỏ query source/intent/search; map cmd_id,created_at,raw_text,confidence_score,command_source,executed_status,error_code. Giữ REJECTED riêng; SUCCEEDED không phải chuỗi `success`. | Search/source/intent chỉ lọc tập đã tải; 30 ngày/all time cần thiết kế UI cửa sổ, không giả API hỗ trợ. ENV_STATUS và nhận diện bị từ chối không phải device command logs. HOME_USER không có lịch sử command toàn nhà. |
| Alerts `getAll({status:'all'/'active'/'acknowledged'})`; badge App dùng data.length | GET `/api/v1/alerts?status=ACTIVE` hoặc RESOLVED → `{items,total,limit,offset,alarm_output}` | Enum uppercase; badge active dùng total; map id→alert_id, kind/source_id/timestamps/version; tên/severity/description do FE hiển thị. Nếu tab all, paginate hai status riêng. | Không có server message/title/severity/acknowledged. |
| Alerts `acknowledge(alert.id)` | Không có API tương ứng | Bỏ thao tác acknowledge backend và trạng thái acknowledged; dùng ACTIVE/RESOLVED. | Nếu cần “đã đọc” local sau này phải phân biệt khỏi resolved; không thuộc triển khai BE này. |
| Alerts `acceptRecommendation(alert)` hiện gửi manual command rồi acknowledge alert; chưa có suggestion service | GET `/api/v1/suggestions`; POST `/api/v1/suggestions/{id}/decision` `{decision:'CONFIRM'/'DECLINE'}` → Suggestion có commands[] | Tách UI suggestion; cả nhóm dùng một decision; action list lấy recommendation.actions; device_id/intent/cmd_id cấp suggestion có thể null. Hiển thị kết quả từng commands[]. | Không gọi trực tiếp AI; confirmation không đồng nghĩa thiết bị thành công. Không tạo command thủ công thay decision. |
| Settings GET/PUT `/api/settings`, camelCase operationMode/temperatureThreshold cùng voice/notifications | GET/PATCH `/api/v1/system-settings`; PATCH `{expected_version,away_mode,automation_mode,...}` → settings và gateway_sync | `home`→away_mode=false, `away`→true. Suggest/Auto control riêng; lưu version, gửi field đổi; 409 đọc lại/cho người dùng xử lý. Chỉ ADMIN write. | Voice.language/ttsEnabled và notifications là local FE preferences, không gửi/lưu backend. Notification local không tắt detection/alarm. |
| VoicePage đọc `settings.voice.ttsEnabled`; `SETTINGS_UPDATED_EVENT` do settingsService phát sau save | Không có field TTS trong GET settings | Tách local preference store/event khỏi server settings; không chặn voice vì “thiếu voice.ttsEnabled” từ backend. | Local DOM event không thay WebSocket backend. |
| Không có realtime service; pages chủ yếu tải khi mount/refresh | WS `/api/v1/events`: Origin + auth frame, 7 invalidation types | Thêm reconnect/heartbeat/debounce + GET snapshot; token không nằm URL. Đọc guide cho owner/Admin và resync. | Không có event replay/durable cursor. |
| `SystemPage` import mock systemNodes; screen đang comment trong App | GET gateways cho connection ONLINE/OFFLINE/UNKNOWN | Nếu bật lại trang, chỉ hiển thị dữ liệu server thực sự có. | Không có endpoint node health, CPU, AI uptime hoặc firmware diagnostics cho FE. |

## Chạy backend local, database riêng

Python **3.14**; dependency theo `src/backend/requirements.lock` và `pyproject.toml` (bao gồm pytest/jsonschema/OpenAPI validator để dùng peer/test). Từ root repository, PowerShell:

```powershell
$backend = (Resolve-Path .\src\backend).Path
Set-Location $backend
if (-not (Test-Path .\.venv\Scripts\python.exe)) {
    uv venv --python 3.14 .venv
}
uv pip install --python .venv/Scripts/python.exe -r requirements.lock
uv pip install --python .venv/Scripts/python.exe --no-deps -e .
uv pip check --python .venv/Scripts/python.exe
$python = Join-Path $backend '.venv/Scripts/python.exe'
```

Tạo **thư mục mới duy nhất** ngoài DB dev đang dùng. Không copy/sửa `.env` thật; đổi working directory của server sang thư mục mới để Settings không đọc `.env` trong backend. Dùng port khác nếu 8000 đã có tiến trình; không kill server đang dùng.

```powershell
$demoRoot = Join-Path ([IO.Path]::GetTempPath()) ('michan-fe-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $demoRoot | Out-Null
$env:DATABASE_URL = 'sqlite+pysqlite:///' + ((Join-Path $demoRoot 'backend.db') -replace '\\','/')
$env:GATEWAY_ID = 'test-gateway'
$env:CORS_ORIGINS = '["http://localhost:5173","http://127.0.0.1:5173"]'
$env:SESSION_TTL_SECONDS = '3600'
$env:WEB_CONCURRENCY = '1'
$env:UVICORN_WORKERS = '1'
$env:FORWARDED_ALLOW_IPS = ''
$env:NLP_URL = ''
$env:RECOMMEND_URL = ''
$env:AI_CREDENTIAL = ''
$env:BOOTSTRAP_ADMIN_USERNAME = 'Demo Admin'
Remove-Item Env:BOOTSTRAP_ADMIN_PASSWORD -ErrorAction SilentlyContinue
# Key local ngẫu nhiên mới, không log/commit; cấp riêng cùng giá trị cho peer.
$env:GATEWAY_CREDENTIAL = & $python -c 'import secrets; print(secrets.token_urlsafe(32))'
$catalog = Join-Path $demoRoot 'catalog.json'
# Reuse fixture catalog hiện có, thay gateway_id thành test-gateway trong bản tạm.
@'
import json, sys
from pathlib import Path
from tests.dashboard_support import manifest
Path(sys.argv[1]).write_text(json.dumps(manifest()), encoding="utf-8")
'@ | & $python - $catalog
Set-Location $demoRoot
& $python -m alembic -c (Join-Path $backend 'alembic.ini') upgrade head
& $python -m alembic -c (Join-Path $backend 'alembic.ini') current
& $python -m michan_backend.cli bootstrap-admin
& $python -m michan_backend.cli provision-dashboard --file $catalog
& $python -m michan_backend.gateway.runner --host 127.0.0.1 --port 8000
```

Bootstrap hỏi password bằng prompt ẩn; không có credential mặc định. Head cần thấy **0005_recommender**, không 0006. Chạy upgrade chỉ DB demo vừa tạo, không downgrade/modify DB đang dùng. Bootstrap không reset password nếu chạy lại. Catalog là DRAFT-MOCK với fan-01, servo-01, led-01, dht-01, ldr-01, reed-01; provisioning chỉ tạo catalog, chưa có sensor values/confirmed device state.

Mở `http://127.0.0.1:8000/docs`, login tài khoản vừa bootstrap, Authorize token trong phiên công cụ local. GET latest/devices ban đầu NO_DATA/UNKNOWN là đúng. Không bật Swagger persist authorization. Tạo một tài khoản HOME_USER bằng POST users (Admin) để kiểm tra 403/settings read và ownership; không dùng token Gateway làm session người dùng.

NLP_URL trống cho phép exact fallback tiếng Việt: “bật quạt”, “tắt quạt”, “bật đèn”, “tắt đèn”, “mở cửa”, “đóng cửa”, “xem môi trường”. RECOMMEND_URL trống **không phát sinh suggestion AI tự nhiên**. Khi cần AI thật, chạy service riêng theo [AI integration](BACKEND_AI_INTEGRATION.md) và cấu hình URL/credential trước startup; không cần sửa core-ai hoặc gọi AI từ FE.

## Peer Gateway mô phỏng cho màn hình local

Peer có sẵn và được regression dùng là [tests/fakes/command_peer.py](../src/backend/tests/fakes/command_peer.py), protocol v3. Các `tools.core_demo`, `test_core_demo.py` trong tài liệu lịch sử không phải entry point được bàn giao: chúng không nằm đầy đủ trong checkout tracked hiện hành. Không khôi phục tools/offline v4 để chạy demo.

Có thể chạy snippet sau ở **terminal thứ hai**, tại `src/backend`, dùng **cùng GATEWAY_CREDENTIAL** của server demo được truyền riêng qua môi trường. Không ghi key vào snippet/file/log. Peer này chỉ kết nối loopback `test-gateway` và catalog fixture trên; dừng Ctrl+C. Đừng gắn vào Gateway/DB đang vận hành.

```powershell
@'
import json, os, time
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4
from websockets.sync.client import connect
from tests.fakes.command_peer import CommandPeer

def connection(**options):
    return connect("ws://127.0.0.1:8000/ws/v1/gateway",
        additional_headers={"Authorization": "Bearer " + os.environ["GATEWAY_CREDENTIAL"]},
        compression=None, ping_interval=None, proxy=None, **options)

class LocalPeer(CommandPeer):
    def handle(self, frame):
        if frame["type"] == "settings.snapshot":
            self.send({"type": "settings.applied", "gateway_id": "test-gateway",
                       "config_version": frame["config_version"]})
        else:
            super().handle(frame)

peer = LocalPeer(SimpleNamespace(connect=connection), version=3)
next_sample, report_sequence = 0, 1
try:
    while True:
        if time.monotonic() >= next_sample:
            now = datetime.now(UTC).isoformat()
            for sensor, values in (("dht-01", {"temperature": 26, "humidity": 60}),
                                   ("ldr-01", {"light": 400}), ("reed-01", {"door_open": 0})):
                peer.send({"type": "telemetry.event", "gateway_id": "test-gateway",
                    "sensor_id": sensor, "event_id": str(uuid4()), "measured_at": now,
                    "is_replay": False, "measurements": values})
            # Refresh the explicitly synthetic INACTIVE LED observation.
            report_sequence += 1
            peer.send({"type": "led.alert.state", "gateway_id": "test-gateway",
                "device_id": "led-01", "ledger_id": peer.ledger,
                "sync_id": peer.syncs["led-01"]["sync_id"], "report_sequence": report_sequence,
                "source_revision": peer.revisions["led-01"], "state": "INACTIVE", "reasons": [],
                "observed_at": now, "clock_status": "TRUSTED"})
            next_sample = time.monotonic() + 4
        try:
            frame = json.loads(peer.socket.recv(timeout=1), parse_float=Decimal)
        except TimeoutError:
            continue
        peer.validate(frame)
        if frame["type"] == "command.execute":
            peer.evidence(frame)  # Synthetic APPLIED evidence, no physical device.
        elif frame["type"] not in {"command.receipt", "telemetry.result"}:
            peer.handle(frame)
finally:
    peer.close()
'@ | .\.venv\Scripts\python.exe -B -
```

Peer phát sample mỗi 4s, xác nhận settings, nhận command và gửi evidence giả; `/devices` chỉ có trạng thái xác nhận sau command tương ứng. Alarm receipt `UNSUPPORTED`, LED INACTIVE là observation tổng hợp cố định; snippet **không mô phỏng arbiter an toàn/alarm thật**. Peer không có durable execution ledger; dừng/restart khi còn PENDING có thể dẫn UNKNOWN. Không dùng nó để chứng minh recovery/cắt điện/độ bền hay nghiệm thu quạt/cửa/âm thanh thật. Không giả source OFFLINE_RULE.

Đối với bộ dữ liệu phong phú, dùng **fixture/test hiện có** dưới đây (test tự tạo DB tạm riêng, không seed DB demo/DB thật):

| Ca cần đối chiếu | Fixture/test tái lập | Giới hạn |
| --- | --- | --- |
| Command pending → success/failure, retry identity, unknown | test_command_nominal, test_command_idempotency, test_command_recovery | Peer evidence là tổng hợp; UNKNOWN cần đọc kết quả, không resend. |
| Sensor lỗi/thiếu/cũ/replay và cursor | test_dashboard_latest_api, test_dashboard_measurement_errors, test_dashboard_history_api | Không suy missing thành 0, dùng test clock/fixture. |
| TEMP_RULE Suggest, decline, expire | test_core_flows, test_core_transport | Rule cần FAN OFF đã xác nhận, không active/manual lock, mẫu nhiệt độ **>** threshold còn mới. Provision đơn thuần chưa đủ; manual fan OFF tạo khóa 30 phút nên không lập tức sinh suggestion. |
| Group recommendation, kết quả từng command | test_recommender_transport và test_core_candidate | Dùng `tests/recommender_support.py` qua seam test, không mở endpoint injection cho FE. |
| SECURITY ACTIVE→RESOLVED / SENSOR_FAULT | test_core_flows | Mẫu reed mới khi away_mode=true; giá trị lỗi mới tạo fault, mẫu hợp lệ sau giải quyết. Tắt notification FE không tác động. |
| Auth WS, invalidation, owner/Admin, logout | test_core_security, test_core_flows | Test client/loopback, không phải browser FE thật. |

## Verification lịch sử trước promotion HTTP

Các lệnh và kết quả dưới đây được giữ làm **lịch sử trước promotion**, không phải hướng dẫn chọn contract hiện hành. Các lệnh regression chọn lọc chạy từ `src/backend`; fixtures trong `tests/conftest.py` dùng SQLite file dưới tmp_path với `_env_file=None`, không đọc/sửa DB từ `.env` thật. Transport fixtures dùng DB test riêng cho process con.

```powershell
$env:TEST_DATABASE_KIND = 'sqlite'
.\.venv\Scripts\python.exe -B -m openapi_spec_validator contracts/drafts/core/openapi.core.draft.json
.\.venv\Scripts\python.exe -B -m pytest tests/contract/test_core_candidate.py tests/contract/test_command_http.py tests/contract/test_settings_validation.py tests/contract/test_dashboard_latest_api.py tests/contract/test_dashboard_history_api.py tests/integration/test_core_flows.py tests/integration/test_core_security.py tests/integration/test_recommender_transport.py tests/integration/test_auth_sessions.py tests/integration/test_settings_permissions.py -q -p no:cacheprovider
.\.venv\Scripts\python.exe -B -m pytest tests/contract/test_command_history.py tests/contract/test_command_reads.py -q -p no:cacheprovider
.\.venv\Scripts\python.exe -m ruff check michan_backend/automation/router.py tests/contract/test_core_candidate.py
git diff --check
```

Kết quả thực chạy ngày 2026-11-23, Python 3.14.7:

| Kiểm chứng | Kết quả thực tế |
| --- | --- |
| Lượt regression chọn lọc 10 file trong lệnh pytest đầu tiên ở trên, trước bổ sung test DecisionInput cuối cùng | **166 passed**, 215.44 giây; một cảnh báo deprecation có sẵn của Starlette TestClient/httpx. |
| Chạy lại `tests/contract/test_core_candidate.py` sau bổ sung metadata `oneOf` cuối cùng cho DecisionInput | **6 passed**, 18.86 giây. Đây là lượt chạy lại, không cộng vào 166 để tuyên bố số test độc lập. Kiểm tra đủ 19 operations, schema/examples candidate và runtime, roles/events, decision exclusivity, nhóm command có kết quả SUCCEEDED/FAILED riêng. |
| `test_command_history.py` và `test_command_reads.py` | **16 passed**, 28.82 giây; bổ sung kiểm tra pagination, filters và ownership. |
| OpenAPI validator trên candidate cuối cùng | **OK**. |
| Ruff trên router metadata và test được sửa | **All checks passed**. |
| Kiểm tra liên kết Markdown local và `git diff --check` | **Đạt**: 222 liên kết trong 11 file Markdown, không có liên kết hỏng; không có lỗi whitespace trong diff. |
| Gate giữ nguyên `tests/contract/test_openapi_consistency.py::test_all_operations_match_openapi_contract` | **1 failed**, assertion đếm operation `19 == 12`. Đây là lỗi thực do shared baseline chưa được promote, không phải XFAIL và không được tính là pass. |
| Smoke theo runbook local với database mới, backend thật và peer v3 mô phỏng | **Passed, exit 0**: migration tới 0005, bootstrap, provision, telemetry, settings SYNCED, command 202 → SUCCEEDED, retry cùng identity, voice fallback ENV_STATUS và logout. Các process của lượt chạy thành công đã dừng và database của lượt đó đã được xóa. |

**Tại checkpoint trước promotion**, shared-baseline parity là gate chưa đạt và yêu cầu khi đó là chưa promote. Kết quả fail được giữ nguyên; quyết định người dùng mới và kết quả promotion được ghi riêng bên dưới. Không xóa/skip/xfail kiểm thử để che mismatch. Smoke xác minh giao thức backend/peer với evidence tổng hợp, không xác minh thiết bị vật lý. Không chạy full suite, PostgreSQL, browser FE thật, hardware/AI thật hay triển khai cloud trong gói này.

## Publication HTTP 1.0.0 ngày 2026-11-23

Quyết định của người dùng chỉ công bố HTTP contract trong source. Bản chính thức [openapi.json](../src/backend/contracts/openapi.json) có `info.version=1.0.0`, `x-status=PUBLISHED`, đủ 19 operations `/api/v1`; chuẩn OpenAPI vẫn `3.1.0`. Runtime `michan_backend/main.py` được đồng bộ version/status/source metadata; không thay xử lý request hoặc nghiệp vụ. Candidate 0.7.1-core-draft được đánh dấu SUPERSEDED và trỏ về bản chính thức.

Đã đối chiếu baseline 12 operations, candidate cuối phiên bàn giao và runtime: method/path/operationId, request, required/nullable, enums/constraints, auth/roles, response codes/media types, Problem errors/headers, pagination, settings version, command/voice identity, decision và nhóm recommendation. Trong 12 operation cũ, chỉ GET devices có delta wire schema đã có sẵn trong runtime: `last_updated_source` và `led_alert`. Cả 7 operation bổ sung và toàn bộ `paths/components` (gồm **59 embedded examples**) được giữ nguyên từ candidate; không generate đè từ runtime. Example devices ngoài OpenAPI được thêm hai field tương ứng. Chi tiết: [delta và danh mục API](../src/backend/contracts/frontend-api-guide.md#thay-đổi-từ-baseline).

Test loader HTTP hiện đọc bản chính thức; manifest kiểm từng bộ method/path/operationId, không chỉ số lượng. Gate kiểm toàn bộ request/response/schema/security/headers vẫn giữ; parameter comparison chuẩn hóa annotation nhưng vẫn kiểm defaults và constraints. Các test tương thích lịch sử 004/Gateway giữ draft riêng. Không thêm skip/xfail hoặc nới assertion nghiệp vụ.

Các file cập nhật trong lượt promotion (đường dẫn tính từ root):

- Artifact/examples: `src/backend/contracts/openapi.json`, `src/backend/contracts/drafts/core/openapi.core.draft.json`, `src/backend/contracts/examples/dashboard-responses.json`.
- Runtime metadata: `src/backend/michan_backend/main.py`. Thay đổi `automation/router.py` của phiên bàn giao trước được giữ nguyên.
- Loader: `src/backend/tests/http_contract_support.py` (mới); `tests/unit/test_abuse_control.py` chuyển sang artifact chính thức.
- Contract tests dưới `src/backend/tests/contract/`: `test_auth_api.py`, `test_auth_policy.py`, `test_command_candidate.py`, `test_command_examples.py`, `test_command_http.py`, `test_core_candidate.py`, `test_dashboard_catalog_api.py`, `test_openapi_consistency.py`, `test_settings_api.py`, `test_users_api.py`; inventory HTTP trong `src/backend/tests/integration/test_gateway_http_compatibility.py`.
- Tài liệu dưới `src/backend/`: `README.md`, `contracts/README.md`, `contracts/drafts/README.md`, `contracts/frontend-api-guide.md`, `michan_backend/README.md` và README của `commands`, `dashboard`, `identity`, `system_settings`, `voice`.
- Tài liệu backend dưới `docs/`: trang này, `BACKEND_OVERVIEW.md`, cùng các liên kết/trạng thái HTTP trong `BACKEND_AI_INTEGRATION.md`, `BACKEND_HW_INTEGRATION.md`, `BACKEND_HW_SIMULATION_HANDOFF.md`. Contract AI/Gateway và kết quả kiểm thử lịch sử không đổi.

`src/backend/contracts/README.md` đã có sẵn trong `.git/info/exclude` trước nhiệm vụ; file local đã được cập nhật, không sửa ignore hoặc stage file. Delta/danh mục để gửi FE cũng nằm trong guide và artifact chính thức, không phụ thuộc README bị exclude.

Kiểm thử promotion dùng Python 3.14.7 và SQLite tạm riêng; không đọc `.env` để chọn DB vận hành. Không chạy full suite, PostgreSQL, browser FE, model AI hay hardware thật. Kết quả mới được ghi riêng dưới đây, không thay kết quả fail trước promotion.

Lệnh kiểm chứng promotion từ `src/backend` (mỗi lượt dùng `--basetemp` riêng dưới thư mục tạm, không dùng DB dev):

```powershell
$env:TEST_DATABASE_KIND = 'sqlite'
$python = '.\.venv\Scripts\python.exe'
& $python -B -m openapi_spec_validator contracts/openapi.json
& $python -B -m pytest tests/contract -q -p no:cacheprovider --basetemp=../../tmp/http-promotion-contracts-20261123 --junitxml=../../tmp/http-promotion-contracts-20261123.xml
& $python -B -m pytest tests/contract/test_core_candidate.py tests/contract/test_dashboard_catalog_api.py::test_safe_catalog_errors tests/contract/test_auth_policy.py::test_concurrent_real_http_requests_obey_remaining_user_budget tests/contract/test_settings_api.py::test_settings_concurrent_budget_admission tests/contract/test_users_api.py::test_users_concurrent_requests_cannot_exceed_remaining_budget tests/contract/test_openapi_consistency.py::test_all_operations_match_openapi_contract -q -p no:cacheprovider --basetemp=../../tmp/http-promotion-repaired-20261123 --junitxml=../../tmp/http-promotion-repaired-20261123.xml
& $python -B -m pytest tests/integration/test_core_flows.py tests/integration/test_core_security.py tests/integration/test_recommender_transport.py tests/integration/test_auth_sessions.py tests/integration/test_settings_permissions.py tests/integration/test_command_idempotency.py tests/integration/test_command_recovery.py tests/integration/test_command_override.py tests/integration/test_gateway_http_compatibility.py -q -p no:cacheprovider --basetemp=../../tmp/http-promotion-regression-20261123 --junitxml=../../tmp/http-promotion-regression-20261123.xml
& $python -B -m pytest tests/unit/test_abuse_control.py tests/unit/test_contract_semantic_comparison.py -q -p no:cacheprovider
& $python -B -m ruff check --no-cache michan_backend/main.py michan_backend/automation/router.py tests/http_contract_support.py tests/contract/test_auth_api.py tests/contract/test_auth_policy.py tests/contract/test_command_candidate.py tests/contract/test_command_examples.py tests/contract/test_command_http.py tests/contract/test_core_candidate.py tests/contract/test_dashboard_catalog_api.py tests/contract/test_openapi_consistency.py tests/contract/test_settings_api.py tests/contract/test_users_api.py tests/integration/test_gateway_http_compatibility.py tests/unit/test_abuse_control.py
git diff --check
```

Lượt chạy contract suite đã phát hiện lỗi harness ở test concurrency: mỗi thread mở thêm một `TestClient` lifespan cho cùng app, khiến scheduler bị đóng từ event loop khác (`The future belongs to a different loop`). Đã tái hiện riêng trước khi sửa test; không phải schema drift. Test nay gửi đồng thời 8 request qua portal của một app lifespan, vẫn giữ nguyên assertion **3 HTTP 200 / 5 HTTP 429** sau 117 lượt đọc. Không sửa scheduler, rate limiter hoặc runtime nghiệp vụ.

Cùng cách mở lồng lifespan xuất hiện ở 10 ca catalog error và các ca concurrency settings/users; đã dùng client của fixture duy nhất, giữ nguyên assertions status/code/CORS, quota và database side effects. Test nhóm suggestion còn phụ thuộc cửa sổ freshness LED 8 giây trong lúc validate schema: một lượt trả 409 khi observation đã hết hạn trên máy bận. Ca này đã được chuyển sang clock cố định đồng bộ backend/peer **sau readiness**, phát observation mới và đợi đọc lại trước decision; vẫn kiểm PENDING, retry cùng nhóm và SUCCEEDED/FAILED độc lập. Không thay freshness/expiry policy hoặc test nghiệp vụ thời gian khác.

| Kiểm chứng promotion | Kết quả thực tế |
| --- | --- |
| Tái hiện trước sửa: core candidate và gate shared/runtime | **6 passed, 1 failed**, 32.71 giây; gate fail `19 == 12`. |
| Đối chiếu artifact chính thức/runtime, inventory, examples, quota và semantic-comparison unit tests | **49 passed**, 40.05 giây; bao gồm gate parity, không phải chỉ kiểm số operations. |
| Contract suite ban đầu, khởi chạy trước khi sửa harness | **504 passed, 16 failed**, 1360.282 giây theo JUnit; 520 ca, 0 errors, 0 skipped. Cả 16 failure đều là `The future belongs to a different loop`: 1 auth concurrency, 10 catalog errors, 2 settings concurrency và 3 users concurrency. |
| Regression chọn lọc 9 file integration trong lệnh trên | **70 passed**, 623.08 giây; auth/session, quyền settings, retry identity, recovery/UNKNOWN, manual lock, core realtime/security, recommendation nhóm và độc lập credential/quota HTTP–Gateway. |
| Chạy lại sau sửa harness: core contract, 10 catalog errors, concurrency auth/settings/users và gate chính thức | **24 passed**, 50.40 giây; không skip/xfail. Có test trùng các lượt khác, không cộng để tuyên bố tổng test độc lập. |
| OpenAPI validator và 59 embedded examples | **OK**; examples được validate với cả artifact chính thức và schema runtime bằng Decimal/FormatChecker, gồm voice 409 hai media types và suggestion nhóm. |
| Ruff trên 15 file Python có thay đổi hoặc được giữ từ phiên bàn giao | **All checks passed**. |
| Liên kết local và whitespace | **316 liên kết trong 15 Markdown và 2 link OpenAPI: không lỗi**; `git diff --check` exit 0. |

Đã đối chiếu từng node ID trong JUnit của lượt contract suite ban đầu với lượt **24 passed** sau sửa: **toàn bộ 16 ca từng fail đều đã pass**, không còn failure chưa được xử lý trong kết quả đã thu thập. Lượt ban đầu vẫn được ghi là fail; không tuyên bố đã chạy lại toàn bộ contract suite thành một lượt 520/520 pass. Các ca còn lại đã pass ở lượt ban đầu, và gate chính thức cũng pass trong lượt chạy lại. Kết quả contract/repaired/regression được lưu ở các file JUnit nêu trong lệnh trên; chúng là bằng chứng kiểm thử local, không phải artifact contract để FE lựa chọn.

Các warning còn lại là deprecation có sẵn của Starlette TestClient/httpx và SQLite datetime adapter (regression); không đổi dependency trong nhiệm vụ promotion. Các lượt chẩn đoán trung gian được phân biệt với lượt chạy lại cuối: ngoài lỗi lifespan và LED hết hạn, thử cố định clock trước readiness từng gây timeout chờ alarm; thiết lập cuối chỉ cố định sau readiness và đã pass trong 24 test trên. Những kết quả này không phải browser/AI model/hardware acceptance.

## Checklist bàn giao cho FE

- [ ] Làm API adapter `/api/v1`, DTO trực tiếp, Problem errors/Retry-After, 204 và content-type 409 voice.
- [ ] Login/logout/session memory-only, TTL, 401/403 và role guard; có cả tài khoản Admin/Home User khi kiểm thử.
- [ ] Map catalog ID/enum/unit và quantity quality/freshness; phân biệt connection, confirmed_state và LED safety overlay.
- [ ] Command/voice có UUID ổn định cho retry cùng ý định; PENDING/UNKNOWN/FAILED/REJECTED/SUCCEEDED tách riêng; GET kết quả và devices; không phát lại hành động tự động.
- [ ] Settings PATCH/version conflict, Home/Away tách Suggest/Auto, saved tách Gateway SYNCED; tách local voice/TTS/notifications.
- [ ] Alerts ACTIVE/RESOLVED, badge total; bỏ acknowledge; tách suggestions decision, nullable group fields, commands[] và kết quả từng command theo quyền.
- [ ] Thực hiện filter/timezone/cursor/offset đúng từng endpoint; loại query mock không hỗ trợ; nêu phạm vi dữ liệu cho search/chart/CSV.
- [ ] WS Origin/auth frame/ping-pong/reconnect/resync + invalidation dirty-during-fetch; không token URL.
- [ ] Chạy acceptance ở browser với backend local: happy path, mất response, 401/403/409/422/429, hết hạn suggestion, sensor lỗi/cũ, WS reconnect. Ghi contract version 1.0.0 và evidence; sau đó mới quyết định nghiệm thu tích hợp. HTTP contract đã được công bố, không chờ browser acceptance để đổi lại nhãn draft.

Điểm còn mở: review FE/HW/AI và nghiệm thu tích hợp bên ngoài; UI cho ownership không được đọc command tự động/người khác; cách trình bày all-status/search/window dài ngoài API; nghiệm thu thật phần cứng/âm thanh và browser speech/TTS; cấu hình HTTPS/CORS/domain triển khai. Offline execution, OFFLINE_RULE ingress, Gateway v4 và migration 0006 **ngoài phạm vi**, không là việc phải khôi phục để hoàn tất FE handoff local. Chưa commit/push/PR/merge/deploy.
