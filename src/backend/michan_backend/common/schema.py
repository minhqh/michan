"""Single explicit schema compatibility boundary. Never repairs on reads."""

from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from .db import DataIntegrityError
from .errors import Problem

SCHEMA_HEAD = "0005_recommender"
REQUIRED_TABLES = {
    "recommendation_rules",
    "voice_requests",
    "suggestions",
    "alerts",
    "alarm_outputs",
    "flow_watermarks",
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
    "commands",
    "device_controls",
    "command_dispatches",
    "command_evidence",
    "command_reconciliations",
    "command_diagnostics",
    "led_alert_observations",
}


def check_schema(session: Session) -> None:
    """Require the expected migration head and tables without repairing storage."""
    if not REQUIRED_TABLES.issubset(inspect(session.connection()).get_table_names()):
        raise DataIntegrityError()

    if session.execute(
        text("SELECT version_num FROM alembic_version")
    ).scalars().all() != [SCHEMA_HEAD]:
        raise Problem("CONFIGURATION_ERROR")
