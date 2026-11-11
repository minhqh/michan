from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

import pytest

from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.exc import OperationalError, DBAPIError

from michan_backend.common.db import MutationGuard
from tests.auth_support import login, bearer, business_snapshot
from tests.settings_support import PATH, get_settings, patch
from tests.contract.test_users_api import change


def test_two_admins_same_version_only_one_wins(auth_app, auth_client, accounts, db_engine):
    admin = login(auth_client)["access_token"]
    assert change(auth_client, admin, accounts["home"], "ADMIN").status_code == 200
    second = login(auth_client, "Nhà")["access_token"]
    barrier = Barrier(2, timeout=15)
    def run(item):
        token, values = item
        barrier.wait()
        with TestClient(auth_app) as client:
            return patch(client, token, expected_version=1, **values)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(run, [(admin,{"away_mode":True}),(second,{"automation_mode":"Auto"})]))
    assert sorted(r.status_code for r in responses) == [200,409]
    latest = get_settings(auth_client, admin)
    assert latest["settings_version"] == 2
    assert patch(auth_client, admin, expected_version=latest["settings_version"],
                 suggestion_ttl_seconds=90).status_code == 200


def test_revocation_before_guard_prevents_settings_write(auth_app, auth_client, accounts, db_engine, monkeypatch):
    first = login(auth_client)["access_token"]
    assert change(auth_client, first, accounts["home"], "ADMIN").status_code == 200
    target = login(auth_client, "Nhà")["access_token"]
    from michan_backend.system_settings import service
    original = service.write_transaction
    arrived, resume = Event(), Event()
    def wait_before_guard(*args, **kwargs):
        arrived.set()
        assert resume.wait(15)
        return original(*args, **kwargs)
    monkeypatch.setattr(service, "write_transaction", wait_before_guard)
    def request():
        with TestClient(auth_app) as client:
            return patch(client, target, expected_version=1, away_mode=True)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(request)
        try:
            assert arrived.wait(15)
            assert change(auth_client, first, accounts["home"], "HOME_USER").status_code == 200
            before = business_snapshot(db_engine)
        finally:
            resume.set()
        assert future.result(timeout=15).status_code == 401
    assert business_snapshot(db_engine) == before


def test_transient_retry_preserves_original_version(auth_client, auth_app, db_engine, database_fault):
    token = login(auth_client)["access_token"]
    class SerializationFailure(Exception):
        sqlstate = "40001"
    failures = []
    def fail_once(sql):
        if sql.startswith("UPDATE system_settings") and not failures:
            failures.append(True)
            return True
        return False
    with database_fault(fail_once, lambda: DBAPIError("private", {}, SerializationFailure(), False)):
        response = patch(auth_client, token, expected_version=1, away_mode=True)
    assert response.status_code == 200 and response.json()["settings_version"] == 2
    assert patch(auth_client, token, expected_version=1, away_mode=True).status_code == 409


def test_real_guard_busy_exhaustion_returns_503_not_conflict(auth_client, db_engine):
    token = login(auth_client)["access_token"]
    before = business_snapshot(db_engine)
    with db_engine.connect() as holder:
        holder.execute(update(MutationGuard).values(revision=MutationGuard.revision+1))
        response = patch(auth_client, token, expected_version=1, away_mode=True)
        holder.rollback()
    assert response.status_code == 503 and response.json()["code"] == "STORAGE_UNAVAILABLE"
    assert business_snapshot(db_engine) == before


@pytest.mark.parametrize("intervening", ["version", "revocation"])
def test_retry_revalidates_after_another_commit(auth_client, accounts, db_engine, database_fault, monkeypatch, intervening):
    from michan_backend.common import db
    admin = login(auth_client)["access_token"]
    assert change(auth_client, admin, accounts["home"], "ADMIN").status_code == 200
    target = login(auth_client, "Nhà")["access_token"]
    class SerializationFailure(Exception):
        sqlstate = "40001"
    failures, snapshots = [], []
    def fail_once(sql):
        if sql.startswith("UPDATE system_settings") and not failures:
            failures.append(True)
            return True
        return False
    original = db.transient_lock_error
    def another_commit_after_rollback(error):
        if intervening == "version":
            assert patch(auth_client, admin, expected_version=1, suggestion_ttl_seconds=90).status_code == 200
        else:
            assert change(auth_client, admin, accounts["home"], "HOME_USER").status_code == 200
        snapshots.append(business_snapshot(db_engine))
        return original(error)
    monkeypatch.setattr(db, "transient_lock_error", another_commit_after_rollback)
    with database_fault(fail_once, lambda: DBAPIError("private", {}, SerializationFailure(), False)):
        response = patch(auth_client, target, expected_version=1, away_mode=True)
    assert response.status_code == (409 if intervening == "version" else 401)
    assert business_snapshot(db_engine) == snapshots[0]
