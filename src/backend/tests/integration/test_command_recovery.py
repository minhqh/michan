"""No execution replay, durable UNKNOWN and bounded read-only reconciliation."""

import time
from datetime import UTC, datetime

import pytest
from sqlalchemy import text

from tests.contract.test_command_http import URL, body
from tests.fakes.command_peer import CommandPeer
from tests.integration.test_command_nominal import wait_sync
from tests.integration.test_gateway_backpressure import entered


def status(host, headers, cmd_id):
    response = host.http.get(URL + "/" + cmd_id, headers=headers)
    assert response.status_code == 200
    return response.json()


def test_timeout_materializes_unknown_and_query_starts_are_spaced(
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
        assert status(host, headers, accepted["cmd_id"])["executed_status"] == "UNKNOWN"
        first = peer.until("command.query")
        with db_engine.connect() as connection:
            assert (
                connection.scalar(text("SELECT executed_status FROM commands"))
                == "UNKNOWN"
            )
            assert (
                connection.scalar(text("SELECT query_id FROM command_reconciliations"))
                == first["query_id"]
            )
        peer.send(
            dict(
                first,
                type="command.query_result",
                lookup_status="NOT_SEEN",
                evidence=None,
            )
        )
        host.command("advance", wall=14.999, monotonic=14.999)
        time.sleep(0.25)
        queries = [
            s
            for s in host.command("metrics")["send"]["starts"]
            if s["type"] == "command.query"
        ]
        assert len(queries) == 1
        host.command("advance", wall=0.001, monotonic=0.001)
        second = peer.until("command.query")
        assert second["query_id"] != first["query_id"]
        current = status(host, headers, accepted["cmd_id"])
        assert (
            current["executed_status"] == "UNKNOWN"
            and current["override_at_accept"] == accepted["override_at_accept"]
        )
        assert (
            host.http.post(URL, headers=headers, json=body()).json()["code"]
            == "DEVICE_RESULT_UNRESOLVED"
        )
        assert (
            len(
                [
                    s
                    for s in host.command("metrics")["send"]["starts"]
                    if s["type"] == "command.execute"
                ]
            )
            == 1
        )
    finally:
        peer.close()


@pytest.mark.parametrize("marker", [False, True])
def test_restart_classifies_without_reexecution_and_preserves_lock(
    gateway_host, db_engine, marker
):
    host = gateway_host
    peer = CommandPeer(host)
    wait_sync(db_engine)
    headers = host.login()
    barrier = "command_after_marker" if marker else "command_dispatch"
    host.command("fault", target=barrier, mode="block")
    accepted = host.http.post(URL, headers=headers, json=body()).json()
    entered(host, barrier)
    host.process.kill()
    host.process.wait(10)
    peer.close()
    host.stop()
    host.start()
    headers = host.login()
    current = status(host, headers, accepted["cmd_id"])
    assert current["executed_status"] == ("UNKNOWN" if marker else "REJECTED")
    assert current["override_at_accept"] == accepted["override_at_accept"]
    with db_engine.connect() as connection:
        assert (
            connection.scalar(text("SELECT executed_status FROM commands"))
            == current["executed_status"]
        )
        assert (
            bool(
                connection.scalar(
                    text(
                        "SELECT active_cmd_id FROM device_controls WHERE device_id='fan-01'"
                    )
                )
            )
            == marker
        )
    assert not any(
        s["type"] == "command.execute"
        for s in host.command("metrics")["send"]["starts"]
    )


def test_wall_rollback_does_not_extend_dispatch_permission(gateway_host, db_engine):
    host = gateway_host
    peer = CommandPeer(host)
    try:
        wait_sync(db_engine)
        headers = host.login()
        host.command("freeze", utc=datetime.now(UTC).isoformat())
        host.command("fault", target="command_dispatch", mode="block")
        accepted = host.http.post(URL, headers=headers, json=body()).json()
        entered(host, "command_dispatch")
        host.command("advance", wall=-20, monotonic=5)
        host.command("fault", target="command_dispatch", mode="clear")
        deadline = time.monotonic() + 3
        while (
            status(host, headers, accepted["cmd_id"])["executed_status"] == "PENDING"
            and time.monotonic() < deadline
        ):
            time.sleep(0.05)
        assert (
            status(host, headers, accepted["cmd_id"])["executed_status"] == "REJECTED"
        )
        assert not any(
            s["type"] == "command.execute"
            for s in host.command("metrics")["send"]["starts"]
        )
    finally:
        host.command("fault", target="command_dispatch", mode="clear")
        peer.close()


@pytest.mark.parametrize("stage", ["dispatch", "ack"])
def test_small_wall_lag_cannot_extend_monotonic_deadline(
    gateway_host, db_engine, stage
):
    host = gateway_host
    peer = CommandPeer(host)
    try:
        wait_sync(db_engine)
        headers = host.login()
        host.command("freeze", utc=datetime.now(UTC).isoformat())
        if stage == "dispatch":
            host.command("fault", target="command_dispatch", mode="block")
        response = host.http.post(URL, headers=headers, json=body())
        accepted = response.json()
        if stage == "dispatch":
            entered(host, "command_dispatch")
            host.command("advance", wall=4, monotonic=5)
            host.command("fault", target="command_dispatch", mode="clear")
            expected = "REJECTED"
        else:
            peer.until("command.execute")
            host.command("advance", wall=9, monotonic=10)
            expected = "UNKNOWN"
        deadline = time.monotonic() + 1
        while (
            status(host, headers, accepted["cmd_id"])["executed_status"] != expected
            and time.monotonic() < deadline
        ):
            time.sleep(0.05)
        assert status(host, headers, accepted["cmd_id"])["executed_status"] == expected
    finally:
        if stage == "dispatch":
            host.command("fault", target="command_dispatch", mode="clear")
        peer.close()
