import json
import time

import pytest

from tests.contract.test_gateway_telemetry import event, result
from tests.integration.test_gateway_authentication import frames
from tests.integration.test_gateway_backpressure import entered

pytestmark = pytest.mark.gateway_transport


def test_shutdown_drains_admitted_transaction_before_engine_disposal(gateway_host):
    host = gateway_host
    socket = host.connect()
    frames(socket)
    payload = event("shutdown-admitted")
    host.command("fault", target="transaction", mode="block")
    socket.send(json.dumps(payload))
    entered(host, "transaction")
    try:
        host.command("stop")
        time.sleep(0.3)
        assert host.process.poll() is None
    finally:
        host.command("fault", target="transaction", mode="clear")
    host.stop()
    socket.close()
    host.start()
    with host.connect() as current:
        frames(current)
        current.send(json.dumps(dict(payload, is_replay=True)))
        assert result(current)["disposition"] == "DUPLICATE"


@pytest.mark.parametrize("committed", [False, True])
def test_forced_kill_recovers_atomic_event_and_dedup(gateway_host, committed):
    host = gateway_host
    socket = host.connect()
    frames(socket)
    payload = event("forced-kill")
    if not committed:
        host.command("fault", target="transaction", mode="block")
    socket.send(json.dumps(payload))
    if committed:
        first = result(socket)
        assert first["disposition"] == "ACCEPTED"
    else:
        entered(host, "transaction")
    host.process.kill()
    host.process.wait(10)
    host.stop()
    socket.close()
    host.start()
    assert host.command("snapshot")["connection"] == ["UNKNOWN", None]
    with host.connect() as current:
        frames(current)
        current.send(json.dumps(dict(payload, is_replay=True)))
        recovered = result(current)
        assert recovered["disposition"] == ("DUPLICATE" if committed else "ACCEPTED")
        if committed:
            assert recovered["event"] == first["event"]
