"""One joined settings/metadata/sync snapshot; no network or startup defaults."""
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Integer, exists, select, type_coerce, update
from sqlalchemy.exc import DataError
from sqlalchemy.orm import Session

from michan_backend.common.clock import utc_rfc3339
from michan_backend.common.db import DataIntegrityError, MutationGuard
from michan_backend.common.errors import Problem
from michan_backend.common.schema import check_schema
from michan_backend.identity.models import AuthSession, User

from .gateway_port import GatewaySnapshot
from .models import GatewaySyncState, SystemSettings


def read_snapshot(session: Session, gateway_id: str) -> dict[str, Any]:
    """Load and validate joined settings, bootstrap and Gateway-sync metadata."""
    check_schema(session)
    s, g, m = SystemSettings.__table__, GatewaySyncState.__table__, MutationGuard.__table__
    columns = [c for c in s.c if c.name not in {"away_mode", "confirm_override_enabled"}]
    columns += [
        type_coerce(s.c.away_mode, Integer).label("away_raw"),
        type_coerce(s.c.confirm_override_enabled, Integer).label("confirm_raw")
    ]
    columns += [c for c in g.c if c.name != "settings_id"]
    columns += [
        g.c.settings_id.label("sync_id"),
        m.c.initialized_at,
        exists().where(User.role == "ADMIN").label("has_admin"),
        exists().where(User.user_id == s.c.updated_by).correlate(s).label("has_updater")
    ]
    statement = select(*columns).select_from(
        m.outerjoin(s, m.c.guard_id == s.c.settings_id)
        .outerjoin(g, s.c.settings_id == g.c.settings_id)
    ).where(m.c.guard_id == 1)
    result = session.execute(statement)
    try:
        row = result.mappings().one_or_none()
    except (ValueError, TypeError, OverflowError, DataError):
        raise DataIntegrityError() from None

    if row is None:
        raise DataIntegrityError()

    if row["initialized_at"] is None:
        if any(
            session.scalar(select(exists().select_from(model)))
            for model in (User, AuthSession, SystemSettings, GatewaySyncState)
        ):
            raise DataIntegrityError()

        raise Problem("SETUP_REQUIRED")

    return validate_snapshot(dict(row), gateway_id)


def validate_snapshot(row: dict[str, Any], gateway_id: str) -> dict[str, Any]:
    """Check storage invariants and normalize raw boolean columns in place."""
    try:
        if (
            row["settings_id"] != 1
            or row["sync_id"] != 1
            or not row["has_admin"]
            or not row["has_updater"]
        ):
            raise ValueError

        for name, low, high in [
            ("temperature_threshold_tenths", 0, 500),
            ("max_sensor_age_seconds", 1, 3600),
            ("suggestion_ttl_seconds", 1, 3600),
            ("settings_version", 1, None),
            ("desired_gateway_version", 1, None),
        ]:
            value = row[name]
            if type(value) is not int or value < low or high is not None and value > high:
                raise ValueError

        if row["automation_mode"] not in {"Suggest", "Auto"}:
            raise ValueError

        if any(
            type(row[name]) not in (bool, int)
            or row[name] not in (0, 1)
            for name in ("away_raw", "confirm_raw")
        ):
            raise ValueError

        if row["desired_gateway_version"] > row["settings_version"]:
            raise ValueError

        ack, ack_at = row["acknowledged_gateway_version"], row["last_ack_at"]
        if (ack is None) != (ack_at is None):
            raise ValueError

        if (
            ack is not None
            and (
                type(ack) is not int
                or not 1 <= ack <= row["desired_gateway_version"]
        )):
            raise ValueError

        UUID(row["updated_by"])
        for timestamp in (row["updated_at"], row["initialized_at"], ack_at):
            if (
                timestamp is not None
                and (
                    not isinstance(timestamp, datetime)
                    or timestamp.tzinfo is None
            )):
                raise ValueError

        if not isinstance(row["gateway_id"], str) or not 1 <= len(row["gateway_id"]) <= 64:
            raise ValueError
    except (ValueError, TypeError, KeyError):
        raise DataIntegrityError() from None

    if row["gateway_id"] != gateway_id:
        raise Problem("CONFIGURATION_ERROR")

    row["away_mode"] = bool(row.pop("away_raw"))
    row["confirm_override_enabled"] = bool(row.pop("confirm_raw"))

    return row


def public_settings(row: dict[str, Any]) -> dict[str, Any]:
    """Project settings and Gateway receipt status for HTTP clients."""
    return {
        "automation_mode": row["automation_mode"],
        # Conversion is output-only after validated integer storage.
        "temperature_threshold": row["temperature_threshold_tenths"] / 10,
        "away_mode": row["away_mode"],
        "confirm_override_enabled": row["confirm_override_enabled"],
        "max_sensor_age_seconds": row["max_sensor_age_seconds"],
        "suggestion_ttl_seconds": row["suggestion_ttl_seconds"],
        "settings_version": row["settings_version"],
        "updated_by": row["updated_by"],
        "updated_at": utc_rfc3339(row["updated_at"]),
        "gateway_sync": {
            "gateway_id": row["gateway_id"],

            "status": "SYNCED"
                if row["acknowledged_gateway_version"] == row["desired_gateway_version"]
                else "PENDING",

            "desired_gateway_version": row["desired_gateway_version"],
            "acknowledged_gateway_version": row["acknowledged_gateway_version"],
            "last_ack_at": utc_rfc3339(row["last_ack_at"]) if row["last_ack_at"] else None,
        },
    }


def conditional_update(
    session: Session,
    row: dict[str, Any],
    values: dict[str, Any],
    actor_id: str,
    now: datetime
) -> dict[str, Any]:
    """Apply a version-checked update and advance Gateway desire only when needed."""
    new_version = row["settings_version"] + 1
    metadata = {
        "settings_version": new_version,
        "updated_by": actor_id,
        "updated_at": now
    }
    result = session.execute(update(SystemSettings).where(
        SystemSettings.settings_id == 1,
        SystemSettings.settings_version == row["settings_version"]
    ).values(**values, **metadata))
    if result.rowcount != 1:
        raise Problem("SETTINGS_VERSION_CONFLICT")

    if any(
        name in values and values[name] != row[name]
        for name in ("automation_mode", "temperature_threshold_tenths")
    ):
        session.execute(update(GatewaySyncState).where(GatewaySyncState.settings_id == 1)
            .values(desired_gateway_version=new_version))
        row["desired_gateway_version"] = new_version

    row.update(values)
    row.update(metadata)

    return row


def gateway_snapshot(row: dict[str, Any]) -> GatewaySnapshot:
    """Build the immutable Gateway projection with an exact decimal temperature."""
    tenths = row["temperature_threshold_tenths"]
    temperature = Decimal(f"{tenths // 10}.{tenths % 10}")

    return GatewaySnapshot(
        type="settings.snapshot",
        schema_version=1,
        gateway_id=row["gateway_id"],
        config_version=row["desired_gateway_version"],
        settings={
            "automation_mode": row["automation_mode"],
            "temperature_threshold": temperature
        },
    )


def clear_receipt(session: Session) -> None:
    """Invalidate the previous Gateway acknowledgement on connection replacement."""
    session.execute(update(GatewaySyncState).where(GatewaySyncState.settings_id == 1)
        .values(acknowledged_gateway_version=None, last_ack_at=None))


def record_receipt(session: Session, version: int, now: datetime) -> None:
    """Persist the acknowledged settings version and receipt time without committing."""
    session.execute(update(GatewaySyncState).where(GatewaySyncState.settings_id == 1)
        .values(acknowledged_gateway_version=version, last_ack_at=now))
