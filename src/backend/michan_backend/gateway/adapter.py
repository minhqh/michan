"""Production port adapter. Domain callbacks execute under transaction authority."""
import asyncio
import base64
import hmac
import re
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from michan_backend.common.clock import Clock
from michan_backend.common.config import Settings
from michan_backend.common.db import DataIntegrityError, StorageUnavailable
from michan_backend.common.errors import Problem
from michan_backend.dashboard import repository
from michan_backend.dashboard.canonical import identifier
from michan_backend.dashboard.ingestion import IngestionAttempt
from michan_backend.dashboard.ports import ConnectionSnapshot
from michan_backend.dashboard.schemas import IngestionResult
from michan_backend.system_settings import repository as settings_repository
from michan_backend.system_settings.gateway_port import (
    GatewayConnectionContext,
    GatewaySnapshot,
    ReceiptResult,
)

from .scheduler import JobScheduler, SocketWriter
from .session import GatewayState

if TYPE_CHECKING:
    from michan_backend.dashboard.service import DashboardService
    from michan_backend.system_settings.service import SettingsService

    from .router import Connection


class GatewayAdapter:
    """Bridge authenticated transport, domain transactions and loop-owned scheduling."""
    def __init__(self, settings: Settings, clock: Clock) -> None:
        """Initialize unbound transport state and validate configured credential encoding."""
        self.settings, self.clock = settings, clock
        self.state = GatewayState(settings.gateway_id, clock)
        self.service = self.dashboard = None
        self.commands = None
        self.automation = None
        self.alert_service = None
        self.next_flow_tick = 0
        self.last_public_state = None
        self.last_led_states = {}
        self.scheduler = None
        self.loop = None
        self.connection = None
        self.retiring = None
        self.stopping = False
        self.flushing = False
        self.next_flush = 0
        self.timer = None
        self.command_ticking = False
        self.credential = None
        if settings.gateway_credential:
            value = settings.gateway_credential.get_secret_value()
            try:
                identifier(settings.gateway_id, 64)
                if re.fullmatch(r"[A-Za-z0-9_-]{43,}", value):
                    decoded = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
                    if len(decoded) >= 32 and base64.urlsafe_b64encode(decoded).decode().rstrip("=") == value:
                        self.credential = value.encode("ascii")
            except (ValueError, UnicodeError):
                pass

    def valid_key(self, authorization: str | None) -> bool:
        """Compare an incoming bearer credential with the configured key in constant time."""
        if self.credential is None or not authorization or not authorization.startswith("Bearer "):
            return False

        try:
            return hmac.compare_digest(self.credential, authorization[7:].encode("ascii"))
        except UnicodeError:
            return False

    def authenticate(self) -> None:
        """Check provisioned storage readiness off-loop before accepting the Gateway."""
        with self.dashboard.sessions() as session:
            repository.readiness(session, self.settings.gateway_id)

    def latest_settings(self) -> tuple[GatewaySnapshot, int | None]:
        """Read the desired snapshot and acknowledged version in one database session."""
        with self.dashboard.sessions() as session:
            row = settings_repository.read_snapshot(session, self.settings.gateway_id)
            return settings_repository.gateway_snapshot(row), row["acknowledged_gateway_version"]

    def bind(self, service: SettingsService, dashboard: DashboardService) -> None:
        """Attach settings and dashboard services after application composition."""
        self.service, self.dashboard = service, dashboard

    async def start(self) -> None:
        """Create loop-owned workers, the singleton socket writer and the timer task."""
        self.loop = asyncio.get_running_loop()
        self.scheduler = JobScheduler()
        self.writer = SocketWriter()
        self.scheduler.start()
        self.timer = asyncio.create_task(self._tick())

    def current_connection(self, context: GatewayConnectionContext) -> AbstractContextManager[None]:
        """Expose the capability gate required by settings callbacks."""
        return self.state.current_connection(context)

    def snapshot(self, gateway_id: str) -> ConnectionSnapshot:
        """Return trusted current-epoch Gateway liveness evidence."""
        return self.state.snapshot(gateway_id)

    def observation_high_water(self, gateway_id: str) -> datetime | None:
        """Expose pending trusted timestamps before asynchronous persistence catches up."""
        return self.state.observation_high_water(gateway_id)

    def flush(self) -> None:
        """Persist the captured liveness watermark without discarding newer observations."""
        with self.state.authority:
            with self.state.mutex:
                pending = self.state.pending

            if pending:
                seq, timestamp = pending
                self.dashboard.persist_last_seen(self.settings.gateway_id, timestamp)
                self.state.flushed(seq)

    async def _tick(self) -> None:
        """Drive heartbeat, settings polls, command maintenance and bounded observation flushes."""
        while not self.stopping:
            status = self.state.snapshot(self.settings.gateway_id)[0]
            if status != self.last_public_state:
                self.last_public_state = status
                publisher = getattr(self, "publisher", None)
                if publisher:
                    publisher.publish("gateway.connection_changed", self.settings.gateway_id)
                    publisher.publish("device.updated", self.settings.gateway_id)

            connection = self.connection
            if self.commands is not None and not self.command_ticking:
                def command_completed(result: list[dict[str, Any]] | Exception, connection: Connection | None = connection) -> None:
                    """Release maintenance credit and enqueue frames only for the originating connection."""
                    self.scheduler.mailbox.release()
                    self.command_ticking = False
                    if not isinstance(result, Exception) and connection is not None and self.connection is connection and connection.alive.is_set():
                        for frame in result:
                            if frame["type"] in {"control.sync", "alarm.desired"}:
                                connection.sync_pending = type(connection.sync_pending)(
                                    old for old in connection.sync_pending if (old["type"], old.get("device_id")) != (frame["type"], frame.get("device_id")))
                                connection.sync_pending.append(frame)
                                continue

                            # One outstanding per command and a fixed outbound bound.
                            if len(connection.queries) < 8:
                                connection.queries.append(frame)

                        connection.wake.set()

                self.command_ticking = self.scheduler.submit("evidence", lambda connection=connection: self.tick_commands(connection), command_completed)

            if connection is not None and connection.ready:
                if not self.state.is_online(connection.context):
                    superseded = self.state.context is not connection.context
                    connection.request_close(
                        4001 if superseded else 4000,
                        "SESSION_SUPERSEDED" if superseded else "HEARTBEAT_TIMEOUT",
                        error=True
                    )
                else:
                    challenge = self.state.heartbeat_due(connection.context)
                    if challenge:
                        connection.control({
                            "type": "heartbeat.request",
                            "schema_version": 1,
                            "gateway_id": self.settings.gateway_id,
                            "heartbeat_id": challenge
                        })

                    if self.state.now() >= connection.next_settings_poll:
                        connection.next_settings_poll = self.state.now() + 5
                        connection.settings_dirty = True
                        connection.wake.set()

            if not self.flushing and self.state.pending is not None and self.state.now() >= self.next_flush:
                def completed(result: None | Exception) -> None:
                    """Release flush credit and back off after a persistence failure."""
                    self.scheduler.mailbox.release()
                    self.flushing = False
                    self.next_flush = self.state.now() + (5 if isinstance(result, Exception) else 0)

                self.flushing = self.scheduler.submit("receipt", self.flush, completed)

            await asyncio.sleep(0.1)

    def tick_commands(self, connection: Connection | None) -> list[dict[str, Any]]:
        """Maintain commands, expire suggestions and project alarms in the data worker."""
        frames = self.commands.tick(connection)
        if self.automation is not None and self.state.now() >= self.next_flow_tick:
            from sqlalchemy import select

            from michan_backend.dashboard.models import DashboardDevice
            with self.commands.sessions() as session:
                for device in session.scalars(select(DashboardDevice).where(DashboardDevice.type=="LED")):
                    state=self.commands.led_projection(session, device.device_id)["state"]
                    if self.last_led_states.get(device.device_id)!=state:
                        self.last_led_states[device.device_id]=state
                        if getattr(self, "publisher", None):
                            self.publisher.publish("device.updated", device.device_id)

            def operation(session: Session) -> None:
                """Apply suggestion expiry and trusted liveness alerts in one guarded mutation."""
                self.automation.expire(session)
                self.alert_service.tick(session, self.state.snapshot(self.settings.gateway_id)[0])

            self.commands.transaction(operation)
            self.next_flow_tick = self.state.now() + 1

        if connection is not None and connection.version == 3 and self.state.now() >= getattr(connection, "next_alarm_sync", 0):
            frame=self.alert_service.frame(connection) if self.alert_service else None
            if frame:
                frames.append(frame)

            connection.next_alarm_sync=self.state.now()+1

        return frames

    def notify_settings_available(self, gateway_id: str) -> None:
        """Schedule a best-effort settings hint from the post-commit worker thread."""
        if gateway_id != self.settings.gateway_id or self.loop is None or self.stopping:
            return

        self.loop.call_soon_threadsafe(self._dirty)

    def _dirty(self) -> None:
        """Mark the active connection's desired settings for a fresh read."""
        if self.connection is not None:
            self.connection.settings_dirty = True
            self.connection.wake.set()

    def replace(self, *, alive: Callable[[], bool] = lambda: True, installed: Callable[[GatewayConnectionContext], None] = lambda c: None) -> tuple[GatewayConnectionContext, GatewaySnapshot]:
        """Install a connection through the settings service's guarded ready callback."""
        def ready(context: GatewayConnectionContext) -> GatewaySnapshot:
            """Bind the capability before resetting settings acknowledgement state."""
            installed(context)
            return self.service.gateway_connection_ready(context)

        return self.state.replace(ready, alive=alive)

    def ingest(self, context: GatewayConnectionContext, attempt: IngestionAttempt) -> IngestionResult:
        """Apply a prepared telemetry attempt while holding live-connection authority."""
        with self.state.business(context):
            result = self.automation.ingest(attempt) if self.automation is not None else self.dashboard.ingest_prepared(attempt)
            if result["disposition"] in {"ACCEPTED", "DUPLICATE", "EVENT_ID_CONFLICT"}:
                self.state.observe(context)

            return result

    def receipt(self, context: GatewayConnectionContext, payload: dict[str, Any]) -> ReceiptResult:
        """Validate a settings receipt and refresh liveness for recognized outcomes."""
        with self.state.business(context):
            result = self.service.record_gateway_receipt(context, payload)
            if result in {"accepted", "duplicate", "stale"}:
                self.state.observe(context)

            return result

    def submit_command_evidence(self, context: GatewayConnectionContext, attempt: tuple[Connection, dict[str, Any], datetime], completion: Callable[[dict[str, Any] | None | Exception], None]) -> bool:
        """Internal seam, inactive until the evidence consumer is bound.

        Queue admission reserves the existing result budget. Authority is checked
        again by the data worker, before the consumer can enter its transaction.
        Completion owns release after its writer sends or discards the result.
        """
        if self.commands is None or self.scheduler is None or self.stopping:
            return False

        consumer = self.commands

        def operation() -> dict[str, Any] | None:
            """Recheck connection authority before entering the evidence transaction."""
            with self.state.business(context):
                return consumer.accept_evidence(context, attempt)

        return self.scheduler.submit("evidence", operation, completion)

    async def command_job[T](self, operation: Callable[[], T]) -> T:
        """A bounded data-worker operation, with no socket operation under SQL."""
        future = asyncio.get_running_loop().create_future()
        def completed(result: T | Exception) -> None:
            """Release queue credit and transfer the operation result or exception to its waiter."""
            self.scheduler.mailbox.release()
            if not future.done():
                if isinstance(result, Exception):
                    future.set_exception(result)
                else:
                    future.set_result(result)

        if not self.scheduler.submit("evidence", operation, completed):
            raise Problem("COMMAND_CAPACITY_UNAVAILABLE")

        return await asyncio.shield(future)

    def enqueue_command(self, connection: Connection, cmd_id: str, release: Callable[[], None]) -> None:
        """Transfer a committed command to its originating connection's loop-owned queue."""
        def enqueue() -> None:
            """Queue dispatch for a live owner or schedule durable transport-failure handling."""
            if connection.alive.is_set() and self.connection is connection:
                connection.dispatches.append((cmd_id, release))
                connection.wake.set()
            else:
                def completed(result: None | Exception) -> None:
                    """Release both scheduler credit and the command's reserved admission capacity."""
                    self.scheduler.mailbox.release()
                    release()

                if not self.scheduler.submit("evidence", lambda: self.commands.transport_result(cmd_id, False), completed):
                    release()

        self.loop.call_soon_threadsafe(enqueue)

    async def close(self) -> None:
        """Stop timers, close connections, drain SQL workers and flush final liveness evidence."""
        self.stopping = True
        if self.timer is not None:
            await self.timer

        for connection in (self.connection, self.retiring):
            if connection is not None:
                connection.request_close(1001, "SERVER_SHUTDOWN")

        for connection in (self.connection, self.retiring):
            if connection is not None:
                await connection.finished.wait()

        if self.scheduler is not None:
            await self.scheduler.close()

        # Drain accepted high-water after all admitted data operations.
        if self.state.pending is not None:
            from .scheduler import Worker
            worker = Worker("gateway-final-observation")
            try:
                await worker.run(self.flush)
            except (DataIntegrityError, StorageUnavailable, DBAPIError, Problem):
                pass
            finally:
                await worker.close()
