"""New head preserves durable 004 data; this is not a full portability matrix."""

import pytest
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
            == "0005_recommender"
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
        assert after.pop("approval_mode") == "DIRECT"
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


@pytest.mark.parametrize("source,mode", [
    ("SUGGESTION_CONFIRM", "CONFIRMED"),
    ("RECOMMENDER", "AUTOMATIC"),
    ("TEMP_RULE", "AUTOMATIC"),
])
def test_recommender_migration_preserves_legacy_origin_and_decision(
    dashboard, accounts, db_engine, fake_clock, source, mode
):
    from datetime import timedelta
    from uuid import uuid4

    from sqlalchemy import MetaData, Table, insert, select, update

    from tests.integration.test_command_constraints import rejected

    suggestion_id, cmd_id = str(uuid4()), str(uuid4())
    now = fake_clock.utcnow().replace(tzinfo=None)
    actor = accounts["admin"]
    with db_engine.begin() as connection:
        command.downgrade(migration_config(connection), "0004_core_flows")
        metadata = MetaData()
        suggestions = Table("suggestions", metadata, autoload_with=connection)
        commands = Table("commands", metadata, autoload_with=connection)
        connection.execute(insert(suggestions), {
            "suggestion_id": suggestion_id, "source": "TEMP_RULE" if source == "TEMP_RULE" else "RECOMMENDER",
            "trigger_key": "legacy-law", "device_id": "fan-01", "intent": "TURN_ON_FAN",
            "created_at": now, "expires_at": now + timedelta(minutes=5), "version": 2,
            "status": "CONFIRMED" if mode == "CONFIRMED" else "SKIPPED",
            "decided_by": actor if mode == "CONFIRMED" else None,
            "decided_at": now if mode == "CONFIRMED" else None,
        })
        connection.execute(insert(commands), rejected(
            fake_clock, cmd_id=cmd_id, command_source=source, suggestion_id=suggestion_id,
            user_id=actor if mode == "CONFIRMED" else None,
            recognition_source="CONTEXT" if mode == "CONFIRMED" else "NONE",
        ))
        connection.execute(update(suggestions).values(cmd_id=cmd_id))
        before = connection.execute(select(suggestions)).mappings().one()
        command.upgrade(migration_config(connection), "head")
    with db_engine.connect() as connection:
        assert dict(connection.execute(select(suggestions)).mappings().one()) == dict(before)
        row = connection.execute(text("SELECT command_source, approval_mode, user_id, suggestion_id FROM commands")).one()
        assert tuple(row) == (source, mode, actor if mode == "CONFIRMED" else None, suggestion_id)
        if connection.dialect.name == "sqlite":
            assert not connection.exec_driver_sql("PRAGMA foreign_key_check").all()


def test_recommender_migration_failure_rolls_back_and_can_retry(db_engine, database_fault):
    with db_engine.begin() as connection:
        command.downgrade(migration_config(connection), "0004_core_flows")
    with (
        database_fault(lambda sql: "CREATE INDEX ix_command_evidence_applied_at" in sql,
                       lambda: RuntimeError("injected index failure")),
        pytest.raises(RuntimeError, match="injected index failure"),
        db_engine.begin() as connection,
    ):
        command.upgrade(migration_config(connection), "head")
    with db_engine.begin() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0004_core_flows"
        assert "recommendation_rules" not in inspect(connection).get_table_names()
        assert "approval_mode" not in {c["name"] for c in inspect(connection).get_columns("commands")}
        command.upgrade(migration_config(connection), "head")
