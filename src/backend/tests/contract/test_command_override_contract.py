"""Current sync, trusted clock and priority are execution prerequisites."""

import pytest

from tests.contract.test_command_http import URL, body
from tests.fakes.command_peer import CommandPeer
from tests.integration.test_command_nominal import wait_sync


@pytest.mark.parametrize(
    "clock,alert,device,reason",
    [
        ("UNTRUSTED", "INACTIVE", "fan-01", "GATEWAY_UNAVAILABLE"),
        ("TRUSTED", "ACTIVE", "led-01", "PRIORITY_BLOCKED"),
        ("TRUSTED", "UNKNOWN", "led-01", "GATEWAY_UNAVAILABLE"),
    ],
)
def test_sync_and_priority_deny_without_override(
    gateway_host, db_engine, clock, alert, device, reason
):
    peer = CommandPeer(gateway_host, clock_status=clock, alert=alert)
    try:
        wait_sync(db_engine)
        headers = gateway_host.login()
        response = gateway_host.http.post(
            URL, headers=headers, json=body(device_id=device)
        )
        assert response.status_code == 409 and response.json()["code"] == reason
        detail = gateway_host.http.get(
            URL + "/" + response.json()["cmd_id"], headers=headers
        ).json()
        assert detail["accepted_at"] is None and detail["override_at_accept"] is None
        devices = gateway_host.http.get("/api/v1/devices", headers=headers).json()[
            "items"
        ]
        assert all(d["manual_override_until"] is None for d in devices)
    finally:
        peer.close()
