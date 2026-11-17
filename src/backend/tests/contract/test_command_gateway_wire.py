"""T014 v2 handshake/control draft; v1 remains independently available."""

import pytest

from tests.fakes.command_peer import CommandPeer

pytestmark = pytest.mark.gateway_transport


def test_v2_negotiates_capabilities_and_per_device_control(gateway_host):
    peer = CommandPeer(gateway_host)
    try:
        assert peer.socket.subprotocol == "michan.gateway.v2"
        assert set(peer.syncs) == {"fan-01", "led-01", "servo-01"}
        assert all(s["manual_override_until"] is None for s in peer.syncs.values())
        assert all(s["expected_ledger_id"] is None for s in peer.syncs.values())
    finally:
        peer.close()
