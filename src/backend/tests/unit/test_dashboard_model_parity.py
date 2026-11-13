"""Check the dashboard migration against the mapped schema on both supported dialects."""

import runpy
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_mock_engine
from sqlalchemy.schema import CreateIndex, CreateTable

from michan_backend.common.db import Base, UTCDateTime
from michan_backend.dashboard.models import DASHBOARD_MODELS


@pytest.mark.parametrize("dialect_name", ["sqlite", "postgresql"])
def test_dashboard_migration_matches_models(dialect_name):
    statements = []

    def record(statement, *args, **kwargs):
        if isinstance(statement, (CreateTable, CreateIndex)):
            statements.append(statement)

    connection = create_mock_engine(f"{dialect_name}://", record)
    context = MigrationContext.configure(connection, opts={"target_metadata": Base.metadata})
    revision = Path(__file__).resolve().parents[2] / "migrations/versions/0002_dashboard.py"
    with Operations.context(context):
        runpy.run_path(str(revision))["upgrade"]()

    expected = []
    for model in DASHBOARD_MODELS:
        assert issubclass(model, Base)
        table = model.__table__
        expected.append(CreateTable(table))
        expected.extend(CreateIndex(index) for index in table.indexes)
        for column in table.c:
            if column.name.endswith("_at") or column.name in {"manual_override_until", "last_seen"}:
                assert isinstance(column.type, UTCDateTime)

    def compiled(operations):
        return sorted(str(operation.compile(dialect=connection.dialect)) for operation in operations)

    assert compiled(statements) == compiled(expected)
