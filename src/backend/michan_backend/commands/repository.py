"""Command persistence validation under the existing shared mutation guard."""

from datetime import datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID

from sqlalchemy import and_, case, func, literal, select, true
from sqlalchemy.orm import Session

from michan_backend.common.db import DataIntegrityError, UTCDateTime

from .models import MAX_COUNTER, Command, DeviceControl, LedAlertObservation
from .schemas import project


def history(
    session: Session,
    query: dict[str, Any],
    now: datetime,
    command_times: dict[str, datetime]
) -> dict[str, Any]:
    """Count and even an empty page share one database statement snapshot."""
    table = Command.__table__
    times = [
        (table.c.cmd_id == cmd_id, literal(value, type_=UTCDateTime()))
        for cmd_id, value in command_times.items()
    ]
    evaluated = (
        case(*times, else_=literal(now, type_=UTCDateTime()))
        if times
        else literal(now, type_=UTCDateTime())
    )
    status = case(
        (
            and_(
                table.c.executed_status == "PENDING",
                table.c.ack_deadline_at.is_not(None),
                table.c.ack_deadline_at <= evaluated,
            ),
            "UNKNOWN",
        ),
        else_=table.c.executed_status,
    )
    filters = [table.c.created_at >= query["from"], table.c.created_at < query["to"]]
    if query["device_id"] is not None:
        filters.append(table.c.device_id == query["device_id"])

    if query["status"] is not None:
        filters.append(status == query["status"])

    filtered = select(table).where(*filters).cte("filtered_commands")
    page = (
        select(filtered)
        .order_by(filtered.c.created_at.desc(), filtered.c.cmd_id.desc())
        .limit(query["limit"])
        .offset(query["offset"])
        .cte("command_page")
    )
    total = (
        select(func.count().label("total"))
        .select_from(filtered)
        .subquery("command_total")
    )
    statement = (
        select(total.c.total, *page.c)
        .select_from(total.outerjoin(page, true()))
        .order_by(page.c.created_at.desc(), page.c.cmd_id.desc())
    )
    rows = session.execute(statement).mappings().all()
    items = [
        project(
            SimpleNamespace(**{column.name: row[column.name] for column in table.c}),
            command_times.get(row["cmd_id"], now),
        )
        for row in rows
        if row["cmd_id"] is not None
    ]

    return {
        "items": items,
        "limit": query["limit"],
        "offset": query["offset"],
        "total": rows[0]["total"],
    }


def validate_controls(session: Session, manifest: dict[str, Any]) -> None:
    """Require catalog/control parity and coherent command/observation references."""
    devices = {row["device_id"]: row for row in manifest["devices"]}
    controls = session.scalars(select(DeviceControl)).all()
    if {row.device_id for row in controls} != set(devices):
        raise DataIntegrityError()

    for row in controls:
        if row.gateway_id != devices[row.device_id]["gateway_id"]:
            raise DataIntegrityError()

        for name in (
            "last_accepted_sequence",
            "override_version",
            "source_floor",
            "highest_source_revision",
            "last_sync_version",
        ):
            value = getattr(row, name)
            if type(value) is not int or not 0 <= value <= MAX_COUNTER:
                raise DataIntegrityError()

        if row.highest_source_revision < row.source_floor:
            raise DataIntegrityError()

        if row.bound_ledger_id is not None:
            try:
                if str(UUID(row.bound_ledger_id)) != row.bound_ledger_id:
                    raise ValueError
            except ValueError, TypeError, AttributeError:
                raise DataIntegrityError() from None

        active = session.scalars(
            select(Command).where(
                Command.device_id == row.device_id,
                Command.executed_status.in_(("PENDING", "UNKNOWN")),
            )
        ).all()
        if (
            len(active) > 1
            or (active[0].cmd_id if active else None) != row.active_cmd_id
        ):
            raise DataIntegrityError()

    for alert in session.scalars(select(LedAlertObservation)):
        control = next((r for r in controls if r.device_id == alert.device_id), None)
        if (
            control is None
            or devices[alert.device_id]["type"] != "LED"
            or alert.ledger_id != control.bound_ledger_id
        ):
            raise DataIntegrityError()
