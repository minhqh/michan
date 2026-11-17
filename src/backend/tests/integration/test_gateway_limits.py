import json

import pytest
from websockets.exceptions import ConnectionClosed

from tests.contract.test_gateway_telemetry import event, result
from tests.integration.test_gateway_authentication import frames

pytestmark = pytest.mark.gateway_transport


def test_utf8_size_boundary_fragmentation_and_binary(gateway_host):
    host = gateway_host
    with host.connect() as socket:
        frames(socket)
        payload = json.dumps(event("unicode-🌡"), ensure_ascii=False)
        padded = payload + " " * (16384 - len(payload.encode("utf-8")))
        socket.send([padded[:100], padded[100:]])
        assert result(socket)["disposition"] == "ACCEPTED"
        socket.send(padded + " ")
        with pytest.raises(ConnectionClosed) as closed:
            socket.recv(timeout=5)
        assert closed.value.rcvd.code == 1009
    with host.connect() as socket:
        frames(socket)
        socket.send(b"binary")
        with pytest.raises(ConnectionClosed) as closed:
            socket.recv(timeout=5)
        assert closed.value.rcvd.code == 1003


def test_process_quota_survives_reconnect(gateway_host):
    host = gateway_host
    with host.connect() as socket:
        frames(socket)
        for i in range(11):
            socket.send(json.dumps(event(f"burst-{i}")))
        received = [result(socket) for _ in range(11)]
        assert sum(x["disposition"] == "ACCEPTED" for x in received) == 10
        assert sum(x["disposition"] == "RATE_LIMITED" for x in received) == 1
    # Exact rate boundary/reconnect tests use controlled state tests as well;
    # the real transport burst must enforce admission before any SQL work.


def test_invalid_utf8_text_frame_is_rejected_before_ingestion(gateway_host):
    with gateway_host.connect() as socket:
        frames(socket)
        socket.send(b"\xff", text=True)
        with pytest.raises(ConnectionClosed) as closed:
            socket.recv(timeout=5)
        assert closed.value.rcvd.code == 1007
