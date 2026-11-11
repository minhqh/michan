"""T015 smoke evidence only; T019/T059 add real auth/limiter routes later."""
import json
from pathlib import Path

from fastapi import Depends
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from pydantic import BaseModel, ConfigDict
import pytest
from sqlalchemy import event

from michan_backend.common.db import DataIntegrityError, StorageUnavailable
from michan_backend.common.errors import CODES, Problem
from michan_backend.main import require_abuse_control

ORIGIN = "http://localhost:5173"
SPEC = Path(__file__).resolve().parents[2] / "contracts/openapi.json"


@pytest.fixture
def probe_app(app_factory):
    app = app_factory()
    app.state.probe_calls = 0
    # Deliberate fault only for the foundation's unavailable-wiring probe.
    # Real-route tests below construct a separate app with the real controller.
    app.state.abuse_control = None

    @app.api.api_route("/probe", methods=["GET", "POST", "PATCH"])
    def probe():
        app.state.probe_calls += 1
        return {"probe": True}

    @app.api.get("/problem/{code}")
    def problem(code: str):
        raise Problem(code, retry_after=3 if code == "RATE_LIMITED" else None)

    @app.api.get("/unexpected")
    def unexpected():
        raise RuntimeError("sentinel-password sentinel-token SQL SELECT secret")

    @app.api.get("/storage")
    def storage():
        raise StorageUnavailable()

    @app.api.get("/integrity")
    def integrity():
        raise DataIntegrityError()

    @app.api.get("/database-error")
    def database_error():
        with app.state.engine.connect() as connection:
            connection.exec_driver_sql("SELECT * FROM sentinel_missing_secret_table")

    @app.api.get("/admission", dependencies=[Depends(require_abuse_control)])
    def admission():
        pytest.fail("Unconfigured admission must fail closed")

    class Body(BaseModel):
        model_config = ConfigDict(extra="forbid")
        username: str

    @app.api.post("/validation")
    def validation(body: Body):
        return {"ok": True}

    return app


@pytest.mark.parametrize("method", ["GET", "POST", "PATCH"])
def test_foundation_preflight_has_no_business_or_database_effect(probe_app, db_engine, method):
    statements = []
    def observe(conn, cursor, statement, parameters, context, many):
        statements.append(statement)
    event.listen(db_engine, "before_cursor_execute", observe)
    try:
        with TestClient(probe_app) as client:
            response = client.options("/probe", headers={
                "Origin": ORIGIN, "Access-Control-Request-Method": method,
                "Access-Control-Request-Headers": "Authorization, Content-Type",
            })
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == ORIGIN
        assert set(response.headers["access-control-allow-methods"].split(", ")) == {"GET", "POST", "PATCH"}
        assert "access-control-allow-credentials" not in response.headers
        assert probe_app.state.probe_calls == 0
        assert probe_app.state.abuse_control is None
        assert statements == []
    finally:
        event.remove(db_engine, "before_cursor_execute", observe)


@pytest.mark.parametrize("changes", [
    {"Origin": "https://untrusted.test"},
    {"Access-Control-Request-Method": "DELETE"},
    {"Access-Control-Request-Headers": "X-Unsupported"},
])
def test_foundation_invalid_preflight(probe_app, changes):
    with TestClient(probe_app) as client:
        response = client.options("/probe", headers={
            "Origin": ORIGIN, "Access-Control-Request-Method": "GET", **changes,
        })
    assert response.status_code == 400
    assert probe_app.state.probe_calls == 0


@pytest.mark.parametrize("code", list(CODES))
def test_foundation_problem_contract_and_cors(probe_app, code):
    with TestClient(probe_app) as client:
        response = client.get("/problem/" + code + "?password=sentinel-query", headers={
            "Origin": ORIGIN, "Authorization": "Bearer sentinel-bearer",
        })
    assert response.status_code == CODES[code][0]
    assert response.headers["content-type"] == "application/problem+json"
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert "Retry-After" in response.headers["access-control-expose-headers"]
    assert "access-control-allow-credentials" not in response.headers
    assert "sentinel" not in response.text
    document = json.loads(SPEC.read_text(encoding="utf-8"))
    schema = {"$ref": "#/components/schemas/Problem", "components": document["components"]}
    Draft202012Validator(schema).validate(response.json())
    assert response.json()["code"] == code
    assert response.json()["instance"] == "/problem/" + code
    if response.status_code == 429:
        assert response.headers["retry-after"] == "3"
        assert response.headers["cache-control"] == "no-store"
    if response.status_code == 401:
        assert response.headers["www-authenticate"] == "Bearer"


def test_foundation_unexpected_failure_is_safe_even_in_logs(probe_app, caplog):
    # Default raise_server_exceptions=True verifies the boundary consumes the
    # already-rendered safe 500, instead of letting Uvicorn dump its traceback.
    with TestClient(probe_app) as client:
        response = client.get("/unexpected?token=sentinel-query", headers={
            "Origin": ORIGIN, "Authorization": "Bearer sentinel-bearer",
        })
    assert response.status_code == 500
    assert response.json()["code"] == "INTERNAL_ERROR"
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert "sentinel" not in response.text
    backend_logs = [record for record in caplog.records if record.name == "michan_backend"]
    assert backend_logs
    assert all("sentinel" not in record.getMessage() and record.exc_info is None for record in backend_logs)
    assert any(response.json()["request_id"] in record.getMessage() for record in backend_logs)


@pytest.mark.parametrize(("path", "code"), [
    ("/storage", "STORAGE_UNAVAILABLE"), ("/integrity", "DATA_INTEGRITY_ERROR"),
    ("/admission", "ABUSE_CONTROL_UNAVAILABLE"),
    ("/database-error", "STORAGE_UNAVAILABLE"),
])
def test_foundation_failure_wiring(probe_app, path, code):
    with TestClient(probe_app) as client:
        response = client.get(path, headers={"Origin": ORIGIN})
    assert response.status_code == 503
    assert response.json()["code"] == code
    assert "sentinel" not in response.text


@pytest.mark.parametrize(("body", "status", "code"), [
    (b'{"username":', 400, "INVALID_JSON"),
    (b'{"sentinel-password": "sentinel-value"}', 422, "VALIDATION_ERROR"),
    (b'{"username": ["sentinel-password"]}', 422, "VALIDATION_ERROR"),
])
def test_foundation_validation_does_not_echo_input(probe_app, body, status, code):
    with TestClient(probe_app) as client:
        response = client.post("/validation", content=body, headers={"Content-Type": "application/json"})
    assert response.status_code == status
    assert response.json()["code"] == code
    assert "sentinel" not in response.text


def test_cors_does_not_block_non_browser_clients(probe_app):
    with TestClient(probe_app) as client:
        response = client.get("/probe", headers={"Origin": "https://untrusted.test"})
        direct = client.get("/probe")
    assert response.status_code == direct.status_code == 200
    assert "access-control-allow-origin" not in response.headers
    assert probe_app.state.probe_calls == 2


def test_production_factory_mounts_identity_settings_and_does_not_seed(app_factory, db_engine):
    app = app_factory()
    assert set(app.api.openapi()["paths"]) == {
        "/api/v1/auth/login", "/api/v1/auth/me", "/api/v1/auth/logout",
        "/api/v1/users", "/api/v1/users/{user_id}/role", "/api/v1/system-settings"}
    assert app.state.abuse_control.snapshot() == {}
    with TestClient(app) as client:
        for path in ("/api/v1/system-settings",):
            assert client.get(path).status_code == 401
        response = client.post("/api/v1/auth/login", json={"username": "Minh", "password": "test-pass"})
        assert response.status_code == 503 and response.json()["code"] == "SETUP_REQUIRED"
    from sqlalchemy import select
    from michan_backend.identity.models import User
    from michan_backend.system_settings.models import SystemSettings
    with db_engine.connect() as conn:
        assert conn.execute(select(User)).first() is None
        assert conn.execute(select(SystemSettings)).first() is None

# US1 real-route coverage. Probe tests above remain foundation-only evidence.
from tests.auth_support import PASSWORD, bearer, login, business_snapshot


def test_real_login_throttle_counts_failures_before_validation(auth_client, auth_app, db_engine, fake_clock):
    before = business_snapshot(db_engine)
    for _ in range(10):
        assert auth_client.post("/api/v1/auth/login", json={}).status_code == 422
    counters = auth_app.state.abuse_control.snapshot()
    response = auth_client.post("/api/v1/auth/login", content=b"{invalid", headers={"Origin": ORIGIN})
    assert response.status_code == 429
    assert response.json()["code"] == "RATE_LIMITED"
    assert response.headers["retry-after"] == "60"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert "Retry-After" in response.headers["access-control-expose-headers"]
    assert business_snapshot(db_engine) == before
    assert auth_app.state.abuse_control.snapshot() == counters
    fake_clock.advance(monotonic_ns=59_999_999_999)
    assert auth_client.post("/api/v1/auth/login", json={}).headers["retry-after"] == "1"
    fake_clock.advance(monotonic_ns=1)
    assert auth_client.post("/api/v1/auth/login", json={}).status_code == 422
    assert business_snapshot(db_engine) == before  # no request replay


def test_sessions_share_read_budget_and_blocked_logout_does_not_revoke(auth_client, auth_app, accounts, db_engine):
    tokens = [login(auth_client)["access_token"] for _ in range(2)]
    for i in range(120):
        assert auth_client.get("/api/v1/auth/me", headers=bearer(tokens[i % 2])).status_code == 200
    response = auth_client.get("/api/v1/auth/me", headers=bearer(tokens[0]))
    assert response.status_code == 429
    # Direct limiter unit integration retained; real HTTP cross-route budget
    # coverage lives in test_settings_api.py.
    for _ in range(20):
        auth_app.state.abuse_control.admit("testclient", "createUser", user_id=accounts["admin"])
    before = business_snapshot(db_engine)
    assert auth_client.post("/api/v1/auth/logout", headers=bearer(tokens[0])).status_code == 429
    assert business_snapshot(db_engine) == before


def test_invalid_auth_debits_ip_only_and_429_precedes_401(auth_client, auth_app):
    for _ in range(300):
        assert auth_client.get("/api/v1/auth/me", headers=bearer("invalid")).status_code == 401
    counters = auth_app.state.abuse_control.snapshot()
    assert len(counters) == 1
    assert len(next(iter(counters.values()))) == 300
    assert auth_client.post("/api/v1/auth/logout").status_code == 429
    assert auth_app.state.abuse_control.snapshot() == counters


def test_final_ip_admission_rechecked_after_authentication(auth_client, auth_app, monkeypatch):
    token = login(auth_client)["access_token"]
    original = auth_app.state.identity.authenticate
    def authenticate_then_fill(raw):
        principal = original(raw)
        # Represent concurrent admissions between IP precheck and final admission.
        for _ in range(299):
            auth_app.state.abuse_control.admit("testclient", "getCurrentUser", user_id=None)
        return principal
    monkeypatch.setattr(auth_app.state.identity, "authenticate", authenticate_then_fill)
    response = auth_client.get("/api/v1/auth/me", headers=bearer(token))
    assert response.status_code == 429
    assert not any(key[0] == "reads" for key in auth_app.state.abuse_control.snapshot())


def test_real_counter_fault_fails_closed_and_restart_preserves_business(auth_client, auth_app, app_factory, db_engine, monkeypatch):
    token = login(auth_client)["access_token"]
    before = business_snapshot(db_engine)
    def fault(updated):
        raise RuntimeError("counter unavailable")
    monkeypatch.setattr(auth_app.state.abuse_control, "_commit", fault)
    response = auth_client.post("/api/v1/auth/logout", headers=bearer(token))
    assert response.status_code == 503 and response.json()["code"] == "ABUSE_CONTROL_UNAVAILABLE"
    assert business_snapshot(db_engine) == before
    monkeypatch.undo()
    assert auth_client.get("/api/v1/auth/me", headers=bearer(token)).status_code == 503
    with TestClient(app_factory()) as restarted:
        assert restarted.get("/api/v1/auth/me", headers=bearer(token)).status_code == 200
    assert business_snapshot(db_engine) == before


def test_expiry_still_counts_ip_and_has_cors(auth_client, auth_app, fake_clock):
    token = login(auth_client)["access_token"]
    fake_clock.advance(wall_seconds=3600)
    response = auth_client.post("/api/v1/auth/logout", headers={**bearer(token), "Origin": ORIGIN})
    assert response.status_code == 401
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert not any(key[0] == "writes" for key in auth_app.state.abuse_control.snapshot())


@pytest.mark.parametrize("method", ["GET", "POST", "PATCH"])
def test_real_preflight_skips_admission_and_auth(auth_app, method, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("preflight must not reach authentication/admission")
    monkeypatch.setattr(auth_app.state.identity, "authenticate", forbidden)
    monkeypatch.setattr(auth_app.state.abuse_control, "precheck", forbidden)
    with TestClient(auth_app) as client:
        response = client.options("/api/v1/auth/me", headers={
            "Origin": ORIGIN, "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": "Authorization, Content-Type",
        })
    assert response.status_code == 200
    assert "access-control-allow-credentials" not in response.headers
    assert auth_app.state.abuse_control.snapshot() == {}


@pytest.mark.parametrize("trusted", [True, False])
def test_proxy_headers_only_change_ip_for_trusted_peer(auth_app, database_settings, trusted):
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
    settings = database_settings.model_copy(update={"forwarded_allow_ips": "127.0.0.1"})
    wrapped = ProxyHeadersMiddleware(auth_app, trusted_hosts=settings.forwarded_allow_ips)
    peer = "127.0.0.1" if trusted else "192.0.2.10"
    with TestClient(wrapped, client=(peer, 12345)) as client:
        for _ in range(10):
            assert client.post("/api/v1/auth/login", json={}, headers={"X-Forwarded-For": "198.51.100.1"}).status_code == 422
        response = client.post("/api/v1/auth/login", json={}, headers={"X-Forwarded-For": "198.51.100.2"})
        assert response.status_code == (422 if trusted else 429)
    keys = auth_app.state.abuse_control.snapshot()
    assert ("global", "198.51.100.1" if trusted else peer) in keys


def test_concurrent_real_http_requests_obey_remaining_user_budget(auth_app, auth_client, accounts):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    token = login(auth_client)["access_token"]
    for _ in range(117):
        assert auth_client.get("/api/v1/auth/me", headers=bearer(token)).status_code == 200
    barrier = Barrier(8, timeout=15)
    def request(_):
        barrier.wait()
        with TestClient(auth_app) as client:
            return client.get("/api/v1/auth/me", headers=bearer(token)).status_code
    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(request, range(8)))
    assert statuses.count(200) == 3 and statuses.count(429) == 5


def test_no_origin_and_untrusted_origin_still_enforce_real_limiter(auth_client):
    for _ in range(10):
        assert auth_client.post("/api/v1/auth/login", json={}).status_code == 422
    response = auth_client.post("/api/v1/auth/login", json={}, headers={"Origin": "https://untrusted.test"})
    assert response.status_code == 429
    assert "access-control-allow-origin" not in response.headers


def test_settings_routes_require_authentication(auth_client):
    for method, path in [("get", "/api/v1/system-settings"), ("patch", "/api/v1/system-settings")]:
        assert getattr(auth_client, method)(path).status_code == 401

def test_real_admission_counts_forbidden_after_verified_identity(auth_app, auth_client, accounts, db_engine):
    from fastapi import Request
    from michan_backend.identity.router import admit_request
    @auth_app.api.get("/us1-rbac-probe")
    async def restricted(request: Request):
        await admit_request(request, "listUsers", allowed_roles={"ADMIN"})
        return {"ok": True}
    # A test-only boundary probe, not implementation/acceptance of GET /users.
    token = login(auth_client, "Nhà")["access_token"]
    before = business_snapshot(db_engine)
    for _ in range(120):
        response = auth_client.get("/us1-rbac-probe", headers={**bearer(token), "Origin": ORIGIN})
        assert response.status_code == 403
        assert response.headers["access-control-allow-origin"] == ORIGIN
    assert auth_client.get("/us1-rbac-probe", headers=bearer(token)).status_code == 429
    assert business_snapshot(db_engine) == before
    assert len(auth_app.state.abuse_control.snapshot()[("reads", accounts["home"])]) == 120


def test_wrong_credentials_count_and_counter_error_precedes_parse(auth_client, auth_app, db_engine, monkeypatch):
    before = business_snapshot(db_engine)
    assert auth_client.post("/api/v1/auth/login", json={
        "username": "Minh", "password": "wrong-but-valid-length"}).status_code == 401
    snapshot = auth_app.state.abuse_control.snapshot()
    assert len(snapshot[("login", "testclient")]) == 1
    def broken_clock():
        raise RuntimeError("clock failed")
    monkeypatch.setattr(auth_app.state.abuse_control.clock, "monotonic_ns", broken_clock)
    response = auth_client.post("/api/v1/auth/login", content=b"{invalid")
    assert response.status_code == 503 and response.json()["code"] == "ABUSE_CONTROL_UNAVAILABLE"
    assert business_snapshot(db_engine) == before
