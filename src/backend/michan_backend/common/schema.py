"""Single explicit schema compatibility boundary. Never repairs on reads."""

from sqlalchemy import inspect, text

from .db import DataIntegrityError
from .errors import Problem

SCHEMA_HEAD = "0002_dashboard"
REQUIRED_TABLES = {
    "mutation_guard",
    "users",
    "auth_sessions",
    "system_settings",
    "gateway_sync_state",
    "alembic_version",
    "dashboard_catalog",
    "dashboard_gateways",
    "dashboard_devices",
    "dashboard_sensors",
    "dashboard_quantity_definitions",
    "sensor_events",
    "sensor_event_quantities",
    "sensor_quantity_current",
    "telemetry_diagnostics",
    "device_confirmed_observations",
    "gateway_last_seen",
}


def check_schema(session):
    if not REQUIRED_TABLES.issubset(inspect(session.connection()).get_table_names()):
        raise DataIntegrityError()
    if session.execute(
        text("SELECT version_num FROM alembic_version")
    ).scalars().all() != [SCHEMA_HEAD]:
        raise Problem("CONFIGURATION_ERROR")
