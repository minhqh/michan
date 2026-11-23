"""Command transactions use Gateway authority before the shared database guard."""

from collections.abc import Callable
from datetime import datetime, timedelta
from threading import BoundedSemaphore
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from michan_backend.common.clock import Clock
from michan_backend.common.config import Settings
from michan_backend.common.db import (
    DataIntegrityError,
    without_mutation,
    write_transaction,
)
from michan_backend.common.errors import CommandProblem, Problem
from michan_backend.common.schema import check_schema
from michan_backend.dashboard import repository as dashboard_repository
from michan_backend.dashboard.models import DashboardDevice, DeviceConfirmedObservation
from michan_backend.dashboard.schemas import QueryPairs
from michan_backend.identity.models import User
from michan_backend.identity.repository import valid_session

from .control import ControlService
from .execution import ExecutionService
from .models import MAX_COUNTER, Command, CommandDispatch, DeviceControl
from .ports import AdmissionResources, Reservation
from .repository import history
from .schemas import INTENTS, CreateCommandRequest, canonical, history_query, project

if TYPE_CHECKING:
    from michan_backend.gateway.adapter import GatewayAdapter
    from michan_backend.gateway.router import Connection


class CommandService(ControlService, ExecutionService):
    """Admit commands atomically and expose authoritative command projections."""
    def __init__(
        self,
        sessions:
        sessionmaker[Session],
        settings: Settings,
        clock: Clock,
        gateway: GatewayAdapter
    ) -> None:
        """Bind infrastructure and initialize bounded command capacity and clock anchors."""
        self.sessions, self.settings, self.clock, self.gateway = (
            sessions,
            settings,
            clock,
            gateway,
        )
        self.process_id = str(uuid4())
        self.capacity = BoundedSemaphore(8)
        self.clock_anchor = clock.utcnow()
        self.monotonic_anchor = clock.monotonic_ns()
        self.clock_trusted = True

        # One latest command per provisioned device, never an unbounded outbox.
        self.command_times = {}

        self.alert_times = {}


    def effective_now(self) -> datetime:
        """Bound wall-clock rollback using elapsed monotonic time and flag clock drift."""
        wall = self.clock.utcnow()
        elapsed = (self.clock.monotonic_ns() - self.monotonic_anchor) / 1_000_000_000
        monotonic_wall = self.clock_anchor + timedelta(seconds=elapsed)
        if abs((wall - monotonic_wall).total_seconds()) > 2:
            self.clock_trusted = False

        # UTC rollback cannot extend an execution or evidence-freshness deadline.
        return max(wall, monotonic_wall) if not self.clock_trusted else wall


    def command_now(self, cmd_id: str, device_id: str, *, dispatched: bool = False) -> datetime:
        """Evaluate a command deadline against its admission or dispatch clock anchor."""
        now = self.effective_now()
        timing = self.command_times.get(device_id)
        if timing and timing["cmd_id"] == cmd_id:
            anchor = timing.get("dispatch") if dispatched else timing["accept"]
            if anchor:
                wall, ticks = anchor
                now = max(
                    now,
                    wall
                    + timedelta(
                        seconds=(self.clock.monotonic_ns() - ticks) / 1_000_000_000
                    ),
                )

        return now


    def deadline_now(self, command: Command) -> datetime:
        """Choose the admission or dispatch anchor matching the command's lifecycle."""
        return self.command_now(
            command.cmd_id,
            command.device_id,
            dispatched=command.dispatch_started_at is not None,
        )


    def check_ready(self) -> None:
        """Require valid schema and provisioned control state before command work."""
        with self.sessions() as session:
            self._ready(session)


    def _ready(self, session: Session) -> None:
        """Validate schema and catalog integrity in the caller's session."""
        check_schema(session)
        dashboard_repository.readiness(session, self.settings.gateway_id)


    def transaction[T](self, operation: Callable[[Session], T]) -> T:
        """Run a typed callback under the shared mutation guard with bounded retries."""
        return write_transaction(
            self.sessions,
            operation,
            max_attempts=self.settings.db_tx_max_attempts
        )


    def authorize(self, session: Session, digest: str) -> User:
        """Resolve a live session and require a current home-user or Admin role."""
        _, user = valid_session(session, digest, self.clock.utcnow())
        if user.role not in {"HOME_USER", "ADMIN"}:
            raise Problem("FORBIDDEN")

        return user


    def get(self, cmd_id: str, *, digest: str) -> dict[str, Any]:
        """Return an owned command, allowing an Admin to read any owner's command."""
        with self.sessions() as session:
            user = self.authorize(session, digest)
            self._ready(session)
            command = session.get(Command, cmd_id)
            if command is None or (
                command.user_id != user.user_id and user.role != "ADMIN"
            ):
                raise Problem("COMMAND_NOT_FOUND")

            return project(command, self.deadline_now(command))


    def history(self, pairs: QueryPairs, *, digest: str, body: bytes = b"") -> dict[str, Any]:
        """Return an Admin-only history page with effective deadline projections."""
        with self.sessions() as session:
            user = self.authorize(session, digest)
            if user.role != "ADMIN":
                raise Problem("FORBIDDEN")

            self._ready(session)
            now = self.effective_now()
            query = history_query(pairs, now, body=body)
            times = {
                item["cmd_id"]: self.command_now(
                    item["cmd_id"],
                    device,
                    dispatched="dispatch" in item
                )
                for device, item in list(self.command_times.items())
            }

            return history(session, query, now, times)


    def unavailable(
        self,
        session: Session,
        device: DashboardDevice,
        control: DeviceControl,
        connection: Connection | None
    ) -> str | None:
        """Return the admission-blocking reason, or None when dispatch is eligible."""
        self.effective_now()
        if not self.clock_trusted:
            return "GATEWAY_UNAVAILABLE"

        status, _ = self.gateway.state.snapshot(device.gateway_id)
        if status == "OFFLINE":
            return "GATEWAY_OFFLINE"

        if (
            connection is None
            or not connection.ready
            or getattr(connection, "version", 1) not in {2, 3}
            or not self.gateway.state.is_online(connection.context)
        ):
            return "GATEWAY_UNAVAILABLE"

        sync = connection.command_syncs.get(device.device_id)
        if (
            not sync
            or not sync.get("applied")
            or sync.get("clock_status") != "TRUSTED"
            or control.bound_ledger_id is None
        ):
            return "GATEWAY_UNAVAILABLE"

        if getattr(connection, "version", 1) == 3 and not getattr(
            connection,
            "alarm_version",
            0
        ):
            return "GATEWAY_UNAVAILABLE"

        if device.type == "LED":
            from michan_backend.alerts.models import AlarmOutput

            desired = session.get(AlarmOutput, device.gateway_id)
            if desired is not None and desired.desired == "ACTIVE":
                return "PRIORITY_BLOCKED"

            overlay = self.led_projection(session, device.device_id, connection)
            if overlay["state"] == "ACTIVE":
                return "PRIORITY_BLOCKED"

            if overlay["state"] != "INACTIVE":
                return "GATEWAY_UNAVAILABLE"

        return None


    def commit[T](self, operation: Callable[[Session, AdmissionResources], T]) -> T:
        """Compose a producer decision and command in one guarded transaction."""
        self.recover()
        resources = []
        try:
            with self.gateway.state.authority:

                def attempt(session: Session) -> T:
                    """Release reservations from a failed attempt before retrying the producer."""
                    for permit, _, _ in resources:
                        permit.release()

                    resources.clear()

                    return operation(session, resources)

                result = self.transaction(attempt)
                for permit, command, ticks in resources:
                    self.command_times[command.device_id] = {
                        "cmd_id": command.cmd_id,
                        "accept": (command.accepted_at, ticks),
                    }

            for permit, command, ticks in resources:
                permit.enqueue(command.cmd_id)

            return result
        finally:
            for permit, command, ticks in resources:
                permit.release()


    def admit(
        self,
        session: Session,
        resources: AdmissionResources,
        *,
        device_id: str,
        target: str,
        source: str,
        user_id: str | None = None,
        recognition: str = "NONE",
        confidence: float | None = None,
        raw_text: str | None = None,
        suggestion_id: str | None = None,
        client_request_id: str | None = None,
        extend_override: bool = True,
        approval_mode: str | None = None,
    ) -> Command:
        """Trusted producer boundary. Caller holds Gateway authority and DB guard.

        Resource reservations survive only the winning transaction. No network here.
        """
        self._ready(session)
        device = session.get(DashboardDevice, device_id)
        if device is None:
            raise Problem("DEVICE_NOT_FOUND")

        intent = INTENTS.get((device.type, target))
        if intent is None or source not in {
            "UI_BUTTON",
            "VOICE",
            "TEMP_RULE",
            "SUGGESTION_CONFIRM",
            "RECOMMENDER",
        }:
            raise Problem("VALIDATION_ERROR")

        if source in {"UI_BUTTON", "VOICE"} and (
            not extend_override or user_id is None
        ):
            raise DataIntegrityError()

        approval_mode = approval_mode or (
            "AUTOMATIC" if source in {"TEMP_RULE", "RECOMMENDER"}
            else "CONFIRMED" if source == "SUGGESTION_CONFIRM" else "DIRECT"
        )
        if approval_mode not in {"AUTOMATIC", "CONFIRMED", "DIRECT"}:
            raise DataIntegrityError()
        if approval_mode == "CONFIRMED" and (
            source not in {"RECOMMENDER", "SUGGESTION_CONFIRM"}
            or user_id is None or suggestion_id is None or recognition != "CONTEXT"
        ):
            raise DataIntegrityError()
        if source == "TEMP_RULE" and approval_mode != "AUTOMATIC":
            raise DataIntegrityError()
        if source == "RECOMMENDER" and approval_mode == "DIRECT":
            raise DataIntegrityError()
        if approval_mode == "AUTOMATIC" and extend_override:
            raise DataIntegrityError()

        control = session.get(DeviceControl, device_id)
        connection = self.gateway.connection
        reason = self.unavailable(session, device, control, connection)
        # v2 has a manual-only, non-null lock contract. Never downgrade new semantics.
        if source != "UI_BUTTON" and getattr(connection, "version", 1) != 3:
            reason = "GATEWAY_UNAVAILABLE"

        if approval_mode == "AUTOMATIC" and self.auto_blocked(
            session,
            device_id
        ):
            reason = "PRIORITY_BLOCKED"

        if control.active_cmd_id:
            active = session.get(Command, control.active_cmd_id)
            reason = (
                "DEVICE_RESULT_UNRESOLVED"
                if project(active, self.deadline_now(active))["executed_status"]
                == "UNKNOWN"
                else "DEVICE_BUSY"
            )

        permit = None
        if reason is None:
            if not self.capacity.acquire(blocking=False):
                raise Problem("COMMAND_CAPACITY_UNAVAILABLE")

            permit = Reservation(
                lambda item: self.gateway.enqueue_command(
                    connection,
                    item,
                    self.capacity.release
                ),
                self.capacity.release,
            )

        now = self.clock.utcnow()
        command = Command(
            cmd_id=str(uuid4()),
            user_id=user_id,
            operation="UI_DEVICE_CONTROL" if source == "UI_BUTTON" else None,
            client_request_id=client_request_id if source == "UI_BUTTON" else None,
            content_version=1,
            canonical_content=canonical(
                {"device_id": device_id, "requested_state": target}
            ),
            gateway_id=device.gateway_id,
            device_id=device_id,
            device_type=device.type,
            requested_state=target,
            intent=intent,
            command_source=source,
            approval_mode=approval_mode,
            recognition_source=recognition,
            confidence_score=confidence,
            raw_text=raw_text,
            suggestion_id=suggestion_id,
            executed_status="REJECTED" if reason else "PENDING",
            error_code=reason,
            created_at=now,
            completed_at=now if reason else None,
            result_version=1,
        )
        if permit is not None:
            resources.append((permit, command, self.clock.monotonic_ns()))

        if reason is None:
            if control.last_accepted_sequence >= MAX_COUNTER:
                raise DataIntegrityError()

            deadline = control.manual_override_until
            if extend_override:
                deadline = max(deadline or now, now + timedelta(minutes=30))

            if deadline != control.manual_override_until:
                if control.override_version >= MAX_COUNTER:
                    raise DataIntegrityError()

                control.override_version += 1

            command.accepted_at = now
            command.device_sequence = control.last_accepted_sequence + 1
            command.override_at_accept = deadline
            command.dispatch_deadline_at = now + timedelta(seconds=5)

        session.add(command)
        session.flush()
        if reason is None:
            control.last_accepted_sequence = command.device_sequence
            control.manual_override_until = command.override_at_accept
            control.active_cmd_id = command.cmd_id
            observation = session.get(DeviceConfirmedObservation, device_id)
            if observation:
                observation.manual_override_until = command.override_at_accept

            session.add(
                CommandDispatch(
                    cmd_id=command.cmd_id,
                    accepted_process_id=self.process_id,
                    admitted_connection_id=connection.wire_id,
                    phase="NEVER_STARTED",
                )
            )
            session.flush()

        return command


    def auto_blocked(self, session: Session, device_id: str) -> bool:
        """Check whether a device's manual override still suppresses automation."""
        control = session.get(DeviceControl, device_id)
        return (
            control.manual_override_until is not None
            and self.effective_now() < control.manual_override_until
        )


    def create(self, value: dict[str, Any], *, digest: str) -> tuple[dict[str, Any], int]:
        """Deduplicate a manual request and return its command projection/status."""
        value = CreateCommandRequest.model_validate(value).model_dump()
        content = canonical(
            {
                "device_id": value["device_id"],
                "requested_state": value["requested_state"],
            }
        )

        def operation(session: Session, resources: AdmissionResources) -> dict[str, Any]:
            """Revalidate identity, resolve idempotency and admit a manual command."""
            user = self.authorize(session, digest)
            self._ready(session)
            existing = session.scalar(
                select(Command).where(
                    Command.user_id == user.user_id,
                    Command.operation == "UI_DEVICE_CONTROL",
                    Command.client_request_id == value["client_request_id"],
                )
            )
            if existing is not None:
                if existing.canonical_content != content:
                    raise CommandProblem("REQUEST_ID_CONFLICT")

                return without_mutation(project(existing, self.deadline_now(existing)))

            command = self.admit(
                session,
                resources,
                device_id=value["device_id"],
                target=value["requested_state"],
                source="UI_BUTTON",
                user_id=user.user_id,
                client_request_id=value["client_request_id"],
            )

            return project(command, self.deadline_now(command))

        result = self.commit(operation)
        if result["executed_status"] == "REJECTED":
            raise CommandProblem(result["error_code"], result["cmd_id"])

        return result, 202 if result["executed_status"] == "PENDING" else 200
