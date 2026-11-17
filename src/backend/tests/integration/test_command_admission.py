"""US1-AS4/6: unavailable state persists denial; infrastructure failures do not."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from tests.auth_support import bearer, login
from tests.contract.test_command_http import URL, body
from tests.fakes.command_peer import CommandPeer
from tests.integration.test_command_nominal import wait_sync
from tests.integration.test_gateway_authentication import frames


def test_v1_online_is_not_command_ready(gateway_host):
    host = gateway_host
    headers = host.login()
    with host.connect() as socket:
        frames(socket)
        response = host.http.post(URL, headers=headers, json=body())
        assert (
            response.status_code == 409
            and response.json()["code"] == "GATEWAY_UNAVAILABLE"
        )


def test_storage_failure_does_not_consume_key(
    dashboard, auth_client, db_engine, database_fault
):
    headers = bearer(login(auth_client)["access_token"])
    with database_fault(
        lambda sql: "INSERT INTO commands" in sql,
        lambda: OperationalError("injected", {}, Exception("storage unavailable")),
    ):
        response = auth_client.post(URL, headers=headers, json=body())
    assert (
        response.status_code == 503 and response.json()["code"] == "STORAGE_UNAVAILABLE"
    )
    with db_engine.connect() as connection:
        assert connection.scalar(text("SELECT COUNT(*) FROM commands")) == 0
        assert (
            connection.scalar(
                text("SELECT SUM(last_accepted_sequence) FROM device_controls")
            )
            == 0
        )


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM device_controls WHERE device_id='fan-01'",
        "DELETE FROM system_settings",
    ],
)
def test_corrupt_prerequisite_fails_without_identity(
    dashboard, auth_client, db_engine, sql
):
    headers = bearer(login(auth_client)["access_token"])
    # Settings has dependent sync; remove only controls here, settings corruption
    # uses an invalid schema marker so no FK bypass is required.
    with db_engine.begin() as connection:
        connection.execute(
            text(
                sql
                if "device_controls" in sql
                else "UPDATE alembic_version SET version_num='wrong'"
            )
        )
    response = auth_client.post(URL, headers=headers, json=body())
    assert response.status_code == 503
    with db_engine.connect() as connection:
        assert connection.scalar(text("SELECT COUNT(*) FROM commands")) == 0


@pytest.mark.parametrize("stage", ["commands", "device_controls", "command_dispatches"])
def test_accepted_rows_roll_back_together(gateway_host, db_engine, stage):
    host = gateway_host
    peer = CommandPeer(host)
    try:
        wait_sync(db_engine)
        headers = host.login()
        host.command("fault", target="sql", mode="error", code=stage)
        response = host.http.post(URL, headers=headers, json=body())
        assert response.status_code >= 500
        assert host.command("barrier", target="sql")["entered"]
        host.command("fault", target="sql", mode="clear")
        with db_engine.connect() as connection:
            assert connection.scalar(text("SELECT COUNT(*) FROM commands")) == 0
            assert (
                connection.scalar(text("SELECT COUNT(*) FROM command_dispatches")) == 0
            )
            assert (
                connection.scalar(
                    text("SELECT SUM(last_accepted_sequence) FROM device_controls")
                )
                == 0
            )
            assert (
                connection.scalar(
                    text(
                        "SELECT COUNT(*) FROM device_controls WHERE manual_override_until IS NOT NULL OR active_cmd_id IS NOT NULL"
                    )
                )
                == 0
            )
        assert not any(
            s["type"] == "command.execute"
            for s in host.command("metrics")["send"]["starts"]
        )
    finally:
        host.command("fault", target="sql", mode="clear")
        peer.close()


def test_accepted_before_logout_finishes_and_equal_target_is_new_command(
    gateway_host, db_engine
):
    host = gateway_host
    peer = CommandPeer(host)
    try:
        wait_sync(db_engine)
        headers = host.login()
        response = host.http.post(URL, headers=headers, json=body())
        assert response.status_code == 202
        first = response.json()
        execute = peer.until("command.execute")
        assert host.http.post("/api/v1/auth/logout", headers=headers).status_code == 204
        peer.evidence(execute)
        assert peer.until("command.receipt")["disposition"] == "ACCEPTED"
        headers = host.login()
        assert (
            host.http.get(URL + "/" + first["cmd_id"], headers=headers).json()[
                "executed_status"
            ]
            == "SUCCEEDED"
        )
        second = host.http.post(URL, headers=headers, json=body())
        assert second.status_code == 202 and second.json()["cmd_id"] != first["cmd_id"]
        assert second.json()["executed_status"] == "PENDING"
        assert peer.until("command.execute")["device_sequence"] == 2
    finally:
        peer.close()


def test_capacity_refuses_new_key_but_preserves_existing_lookup(
    gateway_host, db_engine
):
    host = gateway_host
    peer = CommandPeer(host)
    try:
        wait_sync(db_engine)
        headers = host.login()
        payload = body()
        first = host.http.post(URL, headers=headers, json=payload)
        assert first.status_code == 202
        peer.evidence(peer.until("command.execute"))
        peer.until("command.receipt")
        assert host.command("command_capacity", mode="fill")["held"] == 8
        retry = host.http.post(URL, headers=headers, json=payload)
        assert (
            retry.status_code == 200
            and retry.json()["cmd_id"] == first.json()["cmd_id"]
        )
        assert retry.json()["override_at_accept"] == first.json()["override_at_accept"]
        rejected = host.http.post(URL, headers=headers, json=body())
        assert (
            rejected.status_code == 503
            and rejected.json()["code"] == "COMMAND_CAPACITY_UNAVAILABLE"
        )
        with db_engine.connect() as connection:
            assert connection.scalar(text("SELECT COUNT(*) FROM commands")) == 1
            assert (
                connection.scalar(
                    text("SELECT SUM(last_accepted_sequence) FROM device_controls")
                )
                == 1
            )
    finally:
        host.command("command_capacity", mode="clear")
        peer.close()
