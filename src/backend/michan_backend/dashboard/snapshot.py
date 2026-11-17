"""Render per-quantity current/error snapshots from one joined repository read."""

from datetime import datetime
from typing import Any

from michan_backend.common.db import DataIntegrityError

from .domain import freshness, validate_quantity
from .provisioning import UNITS
from .responses import stamp
from .schemas import LatestResponse, StorageRow


def source(row: StorageRow, prefix: str) -> dict[str, str | None]:
    """Extract public provenance from a prefixed current/error joined row."""
    return {
        "event_id": row[prefix + "event_id"],
        "measured_at": stamp(row[prefix + "measured_at"]),
        "received_at": stamp(row[prefix + "received_at"]),
    }


def latest(
    catalog: dict[str, Any],
    rows: dict[tuple[str, str], StorageRow],
    threshold: int | None,
    evaluated: datetime,
    *,
    gateway_id: str | None = None,
    sensor_id: str | None = None,
) -> LatestResponse:
    """Consume joined quantity rows into a catalog-complete freshness/quality snapshot."""
    items = []
    for sensor in catalog["sensors"]:
        values = {
            quantity: {
                "value": None,
                "unit": None,
                "source": None,
                "freshness": "NO_DATA",
                "freshness_reason": None,
                "quality": "NOT_APPLICABLE",
                "error": None,
            }
            for quantity in UNITS
        }
        for domain in sensor["quantities"]:
            row = rows.pop((sensor["sensor_id"], domain["quantity"]), None)
            if row is None:
                raise DataIntegrityError()

            threshold = row["max_sensor_age_seconds"]
            if type(threshold) is not int or not 1 <= threshold <= 3600:
                raise DataIntegrityError()

            value = {
                "value": None,
                "unit": domain["unit"],
                "source": None,
                "freshness": "NO_DATA",
                "freshness_reason": None,
                "quality": "UNKNOWN",
                "error": None,
            }
            for prefix, pointer in (
                ("v_", "current_event_id"),
                ("e_", "error_event_id"),
            ):
                if row[pointer] is None:
                    continue

                if (
                    row[prefix + "event_id"] is None
                    or row[prefix + "sensor_id"] != sensor["sensor_id"]
                    or row[prefix + "is_replay"]
                ):
                    raise DataIntegrityError()

                quantity_row = {
                    key: row[prefix + key]
                    for key in ("value_text", "quality", "reason")
                }
                number = validate_quantity(quantity_row, domain)
                if prefix == "v_":
                    if quantity_row["quality"] != "VALID":
                        raise DataIntegrityError()

                    value.update(
                        value=number,
                        source=source(row, prefix),
                        quality="VALID"
                    )
                    value["freshness"], value["freshness_reason"] = freshness(
                        row[prefix + "measured_at"],
                        evaluated,
                        threshold
                    )
                else:
                    if quantity_row["quality"] == "VALID":
                        raise DataIntegrityError()

                    value.update(
                        quality=quantity_row["quality"],
                        error={
                            "source": source(row, prefix),
                            "quality": quantity_row["quality"],
                            "reason": quantity_row["reason"],
                        },
                    )

            values[domain["quantity"]] = value

        items.append(
            {
                **{k: item for k, item in sensor.items() if k != "quantities"},
                "quantities": values,
            }
        )

    if rows:
        raise DataIntegrityError()

    return {
        "evaluated_at": stamp(evaluated),
        "max_sensor_age_seconds": threshold,
        "items": [
            item
            for item in items
            if (gateway_id is None or item["gateway_id"] == gateway_id)
            and (sensor_id is None or item["sensor_id"] == sensor_id)
        ],
    }
