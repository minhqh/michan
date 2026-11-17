"""Independent LED overlay, source ordering, and current-session freshness."""

import time
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from tests.contract.test_command_http import URL, body
from tests.fakes.command_peer import CommandPeer
from tests.integration.test_command_nominal import wait_sync


def device(host, headers):
    return next(
        d
        for d in host.http.get("/api/v1/devices", headers=headers).json()["items"]
        if d["device_id"] == "led-01"
    )


def alert(peer, revision, state, sequence, observed=None):
    frame = {
        "type": "led.alert.state",
        "schema_version": 2,
        "gateway_id": "test-gateway",
        "device_id": "led-01",
        "ledger_id": peer.ledger,
        "sync_id": peer.syncs["led-01"]["sync_id"],
        "report_sequence": sequence,
        "source_revision": revision,
        "state": state,
        "reasons": ["SECURITY"] if state == "ACTIVE" else [],
        "observed_at": (observed or datetime.now(UTC)).isoformat(),
        "clock_status": "TRUSTED",
    }
    peer.send(frame)
    return frame


def wait_alert(host, headers, expected):
    end = time.monotonic() + 4
    while device(host, headers)["led_alert"]["state"] != expected:
        assert time.monotonic() < end
        time.sleep(0.03)


def apply_lock_sync(peer, revision, state):
    """A new lock sync invalidates freshness; explicitly report the same transition."""
    frame = peer.until("control.sync")
    assert frame["device_id"] == "led-01"
    peer.syncs["led-01"] = frame
    peer.send(
        {
            "type": "control.applied",
            "schema_version": 2,
            "gateway_id": "test-gateway",
            "device_id": "led-01",
            "sync_id": frame["sync_id"],
            "control_version": frame["control_version"],
            "ledger_id": peer.ledger,
            "source_revision_floor": frame["source_revision_floor"],
            "stored_manual_override_until": frame["manual_override_until"],
            "clock_status": "TRUSTED",
        }
    )
    alert(peer, revision, state, 1)


@pytest.mark.parametrize("lag", [0, 1])
def test_alert_expiry_uses_monotonic_age_and_nulls_metadata(
    gateway_host, db_engine, lag
):
    host = gateway_host
    peer = CommandPeer(host)
    try:
        wait_sync(db_engine)
        headers = host.login()
        first = device(host, headers)
        observed = datetime.fromisoformat(first["led_alert"]["observed_at"])
        host.command("freeze", utc=observed.isoformat())
        host.command("advance", wall=8 - lag, monotonic=8)
        current = device(host, headers)
        assert current["led_alert"] == {
            "state": "UNKNOWN",
            "reasons": [],
            "source_revision": None,
            "observed_at": None,
            "valid_until": None,
        }
        assert current["confirmed_state"] == first["confirmed_state"] == "UNKNOWN"
        assert current["manual_override_until"] is None
        assert (
            host.http.post(URL, headers=headers, json=body(device_id="led-01")).json()[
                "code"
            ]
            == "GATEWAY_UNAVAILABLE"
        )
    finally:
        peer.close()


def test_new_alert_barrier_prevents_old_ack_state_and_clear_never_restores(
    gateway_host, db_engine
):
    host = gateway_host
    peer = CommandPeer(host)
    try:
        wait_sync(db_engine)
        headers = host.login()
        accepted = host.http.post(
            URL, headers=headers, json=body(device_id="led-01")
        ).json()
        execute = peer.until("command.execute")
        alert(peer, 3, "ACTIVE", 2)
        wait_alert(host, headers, "ACTIVE")
        # Peer allocator still1: original ACK2 predates alert3 and arrives late.
        proof = peer.evidence(execute)
        assert proof["source_revision"] == 2
        assert peer.until("command.receipt")["disposition"] == "ACCEPTED"
        apply_lock_sync(peer, 3, "ACTIVE")
        wait_alert(host, headers, "ACTIVE")
        first = device(host, headers)
        assert first["confirmed_state"] == "UNKNOWN" and first["last_updated"] is None
        assert first["led_alert"]["state"] == "ACTIVE"
        assert (
            host.http.get(URL + "/" + accepted["cmd_id"], headers=headers).json()[
                "executed_status"
            ]
            == "SUCCEEDED"
        )
        alert(peer, 4, "INACTIVE", 2)
        wait_alert(host, headers, "INACTIVE")
        cleared = device(host, headers)
        assert (
            cleared["confirmed_state"] == "UNKNOWN" and cleared["last_updated"] is None
        )
        assert cleared["manual_override_until"] == accepted["override_at_accept"]
        peer.send(
            {
                "type": "command.evidence",
                "schema_version": 2,
                "gateway_id": "test-gateway",
                "evidence": proof,
            }
        )
        assert peer.until("command.receipt")["disposition"] == "DUPLICATE"
        assert device(host, headers) == cleared
    finally:
        peer.close()


def test_duplicate_and_conflicting_alert_do_not_refresh_or_change_order(
    gateway_host, db_engine
):
    host = gateway_host
    peer = CommandPeer(host)
    try:
        wait_sync(db_engine)
        headers = host.login()
        first = device(host, headers)["led_alert"]
        observed = datetime.fromisoformat(first["observed_at"])
        host.command("freeze", utc=observed.isoformat())
        host.command("advance", wall=7, monotonic=7)
        alert(peer, 1, "INACTIVE", 1, observed)
        alert(peer, 1, "ACTIVE", 2, observed + timedelta(seconds=7))
        time.sleep(0.15)
        assert device(host, headers)["led_alert"] == first
        host.command("advance", wall=1, monotonic=1)
        assert device(host, headers)["led_alert"]["state"] == "UNKNOWN"
        with db_engine.connect() as connection:
            assert (
                connection.scalar(
                    text("SELECT source_revision FROM led_alert_observations")
                )
                == 1
            )
    finally:
        peer.close()


def test_known_alert_refresh_after_newer_ack_keeps_shared_order(
    gateway_host, db_engine
):
    host = gateway_host
    peer = CommandPeer(host)
    try:
        wait_sync(db_engine)
        headers = host.login()
        accepted = host.http.post(
            URL, headers=headers, json=body(device_id="led-01")
        ).json()
        peer.evidence(peer.until("command.execute"))
        peer.until("command.receipt")
        apply_lock_sync(peer, 1, "INACTIVE")
        wait_alert(host, headers, "INACTIVE")
        confirmed = device(host, headers)
        assert confirmed["confirmed_state"] == "ON"
        alert(peer, 1, "INACTIVE", 2)
        end = time.monotonic() + 3
        while (
            device(host, headers)["led_alert"]["observed_at"]
            == confirmed["led_alert"]["observed_at"]
        ):
            assert time.monotonic() < end
            time.sleep(0.03)
        refreshed = device(host, headers)
        assert (
            refreshed["confirmed_state"] == "ON"
            and refreshed["last_command_id"] == accepted["cmd_id"]
        )
        assert refreshed["last_updated"] == confirmed["last_updated"]
        assert refreshed["led_alert"]["source_revision"] == 1
        with db_engine.connect() as connection:
            assert (
                connection.scalar(
                    text(
                        "SELECT highest_source_revision FROM device_controls WHERE device_id='led-01'"
                    )
                )
                == 2
            )
    finally:
        peer.close()


def test_led_expiry_rechecked_after_marker_with_small_wall_lag(gateway_host, db_engine):
    from tests.integration.test_gateway_backpressure import entered

    host = gateway_host
    peer = CommandPeer(host)
    try:
        wait_sync(db_engine)
        headers = host.login()
        observed = device(host, headers)["led_alert"]["observed_at"]
        host.command("freeze", utc=observed)
        host.command("advance", wall=4, monotonic=4)
        host.command("fault", target="command_after_marker", mode="block")
        response = host.http.post(URL, headers=headers, json=body(device_id="led-01"))
        assert response.status_code == 202
        entered(host, "command_after_marker")
        # Execution is only four seconds old, but LED proof is eight seconds old.
        host.command("advance", wall=3, monotonic=4)
        host.command("fault", target="command_after_marker", mode="clear")
        end = time.monotonic() + 3
        while time.monotonic() < end:
            result = host.http.get(
                URL + "/" + response.json()["cmd_id"], headers=headers
            ).json()
            if result["executed_status"] != "PENDING":
                break
            time.sleep(0.05)
        assert result["executed_status"] == "UNKNOWN"
        assert result["sent_at"] is None
        assert not any(
            s["type"] == "command.execute"
            for s in host.command("metrics")["send"]["starts"]
        )
    finally:
        host.command("fault", target="command_after_marker", mode="clear")
        peer.close()
