"""Real database fixtures; PostgreSQL is opt-in, never a SQLite fallback."""
import os
from contextlib import contextmanager
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import event
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from michan_backend.common.config import Settings
from michan_backend.common.db import create_database_engine, session_factory
from tests.fakes.clock import FakeClock

pytest_plugins = ("tests.auth_support", "tests.integration.gateway_fixtures", "tests.gateway_transport_support", "tests.command_support", "tests.hardware_support")

BACKEND = Path(__file__).resolve().parents[1]


def migration_config(connection=None):
    config = Config(str(BACKEND / "alembic.ini"))
    config.attributes["connection"] = connection
    config.attributes["disposable_test_database"] = True
    return config


def migrate(engine):
    with engine.begin() as connection:
        command.upgrade(migration_config(connection), "head")


def require_test_postgres(url_text):
    try:
        url = make_url(url_text)
        valid = (
            url.drivername == "postgresql+psycopg" and url.database and
            (url.database.startswith("test_") or url.database.endswith("_test")) and
            url != make_url(os.environ.get("DATABASE_URL", "sqlite+pysqlite:///unused.db"))
        )
    except (ArgumentError, ValueError):
        valid = False
    if not valid:
        raise ValueError("A dedicated PostgreSQL test database named test_* or *_test is required")
    return url_text


@pytest.fixture
def database_settings(tmp_path, request):
    kind = os.environ.get("TEST_DATABASE_KIND", "sqlite")
    if kind == "sqlite":
        url = "sqlite+pysqlite:///" + (tmp_path / "backend.db").as_posix()
    elif kind == "postgresql":
        url = require_test_postgres(os.environ.get("TEST_DATABASE_URL", ""))
    else:
        raise ValueError("TEST_DATABASE_KIND must be sqlite or postgresql")
    return Settings(_env_file=None, database_url=url, gateway_id="test-gateway",
                    cors_origins=["http://localhost:5173"], db_busy_timeout_ms=getattr(request, "param", 100))


@pytest.fixture
def db_engine(database_settings):
    engine = create_database_engine(database_settings)
    schema = None
    if engine.dialect.name == "postgresql":
        # Own schema per case: never drop/reset pre-existing tables or schemas.
        schema = "michan_test_" + uuid4().hex
        with engine.begin() as connection:
            connection.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
        engine.dispose()

        @event.listens_for(engine, "connect")
        def set_search_path(connection, record):
            with connection.cursor() as cursor:
                cursor.execute(f'SET search_path TO "{schema}"')
            connection.commit()
    try:
        migrate(engine)
        yield engine
    finally:
        if schema:
            with engine.begin() as connection:
                connection.exec_driver_sql(f'DROP SCHEMA "{schema}" CASCADE')
        engine.dispose()


@pytest.fixture
def db_sessions(db_engine):
    return session_factory(db_engine)


@pytest.fixture
def fake_clock():
    return FakeClock()


@pytest.fixture
def barrier_factory():
    return lambda count: Barrier(count, timeout=10)


@pytest.fixture
def independent_connections(db_engine):
    @contextmanager
    def connections():
        with db_engine.connect() as first, db_engine.connect() as second:
            assert first.connection.driver_connection is not second.connection.driver_connection
            yield first, second
    return connections


@pytest.fixture
def database_fault(db_engine):
    @contextmanager
    def inject(predicate, exception_factory):
        def fail(connection, cursor, statement, parameters, context, executemany):
            if predicate(statement):
                raise exception_factory()
        event.listen(db_engine, "before_cursor_execute", fail)
        try:
            yield
        finally:
            event.remove(db_engine, "before_cursor_execute", fail)
    return inject


@pytest.fixture
def app_factory(database_settings, db_engine, fake_clock):
    # Import after database-only fixtures have migrated; no dependency on auth mocks.
    from michan_backend.main import create_app
    return lambda: create_app(database_settings, engine=db_engine, clock=fake_clock)


@pytest.fixture
def dashboard(accounts, db_sessions, fake_clock, database_settings):
    from tests.dashboard_support import manifest, service
    result = service(db_sessions, fake_clock, database_settings)
    assert result.provision(manifest()) == "CREATED"
    return result
