from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from michan_backend.system_settings.gateway_port import (
    GatewayConnectionContext,
    InvalidGatewayConnection,
)


def state(clock):
    from michan_backend.gateway.session import GatewayState
    return GatewayState("test-gateway", clock)


def test_object_identity_and_preparing_ready_scope(fake_clock):
    owner = state(fake_clock)
    def ready(context):
        assert owner.snapshot("test-gateway") == ("UNKNOWN", None)
        with owner.current_connection(context):
            pass
        with pytest.raises(InvalidGatewayConnection), owner.business(context):
            pass
    context, _ = owner.replace(ready)
    copied = GatewayConnectionContext(context.gateway_id, context.connection_id)
    with pytest.raises(InvalidGatewayConnection), owner.current_connection(copied):
        pass
    with owner.business(context):
        pass


def test_replacement_waits_for_admitted_operation_and_revoke_is_nonblocking(fake_clock):
    owner = state(fake_clock)
    old, _ = owner.replace(lambda c: None)
    entered, release, replaced = Event(), Event(), Event()
    def admitted():
        with owner.business(old):
            entered.set()
            assert release.wait(5)
            # Nested service gate remains valid for already-admitted transaction.
            with owner.current_connection(old):
                return "committed"
    def replace():
        value = owner.replace(lambda c: None)
        replaced.set()
        return value
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(admitted)
        assert entered.wait(5)
        second = pool.submit(replace)
        try:
            assert not replaced.wait(0.05)
            owner.revoke(old)
            assert owner.snapshot("test-gateway")[0] == "OFFLINE"
        finally:
            release.set()
        assert first.result(5) == "committed"
        new, _ = second.result(5)
    assert owner.snapshot("test-gateway")[0] == "ONLINE"
    owner.revoke(old)
    assert owner.is_online(new)
    with pytest.raises(InvalidGatewayConnection), owner.business(old):
        pass


def test_failed_ready_does_not_revive_old_session(fake_clock):
    owner = state(fake_clock)
    old, _ = owner.replace(lambda c: None)
    def fail(context):
        raise RuntimeError("ready failure")
    with pytest.raises(RuntimeError):
        owner.replace(fail)
    assert not owner.is_online(old)
    assert owner.snapshot("test-gateway")[0] == "OFFLINE"


def test_candidate_disconnect_before_admission_does_not_replace(fake_clock):
    owner = state(fake_clock)
    old, _ = owner.replace(lambda c: None)
    with pytest.raises(InvalidGatewayConnection):
        owner.replace(lambda c: pytest.fail("ready must not run"), alive=lambda: False)
    assert owner.is_online(old)
