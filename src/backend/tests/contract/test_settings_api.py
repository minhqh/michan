from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from tests.auth_support import bearer, login, business_snapshot
from tests.settings_support import PATH, DEFAULTS, get_settings, patch
from tests.contract.test_auth_api import validate_response


def test_get_and_partial_patch_contract(auth_client, accounts, fake_clock):
    token = login(auth_client)["access_token"]
    response = auth_client.get(PATH, headers=bearer(token))
    assert response.status_code == 200
    validate_response(response, "SystemSettings")
    before = response.json()
    assert {k: before[k] for k in DEFAULTS} == DEFAULTS
    fake_clock.advance(wall_seconds=1)
    response = patch(auth_client, token, expected_version=1, away_mode=True)
    assert response.status_code == 200
    validate_response(response, "SystemSettings")
    after = response.json()
    assert after["settings_version"] == 2 and after["updated_by"] == accounts["admin"]
    assert after["updated_at"] != before["updated_at"]
    assert after["updated_at"].endswith("Z")
    assert after["gateway_sync"] == before["gateway_sync"]
    assert after["away_mode"] is True
    for name in DEFAULTS.keys() - {"away_mode"}:
        assert after[name] == before[name]
    response = patch(auth_client, token, expected_version=2, automation_mode="Auto")
    assert response.status_code == 200
    assert response.json()["gateway_sync"]["status"] == "PENDING"
    assert response.json()["gateway_sync"]["desired_gateway_version"] == 3


def test_current_noop_and_stale_noop(auth_client, db_engine):
    token = login(auth_client)["access_token"]
    original = get_settings(auth_client, token)
    before = business_snapshot(db_engine)
    response = patch(auth_client, token, expected_version=1, **DEFAULTS)
    assert response.status_code == 200 and response.json() == original
    assert business_snapshot(db_engine) == before
    assert patch(auth_client, token, expected_version=1, away_mode=True).status_code == 200
    before = business_snapshot(db_engine)
    response = patch(auth_client, token, expected_version=1, away_mode=True)
    assert response.status_code == 409 and response.json()["code"] == "SETTINGS_VERSION_CONFLICT"
    assert business_snapshot(db_engine) == before


@pytest.mark.parametrize("write", [False, True])
def test_settings_limits_recover_without_business_side_effects(auth_client, auth_app, db_engine, fake_clock, write):
    token = login(auth_client)["access_token"]
    def request():
        return patch(auth_client, token, expected_version=1, away_mode=False) if write else auth_client.get(PATH, headers=bearer(token))
    for _ in range(20 if write else 120):
        assert request().status_code == 200
    before = business_snapshot(db_engine)
    response = request()
    assert response.status_code == 429 and response.headers["retry-after"] == "60"
    assert response.headers["cache-control"] == "no-store"
    assert business_snapshot(db_engine) == before
    fake_clock.advance(monotonic_ns=60_000_000_000)
    assert request().status_code == 200 and business_snapshot(db_engine) == before


@pytest.mark.parametrize("write", [False, True])
def test_settings_concurrent_budget_admission(auth_app, auth_client, write, db_engine):
    token = login(auth_client)["access_token"]
    def request(client):
        return patch(client, token, expected_version=1, away_mode=False) if write else client.get(PATH, headers=bearer(token))
    for _ in range((20 if write else 120)-2):
        assert request(auth_client).status_code == 200
    before = business_snapshot(db_engine)
    barrier = Barrier(6, timeout=15)
    def run(_):
        barrier.wait()
        with TestClient(auth_app) as client:
            return request(client).status_code
    with ThreadPoolExecutor(max_workers=6) as pool:
        statuses = list(pool.map(run, range(6)))
    assert statuses.count(200) == 2 and statuses.count(429) == 4
    assert business_snapshot(db_engine) == before


def test_counter_fault_and_full_shared_budget_block_real_patch(auth_app, auth_client, db_engine, monkeypatch):
    token = login(auth_client)["access_token"]
    before = business_snapshot(db_engine)
    def fail(updated):
        raise RuntimeError("counter fault")
    monkeypatch.setattr(auth_app.state.abuse_control, "_commit", fail)
    response = patch(auth_client, token, expected_version=1, away_mode=True)
    assert response.status_code == 503 and response.json()["code"] == "ABUSE_CONTROL_UNAVAILABLE"
    assert business_snapshot(db_engine) == before


def test_all_settings_errors_keep_cors(auth_client):
    response = auth_client.patch(PATH, content=b"not-json", headers={"Origin": "http://localhost:5173"})
    assert response.status_code == 401
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_settings_share_real_http_read_and_write_budgets(auth_client, db_engine):
    token = login(auth_client)["access_token"]
    for _ in range(120):
        assert auth_client.get("/api/v1/auth/me", headers=bearer(token)).status_code == 200
    assert auth_client.get(PATH, headers=bearer(token)).status_code == 429
    # Admitted invalid account requests consume the common write budget, too.
    for _ in range(20):
        assert auth_client.post("/api/v1/users", headers=bearer(token), json={}).status_code == 422
    before = business_snapshot(db_engine)
    response = patch(auth_client, token, expected_version=1, away_mode=True)
    assert response.status_code == 429 and business_snapshot(db_engine) == before


def test_generated_settings_schema_keeps_numbers_and_partial_update(auth_app):
    schema = auth_app.api.openapi()
    operations = schema["paths"][PATH]
    body = operations["patch"]["requestBody"]["content"]["application/json"]["schema"]
    assert body["required"] == ["expected_version"]
    assert body["additionalProperties"] is False and body["minProperties"] == 2
    assert body["properties"]["temperature_threshold"]["type"] == "number"
    for operation in operations.values():
        success = operation["responses"]["200"]["content"]["application/json"]["schema"]
        model = schema["components"]["schemas"][success["$ref"].split("/")[-1]]
        assert model["properties"]["temperature_threshold"]["type"] == "number"
        assert "temperature_threshold_tenths" not in model["properties"]
