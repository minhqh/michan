import uuid

import pytest

from gateway import models
from gateway.led_arbiter import LedArbiter
from gateway.storage import DurableStorage


@pytest.fixture
def storage(tmp_path):
    instance = DurableStorage(tmp_path / "ledger.db")
    yield instance
    instance.close()


def make_arbiter(storage, clock_status="TRUSTED"):
    return LedArbiter(storage, "gateway-01", lambda: clock_status)


def test_initial_snapshot_is_inactive(storage):
    arbiter = make_arbiter(storage)
    frame = arbiter.current()
    assert frame["type"] == "led.alert.state"
    assert frame["schema_version"] == 3
    assert frame["device_id"] == "led-01"
    assert frame["state"] == "INACTIVE"
    assert frame["reasons"] == []
    assert frame["report_sequence"] == 0
    assert frame["source_revision"] == 0
    assert frame["sync_id"] is None
    assert frame["clock_status"] == "TRUSTED"


def test_transition_bumps_revision_once_and_refresh_keeps_it(storage):
    arbiter = make_arbiter(storage)
    first = arbiter.set_security(True)
    assert first["state"] == "ACTIVE"
    assert first["reasons"] == ["SECURITY"]
    assert first["source_revision"] == 1
    assert first["report_sequence"] == 1

    assert arbiter.set_security(True) is None

    refreshed = arbiter.refresh()
    assert refreshed["source_revision"] == 1
    assert refreshed["report_sequence"] == 2
    assert refreshed["state"] == "ACTIVE"


def test_reason_set_is_sorted_and_revision_tracks_each_transition(storage):
    arbiter = make_arbiter(storage)
    arbiter.set_security(True)
    second = arbiter.set_disconnected(True)
    assert second["reasons"] == ["DISCONNECT", "SECURITY"]
    assert second["source_revision"] == 2

    third = arbiter.set_security(False)
    assert third["reasons"] == ["DISCONNECT"]
    assert third["source_revision"] == 3
    assert third["state"] == "ACTIVE"

    fourth = arbiter.set_disconnected(False)
    assert fourth["reasons"] == []
    assert fourth["state"] == "INACTIVE"
    assert fourth["source_revision"] == 4


def test_new_control_sync_restarts_report_sequence(storage):
    arbiter = make_arbiter(storage)
    arbiter.set_security(True)
    arbiter.refresh()
    sync_id = str(uuid.uuid4())

    bound = arbiter.bind_sync(sync_id)
    assert bound["sync_id"] == sync_id
    assert bound["report_sequence"] == 1
    assert bound["source_revision"] == 1
    assert bound["state"] == "ACTIVE"

    again = arbiter.refresh()
    assert again["report_sequence"] == 2
    assert again["source_revision"] == 1


def test_observed_at_is_strictly_increasing(storage):
    arbiter = make_arbiter(storage)
    frames = [arbiter.set_security(True), arbiter.refresh()]
    frames.append(arbiter.set_disconnected(True))
    frames.append(arbiter.bind_sync(str(uuid.uuid4())))
    frames.append(arbiter.refresh())
    timestamps = [models.parse_timestamp(frame["observed_at"]) for frame in frames]
    for previous, current in zip(timestamps, timestamps[1:]):
        assert current > previous


def test_bind_preserves_latest_source_revision(storage):
    storage.apply_control_sync(
        str(uuid.uuid4()), "led-01", 1, None, 41, None
    )
    arbiter = make_arbiter(storage)
    bound = arbiter.bind_sync(str(uuid.uuid4()))
    assert bound["source_revision"] == 41


def test_bind_sync_uses_restored_security_state(storage):
    storage.apply_control_sync(
        str(uuid.uuid4()), "led-01", 1, None, 0, None
    )
    arbiter = make_arbiter(storage)
    arbiter.restore(security=True)
    bound = arbiter.bind_sync(str(uuid.uuid4()))
    assert bound["state"] == "ACTIVE"
    assert bound["reasons"] == ["SECURITY"]
    assert bound["report_sequence"] == 1


def test_clock_status_is_reported_from_injected_provider(storage):
    arbiter = make_arbiter(storage, clock_status="UNTRUSTED")
    assert arbiter.set_security(True)["clock_status"] == "UNTRUSTED"
    assert arbiter.current()["clock_status"] == "UNTRUSTED"


def test_restore_does_not_emit_a_transition(storage):
    arbiter = make_arbiter(storage)
    arbiter.set_security(True)
    revision = storage.led_snapshot()["source_revision"]
    arbiter.restore(security=False)
    assert arbiter.state == "INACTIVE"
    assert storage.led_snapshot()["source_revision"] == revision
    assert storage.led_snapshot()["state"] == "ACTIVE"
