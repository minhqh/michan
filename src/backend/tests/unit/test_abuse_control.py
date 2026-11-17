import importlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

from michan_backend.common.errors import Problem


def limiter(clock):
    return importlib.import_module("michan_backend.common.abuse_control").AbuseControl(clock)


def admit(control, ip="ip", operation="getCurrentUser", user_id="user"):
    control.precheck(ip, operation)
    control.admit(ip, operation, user_id=user_id)


def expect_limit(call, retry=60):
    with pytest.raises(Problem) as error:
        call()
    assert error.value.code == "RATE_LIMITED"
    assert error.value.retry_after == retry


def test_all_operations_match_contract_budgets():
    module = importlib.import_module("michan_backend.common.abuse_control")
    document = json.loads((Path(__file__).resolve().parents[4] /
                          "src/backend/contracts/drafts/core/openapi.core.draft.json").read_text(encoding="utf-8"))
    operations = {op["operationId"]: op["x-abuse-protection"]["budgets"]
                  for path in document["paths"].values() for op in path.values()}
    assert operations == {operation: ["global", group] for operation, group in module.OPERATION_GROUPS.items() if operation != "frontendEvents"}
    assert module.OPERATION_GROUPS["frontendEvents"] == "reads"
    policy = document["x-abuse-policy"]
    assert {group: budget["limit"] for group, budget in policy["budgets"].items()} == module.LIMITS
    assert policy["window_seconds"] * 1_000_000_000 == module.WINDOW_NS


@pytest.mark.parametrize(("operation", "budget"), [("login", 10), ("getCurrentUser", 120), ("logout", 20)])
def test_exact_limits_and_precheck_never_debits(fake_clock, operation, budget):
    control = limiter(fake_clock)
    for _ in range(500):
        control.precheck("ip", operation)
    assert control.snapshot() == {}
    for _ in range(budget):
        admit(control, operation=operation, user_id=None if operation=="login" else "user")
    before = control.snapshot()
    expect_limit(lambda: admit(control, operation=operation, user_id=None if operation=="login" else "user"))
    assert control.snapshot() == before


def test_global_limit_even_without_identity(fake_clock):
    control = limiter(fake_clock)
    for _ in range(300):
        admit(control, operation="getCurrentUser", user_id=None)
    before = control.snapshot()
    expect_limit(lambda: admit(control, user_id=None))
    assert control.snapshot() == before


def test_user_full_does_not_debit_ip_and_ip_full_does_not_debit_user(fake_clock):
    control = limiter(fake_clock)
    for _ in range(120):
        admit(control, "first")
    before = control.snapshot()
    expect_limit(lambda: admit(control, "second"))
    assert control.snapshot() == before
    for _ in range(300):
        admit(control, "third", user_id=None)
    before = control.snapshot()
    expect_limit(lambda: admit(control, "third", user_id="another"))
    assert control.snapshot() == before


def test_read_write_groups_and_users_are_separate(fake_clock):
    control = limiter(fake_clock)
    for i in range(120):
        admit(control, operation=("getCurrentUser", "listUsers", "readSystemSettings")[i % 3])
    expect_limit(lambda: admit(control, operation="listUsers"))
    for i in range(20):
        admit(control, operation=("createUser", "changeUserRole", "patchSystemSettings", "logout")[i % 4])
    expect_limit(lambda: admit(control, operation="logout"))
    admit(control, user_id="another")


def test_rolling_window_exact_boundary_and_blocked_does_not_extend(fake_clock):
    fake_clock.advance(monotonic_ns=59_500_000_000)
    control = limiter(fake_clock)
    for _ in range(10):
        admit(control, operation="login", user_id=None)
    fake_clock.advance(monotonic_ns=500_000_000)  # clock minute changed, budget remains full
    expect_limit(lambda: admit(control, operation="login", user_id=None), 60)
    fake_clock.advance(monotonic_ns=59_499_999_999)
    expect_limit(lambda: admit(control, operation="login", user_id=None), 1)
    fake_clock.advance(monotonic_ns=1)
    admit(control, operation="login", user_id=None)
    assert sum(len(values) for values in control.snapshot().values()) == 2


def test_retry_after_is_ceiling_of_maximum_applicable_wait(fake_clock):
    control = limiter(fake_clock)
    for _ in range(120):
        admit(control, "user-ip")
    fake_clock.advance(monotonic_ns=20_200_000_000)
    for _ in range(300):
        admit(control, "global-ip", user_id=None)
    expect_limit(lambda: control.admit("global-ip", "getCurrentUser", user_id="user"), 60)
    expect_limit(lambda: control.admit("new-ip", "getCurrentUser", user_id="user"), 40)


def test_final_recheck_prevents_race_over_admission(fake_clock):
    control = limiter(fake_clock)
    for _ in range(117):
        admit(control)
    barrier = Barrier(12, timeout=10)
    def worker(_):
        control.precheck("ip", "getCurrentUser")
        barrier.wait()
        try:
            control.admit("ip", "getCurrentUser", user_id="user")
            return True
        except Problem as error:
            assert error.code == "RATE_LIMITED"
            return False
    with ThreadPoolExecutor(max_workers=12) as pool:
        assert sum(pool.map(worker, range(12))) == 3
    assert sorted(map(len, control.snapshot().values())) == [120, 120]


def test_counter_failure_is_poisoned_and_never_partially_admitted(fake_clock, monkeypatch):
    control = limiter(fake_clock)
    admit(control)
    before = control.snapshot()
    def fail(updated):
        raise RuntimeError("counter unavailable")
    monkeypatch.setattr(control, "_commit", fail)
    with pytest.raises(Problem) as error:
        admit(control)
    assert error.value.code == "ABUSE_CONTROL_UNAVAILABLE"
    assert control.snapshot() == before
    monkeypatch.undo()
    with pytest.raises(Problem) as error:
        admit(control)
    assert error.value.code == "ABUSE_CONTROL_UNAVAILABLE"


def test_restart_only_resets_counters_and_inactive_keys_are_pruned(fake_clock):
    control = limiter(fake_clock)
    admit(control)
    assert limiter(fake_clock).snapshot() == {}
    fake_clock.advance(monotonic_ns=60_000_000_000)
    control.precheck("another", "getCurrentUser")
    assert control.snapshot() == {}
