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


def bind_command(storage, revision, evidence_revision=None):
    """Create a command row for led-01, optionally with ACK evidence."""
    cmd_id = str(uuid.uuid4())
    now = models.now_rfc3339()
    connection_id = str(uuid.uuid4())
    record = {
        "cmd_id": cmd_id,
        "device_id": "led-01",
        "device_sequence": 1,
        "intent": "SET_STATE",
        "requested_state": "ON",
        "accepted_at": now,
        "dispatch_started_at": now,
        "execute_before": now,
        "manual_override_until": None,
        "original_connection_id": connection_id,
        "command_source": "UI_BUTTON",
        "source_revision": revision,
    }
    evidence = None
    if evidence_revision is not None:
        evidence = {
            "evidence_id": str(uuid.uuid4()),
            "cmd_id": cmd_id,
            "gateway_id": "gateway-01",
            "device_id": "led-01",
            "device_sequence": 1,
            "ledger_id": storage.ledger_id,
            "original_connection_id": connection_id,
            "kind": "MICROBIT_ACK",
            "source_revision": evidence_revision,
            "intent": "SET_STATE",
            "requested_state": "ON",
            "outcome": "APPLIED",
            "confirmed_state": "ON",
            "error_code": None,
            "applied_at": now,
            "gateway_ack_received_at": now,
            "clock_quality": "TRUSTED",
            "durably_stored_at": now,
            "stored_manual_override_until": None,
        }
    return storage.insert_command(
        record, "EVIDENCE" if evidence else "MAY_SEND", evidence
    )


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
    # A revision floor already announced to the Backend is not an LED revision:
    # the first observation must get a fresh revision above the floor.
    storage.apply_control_sync(
        str(uuid.uuid4()), "led-01", 1, None, 41, None
    )
    arbiter = make_arbiter(storage)
    bound = arbiter.bind_sync(str(uuid.uuid4()))
    assert bound["source_revision"] == 42
    assert bound["report_sequence"] == 1
    assert storage.get_device_state("led-01")["source_revision"] == 42


def test_resync_after_command_keeps_independent_led_revision(storage):
    arbiter = make_arbiter(storage)
    first = arbiter.bind_sync(str(uuid.uuid4()))
    assert first["source_revision"] == 1

    assert storage.allocate_source_revision("led-01") == 2
    command = bind_command(storage, 2, evidence_revision=2)
    resynced = arbiter.bind_sync(str(uuid.uuid4()))
    assert resynced["source_revision"] == 1
    assert resynced["report_sequence"] == 1
    assert resynced["sync_id"] != first["sync_id"]
    assert storage.get_device_state("led-01")["source_revision"] == 2
    assert storage.get_command(command["cmd_id"])["evidence"]["source_revision"] == 2


def test_restore_changed_semantics_gets_new_revision_on_bind(storage):
    arbiter = make_arbiter(storage)
    assert arbiter.bind_sync(str(uuid.uuid4()))["source_revision"] == 1

    arbiter.restore(security=True, disconnected=True)
    bound = arbiter.bind_sync(str(uuid.uuid4()))
    assert bound["state"] == "ACTIVE"
    assert bound["reasons"] == ["DISCONNECT", "SECURITY"]
    assert bound["source_revision"] == 2
    assert bound["report_sequence"] == 1
    assert storage.led_snapshot()["reasons"] == ["DISCONNECT", "SECURITY"]


def test_bind_replaces_colliding_led_revision_without_changing_commands(storage):
    # Legacy databases may hold an LED snapshot that already owns a command's
    # revision, both in the column and in the evidence JSON.
    column_command = bind_command(storage, 2)
    evidence_command = bind_command(storage, None, evidence_revision=2)
    with storage._atomic():
        storage._conn.execute(
            "UPDATE device_control_state SET source_revision = 2 "
            "WHERE device_id = 'led-01'"
        )
        storage._conn.execute(
            "UPDATE led_state SET source_revision = 2 WHERE id = 1"
        )

    arbiter = make_arbiter(storage)
    bound = arbiter.bind_sync(str(uuid.uuid4()))
    assert bound["source_revision"] == 3
    assert bound["report_sequence"] == 1
    assert bound["state"] == "INACTIVE"
    assert bound["reasons"] == []
    assert storage.get_device_state("led-01")["source_revision"] == 3
    assert storage.get_command(column_command["cmd_id"])["source_revision"] == 2
    assert (
        storage.get_command(evidence_command["cmd_id"])["evidence"][
            "source_revision"
        ]
        == 2
    )


def test_transition_after_resync_bumps_above_device_counter(storage):
    storage.apply_control_sync(
        str(uuid.uuid4()), "led-01", 1, None, 5, None
    )
    arbiter = make_arbiter(storage)
    bound = arbiter.bind_sync(str(uuid.uuid4()))
    assert bound["source_revision"] == 6
    assert bound["report_sequence"] == 1

    assert storage.allocate_source_revision("led-01") == 7
    resynced = arbiter.bind_sync(str(uuid.uuid4()))
    assert resynced["source_revision"] == 6
    assert resynced["report_sequence"] == 1

    assert arbiter.refresh()["source_revision"] == 6
    changed = arbiter.set_security(True)
    assert changed["source_revision"] == 8
    assert changed["report_sequence"] == 3
    assert storage.get_device_state("led-01")["source_revision"] == 8

    refreshed = arbiter.refresh()
    assert refreshed["source_revision"] == 8
    assert refreshed["report_sequence"] == 4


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
