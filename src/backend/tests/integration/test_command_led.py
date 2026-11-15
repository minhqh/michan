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
