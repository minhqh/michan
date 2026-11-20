"""Shared HTTP admission, CORS and session policy across dashboard reads."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from michan_backend.identity.models import AuthSession
from michan_backend.identity.security import token_digest
from tests.auth_support import bearer, business_snapshot, login
from tests.dashboard_support import dashboard_state

PATHS = ("/api/v1/gateways", "/api/v1/devices", "/api/v1/sensors/latest", "/api/v1/sensor-logs")
OLD = "/api/v1/auth/me"
ORIGIN = "http://localhost:5173"


def test_mixed_sessions_atomic_budget(auth_client, auth_app, dashboard, fake_clock, barrier_factory, db_engine):
    sessions = [bearer(login(auth_client)["access_token"]) for _ in range(2)]
    fake_clock.advance(monotonic_ns=60_000_000_000)
    routes = (OLD, *PATHS)
    before = business_snapshot(db_engine), dashboard_state(db_engine)
    for index in range(118):
        assert auth_client.get(routes[index % 5], headers=sessions[index % 2]).status_code == 200
    barrier = barrier_factory(5)

    def read(index):
        barrier.wait()
        return auth_client.get(routes[index], headers=sessions[index % 2]).status_code

    with ThreadPoolExecutor(max_workers=5) as pool:
        assert sorted(pool.map(read, range(5))) == [200, 200, 429, 429, 429]
    counters = auth_app.state.abuse_control.snapshot()
    assert sorted(map(len, counters.values())) == [120, 120]
    fake_clock.advance(monotonic_ns=59_000_000_001)
    for path in routes:
        blocked = auth_client.get(path, headers={**sessions[0], "Origin": ORIGIN})
        assert blocked.status_code == 429 and blocked.headers["retry-after"] == "1"
        assert blocked.headers["cache-control"] == "no-store"
        assert "retry-after" in blocked.headers["access-control-expose-headers"].lower()
    assert auth_app.state.abuse_control.snapshot() == counters
    assert before == (business_snapshot(db_engine), dashboard_state(db_engine))
    fake_clock.advance(monotonic_ns=999_999_999)
    assert auth_client.get(OLD, headers=sessions[1]).status_code == 200


def test_mixed_ip_and_admitted_errors(auth_client, auth_app, fake_clock, accounts):
    headers = bearer(login(auth_client)["access_token"])
    fake_clock.advance(monotonic_ns=60_000_000_000)
    for i in range(298):
        assert auth_client.get((OLD, *PATHS)[i % 5]).status_code == 401
    assert [len(v) for v in auth_app.state.abuse_control.snapshot().values()] == [298]
    assert auth_client.get(PATHS[2] + "?unknown=value", headers=headers).status_code == 422
    assert auth_client.get(PATHS[3], headers=headers).json()["code"] == "SETUP_REQUIRED"
    counters = auth_app.state.abuse_control.snapshot()
    assert len(counters["reads", accounts["admin"]]) == 2
    assert sorted(map(len, counters.values())) == [2, 300]
    for path in (OLD, *PATHS):
        r = auth_client.get(path, headers=headers)
        assert r.status_code == 429 and r.headers["retry-after"] == "60"
    assert auth_app.state.abuse_control.snapshot() == counters


def test_shared_latch_recovers_on_new_app(auth_client, auth_app, app_factory, dashboard, monkeypatch):
    headers = bearer(login(auth_client)["access_token"])
    control = auth_app.state.abuse_control
    before = control.snapshot()

    def fail(_):
        raise RuntimeError("private-counter")

    with monkeypatch.context() as fault:
        fault.setattr(control, "_commit", fail)
        assert auth_client.get(PATHS[0], headers=headers).json()["code"] == "ABUSE_CONTROL_UNAVAILABLE"
    for path in (OLD, *PATHS):
        response = auth_client.get(path, headers=headers)
        assert response.status_code == 503 and response.json()["code"] == "ABUSE_CONTROL_UNAVAILABLE"
    assert control.snapshot() == before
    with TestClient(app_factory()) as recovered:
        assert recovered.get(PATHS[0], headers=headers).status_code == 200


@pytest.mark.parametrize("username", ["Minh", "Nhà"])
@pytest.mark.parametrize("state", ["valid", "missing", "malformed", "expired", "logout", "revoked", "role-change"])
def test_four_route_session_matrix(auth_client, dashboard, fake_clock, db_engine, accounts, username, state):
    credentials = login(auth_client, username)
    token = credentials["access_token"]
    headers = bearer(token)
    if state == "missing":
        headers = {}
    elif state == "malformed":
        headers = bearer("malformed")
    elif state == "expired":
        fake_clock.advance(wall_seconds=3601)
    elif state == "logout":
        assert auth_client.post("/api/v1/auth/logout", headers=headers).status_code == 204
    elif state == "revoked":
        with db_engine.begin() as conn:
            conn.execute(update(AuthSession).where(AuthSession.token_hash == token_digest(token))
                         .values(revoked_at=fake_clock.utcnow()))
    elif state == "role-change":
        admin = bearer(login(auth_client)["access_token"])
        target = credentials["user"]
        if target["role"] == "ADMIN":
            assert auth_client.patch(f"/api/v1/users/{accounts['home']}/role", headers=admin,
                                     json={"role": "ADMIN"}).status_code == 200
        new_role = "HOME_USER" if target["role"] == "ADMIN" else "ADMIN"
        assert auth_client.patch(f"/api/v1/users/{target['user_id']}/role", headers=admin,
                                 json={"role": new_role}).status_code == 200
    for path in PATHS:
        response = auth_client.get(path, headers={**headers, "Origin": ORIGIN})
        assert response.headers["access-control-allow-origin"] == ORIGIN
        assert "access-control-allow-credentials" not in response.headers
        if state == "valid":
            assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        else:
            assert response.status_code == 401 and response.json()["code"] == "SESSION_INVALID"
            assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("path", PATHS)
def test_role_and_service_recheck(auth_client, auth_app, dashboard, monkeypatch, path):
    identity = auth_app.state.identity
    headers = bearer(login(auth_client)["access_token"])
    original = identity.authenticate

    def revoke(value):
        principal = original(value)
        identity.logout(value)
        return principal

    with monkeypatch.context() as guard:
        guard.setattr(identity, "authenticate", lambda value: SimpleNamespace(user_id="test", role="other"))
        assert auth_client.get(path, headers=headers).status_code == 403
    monkeypatch.setattr(identity, "authenticate", revoke)
    response = auth_client.get(path, headers=headers)
    assert response.status_code == 401 and response.json()["code"] == "SESSION_INVALID"


def test_dashboard_preflight_and_query_redaction(auth_client, auth_app, dashboard):
    control = auth_app.state.abuse_control
    token = login(auth_client)["access_token"]
    for path in PATHS:
        before = control.snapshot()
        for origin in (ORIGIN, "https://invalid.example"):
            options = auth_client.options(path, headers={
                "Origin": origin, "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "Authorization, Content-Type",
            })
            if origin == ORIGIN:
                assert options.status_code == 200
                assert options.headers["access-control-allow-origin"] == origin
                assert set(options.headers["access-control-allow-methods"].split(", ")) == {"GET", "POST", "PATCH"}
            else:
                assert options.status_code == 400 and "access-control-allow-origin" not in options.headers
            assert "access-control-allow-credentials" not in options.headers
        assert control.snapshot() == before
        for origin in (ORIGIN, "https://invalid.example"):
            response = auth_client.get(path, params={"private-name": "private-value"},
                                       headers={**bearer(token), "Origin": origin})
            assert response.status_code == 422
            assert response.json()["errors"] == [{"field": "query", "code": "unknown_field"}]
            assert not any(s in response.text for s in ("private-name", "private-value", token))
            assert response.headers.get("access-control-allow-origin") == (ORIGIN if origin == ORIGIN else None)
