"""Single explicit schema compatibility boundary. Never repairs on reads."""

from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from .db import DataIntegrityError
from .errors import Problem

SCHEMA_HEAD = "0002_dashboard"
REQUIRED_TABLES = {
    "alembic_version",
    "auth_sessions",
    "dashboard_catalog",
    "dashboard_devices",
    "dashboard_gateways",
    "dashboard_quantity_definitions",
    "dashboard_sensors",
    "device_confirmed_observations",
    "gateway_last_seen",
    "gateway_sync_state",
    "mutation_guard",
    "sensor_event_quantities",
    "sensor_events",
    "sensor_quantity_current",
    "system_settings",
    "telemetry_diagnostics",
    "users",
}


def check_schema(session: Session) -> None:
    """Require the expected migration head and tables without repairing storage."""
    if not REQUIRED_TABLES.issubset(inspect(session.connection()).get_table_names()):
        raise DataIntegrityError()

    if session.execute(
        text("SELECT version_num FROM alembic_version")
    ).scalars().all() != [SCHEMA_HEAD]:
        raise Problem("CONFIGURATION_ERROR")
