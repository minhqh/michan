"""Per-connection durable control handover and independent LED evidence."""

import json
from datetime import datetime, timedelta
from hashlib import sha256
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from michan_backend.common.db import DataIntegrityError
from michan_backend.dashboard.canonical import timestamp
from michan_backend.dashboard.models import DashboardDevice
from michan_backend.dashboard.responses import stamp

from .models import (
    MAX_COUNTER,
    Command,
    CommandEvidence,
    DeviceControl,
    LedAlertObservation,
)
from .schemas import canonical

if TYPE_CHECKING:
    from michan_backend.gateway.router import Connection


def unknown_alert() -> dict[str, Any]:
    """Return the conservative LED overlay when fresh trusted evidence is absent."""
    return {
        "state": "UNKNOWN",
        "reasons": [],
        "source_revision": None,
        "observed_at": None,
        "valid_until": None,
    }


class ControlService:
    """Command-runtime mixin for control handover and independent LED evidence."""
    def _sync_frame(self, control: DeviceControl) -> dict[str, Any]:
        """Advance a device's sync version and capture a new control handover frame."""
        if control.last_sync_version >= MAX_COUNTER:
            raise DataIntegrityError()

        control.last_sync_version += 1
        frame = {
            "type": "control.sync",
            "schema_version": 2,
            "gateway_id": control.gateway_id,
            "sync_id": str(uuid4()),
            "device_id": control.device_id,
            "control_version": control.last_sync_version,
            "manual_override_until": stamp(control.manual_override_until),
            "source_revision_floor": control.highest_source_revision,
            "expected_ledger_id": control.bound_ledger_id,
        }

        return {
            "frame": frame,
            "sent_at": self.clock.utcnow(),
            "applied": False,
            "override_version": control.override_version,
            "last_send": self.clock.monotonic_ns(),
        }


    def control_sync(self, connection: Connection) -> list[dict[str, Any]]:
        """Commit control versions before installing the connection's sync snapshots."""
        def operation(session: Session) -> dict[str, dict[str, Any]]:
            """Prepare a durable initial handover for every provisioned device."""
            self._ready(session)
            frames = {}
            for control in session.scalars(
                select(DeviceControl).order_by(DeviceControl.device_id)
            ):
                frames[control.device_id] = self._sync_frame(control)

            return frames

        with self.gateway.state.business(connection.context):
            frames = self.transaction(operation)
            connection.command_syncs = frames

        return [s["frame"] for s in frames.values()]


    def control_updates(self, connection: Connection) -> list[dict[str, Any]]:
        """Emit changed control handovers and retry unapplied snapshots after five seconds."""
        if not connection.command_syncs:
            return []

        def operation(session: Session) -> dict[str, dict[str, Any]]:
            """Advance only changed locks that are safe to synchronize during dispatch."""
            updates = {}
            for control in session.scalars(select(DeviceControl)):
                current = connection.command_syncs.get(control.device_id)
                # An accepted execution carries the same lock. Do not invalidate its
                # ready snapshot mid-dispatch. UNKNOWN must still propagate its lock
                # independently: resolution may never arrive.
                active = (
                    session.get(Command, control.active_cmd_id)
                    if control.active_cmd_id
                    else None
                )
                if (
                    current
                    and control.override_version != current["override_version"]
                    and (active is None or active.executed_status == "UNKNOWN")
                ):
                    updates[control.device_id] = self._sync_frame(control)

            if not updates:
                from michan_backend.common.db import without_mutation

                return without_mutation({})

            return updates

        with self.gateway.state.business(connection.context):
            updates = self.transaction(operation)
            connection.command_syncs.update(updates)
            frames = [item["frame"] for item in updates.values()]
            now = self.clock.monotonic_ns()
            for device, sync in connection.command_syncs.items():
                if (
                    device not in updates
                    and not sync["applied"]
                    and now - sync["last_send"] >= 5_000_000_000
                ):
                    sync["last_send"] = now
                    frames.append(sync["frame"])

            return frames


    def control_applied(self, connection: Connection, value: dict[str, Any]) -> None:
        """Accept a matching handover receipt and bind its durable Gateway ledger."""
        sync = connection.command_syncs.get(value["device_id"])
        if not sync:
            return

        expected = sync["frame"]

        def operation(session: Session) -> bool:
            """Validate versions, revision floor and lock deadline before ledger binding."""
            control = session.get(DeviceControl, value["device_id"])
            stored = (
                timestamp(value["stored_manual_override_until"])
                if value["stored_manual_override_until"]
                else None
            )
            required = (
                timestamp(expected["manual_override_until"])
                if expected["manual_override_until"]
                else None
            )
            if (
                control is None
                or value["sync_id"] != expected["sync_id"]
                or value["control_version"] != expected["control_version"]
                or value["source_revision_floor"] < expected["source_revision_floor"]
                or (required is not None and (stored is None or stored < required))
                or control.bound_ledger_id not in {None, value["ledger_id"]}
            ):
                return False

            control.bound_ledger_id = value["ledger_id"]

            return True

        valid = self.transaction(operation)
        if valid:
            sync.update(
                applied=True,
                clock_status=value["clock_status"],
                ledger_id=value["ledger_id"],
            )

        return


    def led_projection(self, session: Session, device_id: str, connection: Connection | None = None) -> dict[str, Any]:
        """Expose LED state only while connection, clock, ledger and freshness agree."""
        now = self.effective_now()
        if not self.clock_trusted:
            return unknown_alert()

        connection = connection or self.gateway.connection
        if connection is None or not self.gateway.state.is_online(connection.context):
            return unknown_alert()

        sync = getattr(connection, "command_syncs", {}).get(device_id)
        row = session.get(LedAlertObservation, device_id)
        timing = self.alert_times.get(device_id)
        if (
            row is not None
            and timing
            and timing["sync_id"] == row.sync_id
            and timing["report_sequence"] == row.report_sequence
        ):
            now = max(
                now,
                timing["received_at"]
                + timedelta(
                    seconds=(self.clock.monotonic_ns() - timing["ticks"])
                    / 1_000_000_000
                ),
            )

        if (
            row is None
            or not sync
            or not sync.get("applied")
            or sync.get("clock_status") != "TRUSTED"
            or row.process_id != self.process_id
            or row.forwarding_connection_id != connection.wire_id
            or row.sync_id != sync["frame"]["sync_id"]
            or row.clock_status != "TRUSTED"
            or row.state == "UNKNOWN"
            or now >= row.valid_until
        ):
            return unknown_alert()

        return {
            "state": row.state,
            "reasons": json.loads(row.reasons),
            "source_revision": row.source_revision,
            "observed_at": stamp(row.observed_at),
            "valid_until": stamp(row.valid_until),
        }


    def alert_state(self, connection: Connection, value: dict[str, Any], received_at: datetime) -> None:
        """Validate and persist independent LED evidence without settling a command."""
        received_ticks = self.clock.monotonic_ns()
        sync = connection.command_syncs.get(value["device_id"])
        observed = timestamp(value["observed_at"])
        if (
            not sync
            or not sync.get("applied")
            or value["sync_id"] != sync["frame"]["sync_id"]
            or observed > received_at + timedelta(seconds=2)
            or observed < sync["sent_at"] - timedelta(seconds=2)
        ):
            return

        semantic = canonical(
            {
                k: value[k]
                for k in (
                    "device_id",
                    "ledger_id",
                    "source_revision",
                    "state",
                    "reasons",
                )
            }
        )
        digest = sha256(semantic.encode()).hexdigest()

        def operation(session: Session) -> dict[str, Any] | None:
            """Advance LED observation ordering and reject conflicting source revisions."""
            device = session.get(DashboardDevice, value["device_id"])
            control = session.get(DeviceControl, value["device_id"])
            if (
                device is None
                or device.type != "LED"
                or control.bound_ledger_id != value["ledger_id"]
            ):
                return

            row = session.get(LedAlertObservation, device.device_id)
            revision = value["source_revision"]
            if row:
                if revision < row.source_revision or (
                    revision == row.source_revision and row.semantic_sha256 != digest
                ):
                    return

                if row.sync_id == value["sync_id"] and (
                    value["report_sequence"] <= row.report_sequence
                    or observed <= row.observed_at
                ):
                    return

            if (
                row is None or revision != row.source_revision
            ) and revision <= control.highest_source_revision:
                return

            if session.scalar(
                select(CommandEvidence.evidence_id).where(
                    CommandEvidence.device_id == device.device_id,
                    CommandEvidence.ledger_id == value["ledger_id"],
                    CommandEvidence.source_revision == revision,
                )
            ):
                return

            if row is None:
                row = LedAlertObservation(device_id=device.device_id)
                session.add(row)

            for name in (
                "gateway_id",
                "ledger_id",
                "source_revision",
                "state",
                "sync_id",
                "report_sequence",
                "clock_status",
            ):
                setattr(row, name, value[name])

            row.reasons = canonical(value["reasons"])
            row.forwarding_connection_id = connection.wire_id
            row.process_id = self.process_id
            row.observed_at, row.received_at = observed, received_at
            row.valid_until = observed + timedelta(seconds=8)
            row.semantic_sha256 = digest
            control.highest_source_revision = max(
                control.highest_source_revision,
                revision
            )

            return {
                "state": row.state if row.clock_status == "TRUSTED" else "UNKNOWN",
                "valid_until": row.valid_until,
            }

        alert = self.transaction(operation)
        if alert is not None:
            alert["sync_id"] = value["sync_id"]
            alert["expires_ticks"] = received_ticks + int(
                (alert["valid_until"] - received_at).total_seconds() * 1_000_000_000
            )
            connection.alerts[value["device_id"]] = alert
            self.alert_times[value["device_id"]] = {
                "sync_id": value["sync_id"],
                "report_sequence": value["report_sequence"],
                "received_at": received_at,
                "ticks": received_ticks,
            }

        return
