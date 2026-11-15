"""Manual lock is independent from outcome, historical state and settings."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from tests.contract.test_command_http import URL, body
from tests.fakes.command_peer import CommandPeer
from tests.integration.test_command_nominal import wait_sync


def test_later_manual_deadline_is_not_shortened_or_version_bumped(
    gateway_host, db_engine
):
    host = gateway_host
    future = datetime.now(UTC) + timedelta(hours=1)
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE device_controls SET manual_override_until=:deadline, override_version=1 WHERE device_id='fan-01'"
            ),
            {"deadline": future.replace(tzinfo=None)},
        )
    peer = CommandPeer(host)
    try:
        wait_sync(db_engine)
        headers = host.login()
        payload = body()
        accepted = host.http.post(URL, headers=headers, json=payload).json()
        assert datetime.fromisoformat(accepted["override_at_accept"]) == future
        frame = peer.until("command.execute")
        assert datetime.fromisoformat(frame["manual_override_until"]) == future
        peer.evidence(frame, success=False)
        peer.until("command.receipt")
        retry = host.http.post(URL, headers=headers, json=payload).json()
        assert (
            retry["executed_status"] == "FAILED"
            and retry["override_at_accept"] == accepted["override_at_accept"]
        )
        with db_engine.connect() as connection:
            assert (
                connection.scalar(
                    text(
                        "SELECT override_version FROM device_controls WHERE device_id='fan-01'"
                    )
                )
                == 1
            )
        devices = host.http.get("/api/v1/devices", headers=headers).json()["items"]
        fan = next(d for d in devices if d["device_id"] == "fan-01")
        assert (
            fan["confirmed_state"] == "UNKNOWN"
            and fan["manual_override_until"] == accepted["override_at_accept"]
        )
        assert all(
            d["manual_override_until"] is None
            for d in devices
            if d["device_id"] != "fan-01"
        )
    finally:
        peer.close()


def test_lock_change_emits_new_control_sync_without_settings_expansion(
    gateway_host, db_engine
):
    host = gateway_host
    peer = CommandPeer(host)
    try:
        wait_sync(db_engine)
        headers = host.login()
        accepted = host.http.post(URL, headers=headers, json=body()).json()
        peer.evidence(peer.until("command.execute"))
        peer.until("command.receipt")
        old = peer.syncs["fan-01"]
        frame = peer.until("control.sync")
        while frame["device_id"] != "fan-01":
            peer.handle(frame)
            frame = peer.until("control.sync")
        assert frame["control_version"] > old["control_version"]
        assert frame["sync_id"] != old["sync_id"]
        assert frame["manual_override_until"] == accepted["override_at_accept"]
        assert frame["expected_ledger_id"] == peer.ledger
        peer.handle(frame)
    finally:
        peer.close()


def test_lock_sync_does_not_wait_for_resolution_of_unknown(gateway_host, db_engine):
    host = gateway_host
    peer = CommandPeer(host)
    try:
        wait_sync(db_engine)
        headers = host.login()
        accepted = host.http.post(URL, headers=headers, json=body()).json()
        peer.until("command.execute")
        host.command("advance", wall=10, monotonic=10)
        frame = peer.until("control.sync")
        assert (
            frame["device_id"] == "fan-01"
            and frame["manual_override_until"] == accepted["override_at_accept"]
        )
        assert (
            host.http.get(URL + "/" + accepted["cmd_id"], headers=headers).json()[
                "executed_status"
            ]
            == "UNKNOWN"
        )
    finally:
        peer.close()
