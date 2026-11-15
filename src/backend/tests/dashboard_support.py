"""Product fixtures shared by dashboard unit and real-database tests."""

import json
from copy import deepcopy
from pathlib import Path

from sqlalchemy import select

CONTRACTS = Path(__file__).resolve().parents[1] / "contracts"


def manifest():
    value = json.loads(
        (CONTRACTS / "examples/dashboard-provisioning.mock.json").read_bytes()
    )
    value["gateway"]["gateway_id"] = "test-gateway"
    for item in value["devices"] + value["sensors"]:
        item["gateway_id"] = "test-gateway"
    return value


def event(clock, event_id="event-1", **changes):
    value = {
        "schema_version": 1,
        "gateway_id": "test-gateway",
        "sensor_id": "dht-01",
        "event_id": event_id,
        "measured_at": clock.utcnow().isoformat(),
        "is_replay": False,
        "measurements": {"temperature": 25, "humidity": 50},
    }
    value.update(deepcopy(changes))
    return value


def dashboard_state(engine):
    from michan_backend.dashboard.models import TABLES

    with engine.connect() as connection:
        return {
            table.name: sorted(connection.execute(select(table)).all(), key=repr)
            for table in TABLES
        }


def service(sessions, clock, settings):
    from michan_backend.dashboard.service import DashboardService

    return DashboardService(sessions, clock, settings)
