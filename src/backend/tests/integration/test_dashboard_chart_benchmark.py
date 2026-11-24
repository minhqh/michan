"""Opt-in PostgreSQL benchmark using disposable schemas and production read paths.

Run with CHART_BENCHMARK=1, CHART_BENCHMARK_REPORT=<output JSON>, and the normal
dedicated PostgreSQL test database variables. No existing schema is modified.
"""

import json
import os
from datetime import timedelta
from pathlib import Path
from statistics import median
from time import perf_counter

import pytest
from sqlalchemy import String, bindparam, insert, select, text, update

from michan_backend.common.db import MutationGuard
from michan_backend.dashboard.canonical import canonical
from michan_backend.dashboard.chart_repository import chart_parameters, chart_statement
from michan_backend.dashboard.chart_schemas import chart_query
from michan_backend.dashboard.models import SensorEvent, SensorEventQuantity
from michan_backend.dashboard.repository import readiness
from michan_backend.dashboard.responses import numeric_json, stamp
from michan_backend.identity.security import token_digest
from tests.auth_support import PASSWORD
from tests.dashboard_support import event

pytestmark = pytest.mark.skipif(os.environ.get("CHART_BENCHMARK") != "1", reason="Opt-in PostgreSQL benchmark")


def seed_dataset(dashboard, clock, engine):
    """Seed seven days at 30-second intervals for DHT11, LDR and REED."""
    total = 7 * 24 * 60 * 2
    start = clock.utcnow() - timedelta(days=7)
    events, quantities = [], []
    revision = 0
    for sensor, kind in [("dht-01", "DHT11"), ("ldr-01", "LDR"), ("reed-01", "REED")]:
        for index in range(total):
            revision += 1
            measured = start + timedelta(seconds=index * 30)
            key = f"benchmark-{sensor}-{index:05d}"
            domains = ({"temperature": "25.12345678901234567890123456789", "humidity": "55"}
                       if kind == "DHT11" else {"light": str(index % 1024)}
                       if kind == "LDR" else {"door_open": str(index % 2)})
            valid = 0
            for quantity, value in domains.items():
                invalid = (quantity == "temperature" and index % 17 == 0) or (quantity == "light" and index % 23 == 0)
                missing = quantity == "humidity" and index % 19 == 0
                quality = "INVALID" if invalid else "MISSING" if missing else "VALID"
                valid += quality == "VALID"
                quantities.append({"gateway_id": "test-gateway", "event_id": key,
                    "quantity": quantity, "value_text": value if quality == "VALID" else None,
                    "quality": quality, "reason": "OUT_OF_RANGE" if invalid else "MISSING" if missing else None})
            packet = event(clock, key, sensor_id=sensor, measured_at=stamp(measured), measurements=domains, is_replay=True)
            events.append({"gateway_id": "test-gateway", "event_id": key, "sensor_id": sensor,
                "measured_at": measured, "received_at": clock.utcnow(), "is_replay": True,
                "ingest_revision": revision, "comparison_version": 1, "canonical_content": canonical(packet),
                "quality_summary": "VALID" if valid == len(domains) else "PARTIAL" if valid else "ALL_INVALID"})
    with engine.begin() as connection:
        for index in range(0, len(events), 2000):
            connection.execute(insert(SensorEvent), events[index:index + 2000])
        for index in range(0, len(quantities), 2000):
            connection.execute(insert(SensorEventQuantity), quantities[index:index + 2000])
        connection.execute(update(MutationGuard).values(revision=revision))
        connection.execute(text("ANALYZE sensor_events"))
        connection.execute(text("ANALYZE sensor_event_quantities"))
    return {"events": len(events), "quantities": len(quantities), "events_per_sensor": total,
            "days": 7, "cadence_seconds": 30, "synthetic": True}


def explain(connection, statement):
    sql = str(statement.compile(dialect=connection.dialect, compile_kwargs={"literal_binds": True}))
    return connection.exec_driver_sql("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql).scalar_one()[0]


def nodes(plan):
    yield {key: plan[key] for key in ("Node Type", "Index Name", "Relation Name", "Actual Rows",
                                    "Actual Loops", "Shared Hit Blocks", "Shared Read Blocks",
                                    "Sort Method", "Sort Space Used", "Sort Space Type") if key in plan}
    for child in plan.get("Plans", []):
        yield from nodes(child)


def test_postgres_chart_benchmark(auth_app, dashboard, fake_clock, db_engine, db_sessions):
    assert db_engine.dialect.name == "postgresql", "Benchmark requires real PostgreSQL"
    report_path = Path(os.environ["CHART_BENCHMARK_REPORT"])
    dataset = seed_dataset(dashboard, fake_clock, db_engine)
    digest = token_digest(auth_app.state.identity.login("Minh", PASSWORD).access_token)
    report = {"dataset": dataset, "results": [], "notes": [
        "Synthetic fixture bulk-loaded into the test's new disposable schema; production tables untouched.",
        "Service timing includes authorization, readiness, SQL, DTO/projection and exact JSON serialization.",
        "History baseline fetches all matching events with production signed cursors and page_size=1000.",
        "EXPLAIN timings are server execution only; baseline event SELECT excludes quantity lookup and HTTP.",
        "Medians use three measured runs after one warmup; no index or planner settings changed.",
        "Application lifespan is not started: no background scheduler competes with this service benchmark.",
    ]}
    with db_engine.connect() as connection:
        report["postgres_version"] = connection.exec_driver_sql("SHOW server_version").scalar_one()
    for sensor_id in ("dht-01", "ldr-01"):
        for hours, count in [(24, 13), (168, 15)]:
            params = {"from": stamp(fake_clock.utcnow() - timedelta(hours=hours)), "to": stamp(fake_clock.utcnow()),
                      "sensor_id": sensor_id, "point_count": str(count)}
            query = chart_query(params.items())
            with db_sessions() as session:
                _, catalog, _ = readiness(session, "test-gateway")
                sensor = next(item for item in catalog["sensors"] if item["sensor_id"] == sensor_id)
                statement = chart_statement("postgresql").element.bindparams(
                    bindparam("quantities", type_=String(), expanding=True)
                ).bindparams(**chart_parameters(query, sensor))
                chart_plan = explain(session.connection(), statement)
                events = SensorEvent.__table__
                raw = select(events).where(events.c.sensor_id == sensor_id,
                    events.c.measured_at >= query["from"], events.c.measured_at < query["to"]
                ).order_by(events.c.measured_at, events.c.gateway_id, events.c.event_id)
                raw_plan = explain(session.connection(), raw)
                first_page_plan = explain(session.connection(), raw.limit(1001))
            chart_times, history_times = [], []
            for repetition in range(4):
                start = perf_counter()
                chart_bytes = len(numeric_json(dashboard.chart(params.items(), digest=digest)).encode())
                chart_elapsed = (perf_counter() - start) * 1000
                start = perf_counter()
                history_params = {key: value for key, value in params.items() if key != "point_count"}
                history_params["page_size"] = "1000"
                pages, history_bytes, history_count = 0, 0, 0
                while True:
                    page = dashboard.history(history_params.items(), digest=digest)
                    pages += 1
                    history_bytes += len(numeric_json(page).encode())
                    history_count += len(page["items"])
                    if page["next_continuation"] is None:
                        break
                    history_params = {"continuation": page["next_continuation"]}
                history_elapsed = (perf_counter() - start) * 1000
                if repetition:
                    chart_times.append(chart_elapsed)
                    history_times.append(history_elapsed)
            result = {"sensor_id": sensor_id, "hours": hours, "point_count": count,
                "history_events": history_count, "history_pages": pages, "history_json_bytes": history_bytes,
                "chart_json_bytes": chart_bytes, "chart_service_median_ms": median(chart_times),
                "history_service_median_ms": median(history_times), "chart_service_runs_ms": chart_times,
                "history_service_runs_ms": history_times,
                "chart_plan": chart_plan, "raw_event_plan": raw_plan, "first_event_page_plan": first_page_plan,
                "chart_plan_nodes": list(nodes(chart_plan["Plan"])),
                "raw_event_plan_nodes": list(nodes(raw_plan["Plan"]))}
            report["results"].append(result)
            report_path.parent.mkdir(parents=True, exist_ok=True)
            report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
            assert chart_bytes < history_bytes / 10
            assert history_count == hours * 120
            print(json.dumps({key: value for key, value in result.items() if "plan" not in key}))
