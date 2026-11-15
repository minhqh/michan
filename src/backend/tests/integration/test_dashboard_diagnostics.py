import json
from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from michan_backend.dashboard import models
from michan_backend.dashboard.repository import inspect_diagnostics
from tests.dashboard_support import dashboard_state, event


def test_safe_paths_and_durable_inspection(dashboard, db_sessions, fake_clock):
    payload = event(
        fake_clock, measurements={"humidity": {"secret-nested": "not-for-logs"}}
    )
    assert dashboard.ingest(payload)["disposition"] == "ACCEPTED"
    assert (
        dashboard.ingest(
            dict(payload, measurements={"humidity": {"secret-nested": "changed"}})
        )["disposition"]
        == "EVENT_ID_CONFLICT"
    )
    with db_sessions() as s:
        rows = inspect_diagnostics(s, event_id=payload["event_id"])
    assert {r["kind"] for r in rows} == {"QUALITY_ERROR", "EVENT_ID_CONFLICT"}
    assert "secret-nested" not in repr(rows) and "not-for-logs" not in repr(rows)
    conflict = next(r for r in rows if r["kind"] == "EVENT_ID_CONFLICT")
    assert json.loads(conflict["issues_json"]) == [
        {"path": "measurements.humidity", "reason": "CONTENT_DIFFERS"}
    ]


def test_diagnostic_storage_failure_is_not_success(
    dashboard, fake_clock, db_engine, database_fault, caplog
):
    before = dashboard_state(db_engine)
    with database_fault(
        lambda sql: sql.startswith("INSERT INTO telemetry_diagnostics"),
        lambda: OperationalError("private-sql", {}, Exception("private-payload")),
    ):
        result = dashboard.ingest(event(fake_clock, measurements={}))
    assert result["disposition"] == "STORAGE_UNAVAILABLE"
    assert dashboard_state(db_engine) == before
    assert result["attempt_id"] in caplog.text
    assert "private-sql" not in caplog.text and "private-payload" not in caplog.text


@pytest.mark.parametrize(
    "event_id,gateway,sensor,kind,path",
    [
        ("evt-unknown", "test-gateway", "dht-absent", "UNKNOWN_ID", "sensor_id"),
        ("evt-owner", "gateway-other", "dht-01", "RELATION_MISMATCH", "gateway_id"),
    ],
)
def test_rejected_sensor_or_gateway_records_only_a_diagnostic(
    dashboard, fake_clock, db_engine, db_sessions, event_id, gateway, sensor, kind, path
):
    fake_clock.wall = datetime(2026, 11, 11, 3, tzinfo=UTC)
    dashboard.ingest(event(fake_clock, "valid-baseline"))
    before = dashboard_state(db_engine)
    result = dashboard.ingest(
        event(fake_clock, event_id, gateway_id=gateway, sensor_id=sensor)
    )
    assert result["disposition"] == kind
    after = dashboard_state(db_engine)
    for table in models.TABLES:
        if table is not models.TelemetryDiagnostic.__table__:
            assert before[table.name] == after[table.name]
    with db_sessions() as s:
        records = inspect_diagnostics(s, gateway_id=gateway, event_id=event_id)
        assert (
            s.execute(
                select(models.SensorEvent.__table__).where(
                    models.SensorEvent.__table__.c.gateway_id == gateway, models.SensorEvent.__table__.c.event_id == event_id
                )
            ).first()
            is None
        )
    assert len(records) == 1
    row = records[0]
    assert (
        row["attempt_id"] == result["attempt_id"]
        and row["received_at"] == fake_clock.utcnow()
    )
    assert (row["gateway_id"], row["sensor_id"], row["event_id"], row["kind"]) == (
        gateway,
        sensor,
        event_id,
        kind,
    )
    assert json.loads(row["issues_json"])[0]["path"] == path
