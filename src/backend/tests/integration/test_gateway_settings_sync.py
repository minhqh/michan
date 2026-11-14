"""MOCK-BOUNDARY with DRAFT-MOCK receipt/reconnect behavior."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from michan_backend.main import create_app
from michan_backend.common.db import create_database_engine
from michan_backend.system_settings.models import SystemSettings
from tests.auth_support import login, business_snapshot
from tests.settings_support import patch, get_settings
from tests.integration.gateway_fixtures import gateway_adapter

pytestmark = pytest.mark.gateway_mock


def test_offline_latest_only_restart_then_receipt(auth_app, auth_client, gateway_adapter,
                                                 database_settings, db_engine, fake_clock):
    token = login(auth_client)["access_token"]
    context = gateway_adapter.connect("first")
    assert gateway_adapter.receive(context) == "accepted"
    previous = gateway_adapter.gateway.persisted
    gateway_adapter.disconnect()
    for version, temperature in enumerate((33, 34, 35), start=1):
        response = patch(auth_client, token, expected_version=version, automation_mode="Auto",
                         temperature_threshold=temperature)
        assert response.status_code == 200
        assert response.json()["gateway_sync"]["status"] == "PENDING"
    assert gateway_adapter.gateway.persisted == previous
    assert len(gateway_adapter.sent) == 1
    saved = get_settings(auth_client, token)
    new_engine = create_database_engine(database_settings)
    if db_engine.dialect.name == "postgresql":
        from sqlalchemy import event
        with db_engine.connect() as connection:
            schema = connection.exec_driver_sql("SELECT current_schema()").scalar_one()
        @event.listens_for(new_engine, "connect")
        def select_schema(connection, record):
            with connection.cursor() as cursor:
                cursor.execute(f'SET search_path TO "{schema}"')
            connection.commit()
    from tests.fakes.gateway import FakeGatewayAdapter
    restarted_adapter = FakeGatewayAdapter("test-gateway", gateway_adapter.gateway, fake_clock)
    try:
        db_engine.dispose()
        app = create_app(database_settings, engine=new_engine, clock=fake_clock, gateway_port=restarted_adapter)
        restarted_adapter.bind(app.state.settings_service)
        with TestClient(app) as client:
            assert get_settings(client, token) == saved
            new_context = restarted_adapter.connect("second")
            assert len(restarted_adapter.sent) == 1
            latest = restarted_adapter.sent[0]
            assert latest.config_version == 4
            assert latest.settings.automation_mode == "Auto"
            assert latest.settings.temperature_threshold == 35
            assert get_settings(client, token)["gateway_sync"]["status"] == "PENDING"
            assert restarted_adapter.receive(new_context) == "accepted"
            received = get_settings(client, token)
            assert received["gateway_sync"]["status"] == "SYNCED"
            assert {key: value for key, value in received.items() if key != "gateway_sync"} == {
                key: value for key, value in saved.items() if key != "gateway_sync"}
    finally:
        new_engine.dispose()


@pytest.mark.parametrize("field,value", [
    ("away_mode", True), ("confirm_override_enabled", False),
    ("max_sensor_age_seconds", 45), ("suggestion_ttl_seconds", 90),
])
def test_other_fields_and_noop_do_not_notify(auth_client, gateway_adapter, field, value, db_engine):
    token = login(auth_client)["access_token"]
    context = gateway_adapter.connect("current")
    assert gateway_adapter.receive(context) == "accepted"
    sync = get_settings(auth_client, token)["gateway_sync"]
    assert patch(auth_client, token, expected_version=1, **{field: value}).status_code == 200
    assert get_settings(auth_client, token)["gateway_sync"] == sync
    before = business_snapshot(db_engine)
    assert patch(auth_client, token, expected_version=2, **{field: value}).status_code == 200
    assert business_snapshot(db_engine) == before
    assert gateway_adapter.notifications == []
    assert len(gateway_adapter.sent) == 1


def test_notify_failure_and_send_failure_keep_committed_settings(auth_client, gateway_adapter, fake_clock):
    token = login(auth_client)["access_token"]
    gateway_adapter.connect("current")
    gateway_adapter.fail_notify = True
    response = patch(auth_client, token, expected_version=1, temperature_threshold=34)
    assert response.status_code == 200 and response.json()["settings_version"] == 2
    assert response.json()["gateway_sync"]["status"] == "PENDING"
    gateway_adapter.fail_send = True
    fake_clock.advance(monotonic_ns=5_000_000_000)
    assert gateway_adapter.retry_tick() is False
    assert get_settings(auth_client, token)["temperature_threshold"] == 34
    gateway_adapter.fail_send = False
    fake_clock.advance(monotonic_ns=5_000_000_000)
    assert gateway_adapter.retry_tick() is True
    assert gateway_adapter.sent[-1].config_version == 2
    assert get_settings(auth_client, token)["gateway_sync"]["status"] == "PENDING"


def test_notification_observes_committed_latest_state(auth_client, gateway_adapter, db_engine):
    token = login(auth_client)["access_token"]
    def observer():
        with db_engine.connect() as connection:
            assert connection.scalar(select(SystemSettings.settings_version)) == 2
    gateway_adapter.on_notify = observer
    assert patch(auth_client, token, expected_version=1, automation_mode="Auto").status_code == 200
    assert gateway_adapter.notifications == ["test-gateway"]


def test_lost_notify_is_recovered_by_clock_trigger_reading_latest(auth_client, gateway_adapter, fake_clock):
    token = login(auth_client)["access_token"]
    context = gateway_adapter.connect("current")
    assert gateway_adapter.receive(context) == "accepted"
    fake_clock.advance(monotonic_ns=5_000_000_000)
    assert gateway_adapter.retry_tick() is False
    gateway_adapter.fail_notify = True
    assert patch(auth_client, token, expected_version=1, temperature_threshold=33).status_code == 200
    assert patch(auth_client, token, expected_version=2, temperature_threshold=34).status_code == 200
    assert gateway_adapter.retry_tick() is True
    assert len(gateway_adapter.sent) == 2
    assert gateway_adapter.sent[-1].config_version == 3
    assert gateway_adapter.sent[-1].settings.temperature_threshold == 34
    assert get_settings(auth_client, token)["gateway_sync"]["status"] == "PENDING"
    assert gateway_adapter.receive(context) == "accepted"


def test_lost_receipt_retries_same_revision_only_after_draft_interval(auth_client, gateway_adapter, fake_clock):
    token = login(auth_client)["access_token"]
    gateway_adapter.connect("current")
    fake_clock.advance(monotonic_ns=4_999_999_999)
    assert gateway_adapter.retry_tick() is False
    fake_clock.advance(monotonic_ns=1)
    assert gateway_adapter.retry_tick() is True
    assert gateway_adapter.sent[0] == gateway_adapter.sent[1]
    assert get_settings(auth_client, token)["gateway_sync"]["status"] == "PENDING"
    gateway_adapter.disconnect()
    fake_clock.advance(monotonic_ns=5_000_000_000)
    assert gateway_adapter.retry_tick() is False


def test_rejected_patch_and_rollback_do_not_notify(auth_client, gateway_adapter, db_engine, database_fault):
    from sqlalchemy.exc import OperationalError
    token = login(auth_client)["access_token"]
    before = business_snapshot(db_engine)
    assert patch(auth_client, token, expected_version=2, automation_mode="Auto").status_code == 409
    assert patch(auth_client, token, expected_version=1, temperature_threshold=50.1).status_code == 422
    with database_fault(lambda sql: sql.startswith("UPDATE gateway_sync_state"),
                        lambda: OperationalError("private", {}, RuntimeError("fault"))):
        assert patch(auth_client, token, expected_version=1, automation_mode="Auto").status_code == 503
    assert gateway_adapter.notifications == []
    assert business_snapshot(db_engine) == before


def test_forbidden_or_rate_limited_patch_never_notifies(auth_client, gateway_adapter, db_engine):
    home = login(auth_client, "Nhà")["access_token"]
    admin = login(auth_client)["access_token"]
    before = business_snapshot(db_engine)
    assert patch(auth_client, home, expected_version=1, automation_mode="Auto").status_code == 403
    for _ in range(20):
        assert patch(auth_client, admin, expected_version=1, automation_mode="Suggest").status_code == 200
    assert patch(auth_client, admin, expected_version=1, automation_mode="Auto").status_code == 429
    assert gateway_adapter.notifications == []
    assert business_snapshot(db_engine) == before
