"""T010: transition behavior, tested before changing observation/provision paths."""

from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from tests.dashboard_support import manifest


def observation(clock, **changes):
    return {
        "device_id": "fan-01",
        "state": "OFF",
        "observed_at": clock.utcnow(),
        "last_command_id": "legacy-id",
        "manual_override_until": None,
        "source_revision": 8,
        "source_kind": "DRAFT_MOCK",
    } | changes


def test_provision_creates_controls_without_confirmations(dashboard, db_engine):
    with db_engine.connect() as connection:
        controls = (
            connection.execute(text("SELECT device_id FROM device_controls"))
            .scalars()
            .all()
        )
        devices = (
            connection.execute(text("SELECT device_id FROM dashboard_devices"))
            .scalars()
            .all()
        )
        assert sorted(controls) == sorted(devices)
        assert (
            connection.execute(
                text("SELECT COUNT(*) FROM device_confirmed_observations")
            ).scalar_one()
            == 0
        )
        assert (
            connection.execute(
                text("SELECT COUNT(*) FROM led_alert_observations")
            ).scalar_one()
            == 0
        )


def test_reprovision_preserves_control_order_lock_and_binding(dashboard, db_engine):
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE device_controls SET bound_ledger_id=:ledger,last_accepted_sequence=7 WHERE device_id='fan-01'"
            ),
            {"ledger": str(uuid4())},
        )
        before = connection.execute(text("SELECT * FROM device_controls")).all()
    assert dashboard.provision(manifest()) == "NO_CHANGE"
    with db_engine.connect() as connection:
        assert connection.execute(text("SELECT * FROM device_controls")).all() == before


def test_mock_source_cannot_write_after_ledger_binding(
    dashboard, db_engine, fake_clock
):
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE device_controls SET bound_ledger_id=:ledger WHERE device_id='fan-01'"
            ),
            {"ledger": str(uuid4())},
        )
    with pytest.raises(ValueError, match="bound"):
        dashboard.record_confirmed(observation(fake_clock))
    with db_engine.connect() as connection:
        assert (
            connection.execute(
                text("SELECT COUNT(*) FROM device_confirmed_observations")
            ).scalar_one()
            == 0
        )


def test_override_is_not_observation_identity(dashboard, fake_clock):
    value = observation(
        fake_clock, manual_override_until=fake_clock.utcnow() + timedelta(minutes=30)
    )
    assert dashboard.record_confirmed(value) == "RECORDED"
    assert (
        dashboard.record_confirmed(value | {"manual_override_until": None})
        == "NO_CHANGE"
    )


def test_missing_control_fails_closed_without_get_repair(dashboard, db_engine):
    from michan_backend.common.db import DataIntegrityError

    with db_engine.begin() as connection:
        connection.execute(text("DELETE FROM device_controls WHERE device_id='fan-01'"))
    with pytest.raises(DataIntegrityError):
        dashboard.trusted_devices()


def test_transaction_local_observation_rolls_back_with_caller(
    dashboard, db_sessions, db_engine, fake_clock
):
    from michan_backend.common.db import write_transaction
    from michan_backend.dashboard.repository import record_confirmed_in_session

    def fail(session):
        assert (
            record_confirmed_in_session(session, observation(fake_clock)) == "RECORDED"
        )
        raise RuntimeError("caller fault before commit")

    with pytest.raises(RuntimeError, match="caller fault"):
        write_transaction(db_sessions, fail)
    with db_engine.connect() as connection:
        assert (
            connection.execute(
                text("SELECT COUNT(*) FROM device_confirmed_observations")
            ).scalar_one()
            == 0
        )
        assert (
            connection.execute(
                text(
                    "SELECT highest_source_revision FROM device_controls WHERE device_id='fan-01'"
                )
            ).scalar_one()
            == 0
        )
