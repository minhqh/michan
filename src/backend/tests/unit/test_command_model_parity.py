from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from michan_backend.common.db import Base
from tests.integration.test_command_migration import require_command_schema


def test_revision_explicit_checks_match_mapped_checks(monkeypatch):
    """Autogenerate omits CHECK differences; compare actual revision declarations too."""
    import runpy
    from contextlib import contextmanager
    from pathlib import Path

    from alembic.operations import Operations
    from sqlalchemy import CheckConstraint, create_mock_engine
    from sqlalchemy.schema import CreateTable

    from michan_backend.commands.models import COMMAND_MODELS

    captured = {}

    def record(statement, *args, **kwargs):
        if isinstance(statement, CreateTable):
            captured[statement.element.name] = statement.element

    class Batch:
        def drop_constraint(self, *args, **kwargs):
            pass

        def create_check_constraint(self, *args, **kwargs):
            pass

        def add_column(self, *args, **kwargs):
            pass

    @contextmanager
    def batch(*args, **kwargs):
        yield Batch()

    engine = create_mock_engine("sqlite://", record)
    with Operations.context(MigrationContext.configure(engine)):
        monkeypatch.setattr("alembic.op.batch_alter_table", batch)
        revision = (
            Path(__file__).resolve().parents[2]
            / "migrations/versions/0003_device_control.py"
        )
        runpy.run_path(str(revision))["upgrade"]()

    def checks(table):
        return {
            str(c.name): str(c.sqltext)
            for c in table.constraints
            if isinstance(c, CheckConstraint)
        }

    assert {t.__tablename__ for t in COMMAND_MODELS} == set(captured)
    # 0003 remains historical. Apply only the two explicit 0004 replacements.
    delta = runpy.run_path(str(revision.with_name("0004_core_flows.py")))
    for model in COMMAND_MODELS:
        expected = checks(captured[model.__tablename__])
        if model.__tablename__ == "commands":
            expected["ck_commands_acceptance_complete"] = delta["NEW_ACCEPT"]
            expected["ck_commands_override_time"] = delta["NEW_OVERRIDE"]
        assert expected == checks(model.__table__)


def test_mapped_models_match_real_migration(db_engine):
    require_command_schema(db_engine)
    with db_engine.connect() as connection:
        assert (
            compare_metadata(MigrationContext.configure(connection), Base.metadata)
            == []
        )
