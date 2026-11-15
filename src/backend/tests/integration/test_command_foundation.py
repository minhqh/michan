"""Foundation safety: no network/execute on boot, readiness and rollback."""

import pytest
from sqlalchemy import text

from michan_backend.common.db import write_transaction
from michan_backend.gateway.scheduler import Mailbox


def test_reservation_rollback_does_not_leak_credit_or_guard(db_sessions, db_engine):
    box = Mailbox()
    reservation = box.reserve("evidence")
    with db_engine.connect() as connection:
        before = connection.execute(
            text("SELECT revision FROM mutation_guard")
        ).scalar_one()

    def fail(session):
        raise RuntimeError("rollback")

    with pytest.raises(RuntimeError, match="rollback"), reservation:
        write_transaction(db_sessions, fail)
    reservation.release()
    assert box.credits == 0
    with db_engine.connect() as connection:
        assert (
            connection.execute(text("SELECT revision FROM mutation_guard")).scalar_one()
            == before
        )


def test_command_foundation_readiness_is_explicit_and_non_mutating(
    dashboard, app_factory, db_engine
):
    app = app_factory()
    commands = getattr(app.state, "commands", None)
    assert commands is not None, (
        "Command module must expose its own storage/readiness boundary"
    )
    with db_engine.connect() as connection:
        before = connection.execute(
            text("SELECT revision FROM mutation_guard")
        ).scalar_one()
    commands.check_ready()
    with db_engine.connect() as connection:
        assert (
            connection.execute(text("SELECT revision FROM mutation_guard")).scalar_one()
            == before
        )
        assert (
            connection.execute(text("SELECT COUNT(*) FROM commands")).scalar_one() == 0
        )
        assert (
            connection.execute(
                text("SELECT COUNT(*) FROM device_confirmed_observations")
            ).scalar_one()
            == 0
        )


def test_command_foundation_missing_control_fails_closed(
    dashboard, app_factory, db_engine
):
    from michan_backend.common.db import DataIntegrityError

    commands = getattr(app_factory().state, "commands", None)
    assert commands is not None, "Command readiness cannot default missing controls"
    with db_engine.begin() as connection:
        connection.execute(text("DELETE FROM device_controls WHERE device_id='fan-01'"))
    with pytest.raises(DataIntegrityError):
        commands.check_ready()


def test_composition_does_not_replay_persisted_execution(
    dashboard, app_factory, db_engine, fake_clock
):
    from sqlalchemy import MetaData, Table, insert
    from starlette.testclient import TestClient

    from michan_backend.common.db import DataIntegrityError
    from tests.integration.test_command_constraints import accepted

    command = accepted(fake_clock)
    table = Table("commands", MetaData(), autoload_with=db_engine)
    with db_engine.begin() as connection:
        connection.execute(insert(table).values(**command))
        connection.execute(
            text(
                "UPDATE device_controls SET active_cmd_id=:cmd, last_accepted_sequence=1 WHERE device_id='fan-01'"
            ),
            {"cmd": command["cmd_id"]},
        )
        before = connection.execute(text("SELECT * FROM commands")).all()
    app = app_factory()
    with TestClient(app):
        app.state.commands.check_ready()
        assert app.state.gateway.scheduler is None
        assert app.state.gateway.commands is app.state.commands
        # Runtime is now bound intentionally, but malformed persisted intent still
        # cannot be reconstructed or dispatched. No worker exists without Gateway.
        with pytest.raises(DataIntegrityError):
            app.state.commands.recover()
    with db_engine.connect() as connection:
        assert connection.execute(text("SELECT * FROM commands")).all() == before


def test_command_readiness_missing_schema_fails_closed(
    dashboard, app_factory, db_engine
):
    from michan_backend.common.db import DataIntegrityError

    with db_engine.begin() as connection:
        connection.execute(text("DROP TABLE command_diagnostics"))
    with pytest.raises(DataIntegrityError):
        app_factory().state.commands.check_ready()
