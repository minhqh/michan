"""First-send marker and atomic original-evidence settlement."""

import json
from datetime import datetime, timedelta
from hashlib import sha256
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from michan_backend.dashboard import repository as observations
from michan_backend.dashboard.canonical import timestamp
from michan_backend.dashboard.models import DashboardDevice
from michan_backend.dashboard.responses import stamp
from michan_backend.gateway.protocol import encode
from michan_backend.system_settings.gateway_port import GatewayConnectionContext

from .models import (
    Command,
    CommandDiagnostic,
    CommandDispatch,
    CommandEvidence,
    CommandReconciliation,
    DeviceControl,
    LedAlertObservation,
)
from .schemas import canonical

if TYPE_CHECKING:
    from michan_backend.gateway.router import Connection


class ExecutionService:
    """Command-runtime mixin for dispatch markers and original evidence settlement."""
    def stop_dispatch(
        self,
        session: Session,
        command: Command,
        dispatch: CommandDispatch,
        reason: str
    ) -> None:
        """Reject provably unsent work; retain UNKNOWN when transmission was possible."""
        if command.executed_status not in {"PENDING", "UNKNOWN"}:
            return

        if dispatch.marker_at is None:
            command.executed_status = "REJECTED"
            command.error_code = "COMMAND_NOT_DISPATCHED"
            command.result_version = 3
            command.completed_at = max(self.clock.utcnow(), command.accepted_at)
            session.get(DeviceControl, command.device_id).active_cmd_id = None
            dispatch.phase = "CLOSED"
            dispatch.closed_reason = "COMMAND_NOT_DISPATCHED"
        else:
            command.executed_status = "UNKNOWN"
            command.result_version = 2
            command.error_code = reason
            command.unknown_since = command.unknown_since or self.clock.utcnow()


    def start_dispatch(self, connection: Connection, cmd_id: str) -> dict[str, Any] | None:
        """Revalidate dispatch and commit MAY_HAVE_SENT before any socket send."""
        marker_timing = None

        def operation(session: Session) -> dict[str, Any] | None:
            """Check current authority/deadlines and persist the first-send marker."""
            nonlocal marker_timing
            command = session.get(Command, cmd_id)
            dispatch = session.get(CommandDispatch, cmd_id)
            if (
                command is None
                or dispatch is None
                or command.executed_status != "PENDING"
                or dispatch.phase != "NEVER_STARTED"
            ):
                return None

            now = max(self.clock.utcnow(), command.accepted_at)
            marker_ticks = self.clock.monotonic_ns()
            device = session.get(DashboardDevice, command.device_id)
            control = session.get(DeviceControl, command.device_id)
            reason = self.unavailable(session, device, control, connection)
            if command.approval_mode == "AUTOMATIC":
                if self.auto_blocked(session, command.device_id):
                    reason = "PRIORITY_BLOCKED"

                automation = getattr(self.gateway, "automation", None)
                if automation is None or not automation.allowed(
                    session,
                    command.device_id,
                    command.intent,
                    command.command_source
                ):
                    reason = "PRIORITY_BLOCKED"

            if (
                reason
                or dispatch.accepted_process_id != self.process_id
                or dispatch.admitted_connection_id != connection.wire_id
                or self.deadline_now(command) >= command.dispatch_deadline_at
            ):
                self.stop_dispatch(session, command, dispatch, "TRANSPORT_UNCERTAIN")
                return None

            command.dispatch_started_at = now
            command.ack_deadline_at = now + timedelta(seconds=10)
            payload = {
                "type": "command.execute",
                "schema_version": connection.version,
                "gateway_id": command.gateway_id,
                "cmd_id": cmd_id,
                "device_id": command.device_id,
                "device_sequence": command.device_sequence,
                "intent": command.intent,
                "requested_state": command.requested_state,
                "accepted_at": stamp(command.accepted_at),
                "dispatch_started_at": stamp(now),
                "execute_before": stamp(command.ack_deadline_at),
                "manual_override_until": stamp(command.override_at_accept),
                "original_connection_id": connection.wire_id,
            }
            if connection.version == 3:
                # v3 source is an execution class. Keep origin in the durable
                # command log; a confirmed AI command must retain Manual priority.
                payload["command_source"] = (
                    "SUGGESTION_CONFIRM" if command.approval_mode == "CONFIRMED"
                    else command.command_source
                )

            encoded = encode(payload)
            dispatch.phase = "MAY_HAVE_SENT"
            dispatch.marker_at = now
            dispatch.dispatch_connection_id = connection.wire_id
            dispatch.dispatch_process_id = self.process_id
            dispatch.dispatch_payload = encoded
            dispatch.payload_sha256 = sha256(encoded.encode()).hexdigest()
            marker_timing = (now, marker_ticks)

            return payload

        with self.gateway.state.authority:
            payload = self.transaction(operation)
            if payload:
                timing = self.command_times.get(payload["device_id"])
                if timing and timing["cmd_id"] == cmd_id:
                    self.command_times[payload["device_id"]] = {
                        **timing,
                        "dispatch": marker_timing,
                    }

            return payload


    def transport_result(self, cmd_id: str, sent: bool) -> None:
        """Record send completion or classify an uncertain transport outcome."""
        def operation(session: Session) -> None:
            """Update transport facts without treating a send as execution evidence."""
            command = session.get(Command, cmd_id)
            dispatch = session.get(CommandDispatch, cmd_id)
            if command is None or dispatch is None:
                return

            if sent:
                if dispatch.marker_at is not None and command.sent_at is None:
                    command.sent_at = self.clock.utcnow()
            else:
                self.stop_dispatch(session, command, dispatch, "TRANSPORT_UNCERTAIN")

        self.transaction(operation)


    def diagnostic(
        self,
        session: Session,
        reason: str,
        proof: dict[str, Any],
        received_at: datetime
    ) -> None:
        """Persist a safe evidence diagnostic and canonical hash, not raw input text."""
        session.add(
            CommandDiagnostic(
                diagnostic_id=str(uuid4()),
                received_at=received_at,
                reason=reason,
                cmd_id=proof.get("cmd_id"),
                gateway_id=proof.get("gateway_id"),
                device_id=proof.get("device_id"),
                evidence_id=proof.get("evidence_id"),
                canonical_sha256=sha256(canonical(proof).encode()).hexdigest(),
            )
        )


    def accept_evidence(
        self,
        context: GatewayConnectionContext,
        attempt: tuple[Connection, dict[str, Any], datetime]
    ) -> dict[str, Any] | None:
        """Settle original Gateway evidence atomically with confirmed device state."""
        connection, value, received_at = attempt
        if value["type"] == "control.applied":
            return self.control_applied(connection, value)

        if value["type"] == "led.alert.state":
            return self.alert_state(connection, value, received_at)

        proof = value.get("evidence")
        if proof is None:
            if value["type"] == "command.query_result":
                self.query_result(connection, value)

            return None

        # Normalize timestamps for content identity while preserving original source times.
        proof = dict(proof)
        for name in (
            "applied_at",
            "gateway_ack_received_at",
            "durably_stored_at",
            "stored_manual_override_until",
        ):
            if proof[name] is not None:
                proof[name] = stamp(timestamp(proof[name]))

        original = canonical(proof)

        def operation(session: Session) -> dict[str, Any] | None:
            """Validate evidence identity and commit command, control and observation changes."""
            command = session.get(Command, proof["cmd_id"])
            dispatch = session.get(CommandDispatch, proof["cmd_id"])
            if command is None or dispatch is None or dispatch.marker_at is None:
                self.diagnostic(session, "INVALID_EVIDENCE", proof, received_at)
                return None

            control = session.get(DeviceControl, command.device_id)
            payload = json.loads(dispatch.dispatch_payload)
            fields = (
                "cmd_id",
                "gateway_id",
                "device_id",
                "device_sequence",
                "intent",
                "requested_state",
                "original_connection_id",
            )
            if (
                any(proof[k] != payload[k] for k in fields)
                or proof["gateway_id"] != context.gateway_id
                or proof["ledger_id"] != control.bound_ledger_id
                or (
                    command.override_at_accept is not None
                    and (
                        proof["stored_manual_override_until"] is None
                        or timestamp(proof["stored_manual_override_until"])
                        < command.override_at_accept
                    )
                )
            ):
                self.diagnostic(session, "INVALID_EVIDENCE", proof, received_at)
                return None

            def receipt(disposition: str) -> dict[str, Any]:
                """Build a receipt for the evidence disposition and current command result version."""
                return {
                    "type": "command.receipt",
                    "schema_version": 2,
                    "gateway_id": command.gateway_id,
                    "cmd_id": command.cmd_id,
                    "evidence_id": proof["evidence_id"],
                    "disposition": disposition,
                    "result_version": command.result_version,
                }

            existing = session.scalar(
                select(CommandEvidence).where(CommandEvidence.cmd_id == command.cmd_id)
            )
            if existing:
                if existing.canonical_original == original:
                    return receipt("DUPLICATE")

                self.diagnostic(session, "EVIDENCE_CONFLICT", proof, received_at)
                return receipt("CONFLICT")

            if session.get(CommandEvidence, proof["evidence_id"]) is not None:
                self.diagnostic(session, "EVIDENCE_CONFLICT", proof, received_at)
                return receipt("CONFLICT")

            revision = proof["source_revision"]
            alert = session.get(LedAlertObservation, command.device_id)
            if revision is not None:
                collision = session.scalar(
                    select(CommandEvidence.evidence_id).where(
                        CommandEvidence.device_id == command.device_id,
                        CommandEvidence.ledger_id == proof["ledger_id"],
                        CommandEvidence.source_revision == revision,
                    )
                )
                if (
                    collision
                    or (alert and alert.source_revision == revision)
                    or revision <= control.source_floor
                ):
                    self.diagnostic(session, "REVISION_CONFLICT", proof, received_at)
                    return receipt("CONFLICT")

            if command.executed_status not in {"PENDING", "UNKNOWN"}:
                self.diagnostic(session, "EVIDENCE_CONFLICT", proof, received_at)
                return receipt("CONFLICT")

            source_time = (
                timestamp(proof["applied_at"]) if proof["applied_at"] else None
            )
            now = self.clock.utcnow()
            session.add(
                CommandEvidence(
                    evidence_id=proof["evidence_id"],
                    cmd_id=command.cmd_id,
                    gateway_id=command.gateway_id,
                    device_id=command.device_id,
                    device_sequence=command.device_sequence,
                    ledger_id=proof["ledger_id"],
                    kind=proof["kind"],
                    canonical_original=original,
                    content_sha256=sha256(original.encode()).hexdigest(),
                    source_revision=revision,
                    original_connection_id=proof["original_connection_id"],
                    original_received_at=timestamp(proof["gateway_ack_received_at"])
                    if proof["gateway_ack_received_at"]
                    else None,
                    applied_at=source_time,
                    clock_quality=proof["clock_quality"],
                    first_be_received_at=received_at,
                    forwarding_connection_id=connection.wire_id,
                    outcome=proof["outcome"],
                    confirmed_state=proof["confirmed_state"],
                    error_code=proof["error_code"],
                    durably_stored_at=timestamp(proof["durably_stored_at"]),
                    backend_committed_at=now,
                )
            )

            command.executed_status = {
                "APPLIED": "SUCCEEDED",
                "FAILED": "FAILED",
                "NEVER_FORWARDED": "REJECTED",
            }[proof["outcome"]]

            command.error_code = proof["error_code"]
            command.result_version = 3
            command.ack_received_at = received_at
            command.completed_at = max(now, command.accepted_at)
            control.active_cmd_id = None
            dispatch.phase = "CLOSED"
            dispatch.closed_reason = proof["error_code"]
            reconciliation = session.get(CommandReconciliation, command.cmd_id)
            if reconciliation:
                reconciliation.last_outcome = "EVIDENCE"
                reconciliation.query_id = None

            if proof["outcome"] == "APPLIED":
                previous = observations.read_confirmed(session, command.device_id)
                barrier = max(
                    previous["source_revision"] if previous else 0,
                    alert.source_revision if alert else 0,
                )
                if revision > barrier:
                    trusted = (
                        source_time is not None and proof["clock_quality"] == "TRUSTED"
                    )
                    observed = source_time if trusted else received_at
                    time_source = "SOURCE_APPLIED" if trusted else "BACKEND_RECEIVED"
                    if previous and observed < previous["observed_at"]:
                        observed = max(previous["observed_at"], received_at)
                        time_source = "BACKEND_RECEIVED"
                        self.diagnostic(session, "CLOCK_ANOMALY", proof, received_at)

                    observations.record_confirmed_in_session(
                        session,
                        {
                            "device_id": command.device_id,
                            "state": proof["confirmed_state"],
                            "observed_at": observed,
                            "last_command_id": command.cmd_id,
                            "manual_override_until": control.manual_override_until,
                            "source_revision": revision,
                            "source_kind": "COMMAND_ACK",
                            "observed_time_source": time_source,
                        },
                        command_evidence=True,
                    )

            if revision is not None:
                control.highest_source_revision = max(
                    control.highest_source_revision,
                    revision
                )

            session.flush()

            return receipt("ACCEPTED")

        return self.transaction(operation)
