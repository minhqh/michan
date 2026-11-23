import json

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from tests.auth_support import bearer, login
from tests.contract.test_auth_api import DOCUMENT, validate_response
from tests.dashboard_support import CONTRACTS, dashboard_state, manifest
from tests.http_contract_support import OPERATIONS


@pytest.mark.parametrize(
    "path,operation",
    [("/api/v1/gateways", "listGateways"), ("/api/v1/devices", "listDevices")],
)
@pytest.mark.parametrize("username", ["Minh", "Nhà"])
def test_catalog_roles(auth_client, dashboard, path, operation, username):
    response = auth_client.get(
        path, headers=bearer(login(auth_client, username)["access_token"])
    )
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    items = response.json()["items"]
    validate_response(response, "GatewaysResponse" if operation == "listGateways" else "DevicesResponse")
    if operation == "listGateways":
        assert [item["gateway_id"] for item in items] == ["test-gateway"]
        assert items[0]["connection"]["status"] == "UNKNOWN"
    else:
        assert [item["device_id"] for item in items] == sorted(
            item["device_id"] for item in manifest()["devices"]
        )
        assert all(item["confirmed_state"] == "UNKNOWN" for item in items)


@pytest.mark.parametrize(
    "path,operation",
    [("/api/v1/gateways", "listGateways"), ("/api/v1/devices", "listDevices")],
)
def test_auth_before_invalid_query(auth_client, path, operation):
    response = auth_client.get(path + "?unknown=bad")
    assert response.status_code == 401 and response.json()["code"] == "SESSION_INVALID"
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize(
    "query", ["gateway_id=", "gateway_id=a&gateway_id=b", "unknown=secret"]
)
def test_strict_catalog_query(auth_client, dashboard, query):
    response = auth_client.get(
        "/api/v1/devices?" + query, headers=bearer(login(auth_client)["access_token"])
    )
    assert response.status_code == 422 and response.json()["code"] == "VALIDATION_ERROR"
    assert "secret" not in response.text


@pytest.mark.parametrize(
    "path,operation",
    [("/api/v1/gateways", "listGateways"), ("/api/v1/devices", "listDevices")],
)
@pytest.mark.parametrize(
    "state",
    ["missing", "malformed", "expired", "logged_out", "revoked", "role_changed"],
)
def test_session_matrix(
    auth_client,
    dashboard,
    auth_app,
    fake_clock,
    path,
    operation,
    state,
    db_engine,
):
    from sqlalchemy import update

    from michan_backend.identity.models import AuthSession, User
    from michan_backend.identity.security import token_digest

    credentials = login(auth_client, "Nhà")
    token = credentials["access_token"]
    headers = bearer(token)
    if state == "missing":
        headers = {}
    elif state == "malformed":
        headers = bearer("bad")
    elif state == "expired":
        fake_clock.advance(wall_seconds=3601)
    elif state == "logged_out":
        assert (
            auth_client.post("/api/v1/auth/logout", headers=headers).status_code == 204
        )
    else:
        with db_engine.begin() as c:
            c.execute(
                update(AuthSession)
                .where(AuthSession.token_hash == token_digest(token))
                .values(revoked_at=fake_clock.utcnow())
            )
            if state == "role_changed":
                c.execute(
                    update(User)
                    .where(User.username_normalized == "nhà")
                    .values(role="ADMIN")
                )
    response = auth_client.get(path, headers=headers)
    assert response.status_code == 401 and response.json()["code"] == "SESSION_INVALID"


@pytest.mark.parametrize("path", ["/api/v1/gateways", "/api/v1/devices"])
def test_catalog_body_error_cors_and_no_write(auth_client, dashboard, db_engine, path):
    from tests.auth_support import business_snapshot
    from tests.dashboard_support import dashboard_state

    headers = {
        **bearer(login(auth_client)["access_token"]),
        "Origin": "http://localhost:5173",
    }
    before = (business_snapshot(db_engine), dashboard_state(db_engine))
    response = auth_client.request(
        "GET", path, headers=headers, content=b"{}"
    )
    assert response.status_code == 422
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert (business_snapshot(db_engine), dashboard_state(db_engine)) == before


@pytest.mark.parametrize(
    "code,status",
    [
        ("SETUP_REQUIRED", 503),
        ("STORAGE_UNAVAILABLE", 503),
        ("DATA_INTEGRITY_ERROR", 503),
        ("CONFIGURATION_ERROR", 503),
        ("INTERNAL_ERROR", 500),
    ],
)
@pytest.mark.parametrize("path", ["/api/v1/gateways", "/api/v1/devices"])
def test_safe_catalog_errors(
    auth_client, dashboard, monkeypatch, code, status, path
):
    from michan_backend.common.errors import Problem
    from michan_backend.dashboard.service import DashboardService

    def failure(*args, **kwargs):
        if code == "INTERNAL_ERROR":
            raise RuntimeError("private raw packet")
        raise Problem(code)

    monkeypatch.setattr(DashboardService, "gateways" if path.endswith("gateways") else "devices", failure)
    headers = {
        **bearer(login(auth_client)["access_token"]),
        "Origin": "http://localhost:5173",
    }
    # The fixture already owns the application's single lifespan.
    response = auth_client.get(path, headers=headers)
    assert response.status_code == status and response.json()["code"] == code
    assert "private raw packet" not in response.text
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


@pytest.mark.parametrize("path", ["/api/v1/gateways", "/api/v1/devices"])
def test_old_reads_share_budget_with_catalog(auth_client, dashboard, path):
    headers = bearer(login(auth_client)["access_token"])
    for _ in range(120):
        assert auth_client.get("/api/v1/auth/me", headers=headers).status_code == 200
    response = auth_client.get(path, headers=headers)
    assert response.status_code == 429 and int(response.headers["retry-after"]) >= 1
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("path", ["/api/v1/gateways", "/api/v1/devices"])
def test_explicit_role_guard(auth_client, dashboard, auth_app, monkeypatch, path):
    from types import SimpleNamespace

    token = login(auth_client)["access_token"]
    principal = auth_app.state.identity.authenticate(token)
    monkeypatch.setattr(
        auth_app.state.identity,
        "authenticate",
        lambda token: SimpleNamespace(user_id=principal.user_id, role="UNSUPPORTED"),
    )
    response = auth_client.get(path, headers=bearer(token))
    assert response.status_code == 403 and response.json()["code"] == "FORBIDDEN"


@pytest.mark.parametrize("path", ["/api/v1/gateways", "/api/v1/devices"])
def test_service_revalidates_after_admission(
    auth_client, dashboard, auth_app, monkeypatch, path
):
    token = login(auth_client)["access_token"]
    original = auth_app.state.identity.authenticate

    def revoke_after_auth(value):
        principal = original(value)
        auth_app.state.identity.logout(value)
        return principal

    monkeypatch.setattr(auth_app.state.identity, "authenticate", revoke_after_auth)
    response = auth_client.get(path, headers=bearer(token))
    assert response.status_code == 401 and response.json()["code"] == "SESSION_INVALID"


@pytest.mark.parametrize("path", ["/api/v1/gateways", "/api/v1/devices"])
def test_catalog_http_success_preserves_storage(auth_client, dashboard, db_engine, path):
    from tests.auth_support import business_snapshot

    headers = bearer(login(auth_client)["access_token"])
    before = (business_snapshot(db_engine), dashboard_state(db_engine))
    assert auth_client.get(path, headers=headers).status_code == 200
    assert (business_snapshot(db_engine), dashboard_state(db_engine)) == before


@pytest.mark.parametrize("gateway_id", ["test-gateway", "unknown-gateway"])
def test_catalog_filter(auth_client, dashboard, gateway_id):
    response = auth_client.get(
        "/api/v1/devices", params={"gateway_id": gateway_id},
        headers=bearer(login(auth_client)["access_token"]),
    )
    assert response.status_code == 200
    validate_response(response, "DevicesResponse")
    assert bool(response.json()["items"]) == (gateway_id == "test-gateway")


@pytest.mark.parametrize("path", ["/api/v1/gateways", "/api/v1/devices"])
def test_catalog_requires_provisioning(auth_client, accounts, path):
    response = auth_client.get(path, headers=bearer(login(auth_client)["access_token"]))
    assert response.status_code == 503
    assert response.json()["code"] == "SETUP_REQUIRED"


@pytest.mark.parametrize("query", ["gateway_id=test-gateway", "unknown=secret"])
def test_gateways_accepts_no_query(auth_client, dashboard, query):
    response = auth_client.get(
        "/api/v1/gateways?" + query,
        headers=bearer(login(auth_client)["access_token"]),
    )
    assert response.status_code == 422
    assert "secret" not in response.text


def test_dashboard_inventory_and_examples(auth_app):
    from michan_backend.common.abuse_control import OPERATION_GROUPS

    expected = {
        "login", "getCurrentUser", "logout", "listUsers", "createUser",
        "changeUserRole", "readSystemSettings", "patchSystemSettings",
        "listGateways", "listDevices", "readLatestSensors", "listSensorLogs",
    }
    runtime = auth_app.api.openapi()
    for document in (DOCUMENT, runtime):
        operations = [op["operationId"] for path in document["paths"].values() for op in path.values()]
        assert len(operations) == len(OPERATIONS)
        assert set(operations) == set(OPERATIONS.values()) == set(OPERATION_GROUPS) - {"frontendEvents"}
        assert expected <= set(operations)
    for op in ("listGateways", "listDevices", "readLatestSensors", "listSensorLogs"):
        assert OPERATION_GROUPS[op] == "reads"
    examples = json.loads((CONTRACTS / "examples/dashboard-responses.json").read_bytes())
    for path, name in [
        ("/api/v1/gateways", "GatewaysResponse"), ("/api/v1/devices", "DevicesResponse"),
        ("/api/v1/sensors/latest", "LatestSensorsResponse"), ("/api/v1/sensor-logs", "SensorLogsResponse"),
    ]:
        media = DOCUMENT["paths"][path]["get"]["responses"]["200"]["content"]["application/json"]
        example = examples["schema_examples"][name]
        assert example == media["example"]
        for document in (DOCUMENT, runtime):
            schema = document["paths"][path]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
            Draft202012Validator(
                {**schema, "components": document["components"]}, format_checker=FormatChecker()
            ).validate(example)


def test_http_observations_preserve_offline_confirmed_state(
    auth_client, auth_app, dashboard, fake_clock, db_engine,
):
    from datetime import timedelta

    from michan_backend.dashboard.responses import stamp
    from tests.auth_support import business_snapshot

    service = auth_app.state.dashboard
    now = fake_clock.utcnow()
    service.record_connection("test-gateway", "ONLINE", now)
    service.record_connection("test-gateway", "OFFLINE", now + timedelta(seconds=1))
    assert service.record_confirmed({
        "device_id": "servo-01", "state": "OPEN", "observed_at": now,
        "last_command_id": "cmd-1", "manual_override_until": now + timedelta(minutes=30),
        "source_revision": 1, "source_kind": "DRAFT_MOCK",
    }) == "RECORDED"
    headers = bearer(login(auth_client)["access_token"])
    before = (business_snapshot(db_engine), dashboard_state(db_engine))
    gateways = auth_client.get("/api/v1/gateways", headers=headers)
    devices = auth_client.get("/api/v1/devices", headers=headers)
    assert gateways.status_code == devices.status_code == 200
    validate_response(gateways, "GatewaysResponse")
    validate_response(devices, "DevicesResponse")
    assert gateways.json()["items"][0]["connection"]["status"] == "OFFLINE"
    servo = next(item for item in devices.json()["items"] if item["device_id"] == "servo-01")
    assert servo["confirmed_state"] == "OPEN"
    assert servo["last_updated"] == stamp(now)
    assert servo["last_command_id"] == "cmd-1"
    assert servo["manual_override_until"] == stamp(now + timedelta(minutes=30))
    assert (business_snapshot(db_engine), dashboard_state(db_engine)) == before
