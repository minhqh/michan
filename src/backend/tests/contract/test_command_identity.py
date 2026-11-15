"""US2 account-scoped permanent identities, including durable refusals."""

from sqlalchemy import text

from tests.auth_support import bearer, login
from tests.contract.test_command_http import URL, body


def test_same_uuid_is_scoped_to_account_and_refusal_survives_new_session(
    dashboard, auth_client, db_engine, fake_clock
):
    payload = body()
    headers = bearer(login(auth_client, "Nhà")["access_token"])
    first = auth_client.post(URL, headers=headers, json=payload)
    assert first.status_code == 409
    cmd_id = first.json()["cmd_id"]
    fake_clock.advance(wall_seconds=31 * 86400, monotonic_ns=31 * 86400 * 10**9)
    headers = bearer(login(auth_client, "Nhà")["access_token"])
    retry = auth_client.post(
        URL, headers=headers, json=dict(reversed(list(payload.items())))
    )
    assert retry.status_code == 409 and retry.json()["cmd_id"] == cmd_id
    admin = bearer(login(auth_client)["access_token"])
    other = auth_client.post(URL, headers=admin, json=payload)
    assert other.status_code == 409 and other.json()["cmd_id"] != cmd_id
    conflict = auth_client.post(
        URL, headers=headers, json=payload | {"requested_state": "OFF"}
    )
    assert (
        conflict.status_code == 409 and conflict.json()["code"] == "REQUEST_ID_CONFLICT"
    )
    assert conflict.json()["cmd_id"] is None
    with db_engine.connect() as connection:
        assert connection.scalar(text("SELECT COUNT(*) FROM commands")) == 2
        assert (
            connection.scalar(
                text("SELECT SUM(last_accepted_sequence) FROM device_controls")
            )
            == 0
        )
