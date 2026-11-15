"""Test accounts are explicit fixtures, not a production bootstrap path."""
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pwdlib import PasswordHash
from sqlalchemy import insert, select, update

from michan_backend.common.db import MutationGuard
from michan_backend.identity.models import AuthSession, User
from michan_backend.system_settings.models import GatewaySyncState, SystemSettings

PASSWORD = "  mật khẩu thử nghiệm  "


@pytest.fixture(scope="session")
def fixture_hash():
    return PasswordHash.recommended().hash(PASSWORD)


@pytest.fixture
def accounts(db_engine, fake_clock, fixture_hash):
    admin, home = str(uuid4()), str(uuid4())
    now = fake_clock.utcnow()
    with db_engine.begin() as conn:
        conn.execute(insert(User), [
            {"user_id": admin, "username": "Minh", "username_normalized": "minh", "password_hash": fixture_hash, "role": "ADMIN", "created_at": now},
            {"user_id": home, "username": "Nhà", "username_normalized": "nhà", "password_hash": fixture_hash, "role": "HOME_USER", "created_at": now},
        ])
        conn.execute(insert(SystemSettings), {"settings_id": 1, "automation_mode": "Suggest",
            "temperature_threshold_tenths": 320, "away_mode": False, "confirm_override_enabled": True,
            "max_sensor_age_seconds": 30, "suggestion_ttl_seconds": 60, "settings_version": 1,
            "updated_by": admin, "updated_at": now})
        conn.execute(insert(GatewaySyncState), {"settings_id": 1, "gateway_id": "test-gateway", "desired_gateway_version": 1})
        conn.execute(update(MutationGuard).values(initialized_at=now))
    return {"admin": admin, "home": home}


@pytest.fixture
def auth_app(accounts, app_factory):
    return app_factory()


@pytest.fixture
def auth_client(auth_app):
    with TestClient(auth_app) as client:
        yield client


def login(client, username="Minh", password=PASSWORD):
    response = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


def bearer(token):
    return {"Authorization": "Bearer " + token}


def business_snapshot(engine):
    with engine.connect() as conn:
        return tuple(
            tuple(conn.execute(select(model.__table__)).all())
            for model in (MutationGuard, User, AuthSession, SystemSettings, GatewaySyncState)
        )
