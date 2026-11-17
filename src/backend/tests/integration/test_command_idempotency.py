"""Permanent HTTP identity and concurrent acceptance via independent requests."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import text

from tests.contract.test_command_http import URL, body
from tests.fakes.command_peer import CommandPeer
from tests.integration.test_command_nominal import wait_sync


@pytest.mark.parametrize("mode", ["same", "mixed", "different"])
def test_concurrent_keys_have_one_active_command(gateway_host, db_engine, mode):
    host = gateway_host
    peer = CommandPeer(host)
    try:
        wait_sync(db_engine)
        headers = host.login()
        original = body()
        payloads = [dict(original) for _ in range(20)]
        if mode == "mixed":
            for value in payloads[10:]:
                value["requested_state"] = "OFF"
        if mode == "different":
            payloads = [body() for _ in range(20)]
        gate = Barrier(20, timeout=10)

        def post(value):
            gate.wait()
            return host.http.post(URL, headers=headers, json=value)

        with ThreadPoolExecutor(20) as pool:
            responses = list(pool.map(post, payloads))
        assert all(r.status_code in {202, 409} for r in responses)
        accepted = [r.json() for r in responses if r.status_code == 202]
        assert len(accepted) == {"same": 20, "mixed": 10, "different": 1}[mode]
        assert len({r["cmd_id"] for r in accepted}) == 1
        assert len({r["override_at_accept"] for r in accepted}) == 1
        if mode == "mixed":
            assert all(
                r.json()["code"] == "REQUEST_ID_CONFLICT" and r.json()["cmd_id"] is None
                for r in responses
                if r.status_code == 409
            )
        if mode == "different":
            assert all(
                r.json()["code"] == "DEVICE_BUSY"
                for r in responses
                if r.status_code == 409
            )
        execute = peer.until("command.execute")
        assert execute["cmd_id"] == accepted[0]["cmd_id"]
        with db_engine.connect() as connection:
            assert (
                connection.scalar(text("SELECT COUNT(*) FROM command_dispatches")) == 1
            )
            assert (
                connection.scalar(
                    text("SELECT SUM(last_accepted_sequence) FROM device_controls")
                )
                == 1
            )
            assert (
                connection.scalar(
                    text("SELECT SUM(override_version) FROM device_controls")
                )
                == 1
            )
            assert connection.scalar(text("SELECT COUNT(*) FROM commands")) == (
                20 if mode == "different" else 1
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


def test_terminal_retry_survives_new_session_restart_and_long_retention(
    gateway_host, db_engine
):
    host = gateway_host
    peer = CommandPeer(host)
    payload = body()
    try:
        wait_sync(db_engine)
        headers = host.login()
        accepted = host.http.post(URL, headers=headers, json=payload).json()
        peer.evidence(peer.until("command.execute"))
        peer.until("command.receipt")
        first = host.http.get(URL + "/" + accepted["cmd_id"], headers=headers).json()
    finally:
        peer.close()
    host.stop()
    host.start()
    host.command("advance", wall=31 * 86400, monotonic=31 * 86400)
    headers = host.login()
    response = host.http.post(
        URL, headers=headers, json=dict(reversed(list(payload.items())))
    )
    assert response.status_code == 200
    result = response.json()
    for key in (
        "cmd_id",
        "created_at",
        "accepted_at",
        "override_at_accept",
        "device_sequence",
        "executed_status",
        "result_version",
        "completed_at",
        "ack_received_at",
    ):
        assert result[key] == first[key]
    with db_engine.connect() as connection:
        assert connection.scalar(text("SELECT COUNT(*) FROM commands")) == 1
        assert connection.scalar(text("SELECT COUNT(*) FROM command_evidence")) == 1
        assert (
            connection.scalar(
                text("SELECT SUM(last_accepted_sequence) FROM device_controls")
            )
            == 1
        )
    assert not any(
        s["type"] == "command.execute"
        for s in host.command("metrics")["send"]["starts"]
    )


def test_other_device_has_independent_sequence_lock_and_active_slot(
    gateway_host, db_engine
):
    peer = CommandPeer(gateway_host)
    try:
        wait_sync(db_engine)
        headers = gateway_host.login()
        first = gateway_host.http.post(URL, headers=headers, json=body()).json()
        second = gateway_host.http.post(
            URL,
            headers=headers,
            json=body(device_id="servo-01", requested_state="OPEN"),
        ).json()
        assert first["executed_status"] == second["executed_status"] == "PENDING"
        assert first["device_sequence"] == second["device_sequence"] == 1
        assert {
            peer.until("command.execute")["cmd_id"],
            peer.until("command.execute")["cmd_id"],
        } == {first["cmd_id"], second["cmd_id"]}
        with db_engine.connect() as connection:
            assert (
                connection.scalar(
                    text(
                        "SELECT COUNT(*) FROM device_controls WHERE active_cmd_id IS NOT NULL"
                    )
                )
                == 2
            )
            assert (
                connection.scalar(
                    text(
                        "SELECT manual_override_until FROM device_controls WHERE device_id='led-01'"
                    )
                )
                is None
            )
    finally:
        peer.close()
