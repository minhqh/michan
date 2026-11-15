from michan_backend.gateway.router import Handshakes
from michan_backend.gateway.session import GatewayState


def test_sliding_rate_exact_boundary_reject_does_not_append(fake_clock):
    state = GatewayState("test-gateway", fake_clock)
    for _ in range(10):
        assert state.admit_rate("telemetry")
    assert not state.admit_rate("telemetry")
    assert len(state.telemetry_admissions) == 10
    state.replace(lambda context: None)
    assert not state.admit_rate("telemetry")
    fake_clock.advance(monotonic_ns=999_999_999)
    assert not state.admit_rate("telemetry")
    fake_clock.advance(monotonic_ns=1)
    assert state.admit_rate("telemetry")
    assert len(state.telemetry_admissions) == 1
    assert all(state.admit_rate("control") for _ in range(20))
    assert not state.admit_rate("control")


def test_handshake_windows_evict_expired_peers_and_bound_memory():
    budget = Handshakes()
    for index in range(60):
        assert budget.admit(str(index), 0)
        budget.candidate = False
    assert not budget.admit("overflow", 1)
    assert len(budget.peers) == 60
    assert budget.admit("new", 60)
    assert len(budget.peers) == 1
