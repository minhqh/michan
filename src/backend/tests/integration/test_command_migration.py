"""TC-C10: schema behavior and legacy preservation before runtime004 exists."""

from datetime import timedelta

import pytest
from alembic import command
from sqlalchemy import inspect, text

from tests.conftest import migration_config

TABLES = {
    "commands",
    "device_controls",
    "command_dispatches",
    "command_evidence",
    "command_reconciliations",
    "command_diagnostics",
    "led_alert_observations",
}


def require_command_schema(engine):
    assert TABLES <= set(inspect(engine).get_table_names()), (
        "0003 must persist command identity, control and evidence"
    )


def test_fresh_schema_has_durable_command_storage(db_engine):
    require_command_schema(db_engine)
    with db_engine.connect() as connection:
        assert (
            connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one()
            == "0003_device_control"
        )
        assert (
            connection.execute(text("SELECT COUNT(*) FROM commands")).scalar_one() == 0
        )


@pytest.mark.parametrize("override", ["none", "expired", "live"])
def test_legacy_upgrade_preserves_observation_without_fabricating_ack(
    dashboard, db_engine, fake_clock, override
):
    require_command_schema(db_engine)
    with db_engine.begin() as connection:
        command.downgrade(migration_config(connection), "0002_dashboard")
        until = (
            None
            if override == "none"
            else fake_clock.utcnow() + timedelta(days=1 if override == "live" else -1)
        )
        from sqlalchemy import bindparam

        from michan_backend.common.db import UTCDateTime

        connection.execute(
            text(
                "INSERT INTO device_confirmed_observations (device_id,state,observed_at,last_command_id,manual_override_until,source_revision,source_kind) VALUES (:device,:state,:observed,:cmd,:until,17,:kind)"
            ).bindparams(
                bindparam("observed", type_=UTCDateTime()),
                bindparam("until", type_=UTCDateTime()),
            ),
            {
                "device": "fan-01",
                "state": "OFF",
                "observed": fake_clock.utcnow(),
                "cmd": "legacy-command-id",
                "until": until,
                "kind": "DRAFT_MOCK",
            },
        )
        before = (
            connection.execute(text("SELECT * FROM device_confirmed_observations"))
            .mappings()
            .one()
        )
        before = dict(before)
        command.upgrade(migration_config(connection), "head")
        after = dict(
            connection.execute(text("SELECT * FROM device_confirmed_observations"))
            .mappings()
            .one()
        )
        assert after.pop("observed_time_source") == "LEGACY"
        assert after == before
        controls = {
            r["device_id"]: r
            for r in connection.execute(
                text("SELECT * FROM device_controls")
            ).mappings()
        }
        assert controls["fan-01"]["source_floor"] == 17
        assert controls["fan-01"]["highest_source_revision"] == 17
        assert controls["fan-01"]["last_accepted_sequence"] == 0
        assert (
            controls["fan-01"]["manual_override_until"]
            == before["manual_override_until"]
        )
        assert all(
            r["bound_ledger_id"] is None and r["active_cmd_id"] is None
            for r in controls.values()
        )
        assert (
            connection.execute(text("SELECT COUNT(*) FROM commands")).scalar_one() == 0
        )
        assert (
            connection.execute(
                text("SELECT COUNT(*) FROM led_alert_observations")
            ).scalar_one()
            == 0
        )
        assert (
            connection.execute(
                text("SELECT COUNT(*) FROM device_confirmed_observations")
            ).scalar_one()
            == 1
        )


def test_empty_downgrade_and_reupgrade(db_engine):
    require_command_schema(db_engine)
    with db_engine.begin() as connection:
        command.downgrade(migration_config(connection), "0002_dashboard")
        assert not TABLES.intersection(inspect(connection).get_table_names())
        command.upgrade(migration_config(connection), "head")
    require_command_schema(db_engine)


def test_partial_upgrade_failure_rolls_back_schema(
    dashboard, db_engine, database_fault
):
    require_command_schema(db_engine)
    with db_engine.begin() as connection:
        command.downgrade(migration_config(connection), "0002_dashboard")
    before = set(inspect(db_engine).get_table_names())
    with (
        database_fault(
            lambda sql: "INSERT INTO device_controls" in sql,
            lambda: RuntimeError("004 backfill failure"),
        ),
        pytest.raises(RuntimeError, match="004 backfill failure"),
        db_engine.begin() as connection,
    ):
        command.upgrade(migration_config(connection), "head")
    assert set(inspect(db_engine).get_table_names()) == before
    with db_engine.begin() as connection:
        command.upgrade(migration_config(connection), "head")


def test_downgrade_refuses_bound_ledger_without_deleting_data(dashboard, db_engine):
    require_command_schema(db_engine)
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE device_controls SET bound_ledger_id='11111111-1111-4111-8111-111111111111' WHERE device_id='fan-01'"
            )
        )
    with pytest.raises(RuntimeError, match="durable"), db_engine.begin() as connection:
        command.downgrade(migration_config(connection), "0002_dashboard")
    require_command_schema(db_engine)
