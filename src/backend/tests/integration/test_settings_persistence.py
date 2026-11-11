import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update, text

from michan_backend.main import create_app
from michan_backend.common.db import create_database_engine, MutationGuard
from michan_backend.system_settings.models import SystemSettings, GatewaySyncState
from tests.auth_support import login, bearer, business_snapshot
from tests.settings_support import PATH, CHANGES, get_settings, patch


@pytest.mark.parametrize("values", [{key:value} for key,value in CHANGES.items()] + [CHANGES])
def test_settings_survive_new_app_and_engine(auth_client, db_engine, database_settings, fake_clock, values):
    token = login(auth_client)["access_token"]
    response = patch(auth_client, token, expected_version=1, **values)
    assert response.status_code == 200
    expected = response.json()
    # Same target/schema, physically fresh pool/connections; no seed or migration.
    new_engine = create_database_engine(database_settings)
    if db_engine.dialect.name == "postgresql":
        from sqlalchemy import event
        with db_engine.connect() as conn:
            schema = conn.exec_driver_sql("SELECT current_schema()").scalar_one()
        @event.listens_for(new_engine, "connect")
        def select_schema(connection, record):
            with connection.cursor() as cursor:
                cursor.execute(f'SET search_path TO "{schema}"')
            connection.commit()
    try:
        db_engine.dispose()
        with TestClient(create_app(database_settings, engine=new_engine, clock=fake_clock)) as client:
            assert get_settings(client, token) == expected
    finally:
        new_engine.dispose()


def test_failure_between_settings_and_sync_rolls_back(auth_client, db_engine, database_fault):
    token = login(auth_client)["access_token"]
    before = business_snapshot(db_engine)
    from sqlalchemy.exc import OperationalError
    with database_fault(lambda sql: sql.startswith("UPDATE gateway_sync_state"),
                        lambda: OperationalError("private-sql", {}, RuntimeError("injected"))):
        response = patch(auth_client, token, expected_version=1, automation_mode="Auto")
    assert response.status_code == 503 and response.json()["code"] == "STORAGE_UNAVAILABLE"
    assert business_snapshot(db_engine) == before


@pytest.mark.parametrize("damage", ["settings", "sync", "uninitialized", "gateway", "schema", "version"])
def test_missing_or_inconsistent_data_fails_without_reset(auth_client, db_engine, damage):
    token = login(auth_client)["access_token"]
    with db_engine.begin() as conn:
        if damage == "settings":
            conn.execute(GatewaySyncState.__table__.delete())
            conn.execute(SystemSettings.__table__.delete())
        elif damage == "sync":
            conn.execute(GatewaySyncState.__table__.delete())
        elif damage == "uninitialized":
            conn.execute(update(MutationGuard).values(initialized_at=None))
        elif damage == "gateway":
            conn.execute(update(GatewaySyncState).values(gateway_id="wrong"))
        elif damage == "schema":
            conn.execute(text("UPDATE alembic_version SET version_num='unknown_revision'"))
        else:
            conn.execute(update(GatewaySyncState).values(desired_gateway_version=2))
    before = business_snapshot(db_engine)
    for response in [auth_client.get(PATH, headers=bearer(token)),
                     patch(auth_client, token, expected_version=1, away_mode=True)]:
        assert response.status_code == 503
        assert response.json()["code"] == ("CONFIGURATION_ERROR" if damage in {"gateway","schema"} else "DATA_INTEGRITY_ERROR")
    assert business_snapshot(db_engine) == before


@pytest.mark.parametrize("column,value", [("temperature_threshold_tenths",320.5),("away_mode",2),
                                         ("temperature_threshold_tenths",501),("updated_at","broken-date")])
def test_corrupt_sqlite_storage_is_not_coerced_into_valid_settings(auth_client, db_engine, column, value):
    if db_engine.dialect.name != "sqlite":
        pytest.skip("SQLite-specific corruption injection; PostgreSQL storage constraints differ")
    token = login(auth_client)["access_token"]
    with db_engine.begin() as conn:
        conn.exec_driver_sql("PRAGMA ignore_check_constraints=ON")
        conn.execute(text(f"UPDATE system_settings SET {column}=:value"), {"value": value})
    for response in [auth_client.get(PATH, headers=bearer(token)),
                     patch(auth_client, token, expected_version=1, away_mode=True)]:
        assert response.status_code == 503 and response.json()["code"] == "DATA_INTEGRITY_ERROR"
    with db_engine.connect() as conn:
        assert conn.execute(text(f"SELECT {column} FROM system_settings")).scalar_one() == value


def test_historical_receipt_survives_restart_without_claiming_online(auth_client, db_engine, app_factory, fake_clock):
    token = login(auth_client)["access_token"]
    # Persisted receipt fixture only; no US4 receipt handler or Gateway transport.
    with db_engine.begin() as conn:
        conn.execute(update(GatewaySyncState).values(acknowledged_gateway_version=1,
                                                    last_ack_at=fake_clock.utcnow()))
    original = get_settings(auth_client, token)["gateway_sync"]
    assert original["status"] == "SYNCED"
    response = patch(auth_client, token, expected_version=1, away_mode=True)
    assert response.status_code == 200 and response.json()["gateway_sync"] == original
    with TestClient(app_factory()) as restarted:
        assert get_settings(restarted, token)["gateway_sync"] == original
        pending = patch(restarted, token, expected_version=2, automation_mode="Auto").json()["gateway_sync"]
        assert pending["status"] == "PENDING" and pending["desired_gateway_version"] == 3
        assert pending["acknowledged_gateway_version"] == 1
        assert pending["last_ack_at"] == original["last_ack_at"]
