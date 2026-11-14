"""DRAFT-MOCK only: current connection, receipt durability, order and retry."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

import pytest
from tests.auth_support import login, business_snapshot
from tests.settings_support import get_settings, patch
from tests.integration.gateway_fixtures import gateway_adapter
from tests.contract.test_gateway_settings_contract import receipt_payload

pytestmark = pytest.mark.gateway_mock


@pytest.mark.parametrize("overrides,result", [
    ({"gateway_id": "other"}, "invalid"), ({"schema_version": 2}, "invalid"),
    ({"config_version": 0}, "invalid"), ({"config_version": 2}, "invalid"),
    ({"config_version": True}, "invalid"), ({"cmd_id": "command"}, "invalid"),
])
def test_invalid_receipt_has_no_side_effect(auth_client, gateway_adapter, db_engine, overrides, result):
    login(auth_client)
    context = gateway_adapter.connect("current")
    before = business_snapshot(db_engine)
    assert gateway_adapter.receive(context, {**receipt_payload(), **overrides}) == result
    assert business_snapshot(db_engine) == before


def test_duplicate_and_reconnect_require_current_receipt(auth_client, gateway_adapter, db_engine, fake_clock):
    token = login(auth_client)["access_token"]
    old = gateway_adapter.connect("old")
    assert gateway_adapter.receive(old) == "accepted"
    before = business_snapshot(db_engine)
    fake_clock.advance(wall_seconds=30)
    assert gateway_adapter.receive(old) == "duplicate"
    assert business_snapshot(db_engine) == before
    current = gateway_adapter.connect("new")
    assert get_settings(auth_client, token)["gateway_sync"]["status"] == "PENDING"
    before = business_snapshot(db_engine)
    assert gateway_adapter.receive(old) == "invalid"
    assert business_snapshot(db_engine) == before
    assert gateway_adapter.receive(current) == "accepted"
    assert get_settings(auth_client, token)["gateway_sync"]["status"] == "SYNCED"


def test_update_between_send_and_receipt_stays_pending_until_latest(auth_client, gateway_adapter, db_engine, fake_clock):
    token = login(auth_client)["access_token"]
    context = gateway_adapter.connect("current")
    old_receipt = gateway_adapter.gateway.receipt()
    assert patch(auth_client, token, expected_version=1, temperature_threshold=35).status_code == 200
    before = business_snapshot(db_engine)
    assert gateway_adapter.receive(context, old_receipt) == "stale"
    assert business_snapshot(db_engine) == before
    fake_clock.advance(monotonic_ns=5_000_000_000)
    assert gateway_adapter.retry_tick() is True
    assert gateway_adapter.sent[-1].config_version == 2
    assert gateway_adapter.receive(context) == "accepted"


def test_mock_gateway_never_replaces_newer_or_equal_with_conflicting_payload(auth_client, gateway_adapter):
    from michan_backend.system_settings.gateway_port import GatewaySnapshot
    token = login(auth_client)["access_token"]
    gateway_adapter.connect("current")
    old = gateway_adapter.sent[-1]
    assert patch(auth_client, token, expected_version=1, temperature_threshold=35).status_code == 200
    gateway_adapter.send_latest()
    newer = gateway_adapter.gateway.persisted
    assert gateway_adapter.gateway.apply(old) == "stale"
    assert gateway_adapter.gateway.persisted == newer
    assert gateway_adapter.gateway.apply(newer) == "duplicate"
    payload = newer.model_dump()
    payload["settings"]["temperature_threshold"] = 36
    conflict = GatewaySnapshot.model_validate(payload)
    assert gateway_adapter.gateway.apply(conflict) == "invalid"
    assert gateway_adapter.gateway.persisted == newer


def test_concurrent_duplicate_receipts_write_once(auth_client, gateway_adapter, db_engine):
    login(auth_client)
    context = gateway_adapter.connect("current")
    barrier = Barrier(2, timeout=15)
    def receive():
        barrier.wait()
        return gateway_adapter.receive(context)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.submit(receive), pool.submit(receive)
        assert sorted([first.result(15), second.result(15)]) == ["accepted", "duplicate"]


def test_receipt_database_failure_rolls_back(auth_client, gateway_adapter, db_engine, database_fault):
    from sqlalchemy.exc import OperationalError
    login(auth_client)
    context = gateway_adapter.connect("current")
    before = business_snapshot(db_engine)
    with database_fault(lambda sql: sql.startswith("UPDATE gateway_sync_state"),
                        lambda: OperationalError("private", {}, RuntimeError("fault"))):
        with pytest.raises(OperationalError):
            gateway_adapter.receive(context)
    assert business_snapshot(db_engine) == before


def test_replacement_waits_for_receipt_then_clears_old_ack(auth_client, gateway_adapter, monkeypatch):
    from michan_backend.system_settings import repository
    token = login(auth_client)["access_token"]
    old = gateway_adapter.connect("old")
    entered, release = Event(), Event()
    original = repository.record_receipt
    def wait_inside_guard(*args, **kwargs):
        entered.set()
        assert release.wait(15)
        return original(*args, **kwargs)
    monkeypatch.setattr(repository, "record_receipt", wait_inside_guard)
    with ThreadPoolExecutor(max_workers=2) as pool:
        receipt = pool.submit(gateway_adapter.receive, old)
        try:
            assert entered.wait(15)
            ready = pool.submit(gateway_adapter.connect, "new")
        finally:
            release.set()
        assert receipt.result(15) == "accepted"
        current = ready.result(15)
    assert get_settings(auth_client, token)["gateway_sync"]["status"] == "PENDING"
    assert gateway_adapter.receive(old) == "invalid"
    assert gateway_adapter.receive(current) == "accepted"


def test_self_declared_copy_of_current_context_is_rejected(auth_client, gateway_adapter, db_engine):
    from michan_backend.system_settings.gateway_port import GatewayConnectionContext
    login(auth_client)
    current = gateway_adapter.connect("current")
    forged = GatewayConnectionContext(current.gateway_id, current.connection_id)
    before = business_snapshot(db_engine)
    assert gateway_adapter.receive(forged) == "invalid"
    assert business_snapshot(db_engine) == before


def test_receipt_waiting_for_write_rechecks_new_desired(auth_client, gateway_adapter, db_engine, monkeypatch):
    from michan_backend.system_settings import service
    token = login(auth_client)["access_token"]
    context = gateway_adapter.connect("current")
    old_receipt = gateway_adapter.gateway.receipt()
    entered, release = Event(), Event()
    original = service.write_transaction
    def wait_before_guard(factory, operation, **kwargs):
        if operation.__name__ == "acknowledge":
            entered.set()
            assert release.wait(15)
        return original(factory, operation, **kwargs)
    monkeypatch.setattr(service, "write_transaction", wait_before_guard)
    with ThreadPoolExecutor(max_workers=1) as pool:
        receipt = pool.submit(gateway_adapter.receive, context, old_receipt)
        try:
            assert entered.wait(15)
            assert patch(auth_client, token, expected_version=1, temperature_threshold=34).status_code == 200
            before = business_snapshot(db_engine)
        finally:
            release.set()
        assert receipt.result(15) == "stale"
    assert business_snapshot(db_engine) == before


def test_ready_clears_receipt_only_after_successful_transaction(auth_client, gateway_adapter, db_engine, database_fault):
    from sqlalchemy.exc import OperationalError
    login(auth_client)
    current = gateway_adapter.connect("first")
    assert gateway_adapter.receive(current) == "accepted"
    before = business_snapshot(db_engine)
    with database_fault(lambda sql: sql.startswith("UPDATE gateway_sync_state"),
                        lambda: OperationalError("private", {}, RuntimeError("fault"))):
        with pytest.raises(OperationalError):
            gateway_adapter.connect("second")
    assert business_snapshot(db_engine) == before
    assert len(gateway_adapter.sent) == 1


def test_gateway_callbacks_preserve_settings_identity_and_external_locks(auth_app, auth_client, gateway_adapter, db_engine):
    from copy import deepcopy
    login(auth_client)
    locks = {"fan-1": {"until": 900}, "light-2": {"until": 1200}}
    original_locks = deepcopy(locks)
    auth_app.state.manual_overrides = locks
    calls = []
    auth_app.state.command = lambda *args, **kwargs: calls.append((args, kwargs))
    before = business_snapshot(db_engine)
    current = gateway_adapter.connect("one")
    assert gateway_adapter.receive(current) == "accepted"
    second = gateway_adapter.connect("two")
    assert gateway_adapter.receive(current) == "invalid"
    assert gateway_adapter.receive(second) == "accepted"
    after = business_snapshot(db_engine)
    # Guard and receipt metadata are the only permitted write sets here.
    assert after[1:4] == before[1:4]
    assert locks == original_locks and calls == []
