import json
from datetime import timedelta

import pytest
from sqlalchemy import select

from michan_backend.common.db import MutationGuard
from michan_backend.dashboard import models
from tests.dashboard_support import dashboard_state, event


@pytest.mark.parametrize(
    "measurements,summary",
    [
        ({"temperature": 25, "humidity": 50}, "VALID"),
        ({"temperature": 25}, "PARTIAL"),
        ({}, "ALL_INVALID"),
        ({"humidity": None}, "ALL_INVALID"),
    ],
)
def test_accept_duplicate_conflict_and_metadata(
    dashboard, fake_clock, db_engine, measurements, summary
):
    payload = event(fake_clock, measurements=measurements)
    result = dashboard.ingest(payload)
    assert (
        result["disposition"] == "ACCEPTED"
        and result["event"]["quality_summary"] == summary
    )
    before = dashboard_state(db_engine)
    with db_engine.connect() as c:
        revision = c.scalar(select(MutationGuard.revision))
    fake_clock.advance(wall_seconds=1)
    duplicate = dashboard.ingest(dict(payload, is_replay=True))
    assert (
        duplicate["disposition"] == "DUPLICATE"
        and duplicate["event"] == result["event"]
    )
    assert dashboard_state(db_engine) == before
    with db_engine.connect() as c:
        assert c.scalar(select(MutationGuard.revision)) == revision
    conflict = dashboard.ingest(
        dict(payload, measurements={"temperature": 26, "humidity": 51})
    )
    assert conflict["disposition"] == "EVENT_ID_CONFLICT"
    after = dashboard_state(db_engine)
    for name in before:
        if name != models.TelemetryDiagnostic.__table__.name:
            assert before[name] == after[name]
    assert len(after[models.TelemetryDiagnostic.__table__.name]) == len(before[models.TelemetryDiagnostic.__table__.name]) + 1


@pytest.mark.parametrize(
    "changes,code,path",
    [
        ({"sensor_id": "dht-absent"}, "UNKNOWN_ID", "sensor_id"),
        (
            {"sensor_id": "dht-absent", "gateway_id": "gateway-other"},
            "UNKNOWN_ID",
            "sensor_id",
        ),
        ({"gateway_id": "gateway-other"}, "RELATION_MISMATCH", "gateway_id"),
        ({"extra": 1}, "INVALID_ENVELOPE", "body"),
        ({"measurements": None}, "INVALID_ENVELOPE", "measurements"),
        ({"measurements": {"typo": 1}}, "INVALID_ENVELOPE", "measurements"),
        ({"measured_at": "2026-11-10T00:00:00"}, "INVALID_TIMESTAMP", "measured_at"),
    ],
)
def test_rejection_no_key_safe_diagnostic(
    dashboard, fake_clock, db_engine, changes, code, path
):
    dashboard.ingest(event(fake_clock, "baseline"))
    before = dashboard_state(db_engine)
    payload = event(fake_clock, "rejected", **changes)
    result = dashboard.ingest(payload)
    assert result["disposition"] == code
    after = dashboard_state(db_engine)
    for name in before:
        if name != models.TelemetryDiagnostic.__table__.name:
            assert before[name] == after[name]
    with db_engine.connect() as c:
        row = (
            c.execute(
                select(models.TelemetryDiagnostic.__table__).where(
                    models.TelemetryDiagnostic.__table__.c.attempt_id == result["attempt_id"]
                )
            )
            .mappings()
            .one()
        )
        assert row["kind"] == code
        assert json.loads(row["issues_json"])[0]["path"] == path
        assert (
            row["gateway_id"] == payload["gateway_id"]
            and row["sensor_id"] == payload["sensor_id"]
        )
        assert (
            row["event_id"] == "rejected" and row["received_at"] == fake_clock.utcnow()
        )
    assert dashboard.ingest(event(fake_clock, "rejected"))["disposition"] == "ACCEPTED"


@pytest.mark.parametrize(
    "microseconds,expected",
    [
        (2000000, "ACCEPTED"),
        (2000001, "INVALID_TIMESTAMP"),
        (-30000000, "ACCEPTED"),
        (-30000001, "ACCEPTED"),
    ],
)
def test_ingest_time_boundary(dashboard, fake_clock, microseconds, expected):
    result = dashboard.ingest(
        event(
            fake_clock,
            measured_at=(
                fake_clock.utcnow() + timedelta(microseconds=microseconds)
            ).isoformat(),
        )
    )
    assert result["disposition"] == expected


def test_raw_json_duplicate_key_rejected(dashboard):
    assert (
        dashboard.ingest('{"schema_version":1,"schema_version":1}')["disposition"]
        == "INVALID_ENVELOPE"
    )


@pytest.mark.parametrize(
    "field",
    [
        "event_id",
        "gateway_id",
        "sensor_id",
        "measured_at",
        "measurements",
        "is_replay",
        "schema_version",
    ],
)
def test_required_field_reserves_no_identity(dashboard, fake_clock, field):
    payload = event(fake_clock)
    del payload[field]
    assert dashboard.ingest(payload)["disposition"] == "INVALID_ENVELOPE"
    assert dashboard.ingest(event(fake_clock))["disposition"] == "ACCEPTED"


def test_raw_nonfinite_typed_nonfinite_and_not_applicable(dashboard, fake_clock):
    payload = event(fake_clock, measurements={"temperature": float("nan"), "light": 5})
    assert dashboard.ingest(json.dumps(payload))["disposition"] == "INVALID_ENVELOPE"
    assert (
        dashboard.ingest(dict(payload, is_replay=1))["disposition"]
        == "INVALID_ENVELOPE"
    )
    result = dashboard.ingest(payload)
    assert result["event"]["quality_summary"] == "ALL_INVALID"
    assert {issue["reason"] for issue in result["issues"]} == {"NON_FINITE", "MISSING"}
    assert dashboard.ingest(payload)["disposition"] == "DUPLICATE"
    changed = dict(payload, measurements={**payload["measurements"], "light": 6})
    result = dashboard.ingest(changed)
    assert result["disposition"] == "EVENT_ID_CONFLICT"
    assert [issue["path"] for issue in result["issues"]] == ["measurements.light"]
    assert (
        dashboard.ingest(dict(changed, event_id="new-id"))["disposition"] == "ACCEPTED"
    )
