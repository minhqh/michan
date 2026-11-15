"""Single-Gateway WebSocket endpoint; no SQL runs on the event loop."""
import asyncio
import logging
from collections import deque
from collections.abc import Callable
from datetime import datetime, timedelta
from threading import Event
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from fastapi import APIRouter, WebSocket
from sqlalchemy.exc import DBAPIError
from starlette.responses import JSONResponse
from starlette.websockets import WebSocketDisconnect

from michan_backend.common.db import DataIntegrityError, StorageUnavailable
from michan_backend.common.errors import Problem
from michan_backend.dashboard.canonical import timestamp
from michan_backend.dashboard.ingestion import prepare_ingestion
from michan_backend.dashboard.schemas import IngestionResult
from michan_backend.system_settings.gateway_port import (
    GatewayConnectionContext,
    ReceiptResult,
)

from . import protocol
from .scheduler import SettingsSchedule

if TYPE_CHECKING:
    from .adapter import GatewayAdapter

router = APIRouter()


def service_error(error: Exception) -> str:
    """Map worker exceptions to safe public codes without exposing exception text."""
    if isinstance(error, Problem):
        return error.code

    if isinstance(error, DataIntegrityError):
        return "DATA_INTEGRITY_ERROR"

    if isinstance(error, (DBAPIError, StorageUnavailable)):
        return "STORAGE_UNAVAILABLE"

    return "INTERNAL_ERROR"


class Handshakes:
    """Process-local global/per-peer budgets and a single candidate handshake slot."""
    def __init__(self) -> None:
        """Create empty handshake windows with no candidate holding the admission slot."""
        self.global_window = deque()
        self.peers = {}
        self.candidate = False

    def admit(self, peer: str, now: float) -> bool:
        """Prune rolling windows and reserve a candidate only within both handshake limits."""
        while self.global_window and self.global_window[0] <= now - 60:
            self.global_window.popleft()

        for key, window in list(self.peers.items()):
            while window and window[0] <= now - 60:
                window.popleft()

            if not window:
                del self.peers[key]

        window = self.peers.get(peer, deque())
        if self.candidate or len(self.global_window) >= 60 or len(window) >= 20:
            return False

        self.global_window.append(now)
        window.append(now)
        self.peers[peer] = window
        self.candidate = True

        return True


async def deny(socket: WebSocket, status: int, code: str) -> None:
    """Send a redacted HTTP handshake rejection or close when denial is unsupported."""
    headers = {"Cache-Control": "no-store"}
    if status == 401:
        headers["WWW-Authenticate"] = "Bearer"

    if status in {429, 503}:
        headers["Retry-After"] = "10"

    response = JSONResponse(
        {"schema_version": 1, "error": {"code": code}},
        status_code=status,
        headers=headers
    )
    if "websocket.http.response" in socket.scope.get("extensions", {}):
        await socket.send_denial_response(response)
    else:
        logging.getLogger(__name__).warning("Gateway denial extension unavailable code=%s", code)
        await socket.close(code=1008)


class Connection:
    """One authenticated transport session with bounded inbound and outbound ownership."""
    def __init__(self, socket: WebSocket, adapter: GatewayAdapter, version: int = 1) -> None:
        """Allocate bounded queue ownership and lifecycle signals for one transport session."""
        self.socket, self.adapter = socket, adapter
        self.version = version
        self.wire_id = str(uuid4())
        self.command_syncs = {}
        self.alerts = {}
        self.sync_pending = deque()
        self.dispatches = deque()
        self.queries = deque()
        self.context = None
        self.alive = Event()
        self.alive.set()
        self.ready = False
        self.closing = None
        self.controls = deque()
        self.results = deque()
        self.wake = asyncio.Event()
        self.finished = asyncio.Event()
        self.settings_dirty = False
        self.reader_task = self.writer_task = None
        self.settings_schedule = SettingsSchedule()
        self.next_settings_poll = adapter.state.now() + 5
        self.result_run = 0
        self.settings_task = None
        self.settings_pending = None

    async def load_settings(self) -> None:
        """Refresh desired settings off-loop without overwriting a newer dirty hint."""
        self.settings_dirty = False
        try:
            value = await self.adapter.scheduler.read_job(
                "settings",
                self.adapter.latest_settings
            )
            if self.alive.is_set() and not self.settings_dirty:
                self.settings_pending = value
        except (Problem, DataIntegrityError, StorageUnavailable, DBAPIError, RuntimeError):
            self.next_settings_poll = self.adapter.state.now() + 5
        finally:
            self.settings_task = None
            self.wake.set()

    def request_close(self, code: int, reason: str, *, error: bool = False) -> None:
        """Revoke authority once and wake the writer to close this connection."""
        if self.closing is None:
            self.closing = code, reason, error
            self.alive.clear()
            if self.context is not None:
                self.adapter.state.revoke(self.context)

            self.wake.set()

    def control(self, value: dict[str, Any]) -> None:
        """Queue a control frame or close when its bounded queue is exhausted."""
        if len(self.controls) >= 8:
            self.request_close(1013, "BACKPRESSURE")
            return

        self.controls.append(value)
        self.wake.set()

    def complete(self, result: dict[str, Any] | None) -> None:
        """Retain result credit until send, or release immediately for a dead connection."""
        if not self.alive.is_set() or not self.adapter.state.is_online(self.context):
            self.adapter.scheduler.mailbox.release()
            return

        self.results.append(result)
        self.wake.set()

    async def send(self, value: dict[str, Any]) -> None:
        """Write a frame through the shared writer using this connection's negotiated version."""
        await self.adapter.writer.send(
            self.socket,
            protocol.encode(dict(value, schema_version=self.version))
        )

    def can_initiate(self, payload: dict[str, Any]) -> bool:
        """Recheck current authority, deadline, control sync and LED safety before send."""
        if (
            not self.alive.is_set() or self.adapter.connection is not self
            or not self.adapter.state.is_online(self.context)
            or self.adapter.commands.command_now(payload["cmd_id"], payload["device_id"])
                >= timestamp(payload["accepted_at"]) + timedelta(seconds=5)
            or not self.adapter.commands.clock_trusted
        ):
            return False

        sync = self.command_syncs.get(payload["device_id"])
        if not sync or not sync.get("applied") or sync.get("clock_status") != "TRUSTED":
            return False

        if payload["intent"] in {"TURN_ON_LIGHT", "TURN_OFF_LIGHT"}:
            alert = self.alerts.get(payload["device_id"])
            if (not alert or alert["state"] != "INACTIVE"
                or alert["sync_id"] != sync["frame"]["sync_id"]
                or self.adapter.clock.utcnow() >= alert["valid_until"]
                or self.adapter.clock.monotonic_ns() >= alert["expires_ticks"]):
                return False

        return True

    async def dispatch(self, cmd_id: str, release: Callable[[], None]) -> None:
        """Persist the dispatch marker, initiate send and
        always settle transport/capacity ownership."""
        sent = False
        try:
            sent = await self.adapter.writer.send_command(self.socket,
                lambda: self.adapter.command_job(
                    lambda: self.adapter.commands.start_dispatch(self, cmd_id)
                ),
                self.can_initiate)
        finally:
            try:
                await self.adapter.command_job(
                    lambda: self.adapter.commands.transport_result(cmd_id, sent)
                )
            finally:
                release()

    async def reader(self) -> None:
        """Validate inbound frames and reserve bounded work before preparing domain callbacks."""
        try:
            while self.alive.is_set():
                message = await self.socket.receive()
                if message["type"] == "websocket.disconnect":
                    self.request_close(1000, "DISCONNECTED")
                    return

                if message.get("bytes") is not None:
                    self.request_close(1003, "BINARY_UNSUPPORTED")
                    return

                if not self.ready:
                    raise protocol.ProtocolError("PROTOCOL_STATE")

                if not self.adapter.state.is_online(self.context):
                    self.request_close(4001, "SESSION_SUPERSEDED", error=True)
                    return

                received_at = self.adapter.clock.utcnow()
                value = protocol.parse(message["text"])
                if value.get("type") == "telemetry.event":
                    if not self.adapter.state.admit_rate("telemetry"):
                        self.control(protocol.telemetry_result(
                            value,
                            {"disposition": "RATE_LIMITED"},
                            self.adapter.settings.gateway_id
                        ))
                        continue
                elif not self.adapter.state.admit_rate("control"):
                    self.request_close(1013, "BACKPRESSURE", error=True)
                    return

                protocol.validate_direction(value, self.adapter.settings.gateway_id, self.version)
                kind = value["type"]
                if kind == "alarm.applied":
                    def completed(result: dict[str, Any] | None | Exception) -> None:
                        """Convert a worker failure to a safe frame and hand the result to the writer."""
                        self.complete(
                            protocol.error(service_error(result))
                            if isinstance(result, Exception) else None
                        )

                    if not self.adapter.scheduler.submit(
                        "evidence",
                        lambda value=value:self.adapter.alert_service.receipt(self.context, value),
                        completed
                    ):
                        self.request_close(1013, "BACKPRESSURE")
                        return

                    continue

                if kind in {
                    "control.applied",
                    "led.alert.state",
                    "command.evidence",
                    "command.query_result"
                }:
                    def completed(result: dict[str, Any] | None | Exception) -> None:
                        """Convert a worker failure to a safe frame and hand the result to the writer."""
                        self.complete(
                            protocol.error(service_error(result))
                            if isinstance(result, Exception) else result
                        )

                    if not self.adapter.submit_command_evidence(
                        self.context,
                        (self, value, received_at),
                        completed
                    ):
                        self.request_close(1013, "BACKPRESSURE", error=True)
                        return

                    continue

                if kind == "heartbeat.response":
                    valid = (set(value) == {
                        "type", "schema_version", "gateway_id", "heartbeat_id"
                    } and self.adapter.state.heartbeat(self.context, value.get("heartbeat_id")))
                    if not valid:
                        self.control(protocol.error("HEARTBEAT_INVALID"))

                    continue

                if kind == "telemetry.event":
                    payload = dict(value)
                    del payload["type"]
                    payload["schema_version"] = 1
                    def prepare(
                        payload: dict[str, Any] = payload,
                        received_at: datetime = received_at
                    ) -> Callable[[], IngestionResult]:
                        """Capture ingestion identity/time only after its work/result credit is reserved."""
                        attempt = prepare_ingestion(payload, received_at)
                        return lambda: self.adapter.ingest(self.context, attempt)

                    queue_kind = "telemetry"
                else:
                    operation = lambda value=value: self.adapter.receipt(
                        self.context, dict(value, schema_version=1)
                    )
                    prepare = lambda operation=operation: operation
                    queue_kind = "receipt"

                def completion(
                    result: IngestionResult | ReceiptResult | Exception,
                    queue_kind: str = queue_kind,
                    value: dict[str, Any] = value
                ) -> None:
                    """Map receipt/telemetry outcomes to
                    the corresponding bounded outbound response."""
                    if isinstance(result, Exception):
                        result = protocol.error(service_error(result))
                    elif queue_kind == "receipt":
                        result = protocol.error(
                            "SETTINGS_STALE"
                            if result == "stale" else "SETTINGS_INVALID"
                        ) if result in {"stale", "invalid"} else None
                    else:
                        result = protocol.telemetry_result(
                            value,
                            result,
                            self.adapter.settings.gateway_id
                        )

                    self.complete(result)

                if not self.adapter.scheduler.submit_prepared(
                    queue_kind, prepare, completion
                ):
                    self.request_close(1013, "BACKPRESSURE", error=True)
                    return
        except protocol.ProtocolError as error:
            self.request_close(error.close, error.code, error=True)
        except (WebSocketDisconnect, OSError, RuntimeError):
            self.request_close(1001, "DISCONNECTED")

    async def writer(self) -> None:
        """Serialize control, result, settings, dispatch and reconciliation frames fairly."""
        try:
            while True:
                self.wake.clear()
                if self.closing:
                    code, reason, send_error = self.closing
                    if send_error:
                        await self.send(protocol.error(reason))

                    await self.adapter.writer.close(self.socket, code, reason)

                    return

                if self.controls:
                    value = self.controls.popleft()
                    await self.send(value)
                    if value["type"] == "connection.ready":
                        self.ready = True

                    continue

                if self.dispatches:
                    await self.dispatch(*self.dispatches.popleft())
                    continue

                if self.ready and self.settings_dirty and self.settings_task is None:
                    self.settings_pending = None
                    self.settings_task = asyncio.create_task(self.load_settings())

                if self.settings_pending is not None and (
                    not self.results or self.result_run >= 10
                ):
                    snapshot, acknowledged = self.settings_pending
                    self.settings_pending = None
                    if self.closing or not self.adapter.state.is_online(self.context):
                        continue

                    now = self.adapter.state.now()
                    if self.settings_schedule.should_send(
                        snapshot.config_version,
                        acknowledged,
                        now
                    ):
                        self.settings_schedule.started(snapshot.config_version, now)
                        # A slow initial read must not leave polling anchored
                        # before last_start + 5 and skip a whole retry period.
                        self.next_settings_poll = now + 5
                        import json
                        await self.send(json.loads(snapshot.model_dump_json()))

                    self.result_run = 0
                    continue

                if self.sync_pending and (not self.results or self.result_run >= 10):
                    await self.send(self.sync_pending.popleft())
                    self.result_run = 0
                    continue

                if self.results:
                    value = self.results.popleft()
                    try:
                        if value is not None:
                            await self.send(value)
                    finally:
                        self.adapter.scheduler.mailbox.release()

                    self.result_run += 1
                    continue

                if self.queries:
                    frame = self.queries.popleft()
                    async def prepare_query(frame: dict[str, Any] = frame) -> dict[str, Any] | None:
                        """Persist query initiation and return a frame only while lookup remains valid."""
                        valid = await self.adapter.command_job(
                            lambda: self.adapter.commands.query_started(self, frame))
                        return dict(frame, schema_version=self.version) if valid else None

                    await self.adapter.writer.send_command(
                        self.socket,
                        prepare_query,
                        lambda _: (
                            self.alive.is_set()
                            and self.adapter.connection is self
                            and self.adapter.state.is_online(self.context)
                        )
                    )
                    continue

                await self.wake.wait()
        except TimeoutError:
            self.request_close(1013, "BACKPRESSURE")
            try:
                await self.adapter.writer.close(self.socket, 1013, "BACKPRESSURE")
            except (TimeoutError, OSError, RuntimeError, WebSocketDisconnect):
                pass
        except (OSError, RuntimeError, WebSocketDisconnect, protocol.ProtocolError):
            self.request_close(1001, "DISCONNECTED")
        finally:
            self.alive.clear()
            if self.context is not None:
                self.adapter.state.revoke(self.context)

            while self.results:
                self.results.popleft()
                self.adapter.scheduler.mailbox.release()

            while self.dispatches:
                cmd_id, release = self.dispatches.popleft()
                try:
                    await self.adapter.command_job(
                        lambda cmd_id=cmd_id: self.adapter.commands.transport_result(
                            cmd_id, False
                        )
                    )
                finally:
                    release()

            self.finished.set()

    async def run(self) -> None:
        """Install capability ownership, run the transport pair and
        release queued credits on exit."""
        self.reader_task = asyncio.create_task(self.reader())
        self.writer_task = asyncio.create_task(self.writer())
        previous = self.adapter.connection
        try:
            def installed(context: GatewayConnectionContext) -> None:
                """Attach the newly prepared connection capability before
                ready-state persistence."""
                self.context = context

            try:
                context, _snapshot = await self.adapter.scheduler.ready(
                    lambda: self.adapter.replace(
                        alive=self.alive.is_set,
                        installed=installed
                    )
                )
            except Exception as error:  # noqa: BLE001 - Sanitize worker failures at the wire boundary.
                self.request_close(1011, service_error(error), error=True)
            else:
                self.adapter.connection = self
                ready = {
                    "type": "connection.ready",
                    "schema_version": self.version,
                    "gateway_id": context.gateway_id,
                    "server_time": self.adapter.clock.utcnow()
                }
                if self.version in {2, 3}:
                    ready.update(
                        connection_id=self.wire_id,
                        capabilities=protocol.CAPABILITIES
                    )

                self.control(ready)
                if self.version in {2, 3}:
                    self.sync_pending.extend(
                        await self.adapter.command_job(
                            lambda: self.adapter.commands.control_sync(self)
                        )
                    )
                    self.wake.set()

                self.settings_dirty = True

            if previous is not None and self.context is not None:
                self.adapter.retiring = previous
                previous.request_close(4001, "SESSION_SUPERSEDED", error=True)
                await previous.finished.wait()
                self.adapter.retiring = None

            self.adapter.handshakes.candidate = False
            await self.finished.wait()
        finally:
            self.adapter.handshakes.candidate = False
            self.request_close(1001, "DISCONNECTED")
            self.reader_task.cancel()
            await asyncio.gather(self.reader_task, return_exceptions=True)
            await self.writer_task
            if self.settings_task is not None:
                self.settings_task.cancel()
                await asyncio.gather(self.settings_task, return_exceptions=True)

            if self.adapter.connection is self:
                self.adapter.connection = None


@router.websocket("/ws/v1/gateway")
async def gateway(socket: WebSocket) -> None:
    """Authenticate and negotiate the sole Gateway WebSocket session."""
    adapter = socket.app.state.gateway
    if not hasattr(adapter, "handshakes"):
        adapter.handshakes = Handshakes()

    deadline = adapter.state.now() + 5
    peer = socket.client.host if socket.client else "unknown"
    if (
        adapter.stopping
        or adapter.retiring is not None
        or not adapter.handshakes.admit(peer, adapter.state.now())
    ):
        await deny(socket, 429, "HANDSHAKE_LIMITED")
        return

    auth = None
    accepted = False
    try:
        if (
            socket.scope.get("query_string")
            or len(socket.headers.getlist("authorization")) != 1
            or not adapter.valid_key(socket.headers.get("authorization"))
        ):
            await deny(socket, 401, "GATEWAY_AUTH_FAILED")
            return

        offered = socket.scope.get("subprotocols", [])
        selected = next(
            (v for v in (
                protocol.SUBPROTOCOL_V3,
                protocol.SUBPROTOCOL_V2,
                protocol.SUBPROTOCOL
            ) if v in offered),
            None
        )
        if selected not in offered:
            await deny(socket, 426, "UNSUPPORTED_PROTOCOL")
            return

        origin = socket.headers.get("origin")
        if origin is not None and origin not in adapter.settings.cors_origins:
            await deny(socket, 403, "ORIGIN_FORBIDDEN")
            return

        auth = asyncio.create_task(adapter.scheduler.read_job("auth", adapter.authenticate))
        try:
            await asyncio.wait_for(asyncio.shield(auth), max(0, deadline - adapter.state.now()))
            if adapter.state.now() >= deadline:
                raise TimeoutError()
        except TimeoutError:
            await deny(socket, 408, "AUTH_TIMEOUT")
            return
        except Exception as error:  # noqa: BLE001 - Never disclose SQL/credential details in a denial.
            code = service_error(error)
            await deny(socket, 503, code if code != "INTERNAL_ERROR" else "STORAGE_UNAVAILABLE")

            return

        await socket.accept(subprotocol=selected)
        accepted = True
        await Connection(
            socket,
            adapter,
            3 if selected == protocol.SUBPROTOCOL_V3 else
            2 if selected == protocol.SUBPROTOCOL_V2 else 1
        ).run()

    finally:
        # Timed-out authentication still occupies its one candidate/read slot.
        if auth is not None and not auth.done():
            try:
                await asyncio.shield(auth)
            except Exception:  # noqa: BLE001 - Drain the timed-out read; denial already sent.
                logging.getLogger(__name__).debug("Timed-out Gateway authentication drained")

        if not accepted:
            adapter.handshakes.candidate = False
