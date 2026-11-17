import json
from datetime import UTC, datetime, timedelta, timezone

import pytest

from tests.contract.test_gateway_telemetry import event, result
from tests.integration.test_gateway_authentication import frames

pytestmark = pytest.mark.gateway_transport


def test_wire_future_microsecond_timezone_and_reconnect_rate_boundary(gateway_host):
    host = gateway_host
    now = datetime.now(UTC)
    host.command("freeze", utc=now.isoformat())
    with host.connect() as socket:
        frames(socket)
        accepted = event("exact-future", measured_at=(now + timedelta(seconds=2)).isoformat())
        socket.send(json.dumps(accepted))
        first = result(socket)
        assert first["disposition"] == "ACCEPTED"
        too_far = event("beyond-future", measured_at=(now + timedelta(seconds=2, microseconds=1)).isoformat())
        socket.send(json.dumps(too_far))
        assert result(socket)["disposition"] == "INVALID_TIMESTAMP"
        socket.send(json.dumps(dict(accepted, measured_at=(now + timedelta(seconds=2)).astimezone(
            timezone(timedelta(hours=7))).isoformat())))
        duplicate = result(socket)
        assert duplicate["disposition"] == "DUPLICATE" and duplicate["event"] == first["event"]
        for index in range(7):
            socket.send(json.dumps(event(f"rate-{index}", measured_at=now.isoformat())))
            assert result(socket)["disposition"] == "ACCEPTED"
    with host.connect() as socket:
        frames(socket)
        socket.send(json.dumps(event("eleventh", measured_at=now.isoformat())))
        assert result(socket)["disposition"] == "RATE_LIMITED"
        host.command("advance", monotonic=0.999999)
        socket.send(json.dumps(event("still-limited", measured_at=now.isoformat())))
        assert result(socket)["disposition"] == "RATE_LIMITED"
        host.command("advance", monotonic=0.000001)
        socket.send(json.dumps(event("boundary-admitted", measured_at=now.isoformat())))
        assert result(socket)["disposition"] == "ACCEPTED"
