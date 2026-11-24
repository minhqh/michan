"""Persistence checks run on every request, including requests with empty filters."""

import json
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from operator import gt, lt
from typing import Any
from uuid import UUID

from sqlalchemy import (
    String,
    Table,
    and_,
    cast,
    exists,
    func,
    insert,
    or_,
    select,
    tuple_,
    type_coerce,
    update,
)
from sqlalchemy.exc import DataError
from sqlalchemy.orm import Session

from michan_backend.common.db import DataIntegrityError, MutationGuard, UTCDateTime
from michan_backend.common.errors import Problem
from michan_backend.system_settings.models import SystemSettings
from michan_backend.system_settings.repository import read_snapshot

from . import models
from .canonical import canonical, decimal_text
from .domain import validate_quantity
from .ports import ConfirmedObservation
from .provisioning import validate
from .schemas import DiagnosticIssue, StorageRow


def rows(session: Session, table: Table) -> list[dict[str, Any]]:
    """Materialize mapping rows while translating corrupt persisted values to integrity errors."""
    statement = select(table)
    # Execution faults stay outside conversion handling. Fetching may raise
    # PostgreSQL DataError for a stored timestamp that Python cannot represent.
    result = session.execute(statement)
    try:
        result = result.mappings().all()
    except ValueError, TypeError, OverflowError, DataError:
        raise DataIntegrityError() from None

    return [dict(row) for row in result]


def readiness(
    session: Session,
    gateway_id: str,
    *,
    allow_empty: bool = False
) -> tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any]]:
    """Validate bootstrap, catalog and quantity/control invariants before dashboard access."""
    settings = read_snapshot(session, gateway_id)
    table = models.DashboardCatalog.__table__
    # The unprovisioned marker and absence of dependent data must come from one
    # statement snapshot, including on PostgreSQL READ COMMITTED. A first provision
    # committed after this SELECT may safely become visible on the next request.
    statement = select(
        *table.c,
        or_(*(exists().select_from(t) for t in models.TABLES if t is not table)).label(
            "has_data"
        ),
    )
    result = session.execute(statement)
    try:
        metadata = result.mappings().all()
    except ValueError, TypeError, OverflowError, DataError:
        raise DataIntegrityError() from None

    if len(metadata) != 1 or metadata[0]["catalog_key"] != 1:
        raise DataIntegrityError()

    metadata = dict(metadata[0])
    has_data = metadata.pop("has_data")
    if metadata["provisioned_at"] is None:
        if has_data or any(
            v is not None for k, v in metadata.items() if k != "catalog_key"
        ):
            raise DataIntegrityError()

        if allow_empty:
            return metadata, None, settings

        raise Problem("SETUP_REQUIRED")

    registry = {
        t.name: rows(session, t)
        for t in (
            models.DashboardGateway.__table__,
            models.DashboardDevice.__table__,
            models.DashboardSensor.__table__,
            models.QuantityDefinition.__table__,
            models.SensorQuantityCurrent.__table__,
        )
    }
    try:
        UUID(metadata["catalog_id"])
        if (
            type(metadata["cursor_key"]) is not bytes
            or len(metadata["cursor_key"]) != 32
            or metadata["manifest_version"] != 1
        ):
            raise ValueError

        gateways = registry[models.DashboardGateway.__table__.name]
        if len(gateways) != 1 or gateways[0]["catalog_key"] != 1:
            raise ValueError

        gateway = {k: v for k, v in gateways[0].items() if k != "catalog_key"}
        sensors = registry[models.DashboardSensor.__table__.name]
        definitions = registry[models.QuantityDefinition.__table__.name]
        for sensor in sensors:
            sensor["quantities"] = []
            for definition in definitions:
                if definition["sensor_id"] == sensor["sensor_id"]:
                    low, high = (
                        Decimal(definition["min_value_text"]),
                        Decimal(definition["max_value_text"]),
                    )
                    if (
                        decimal_text(low) != definition["min_value_text"]
                        or decimal_text(high) != definition["max_value_text"]
                    ):
                        raise ValueError

                    sensor["quantities"].append(
                        {
                            "quantity": definition["quantity"],
                            "unit": definition["unit"],
                            "numeric_kind": definition["numeric_kind"],
                            "minimum": low,
                            "maximum": high,
                        }
                    )

        manifest = validate(
            {
                "schema_version": 1,
                "gateway": gateway,
                "devices": registry[models.DashboardDevice.__table__.name],
                "sensors": sensors,
            },
            gateway_id,
        )
        expected = {
            (session["sensor_id"], quantity["quantity"])
            for session in manifest["sensors"]
            for quantity in session["quantities"]
        }
        if expected != {
            (row["sensor_id"], row["quantity"]) for row in definitions
        } or expected != {
            (row["sensor_id"], row["quantity"])
            for row in registry[models.SensorQuantityCurrent.__table__.name]
        }:
            raise ValueError

        content = canonical(manifest)
        if (
            content != metadata["canonical_manifest"]
            or sha256(content.encode()).hexdigest() != metadata["fingerprint"]
        ):
            raise ValueError
    except ValueError, TypeError, KeyError, ArithmeticError:
        raise DataIntegrityError() from None

    validate_pointers(session, manifest)
    from michan_backend.commands.repository import validate_controls
    validate_controls(session, manifest)

    return metadata, manifest, settings


def validate_pointers(session: Session, manifest: dict[str, Any]) -> None:
    """Require current/error pointers to reference coherent stored sensor evidence."""
    domains = {
        (sensor["sensor_id"], quantity["quantity"]): quantity
        for sensor in manifest["sensors"]
        for quantity in sensor["quantities"]
    }
    current = models.SensorQuantityCurrent.__table__
    for kind in ("current", "error"):
        event = models.SensorEvent.__table__.alias("pointer_event")
        quantity = models.SensorEventQuantity.__table__.alias("pointer_quantity")
        join = current.outerjoin(
            event,
            and_(
                current.c[kind + "_gateway_id"] == event.c.gateway_id,
                current.c[kind + "_event_id"] == event.c.event_id,
            ),
        )
        join = join.outerjoin(
            quantity,
            and_(
                quantity.c.gateway_id == event.c.gateway_id,
                quantity.c.event_id == event.c.event_id,
                quantity.c.quantity == current.c.quantity,
            ),
        )
        query = (
            select(
                current.c.sensor_id,
                current.c.quantity,
                event.c.sensor_id.label("source_sensor"),
                event.c.is_replay,
                event.c.event_id,
                event.c.comparison_version,
                quantity.c.value_text,
                quantity.c.quality,
                quantity.c.reason,
            )
            .select_from(join)
            .where(current.c[kind + "_event_id"].is_not(None))
        )
        for row in session.execute(query).mappings():
            if (
                row["event_id"] is None
                or row["source_sensor"] != row["sensor_id"]
                or row["is_replay"]
                or row["comparison_version"] != 1
            ):
                raise DataIntegrityError()

            if (kind == "current") != (row["quality"] == "VALID"):
                raise DataIntegrityError()

            validate_quantity(row, domains[(row["sensor_id"], row["quantity"])])


def inspect_diagnostics(
    session: Session,
    *,
    gateway_id: str | None = None,
    event_id: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Deployer-only internal inspection; no HTTP or secret/raw-packet fields."""
    if type(limit) is not int or not 1 <= limit <= 1000:
        raise ValueError("Invalid limit")

    query = select(models.TelemetryDiagnostic.__table__)
    if gateway_id is not None:
        query = query.where(
            models.TelemetryDiagnostic.__table__.c.gateway_id == gateway_id
        )

    if event_id is not None:
        query = query.where(models.TelemetryDiagnostic.__table__.c.event_id == event_id)

    query = query.order_by(
        models.TelemetryDiagnostic.__table__.c.received_at,
        models.TelemetryDiagnostic.__table__.c.attempt_id,
    ).limit(limit)
    result = session.execute(query)
    try:
        result = result.mappings().all()
    except ValueError, TypeError, OverflowError, DataError:
        raise DataIntegrityError() from None

    return [dict(row) for row in result]


def committed_revision(session: Session) -> int:
    """Read the mutation revision used to fence a stable history snapshot."""
    return session.scalar(
        select(MutationGuard.revision).where(MutationGuard.guard_id == 1)
    )


def read_last_seen(session: Session, gateway_id: str) -> datetime | None:
    """Read the persisted trusted Gateway observation watermark."""
    statement = select(models.GatewayLastSeen.last_seen).where(
        models.GatewayLastSeen.gateway_id == gateway_id
    )
    result = session.execute(statement)
    try:
        return result.scalar()
    except ValueError, TypeError, OverflowError, DataError:
        raise DataIntegrityError() from None


def store_last_seen(
    session: Session,
    gateway_id: str,
    observed_at: datetime,
    *,
    exists: bool
) -> None:
    """Insert or update a validated last-seen timestamp in the caller's transaction."""
    table = models.GatewayLastSeen.__table__
    if exists:
        session.execute(
            update(table)
            .where(table.c.gateway_id == gateway_id)
            .values(last_seen=observed_at)
        )
    else:
        session.execute(
            insert(table).values(gateway_id=gateway_id, last_seen=observed_at)
        )


def read_devices(
    session: Session,
) -> list[tuple[dict[str, Any], dict[str, Any] | None]]:
    """Join the device registry with its optional confirmed state observations."""
    devices = models.DashboardDevice.__table__
    observations = models.DeviceConfirmedObservation.__table__
    query = (
        select(
            *devices.c,
            *[column.label("observation_" + column.name) for column in observations.c],
        )
        .select_from(
            devices.outerjoin(
                observations,
                devices.c.device_id == observations.c.device_id
            )
        )
        .order_by(devices.c.device_id)
    )
    result = session.execute(query)
    try:
        result = result.mappings().all()
    except ValueError, TypeError, OverflowError, DataError:
        raise DataIntegrityError() from None

    return [
        (
            {column.name: row[column.name] for column in devices.c},
            {
                column.name: row["observation_" + column.name]
                for column in observations.c
            }
            if row["observation_device_id"] is not None
            else None,
        )
        for row in result
    ]


def read_confirmed(session: Session, device_id: str) -> StorageRow | None:
    """Read one device's confirmed observation without inferring state from commands."""
    table = models.DeviceConfirmedObservation.__table__
    statement = select(table).where(table.c.device_id == device_id)
    result = session.execute(statement)
    try:
        return result.mappings().one_or_none()
    except ValueError, TypeError, OverflowError, DataError:
        raise DataIntegrityError() from None


def store_confirmed(
    session: Session,
    observation: ConfirmedObservation,
    *,
    exists: bool
) -> None:
    """Insert or replace an already-validated confirmed observation without committing."""
    table = models.DeviceConfirmedObservation.__table__
    statement = (
        update(table).where(table.c.device_id == observation["device_id"])
        if exists
        else insert(table)
    )
    session.execute(statement.values(**observation))


def record_confirmed_in_session(
    session: Session,
    observation: ConfirmedObservation,
    *,
    command_evidence: bool = False
) -> str:
    """Caller owns the guard/commit; never open or roll back a nested transaction.

    Bound production sources require the command evidence consumer. The public
    mock wrapper cannot manufacture a command ACK or overwrite a bound ledger.
    """
    from michan_backend.commands.models import DeviceControl

    from .domain import validate_observation
    value = dict(observation)
    device = session.get(models.DashboardDevice, value['device_id'])
    if device is None:
        raise ValueError('Unknown device')

    validate_observation(value, {'type': device.type})
    control = session.get(DeviceControl, value['device_id'])
    if control is None:
        raise DataIntegrityError()

    if (
        not command_evidence
        and (control.bound_ledger_id is not None or value['source_kind'] == 'COMMAND_ACK')
    ):
        raise ValueError('Mock observation cannot update a bound command source')

    previous = read_confirmed(session, value['device_id'])
    value.setdefault('observed_time_source', 'LEGACY')
    if previous:
        if value['source_revision'] < previous['source_revision']:
            return 'IGNORED'

        if value['source_revision'] == previous['source_revision']:
            # Lock changes are not execution evidence; they cannot cause ACK
            # replay conflicts or replace an authoritative current deadline.
            fields = set(value) - {'manual_override_until'}
            return 'NO_CHANGE' if all(previous[k] == value[k] for k in fields) else 'SOURCE_CONFLICT'

    if not command_evidence:
        control.source_floor = max(control.source_floor, value['source_revision'])
        control.highest_source_revision = max(
            control.highest_source_revision,
            value['source_revision']
        )
        incoming = value['manual_override_until']
        if incoming is not None and (control.manual_override_until is None or incoming > control.manual_override_until):
            if control.override_version == 2**63 - 1:
                raise DataIntegrityError()

            control.manual_override_until = incoming
            control.override_version += 1

    value['manual_override_until'] = control.manual_override_until
    store_confirmed(session, value, exists=previous is not None)

    return 'RECORDED'


def read_event(session: Session, gateway_id: str, event_id: str) -> StorageRow | None:
    """Look up a telemetry event by its permanent Gateway/event identity."""
    table = models.SensorEvent.__table__
    statement = select(table).where(
        table.c.gateway_id == gateway_id,
        table.c.event_id == event_id
    )
    result = session.execute(statement)
    try:
        return result.mappings().one_or_none()
    except ValueError, TypeError, OverflowError, DataError:
        raise DataIntegrityError() from None


def store_event(
    session: Session,
    event: dict[str, Any],
    quantities: list[dict[str, Any]]
) -> None:
    """Persist an event and classified quantities in the caller's guarded transaction."""
    session.execute(insert(models.SensorEvent.__table__).values(**event))
    for quantity in quantities:
        session.execute(
            insert(models.SensorEventQuantity.__table__).values(
                gateway_id=event["gateway_id"],
                event_id=event["event_id"],
                **quantity
            )
        )


def store_diagnostic(
    session: Session,
    *,
    attempt_id: str,
    kind: str,
    received_at: datetime,
    links: dict[str, str],
    issues: list[DiagnosticIssue],
) -> None:
    """Insert a safe ingestion diagnostic and flush its integrity constraints."""
    session.execute(
        insert(models.TelemetryDiagnostic.__table__).values(
            attempt_id=attempt_id,
            kind=kind,
            received_at=received_at,
            **links,
            issues_json=json.dumps(issues, ensure_ascii=True),
        )
    )


def read_current_time(
    session: Session,
    sensor_id: str,
    quantity: str
) -> datetime | None:
    """Read the measurement time behind a quantity's current/error pointer."""
    current = models.SensorQuantityCurrent.__table__
    row = (
        session.execute(
            select(current).where(
                current.c.sensor_id == sensor_id,
                current.c.quantity == quantity
            )
        )
        .mappings()
        .one()
    )
    if row["current_event_id"] is None:
        return None

    events = models.SensorEvent.__table__
    statement = select(events.c.measured_at).where(
        events.c.gateway_id == row["current_gateway_id"],
        events.c.event_id == row["current_event_id"],
    )
    result = session.execute(statement)
    try:
        return result.scalar()
    except ValueError, TypeError, OverflowError, DataError:
        raise DataIntegrityError() from None


def update_current(
    session: Session,
    sensor_id: str,
    quantity: str,
    changes: dict[str, str | None]
) -> None:
    """Advance eligible current/error pointers using admitted non-replay sample ordering."""
    table = models.SensorQuantityCurrent.__table__
    session.execute(
        update(table)
        .where(table.c.sensor_id == sensor_id, table.c.quantity == quantity)
        .values(**changes)
    )


def create_catalog(
    session: Session,
    value: dict[str, Any],
    *,
    content: str,
    provisioned_at: datetime,
    catalog_id: str,
    fingerprint: str,
    cursor_key: bytes,
) -> None:
    """Persist the canonical manifest, registry and initial quantity/control state atomically."""
    session.execute(
        update(models.DashboardCatalog.__table__).values(
            provisioned_at=provisioned_at,
            catalog_id=catalog_id,
            canonical_manifest=content,
            fingerprint=fingerprint,
            cursor_key=cursor_key,
            manifest_version=1,
        )
    )
    session.execute(
        insert(models.DashboardGateway.__table__).values(
            **value["gateway"],
            catalog_key=1
        )
    )
    for device in value["devices"]:
        session.execute(insert(models.DashboardDevice.__table__).values(**device))
        from michan_backend.commands.models import DeviceControl
        session.execute(insert(DeviceControl.__table__).values(
            device_id=device['device_id'],
            gateway_id=device['gateway_id'],
            last_accepted_sequence=0,
            active_cmd_id=None,
            manual_override_until=None,
            override_version=0,
            source_floor=0,
            bound_ledger_id=None,
            highest_source_revision=0,
            last_sync_version=0,
        ))

    for sensor in value["sensors"]:
        session.execute(
            insert(models.DashboardSensor.__table__).values(
                **{k: v for k, v in sensor.items() if k != "quantities"}
            )
        )
        for quantity in sensor["quantities"]:
            session.execute(
                insert(models.QuantityDefinition.__table__).values(
                    sensor_id=sensor["sensor_id"],
                    quantity=quantity["quantity"],
                    unit=quantity["unit"],
                    numeric_kind=quantity["numeric_kind"],
                    min_value_text=decimal_text(quantity["minimum"]),
                    max_value_text=decimal_text(quantity["maximum"]),
                )
            )
            session.execute(
                insert(models.SensorQuantityCurrent.__table__).values(
                    sensor_id=sensor["sensor_id"],
                    quantity=quantity["quantity"]
                )
            )


def read_latest_rows(
    session: Session,
    *,
    empty_catalog: bool
) -> tuple[dict[tuple[str, str], StorageRow], int | None]:
    """Read settings and all current/error quantity facts in a joined snapshot query."""
    current, definitions = (
        models.SensorQuantityCurrent.__table__,
        models.QuantityDefinition.__table__,
    )
    valid_event, error_event = (
        models.SensorEvent.__table__.alias("valid_event"),
        models.SensorEvent.__table__.alias("error_event"),
    )
    valid_quantity, error_quantity = (
        models.SensorEventQuantity.__table__.alias("valid_quantity"),
        models.SensorEventQuantity.__table__.alias("error_quantity"),
    )
    settings = SystemSettings.__table__
    joined = models.DashboardSensor.__table__.join(
        definitions,
        models.DashboardSensor.__table__.c.sensor_id == definitions.c.sensor_id,
    ).join(
        current,
        and_(
            definitions.c.sensor_id == current.c.sensor_id,
            definitions.c.quantity == current.c.quantity,
        ),
    )
    joined = joined.outerjoin(
        valid_event,
        and_(
            current.c.current_gateway_id == valid_event.c.gateway_id,
            current.c.current_event_id == valid_event.c.event_id,
        ),
    )
    joined = joined.outerjoin(
        error_event,
        and_(
            current.c.error_gateway_id == error_event.c.gateway_id,
            current.c.error_event_id == error_event.c.event_id,
        ),
    )
    joined = joined.outerjoin(
        valid_quantity,
        and_(
            valid_quantity.c.gateway_id == valid_event.c.gateway_id,
            valid_quantity.c.event_id == valid_event.c.event_id,
            valid_quantity.c.quantity == definitions.c.quantity,
        ),
    )
    joined = joined.outerjoin(
        error_quantity,
        and_(
            error_quantity.c.gateway_id == error_event.c.gateway_id,
            error_quantity.c.event_id == error_event.c.event_id,
            error_quantity.c.quantity == definitions.c.quantity,
        ),
    )
    joined = joined.join(settings, settings.c.settings_id == 1)
    columns = [
        *definitions.c,
        current.c.current_event_id,
        current.c.error_event_id,
        settings.c.max_sensor_age_seconds,
    ]
    for prefix, event, quantity in (
        ("v_", valid_event, valid_quantity),
        ("e_", error_event, error_quantity),
    ):
        columns += [
            event.c[field].label(prefix + field)
            for field in (
                "event_id",
                "sensor_id",
                "measured_at",
                "received_at",
                "is_replay",
            )
        ]
        columns += [
            quantity.c[field].label(prefix + field)
            for field in ("value_text", "quality", "reason")
        ]

    statement = select(*columns).select_from(joined)
    result = session.execute(statement)
    try:
        result = result.mappings().all()
    except ValueError, TypeError, OverflowError, DataError:
        raise DataIntegrityError() from None

    rows = {(row["sensor_id"], row["quantity"]): row for row in result}
    # The same statement supplies the threshold even for an empty sensor catalog.
    threshold = (
        session.scalar(select(settings.c.max_sensor_age_seconds))
        if empty_catalog
        else None
    )

    return rows, threshold


def read_history_page(
    session: Session,
    query: dict[str, Any],
    fence: int,
    last: dict[str, Any] | None
) -> tuple[list[StorageRow], bool, dict[tuple[str, str], dict[str, StorageRow]]]:
    """Read a bounded history page under its filter, revision fence and ordering cursor."""
    from .canonical import timestamp

    events = models.SensorEvent.__table__
    instant = events.c.measured_at
    if session.get_bind().dialect.name == "sqlite":
        # Historical SQLite rows may omit trailing fractional zeroes. Pad text
        # to microseconds for every predicate/order, without float date functions
        # or rewriting stored timestamps. Materialize the original column below.
        stored = cast(instant, String)
        instant = type_coerce(
            func.replace(func.substr(stored, 1, 19), "T", " ")
            + "."
            + func.substr(func.substr(stored, 21) + "000000", 1, 6),
            UTCDateTime(),
        )

    criteria = [
        events.c.ingest_revision <= fence,
        instant >= query["from"],
        instant < query["to"],
    ]
    for name in ("gateway_id", "sensor_id"):
        if query[name] is not None:
            criteria.append(events.c[name] == query[name])

    page_criteria = list(criteria)
    descending = query.get("order", "asc") == "desc"
    compare = lt if descending else gt
    if last is not None:
        measured_at = timestamp(last["measured_at"])
        membership = [
            instant == measured_at,
            events.c.gateway_id == last["gateway_id"],
            events.c.event_id == last["event_id"],
        ]
        if (
            session.execute(
                select(events.c.event_id).where(*criteria, *membership)
            ).first()
            is None
        ):
            raise Problem(
                "VALIDATION_ERROR",
                errors=[{"field": "continuation", "code": "invalid_value"}],
            )

        page_criteria.append(
            or_(
                compare(instant, measured_at),
                and_(
                    instant == measured_at,
                    compare(events.c.gateway_id, last["gateway_id"]),
                ),
                and_(
                    instant == measured_at,
                    events.c.gateway_id == last["gateway_id"],
                    compare(events.c.event_id, last["event_id"]),
                ),
            )
        )

    statement = (
        select(events)
        .where(*page_criteria)
        .order_by(*(column.desc() if descending else column.asc()
                    for column in (instant, events.c.gateway_id, events.c.event_id)))
        .limit(query["page_size"] + 1)
    )
    result = session.execute(statement)
    try:
        rows = result.mappings().all()
    except ValueError, TypeError, OverflowError, DataError:
        raise DataIntegrityError() from None

    more = len(rows) > query["page_size"]
    rows = rows[: query["page_size"]]
    by_event = {}
    if rows:
        keys = [(row["gateway_id"], row["event_id"]) for row in rows]
        for quantity in session.execute(
            select(models.SensorEventQuantity.__table__).where(
                tuple_(
                    models.SensorEventQuantity.__table__.c.gateway_id,
                    models.SensorEventQuantity.__table__.c.event_id,
                ).in_(keys)
            )
        ).mappings():
            by_event.setdefault((quantity["gateway_id"], quantity["event_id"]), {})[
                quantity["quantity"]
            ] = quantity

    return rows, more, by_event
