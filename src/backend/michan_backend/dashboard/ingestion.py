"""Telemetry parsing and rules inside a service-owned guarded transaction."""

import json
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session

from michan_backend.common.clock import utc_rfc3339
from michan_backend.common.db import DataIntegrityError, without_mutation

from . import repository
from .canonical import canonical, identifier, strict_json, timestamp
from .domain import classify, freshness
from .ports import TelemetryEvent
from .provisioning import UNITS
from .schemas import EventSummary, IngestionResult, StorageRow


@dataclass(frozen=True)
class IngestionAttempt:
    """Parsed admission snapshot retaining receipt time and safe rejection/link metadata."""
    received_at: datetime
    attempt_id: str
    value: Any
    rejection_code: str | None
    rejection_path: str | None
    links: dict[str, str]


def parse(value: TelemetryEvent | str | bytes) -> tuple[Any, str | None, str | None]:
    """Copy and validate the closed telemetry envelope without mutating adapter input."""
    if isinstance(value, (str, bytes)):
        value = strict_json(value)

    value = deepcopy(value)
    fields = {
        "schema_version",
        "gateway_id",
        "event_id",
        "sensor_id",
        "measured_at",
        "is_replay",
        "measurements",
    }
    if (
        type(value) is not dict
        or set(value) != fields
        or type(value["schema_version"]) is not int
        or value["schema_version"] != 1
        or type(value["is_replay"]) is not bool
    ):
        return value, "INVALID_ENVELOPE", "body"

    for key in ("gateway_id", "event_id", "sensor_id"):
        try:
            identifier(value[key], 64 if key == "gateway_id" else 128)
        except ValueError:
            return value, "INVALID_ENVELOPE", key

    if type(value["measurements"]) is not dict or not set(value["measurements"]) <= set(
        UNITS
    ):
        return value, "INVALID_ENVELOPE", "measurements"

    try:
        # Also rejects unsupported typed adapter objects; never stringify them.
        canonical(value["measurements"])
    except (ValueError, RecursionError):
        return value, "INVALID_ENVELOPE", "measurements"

    try:
        value["measured_at"] = timestamp(value["measured_at"])
    except (ValueError, OverflowError):
        return value, "INVALID_TIMESTAMP", "measured_at"

    return value, None, None


def comparison(value: dict[str, Any]) -> dict[str, Any]:
    """Select exact event-identity content, excluding transport replay metadata."""
    return {
        "sensor_id": value["sensor_id"],
        "measured_at": utc_rfc3339(value["measured_at"]),
        "measurements": value["measurements"],
    }


def differences(old_content: str, new_content: str) -> list[str]:
    # Canonical objects are tagged lists. Report only contract-owned roots.
    """Report only safe contract field paths that differ between canonical events."""
    old, new = dict(json.loads(old_content)[1]), dict(json.loads(new_content)[1])
    result = []
    for name in ("sensor_id", "measured_at"):
        if old[name] != new[name]:
            result.append(name)

    old_q, new_q = dict(old["measurements"][1]), dict(new["measurements"][1])
    for name in sorted(UNITS):
        if old_q.get(name) != new_q.get(name):
            result.append("measurements." + name)

    return result


def public_event(row: StorageRow) -> EventSummary:
    """Select the event identity and quality summary safe to return in a receipt."""
    return {
        k: row[k]
        for k in (
            "gateway_id",
            "event_id",
            "sensor_id",
            "measured_at",
            "received_at",
            "is_replay",
            "quality_summary",
        )
    }


def prepare_ingestion(
    payload: TelemetryEvent | str | bytes,
    received_at: datetime
) -> IngestionAttempt:
    """Capture parsing outcome and attempt identity before queue or transaction delay."""
    try:
        value, code, path = parse(payload)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        value, code, path = {}, "INVALID_ENVELOPE", "body"

    links = {}
    if isinstance(value, dict):
        for key in ("gateway_id", "event_id", "sensor_id"):
            try:
                links[key] = identifier(
                    value.get(key),
                    64 if key == "gateway_id" else 128
                )
            except ValueError:
                pass

    return IngestionAttempt(received_at, str(uuid4()), value, code, path, links)


def ingest(
    session: Session,
    attempt: IngestionAttempt,
    gateway_id: str
) -> IngestionResult:
    """Caller must hold the shared mutation guard for the entire operation."""
    value, code, path = attempt.value, attempt.rejection_code, attempt.rejection_path
    received = attempt.received_at

    def diagnostic(
        session: Session,
        kind: str,
        issues: list[dict[str, str]]
    ) -> IngestionResult:
        """Persist a redacted rejection diagnostic tied to the original admission attempt."""
        repository.store_diagnostic(
            session,
            attempt_id=attempt.attempt_id,
            kind=kind,
            received_at=received,
            links=attempt.links,
            issues=issues,
        )
        return {
            "disposition": kind,
            "attempt_id": attempt.attempt_id,
            "received_at": received,
            "issues": issues,
        }

    _, catalog, settings = repository.readiness(session, gateway_id)
    if code:
        return diagnostic(session, code, [{"path": path, "reason": code}])

    sensor = next(
        (
            registered_sensor
            for registered_sensor in catalog["sensors"]
            if registered_sensor["sensor_id"] == value["sensor_id"]
        ),
        None,
    )
    if sensor is None:
        return diagnostic(
            session,
            "UNKNOWN_ID",
            [{"path": "sensor_id", "reason": "sensor is unregistered"}],
        )

    if sensor["gateway_id"] != value["gateway_id"]:
        return diagnostic(
            session,
            "RELATION_MISMATCH",
            [
                {
                    "path": "gateway_id",
                    "reason": "Gateway differs from the registered sensor owner",
                }
            ],
        )

    if value["measured_at"] - received > timedelta(seconds=2):
        return diagnostic(
            session,
            "INVALID_TIMESTAMP",
            [{"path": "measured_at", "reason": "FUTURE_CLOCK_ANOMALY"}],
        )

    key = {"gateway_id": value["gateway_id"], "event_id": value["event_id"]}
    existing = repository.read_event(session, key["gateway_id"], key["event_id"])
    content = canonical(comparison(value))
    if existing:
        if existing["comparison_version"] != 1:
            raise DataIntegrityError()

        if existing["canonical_content"] == content:
            return without_mutation(
                {"disposition": "DUPLICATE", "event": public_event(existing)}
            )

        try:
            paths = differences(existing["canonical_content"], content)
        except (ValueError, KeyError, TypeError, IndexError, RecursionError):
            raise DataIntegrityError() from None

        if not paths:
            raise DataIntegrityError()

        return diagnostic(
            session,
            "EVENT_ID_CONFLICT",
            [{"path": path, "reason": "CONTENT_DIFFERS"} for path in paths],
        )

    quantities = [
        classify(value["measurements"], quantity) for quantity in sensor["quantities"]
    ]
    count = sum(quantity["quality"] == "VALID" for quantity in quantities)
    summary = (
        "VALID" if count == len(quantities) else "PARTIAL" if count else "ALL_INVALID"
    )
    row = dict(
        **key,
        sensor_id=value["sensor_id"],
        measured_at=value["measured_at"],
        received_at=received,
        is_replay=value["is_replay"],
        ingest_revision=repository.committed_revision(session),
        comparison_version=1,
        canonical_content=content,
        quality_summary=summary,
    )
    repository.store_event(session, row, quantities)
    issues = [
        {
            "path": "measurements." + quantity["quantity"],
            "reason": quantity["reason"]
        }
        for quantity in quantities
        if quantity["quality"] != "VALID"
    ]
    if issues:
        diagnostic(session, "QUALITY_ERROR", issues)

    if (
        not value["is_replay"]
        and freshness(
            value["measured_at"],
            received,
            settings["max_sensor_age_seconds"]
        )[0]
        == "FRESH"
    ):
        for quantity in quantities:
            measured = repository.read_current_time(
                session,
                value["sensor_id"],
                quantity["quantity"]
            )
            if measured is None or value["measured_at"] > measured:
                changes = {
                    "error_gateway_id": key["gateway_id"],
                    "error_event_id": key["event_id"],
                }
                if quantity["quality"] == "VALID":
                    changes = {
                        "current_gateway_id": key["gateway_id"],
                        "current_event_id": key["event_id"],
                        "error_gateway_id": None,
                        "error_event_id": None,
                    }

                session.info.setdefault("current_samples", []).append(quantity)
                from michan_backend.common.changes import changed
                changed(
                    session,
                    "sensor.updated",
                    value["sensor_id"],
                    version=row["ingest_revision"]
                )
                repository.update_current(
                    session,
                    value["sensor_id"],
                    quantity["quantity"],
                    changes
                )

    return {"disposition": "ACCEPTED", "event": public_event(row), "issues": issues}
