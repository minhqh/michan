"""Command storage boundary; startup never reconstructs execution work."""

from datetime import timedelta
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from michan_backend.common.clock import Clock
from michan_backend.common.config import Settings
from michan_backend.common.db import DataIntegrityError, without_mutation
from michan_backend.common.schema import check_schema
from michan_backend.dashboard.repository import readiness

from .models import Command, CommandDispatch, CommandReconciliation
from .service import CommandService

if TYPE_CHECKING:
    from michan_backend.gateway.adapter import GatewayAdapter
    from michan_backend.gateway.router import Connection


class CommandRuntime(CommandService):
    """Composition seam sharing the app's sessions and Gateway-owned workers.

    Readiness is explicit so an unprovisioned application can still serve setup
    and identity routes. It does not repair state or enqueue stored commands.
    """

    def __init__(
        self,
        sessions: sessionmaker[Session],
        settings: Settings,
        clock: Clock,
        gateway: GatewayAdapter
    ) -> None:
        """Initialize command services and the process-local one-time recovery guard."""
        super().__init__(sessions, settings, clock, gateway)
        self.recovered = False
        self.query_floors = {}


    def check_ready(self) -> None:
        """Validate migration and provisioned catalog state without repairing storage."""
        with self.sessions() as session:
            check_schema(session)
            readiness(session, self.settings.gateway_id)


    def create(self, value: dict[str, Any], *, digest: str) -> tuple[dict[str, Any], int]:
        # Startup can keep setup/identity available after a storage failure. Command
        # admission must first finish the serialized recovery transaction.
        """Complete recovery before entering manual command admission."""
        self.recover()
        return super().create(value, digest=digest)


    def recover(self) -> None:
        """Classify unfinished work from earlier processes without resending execution."""
        if self.recovered:
            return

        def operation(session: Session) -> None:
            """Reject never-started work and preserve uncertainty for marked dispatches."""
            self._ready(session)
            now = self.effective_now()
            rows = session.scalars(
                select(Command).where(
                    Command.executed_status.in_(("PENDING", "UNKNOWN"))
                )
            ).all()
            if not rows:
                return without_mutation(None)

            for command in rows:
                dispatch = session.get(CommandDispatch, command.cmd_id)
                if dispatch is None:
                    raise DataIntegrityError()

                if dispatch.accepted_process_id == self.process_id:
                    continue

                self.stop_dispatch(session, command, dispatch, "TRANSPORT_UNCERTAIN")
                if dispatch.marker_at is not None:
                    query = session.get(CommandReconciliation, command.cmd_id)
                    if query is None:
                        query = CommandReconciliation(cmd_id=command.cmd_id)
                        session.add(query)

                    query.query_id = None
                    query.query_deadline_at = None
                    query.next_query_not_before = max(
                        query.next_query_not_before or now,
                        now + timedelta(seconds=15)
                    )
                    query.query_process_id = self.process_id
                    query.query_connection_id = None
                    self.query_floors[command.cmd_id] = (
                        self.clock.monotonic_ns() + 15_000_000_000
                    )

        with self.gateway.state.authority:
            self.transaction(operation)
            self.recovered = True


    def tick(self, connection: Connection | None) -> list[dict[str, Any]]:
        """Expire dispatch/ACK deadlines and schedule bounded reconciliation queries."""
        self.recover()

        def operation(session: Session) -> list[dict[str, Any]]:
            """Materialize timeout transitions and reserve eligible evidence lookups."""
            self._ready(session)
            now = self.effective_now()
            outgoing = []
            rows = session.scalars(
                select(Command)
                .where(Command.executed_status.in_(("PENDING", "UNKNOWN")))
                .order_by(Command.accepted_at)
            ).all()
            if not rows:
                return without_mutation([])

            online = (
                connection is not None
                and connection.ready
                and connection.version in {2, 3}
                and self.gateway.state.is_online(connection.context)
            )
            for command in rows:
                dispatch = session.get(CommandDispatch, command.cmd_id)
                if dispatch is None:
                    raise DataIntegrityError()

                if dispatch.marker_at is None:
                    if (
                        self.deadline_now(command) >= command.dispatch_deadline_at
                        or not online
                        or dispatch.admitted_connection_id != connection.wire_id
                    ):
                        self.stop_dispatch(
                            session,
                            command,
                            dispatch,
                            "TRANSPORT_UNCERTAIN"
                        )

                    continue

                if command.executed_status == "PENDING":
                    timed_out = self.deadline_now(command) >= command.ack_deadline_at
                    if (
                        not timed_out
                        and online
                        and dispatch.dispatch_connection_id == connection.wire_id
                    ):
                        continue

                    self.stop_dispatch(
                        session,
                        command,
                        dispatch,
                        "ACK_TIMEOUT" if timed_out else "TRANSPORT_UNCERTAIN",
                    )
                    if timed_out:
                        command.unknown_since = command.ack_deadline_at

                query = session.get(CommandReconciliation, command.cmd_id)
                if query is None:
                    query = CommandReconciliation(cmd_id=command.cmd_id)
                    session.add(query)

                if query.query_id is not None:
                    if now < query.query_deadline_at:
                        continue

                    query.query_id = None
                    query.last_outcome = "TIMEOUT"

                if (
                    not online
                    or (
                        query.next_query_not_before
                        and now < query.next_query_not_before
                    )
                    or self.clock.monotonic_ns()
                    < self.query_floors.get(command.cmd_id, 0)
                    or len(outgoing) >= 8
                ):
                    continue

                query.query_id = str(uuid4())
                query.query_started_at = now
                query.query_deadline_at = now + timedelta(seconds=15)
                query.next_query_not_before = query.query_deadline_at
                query.query_process_id = self.process_id
                query.query_connection_id = connection.wire_id
                self.query_floors[command.cmd_id] = (
                    self.clock.monotonic_ns() + 15_000_000_000
                )
                outgoing.append(
                    {
                        "type": "command.query",
                        "schema_version": 2,
                        "gateway_id": command.gateway_id,
                        "query_id": query.query_id,
                        "cmd_id": command.cmd_id,
                        "device_id": command.device_id,
                        "device_sequence": command.device_sequence,
                    }
                )

            # RAM scheduling floors are only needed for unresolved commands (catalog-bounded).
            active = {row.cmd_id for row in rows if row.executed_status == "UNKNOWN"}
            self.query_floors = {
                key: value for key, value in self.query_floors.items() if key in active
            }

            return outgoing

        with self.gateway.state.authority:
            frames = self.transaction(operation)
            if (
                connection is not None
                and connection.ready
                and connection.version in {2, 3}
                and self.gateway.state.is_online(connection.context)
            ):
                frames.extend(self.control_updates(connection))

            return frames


    def query_started(self, connection: Connection, frame: dict[str, Any]) -> bool:
        """Refresh reservation immediately before the singleton writer initiates send."""

        def operation(session: Session) -> bool:
            """Persist a lookup attempt only if its connection and command remain eligible."""
            command = session.get(Command, frame["cmd_id"])
            query = session.get(CommandReconciliation, frame["cmd_id"])
            if (
                command is None
                or command.executed_status != "UNKNOWN"
                or query is None
                or query.query_id != frame["query_id"]
                or query.query_connection_id != connection.wire_id
            ):
                return without_mutation(False)

            now = self.effective_now()
            query.query_started_at = now
            query.query_deadline_at = query.next_query_not_before = now + timedelta(
                seconds=15
            )
            self.query_floors[command.cmd_id] = (
                self.clock.monotonic_ns() + 15_000_000_000
            )

            return True

        with self.gateway.state.business(connection.context):
            return self.transaction(operation)


    def query_result(self, connection: Connection, value: dict[str, Any]) -> None:
        """Process a lookup result without treating NOT_SEEN as proof of non-execution."""
        def operation(session: Session) -> None:
            """Update reconciliation state only for the matching outstanding lookup."""
            command = session.get(Command, value["cmd_id"])
            query = session.get(CommandReconciliation, value["cmd_id"])
            if (
                command is None
                or query is None
                or query.query_id != value["query_id"]
                or query.query_connection_id != connection.wire_id
                or command.device_id != value["device_id"]
                or command.device_sequence != value["device_sequence"]
            ):
                return without_mutation(None)

            query.last_outcome = value["lookup_status"]
            query.query_id = None

        self.transaction(operation)
