import pytest
from fastapi.testclient import TestClient

from tests.auth_support import PASSWORD, bearer, business_snapshot, login
from tests.contract.test_users_api import change, create
from tests.settings_support import CHANGES, PATH, get_settings, patch


@pytest.mark.parametrize("actor", ["anonymous","home","admin"])
@pytest.mark.parametrize("field", list(CHANGES))
def test_settings_permission_matrix(auth_client, db_engine, actor, field):
    token = login(auth_client, "Nhà" if actor=="home" else "Minh")["access_token"] if actor!="anonymous" else None
    headers = bearer(token) if token else {}
    before = business_snapshot(db_engine)
    response = auth_client.get(PATH, headers=headers)
    assert response.status_code == (401 if actor=="anonymous" else 200)
    assert business_snapshot(db_engine) == before
    response = auth_client.patch(PATH, headers={**headers, "X-Role":"ADMIN"},
                                 json={"expected_version":1,field:CHANGES[field]})
    assert response.status_code == (401 if actor=="anonymous" else 403 if actor=="home" else 200)
    if actor != "admin":
        assert business_snapshot(db_engine) == before


def test_home_cannot_spoof_role_or_metadata(auth_client, db_engine):
    token = login(auth_client, "Nhà")["access_token"]
    before = business_snapshot(db_engine)
    response = patch(auth_client, token, expected_version=1, away_mode=True, role="ADMIN", updated_by="admin")
    assert response.status_code == 403 and business_snapshot(db_engine) == before


def test_bootstrap_account_promote_demote_and_settings_end_to_end(app_factory, db_engine):
    # Use a fresh independently migrated database for real bootstrap, not seeded accounts.
    app = app_factory()
    assert app.state.identity.bootstrap_admin("First", PASSWORD)
    with TestClient(app) as client:
        admin = login(client, "First")["access_token"]
        new_user = create(client, admin, "New").json()["user_id"]
        home = login(client, "New")["access_token"]
        assert get_settings(client, home) == get_settings(client, admin)
        assert patch(client, home, expected_version=1, away_mode=True).status_code == 403
        assert change(client, admin, new_user, "ADMIN").status_code == 200
        assert client.get(PATH, headers=bearer(home)).status_code == 401
        promoted = login(client, "New")["access_token"]
        assert patch(client, promoted, expected_version=1, away_mode=True).status_code == 200
        assert change(client, admin, new_user, "HOME_USER").status_code == 200
        assert patch(client, promoted, expected_version=2, away_mode=False).status_code == 401
        demoted = login(client, "New")["access_token"]
        assert get_settings(client, demoted)["away_mode"] is True
        assert patch(client, demoted, expected_version=2, away_mode=False).status_code == 403


@pytest.mark.parametrize("state", ["invalid", "expired", "logged_out"])
def test_invalid_session_cannot_read_or_write_settings(auth_client, db_engine, fake_clock, state):
    token = login(auth_client)["access_token"]
    if state == "invalid":
        token = "invalid"
    elif state == "expired":
        fake_clock.advance(wall_seconds=3600)
    else:
        assert auth_client.post("/api/v1/auth/logout", headers=bearer(token)).status_code == 204
    before = business_snapshot(db_engine)
    assert auth_client.get(PATH, headers=bearer(token)).status_code == 401
    assert patch(auth_client, token, expected_version=1, away_mode=True).status_code == 401
    assert business_snapshot(db_engine) == before
