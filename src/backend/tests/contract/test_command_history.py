"""Admin history strict bounds and one-snapshot1000 tied rows."""

from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import insert

from michan_backend.commands.models import Command
from tests.auth_support import bearer, login
from tests.contract.test_command_http import validate

HISTORY = "/api/v1/command-logs"


@pytest.mark.parametrize(
    "query",
    [
        "limit=0",
        "limit=101",
        "offset=-1",
        "offset=9223372036854775808",
        "limit=1.0",
        "limit=1&limit=2",
        "unknown=secret",
        "status=pending",
        "device_id=",
        "from=2026-11-10T00:00:00Z",
        "from=2026-11-10T00:00:00Z&to=2026-11-09T00:00:00Z",
        "from=2026-11-01T00:00:00Z&to=2026-11-10T00:00:00Z",
    ],
)
def test_history_strict_queries(dashboard, auth_client, query):
    headers = bearer(login(auth_client)["access_token"])
    response = auth_client.get(HISTORY + "?" + query, headers=headers)
    assert response.status_code == 422
    assert "secret" not in response.text


def test_history_admin_before_parse_and_empty_page(dashboard, auth_client):
    assert auth_client.get(HISTORY + "?unknown=x").status_code == 401
    home = bearer(login(auth_client, "Nh\u00e0")["access_token"])
    assert auth_client.get(HISTORY + "?limit=bad", headers=home).status_code == 403
    admin = bearer(login(auth_client)["access_token"])
    response = auth_client.get(HISTORY, headers=admin)
    assert response.status_code == 200 and response.json() == {
        "items": [],
        "limit": 20,
        "offset": 0,
        "total": 0,
    }
    assert response.headers["cache-control"] == "no-store"
    assert (
        auth_client.request("GET", HISTORY, headers=admin, content="{}").status_code
        == 422
    )


def test_history_thousand_ties_stable_order_filters_and_empty_offset(
    dashboard, auth_client, db_engine, accounts, fake_clock
):
    now = fake_clock.utcnow()
    ids = sorted(str(uuid4()) for _ in range(1000))
    rows = []
    for cmd_id in ids:
        rows.append(
            {
                "cmd_id": cmd_id,
                "user_id": accounts["admin"],
                "operation": "UI_DEVICE_CONTROL",
                "client_request_id": str(uuid4()),
                "content_version": 1,
                "canonical_content": '{"device_id":"fan-01","requested_state":"ON"}',
                "gateway_id": "test-gateway",
                "device_id": "fan-01",
                "device_type": "FAN",
                "requested_state": "ON",
                "intent": "TURN_ON_FAN",
                "command_source": "UI_BUTTON",
                "recognition_source": "NONE",
                "executed_status": "REJECTED",
                "error_code": "GATEWAY_OFFLINE",
                "created_at": now - timedelta(seconds=1),
                "completed_at": now,
                "result_version": 1,
            }
        )
    with db_engine.begin() as connection:
        connection.execute(insert(Command), rows)
    headers = bearer(login(auth_client)["access_token"])
    seen = []
    for offset in range(0, 1000, 100):
        response = auth_client.get(
            HISTORY,
            headers=headers,
            params={"limit": 100, "offset": offset, "status": "REJECTED"},
        )
        assert response.status_code == 200
        value = response.json()
        assert (
            value["total"] == 1000
            and value["limit"] == 100
            and value["offset"] == offset
        )
        seen.extend(item["cmd_id"] for item in value["items"])
        for item in value["items"]:
            validate(item, "Command")
    assert seen == list(reversed(ids)) and len(set(seen)) == 1000
    response = auth_client.get(HISTORY, headers=headers, params={"offset": 1000})
    assert response.json() == {"items": [], "limit": 20, "offset": 1000, "total": 1000}
    assert (
        auth_client.get(
            HISTORY, headers=headers, params={"device_id": "missing"}
        ).json()["total"]
        == 0
    )
    excluded = {"from": now.isoformat(), "to": (now + timedelta(seconds=1)).isoformat()}
    assert (
        auth_client.get(HISTORY, headers=headers, params=excluded).json()["total"] == 0
    )


def test_history_count_and_page_use_one_statement(dashboard, auth_client, db_engine):
    from sqlalchemy import event

    headers = bearer(login(auth_client)["access_token"])
    seen = []

    def capture(conn, cursor, statement, parameters, context, many):
        if "commands" in statement.lower() and statement.lstrip().upper().startswith(
            ("SELECT", "WITH")
        ):
            seen.append(statement)

    event.listen(db_engine, "before_cursor_execute", capture)
    try:
        response = auth_client.get(HISTORY, headers=headers)
        assert response.status_code == 200
    finally:
        event.remove(db_engine, "before_cursor_execute", capture)
    # Readiness may inspect active commands; the history statement must contain
    # both count and page. No separate COUNT followed by a different page snapshot.
    history = [sql for sql in seen if "count(" in sql.lower()]
    assert (
        len(history) == 1
        and "limit" in history[0].lower()
        and "join" in history[0].lower()
    )
