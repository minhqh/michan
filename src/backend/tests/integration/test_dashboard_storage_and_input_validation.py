"""Dashboard reads under storage faults and concurrent provisioning, plus manifest and query validation."""

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Event

import pytest
from jsonschema import Draft202012Validator
from pydantic import ConfigDict, TypeAdapter, ValidationError
from sqlalchemy import event as sa_event
from sqlalchemy import select, text, update
from sqlalchemy.exc import OperationalError

from michan_backend.cli import main
from michan_backend.common.db import UTCDateTime
from michan_backend.dashboard import models
from michan_backend.dashboard.canonical import identifier
from michan_backend.dashboard.provisioning import validate
from michan_backend.dashboard.schemas import EntityId, GatewayId
from michan_backend.system_settings.models import SystemSettings
from tests.auth_support import bearer, login
from tests.contract.test_auth_api import DOCUMENT, validate_response
from tests.dashboard_support import dashboard_state, manifest

PATHS = ("/api/v1/gateways", "/api/v1/devices")
ORIGIN = "http://localhost:5173"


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


def raw_timestamp(engine, table, field, source):
    where = " WHERE event_id = :source" if source else ""
    with engine.connect() as connection:
        return connection.execute(
            text(f"SELECT {field} FROM {table}{where}"), {"source": source}
        ).scalar_one()


def check_timestamp_response(client, headers, path, code="DATA_INTEGRITY_ERROR", status=503):
    response = client.get(path, headers=headers)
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


CONTRACTS = Path(__file__).resolve().parents[2] / "contracts"
PROVISIONING = json.loads((CONTRACTS / "dashboard-provisioning.schema.json").read_bytes())


@pytest.mark.parametrize("path", PATHS)
def test_settings_timestamp_native_http(auth_client, headers, dashboard, db_engine, read_only, path):
    stored = "infinity" if db_engine.dialect.name == "postgresql" else "broken-date"
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE system_settings SET updated_at=:value"), {"value": stored})
    with read_only():
        check_timestamp_response(auth_client, headers, path)
    with db_engine.connect() as connection:
        assert connection.scalar(text("SELECT CAST(updated_at AS TEXT) FROM system_settings")) == stored


READS = [
    *[(path, "FROM dashboard_catalog") for path in PATHS],
    *[(path, "FROM mutation_guard LEFT OUTER JOIN system_settings") for path in PATHS],
    (PATHS[0], "SELECT gateway_last_seen.last_seen"),
    (PATHS[1], "FROM dashboard_devices"),
]


@pytest.mark.parametrize("path,fragment", READS)
@pytest.mark.parametrize("error", [TypeError, ValueError, OverflowError, OperationalError])
def test_before_execution_fault_classification(
    auth_client, headers, dashboard, database_fault, read_only, path, fragment, error,
):
    def fail():
        if error is OperationalError:
            return error("private-detail", {}, OSError("disk unavailable"))
        return error("private-detail")

    code, status = ("STORAGE_UNAVAILABLE", 503) if error is OperationalError else ("INTERNAL_ERROR", 500)
    with database_fault(lambda sql: fragment in sql, fail), read_only():
        check_timestamp_response(auth_client, headers, path, code, status)


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("error", [TypeError, ValueError, OverflowError])
def test_settings_timestamp_decoder_http(
    auth_client, headers, dashboard, db_engine, fake_clock, timestamp_decoder, read_only, path, error,
):
    marker = fake_clock.utcnow().replace(microsecond=123456)
    with db_engine.begin() as connection:
        connection.execute(update(SystemSettings).values(updated_at=marker))
    before = raw_timestamp(db_engine, "system_settings", "updated_at", None)
    calls = timestamp_decoder(marker, error)
    with read_only():
        check_timestamp_response(auth_client, headers, path)
    assert calls == [db_engine.dialect.name]
    assert raw_timestamp(db_engine, "system_settings", "updated_at", None) == before


@pytest.mark.parametrize("path", PATHS)
def test_get_during_first_provision(auth_client, auth_app, headers, db_engine, path):
    if db_engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL READ COMMITTED statement interleaving; SQLite retains its read snapshot")
    marker_read, committed = Event(), Event()
    reader_connections = []
    writer_connections = []

    def after_execute(connection, cursor, sql, parameters, context, many):
        if "FROM dashboard_catalog" in sql and not marker_read.is_set():
            reader_connections.append(connection.connection.driver_connection)
            marker_read.set()
            assert committed.wait(15)
        if sql.startswith("UPDATE mutation_guard"):
            writer_connections.append(connection.connection.driver_connection)

    sa_event.listen(db_engine, "after_cursor_execute", after_execute)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(auth_client.get, path, headers=headers)
            try:
                assert marker_read.wait(15)
                assert auth_app.state.dashboard.provision(manifest()) == "CREATED"
            finally:
                committed.set()
            response = pending.result(timeout=15)
    finally:
        committed.set()
        sa_event.remove(db_engine, "after_cursor_execute", after_execute)
    assert reader_connections[0] is not writer_connections[0]
    assert response.status_code == 200 or (
        response.status_code == 503 and response.json()["code"] == "SETUP_REQUIRED"
    ), response.text
    assert auth_client.get(path, headers=headers).status_code == 200
    with db_engine.begin() as connection:
        connection.execute(update(models.DashboardCatalog).values(cursor_key=b"short"))
    check_timestamp_response(auth_client, headers, path)


@pytest.mark.parametrize("group", ["gateway", "devices", "sensors"])
def test_nul_name_schema(group):
    value = manifest()
    target = value[group] if group == "gateway" else value[group][0]
    target["name"] = "entry\x00name"
    assert not Draft202012Validator(PROVISIONING).is_valid(value)


@pytest.mark.parametrize("group", ["gateway", "devices", "sensors"])
def test_nul_name_cli_before_write(accounts, database_settings, db_engine, tmp_path, capsys, group):
    value = manifest()
    target = value[group] if group == "gateway" else value[group][0]
    target["name"] = "entry\x00name"
    source = tmp_path / "manifest.json"
    source.write_text(json.dumps(value), encoding="utf-8")
    before = dashboard_state(db_engine)
    writes = []

    def before_execute(connection, cursor, sql, parameters, context, many):
        if sql.lstrip().split()[0].upper() in {"INSERT", "UPDATE", "DELETE"}:
            writes.append(sql)

    sa_event.listen(db_engine, "before_cursor_execute", before_execute)
    try:
        assert main(["provision-dashboard", "--file", str(source)], settings=database_settings, engine=db_engine) == 2
    finally:
        sa_event.remove(db_engine, "before_cursor_execute", before_execute)
    assert capsys.readouterr().err.strip() == "VALIDATION_ERROR"
    assert writes == []
    assert dashboard_state(db_engine) == before
    with db_engine.connect() as connection:
        assert connection.scalar(select(models.DashboardCatalog.provisioned_at)) is None


IDS = [
    ("id\ufeff", True), ("a\u2028b ", False), ("sensor-01", True), ("cảm-biến-東京-😀", True), ("e\u0301", True),
    ("a" * 128, True), ("a b", True), ("sensor\u0081id", False),
    ("sensor\x00id", False), ("sensor\x7fid", False), ("sensor\ud800id", False),
    (" id", False), ("id\u00a0", False), ("", False), ("a" * 129, False),
]


@pytest.mark.parametrize("value,valid", IDS)
@pytest.mark.parametrize("group,field", [("gateway", "gateway_id"), ("devices", "device_id"), ("sensors", "sensor_id")])
def test_id_schema_dto_runtime_parity(value, valid, group, field):
    limit = 64 if group == "gateway" else 128
    valid = valid and len(value) <= limit
    adapter = TypeAdapter(GatewayId if group == "gateway" else EntityId, config=ConfigDict(regex_engine="python-re"))
    component = "Gateway" if group == "gateway" else "Device"
    property_name = "gateway_id" if group == "gateway" else "device_id"
    http_schema = DOCUMENT["components"]["schemas"][component]["properties"][property_name]
    entry = PROVISIONING["properties"][group]
    provision_schema = (entry if group == "gateway" else entry["items"])["properties"][field]
    for schema in (http_schema, provision_schema, adapter.json_schema()):
        assert Draft202012Validator(schema).is_valid(value) == valid
    declaration = manifest()
    target = declaration[group] if group == "gateway" else declaration[group][0]
    target[field] = value
    gateway_id = "test-gateway"
    if group == "gateway":
        gateway_id = value
        for item in declaration["devices"] + declaration["sensors"]:
            item["gateway_id"] = value
    if valid:
        assert identifier(value, limit) == value
        assert adapter.validate_python(value) == value
        validate(declaration, gateway_id)
    else:
        with pytest.raises(ValueError):
            identifier(value, limit)
        with pytest.raises(ValidationError):
            adapter.validate_python(value)
        with pytest.raises(ValueError):
            validate(declaration, gateway_id)


@pytest.mark.parametrize("value,valid", [(v, ok) for v, ok in IDS if "\ud800" not in v])
def test_id_http_parity(auth_client, dashboard, value, valid):
    valid = valid and len(value) <= 64
    response = auth_client.get(PATHS[1], params={"gateway_id": value}, headers=bearer(login(auth_client)["access_token"]))
    assert response.status_code == (200 if valid else 422), response.text
    if valid:
        assert response.json()["items"] == []
    else:
        assert response.json()["code"] == "VALIDATION_ERROR"
        validate_response(response, "Problem")
