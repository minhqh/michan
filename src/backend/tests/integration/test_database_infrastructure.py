"""Migration and transaction behavior on SQLite and PostgreSQL."""
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta, timezone

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import DateTime, bindparam, event, insert, inspect, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError, StatementError

from michan_backend.common.db import (
    Base,
    DataIntegrityError,
    MutationGuard,
    StorageUnavailable,
    create_database_engine,
    session_factory,
    transient_lock_error,
    without_mutation,
    write_transaction,
)
from michan_backend.identity.models import AuthSession, User
from michan_backend.system_settings.models import GatewaySyncState, SystemSettings
from tests.conftest import migrate, migration_config, require_test_postgres

pytestmark = pytest.mark.database
NOW = datetime(2026, 11, 10, tzinfo=UTC)


def user_values(**changes):
    return dict(user_id="user-1", username="Minh", username_normalized="minh",
                password_hash="fixture-only-hash", role="ADMIN", created_at=NOW, **changes)


@pytest.fixture
def populated(db_engine):
    with db_engine.begin() as conn:
        conn.execute(insert(User), user_values())
        conn.execute(insert(AuthSession), {"session_id": "session-1", "user_id": "user-1",
                     "token_hash": "a" * 64, "created_at": NOW, "expires_at": NOW + timedelta(hours=1)})
        conn.execute(insert(SystemSettings), {"settings_id": 1, "automation_mode": "Suggest",
                     "temperature_threshold_tenths": 320, "away_mode": False, "confirm_override_enabled": True,
                     "max_sensor_age_seconds": 30, "suggestion_ttl_seconds": 60,
                     "settings_version": 1, "updated_by": "user-1", "updated_at": NOW})
        conn.execute(insert(GatewaySyncState), {"settings_id": 1, "gateway_id": "test-gateway",
                     "desired_gateway_version": 1})
    return db_engine


def test_migration_schema_matches_models_and_only_seeds_guard(db_engine):
    inspector = inspect(db_engine)
    assert set(inspector.get_table_names()) == set(Base.metadata.tables) | {"alembic_version"}
    with db_engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), Base.metadata) == []
        assert conn.execute(select(MutationGuard)).one() == (1, 0, None)
        for model in (User, AuthSession, SystemSettings, GatewaySyncState):
            assert conn.execute(select(model)).first() is None
    for name, model_table in Base.metadata.tables.items():
        assert all(c["name"] for c in inspector.get_check_constraints(name))
        for column in inspector.get_columns(name):
            assert column["nullable"] == model_table.c[column["name"]].nullable
        assert inspector.get_pk_constraint(name)["name"] == f"pk_{name}"
        for key in inspector.get_foreign_keys(name):
            assert key["name"]
            assert key["options"]["ondelete"] == "RESTRICT"
    assert inspector.get_indexes("auth_sessions")[0]["column_names"] == ["user_id"]
    assert {item["name"] for item in inspector.get_check_constraints("users")} == {"ck_users_valid_role"}


@pytest.mark.parametrize(("table", "field", "value"), [
    ("mutation_guard", "guard_id", 2), ("mutation_guard", "revision", -1),
    ("users", "role", "OWNER"),
    ("auth_sessions", "user_id", "missing"),
    ("auth_sessions", "expires_at", NOW.replace(tzinfo=None)),
    ("system_settings", "settings_id", 2),
    ("system_settings", "automation_mode", "auto"),
    ("system_settings", "temperature_threshold_tenths", -1),
    ("system_settings", "temperature_threshold_tenths", 501),
    ("system_settings", "max_sensor_age_seconds", 0),
    ("system_settings", "max_sensor_age_seconds", 3601),
    ("system_settings", "suggestion_ttl_seconds", 0),
    ("system_settings", "suggestion_ttl_seconds", 3601),
    ("system_settings", "settings_version", 0),
    ("system_settings", "updated_by", "missing"),
    ("system_settings", "away_mode", 2),
    ("system_settings", "confirm_override_enabled", 2),
    ("gateway_sync_state", "settings_id", 2),
    ("gateway_sync_state", "desired_gateway_version", 0),
    ("gateway_sync_state", "acknowledged_gateway_version", 0),
    ("gateway_sync_state", "acknowledged_gateway_version", 2),
    ("gateway_sync_state", "acknowledged_gateway_version", 1),
    ("gateway_sync_state", "last_ack_at", NOW.replace(tzinfo=None)),
])
def test_field_constraints_enforced_by_database(populated, table, field, value):
    # Literal SQL deliberately bypasses DTO/ORM coercion for DB constraint evidence.
    with pytest.raises(DBAPIError), populated.begin() as conn:
        statement = text(f"UPDATE {table} SET {field} = :value")
        if isinstance(value, datetime):
            statement = statement.bindparams(bindparam("value", type_=DateTime()))
        conn.execute(statement, {"value": value})


NOT_NULL_FIELDS = [
    (table.name, col.name)
    for table in (MutationGuard.__table__, User.__table__, AuthSession.__table__,
                  SystemSettings.__table__, GatewaySyncState.__table__) for col in table.c
    if not col.nullable and not col.primary_key
]


@pytest.mark.parametrize(("table", "field"), NOT_NULL_FIELDS)
def test_required_columns_reject_null(populated, table, field):
    with pytest.raises(IntegrityError), populated.begin() as conn:
        conn.execute(text(f"UPDATE {table} SET {field} = NULL"))


def test_unique_fk_and_binary_username(populated):
    with pytest.raises(IntegrityError), populated.begin() as conn:
        values = user_values()
        values["user_id"] = "other"
        conn.execute(insert(User), values)
    with (
        pytest.raises(IntegrityError),
        populated.begin() as conn,
    ):
        conn.execute(
            insert(AuthSession),
            {
                "session_id": "other",
                "user_id": "user-1",
                "token_hash": "a" * 64,
                "created_at": NOW,
                "expires_at": NOW + timedelta(seconds=1),
            },
        )
    with pytest.raises(IntegrityError), populated.begin() as conn:
        conn.execute(text("DELETE FROM users WHERE user_id='user-1'"))
    with pytest.raises(IntegrityError), populated.begin() as conn:
        conn.execute(text("DELETE FROM system_settings WHERE settings_id=1"))
    with populated.begin() as conn:
        values = user_values()
        values.update(user_id="accented", username="Mình", username_normalized="mình")
        conn.execute(insert(User), values)
        conn.execute(text("UPDATE gateway_sync_state SET acknowledged_gateway_version=1, last_ack_at=:now")
                     .bindparams(bindparam("now", type_=DateTime())),
                     {"now": NOW.replace(tzinfo=None)})
    if populated.dialect.name == "sqlite":
        for _ in range(2):
            with populated.connect() as conn:
                assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
                assert conn.connection.driver_connection.autocommit is False


def test_utc_round_trip_and_no_implicit_local_time(populated):
    shifted = NOW.astimezone(timezone(timedelta(hours=7)))
    with populated.begin() as conn:
        conn.execute(update(User).values(created_at=shifted))
    with session_factory(populated)() as session:
        assert session.get(User, "user-1").created_at == NOW
        assert session.get(User, "user-1").created_at.tzinfo == UTC
    with pytest.raises(StatementError), populated.begin() as conn:
        conn.execute(update(User).values(created_at=NOW.replace(tzinfo=None)))


def test_guard_first_statement_rollback_and_noop(db_engine, db_sessions):
    sql = []
    def observe(conn, cursor, statement, parameters, context, many):
        sql.append(statement)
    event.listen(db_engine, "before_cursor_execute", observe)
    try:
        def operation(session):
            assert session.scalar(select(MutationGuard.revision)) == 1
            session.execute(insert(User), user_values())
            raise ValueError("business rejection")
        with pytest.raises(ValueError):
            write_transaction(db_sessions, operation)
        assert sql[0].startswith("UPDATE mutation_guard")
        with db_engine.connect() as conn:
            assert conn.execute(select(MutationGuard.revision)).scalar_one() == 0
            assert conn.execute(select(User)).first() is None
        assert write_transaction(db_sessions, lambda session: without_mutation("unchanged")) == "unchanged"
        with db_engine.connect() as conn:
            assert conn.execute(select(MutationGuard.revision)).scalar_one() == 0
    finally:
        event.remove(db_engine, "before_cursor_execute", observe)


def test_missing_guard_fails_closed(db_engine, db_sessions):
    with db_engine.begin() as conn:
        conn.execute(text("DELETE FROM mutation_guard"))
    called = []
    with pytest.raises(DataIntegrityError):
        write_transaction(db_sessions, lambda session: called.append(True))
    assert not called


def test_independent_writers_serialize(db_engine, db_sessions, barrier_factory):
    barrier = barrier_factory(2)
    def worker():
        barrier.wait()
        return write_transaction(db_sessions, lambda session: session.scalar(select(MutationGuard.revision)))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: worker(), range(2)))
    assert sorted(results) == [1, 2]


def test_lock_retry_recovers_using_a_fresh_transaction(db_engine, db_sessions):
    holder = db_engine.connect()
    transaction = holder.begin()
    holder.execute(update(MutationGuard).values(revision=MutationGuard.revision + 1))
    errors = []
    def release_on_error(context):
        errors.append(context.original_exception)
        transaction.rollback()
    event.listen(db_engine, "handle_error", release_on_error)
    try:
        result = write_transaction(db_sessions, lambda session: session.scalar(select(MutationGuard.revision)))
        assert result == 1
        assert len(errors) == 1
    finally:
        event.remove(db_engine, "handle_error", release_on_error)
        holder.close()


def test_lock_retry_exhaustion_is_bounded(db_engine, db_sessions):
    attempts = []
    def count(conn, cursor, statement, parameters, context, many):
        if statement.startswith("UPDATE mutation_guard"):
            attempts.append(statement)
    with db_engine.connect() as holder:
        holder.execute(update(MutationGuard).values(revision=MutationGuard.revision + 1))
        event.listen(db_engine, "before_cursor_execute", count)
        start = time.monotonic()
        try:
            with pytest.raises(StorageUnavailable):
                write_transaction(db_sessions, lambda session: pytest.fail("must not pass guard"), max_attempts=3)
            assert len(attempts) == 3
            assert time.monotonic() - start < 5
        finally:
            event.remove(db_engine, "before_cursor_execute", count)
            holder.rollback()


def test_failure_after_guard_rolls_back_everything(db_engine, db_sessions, database_fault):
    with (
        database_fault(
            lambda sql: sql.startswith("INSERT INTO users"),
            lambda: RuntimeError("injected"),
        ),
        pytest.raises(RuntimeError),
    ):
        write_transaction(
            db_sessions, lambda session: session.execute(insert(User), user_values())
        )
    with db_engine.connect() as conn:
        assert conn.execute(select(MutationGuard.revision)).scalar_one() == 0
        assert conn.execute(select(User)).first() is None


def test_integrity_and_business_conflicts_are_not_retried(populated):
    attempts = []
    def duplicate(session):
        attempts.append(True)
        session.execute(insert(User), user_values())
    with pytest.raises(IntegrityError):
        write_transaction(session_factory(populated), duplicate)
    assert len(attempts) == 1


def test_transient_failure_reexecutes_callback_after_rollback(db_engine, db_sessions, database_fault):
    class Deadlock(Exception):
        sqlstate = "40P01"
    failures = []
    sessions = []
    def fail_once(sql):
        if sql.startswith("INSERT INTO users") and not failures:
            failures.append(True)
            return True
        return False
    def operation(session):
        sessions.append(session)
        # Represents the caller's revalidation/read: repeated in a fresh transaction.
        assert session.scalar(select(MutationGuard.revision)) == 1
        session.execute(insert(User), user_values())
        return "committed"
    with database_fault(fail_once, lambda: DBAPIError("redacted", {}, Deadlock(), False)):
        assert write_transaction(db_sessions, operation) == "committed"
    assert len(sessions) == 2 and sessions[0] is not sessions[1]
    with db_engine.connect() as conn:
        assert conn.execute(select(MutationGuard.revision)).scalar_one() == 1
        assert len(conn.execute(select(User)).all()) == 1


def test_each_independent_connection_enforces_engine_settings(db_engine, independent_connections, database_settings):
    with independent_connections() as (first, second):
        if db_engine.dialect.name == "sqlite":
            assert first.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
            assert second.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
        else:
            assert first.exec_driver_sql("SHOW transaction_isolation").scalar_one() == "read committed"
            assert second.exec_driver_sql("SHOW transaction_isolation").scalar_one() == "read committed"
            for conn in (first, second):
                assert conn.exec_driver_sql(
                    "SELECT setting::int FROM pg_settings WHERE name='lock_timeout'"
                ).scalar_one() == database_settings.db_busy_timeout_ms


def test_restart_preserves_rows_and_changing_url_does_not_copy_data(populated, database_settings, tmp_path):
    populated.dispose()
    with populated.connect() as conn:
        assert conn.execute(select(SystemSettings.settings_version)).scalar_one() == 1
        assert conn.execute(select(AuthSession.expires_at)).scalar_one() == NOW + timedelta(hours=1)
    # A different target starts empty. SQLite remains a local isolated file even
    # in the PostgreSQL run; no source-to-target data migration is performed.
    target = database_settings.model_copy(update={"database_url": __import__("pydantic").SecretStr(
        "sqlite+pysqlite:///" + (tmp_path / "different.db").as_posix())})
    different = create_database_engine(target)
    try:
        assert inspect(different).get_table_names() == []
        migrate(different)
        with different.connect() as conn:
            assert conn.execute(select(SystemSettings)).first() is None
    finally:
        different.dispose()


def test_upgrade_is_idempotent_and_downgrade_disposable_only(db_engine):
    migrate(db_engine)
    with db_engine.begin() as conn:
        config = migration_config(conn)
        command.downgrade(config, "base")
        command.upgrade(config, "head")
        assert conn.execute(select(MutationGuard)).one() == (1, 0, None)


@pytest.mark.parametrize("state", ["40P01", "40001", "55P03", "23505"])
def test_postgres_retry_classification(state):
    class DriverError(Exception):
        sqlstate = state
    error = DBAPIError("redacted", {}, DriverError(), False)
    assert transient_lock_error(error) == (state != "23505")


@pytest.mark.parametrize("url", ["postgresql+psycopg://u:secret@localhost/production", "sqlite:///prod.db", ""])
def test_fixture_refuses_non_test_database(url):
    with pytest.raises(ValueError, match="dedicated"):
        require_test_postgres(url)
