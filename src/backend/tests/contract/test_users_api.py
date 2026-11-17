from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest

from tests.auth_support import PASSWORD, bearer, business_snapshot, login
from tests.contract.test_auth_api import validate_response


def create(client, token, username="New User", role="HOME_USER", password=PASSWORD):
    return client.post("/api/v1/users", headers=bearer(token),
                       json={"username": username, "password": password, "role": role})


def change(client, token, user_id, role):
    return client.patch(f"/api/v1/users/{user_id}/role", headers=bearer(token), json={"role": role})


def test_create_list_change_contract(auth_client, accounts):
    token = login(auth_client)["access_token"]
    response = create(auth_client, token, "  Straße  ")
    assert response.status_code == 201
    validate_response(response, "User")
    assert response.json()["username"] == "Straße"
    assert "password" not in response.text and "hash" not in response.text
    created = response.json()["user_id"]
    response = auth_client.get("/api/v1/users?limit=1&offset=1", headers=bearer(token))
    assert response.status_code == 200
    validate_response(response, "UserList")
    assert response.json()["total"] == 3 and len(response.json()["items"]) == 1
    response = change(auth_client, token, created, "ADMIN")
    assert response.status_code == 200 and response.json()["role"] == "ADMIN"
    validate_response(response, "User")


@pytest.mark.parametrize("authenticated", [False, True])
def test_anonymous_and_home_user_rejected_before_validation(auth_client, accounts, authenticated, db_engine):
    headers = bearer(login(auth_client, "Nhà")["access_token"]) if authenticated else {}
    before = business_snapshot(db_engine)
    responses = [
        auth_client.get("/api/v1/users?limit=bad", headers=headers),
        auth_client.post("/api/v1/users", content=b"{invalid", headers=headers),
        auth_client.patch("/api/v1/users/not-a-uuid/role", content=b"{invalid", headers=headers),
    ]
    assert [r.status_code for r in responses] == [403 if authenticated else 401]*3
    assert business_snapshot(db_engine) == before


@pytest.mark.parametrize("patch", [
    {"role": "OWNER"}, {"username": ""}, {"username": "x"*65}, {"password": "short"},
    {"password": "x"*129}, {"username": "a\x00b"}, {"extra-secret": "hidden"},
    {"role": None}, {"password": 12345678},
])
def test_create_validation_is_atomic_and_safe(auth_client, db_engine, patch):
    token = login(auth_client)["access_token"]
    before = business_snapshot(db_engine)
    body = {"username": "Valid", "password": PASSWORD, "role": "HOME_USER", **patch}
    response = auth_client.post("/api/v1/users", json=body, headers=bearer(token))
    assert response.status_code == 422 and response.json()["code"] == "VALIDATION_ERROR"
    assert "hidden" not in response.text and PASSWORD not in response.text
    assert business_snapshot(db_engine) == before


@pytest.mark.parametrize("body", [{}, {"username": "Valid"}, {"role": "ADMIN"}, {"role": "ADMIN", "unknown": 1}])
def test_missing_create_fields_and_closed_role_body(auth_client, accounts, body):
    token = login(auth_client)["access_token"]
    assert auth_client.post("/api/v1/users", json=body, headers=bearer(token)).status_code == 422
    role_body = body if "username" not in body else {"role": "OWNER"}
    response = auth_client.patch(f"/api/v1/users/{accounts['home']}/role", json=role_body, headers=bearer(token))
    # {"role": "ADMIN"} is a valid role request even though it is invalid create input.
    assert response.status_code == (200 if role_body == {"role": "ADMIN"} else 422)


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "limit=1.0", "offset=-1", "offset=abc"])
def test_list_validation(auth_client, query):
    token = login(auth_client)["access_token"]
    assert auth_client.get("/api/v1/users?" + query, headers=bearer(token)).status_code == 422


def test_duplicate_missing_target_and_last_admin(auth_client, accounts, db_engine):
    token = login(auth_client)["access_token"]
    before = business_snapshot(db_engine)
    assert create(auth_client, token, "  mINH ").json()["code"] == "USERNAME_CONFLICT"
    missing = change(auth_client, token, str(uuid4()), "ADMIN")
    assert missing.status_code == 404 and missing.json()["code"] == "USER_NOT_FOUND"
    response = change(auth_client, token, accounts["admin"], "HOME_USER")
    assert response.status_code == 409 and response.json()["code"] == "LAST_ADMIN_CONFLICT"
    assert business_snapshot(db_engine) == before


def test_same_role_rolls_back_guard_and_keeps_sessions(auth_client, accounts, db_engine):
    token = login(auth_client)["access_token"]
    other = login(auth_client, "Nhà")["access_token"]
    before = business_snapshot(db_engine)
    response = change(auth_client, token, accounts["home"], "HOME_USER")
    assert response.status_code == 200
    assert business_snapshot(db_engine) == before
    assert auth_client.get("/api/v1/auth/me", headers=bearer(other)).status_code == 200


def test_list_stable_order_and_offset_beyond_end(auth_client):
    token = login(auth_client)["access_token"]
    response = auth_client.get("/api/v1/users?limit=100", headers=bearer(token)).json()
    assert response["items"] == sorted(response["items"], key=lambda item: (item["created_at"], item["user_id"]))
    last = auth_client.get("/api/v1/users?offset=999", headers=bearer(token)).json()
    assert last["items"] == [] and last["total"] == 2
    very_large = auth_client.get("/api/v1/users?offset=" + "9"*100, headers=bearer(token)).json()
    assert very_large["items"] == [] and very_large["total"] == 2


@pytest.mark.parametrize("operation", ["list", "create", "role"])
def test_real_users_limits_block_without_business_side_effects(auth_client, accounts, db_engine, fake_clock, operation):
    token = login(auth_client)["access_token"]
    def request():
        if operation == "list":
            return auth_client.get("/api/v1/users", headers=bearer(token))
        if operation == "create":
            return auth_client.post("/api/v1/users", json={}, headers=bearer(token))
        return change(auth_client, token, accounts["home"], "HOME_USER")
    budget = 120 if operation == "list" else 20
    for _ in range(budget):
        assert request().status_code == (422 if operation == "create" else 200)
    before = business_snapshot(db_engine)
    response = request()
    assert response.status_code == 429 and response.headers["retry-after"] == "60"
    assert business_snapshot(db_engine) == before
    fake_clock.advance(monotonic_ns=60_000_000_000)
    assert request().status_code == (422 if operation == "create" else 200)


def test_user_writes_share_logout_budget_and_block_real_create_role(auth_client, accounts, db_engine):
    token = login(auth_client)["access_token"]
    for _ in range(20):
        assert auth_client.post("/api/v1/users", json={}, headers=bearer(token)).status_code == 422
    before = business_snapshot(db_engine)
    assert create(auth_client, token).status_code == 429
    assert change(auth_client, token, accounts["home"], "ADMIN").status_code == 429
    assert auth_client.post("/api/v1/auth/logout", headers=bearer(token)).status_code == 429
    assert business_snapshot(db_engine) == before


@pytest.mark.parametrize("operation", ["list", "create", "role"])
def test_users_concurrent_requests_cannot_exceed_remaining_budget(auth_app, auth_client, accounts, db_engine, operation):
    from fastapi.testclient import TestClient
    from sqlalchemy import func, select

    from michan_backend.identity.models import User
    token = login(auth_client)["access_token"]
    budget = 120 if operation == "list" else 20
    for _ in range(budget-2):
        if operation == "list":
            assert auth_client.get("/api/v1/users", headers=bearer(token)).status_code == 200
        else:
            assert auth_client.post("/api/v1/users", json={}, headers=bearer(token)).status_code == 422
    barrier = Barrier(6, timeout=15)
    def run(index):
        barrier.wait()
        with TestClient(auth_app) as client:
            if operation == "list":
                return client.get("/api/v1/users", headers=bearer(token))
            if operation == "create":
                return create(client, token, f"Concurrent-{index}")
            return change(client, token, accounts["home"], "ADMIN")
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(run, range(6)))
    expected = 201 if operation == "create" else 200
    assert sum(r.status_code == expected for r in results) == 2
    assert sum(r.status_code == 429 for r in results) == 4
    with db_engine.connect() as conn:
        assert conn.scalar(select(func.count()).select_from(User)) == (4 if operation == "create" else 2)
    key = ("reads" if operation == "list" else "writes", accounts["admin"])
    assert len(auth_app.state.abuse_control.snapshot()[key]) == budget


def test_users_counter_failure_prevents_account_or_role_mutation(auth_app, auth_client, accounts, db_engine, monkeypatch):
    token = login(auth_client)["access_token"]
    before = business_snapshot(db_engine)
    def fail(updated):
        raise RuntimeError("injected counter failure")
    monkeypatch.setattr(auth_app.state.abuse_control, "_commit", fail)
    response = create(auth_client, token, "Never Created")
    assert response.status_code == 503 and response.json()["code"] == "ABUSE_CONTROL_UNAVAILABLE"
    assert change(auth_client, token, accounts["home"], "ADMIN").status_code == 503
    assert business_snapshot(db_engine) == before
