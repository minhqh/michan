"""Independent process oracle. DRAFT-MOCK only; never opens a network ingress."""

import json
import sys
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from michan_backend.common.config import Settings
from michan_backend.common.db import create_database_engine
from michan_backend.dashboard import models
from michan_backend.main import create_app
from tests.auth_support import bearer, login
from tests.dashboard_support import event
from tests.fakes.clock import FakeClock


def main():
    args = json.load(sys.stdin)
    settings = Settings(_env_file=None)
    engine = create_database_engine(settings)
    try:
        clock = FakeClock()
        app = create_app(settings, engine=engine, clock=clock)
        svc = app.state.dashboard
        payload = event(
            clock,
            "all-null",
            measured_at=(clock.utcnow() - timedelta(seconds=1)).isoformat(),
            measurements={},
        )
        if args["phase"] == "first":
            svc.record_connection("test-gateway", "ONLINE", clock.utcnow())
            svc.record_confirmed(
                {
                    "device_id": "servo-01",
                    "state": "OPEN",
                    "observed_at": clock.utcnow(),
                    "last_command_id": "mock-command",
                    "manual_override_until": clock.utcnow() + timedelta(seconds=60),
                    "source_revision": 1,
                    "source_kind": "DRAFT_MOCK",
                }
            )
            assert (
                svc.ingest(
                    event(
                        clock,
                        "initial",
                        measured_at=(clock.utcnow() - timedelta(seconds=2)).isoformat(),
                    )
                )["disposition"]
                == "ACCEPTED"
            )
            result = svc.ingest(payload)
            params = {"page_size": "1"}
        else:
            clock.advance(wall_seconds=60)
            result = svc.ingest(payload)
            conflict = svc.ingest(dict(payload, measurements={"temperature": 25}))
            assert conflict["disposition"] == "EVENT_ID_CONFLICT"
            params = {"continuation": args["cursor"]}
        with TestClient(app) as client:
            credentials = login(client, "Nhà")
            assert credentials["user"]["user_id"] == args["subject"]
            headers = bearer(credentials["access_token"])
            page = client.get("/api/v1/sensor-logs", params=params, headers=headers)
            assert page.status_code == 200
            history = page.json()
            assert client.post("/api/v1/auth/logout", headers=headers).status_code == 204
        with engine.connect() as c:
            count = c.scalar(select(func.count()).select_from(models.SensorEvent.__table__))
            diagnostics = [
                dict(row)
                for row in c.execute(
                    select(models.TelemetryDiagnostic.__table__).order_by(models.TelemetryDiagnostic.__table__.c.attempt_id)
                ).mappings()
            ]
        json.dump(
            {
                "result": result,
                "history": history,
                "latest": svc.trusted_latest(),
                "gateways": svc.trusted_gateways(),
                "devices": svc.trusted_devices(),
                "count": count,
                "diagnostics": diagnostics,
            },
            sys.stdout,
            default=str,
        )
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
