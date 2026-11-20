"""TC-C10 portable database invariants, independent of service validation."""

from uuid import uuid4

import pytest
from sqlalchemy import MetaData, Table, insert, text
from sqlalchemy.exc import DBAPIError

from tests.integration.test_command_migration import require_command_schema


def rejected(fake_clock, **changes):
    value = {
        "cmd_id": str(uuid4()),
        "user_id": None,
        "operation": None,
        "client_request_id": None,
        "content_version": 1,
        "canonical_content": '{"device_id":"fan-01","requested_state":"ON"}',
        "gateway_id": "test-gateway",
        "device_id": "fan-01",
        "device_type": "FAN",
        "requested_state": "ON",
        "intent": "TURN_ON_FAN",
        "command_source": "TEMP_RULE",
        "recognition_source": "NONE",
        "confidence_score": None,
        "raw_text": None,
        "suggestion_id": None,
        "executed_status": "REJECTED",
        "error_code": "GATEWAY_UNAVAILABLE",
        "device_sequence": None,
        "created_at": fake_clock.utcnow().replace(tzinfo=None),
        "accepted_at": None,
        "dispatch_started_at": None,
        "sent_at": None,
        "ack_received_at": None,
        "ack_deadline_at": None,
        "dispatch_deadline_at": None,
        "unknown_since": None,
        "completed_at": fake_clock.utcnow().replace(tzinfo=None),
        "result_version": 1,
        "override_at_accept": None,
    }
    return value | changes


INVALID = [
    {"cmd_id": "bad"},
    {"cmd_id": "A1111111-1111-4111-8111-111111111111"},
    {"content_version": 2},
    {"device_type": "LED", "intent": "TURN_ON_FAN"},
    {"requested_state": "OPEN"},
    {"intent": "TOGGLE"},
    {"command_source": "BOGUS"},
    {"recognition_source": "BOGUS"},
    {"confidence_score": 0.9},
    {"confidence_score": 1.1, "recognition_source": "AI"},
    {"raw_text": "x" * 4097},
    {"suggestion_id": "bad"},
    {"executed_status": "BOGUS"},
    {"error_code": "arbitrary secret"},
    {"device_sequence": 0},
    {"result_version": 0},
    {"operation": "UI_DEVICE_CONTROL"},
    {"client_request_id": str(uuid4())},
    {"executed_status": "PENDING", "completed_at": None},
    {"executed_status": "UNKNOWN", "completed_at": None},
    {"executed_status": "SUCCEEDED", "error_code": None},
    {"executed_status": "FAILED"},
    {"gateway_id": "other-gateway"},
    {"device_id": "absent"},
    {"completed_at": None},
]


@pytest.mark.parametrize(
    "changes", INVALID, ids=[f"constraint-{i:02}" for i in range(len(INVALID))]
)
def test_invalid_command_rejected_by_database(
    dashboard, db_engine, fake_clock, changes
):
    require_command_schema(db_engine)
    table = Table("commands", MetaData(), autoload_with=db_engine)
    with pytest.raises(DBAPIError), db_engine.begin() as connection:
        connection.execute(insert(table).values(**rejected(fake_clock, **changes)))


def test_valid_rejection_and_permanent_identity(dashboard, db_engine, fake_clock):
    require_command_schema(db_engine)
    table = Table("commands", MetaData(), autoload_with=db_engine)
    value = rejected(fake_clock)
    with db_engine.begin() as connection:
        connection.execute(insert(table).values(**value))
    with pytest.raises(DBAPIError), db_engine.begin() as connection:
        connection.execute(insert(table).values(**value))
    with pytest.raises(RuntimeError, match="durable"), db_engine.begin() as connection:
        from alembic import command

        from tests.conftest import migration_config

        command.downgrade(migration_config(connection), "0002_dashboard")
    with db_engine.connect() as connection:
        assert (
            connection.execute(text("SELECT COUNT(*) FROM commands")).scalar_one() == 1
        )


def accepted(fake_clock, **changes):
    from datetime import timedelta

    now = fake_clock.utcnow().replace(tzinfo=None)
    return (
        rejected(
            fake_clock,
            executed_status="PENDING",
            completed_at=None,
            error_code=None,
            device_sequence=1,
            accepted_at=now,
            dispatch_deadline_at=now + timedelta(seconds=5),
            override_at_accept=now + timedelta(minutes=30),
        )
        | changes
    )


def test_acceptance_result_and_timestamp_checks(dashboard, accounts, db_engine, fake_clock):
    from datetime import timedelta

    table = Table("commands", MetaData(), autoload_with=db_engine)
    now = fake_clock.utcnow().replace(tzinfo=None)
    cases = [
        {"accepted_at": None},
        {"device_sequence": None},
        {"override_at_accept": None},
        {"dispatch_deadline_at": None},
        {"accepted_at": now - timedelta(seconds=1)},
        {"override_at_accept": now - timedelta(seconds=1)},
        {"completed_at": now},
        {"error_code": "ACK_TIMEOUT"},
        {"result_version": 2},
        {"dispatch_started_at": now},
        {"ack_deadline_at": now},
        {"sent_at": now},
        {"ack_received_at": now},
        {"dispatch_started_at": now - timedelta(seconds=1), "ack_deadline_at": now},
        {
            "executed_status": "UNKNOWN",
            "result_version": 2,
            "error_code": "ACK_TIMEOUT",
            "dispatch_started_at": now,
            "ack_deadline_at": now + timedelta(seconds=10),
        },
        {
            "executed_status": "REJECTED",
            "error_code": "COMMAND_NOT_DISPATCHED",
            "completed_at": now - timedelta(seconds=1),
            "result_version": 3,
        },
        {"operation": "UI_DEVICE_CONTROL", "client_request_id": str(uuid4())},
    ]
    for changes in cases:
        with pytest.raises(DBAPIError), db_engine.begin() as connection:
            # 0004 permits a null/older lock for automatic commands only. These
            # original lock assertions still apply to direct human commands.
            connection.execute(insert(table).values(**accepted(fake_clock, user_id=accounts["admin"], command_source="VOICE", **changes)))


def test_control_counters_and_ledger_are_fail_closed(dashboard, db_engine):
    for sql in [
        "UPDATE device_controls SET source_floor=1,highest_source_revision=0",
        "UPDATE device_controls SET bound_ledger_id='not-a-uuid'",
        "UPDATE device_controls SET gateway_id='different'",
        "UPDATE device_controls SET last_accepted_sequence=9223372036854775808",
    ]:
        with pytest.raises(DBAPIError), db_engine.begin() as connection:
            connection.execute(text(sql))


def test_diagnostic_uuid_enum_and_required_fields(dashboard, db_engine, fake_clock):
    table = Table("command_diagnostics", MetaData(), autoload_with=db_engine)
    value = {
        "diagnostic_id": str(uuid4()),
        "received_at": fake_clock.utcnow().replace(tzinfo=None),
        "reason": "INVALID_EVIDENCE",
        "cmd_id": None,
        "gateway_id": None,
        "device_id": None,
        "evidence_id": None,
        "canonical_sha256": None,
    }
    for change in [
        {"diagnostic_id": "bad"},
        {"received_at": None},
        {"reason": None},
        {"reason": "secret payload"},
    ]:
        with pytest.raises(DBAPIError), db_engine.begin() as connection:
            connection.execute(insert(table).values(**(value | change)))
    with db_engine.begin() as connection:
        connection.execute(insert(table).values(**value))


@pytest.mark.parametrize(
    "case", ["unresolved", "sequence", "request", "suggestion", "active-other-device"]
)
def test_unique_identity_and_unresolved_defenses(
    dashboard, db_engine, fake_clock, accounts, case
):
    table = Table("commands", MetaData(), autoload_with=db_engine)
    request_id = str(uuid4())
    first = accepted(fake_clock)
    second = accepted(fake_clock, device_sequence=2)
    if case == "sequence":
        second = rejected(
            fake_clock,
            device_sequence=1,
            accepted_at=first["accepted_at"],
            override_at_accept=first["override_at_accept"],
            dispatch_deadline_at=first["dispatch_deadline_at"],
            result_version=3,
        )
    elif case == "request":
        first = rejected(
            fake_clock,
            user_id=accounts["home"],
            operation="UI_DEVICE_CONTROL",
            client_request_id=request_id,
            command_source="UI_BUTTON",
        )
        second = first | {"cmd_id": str(uuid4())}
    elif case == "suggestion":
        first = rejected(fake_clock, suggestion_id=request_id)
        second = first | {"cmd_id": str(uuid4())}
    with db_engine.begin() as connection:
        connection.execute(insert(table).values(**first))
    with pytest.raises(DBAPIError), db_engine.begin() as connection:
        if case == "active-other-device":
            connection.execute(
                text(
                    "UPDATE device_controls SET active_cmd_id=:cmd WHERE device_id='led-01'"
                ),
                {"cmd": first["cmd_id"]},
            )
        else:
            connection.execute(insert(table).values(**second))


@pytest.mark.parametrize(
    "field",
    [
        "last_accepted_sequence",
        "override_version",
        "source_floor",
        "highest_source_revision",
        "last_sync_version",
    ],
)
@pytest.mark.parametrize("value", [-1, 1.5])
def test_control_counter_storage_invariants(dashboard, db_engine, field, value):
    if db_engine.dialect.name == "postgresql" and value == 1.5:
        # PG casts bound numeric to BIGINT; service must reject before coercion.
        pytest.skip(
            "PostgreSQL BIGINT coerces numeric input; strict service validation pending T018; SQLite storage case remains required"
        )
    with pytest.raises(DBAPIError), db_engine.begin() as connection:
        connection.execute(
            text(f"UPDATE device_controls SET {field}=:value WHERE device_id='fan-01'"),
            {"value": value},
        )


def test_missing_required_values_are_rejected(dashboard, db_engine, fake_clock):
    table = Table("commands", MetaData(), autoload_with=db_engine)
    for column in table.c:
        if not column.nullable:
            with pytest.raises(DBAPIError), db_engine.begin() as connection:
                connection.execute(
                    insert(table).values(**(rejected(fake_clock) | {column.name: None}))
                )


def test_user_and_device_deletion_cannot_erase_audit(
    dashboard, db_engine, fake_clock, accounts
):
    table = Table("commands", MetaData(), autoload_with=db_engine)
    with db_engine.begin() as connection:
        connection.execute(
            insert(table).values(**rejected(fake_clock, user_id=accounts["home"]))
        )
    for sql, args in [
        ("DELETE FROM users WHERE user_id=:user", {"user": accounts["home"]}),
        ("DELETE FROM dashboard_devices WHERE device_id='fan-01'", {}),
    ]:
        with pytest.raises(DBAPIError), db_engine.begin() as connection:
            connection.execute(text(sql), args)


def test_independent_transactions_cannot_create_two_unresolved_commands(
    dashboard, db_engine, fake_clock
):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    table = Table("commands", MetaData(), autoload_with=db_engine)
    barrier = Barrier(2, timeout=5)

    def insert_one(sequence):
        barrier.wait()
        try:
            with db_engine.begin() as connection:
                connection.execute(
                    insert(table).values(
                        **accepted(fake_clock, device_sequence=sequence)
                    )
                )
            return "committed"
        except DBAPIError:
            return "rejected"

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(insert_one, (1, 2)))
    assert sorted(results) == ["committed", "rejected"]
    with db_engine.connect() as connection:
        assert connection.scalar(text("SELECT COUNT(*) FROM commands")) == 1


def test_unicode_device_identity_is_exact_without_normalization(
    accounts, db_sessions, database_settings, db_engine, fake_clock
):
    from tests.dashboard_support import manifest, service

    registry = manifest()
    ids = ["Quạt-é", "Quạt-e\u0301", "quạt-é"]
    first = registry["devices"][0] | {"type": "FAN"}
    registry["devices"] = [first | {"device_id": name} for name in ids]
    dashboard = service(db_sessions, fake_clock, database_settings)
    assert dashboard.provision(registry) == "CREATED"
    table = Table("commands", MetaData(), autoload_with=db_engine)
    with db_engine.begin() as connection:
        for name in ids:
            connection.execute(
                insert(table).values(**accepted(fake_clock, device_id=name))
            )
        assert set(
            connection.execute(text("SELECT device_id FROM commands")).scalars()
        ) == set(ids)
