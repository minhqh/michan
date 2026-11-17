"""Authorized HTTP reads against one damaged component per case."""

from contextlib import contextmanager
from datetime import timedelta

import pytest
from sqlalchemy import delete, select, text, update
from sqlalchemy import event as sa_event
from sqlalchemy.exc import DataError, OperationalError

from michan_backend.common.db import DataIntegrityError, UTCDateTime
from michan_backend.dashboard import models, repository
from michan_backend.dashboard.ports import ConnectionObservationUnavailable
from michan_backend.system_settings.models import GatewaySyncState, SystemSettings
from tests.auth_support import bearer, login
from tests.contract.test_auth_api import validate_response
from tests.dashboard_support import event

PATHS = ("/api/v1/gateways", "/api/v1/devices", "/api/v1/sensors/latest", "/api/v1/sensor-logs")
ORIGIN = "http://localhost:5173"


def check_faults(client, headers, code, status=503):
    for path in PATHS:
        response = client.get(path, headers=headers)
        assert response.status_code == status, (path, response.text)
        assert response.json()["code"] == code
        validate_response(response, "Problem")
        assert response.headers["content-type"].startswith("application/problem+json")
        assert response.headers["access-control-allow-origin"] == ORIGIN
        assert all(value not in response.text for value in ("private-detail", headers["Authorization"][7:], "SELECT "))


@pytest.fixture
def headers(auth_client):
    return {**bearer(login(auth_client)["access_token"]), "Origin": ORIGIN}


@pytest.fixture
def read_only(db_engine):
    def inspect_sql(conn, cursor, statement, parameters, context, executemany):
        assert statement.lstrip().split(None, 1)[0].upper() not in {
            "INSERT", "UPDATE", "DELETE", "CREATE", "ALTER", "DROP", "REPLACE",
        }

    @contextmanager
    def verify():
        sa_event.listen(db_engine, "before_cursor_execute", inspect_sql)
        try:
            yield
        finally:
            sa_event.remove(db_engine, "before_cursor_execute", inspect_sql)
    return verify


def test_healthy_absence(auth_client, auth_app, dashboard, headers, fake_clock, monkeypatch):
    def connection():
        response = auth_client.get(PATHS[0], headers=headers)
        assert response.status_code == 200
        return response.json()["items"][0]["connection"]

    assert connection() == {"status": "UNKNOWN", "observed_at": None, "last_seen": None}
    service = auth_app.state.dashboard
    service.record_connection("test-gateway", "ONLINE", fake_clock.utcnow())
    last_seen = connection()["last_seen"]
    assert last_seen

    def unavailable(gateway_id):
        raise ConnectionObservationUnavailable()

    monkeypatch.setattr(service.connections, "snapshot", unavailable)
    assert connection() == {"status": "UNKNOWN", "observed_at": None, "last_seen": last_seen}
    latest = auth_client.get(PATHS[2], params={"sensor_id": "dht-01"}, headers=headers)
    assert latest.status_code == 200
    for q in latest.json()["items"][0]["quantities"].values():
        assert q["value"] is None and q["source"] is None and q["freshness"] == "NO_DATA"
    for path in PATHS[1:]:
        empty = auth_client.get(path, params={"gateway_id": "absent"}, headers=headers)
        assert empty.status_code == 200 and empty.json()["items"] == []


@pytest.mark.parametrize("missing_marker", [False, True], ids=["unprovisioned", "missing-marker"])
def test_catalog_setup(auth_client, headers, db_engine, missing_marker, read_only):
    if missing_marker:
        with db_engine.begin() as conn:
            conn.execute(delete(models.DashboardCatalog))
    with read_only():
        check_faults(auth_client, headers, "DATA_INTEGRITY_ERROR" if missing_marker else "SETUP_REQUIRED")


def test_initialized_settings_missing(auth_client, dashboard, db_engine, headers, read_only):
    with db_engine.begin() as conn:
        conn.execute(delete(GatewaySyncState))
        conn.execute(delete(SystemSettings))
    with read_only():
        check_faults(auth_client, headers, "DATA_INTEGRITY_ERROR")


@pytest.mark.parametrize("statement,code", [
    (text("DROP TABLE telemetry_diagnostics"), "DATA_INTEGRITY_ERROR"),
    (update(models.DashboardCatalog).values(cursor_key=b"short"), "DATA_INTEGRITY_ERROR"),
    (delete(GatewaySyncState), "DATA_INTEGRITY_ERROR"),
    (update(GatewaySyncState).values(desired_gateway_version=2), "DATA_INTEGRITY_ERROR"),
    (text("UPDATE alembic_version SET version_num='incompatible'"), "CONFIGURATION_ERROR"),
    (update(GatewaySyncState).values(gateway_id="other"), "CONFIGURATION_ERROR"),
    (update(models.SensorEventQuantity).where(models.SensorEventQuantity.quantity == "temperature")
     .values(value_text="private-detail"), "DATA_INTEGRITY_ERROR"),
    (update(models.SensorEventQuantity).where(models.SensorEventQuantity.quantity == "humidity")
     .values(reason="private-detail"), "DATA_INTEGRITY_ERROR"),
    (update(models.SensorQuantityCurrent).where(models.SensorQuantityCurrent.quantity == "humidity",
                                               models.SensorQuantityCurrent.sensor_id == "dht-01")
     .values(current_gateway_id="test-gateway", current_event_id="event-1"), "DATA_INTEGRITY_ERROR"),
], ids=["missing-table", "short-key", "missing-settings-sync", "invalid-settings", "head",
        "gateway-mismatch", "measurement", "quality", "current-reference"])
def test_damaged_storage(auth_client, dashboard, headers, db_engine, fake_clock, statement, code, read_only):
    assert dashboard.ingest(event(fake_clock, measurements={"temperature": 25}))["disposition"] == "ACCEPTED"
    with db_engine.begin() as conn:
        conn.execute(statement)
    with read_only():
        check_faults(auth_client, headers, code)


@pytest.mark.parametrize("fragment,error,code,status", [
    ("FROM mutation_guard LEFT OUTER JOIN system_settings", OperationalError, "STORAGE_UNAVAILABLE", 503),
    ("FROM dashboard_catalog", OperationalError, "STORAGE_UNAVAILABLE", 503),
    ("FROM dashboard_catalog", RuntimeError, "INTERNAL_ERROR", 500),
])
def test_read_fault(auth_client, dashboard, headers, database_fault, fragment, error, code, status):
    def failure():
        if error is OperationalError:
            return OperationalError("private-detail", {}, OSError("disk unavailable"))
        return error("private-detail")

    with database_fault(lambda sql: fragment in sql, failure):
        check_faults(auth_client, headers, code, status)


def test_connection_unavailable(auth_client, dashboard, headers, db_engine):
    def offline(*args):
        raise OperationalError("private-detail", {}, OSError("connection refused"))

    sa_event.listen(db_engine, "checkout", offline)
    try:
        check_faults(auth_client, headers, "STORAGE_UNAVAILABLE")
    finally:
        sa_event.remove(db_engine, "checkout", offline)


# Each case damages one field only. History's malformed measured_at deliberately
# sorts inside the explicit range, so the test exercises decoding, not exclusion.
TIMESTAMP_READS = [
    pytest.param(path, "dashboard_catalog", "provisioned_at", None,
                 id=f"catalog-{path.rsplit('/', 1)[-1]}")
    for path in PATHS
] + [
    pytest.param(PATHS[0], "gateway_last_seen", "last_seen", None, id="last-seen"),
    *[pytest.param(PATHS[1], "device_confirmed_observations", field, None, id=field)
      for field in ("observed_at", "manual_override_until")],
    *[pytest.param(PATHS[2], "sensor_events", field, source, id=f"latest-{source}-{field}")
      for source in ("valid", "error") for field in ("measured_at", "received_at")],
    *[pytest.param(PATHS[3], "sensor_events", field, "valid", id=f"history-{field}")
      for field in ("measured_at", "received_at")],
]
HISTORY_RANGE = {"from": "2026-11-09T00:00:00Z", "to": "2026-11-11T00:00:00Z"}


@pytest.fixture
def timestamp_data(dashboard, fake_clock):
    now = fake_clock.utcnow()
    dashboard.record_connection("test-gateway", "ONLINE", now)
    assert dashboard.record_confirmed({
        "device_id": "servo-01", "state": "OPEN", "observed_at": now,
        "last_command_id": "cmd-1", "manual_override_until": now + timedelta(seconds=10),
        "source_revision": 1, "source_kind": "DRAFT_MOCK",
    }) == "RECORDED"
    assert dashboard.ingest(event(fake_clock, "valid"))["disposition"] == "ACCEPTED"
    fake_clock.advance(wall_seconds=1)
    assert dashboard.ingest(event(fake_clock, "error", measurements={}))["disposition"] == "ACCEPTED"


def timestamp_sql(table, field, source):
    # Identifiers come only from the static matrix above, never from HTTP input.
    where = " WHERE event_id = :source" if source else ""
    return text(f"UPDATE {table} SET {field} = :value{where}")


def raw_timestamp(engine, table, field, source):
    where = " WHERE event_id = :source" if source else ""
    with engine.connect() as connection:
        return connection.execute(
            text(f"SELECT {field} FROM {table}{where}"), {"source": source}
        ).scalar_one()


def check_timestamp_response(client, headers, path, code="DATA_INTEGRITY_ERROR", status=503):
    response = client.get(path, headers=headers, params=HISTORY_RANGE if path == PATHS[3] else {})
    assert response.status_code == status, (path, response.text)
    assert response.json()["code"] == code
    validate_response(response, "Problem")
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert all(secret not in response.text for secret in (
        "broken-date", "private-detail", "SELECT ", "sensor_events", "Traceback",
        headers["Authorization"][7:],
    ))


@pytest.fixture
def timestamp_decoder(db_engine, monkeypatch):
    def inject(marker, error):
        calls = []
        original = UTCDateTime._cached_result_processor

        def result_processor(self, dialect, coltype):
            convert = original(self, dialect, coltype)

            def decode(value):
                result = convert(value)
                if result == marker:
                    calls.append(dialect.name)
                    raise error("private-detail")
                return result

            return decode

        # SQLAlchemy caches bound conversion functions during fixture seeding.
        # Wrap the cached result processor, then rebuild statement result metadata.
        # Real SQL, DBAPI fetches, and all unmarked timestamp conversions still run.
        monkeypatch.setattr(UTCDateTime, "_cached_result_processor", result_processor)
        db_engine.clear_compiled_cache()
        return calls

    return inject


@pytest.mark.parametrize("path,table,field,source", TIMESTAMP_READS)
def test_malformed_stored_timestamp_http(
    auth_client, headers, timestamp_data, db_engine, read_only, path, table, field, source,
):
    bad = "2026-11-10 broken-date" if field == "measured_at" else "broken-date"
    if db_engine.dialect.name == "postgresql":
        # PostgreSQL rejects this text at write time; do not claim persisted corruption.
        before = raw_timestamp(db_engine, table, field, source)
        with pytest.raises(DataError) as caught, db_engine.begin() as connection:
            connection.execute(timestamp_sql(table, field, source), {"value": bad, "source": source})
        assert caught.value.orig.sqlstate.startswith("22")
        assert raw_timestamp(db_engine, table, field, source) == before
        with read_only():
            response = auth_client.get(path, headers=headers, params=HISTORY_RANGE if path == PATHS[3] else {})
        assert response.status_code == 200
        return
    with db_engine.begin() as connection:
        connection.execute(timestamp_sql(table, field, source), {"value": bad, "source": source})
    assert raw_timestamp(db_engine, table, field, source) == bad
    target = models.Base.metadata.tables[table]
    statement = select(target.c[field])
    if source:
        statement = statement.where(target.c.event_id == source)
    with db_engine.connect() as connection, pytest.raises(DataIntegrityError):
        connection.execute(statement).scalar_one()
    with read_only():
        check_timestamp_response(auth_client, headers, path)
    assert raw_timestamp(db_engine, table, field, source) == bad


@pytest.mark.parametrize("path,table,field,source", TIMESTAMP_READS)
@pytest.mark.parametrize("error", [ValueError, TypeError, OverflowError])
def test_timestamp_result_decoding_http(
    auth_client, headers, timestamp_data, db_engine, fake_clock, read_only, timestamp_decoder,
    path, table, field, source, error,
):
    # Keep real SQL execution/driver/results on both engines. Only the selected
    # timestamp's type conversion fails; auth/settings timestamps remain healthy.
    marker = fake_clock.utcnow().replace(microsecond=123456)
    target = models.Base.metadata.tables[table]
    statement = update(target).values({field: marker})
    if source:
        statement = statement.where(target.c.event_id == source)
    with db_engine.begin() as connection:
        connection.execute(statement)
    before = raw_timestamp(db_engine, table, field, source)
    calls = timestamp_decoder(marker, error)
    with read_only():
        check_timestamp_response(auth_client, headers, path)
    assert calls == [db_engine.dialect.name]
    assert raw_timestamp(db_engine, table, field, source) == before


@pytest.mark.parametrize("path,table,field,source", TIMESTAMP_READS)
def test_unrepresentable_stored_timestamp_http(
    auth_client, headers, timestamp_data, db_engine, read_only, path, table, field, source,
):
    if db_engine.dialect.name == "postgresql":
        if path == PATHS[3] and field == "measured_at":
            pytest.skip("PostgreSQL infinity measured_at is outside every finite history window; decoding covered by injection")
        bad = "infinity"  # PostgreSQL stores this, but Python/RFC3339 cannot represent it.
    else:
        bad = "2026-11-10 99:00:00"  # In-range lexical key with an invalid hour.
    with db_engine.begin() as connection:
        connection.execute(timestamp_sql(table, field, source), {"value": bad, "source": source})
    with read_only():
        check_timestamp_response(auth_client, headers, path)
    # Cast in SQL: the PostgreSQL driver cannot decode infinity even in a raw SELECT.
    where = " WHERE event_id = :source" if source else ""
    with db_engine.connect() as connection:
        assert connection.execute(
            text(f"SELECT CAST({field} AS TEXT) FROM {table}{where}"), {"source": source}
        ).scalar_one() == bad


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("error", [ValueError, TypeError, OverflowError, RuntimeError])
def test_programming_fault_after_storage_stays_internal(
    auth_client, headers, timestamp_data, path, error, monkeypatch, read_only,
):
    # The same exception classes outside result materialization must not be
    # converted by a service/router-wide catch.
    def fail(*args, **kwargs):
        raise error("private-detail")

    module = "history" if path == PATHS[3] else "snapshot" if path == PATHS[2] else "service"
    name = "latest" if path == PATHS[2] else "stamp"
    monkeypatch.setattr(f"michan_backend.dashboard.{module}.{name}", fail)
    with read_only():
        check_timestamp_response(auth_client, headers, path, "INTERNAL_ERROR", 500)


@pytest.mark.parametrize("path,fragment", [
    (PATHS[0], "SELECT gateway_last_seen.last_seen"),
    (PATHS[1], "FROM dashboard_devices LEFT OUTER JOIN"),
    (PATHS[2], " AS valid_event "),
    (PATHS[3], "FROM sensor_events "),
])
@pytest.mark.parametrize("error,code,status", [
    (OperationalError, "STORAGE_UNAVAILABLE", 503),
    (RuntimeError, "INTERNAL_ERROR", 500),
])
def test_timestamp_read_io_stays_unavailable(
    auth_client, headers, timestamp_data, path, fragment, database_fault, read_only,
    error, code, status,
):
    def fail():
        if error is OperationalError:
            return error("private-detail", {}, OSError("disk unavailable"))
        return error("private-detail")

    with database_fault(lambda sql: fragment in sql, fail), read_only():
        check_timestamp_response(auth_client, headers, path, code, status)


@pytest.mark.parametrize("table,field,source,reader", [
    *[("device_confirmed_observations", field, None,
       lambda s: repository.read_confirmed(s, "servo-01"))
      for field in ("observed_at", "manual_override_until")],
    *[("sensor_events", field, "valid",
       lambda s: repository.read_event(s, "test-gateway", "valid"))
      for field in ("measured_at", "received_at")],
    ("sensor_events", "measured_at", "valid",
     lambda s: repository.read_current_time(s, "dht-01", "temperature")),
    ("telemetry_diagnostics", "received_at", None, repository.inspect_diagnostics),
])
@pytest.mark.parametrize("error", [ValueError, TypeError, OverflowError])
def test_related_timestamp_read_decoding(
    timestamp_data, db_engine, db_sessions, fake_clock, timestamp_decoder, read_only,
    table, field, source, reader, error,
):
    marker = fake_clock.utcnow().replace(microsecond=123456)
    target = models.Base.metadata.tables[table]
    statement = update(target).values({field: marker})
    if source:
        statement = statement.where(target.c.event_id == source)
    with db_engine.begin() as connection:
        connection.execute(statement)
    before = raw_timestamp(db_engine, table, field, source)
    calls = timestamp_decoder(marker, error)
    with read_only(), db_sessions() as session, pytest.raises(DataIntegrityError):
        reader(session)
    assert calls == [db_engine.dialect.name]
    assert raw_timestamp(db_engine, table, field, source) == before
