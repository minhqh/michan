"""New head preserves durable 004 data; this is not a full portability matrix."""

from alembic import command
from sqlalchemy import inspect, text

from tests.conftest import migration_config


def test_core_head_tables(db_engine):
    assert {"voice_requests", "suggestions", "alerts", "alarm_outputs"} <= set(
        inspect(db_engine).get_table_names()
    )
    with db_engine.connect() as connection:
        assert (
            connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one()
            == "0004_core_flows"
        )


def test_empty_core_downgrade_reupgrade(db_engine):
    with db_engine.begin() as connection:
        command.downgrade(migration_config(connection), "0003_device_control")
        assert "voice_requests" not in inspect(connection).get_table_names()
        command.upgrade(migration_config(connection), "head")
    assert "voice_requests" in inspect(db_engine).get_table_names()


def test_upgrade_preserves_command_with_referencing_rows(
    dashboard, accounts, db_engine, fake_clock
):
    from uuid import uuid4

    from sqlalchemy import MetaData, Table, insert

    from tests.integration.test_command_constraints import rejected

    command_id = str(uuid4())
    value = rejected(
        fake_clock,
        cmd_id=command_id,
        user_id=accounts["admin"],
        operation="UI_DEVICE_CONTROL",
        client_request_id=str(uuid4()),
        command_source="UI_BUTTON",
    )
    with db_engine.begin() as connection:
        command.downgrade(migration_config(connection), "0003_device_control")
        table = Table("commands", MetaData(), autoload_with=connection)
        connection.execute(insert(table), value)
        connection.execute(
            text(
                "INSERT INTO command_diagnostics (diagnostic_id,received_at,reason,cmd_id,gateway_id,device_id,canonical_sha256) VALUES (:id,:now,'INVALID_EVIDENCE',:cmd,'test-gateway','fan-01',:sha)"
            ),
            {
                "id": str(uuid4()),
                "now": fake_clock.utcnow().replace(tzinfo=None),
                "cmd": command_id,
                "sha": "a" * 64,
            },
        )
    with db_engine.begin() as connection:
        before = dict(
            connection.execute(
                text("SELECT * FROM commands WHERE cmd_id=:id"), {"id": command_id}
            )
            .mappings()
            .one()
        )
        command.upgrade(migration_config(connection), "head")
        after = dict(
            connection.execute(
                text("SELECT * FROM commands WHERE cmd_id=:id"), {"id": command_id}
            )
            .mappings()
            .one()
        )
        assert before == after
        assert (
            connection.scalar(
                text("SELECT COUNT(*) FROM command_diagnostics WHERE cmd_id=:id"),
                {"id": command_id},
            )
            == 1
        )


def test_upgrade_preserves_active_dispatch_and_control_reference(
    dashboard, accounts, db_engine, fake_clock
):
    from uuid import uuid4

    from sqlalchemy import MetaData, Table, insert, select, update

    from tests.integration.test_command_constraints import accepted

    value = accepted(
        fake_clock,
        user_id=accounts["admin"],
        command_source="UI_BUTTON",
        operation="UI_DEVICE_CONTROL",
        client_request_id=str(uuid4()),
    )
    tables = ("commands", "command_dispatches", "device_controls")
    with db_engine.begin() as connection:
        command.downgrade(migration_config(connection), "0003_device_control")
        metadata = MetaData()
        reflected = {
            name: Table(name, metadata, autoload_with=connection) for name in tables
        }
        connection.execute(insert(reflected["commands"]), value)
        connection.execute(
            insert(reflected["command_dispatches"]),
            {
                "cmd_id": value["cmd_id"],
                "accepted_process_id": str(uuid4()),
                "admitted_connection_id": str(uuid4()),
                "phase": "NEVER_STARTED",
            },
        )
        connection.execute(
            update(reflected["device_controls"])
            .where(reflected["device_controls"].c.device_id == "fan-01")
            .values(
                active_cmd_id=value["cmd_id"],
                last_accepted_sequence=1,
                override_version=1,
                manual_override_until=value["override_at_accept"],
            )
        )
        before = {
            name: connection.execute(select(table)).all()
            for name, table in reflected.items()
        }
    with db_engine.begin() as connection:
        command.upgrade(migration_config(connection), "head")
        assert {
            name: connection.execute(select(table)).all()
            for name, table in reflected.items()
        } == before
    # Check after commit as well: deferred SQLite FK failures surface only here.
    with db_engine.connect() as connection:
        assert (
            connection.scalar(
                text(
                    "SELECT active_cmd_id FROM device_controls WHERE device_id='fan-01'"
                )
            )
            == value["cmd_id"]
        )
        if db_engine.dialect.name == "sqlite":
            assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
            assert not connection.exec_driver_sql("PRAGMA foreign_key_check").all()
