from datetime import timedelta

from tests.dashboard_support import event


def dht(dashboard):
    return next(s for s in dashboard.trusted_latest()["items"] if s["sensor_id"] == "dht-01")[
        "quantities"
    ]


def test_mixed_sources_recovery_and_no_error_watermark(dashboard, fake_clock):
    now = fake_clock.utcnow()
    dashboard.ingest(
        event(fake_clock, "t10", measured_at=(now - timedelta(seconds=10)).isoformat())
    )
    dashboard.ingest(
        event(
            fake_clock,
            "t12",
            measured_at=(now - timedelta(seconds=8)).isoformat(),
            measurements={"temperature": 26, "humidity": "bad"},
        )
    )
    values = dht(dashboard)
    assert values["temperature"]["source"]["event_id"] == "t12"
    assert values["humidity"]["source"]["event_id"] == "t10"
    assert values["humidity"]["error"]["source"]["event_id"] == "t12"
    dashboard.ingest(
        event(
            fake_clock,
            "t11",
            measured_at=(now - timedelta(seconds=9)).isoformat(),
            measurements={"temperature": 27, "humidity": 55},
        )
    )
    values = dht(dashboard)
    assert values["temperature"]["source"]["event_id"] == "t12"
    assert (
        values["humidity"]["source"]["event_id"] == "t11"
        and values["humidity"]["error"] is None
    )


def test_all_invalid_replay_old_equal_do_not_replace(dashboard, fake_clock):
    now = fake_clock.utcnow()
    dashboard.ingest(event(fake_clock, "initial"))
    fake_clock.advance(wall_seconds=1)
    dashboard.ingest(event(fake_clock, "invalid", measurements={}))
    values = dht(dashboard)
    assert (
        values["temperature"]["value"] == 25
        and values["temperature"]["quality"] == "MISSING"
    )
    assert values["temperature"]["error"]["source"]["event_id"] == "invalid"
    for key, changes in [
        ("replay", {"is_replay": True}),
        ("equal", {"measured_at": now.isoformat()}),
        ("old", {"measured_at": (now - timedelta(seconds=60)).isoformat()}),
    ]:
        dashboard.ingest(
            event(
                fake_clock,
                key,
                measurements={"temperature": 30, "humidity": 60},
                **changes,
            )
        )
        assert dht(dashboard) == values
    dashboard.ingest(event(fake_clock, "recovered"))
    assert dht(dashboard)["temperature"]["error"] is None


def test_threshold_change_clock_rollback_and_same_value_new_id(
    dashboard, fake_clock, db_engine
):
    from sqlalchemy import update

    from michan_backend.system_settings.models import SystemSettings

    dashboard.ingest(event(fake_clock, "first"))
    fake_clock.advance(wall_seconds=10)
    dashboard.ingest(event(fake_clock, "same-value-new-id"))
    assert dht(dashboard)["temperature"]["source"]["event_id"] == "same-value-new-id"
    fake_clock.advance(wall_seconds=2)
    with db_engine.begin() as c:
        c.execute(update(SystemSettings).values(max_sensor_age_seconds=1))
    assert dht(dashboard)["temperature"]["freshness"] == "STALE"
    fake_clock.advance(wall_seconds=-5)
    value = dht(dashboard)["temperature"]
    assert (
        value["value"] == 25
        and value["freshness"] == "UNKNOWN"
        and value["freshness_reason"] == "FUTURE_CLOCK_ANOMALY"
    )


def test_snapshot_sources_and_settings_are_one_statement(
    dashboard, fake_clock, db_sessions, barrier_factory
):
    from concurrent.futures import ThreadPoolExecutor

    from sqlalchemy import update

    from michan_backend.common.db import write_transaction
    from michan_backend.dashboard import models
    from michan_backend.system_settings.models import SystemSettings

    dashboard.ingest(event(fake_clock, "old"))
    fake_clock.advance(wall_seconds=1)
    dashboard.ingest(
        event(fake_clock, "new", measurements={"temperature": 26, "humidity": 50})
    )

    def set_pair(index):
        def transaction(s):
            s.execute(
                update(SystemSettings).values(max_sensor_age_seconds=1 if index else 30)
            )
            s.execute(
                update(models.SensorQuantityCurrent.__table__)
                .where(
                    models.SensorQuantityCurrent.__table__.c.sensor_id == "dht-01",
                    models.SensorQuantityCurrent.__table__.c.quantity == "temperature",
                )
                .values(
                    current_gateway_id="test-gateway",
                    current_event_id="new" if index else "old",
                )
            )

        write_transaction(db_sessions, transaction)

    set_pair(0)
    barrier = barrier_factory(2)

    def writer():
        barrier.wait()
        for i in range(20):
            set_pair(i % 2)

    def reader():
        barrier.wait()
        for _ in range(20):
            result = dashboard.trusted_latest()
            temperature = result["items"][0]["quantities"]["temperature"]
            assert (temperature["value"], result["max_sensor_age_seconds"]) in {
                (25, 30),
                (26, 1),
            }

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(writer), pool.submit(reader)]
        for future in futures:
            future.result(timeout=30)
