import sqlite3

import pytest
from sqlalchemy import event as sa_event
from sqlalchemy.exc import IntegrityError, OperationalError

from tests.auth_support import business_snapshot
from tests.dashboard_support import dashboard_state, event


@pytest.mark.parametrize(
    "measurements", [{"temperature": 25, "humidity": 50}, {"temperature": 25}, {}]
)
@pytest.mark.parametrize(
    "stage",
    [
        "sensor_events",
        "sensor_event_quantities",
        "sensor_quantity_current",
        "telemetry_diagnostics",
        "commit",
    ],
)
def test_fault_rolls_back_everything(
    dashboard, fake_clock, db_engine, measurements, stage
):
    if stage == "telemetry_diagnostics" and len(measurements) == 2:
        pytest.skip("Fully valid event intentionally has no quality diagnostic")
    before = (business_snapshot(db_engine), dashboard_state(db_engine))

    def after(conn, cursor, sql, parameters, context, many):
        if sql.startswith(("INSERT INTO " + stage, "UPDATE " + stage)):
            raise RuntimeError("injected stage failure")

    def commit(conn):
        raise RuntimeError("injected commit failure")

    listener, fn = (
        ("commit", commit) if stage == "commit" else ("after_cursor_execute", after)
    )
    sa_event.listen(db_engine, listener, fn)
    try:
        with pytest.raises(RuntimeError):
            dashboard.ingest(event(fake_clock, measurements=measurements))
    finally:
        sa_event.remove(db_engine, listener, fn)
    assert (business_snapshot(db_engine), dashboard_state(db_engine)) == before
    assert (
        dashboard.ingest(event(fake_clock, measurements=measurements))["disposition"]
        == "ACCEPTED"
    )


def test_retry_attempt_time_stable_and_exhaustion(dashboard, fake_clock, db_engine):
    attempts = []

    def transient(conn, cursor, sql, parameters, context, many):
        if sql.startswith("INSERT INTO telemetry_diagnostics"):
            attempts.append(parameters)
            if len(attempts) == 1:
                error = lock_error(db_engine)
                fake_clock.advance(wall_seconds=1)
                raise OperationalError("test", {}, error)

    sa_event.listen(db_engine, "before_cursor_execute", transient)
    try:
        result = dashboard.ingest(event(fake_clock, measurements={}))
    finally:
        sa_event.remove(db_engine, "before_cursor_execute", transient)
    assert (
        result["disposition"] == "ACCEPTED"
        and len(attempts) == 2
        and attempts[0] == attempts[1]
    )


def lock_error(engine):
    if engine.dialect.name == "postgresql":
        from psycopg.errors import LockNotAvailable

        return LockNotAvailable("test lock")
    error = sqlite3.OperationalError("test lock")
    error.sqlite_errorcode = sqlite3.SQLITE_BUSY
    return error


@pytest.mark.parametrize("changes", [{"measurements": {}}, {"sensor_id": "absent"}])
def test_diagnostic_only_failure_rolls_back(
    dashboard, fake_clock, db_engine, database_fault, changes
):
    assert dashboard.ingest(event(fake_clock))["disposition"] == "ACCEPTED"
    before = business_snapshot(db_engine), dashboard_state(db_engine)
    with database_fault(
        lambda sql: sql.startswith("INSERT INTO telemetry_diagnostics"),
        lambda: OperationalError("test", {}, Exception("diagnostic storage")),
    ):
        assert (
            dashboard.ingest(event(fake_clock, **changes))["disposition"]
            == "STORAGE_UNAVAILABLE"
        )
    assert (business_snapshot(db_engine), dashboard_state(db_engine)) == before


def test_retry_exhaustion_preserves_state(
    dashboard, fake_clock, db_engine, database_fault
):
    before = (business_snapshot(db_engine), dashboard_state(db_engine))
    attempts = []

    def error():
        attempts.append(1)
        return OperationalError("test", {}, lock_error(db_engine))

    with database_fault(lambda sql: sql.startswith("UPDATE mutation_guard"), error):
        assert (
            dashboard.ingest(event(fake_clock))["disposition"] == "STORAGE_UNAVAILABLE"
        )
    assert len(attempts) == 3
    assert (business_snapshot(db_engine), dashboard_state(db_engine)) == before


def test_unexpected_unique_error_not_duplicate(
    dashboard, fake_clock, database_fault, db_engine
):
    before = dashboard_state(db_engine)
    with database_fault(
        lambda sql: sql.startswith("INSERT INTO sensor_events"),
        lambda: IntegrityError("test", {}, Exception("constraint")),
    ):
        assert (
            dashboard.ingest(event(fake_clock))["disposition"] == "STORAGE_UNAVAILABLE"
        )
    assert dashboard_state(db_engine) == before
