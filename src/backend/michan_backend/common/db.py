"""Portable database primitives. A write callback must revalidate under the guard."""
import re
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from psycopg import Connection as PostgresConnection
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Integer,
    MetaData,
    create_engine,
    event,
    update,
)
from sqlalchemy.engine import Dialect, Engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.pool import ConnectionPoolEntry
from sqlalchemy.types import TypeDecorator

from .config import Settings

NAMING = {
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Shared declarative metadata with stable names for database constraints."""
    metadata = MetaData(naming_convention=NAMING)


class UTCDateTime(TypeDecorator):
    """Persist UTC-naive on both engines, expose only UTC-aware Python values."""
    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        """Reject naive datetimes and store UTC values without timezone metadata."""
        if value is None:
            return None

        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("An aware datetime is required")

        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        """Restore UTC timezone information on values loaded from persistence."""
        return None if value is None else value.replace(tzinfo=UTC)

    def result_processor(self, dialect: Dialect, coltype: object) -> Callable[[Any], datetime | None] | None:
        """Wrap SQLite decoding with strict persisted timestamp validation."""
        convert = super().result_processor(dialect, coltype)
        if dialect.name != "sqlite":
            return convert

        def decode_sqlite(value: str | None) -> datetime | None:
            # Check the original text before SQLite's permissive datetime parser
            # discards date-only precision or the UTC decorator replaces an offset.
            # sqlite3 and SQLAlchemy historically write naive seconds with an
            # optional fraction of up to six digits.
            """Reject corrupt SQLite timestamp text before the driver normalizes it."""
            if value is not None and (
                not isinstance(value, str)
                or re.fullmatch(
                    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?",
                    value,
                ) is None
            ):
                raise DataIntegrityError()

            try:
                return convert(value)
            except (ValueError, TypeError, OverflowError):
                raise DataIntegrityError() from None

        return decode_sqlite


class MutationGuard(Base):
    """Singleton row serializing business mutations across database transactions."""
    __tablename__ = "mutation_guard"
    __table_args__ = (
        CheckConstraint("guard_id = 1", name="singleton"),
        CheckConstraint("revision >= 0", name="revision_nonnegative"),
    )

    guard_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    revision: Mapped[int] = mapped_column(BigInteger, nullable=False)
    initialized_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class StorageUnavailable(Exception):
    """A transient storage failure exhausted the configured retry budget."""
    def __init__(self) -> None:
        """Expose a fixed safe message instead of a database-driver failure."""
        super().__init__("Storage is unavailable")


class DataIntegrityError(Exception):
    """Required persistent state is missing, corrupt or internally inconsistent."""
    def __init__(self) -> None:
        """Expose a fixed integrity message without including persistent row contents."""
        super().__init__("Required persistent data is missing or invalid")


def create_database_engine(settings: Settings) -> Engine:
    """Create a redacted engine with bounded lock waits and enforced constraints."""
    url = settings.database_url.get_secret_value()
    options = {"hide_parameters": True, "echo": False}
    if url.startswith("sqlite+pysqlite:"):
        options["connect_args"] = {
            "autocommit": False,
            "check_same_thread": False,
            "timeout": settings.db_busy_timeout_ms / 1000,
        }
    else:
        options["isolation_level"] = "READ COMMITTED"
        options["connect_args"] = {
            "connect_timeout": max(1, (settings.db_busy_timeout_ms + 999) // 1000),
        }

    engine = create_engine(url, **options)
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection: sqlite3.Connection, record: ConnectionPoolEntry) -> None:
            """Enable SQLite foreign keys outside the connection's active transaction."""
            old = connection.autocommit
            connection.autocommit = True
            try:
                cursor = connection.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.close()
            finally:
                connection.autocommit = old
    else:
        @event.listens_for(engine, "connect")
        def configure_postgres(connection: PostgresConnection, record: ConnectionPoolEntry) -> None:
            # Preserve libpq PGOPTIONS (e.g. an isolated test search_path).
            # Enforce our timeout separately, without replacing connection options.
            """Set the PostgreSQL lock timeout while preserving existing session options."""
            old = connection.autocommit
            connection.autocommit = True
            try:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT set_config('lock_timeout', %s, false)",
                        (str(settings.db_busy_timeout_ms),)
                    )
            finally:
                connection.autocommit = old

    return engine


def session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create non-expiring sessions so committed results remain readable after close."""
    return sessionmaker(engine, expire_on_commit=False)


def transient_lock_error(error: DBAPIError) -> bool:
    """Identify only the SQLite and PostgreSQL lock failures eligible for retry."""
    original = error.orig
    sqlite_code = getattr(original, "sqlite_errorcode", None)
    if sqlite_code is not None:
        return (sqlite_code & 0xFF) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)

    return getattr(original, "sqlstate", None) in {"40P01", "40001", "55P03"}


class _NoMutation(Exception):
    """Carry a successful result through rollback of a guarded no-op transaction."""
    def __init__(self, result: Any) -> None:
        """Retain the successful result for return after the transaction rolls back."""
        self.result = result


def without_mutation[T](result: T) -> T:
    """Return a successful no-op via rollback, including the guard increment."""
    raise _NoMutation(result)


def write_transaction[T](
    factory: sessionmaker[Session],
    operation: Callable[[Session], T],
    *,
    max_attempts: int = 3
) -> T:
    """Retry the entire fresh transaction, never a partially executed statement.

    Callbacks must revalidate session/role/version on every invocation and must
    not send network requests. Authentication read sessions are never accepted.
    """
    if max_attempts < 1:
        raise ValueError("max_attempts must be positive")

    for attempt in range(max_attempts):
        try:
            with factory() as session, session.begin():
                result = session.execute(
                    update(MutationGuard).where(MutationGuard.guard_id == 1)
                    .values(revision=MutationGuard.revision + 1)
                )
                if result.rowcount != 1:
                    raise DataIntegrityError()

                result = operation(session)

            # Commit has completed. Never publish a rolled-back transaction.
            from .changes import publish_committed
            publish_committed(session)

            return result
        except _NoMutation as no_op:
            return no_op.result
        except DBAPIError as error:
            if transient_lock_error(error):
                if attempt + 1 < max_attempts:
                    continue

                raise StorageUnavailable() from None

            raise

    raise AssertionError("Unreachable")
