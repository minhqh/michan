import json
import os
import re
import subprocess
import sys
from pathlib import Path

from sqlalchemy import text

from tests.dashboard_support import event
from tests.integration.test_process_restart import HIDDEN


def test_independent_process_restart(dashboard, database_settings, db_engine, accounts, fake_clock):
    env = {
        **os.environ,
        "DATABASE_URL": database_settings.database_url.get_secret_value(),
        "GATEWAY_ID": "test-gateway",
        "CORS_ORIGINS": json.dumps(database_settings.cors_origins),
        "WEB_CONCURRENCY": "1",
        "UVICORN_WORKERS": "1",
    }
    if db_engine.dialect.name == "postgresql":
        with db_engine.connect() as c:
            schema = c.scalar(text("SELECT current_schema()"))
        assert re.fullmatch("michan_test_[0-9a-f]{32}", schema)
        env["PGOPTIONS"] = f"-c search_path={schema}"

    def run(value):
        result = subprocess.run(
            [sys.executable, "-B", "-m", "tests.fakes.dashboard_process"],
            cwd=Path(__file__).resolve().parents[2],
            env=env,
            input=json.dumps(value),
            check=False, capture_output=True,
            text=True,
            timeout=60,
            creationflags=HIDDEN,
        )
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    first = run({"phase": "first", "subject": accounts["home"]})
    second = run(
        {
            "phase": "second",
            "subject": accounts["home"],
            "cursor": first["history"]["next_continuation"],
        }
    )
    assert first["result"]["disposition"] == "ACCEPTED"
    assert second["result"]["disposition"] == "DUPLICATE"
    assert first["result"]["event"] == second["result"]["event"]
    assert first["count"] == second["count"] == 2
    assert {row["kind"] for row in second["diagnostics"]} == {
        "EVENT_ID_CONFLICT",
        "QUALITY_ERROR",
    }
    assert first["diagnostics"] == [
        row for row in second["diagnostics"] if row["kind"] == "QUALITY_ERROR"
    ]
    assert first["devices"] == second["devices"]
    assert [row["event_id"] for row in first["history"]["items"]] == ["initial"]
    assert [row["event_id"] for row in second["history"]["items"]] == ["all-null"]
    assert first["history"]["query"] == second["history"]["query"]
    assert second["history"]["next_continuation"] is None
    assert second["history"]["items"][0]["quality_summary"] == "ALL_INVALID"
    connection = second["gateways"]["items"][0]["connection"]
    assert connection["status"] == "UNKNOWN" and connection["observed_at"] is None
    assert (
        connection["last_seen"]
        == first["gateways"]["items"][0]["connection"]["last_seen"]
    )
    a = first["latest"]["items"][0]["quantities"]["temperature"]
    b = second["latest"]["items"][0]["quantities"]["temperature"]
    assert a["source"] == b["source"] and a["error"] == b["error"]
    assert a["freshness"] == "FRESH" and b["freshness"] == "STALE"

    fake_clock.advance(wall_seconds=61)
    sample = event(fake_clock, "next-sample")
    assert dashboard.ingest(sample)["disposition"] == "ACCEPTED"
    latest = dashboard.trusted_latest()["items"][0]["quantities"]["temperature"]
    assert latest["source"]["event_id"] == sample["event_id"]
