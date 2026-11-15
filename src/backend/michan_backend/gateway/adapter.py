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
        self.scheduler = None
        self.loop = None
        self.connection = None
        self.retiring = None
        self.stopping = False
        self.flushing = False
        self.next_flush = 0
        self.timer = None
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
            connection = self.connection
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
            result = self.dashboard.ingest_prepared(attempt)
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
