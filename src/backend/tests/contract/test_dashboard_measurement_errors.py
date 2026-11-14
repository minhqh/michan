import json

import pytest
from sqlalchemy import select

from michan_backend.dashboard.models import TelemetryDiagnostic
from tests.auth_support import bearer, login
from tests.dashboard_support import dashboard_state, event, manifest, service


@pytest.mark.parametrize(
    "humidity,summary",
    [
        ("50", "PARTIAL"),
        ("50.12345678901234567890123456789", "PARTIAL"),
        ("null", "ALL_INVALID"),
    ],
)
def test_raw_unrepresentable_number_retains_sibling_and_exact_identity(
    dashboard,
    fake_clock,
    db_engine,
    auth_client,
    humidity,
    summary,
):
    from decimal import Decimal

    dashboard.ingest(event(fake_clock, "valid"))
    fake_clock.advance(wall_seconds=1)
    base = json.dumps(event(fake_clock, "overflow", measurements={}))
    raw = base.replace(
        '"measurements": {}',
        '"measurements": {"temperature": 1e99999999999999999999, "humidity": '
        + humidity
        + "}",
    )
    result = dashboard.ingest(raw)
    assert result["disposition"] == "ACCEPTED"
    assert result["event"]["quality_summary"] == summary
    assert {"path": "measurements.temperature", "reason": "OUT_OF_RANGE"} in result[
        "issues"
    ]
    before = dashboard_state(db_engine)
    for equivalent in (
        raw.replace('"is_replay": false', '"is_replay": true'),
        raw.replace("1e99999999999999999999", "10e99999999999999999998"),
    ):
        assert dashboard.ingest(equivalent)["disposition"] == "DUPLICATE"
        assert dashboard_state(db_engine) == before
    conflict = dashboard.ingest(
        raw.replace("1e99999999999999999999", "2e99999999999999999999")
    )
    assert conflict["disposition"] == "EVENT_ID_CONFLICT"
    assert conflict["issues"] == [
        {"path": "measurements.temperature", "reason": "CONTENT_DIFFERS"}
    ]
    headers = bearer(login(auth_client)["access_token"])
    response = auth_client.get("/api/v1/sensors/latest", headers=headers)
    assert response.status_code == 200
    values = json.loads(response.content, parse_float=Decimal)["items"][0]["quantities"]
    assert values["temperature"]["value"] == 25
    assert values["temperature"]["source"]["event_id"] == "valid"
    assert values["temperature"]["error"]["source"]["event_id"] == "overflow"
    assert values["humidity"]["value"] == (
        Decimal(humidity) if humidity != "null" else 50
    )
    fake_clock.advance(wall_seconds=1)
    response = auth_client.get("/api/v1/sensor-logs", headers=headers)
    assert response.status_code == 200
    row = next(
        row
        for row in json.loads(response.content, parse_float=Decimal)["items"]
        if row["event_id"] == "overflow"
    )
    assert row["quality_summary"] == summary
    assert row["quantities"]["temperature"]["value"] is None
    assert row["quantities"]["temperature"]["reason"] == "OUT_OF_RANGE"
    assert row["quantities"]["humidity"]["value"] == (
        Decimal(humidity) if humidity != "null" else None
    )
    with db_engine.connect() as connection:
        diagnostic = (
            connection.execute(
                select(TelemetryDiagnostic.__table__).where(
                    TelemetryDiagnostic.kind == "QUALITY_ERROR"
                )
            )
            .mappings()
            .one()
        )
    assert diagnostic["event_id"] == "overflow"
    assert json.loads(diagnostic["issues_json"]) == result["issues"]


@pytest.mark.parametrize("humidity,summary", [(55, "PARTIAL"), (None, "ALL_INVALID")])
def test_dht_error_sentinel_inside_manifest_preserves_valid_sources(
    accounts,
    db_sessions,
    database_settings,
    fake_clock,
    db_engine,
    auth_client,
    humidity,
    summary,
):
    catalog = manifest()
    for quantity in catalog["sensors"][0]["quantities"]:
        if quantity["quantity"] == "temperature":
            quantity["minimum"] = -1000
    dashboard = service(db_sessions, fake_clock, database_settings)
    assert dashboard.provision(catalog) == "CREATED"
    assert dashboard.ingest(event(fake_clock, "valid"))["disposition"] == "ACCEPTED"
    fake_clock.advance(wall_seconds=1)
    payload = event(
        fake_clock,
        "sensor-error",
        measurements={
            "temperature": -999,
            "humidity": humidity,
        },
    )
    result = dashboard.ingest(payload)
    assert result["event"]["quality_summary"] == summary
    assert {"path": "measurements.temperature", "reason": "OUT_OF_RANGE"} in result[
        "issues"
    ]
    before = dashboard_state(db_engine)
    assert dashboard.ingest(dict(payload, is_replay=True))["disposition"] == "DUPLICATE"
    assert dashboard_state(db_engine) == before
    assert (
        dashboard.ingest(
            dict(payload, measurements={"temperature": -998, "humidity": humidity})
        )["disposition"]
        == "EVENT_ID_CONFLICT"
    )
    headers = bearer(login(auth_client)["access_token"])
    latest = auth_client.get("/api/v1/sensors/latest", headers=headers)
    assert latest.status_code == 200
    values = latest.json()["items"][0]["quantities"]
    assert values["temperature"]["value"] == 25
    assert values["temperature"]["source"]["event_id"] == "valid"
    assert values["temperature"]["error"]["source"]["event_id"] == "sensor-error"
    assert values["temperature"]["error"]["reason"] == "OUT_OF_RANGE"
    assert values["humidity"]["value"] == (55 if humidity is not None else 50)
    fake_clock.advance(wall_seconds=1)
    history = auth_client.get("/api/v1/sensor-logs", headers=headers)
    assert history.status_code == 200
    row = next(r for r in history.json()["items"] if r["event_id"] == "sensor-error")
    assert row["quantities"]["temperature"] == {
        "value": None,
        "unit": "Cel",
        "quality": "INVALID",
        "reason": "OUT_OF_RANGE",
    }
    assert row["quantities"]["humidity"]["value"] == humidity
    with db_engine.connect() as connection:
        diagnostic = (
            connection.execute(
                select(TelemetryDiagnostic.__table__).where(
                    TelemetryDiagnostic.kind == "QUALITY_ERROR"
                )
            )
            .mappings()
            .one()
        )
    assert diagnostic["event_id"] == "sensor-error"
    assert json.loads(diagnostic["issues_json"]) == result["issues"]
