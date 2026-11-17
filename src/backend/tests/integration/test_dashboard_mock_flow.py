import pytest

from tests.fakes.dashboard import feed


def test_draft_mock_flow(dashboard, fake_clock):
    dashboard.record_connection("test-gateway", "ONLINE", fake_clock.utcnow())
    assert (
        feed(dashboard, fake_clock, measurements={"temperature": 25})["disposition"]
        == "ACCEPTED"
    )
    latest = dashboard.trusted_latest()
    dht = next(v for v in latest["items"] if v["sensor_id"] == "dht-01")["quantities"]
    assert dht["temperature"]["value"] == 25
    assert dht["humidity"]["source"] is None and dht["humidity"]["quality"] == "MISSING"
    assert dashboard.trusted_gateways()["items"][0]["connection"]["status"] == "ONLINE"
    assert all(
        v["confirmed_state"] == "UNKNOWN" for v in dashboard.trusted_devices()["items"]
    )


def test_latest_http_mock_flow(auth_client, auth_app, dashboard, fake_clock):
    from tests.auth_support import bearer, login
    from tests.contract.test_auth_api import validate_response

    service = auth_app.state.dashboard
    headers = bearer(login(auth_client)["access_token"])

    def snapshot():
        response = auth_client.get(
            "/api/v1/sensors/latest",
            params={"gateway_id": "test-gateway", "sensor_id": "dht-01"},
            headers=headers,
        )
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        validate_response(response, "LatestSensorsResponse")
        return response.json()["items"][0]["quantities"]

    assert snapshot()["humidity"]["freshness"] == "NO_DATA"
    assert feed(service, fake_clock, event_id="first")["disposition"] == "ACCEPTED"
    fake_clock.advance(wall_seconds=10)
    assert (
        feed(service, fake_clock, event_id="partial", measurements={"temperature": 26})[
            "disposition"
        ]
        == "ACCEPTED"
    )
    service.record_connection("test-gateway", "OFFLINE", fake_clock.utcnow())
    mixed = snapshot()
    assert mixed["temperature"]["source"]["event_id"] == "partial"
    old = mixed["humidity"]
    assert old["value"] == 50 and old["source"]["event_id"] == "first"
    assert old["quality"] == "MISSING" and old["freshness"] == "FRESH"
    assert old["error"]["source"]["event_id"] == "partial"

    fake_clock.advance(wall_seconds=20)
    assert snapshot()["humidity"]["freshness"] == "FRESH"
    fake_clock.advance(wall_seconds=0.000001)
    assert snapshot()["humidity"]["freshness"] == "STALE"
    settings = auth_client.get("/api/v1/system-settings", headers=headers).json()
    patch = auth_client.patch(
        "/api/v1/system-settings",
        headers=headers,
        json={
            "expected_version": settings["settings_version"],
            "max_sensor_age_seconds": 60,
        },
    )
    assert patch.status_code == 200
    assert snapshot()["humidity"]["freshness"] == "FRESH"
    assert (
        feed(service, fake_clock, event_id="bad", sensor_id="absent")["disposition"]
        != "ACCEPTED"
    )
    assert (
        feed(service, fake_clock, event_id="replay", is_replay=True)["disposition"]
        == "ACCEPTED"
    )
    assert snapshot()["humidity"] == old
    assert (
        feed(service, fake_clock, event_id="invalid", measurements={})["disposition"]
        == "ACCEPTED"
    )
    assert snapshot()["humidity"]["error"]["source"]["event_id"] == "invalid"
    fake_clock.advance(wall_seconds=1)
    assert (
        feed(service, fake_clock, event_id="recovery", measurements={"humidity": 61})[
            "disposition"
        ]
        == "ACCEPTED"
    )
    recovered = snapshot()
    assert (
        recovered["humidity"]["quality"] == "VALID"
        and recovered["humidity"]["error"] is None
    )
    assert (
        recovered["temperature"]["value"] == 26
        and recovered["temperature"]["error"] is not None
    )


@pytest.mark.parametrize("scenario", ["history", "latest"])
def test_product_response_fixtures(auth_client, dashboard, fake_clock, scenario):
    """Replay the packaged history examples and the retained-value snapshot."""
    import json
    from datetime import datetime

    from tests.auth_support import bearer, login
    from tests.contract.test_auth_api import validate_response
    from tests.dashboard_support import CONTRACTS

    # Map the product Gateway to this isolated database's configured identity.
    examples = json.loads((CONTRACTS / "examples/dashboard-responses.json").read_text(
        encoding="utf-8").replace('"gateway-01"', '"test-gateway"'))
    latest = examples["schema_examples"]["LatestSensorsResponse"]
    history = examples["schema_examples"]["SensorLogsResponse"]
    partial, invalid = examples["telemetry_inputs"]

    def get(path, schema, **params):
        response = auth_client.get("/api/v1/" + path, params=params, headers=headers)
        assert response.status_code == 200
        validate_response(response, schema)
        return response.json()

    def ingest(packet, received_at):
        fake_clock.wall = datetime.fromisoformat(received_at)
        assert dashboard.ingest(packet)["disposition"] == "ACCEPTED"

    if scenario == "latest":
        old = latest["items"][0]["quantities"]["humidity"]
        ingest(dict(partial, event_id=old["source"]["event_id"], measured_at=old["source"]["measured_at"],
                    measurements={"humidity": old["value"]}), old["source"]["received_at"])
    received = history["items"][0]["received_at"]
    ingest(partial, received)
    fake_clock.wall = datetime.fromisoformat(latest["evaluated_at"])
    headers = bearer(login(auth_client)["access_token"])
    if scenario == "latest":
        assert get("sensors/latest", "LatestSensorsResponse", sensor_id="dht-01") == latest
        return
    assert get("sensor-logs", "SensorLogsResponse") == history
    assert get("sensor-logs", "SensorLogsResponse", sensor_id="absent") == examples["history_empty"]

    ingest(invalid, examples["history_all_invalid"]["received_at"])
    fake_clock.wall = datetime.fromisoformat(latest["evaluated_at"])
    rows = get("sensor-logs", "SensorLogsResponse")["items"]
    assert next(row for row in rows if row["event_id"] == invalid["event_id"]) == examples["history_all_invalid"]
