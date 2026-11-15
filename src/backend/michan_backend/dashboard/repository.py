"""Validate immutable catalog storage before every provisioning or read operation."""

from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from typing import Any
from uuid import UUID

from sqlalchemy import Table, exists, insert, or_, select, update
from sqlalchemy.exc import DataError
from sqlalchemy.orm import Session

from michan_backend.common.db import DataIntegrityError
from michan_backend.common.errors import Problem
from michan_backend.system_settings.repository import read_snapshot

from . import models
from .canonical import canonical, decimal_text
from .provisioning import validate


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
    """Validate bootstrap, catalog and quantity registry invariants before dashboard access."""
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

    return metadata, manifest, settings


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
    """Persist the canonical manifest, registry and initial quantity slots atomically."""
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
