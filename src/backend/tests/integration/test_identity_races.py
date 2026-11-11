from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from michan_backend.identity.models import User
from tests.auth_support import PASSWORD, bearer, login, business_snapshot
from tests.contract.test_users_api import create, change

pytestmark = pytest.mark.database


def run_pair(app, calls):
    barrier = Barrier(len(calls), timeout=15)
    def request(call):
        barrier.wait()
        with TestClient(app) as client:
            return call(client)
    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        return list(pool.map(request, calls))


def admin_count(engine):
    with engine.connect() as conn:
        return conn.scalar(select(func.count()).select_from(User).where(User.role == "ADMIN"))


def test_duplicate_normalized_username_race(auth_app, auth_client, db_engine):
    token = login(auth_client)["access_token"]
    responses = run_pair(auth_app, [
        lambda client: create(client, token, " Duplicate "),
        lambda client: create(client, token, "DUPLICATE"),
    ])
    assert sorted(r.status_code for r in responses) == [201,409]
    with db_engine.connect() as conn:
        assert conn.scalar(select(func.count()).select_from(User).where(User.username_normalized == "duplicate")) == 1


@pytest.mark.parametrize("cross", [False, True])
def test_two_admin_demotion_race_preserves_one_admin(auth_app, auth_client, accounts, db_engine, cross):
    first_token = login(auth_client)["access_token"]
    second_id = create(auth_client, first_token, "Second", "ADMIN").json()["user_id"]
    second_token = login(auth_client, "Second")["access_token"]
    first_target, second_target = (second_id, accounts["admin"]) if cross else (accounts["admin"], second_id)
    responses = run_pair(auth_app, [
        lambda client: change(client, first_token, first_target, "HOME_USER"),
        lambda client: change(client, second_token, second_target, "HOME_USER"),
    ])
    assert sum(r.status_code == 200 for r in responses) == 1
    assert next(r.status_code for r in responses if r.status_code != 200) in ({401} if cross else {409})
    assert admin_count(db_engine) == 1
    for token, user_id in ((first_token, accounts["admin"]), (second_token, second_id)):
        with db_engine.connect() as conn:
            role = conn.scalar(select(User.role).where(User.user_id == user_id))
        assert auth_client.get("/api/v1/auth/me", headers=bearer(token)).status_code == (200 if role=="ADMIN" else 401)


def test_only_admin_concurrent_demotion_never_mutates(auth_app, auth_client, accounts, db_engine):
    token = login(auth_client)["access_token"]
    before = business_snapshot(db_engine)
    responses = run_pair(auth_app, [lambda client: change(client, token, accounts["admin"], "HOME_USER")]*2)
    assert [r.status_code for r in responses] == [409,409]
    assert business_snapshot(db_engine) == before


def test_login_committed_before_role_change_is_revoked(auth_client, accounts):
    admin = login(auth_client)["access_token"]
    target = login(auth_client, "Nhà")["access_token"]
    assert change(auth_client, admin, accounts["home"], "ADMIN").status_code == 200
    assert auth_client.get("/api/v1/auth/me", headers=bearer(target)).status_code == 401
    assert login(auth_client, "Nhà")["user"]["role"] == "ADMIN"


def test_role_change_between_hash_check_and_session_write_uses_new_role(auth_app, auth_client, accounts, monkeypatch):
    from michan_backend.identity import service
    admin = login(auth_client)["access_token"]
    checked, resume = Event(), Event()
    original = service.verify_password
    def verify(password, hashed):
        result = original(password, hashed)
        checked.set()
        assert resume.wait(15)
        return result
    monkeypatch.setattr(service, "verify_password", verify)
    def target_login():
        with TestClient(auth_app) as client:
            return login(client, "Nhà")
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(target_login)
        try:
            assert checked.wait(15)
            assert change(auth_client, admin, accounts["home"], "ADMIN").status_code == 200
        finally:
            resume.set()
        data = future.result(timeout=15)
    assert data["user"]["role"] == "ADMIN"
    assert auth_client.get("/api/v1/auth/me", headers=bearer(data["access_token"])).status_code == 200


def test_create_revalidates_actor_after_hashing(auth_app, auth_client, accounts, db_engine, monkeypatch):
    from michan_backend.identity import service
    first = login(auth_client)["access_token"]
    second = create(auth_client, first, "Second", "ADMIN").json()["user_id"]
    token = login(auth_client, "Second")["access_token"]
    checked, resume = Event(), Event()
    original = service.hash_password
    def hash_then_wait(password):
        result = original(password)
        checked.set()
        assert resume.wait(15)
        return result
    monkeypatch.setattr(service, "hash_password", hash_then_wait)
    def request():
        with TestClient(auth_app) as client:
            return create(client, token, "Must Not Exist")
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(request)
        try:
            assert checked.wait(15)
            assert change(auth_client, first, second, "HOME_USER").status_code == 200
        finally:
            resume.set()
        response = future.result(timeout=15)
    assert response.status_code == 401
    with db_engine.connect() as conn:
        assert conn.scalar(select(func.count()).select_from(User).where(User.username_normalized == "must not exist")) == 0
