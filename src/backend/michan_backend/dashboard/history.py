"""Resolve continuation and render immutable history using caller-owned reads."""

from typing import Any

from sqlalchemy.orm import Session

from michan_backend.common.db import DataIntegrityError

from . import repository
from .canonical import timestamp
from .continuation import decode, encode
from .domain import validate_quantity
from .provisioning import UNITS
from .responses import stamp
from .schemas import HistoryResponse


def history(
    session: Session,
    metadata: dict[str, Any],
    catalog: dict[str, Any],
    query: dict[str, Any],
    *,
    subject: str,
) -> HistoryResponse:
    """Read one stable history page bound to a subject and committed revision fence."""
    if not isinstance(subject, str) or not subject:
        raise ValueError("Persistent user subject is required")

    committed = repository.committed_revision(session)
    if type(committed) is not int or committed < 0:
        raise DataIntegrityError()

    last = None
    fence = committed
    if "continuation" in query:
        cursor = decode(
            query["continuation"],
            metadata["cursor_key"],
            subject,
            metadata["catalog_id"],
            committed,
        )
        query = {
            k: cursor[k] for k in ("from", "to", "gateway_id", "sensor_id", "page_size")
        }
        # Legacy v1 cursors have no direction and remain ascending.
        query["order"] = cursor.get("order", "asc")
        query["from"], query["to"] = (
            timestamp(query["from"]),
            timestamp(query["to"]),
        )
        fence, last = cursor["fence"], cursor["last"]

    rows, more, by_event = repository.read_history_page(session, query, fence, last)
    sensors = {sensor["sensor_id"]: sensor for sensor in catalog["sensors"]}
    items = []
    for row in rows:
        sensor = sensors.get(row["sensor_id"])
        if (
            sensor is None
            or row["gateway_id"] != sensor["gateway_id"]
            or row["comparison_version"] != 1
        ):
            raise DataIntegrityError()

        stored = by_event.get((row["gateway_id"], row["event_id"]), {})
        if set(stored) != {domain["quantity"] for domain in sensor["quantities"]}:
            raise DataIntegrityError()

        quantities = {
            quantity: {"value": None, "unit": None, "quality": "NOT_APPLICABLE", "reason": None}
            for quantity in UNITS
        }
        count = 0
        for domain in sensor["quantities"]:
            quantity = stored[domain["quantity"]]
            value = validate_quantity(quantity, domain)
            count += quantity["quality"] == "VALID"
            quantities[domain["quantity"]] = {
                "value": value,
                "unit": domain["unit"],
                "quality": quantity["quality"],
                "reason": quantity["reason"],
            }

        summary = (
            "VALID" if count == len(stored) else "PARTIAL" if count else "ALL_INVALID"
        )
        if summary != row["quality_summary"]:
            raise DataIntegrityError()

        items.append(
            {
                **{
                    k: row[k]
                    for k in (
                        "gateway_id",
                        "event_id",
                        "sensor_id",
                        "is_replay",
                        "quality_summary",
                    )
                },
                "measured_at": stamp(row["measured_at"]),
                "received_at": stamp(row["received_at"]),
                "quantities": quantities,
            }
        )

    resolved = dict(query)
    resolved["from"], resolved["to"] = stamp(query["from"]), stamp(query["to"])
    token = None
    if more:
        row = rows[-1]
        token = encode(
            dict(
                v=2,
                subject=subject,
                catalog_id=metadata["catalog_id"],
                fence=fence,
                **resolved,
                last={
                    "measured_at": stamp(row["measured_at"]),
                    "gateway_id": row["gateway_id"],
                    "event_id": row["event_id"],
                },
            ),
            metadata["cursor_key"],
        )

    return {"query": resolved, "items": items, "next_continuation": token}
