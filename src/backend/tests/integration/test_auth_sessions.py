from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select, update

from michan_backend.common.db import MutationGuard, write_transaction
from michan_backend.identity.models import AuthSession, User
from tests.auth_support import PASSWORD, bearer, business_snapshot, login

pytestmark = pytest.mark.database


def test_absolute_expiry_boundary_without_refresh(auth_client, fake_clock, db_engine):
    start = fake_clock.utcnow()
    data = login(auth_client)
    with db_engine.connect() as conn:
        row = conn.execute(select(AuthSession.__table__)).mappings().one()
        assert row["created_at"] == start
        assert row["expires_at"] == start + timedelta(seconds=3600)
    fake_clock.advance(wall_seconds=3599.999999)
    assert auth_client.get("/api/v1/auth/me", headers=bearer(data["access_token"])).status_code == 200
    fake_clock.advance(wall_seconds=.000001)
    for _ in range(2):
        response = auth_client.get("/api/v1/auth/me", headers=bearer(data["access_token"]))
        assert response.status_code == 401
        fake_clock.advance(wall_seconds=1)
    with db_engine.connect() as conn:
        assert conn.execute(select(AuthSession.expires_at)).scalar_one() == start + timedelta(seconds=3600)


def test_logout_one_session_and_restart_preserves_revocation(auth_client, app_factory, db_engine, fake_clock):
    first, second = login(auth_client), login(auth_client)
    assert auth_client.post("/api/v1/auth/logout", headers=bearer(first["access_token"])).status_code == 204
    before = business_snapshot(db_engine)
    db_engine.dispose()
    with TestClient(app_factory()) as restarted:
        assert restarted.get("/api/v1/auth/me", headers=bearer(first["access_token"])).status_code == 401
        assert restarted.get("/api/v1/auth/me", headers=bearer(second["access_token"])).status_code == 200
        assert business_snapshot(db_engine) == before
        fake_clock.advance(wall_seconds=3600)
        assert restarted.get("/api/v1/auth/me", headers=bearer(second["access_token"])).status_code == 401


def test_role_comes_from_database_and_bulk_revocation_invalidates_tokens(auth_client, db_sessions, accounts, fake_clock):
    from michan_backend.identity.repository import revoke_user_sessions
    tokens = [login(auth_client)["access_token"] for _ in range(2)]
    other = login(auth_client, "Nhà")["access_token"]
    # Change the stored role directly to test role lookup independently of revocation.
    def change(session):
        session.execute(update(User).where(User.user_id == accounts["admin"]).values(role="HOME_USER"))
    write_transaction(db_sessions, change)
    response = auth_client.get("/api/v1/auth/me", headers={**bearer(tokens[0]), "X-Role": "ADMIN"})
    assert response.json()["role"] == "HOME_USER"
    write_transaction(db_sessions, lambda session: revoke_user_sessions(session, accounts["admin"], fake_clock.utcnow()))
    for token in tokens:
        assert auth_client.get("/api/v1/auth/me", headers=bearer(token)).status_code == 401
    assert auth_client.get("/api/v1/auth/me", headers=bearer(other)).status_code == 200


def test_secrets_not_persisted_or_logged(auth_client, db_engine, fixture_hash, caplog):
    with caplog.at_level("DEBUG"):
        data = login(auth_client)
        response = auth_client.get("/api/v1/auth/me", headers=bearer(data["access_token"]))
    assert response.status_code == 200
    rows = business_snapshot(db_engine)
    assert data["access_token"] not in repr(rows)
    with db_engine.connect() as conn:
        from michan_backend.identity.security import token_digest
        assert conn.execute(select(AuthSession.token_hash)).scalar_one() == token_digest(data["access_token"])
    assert PASSWORD not in caplog.text and fixture_hash not in caplog.text
    assert data["access_token"] not in caplog.text
    assert "password_hash" not in response.text and "token_hash" not in response.text


def test_login_rereads_hash_under_guard(auth_client, auth_app, db_sessions, accounts, monkeypatch):
    from michan_backend.identity import service
    original = service.verify_password
    def verify_then_change(password, hashed):
        result = original(password, hashed)
        def change(session):
            session.execute(update(User).where(User.user_id == accounts["admin"]).values(password_hash="changed"))
        write_transaction(db_sessions, change)
        return result
    monkeypatch.setattr(service, "verify_password", verify_then_change)
    response = auth_client.post("/api/v1/auth/login", json={"username": "Minh", "password": PASSWORD})
    assert response.status_code == 401
    with auth_app.state.sessions() as session:
        assert session.execute(select(AuthSession)).first() is None


def test_logout_revalidates_revocation_under_guard(auth_client, auth_app, db_sessions, fake_clock, monkeypatch):
    token = login(auth_client)["access_token"]
    original = auth_app.state.identity.authenticate
    def lookup_then_revoke(value):
        principal = original(value)
        def revoke(session):
            session.execute(update(AuthSession).where(AuthSession.session_id == principal.session_id)
                            .values(revoked_at=fake_clock.utcnow()))
        write_transaction(db_sessions, revoke)
        return principal
    monkeypatch.setattr(auth_app.state.identity, "authenticate", lookup_then_revoke)
    response = auth_client.post("/api/v1/auth/logout", headers=bearer(token))
    assert response.status_code == 401


def test_login_does_not_hash_while_holding_write_guard(auth_client, auth_app, monkeypatch, db_engine):
    from michan_backend.identity import service
    original = service.verify_password
    statements = []
    def observe(conn, cursor, sql, params, context, many):
        statements.append(sql)
    def verify(password, hashed):
        assert not any(sql.startswith("UPDATE mutation_guard") for sql in statements)
        return original(password, hashed)
    monkeypatch.setattr(service, "verify_password", verify)
    event.listen(db_engine, "before_cursor_execute", observe)
    try:
        login(auth_client)
        assert any(sql.startswith("UPDATE mutation_guard") for sql in statements)
    finally:
        event.remove(db_engine, "before_cursor_execute", observe)

def test_role_and_revoke_transaction_is_atomic_for_session_lookup(auth_client, db_sessions, accounts, fake_clock):
    from michan_backend.identity.repository import revoke_user_sessions
    token = login(auth_client, "Nhà")["access_token"]
    def rejected_change(session):
        session.execute(update(User).where(User.user_id == accounts["home"]).values(role="ADMIN"))
        revoke_user_sessions(session, accounts["home"], fake_clock.utcnow())
        raise ValueError("fixture business conflict")
    with pytest.raises(ValueError):
        write_transaction(db_sessions, rejected_change)
    response = auth_client.get("/api/v1/auth/me", headers=bearer(token))
    assert response.status_code == 200 and response.json()["role"] == "HOME_USER"


def test_partial_initialization_does_not_seed_or_issue_session(auth_app, auth_client, db_engine):
    with db_engine.begin() as conn:
        conn.execute(update(MutationGuard).values(initialized_at=None))
    before = business_snapshot(db_engine)
    response = auth_client.post("/api/v1/auth/login", json={"username": "Minh", "password": PASSWORD})
    assert response.status_code == 503 and response.json()["code"] == "DATA_INTEGRITY_ERROR"
    assert business_snapshot(db_engine) == before


def test_auth_database_failure_is_safe_and_still_counts_ip(auth_client, auth_app, database_fault, db_engine):
    token = login(auth_client)["access_token"]
    before = business_snapshot(db_engine)
    from sqlalchemy.exc import OperationalError
    with database_fault(lambda sql: "auth_sessions" in sql and sql.startswith("SELECT"),
                        lambda: OperationalError("sentinel-SQL", {}, RuntimeError("sentinel-secret"))):
        response = auth_client.post("/api/v1/auth/logout", headers=bearer(token))
    assert response.status_code == 503 and response.json()["code"] == "STORAGE_UNAVAILABLE"
    assert "sentinel" not in response.text
    assert business_snapshot(db_engine) == before
    assert len(auth_app.state.abuse_control.snapshot()[("global", "testclient")]) == 2
    assert not any(key[0] == "writes" for key in auth_app.state.abuse_control.snapshot())
