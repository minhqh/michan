"""Check the dashboard migration against the mapped schema on both supported dialects."""

import runpy
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import CheckConstraint, MetaData, create_mock_engine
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
        if table.name == 'device_confirmed_observations':
            # Compare revision0002 to its historical shape. Revision0003 adds
            # timestamp provenance/COMMAND_ACK; live head parity is independently
            # checked against real migrations in test_command_model_parity.
            historical = MetaData(naming_convention=Base.metadata.naming_convention)
            for source in Base.metadata.tables.values():
                source.to_metadata(historical)
            table = historical.tables[table.name]
            table._columns.remove(table.c.observed_time_source)
            for constraint in list(table.constraints):
                if constraint.name in {'ck_device_confirmed_observations_source_kind',
                                       'ck_device_confirmed_observations_observed_time_source'}:
                    table.constraints.remove(constraint)
            table.append_constraint(CheckConstraint("source_kind IN ('DRAFT_MOCK','FUTURE_VERIFIED')", name='source_kind'))
        expected.append(CreateTable(table))
        expected.extend(CreateIndex(index) for index in table.indexes)
        for column in table.c:
            if column.name.endswith("_at") or column.name in {"manual_override_until", "last_seen"}:
                assert isinstance(column.type, UTCDateTime)

    def compiled(operations):
        def normalized(operation):
            lines = str(operation.compile(dialect=connection.dialect)).splitlines()
            # Constraint declaration order has no schema meaning. Cloning the
            # historical table can reorder its set of constraints.
            constraints = sorted(line.strip().rstrip(',') for line in lines if line.lstrip().startswith('CONSTRAINT '))
            columns = [line.strip().rstrip(',') for line in lines if not line.lstrip().startswith('CONSTRAINT ')]
            return columns, constraints
        return sorted(normalized(operation) for operation in operations)

    assert compiled(statements) == compiled(expected)
