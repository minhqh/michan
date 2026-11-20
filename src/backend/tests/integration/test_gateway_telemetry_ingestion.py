import json

import pytest

from tests.contract.test_gateway_telemetry import event, result
from tests.integration.test_gateway_authentication import frames

pytestmark = pytest.mark.gateway_transport


@pytest.mark.parametrize("changes,code", [({"sensor_id": "absent"}, "UNKNOWN_ID"),
    ({"extra": True}, "INVALID_ENVELOPE"), ({"measured_at": "invalid"}, "INVALID_TIMESTAMP"),
    ({"measurements": {"unknown": 5}}, "INVALID_ENVELOPE")])
def test_transport_rejections_match_002(gateway_host, changes, code):
    with gateway_host.connect() as socket:
        frames(socket)
        payload = event(**changes)
        socket.send(json.dumps(payload))
        value = result(socket)
        assert value["disposition"] == code
        assert value["event_id"] == payload["event_id"] and value["issues"]
        socket.send(json.dumps(event()))
        assert result(socket)["disposition"] == "ACCEPTED"


def test_replay_does_not_change_current_and_http_history(gateway_host):
    host = gateway_host
    with host.connect() as socket:
        frames(socket)
        socket.send(json.dumps(event("live")))
        assert result(socket)["disposition"] == "ACCEPTED"
        socket.send(json.dumps(event("replay", is_replay=True, measurements={"temperature": 30})))
        assert result(socket)["disposition"] == "ACCEPTED"
    headers = host.login()
    latest = host.http.get("/api/v1/sensors/latest", headers=headers).json()
    dht = next(x for x in latest["items"] if x["sensor_id"] == "dht-01")
    assert dht["quantities"]["temperature"]["source"]["event_id"] == "live"
    history = host.http.get("/api/v1/sensor-logs", headers=headers).json()
    assert {x["event_id"] for x in history["items"]} == {"live", "replay"}


@pytest.mark.parametrize("value,quality,reason", [(None, "INVALID", "NULL_VALUE"),
    (True, "INVALID", "WRONG_TYPE"), ("25", "INVALID", "WRONG_TYPE"),
    ({"nested": [25]}, "INVALID", "WRONG_TYPE"), (-999, "INVALID", "OUT_OF_RANGE"),
    (25, "VALID", None)])
def test_quantity_corpus_preserves_valid_sibling_and_exact_duplicate(gateway_host, value, quality, reason):
    host = gateway_host
    with host.connect() as socket:
        frames(socket)
        payload = event("Tiếng Việt-温度-🌡", measurements={"temperature": value, "humidity": 50, "light": 123})
        socket.send(json.dumps(payload, ensure_ascii=False))
        accepted = result(socket)
        assert accepted["disposition"] == "ACCEPTED"
        socket.send(json.dumps(dict(payload, is_replay=True), ensure_ascii=False))
        assert result(socket)["event"] == accepted["event"]
    headers = host.login()
    row = host.http.get("/api/v1/sensor-logs", headers=headers).json()["items"][0]
    assert row["quantities"]["temperature"]["quality"] == quality
    assert row["quantities"]["temperature"]["reason"] == reason
    assert row["quantities"]["humidity"]["value"] == 50
    assert row["quantities"]["light"]["quality"] == "NOT_APPLICABLE"


@pytest.mark.parametrize("token", ["1e999999999999999999999", "-1e999999999999999999999", "1e-999999999999999999999"])
def test_extreme_number_token_matches_002_without_float_roundtrip(gateway_host, token):
    host = gateway_host
    with host.connect() as socket:
        frames(socket)
        raw = json.dumps(event()).replace('"temperature": 25', '"temperature": ' + token)
        socket.send(raw)
        accepted = result(socket)
        assert accepted["event"]["quality_summary"] == "PARTIAL"
        assert accepted["issues"][0]["reason"] == "OUT_OF_RANGE"
        socket.send(raw)
        assert result(socket)["event"] == accepted["event"]
