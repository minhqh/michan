import json

import pytest

from tests.contract.test_gateway_telemetry import event, result
from tests.integration.test_gateway_authentication import frames

pytestmark = pytest.mark.gateway_transport


def test_backend_restart_preserves_duplicate_metadata(gateway_host):
    host = gateway_host
    payload = event("durable-retry")
    with host.connect() as socket:
        frames(socket)
        socket.send(json.dumps(payload))
        first = result(socket)
    host.stop()
    host.start()
    with host.connect() as socket:
        frames(socket)
        socket.send(json.dumps(dict(payload, is_replay=True)))
        second = result(socket)
    assert second["disposition"] == "DUPLICATE"
    assert second["event"] == first["event"]
