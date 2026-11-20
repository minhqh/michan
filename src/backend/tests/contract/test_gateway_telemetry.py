import json
from datetime import UTC, datetime

import pytest

from tests.contract.test_gateway_handshake import validate
from tests.integration.test_gateway_authentication import frames

pytestmark = pytest.mark.gateway_transport


def event(event_id="event-1", **changes):
    return {"type": "telemetry.event", "schema_version": 1, "gateway_id": "test-gateway",
            "event_id": event_id, "sensor_id": "dht-01", "measured_at": datetime.now(UTC).isoformat(),
            "is_replay": False, "measurements": {"temperature": 25, "humidity": 50}, **changes}


def result(socket):
    while True:
        value = json.loads(socket.recv(timeout=10))
        if value["type"] == "heartbeat.request":
            socket.send(json.dumps(dict(value, type="heartbeat.response")))
        elif value["type"] == "telemetry.result":
            validate(value, "telemetryResult")
            return value


@pytest.mark.parametrize("measurements,summary", [({"temperature": 25, "humidity": 50}, "VALID"),
                                                 ({"temperature": 25}, "PARTIAL"), ({}, "ALL_INVALID"),
                                                 ({"temperature": -999, "humidity": None}, "ALL_INVALID")])
def test_exact_ingestion_and_correlated_duplicate(gateway_host, measurements, summary):
    with gateway_host.connect() as socket:
        frames(socket)
        payload = event(measurements=measurements)
        socket.send(json.dumps(payload))
        accepted = result(socket)
        assert accepted["disposition"] == "ACCEPTED"
        assert accepted["event"]["quality_summary"] == summary
        socket.send(json.dumps(dict(payload, is_replay=True)))
        duplicate = result(socket)
        assert duplicate["disposition"] == "DUPLICATE" and duplicate["event"] == accepted["event"]
        socket.send(json.dumps(dict(payload, measurements={"temperature": 26})))
        assert result(socket)["disposition"] == "EVENT_ID_CONFLICT"


@pytest.mark.parametrize("token", ["1.0", "1e0", "true", '"1"'])
def test_raw_version_is_integer_token(gateway_host, token):
    with gateway_host.connect() as socket:
        frames(socket)
        payload = json.dumps(event()).replace('"schema_version": 1', '"schema_version": ' + token)
        socket.send(payload)
        assert json.loads(socket.recv(timeout=5))["code"] == "UNSUPPORTED_VERSION"


def test_exact_decimal_and_duplicate_key(gateway_host):
    with gateway_host.connect() as socket:
        frames(socket)
        payload = json.dumps(event()).replace('"temperature": 25', '"temperature": 25.0000000000000000000001')
        socket.send(payload)
        assert result(socket)["disposition"] == "ACCEPTED"
        socket.send(payload.replace("25.0000000000000000000001", "25.0000000000000000000002"))
        assert result(socket)["disposition"] == "EVENT_ID_CONFLICT"
        socket.send('{"type":"telemetry.event","type":"telemetry.event"}')
        assert json.loads(socket.recv(timeout=5))["code"] == "INVALID_JSON"


@pytest.mark.parametrize("kind", [{}, [], None, 3, True])
def test_non_string_direction_is_safe_protocol_rejection(gateway_host, kind):
    with gateway_host.connect() as socket:
        frames(socket)
        socket.send(json.dumps(event(type=kind)))
        error = json.loads(socket.recv(timeout=3))
        assert error["type"] == "protocol.error" and error["code"] == "UNSUPPORTED_TYPE"
