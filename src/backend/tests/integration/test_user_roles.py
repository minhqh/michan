import pytest
from fastapi.testclient import TestClient

from tests.auth_support import PASSWORD, bearer, login, business_snapshot
from tests.contract.test_users_api import create, change

pytestmark = pytest.mark.database


@pytest.mark.parametrize(("initial", "new"), [("HOME_USER", "ADMIN"), ("ADMIN", "HOME_USER")])
def test_role_change_revokes_all_target_sessions_only_and_survives_restart(auth_client, app_factory, db_engine, initial, new):
    admin = login(auth_client)["access_token"]
    created = create(auth_client, admin, "Target", initial)
    assert created.status_code == 201
    target = created.json()["user_id"]
    tokens = [login(auth_client, "Target")["access_token"] for _ in range(2)]
    other = login(auth_client, "Nhà")["access_token"]
    response = change(auth_client, admin, target, new)
    assert response.status_code == 200 and response.json()["role"] == new
    snapshot = business_snapshot(db_engine)
    db_engine.dispose()
    with TestClient(app_factory()) as restarted:
        for token in tokens:
            assert restarted.get("/api/v1/auth/me", headers=bearer(token)).status_code == 401
        assert restarted.get("/api/v1/auth/me", headers=bearer(other)).status_code == 200
        assert restarted.get("/api/v1/auth/me", headers=bearer(admin)).status_code == 200
        assert business_snapshot(db_engine) == snapshot
        assert login(restarted, "Target")["user"]["role"] == new


def test_normalization_unicode_and_original_password_over_http(auth_client):
    admin = login(auth_client)["access_token"]
    password = " "*8
    response = create(auth_client, admin, "  Straße  ", password=password)
    assert response.status_code == 201
    assert login(auth_client, " STRASSE ", password)["user"]["user_id"] == response.json()["user_id"]
    assert create(auth_client, admin, "strasse").status_code == 409


def test_self_demotion_returns_200_then_old_token_fails(auth_client, accounts):
    token = login(auth_client)["access_token"]
    assert create(auth_client, token, "Second Admin", "ADMIN").status_code == 201
    response = change(auth_client, token, accounts["admin"], "HOME_USER")
    assert response.status_code == 200 and response.json()["role"] == "HOME_USER"
    assert auth_client.get("/api/v1/auth/me", headers=bearer(token)).status_code == 401
    assert login(auth_client)["user"]["role"] == "HOME_USER"


def test_failed_role_write_rolls_back_role_revocations_and_guard(auth_client, accounts, db_engine, database_fault):
    token = login(auth_client)["access_token"]
    other = login(auth_client, "Nhà")["access_token"]
    before = business_snapshot(db_engine)
    from sqlalchemy.exc import OperationalError
    with database_fault(lambda sql: sql.startswith("UPDATE auth_sessions"),
                        lambda: OperationalError("private-sql", {}, RuntimeError("private-secret"))):
        response = change(auth_client, token, accounts["home"], "ADMIN")
    assert response.status_code == 503
    assert "private" not in response.text
    assert business_snapshot(db_engine) == before
    assert auth_client.get("/api/v1/auth/me", headers=bearer(other)).status_code == 200
