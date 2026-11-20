"""History/detail privacy, effective UNKNOWN filter and read budgets."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from tests.auth_support import bearer, login
from tests.contract.test_command_http import URL, body
from tests.fakes.command_peer import CommandPeer
from tests.integration.test_command_nominal import wait_sync

HISTORY = "/api/v1/command-logs"


def test_history_effective_unknown_filter_without_waiting_for_timer_write(
    gateway_host, db_engine
):
    host = gateway_host
    peer = CommandPeer(host)
    try:
        wait_sync(db_engine)
        headers = host.login()
        host.command("freeze", utc=datetime.now(UTC).isoformat())
        accepted = host.http.post(URL, headers=headers, json=body()).json()
        peer.until("command.execute")
        host.command("advance", wall=10, monotonic=10)
        params = {
            "status": "UNKNOWN",
            "from": (
                datetime.fromisoformat(accepted["created_at"]) - timedelta(seconds=1)
            ).isoformat(),
            "to": (
                datetime.fromisoformat(accepted["created_at"]) + timedelta(seconds=20)
            ).isoformat(),
        }
        response = host.http.get(HISTORY, headers=headers, params=params)
        assert response.status_code == 200
        assert (
            response.json()["total"] == 1
            and response.json()["items"][0]["executed_status"] == "UNKNOWN"
        )
        assert response.json()["items"][0]["completed_at"] is None
        params["status"] = "PENDING"
        assert (
            host.http.get(HISTORY, headers=headers, params=params).json()["total"] == 0
        )
    finally:
        peer.close()


def test_history_uses_shared_read_quota_and_no_store_cors(
    dashboard, auth_client, auth_app, accounts
):
    headers = bearer(login(auth_client)["access_token"]) | {
        "Origin": "http://localhost:5173"
    }
    for _ in range(120):
        auth_app.state.abuse_control.admit(
            "testclient", "listDevices", user_id=accounts["admin"]
        )
    response = auth_client.get(HISTORY, headers=headers)
    assert response.status_code == 429 and int(response.headers["retry-after"]) >= 1
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "retry-after" in response.headers["access-control-expose-headers"].lower()


def test_history_limiter_unavailable_precedes_query(dashboard, auth_client, auth_app):
    headers = bearer(login(auth_client)["access_token"])
    auth_app.state.abuse_control = None
    response = auth_client.get(HISTORY + "?limit=bad", headers=headers)
    assert (
        response.status_code == 503
        and response.json()["code"] == "ABUSE_CONTROL_UNAVAILABLE"
    )


def test_read_revalidates_revocation_after_preliminary_auth(
    dashboard, auth_client, auth_app, monkeypatch
):
    headers = bearer(login(auth_client)["access_token"])
    original = auth_app.state.commands.history

    def revoke(*args, **kwargs):
        with auth_app.state.sessions.begin() as session:
            session.execute(
                text("UPDATE auth_sessions SET revoked_at=:now"),
                {"now": auth_app.state.clock.utcnow().replace(tzinfo=None)},
            )
        return original(*args, **kwargs)

    monkeypatch.setattr(auth_app.state.commands, "history", revoke)
    assert auth_client.get(HISTORY, headers=headers).status_code == 401
