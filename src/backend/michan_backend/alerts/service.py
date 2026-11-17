"""Alert lifecycle, sensor conditions and versioned Gateway alarm delivery."""

from typing import TYPE_CHECKING, Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from michan_backend.common.changes import changed
from michan_backend.common.listing import page
from michan_backend.dashboard.ports import ConnectionStatus
from michan_backend.dashboard.responses import stamp
from michan_backend.dashboard.schemas import ClassifiedQuantity
from michan_backend.system_settings.gateway_port import GatewayConnectionContext

from .models import AlarmOutput, Alert

if TYPE_CHECKING:
    from michan_backend.commands.recovery import CommandRuntime
    from michan_backend.gateway.router import Connection


def dto(row: Alert) -> dict[str, Any]:
    """Project an alert episode with public timestamps and its current version."""
    return {
        name: stamp(value) if hasattr(value, "tzinfo") else value
        for name in (
            "alert_id",
            "kind",
            "source_id",
            "status",
            "created_at",
            "resolved_at",
            "version",
        )
        for value in [getattr(row, name)]
    }


class AlertService:
    """Maintain alert episodes and versioned alarm desire in guarded transactions."""
    def __init__(self, commands: CommandRuntime) -> None:
        """Share command-runtime authority, persistence and clock dependencies."""
        self.commands = commands
        self.last_connection = None


    def set(self, session: Session, kind: str, source: str, active: bool) -> None:
        """Create or resolve one active source condition without duplicating an episode."""
        row = session.scalar(
            select(Alert).where(
                Alert.kind == kind,
                Alert.source_id == source,
                Alert.status == "ACTIVE"
            )
        )

        if active and row is None:
            row = Alert(
                alert_id=str(uuid4()),
                kind=kind,
                source_id=source,
                status="ACTIVE",
                created_at=self.commands.clock.utcnow(),
                version=1,
            )
            session.add(row)

        elif not active and row is not None:
            row.status = "RESOLVED"
            row.resolved_at = self.commands.clock.utcnow()
            row.version += 1

        else: return

        session.flush()
        if kind == "SECURITY":
            self.output(session)


    def output(self, session: Session) -> None:
        """Reconcile alarm desire with active security alerts and advance its version."""
        active = (
            session.scalar(
                select(Alert.alert_id)
                .where(Alert.kind == "SECURITY", Alert.status == "ACTIVE")
                .limit(1)
            )
            is not None
        )
        gateway_id = self.commands.settings.gateway_id
        desired = "ACTIVE" if active else "INACTIVE"
        row = session.get(AlarmOutput, gateway_id)

        if row is None:
            row = AlarmOutput(
                gateway_id=gateway_id,
                desired=desired,
                version=1,
                delivered_version=0,
                delivery_status="PENDING",
                updated_at=self.commands.clock.utcnow(),
            )
            session.add(row)

        elif row.desired != desired:
            row.desired = desired
            row.version += 1
            row.delivery_status = "PENDING"
            row.updated_at = self.commands.clock.utcnow()


    def sensor(
        self,
        session: Session,
        sensor: str,
        quantity: ClassifiedQuantity,
        settings: dict[str, Any]
    ) -> None:
        """Map quantity validity and away-mode door observations to alert conditions."""
        name = quantity["quantity"]
        valid = quantity["quality"] == "VALID"
        self.set(session, "SENSOR_FAULT", sensor + ":" + name, not valid)
        if name == "door_open" and valid:
            self.set(
                session,
                "SECURITY",
                sensor,
                settings["away_mode"] and quantity["value_text"] == "1",
            )


    def settings_changed(self, session: Session, settings: dict[str, Any]) -> None:
        """Resolve active security conditions when away mode is disabled."""
        if not settings["away_mode"]:
            for row in session.scalars(
                select(Alert).where(Alert.kind == "SECURITY", Alert.status == "ACTIVE")
            ).all():
                self.set(session, "SECURITY", row.source_id, False)


    def tick(self, session: Session, status: ConnectionStatus) -> None:
        """Refresh alarm desire and reconcile trusted Gateway liveness alerts."""
        connection = self.commands.gateway.connection
        if connection is not None and connection.version == 3:
            self.output(session)

        if status in {"ONLINE", "OFFLINE"}:
            self.set(
                session,
                "GATEWAY_OFFLINE",
                self.commands.settings.gateway_id,
                status == "OFFLINE",
            )


    def frame(self, connection: Connection | None) -> dict[str, Any] | None:
        """Build the current v3 alarm-desire frame only for a ready connection."""
        if connection is None or connection.version != 3 or not connection.ready:
            return None

        with self.commands.sessions() as session:
            row = session.get(AlarmOutput, self.commands.settings.gateway_id)
            if row is None:
                return None

            return {
                "type": "alarm.desired",
                "schema_version": 3,
                "gateway_id": row.gateway_id,
                "version": row.version,
                "security": row.desired == "ACTIVE",
                "sound_requested": row.desired == "ACTIVE",
            }


    def receipt(self, context: GatewayConnectionContext, value: dict[str, Any]) -> None:
        """Accept delivery evidence only for the current alarm version and connection."""
        with self.commands.gateway.state.business(context):

            def operation(session: Session) -> bool:
                """Update matching delivery status idempotently
                inside the guarded transaction."""
                row = session.get(AlarmOutput, value["gateway_id"])
                if row and value["version"] == row.version:
                    if (
                        row.delivered_version == row.version
                        and row.delivery_status == value["delivery_status"]
                    ):
                        return True

                    row.delivered_version = row.version
                    row.delivery_status = value["delivery_status"]
                    changed(
                        session,
                        "alert.updated",
                        row.gateway_id,
                        version=row.version
                    )

                    return True

                return False

            accepted = self.commands.transaction(operation)
            connection = self.commands.gateway.connection
            if accepted and connection and connection.context is context:
                connection.alarm_version = value["version"]


    def read(self, query: tuple[str, int, int], *, digest: str) -> dict[str, Any]:
        """Authorize and return a filtered alert page with alarm delivery metadata."""
        with self.commands.sessions() as session:
            self.commands.authorize(session, digest)
            self.commands._ready(session)
            result = page(session, Alert, *query, Alert.alert_id, dto)

            row = session.get(AlarmOutput, self.commands.settings.gateway_id)
            result["alarm_output"] = (
                None
                if row is None
                else {
                    "desired": row.desired,
                    "version": row.version,
                    "delivered_version": row.delivered_version,
                    "delivery_status": row.delivery_status,
                    "hardware_verified": False,
                }
            )
            return result
