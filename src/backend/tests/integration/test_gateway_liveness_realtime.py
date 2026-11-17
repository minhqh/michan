import json
import time

import pytest
from websockets.exceptions import ConnectionClosed

from tests.integration.test_gateway_authentication import frames

pytestmark = pytest.mark.gateway_transport


def test_real_twenty_second_heartbeat_sixty_second_expiry(gateway_host, record_property):
    host = gateway_host
    with host.connect() as socket:
        started = time.monotonic()
        _, snapshot = frames(socket)
        socket.send(json.dumps({"type": "settings.applied", "schema_version": 1,
                               "gateway_id": "test-gateway", "config_version": snapshot["config_version"]}))
        request = json.loads(socket.recv(timeout=22))
        first = time.monotonic() - started
        assert request["type"] == "heartbeat.request" and 19 <= first <= 21
        # Leave both challenges unanswered. Separate backpressure tests exercise
        # admitted SQL and settings reads blocked while the loop publishes expiry.
        with pytest.raises(ConnectionClosed) as closed:
            while True:
                socket.recv(timeout=43)
        elapsed = time.monotonic() - started
        assert closed.value.rcvd.code == 4000
        assert 59 <= elapsed <= 61
        assert host.command("snapshot")["connection"][0] == "OFFLINE"
        record_property("heartbeat_seconds", first)
        record_property("offline_seconds", elapsed)
