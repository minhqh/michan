"""T006: original-result identity and conditional evidence constraints."""

from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import MetaData, Table, insert
from sqlalchemy.exc import DBAPIError

from tests.integration.test_command_constraints import accepted


@pytest.fixture
def evidence_rows(dashboard, db_engine, fake_clock):
    metadata = MetaData()
    commands = Table("commands", metadata, autoload_with=db_engine)
    evidence = Table("command_evidence", metadata, autoload_with=db_engine)
    now = fake_clock.utcnow().replace(tzinfo=None)
    first = accepted(
        fake_clock,
        executed_status="SUCCEEDED",
        error_code=None,
        dispatch_started_at=now,
        ack_deadline_at=now + timedelta(seconds=10),
        ack_received_at=now,
        completed_at=now,
        result_version=3,
    )
    second = first | {"cmd_id": str(uuid4()), "device_sequence": 2}
    with db_engine.begin() as connection:
        connection.execute(insert(commands), [first, second])
    value = {
        "evidence_id": str(uuid4()),
        "cmd_id": first["cmd_id"],
        "gateway_id": "test-gateway",
        "device_id": "fan-01",
        "device_sequence": 1,
        "ledger_id": str(uuid4()),
        "kind": "MICROBIT_ACK",
        "canonical_original": "{}",
        "content_sha256": "a" * 64,
        "source_revision": 1,
        "original_connection_id": str(uuid4()),
        "original_received_at": now,
        "applied_at": now,
        "clock_quality": "TRUSTED",
        "first_be_received_at": now,
        "forwarding_connection_id": str(uuid4()),
        "outcome": "APPLIED",
        "confirmed_state": "ON",
        "error_code": None,
        "durably_stored_at": now,
        "backend_committed_at": now,
    }
    return evidence, value, second


@pytest.mark.parametrize("collision", ["identity", "command-kind", "source-revision"])
def test_original_ack_identity_cannot_be_overwritten(
    db_engine, evidence_rows, collision
):
    table, value, second = evidence_rows
    with db_engine.begin() as connection:
        connection.execute(insert(table).values(**value))
    changed = value | {"evidence_id": str(uuid4()), "source_revision": 2}
    if collision == "identity":
        changed["evidence_id"] = value["evidence_id"]
        changed["cmd_id"] = second["cmd_id"]
    elif collision == "source-revision":
        changed.update(cmd_id=second["cmd_id"], device_sequence=2, source_revision=1)
    with pytest.raises(DBAPIError), db_engine.begin() as connection:
        connection.execute(insert(table).values(**changed))


@pytest.mark.parametrize(
    "changes",
    [
        {"outcome": "FAILED", "confirmed_state": None, "error_code": None},
        {
            "kind": "NEVER_FORWARDED",
            "outcome": "NEVER_FORWARDED",
            "source_revision": None,
            "confirmed_state": None,
            "applied_at": None,
            "original_received_at": None,
            "error_code": None,
        },
        {"outcome": "APPLIED", "confirmed_state": None},
        {"source_revision": 0},
        {"clock_quality": "UNRELIABLE"},
        {"ledger_id": "not-uuid"},
        {"content_sha256": "bad"},
        {"kind": "UNKNOWN"},
    ],
    ids=[
        "failed-needs-reason",
        "refusal-needs-reason",
        "applied-needs-state",
        "revision",
        "clock",
        "ledger",
        "digest",
        "kind",
    ],
)
def test_malformed_evidence_never_satisfies_storage(db_engine, evidence_rows, changes):
    table, value, _ = evidence_rows
    with pytest.raises(DBAPIError), db_engine.begin() as connection:
        connection.execute(insert(table).values(**(value | changes)))


def test_valid_failure_and_positive_refusal_are_distinct(db_engine, evidence_rows):
    table, value, second = evidence_rows
    failed = value | {
        "outcome": "FAILED",
        "confirmed_state": None,
        "error_code": "DEVICE_FAILURE",
    }
    refusal = value | {
        "cmd_id": second["cmd_id"],
        "evidence_id": str(uuid4()),
        "device_sequence": 2,
        "kind": "NEVER_FORWARDED",
        "outcome": "NEVER_FORWARDED",
        "source_revision": None,
        "confirmed_state": None,
        "applied_at": None,
        "original_received_at": None,
        "error_code": "COMMAND_EXPIRED",
    }
    with db_engine.begin() as connection:
        connection.execute(insert(table), [failed, refusal])
