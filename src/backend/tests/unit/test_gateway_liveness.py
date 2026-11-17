from datetime import timedelta

import pytest

from michan_backend.gateway.session import GatewayState


@pytest.mark.parametrize("elapsed,valid", [(59.999, True), (60, False), (60.001, False)])
def test_heartbeat_strict_deadline_and_no_resurrection(fake_clock, elapsed, valid):
    owner = GatewayState("test-gateway", fake_clock)
    context, _ = owner.replace(lambda c: None)
    fake_clock.advance(monotonic_ns=20_000_000_000)
    challenge = owner.heartbeat_due(context)
    assert len(challenge) == 32
    fake_clock.advance(monotonic_ns=int((elapsed - 20) * 1_000_000_000))
    assert owner.heartbeat(context, challenge) is valid
    assert owner.snapshot("test-gateway")[0] == ("ONLINE" if valid else "OFFLINE")
    assert not owner.heartbeat(context, challenge)


def test_observations_do_not_renew_and_utc_rollback_does_not_reorder(fake_clock):
    owner = GatewayState("test-gateway", fake_clock)
    context, _ = owner.replace(lambda c: None)
    original = fake_clock.utcnow()
    fake_clock.advance(monotonic_ns=59_000_000_000, wall_seconds=59)
    assert owner.observe(context)
    high_water = owner.high_water
    fake_clock.advance(monotonic_ns=1_000_000_000, wall_seconds=-100)
    assert owner.snapshot("test-gateway")[0] == "OFFLINE"
    assert owner.high_water == high_water == original + timedelta(seconds=59)
    assert not owner.observe(context)
    new, _ = owner.replace(lambda c: None)
    assert owner.is_online(new)
    owner.revoke(context)
    assert owner.is_online(new)


def test_pending_sequence_flush_does_not_clear_new_observation(fake_clock):
    owner = GatewayState("test-gateway", fake_clock)
    context, _ = owner.replace(lambda c: None)
    pending = owner.pending
    fake_clock.advance(wall_seconds=1)
    owner.observe(context)
    owner.flushed(pending[0])
    assert owner.pending is not None and owner.pending[0] > pending[0]
    owner.flushed(owner.pending[0])
    assert owner.pending is None
