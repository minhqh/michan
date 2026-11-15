import json
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from threading import Lock, local
from time import perf_counter_ns

import pytest
from sqlalchemy import event as sa_event
from sqlalchemy import func, select

from michan_backend.dashboard import models
from tests.dashboard_support import dashboard_state, event


@pytest.mark.parametrize("database_settings", [5000], indirect=True)
@pytest.mark.parametrize(
    "left,right",
    [
        ({}, {}),
        ({}, {"temperature": 25}),
        ({}, {"temperature": "bad"}),
        ({"temperature": "bad"}, {"temperature": "different"}),
        ({"temperature": 25}, {"temperature": 25}),
        ({"temperature": 25}, {"temperature": 26}),
        ({"temperature": 25, "humidity": 50}, {"temperature": 25, "humidity": 50}),
        ({"temperature": 25, "humidity": 50}, {"temperature": 26, "humidity": 50}),
    ],
)
def test_same_key_race(
    dashboard, fake_clock, db_engine, barrier_factory, left, right, database_settings
):
    barrier = barrier_factory(2)

    packets = [event(fake_clock, measurements=left), event(fake_clock, measurements=right, is_replay=True)]

    def send(packet):
        barrier.wait()
        return dashboard.ingest(packet)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(send, packets))
    assert sum(r["disposition"] == "ACCEPTED" for r in results) == 1
    assert sorted(r["disposition"] for r in results) == sorted(
        ["ACCEPTED", "DUPLICATE" if left == right else "EVENT_ID_CONFLICT"]
    )
    winner = next(r for r in results if r["disposition"] == "ACCEPTED")
    accepted_packet = packets[results.index(winner)]
    assert winner["event"]["is_replay"] == accepted_packet["is_replay"]
    if left == right:
        assert results[1 - results.index(winner)]["event"] == winner["event"]
    before = dashboard_state(db_engine)
    fake_clock.advance(wall_seconds=1)
    duplicate = dashboard.ingest(dict(accepted_packet, is_replay=True))
    assert dashboard_state(db_engine) == before
    assert (
        duplicate["disposition"] == "DUPLICATE"
        and duplicate["event"] == winner["event"]
    )
    with db_engine.connect() as c:
        stored = c.execute(select(models.SensorEvent.__table__)).mappings().one()
        assert {key: stored[key] for key in winner["event"]} == winner["event"]
        accepted = left if results[0] is winner else right
        for row in c.execute(select(models.SensorEventQuantity.__table__)).mappings():
            value = accepted.get(row["quantity"])
            if type(value) is int:
                assert row["value_text"] == str(value) and row["quality"] == "VALID"
            else:
                assert row["value_text"] is None
        conflicts = (
            c.execute(
                select(models.TelemetryDiagnostic.__table__.c.issues_json).where(
                    models.TelemetryDiagnostic.__table__.c.kind == "EVENT_ID_CONFLICT"
                )
            )
            .scalars()
            .all()
        )
        assert len(conflicts) == (left != right)
        if conflicts:
            assert {issue["path"] for issue in json.loads(conflicts[0])} == {
                "measurements.temperature"
            }


@pytest.mark.parametrize("database_settings", [5000], indirect=True)
def test_settings_and_ingest_serialize_through_same_guard(
    dashboard, fake_clock, db_sessions, db_engine, barrier_factory, database_settings
):
    from datetime import timedelta

    from sqlalchemy import update

    from michan_backend.common.db import MutationGuard, write_transaction
    from michan_backend.system_settings.models import SystemSettings

    barrier = barrier_factory(2)

    def settings_operation():
        barrier.wait()

        def change(session):
            session.execute(update(SystemSettings).values(max_sensor_age_seconds=1))
            return session.scalar(select(MutationGuard.revision))

        return write_transaction(db_sessions, change)

    def telemetry():
        barrier.wait()
        return dashboard.ingest(
            event(
                fake_clock,
                measured_at=(fake_clock.utcnow() - timedelta(seconds=2)).isoformat(),
            )
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        changed = pool.submit(settings_operation)
        ingested = pool.submit(telemetry)
        assert ingested.result()["disposition"] == "ACCEPTED"
        settings_revision = changed.result()
    with db_engine.connect() as c:
        event_revision = c.scalar(select(models.SensorEvent.__table__.c.ingest_revision))
        pointer = c.scalar(
            select(models.SensorQuantityCurrent.__table__.c.current_event_id).where(
                models.SensorQuantityCurrent.__table__.c.sensor_id == "dht-01", models.SensorQuantityCurrent.__table__.c.quantity == "temperature"
            )
        )
        assert pointer == ("event-1" if event_revision < settings_revision else None)


def test_replay_load_guard_observations(
    dashboard, fake_clock, db_engine, database_settings
):
    local_state = local()
    lock = Lock()
    attempts = defaultdict(int)
    waits = []

    def before(conn, cursor, sql, parameters, context, many):
        if sql.startswith("UPDATE mutation_guard"):
            context.dashboard_started = perf_counter_ns()
            with lock:
                attempts[local_state.operation] += 1

    def finish(context):
        started = getattr(context, "dashboard_started", None)
        if started is not None:
            with lock:
                waits.append((perf_counter_ns() - started) / 1000000)

    def after(conn, cursor, sql, parameters, context, many):
        finish(context)

    def error(context):
        if context.execution_context is not None:
            finish(context.execution_context)

    for name, fn in [
        ("before_cursor_execute", before),
        ("after_cursor_execute", after),
        ("handle_error", error),
    ]:
        sa_event.listen(db_engine, name, fn)

    def run(index):
        local_state.operation = index
        return dashboard.ingest(
            event(fake_clock, f"load-{index % 8}", is_replay=True, measurements={})
        )

    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(run, range(24)))
    finally:
        for name, fn in [
            ("before_cursor_execute", before),
            ("after_cursor_execute", after),
            ("handle_error", error),
        ]:
            sa_event.remove(db_engine, name, fn)
    dispositions = [result["disposition"] for result in results]
    assert set(dispositions) <= {"ACCEPTED", "DUPLICATE", "STORAGE_UNAVAILABLE"}
    accepted = dispositions.count("ACCEPTED")
    with db_engine.connect() as connection:
        assert connection.scalar(select(func.count()).select_from(models.SensorEvent.__table__)) == accepted
    # Exhaustion is an allowed outcome under load. A subsequent serial receipt
    # either accepts the previously uncommitted key or finds its original event.
    for index in range(8):
        result = dashboard.ingest(
            event(fake_clock, f"load-{index}", is_replay=True, measurements={})
        )
        assert result["disposition"] in {"ACCEPTED", "DUPLICATE"}
    with db_engine.connect() as connection:
        assert connection.scalar(select(func.count()).select_from(models.SensorEvent.__table__)) == 8
    print(
        "GUARD_OBSERVATION "
        + json.dumps(
            {
                "engine": db_engine.dialect.name,
                "driver": db_engine.dialect.driver,
                "workers": 4,
                "attempted_events": 24,
                "unique_keys": 8,
                "timeout_ms": database_settings.db_busy_timeout_ms,
                "max_attempts": database_settings.db_tx_max_attempts,
                "retries": sum(n - 1 for n in attempts.values()),
                "guard_attempts": sum(attempts.values()),
                "accepted": accepted,
                "duplicates": dispositions.count("DUPLICATE"),
                "exhausted": dispositions.count("STORAGE_UNAVAILABLE"),
                "wait_ms": waits,
                "method": "perf_counter_ns around guard UPDATE, including failed lock waits; per-call attempts minus one",
                "sla": None,
            }
        )
    )
