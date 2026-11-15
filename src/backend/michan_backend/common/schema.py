"""Single explicit schema compatibility boundary. Never repairs on reads."""

from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from .db import DataIntegrityError
from .errors import Problem

SCHEMA_HEAD = "0001_identity_settings"
REQUIRED_TABLES = {
    "mutation_guard",
    "users",
    "auth_sessions",
    "system_settings",
    "gateway_sync_state",
    "alembic_version",
}


def check_schema(session: Session) -> None:
    """Require the expected migration head and tables without repairing storage."""
    if not REQUIRED_TABLES.issubset(inspect(session.connection()).get_table_names()):
        raise DataIntegrityError()

    if session.execute(
        text("SELECT version_num FROM alembic_version")
    ).scalars().all() != [SCHEMA_HEAD]:
        raise Problem("CONFIGURATION_ERROR")
