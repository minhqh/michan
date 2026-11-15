import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from michan_backend.common.db import Base
from michan_backend.dashboard import models
from tests.auth_support import business_snapshot
from tests.conftest import migration_config


def test_dashboard_schema_and_marker(db_engine):
    assert "dashboard_catalog" in inspect(db_engine).get_table_names()
    with db_engine.connect() as connection:
        assert (
            compare_metadata(MigrationContext.configure(connection), Base.metadata)
            == []
        )
        assert connection.execute(
            text("SELECT catalog_key, catalog_id, cursor_key FROM dashboard_catalog")
        ).one() == (1, None, None)


@pytest.mark.parametrize("populated", [False, True])
def test_upgrade_failure_rollback_retry(
    db_engine, accounts, database_fault, populated, auth_client
):
    # accounts ensures old identity/settings/session fixtures exist for preservation.
    from tests.auth_support import login

    login(auth_client)
    with db_engine.begin() as connection:
        command.downgrade(migration_config(connection), "0001_identity_settings")
    before = business_snapshot(db_engine)
    before_tables = set(inspect(db_engine).get_table_names())
    if not populated:
        with db_engine.begin() as connection:
            command.downgrade(migration_config(connection), "base")
        before_tables = set(inspect(db_engine).get_table_names())
    with (
        database_fault(
            lambda sql: sql.startswith("INSERT INTO dashboard_catalog"),
            lambda: RuntimeError("migration fault"),
        ),
        pytest.raises(RuntimeError, match="migration fault"),
        db_engine.begin() as connection,
    ):
        command.upgrade(migration_config(connection), "head")
    assert set(inspect(db_engine).get_table_names()) == before_tables
    if populated:
        assert business_snapshot(db_engine) == before
        with db_engine.connect() as connection:
            assert (
                connection.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == "0001_identity_settings"
            )
    with db_engine.begin() as connection:
        command.upgrade(migration_config(connection), "head")
        command.upgrade(migration_config(connection), "head")
    if populated:
        assert business_snapshot(db_engine) == before


@pytest.mark.parametrize(
    "table,column",
    [
        (t.name, c.name)
        for t in models.TABLES
        if t.name in {"dashboard_catalog", "dashboard_gateways", "dashboard_devices",
                      "dashboard_sensors", "dashboard_quantity_definitions", "sensor_quantity_current"}
        for c in t.c
        if not c.nullable and not c.primary_key
    ],
)
def test_dashboard_not_null(dashboard, db_engine, table, column):
    with pytest.raises(IntegrityError), db_engine.begin() as c:
        c.execute(text(f"UPDATE {table} SET {column}=NULL"))


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE dashboard_catalog SET manifest_version=NULL",
        "UPDATE dashboard_catalog SET cursor_key=NULL",
        "UPDATE dashboard_devices SET type='BAD'",
        "UPDATE dashboard_sensors SET type='BAD'",
        "DELETE FROM dashboard_sensors",
    ],
)
def test_dashboard_constraints(dashboard, db_engine, sql):
    with pytest.raises(DBAPIError), db_engine.begin() as c:
        c.execute(text(sql))
