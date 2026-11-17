"""TC-C10: durable marker, reconciliation and LED shape defenses."""

from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import MetaData, Table, insert
from sqlalchemy.exc import DBAPIError

from tests.integration.test_command_constraints import accepted, rejected


@pytest.fixture
def shapes(dashboard, db_engine, fake_clock):
    metadata = MetaData()
    tables = {
        name: Table(name, metadata, autoload_with=db_engine)
        for name in (
            "commands",
            "command_dispatches",
            "command_reconciliations",
            "led_alert_observations",
        )
    }
    command = accepted(fake_clock)
    with db_engine.begin() as connection:
        connection.execute(insert(tables["commands"]).values(**command))
    now = fake_clock.utcnow().replace(tzinfo=None)
    values = {
        "command_dispatches": {
            "cmd_id": command["cmd_id"],
            "accepted_process_id": str(uuid4()),
            "admitted_connection_id": str(uuid4()),
            "phase": "NEVER_STARTED",
            "dispatch_connection_id": None,
            "dispatch_process_id": None,
            "dispatch_payload": None,
            "payload_sha256": None,
            "marker_at": None,
            "closed_reason": None,
        },
        "command_reconciliations": {
            "cmd_id": command["cmd_id"],
            "query_id": None,
            "query_started_at": None,
            "query_deadline_at": None,
            "next_query_not_before": None,
            "query_process_id": None,
            "query_connection_id": None,
            "last_outcome": None,
        },
        "led_alert_observations": {
            "device_id": "led-01",
            "gateway_id": "test-gateway",
            "ledger_id": str(uuid4()),
            "source_revision": 1,
            "state": "INACTIVE",
            "reasons": "[]",
            "sync_id": str(uuid4()),
            "forwarding_connection_id": str(uuid4()),
            "process_id": str(uuid4()),
            "report_sequence": 1,
            "observed_at": now,
            "received_at": now,
            "valid_until": now + timedelta(seconds=8),
            "clock_status": "TRUSTED",
            "semantic_sha256": "a" * 64,
        },
    }
    return tables, values, now


@pytest.mark.parametrize(
    "table,change",
    [
        ("command_dispatches", {"accepted_process_id": "bad"}),
        ("command_dispatches", {"phase": "MAY_HAVE_SENT"}),
        ("command_dispatches", {"dispatch_payload": "{}"}),
        ("command_dispatches", {"phase": "UNKNOWN"}),
        ("command_dispatches", {"closed_reason": "raw secret"}),
        ("command_reconciliations", {"query_id": "bad"}),
        ("command_reconciliations", {"query_process_id": "bad"}),
        ("command_reconciliations", {"last_outcome": "APPLIED"}),
        ("led_alert_observations", {"state": "ACTIVE"}),
        ("led_alert_observations", {"reasons": '["SECURITY"]'}),
        (
            "led_alert_observations",
            {"state": "ACTIVE", "reasons": '["SECURITY","DISCONNECT"]'},
        ),
        (
            "led_alert_observations",
            {"state": "ACTIVE", "reasons": '["SECURITY","SECURITY"]'},
        ),
        ("led_alert_observations", {"state": "BLINK"}),
        ("led_alert_observations", {"source_revision": 0}),
        ("led_alert_observations", {"report_sequence": 0}),
        ("led_alert_observations", {"ledger_id": "bad"}),
        ("led_alert_observations", {"sync_id": "bad"}),
        ("led_alert_observations", {"process_id": "bad"}),
        ("led_alert_observations", {"clock_status": "ABSENT"}),
        ("led_alert_observations", {"semantic_sha256": "g" * 64}),
        ("led_alert_observations", {"semantic_sha256": "A" * 64}),
        ("led_alert_observations", {"gateway_id": "other"}),
    ],
    ids=[f"shape-{n:02}" for n in range(22)],
)
def test_storage_shape_rejects_invalid(db_engine, shapes, table, change):
    tables, values, _ = shapes
    with pytest.raises(DBAPIError), db_engine.begin() as connection:
        connection.execute(insert(tables[table]).values(**(values[table] | change)))


def test_closed_marker_keeps_provenance_without_claiming_never_sent(db_engine, shapes):
    tables, values, now = shapes
    value = values["command_dispatches"] | {
        "phase": "CLOSED",
        "marker_at": now,
        "dispatch_payload": "{}",
        "payload_sha256": "a" * 64,
        "dispatch_connection_id": str(uuid4()),
        "dispatch_process_id": str(uuid4()),
        "closed_reason": "ACK_TIMEOUT",
    }
    with db_engine.begin() as connection:
        connection.execute(insert(tables["command_dispatches"]).values(**value))


def test_operation_null_cannot_bypass_http_identity(
    dashboard, accounts, db_engine, fake_clock
):
    table = Table("commands", MetaData(), autoload_with=db_engine)
    value = rejected(
        fake_clock,
        user_id=accounts["home"],
        client_request_id=str(uuid4()),
        operation=None,
        command_source="UI_BUTTON",
    )
    with pytest.raises(DBAPIError), db_engine.begin() as connection:
        connection.execute(insert(table).values(**value))


@pytest.mark.parametrize("column", ["payload_sha256"])
def test_marker_digest_is_lowercase_hex(db_engine, shapes, column):
    tables, values, now = shapes
    value = values["command_dispatches"] | {
        "phase": "MAY_HAVE_SENT",
        "marker_at": now,
        "dispatch_payload": "{}",
        "payload_sha256": "g" * 64,
        "dispatch_connection_id": str(uuid4()),
        "dispatch_process_id": str(uuid4()),
    }
    with pytest.raises(DBAPIError), db_engine.begin() as connection:
        connection.execute(insert(tables["command_dispatches"]).values(**value))
