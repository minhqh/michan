"""US1-AS3/6: admission order, revalidation and shared budgets."""

import pytest
from sqlalchemy import text

from tests.auth_support import bearer, login
from tests.contract.test_command_http import URL, body


def test_revoked_session_cannot_consume_request_identity(
    dashboard, auth_client, db_engine
):
    headers = bearer(login(auth_client)["access_token"])
    assert auth_client.post("/api/v1/auth/logout", headers=headers).status_code == 204
    assert auth_client.post(URL, headers=headers, json=body()).status_code == 401
    with db_engine.connect() as connection:
        assert connection.scalar(text("SELECT COUNT(*) FROM commands")) == 0


def test_command_quota_uses_existing_write_budget(
    dashboard, auth_client, fake_clock, db_engine
):
    headers = bearer(login(auth_client)["access_token"])
    fake_clock.advance(monotonic_ns=60_000_000_000)
    payload = body()
    for _ in range(20):
        assert auth_client.post(URL, headers=headers, json=payload).status_code == 409
    response = auth_client.post(URL, headers=headers, json=payload)
    assert response.status_code == 429 and int(response.headers["retry-after"]) > 0
    assert response.headers["cache-control"] == "no-store"
    with db_engine.connect() as connection:
        assert connection.scalar(text("SELECT COUNT(*) FROM commands")) == 1


def test_limiter_unavailable_precedes_body_and_identity(
    dashboard, auth_client, auth_app, db_engine
):
    headers = bearer(login(auth_client)["access_token"])
    auth_app.state.abuse_control = None
    response = auth_client.post(URL, headers=headers, content="{broken")
    assert (
        response.status_code == 503
        and response.json()["code"] == "ABUSE_CONTROL_UNAVAILABLE"
    )
    with db_engine.connect() as connection:
        assert connection.scalar(text("SELECT COUNT(*) FROM commands")) == 0


@pytest.mark.parametrize("suffix", ["?extra=1", "?limit=1&limit=2"])
def test_detail_forbids_query(dashboard, auth_client, suffix):
    headers = bearer(login(auth_client)["access_token"])
    response = auth_client.get(
        URL + "/11111111-1111-4111-8111-111111111111" + suffix, headers=headers
    )
    assert response.status_code == 422


def test_revoke_after_preliminary_auth_is_rechecked_under_guard(
    dashboard, auth_client, auth_app, db_engine, monkeypatch
):
    headers = bearer(login(auth_client)["access_token"])
    identity = auth_app.state.identity
    original = identity.authenticate

    def revoke_after_auth(token):
        principal = original(token)
        identity.logout(token)
        return principal

    monkeypatch.setattr(identity, "authenticate", revoke_after_auth)
    response = auth_client.post(URL, headers=headers, json=body())
    assert response.status_code == 401
    with db_engine.connect() as connection:
        assert connection.scalar(text("SELECT COUNT(*) FROM commands")) == 0
