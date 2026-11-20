import json
import time

import pytest
from websockets.exceptions import ConnectionClosed

from tests.contract.test_gateway_handshake import validate
from tests.integration.test_gateway_authentication import frames

pytestmark = pytest.mark.gateway_transport


def test_challenge_one_use_and_wrong_fields_do_not_renew(gateway_host):
    host = gateway_host
    with host.connect() as socket:
        frames(socket)
        host.command("advance", monotonic=20)
        request = json.loads(socket.recv(timeout=5))
        validate(request, "heartbeatRequest")
        response = dict(request, type="heartbeat.response")
        socket.send(json.dumps(response))
        time.sleep(0.1)
        socket.send(json.dumps(response))
        error = json.loads(socket.recv(timeout=5))
        while error["type"] == "settings.snapshot":
            validate(error, "settingsSnapshot")
            error = json.loads(socket.recv(timeout=5))
        assert error["code"] == "HEARTBEAT_INVALID"
        host.command("advance", monotonic=60)
        with pytest.raises(ConnectionClosed) as closed:
            while True:
                socket.recv(timeout=5)
        assert closed.value.rcvd.code == 4000
        assert host.command("snapshot")["connection"][0] == "OFFLINE"
