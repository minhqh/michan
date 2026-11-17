"""``michan.gateway.v3`` WebSocket client.

Key properties:

* offers only the v3 subprotocol and verifies the server selected it;
* waits for ``connection.ready`` as the very first application frame;
* a single writer coroutine drains a priority control queue and a telemetry
  queue (heartbeat responses jump to the front);
* independent sliding-window rate limits (20 ctrl/s, 10 telemetry/s);
* heartbeat watchdog closes the socket with code 4000 after 60 s;
* reconnect backoff ``U(0, min(30, 2^n))`` and hard stop on 4001 / denied
  handshakes.
"""

import asyncio
import json
import random
import time
from collections import deque

import websockets

try:
    from . import models
except ImportError:  # pragma: no cover
    import models


_CONTROL_PRIORITY = {
    "heartbeat.response": 0,
    "settings.applied": 1,
    "control.applied": 2,
    "alarm.applied": 3,
    "led.alert.state": 4,
    "command.evidence": 5,
    "command.query_result": 6,
}
_DEFAULT_CONTROL_PRIORITY = 7


class WsClient:
    def __init__(
        self,
        config,
        on_frame,
        on_ready=None,
        on_disconnect=None,
        on_error=None,
        on_online=None,
    ):
        self.config = config
        self.on_frame = on_frame
        self.on_ready = on_ready
        self.on_disconnect = on_disconnect
        self.on_error = on_error
        self.on_online = on_online

        self._stop = asyncio.Event()
        self._wake = asyncio.Event()
        self._control_queue = asyncio.PriorityQueue()
        self._telemetry_queue = asyncio.Queue()
        self._control_counter = 0
        self._ws = None
        self._connection_id = None
        self._connected = False
        self._writer_task = None
        self._watchdog_task = None
        self._control_times = deque()
        self._telemetry_times = deque()
        self._last_heartbeat_ok = 0.0
        self._online_since = None
        self._online_notified = False
        self._backoff_step = 0
        self._fatal = False
        self.last_close_code = None
        self.frames_sent = 0

    # ------------------------------------------------------------------
    # Public state / queues
    # ------------------------------------------------------------------
    @property
    def connected(self):
        return self._connected

    @property
    def connection_id(self):
        return self._connection_id

    @property
    def stopped(self):
        return self._stop.is_set()

    def _put_control(self, frame, priority=None):
        if priority is None:
            priority = _CONTROL_PRIORITY.get(
                frame.get("type"), _DEFAULT_CONTROL_PRIORITY
            )
        self._control_counter += 1
        self._control_queue.put_nowait((priority, self._control_counter, frame))
        self._wake.set()

    async def send_control(self, frame, priority=None):
        self._put_control(frame, priority)

    def send_control_nowait(self, frame, priority=None):
        self._put_control(frame, priority)

    async def send_telemetry(self, frame):
        await self._telemetry_queue.put(frame)
        self._wake.set()

    def clear_telemetry_queue(self):
        while True:
            try:
                self._telemetry_queue.get_nowait()
            except asyncio.QueueEmpty:
                return

    def clear_control_queue(self):
        while True:
            try:
                self._control_queue.get_nowait()
            except asyncio.QueueEmpty:
                return

    async def send_protocol_error(self, code, retry_after_seconds=None):
        self._put_control(
            models.build_protocol_error(code, retry_after_seconds), priority=1
        )

    def stop(self):
        self._stop.set()
        self._wake.set()
        if self._ws is not None:
            asyncio.create_task(self._safe_close(self._ws, 1000, "client stop"))

    # ------------------------------------------------------------------
    # Main reconnect loop
    # ------------------------------------------------------------------
    async def start(self):
        await self.run()

    async def run(self):
        while not self._stop.is_set() and not self._fatal:
            outcome = await self._connect_once()
            if self._stop.is_set() or self._fatal:
                break
            if outcome == "fatal":
                self._fatal = True
                break
            delay = random.uniform(
                0.0, min(self.config.reconnect_max_seconds, 2 ** self._backoff_step)
            )
            self._backoff_step = min(self._backoff_step + 1, 16)
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=delay)
            except asyncio.TimeoutError:
                pass

    async def _connect_once(self):
        headers = {}
        if self.config.credential:
            headers["Authorization"] = "Bearer " + self.config.credential
        try:
            ws = await websockets.connect(
                self.config.ws_url,
                subprotocols=[self.config.subprotocol],
                extra_headers=headers,
                open_timeout=self.config.connect_timeout,
                close_timeout=2.0,
                max_size=models.MAX_MESSAGE_BYTES,
                compression=None,
            )
        except Exception as exc:  # noqa: BLE001 - network / denial
            status = getattr(exc, "status_code", None)
            self.last_close_code = status
            if self.on_error is not None:
                self.on_error("connect", exc)
            if status in (401, 403, 426, 503):
                return "fatal"
            return "retry"

        if ws.subprotocol != self.config.subprotocol:
            self.last_close_code = 1002
            await self._safe_close(ws, 1002, "subprotocol rejection")
            return "fatal"

        try:
            first = await asyncio.wait_for(
                ws.recv(), timeout=self.config.handshake_timeout
            )
            if not isinstance(first, str):
                raise models.ProtocolError(
                    "INVALID_ENVELOPE", "binary handshake frame", 1003
                )
            frame = models.decode_message(first)
            models.validate_envelope(frame, self.config.gateway_id)
            if frame["type"] != "connection.ready":
                raise models.ProtocolError(
                    "PROTOCOL_STATE", "first frame must be connection.ready"
                )
        except Exception as exc:  # noqa: BLE001
            if self.on_error is not None:
                self.on_error("handshake", exc)
            code = getattr(exc, "code", None)
            close_code = getattr(exc, "close_code", None)
            effective = close_code or code or 1002
            self.last_close_code = effective if isinstance(effective, int) else 1002
            await self._safe_close(
                ws, effective if isinstance(effective, int) else 1002,
                "handshake failure",
            )
            if effective in (1003, 1007, 1008, 1009, 4001):
                return "fatal"
            return "retry"

        self._ws = ws
        self._connected = True
        self._connection_id = frame["connection_id"]
        self._online_since = time.monotonic()
        self._online_notified = False
        self._last_heartbeat_ok = time.monotonic()
        self.frames_sent = 0

        if self.on_ready is not None:
            try:
                await self.on_ready(frame)
            except Exception as exc:  # noqa: BLE001
                if self.on_error is not None:
                    self.on_error("ready", exc)

        self._writer_task = asyncio.create_task(self._writer_loop(ws))
        self._watchdog_task = asyncio.create_task(self._watchdog_loop(ws))

        close_code = None
        try:
            async for raw in ws:
                await self._handle_raw(ws, raw)
        except websockets.ConnectionClosed as exc:
            close_code = getattr(exc, "code", None)
        except Exception as exc:  # noqa: BLE001
            if self.on_error is not None:
                self.on_error("read", exc)
        finally:
            close_code = close_code or getattr(ws, "close_code", None)
            self.last_close_code = close_code
            self._connected = False
            online_for = (
                time.monotonic() - self._online_since
                if self._online_since is not None
                else 0.0
            )
            self._online_since = None
            if online_for >= float(self.config.reconnect_reset_after):
                self._backoff_step = 0
            self._connected_cleanup(ws)
            if self.on_disconnect is not None:
                try:
                    self.on_disconnect(close_code)
                except Exception:  # noqa: BLE001
                    pass

        if close_code == 4001:
            return "fatal"
        if close_code in (1003, 1007, 1008, 1009):
            return "fatal"
        return "retry"

    def _connected_cleanup(self, ws):
        for task in (self._writer_task, self._watchdog_task):
            if task is not None:
                task.cancel()
        self._writer_task = None
        self._watchdog_task = None
        self._ws = None
        if not ws.closed:
            asyncio.create_task(self._safe_close(ws, 1000, "reconnect"))

    # ------------------------------------------------------------------
    # Incoming frames
    # ------------------------------------------------------------------
    async def _handle_raw(self, ws, raw):
        if not isinstance(raw, str):
            await self.send_protocol_error("INVALID_ENVELOPE")
            await self._safe_close(ws, 1003, "binary frame")
            return
        try:
            frame = models.decode_message(raw)
        except models.ProtocolError as exc:
            await self.send_protocol_error(exc.code)
            if exc.close_code is not None:
                await self._safe_close(ws, exc.close_code, exc.code)
            return

        frame_type = frame.get("type")
        if frame_type == "heartbeat.request":
            try:
                models.validate_envelope(frame, self.config.gateway_id)
            except models.ProtocolError as exc:
                await self.send_protocol_error(exc.code)
                return
            self._last_heartbeat_ok = time.monotonic()
            self._put_control(
                models.build_frame(
                    "heartbeat.response",
                    self.config.gateway_id,
                    heartbeat_id=frame["heartbeat_id"],
                ),
                priority=0,
            )
            return

        if self.on_frame is not None:
            try:
                await self.on_frame(frame)
            except models.CommandConflict as exc:
                await self.send_protocol_error(exc.code)
                await self._safe_close(ws, 1008, exc.code)
            except models.ProtocolError as exc:
                await self.send_protocol_error(exc.code)
                if exc.close_code is not None:
                    await self._safe_close(ws, exc.close_code, exc.code)
            except Exception as exc:  # noqa: BLE001
                if self.on_error is not None:
                    self.on_error("frame", exc)

    # ------------------------------------------------------------------
    # Writer
    # ------------------------------------------------------------------
    async def _writer_loop(self, ws):
        try:
            while not self._stop.is_set() and not ws.closed:
                kind, item = await self._next_item()
                if item is None:
                    continue
                if kind == "control":
                    await self._throttle(
                        self._control_times, self.config.control_rate_per_s
                    )
                    frame = item
                else:
                    await self._throttle(
                        self._telemetry_times, self.config.telemetry_rate_per_s
                    )
                    frame = item
                try:
                    await self._send_frame(ws, frame)
                except Exception:  # noqa: BLE001
                    if kind == "telemetry":
                        await self._telemetry_queue.put(frame)
                    else:
                        self._put_control(frame, priority=2)
                    raise
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - connection level failure
            try:
                await self._safe_close(ws, 1011, "writer failure")
            except Exception:  # noqa: BLE001
                pass

    async def _next_item(self):
        while not self._stop.is_set():
            try:
                return "control", self._control_queue.get_nowait()[2]
            except asyncio.QueueEmpty:
                pass
            try:
                return "telemetry", self._telemetry_queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
            self._wake.clear()
            if not self._control_queue.empty() or not self._telemetry_queue.empty():
                continue
            await self._wake.wait()
        return None, None

    async def _send_frame(self, ws, frame):
        text = json.dumps(
            frame,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        if len(text.encode("utf-8")) > models.MAX_MESSAGE_BYTES:
            raise models.ProtocolError("INVALID_ENVELOPE", "outbound message too large")
        await asyncio.wait_for(ws.send(text), timeout=self.config.send_timeout)
        self.frames_sent += 1

    @staticmethod
    async def _throttle(times, limit):
        if limit <= 0:
            return
        while True:
            now = asyncio.get_running_loop().time()
            while times and now - times[0] >= 1.0:
                times.popleft()
            if len(times) < limit:
                times.append(now)
                return
            await asyncio.sleep(max(0.001, times[0] + 1.0 - now))

    # ------------------------------------------------------------------
    # Watchdog / close
    # ------------------------------------------------------------------
    async def _watchdog_loop(self, ws):
        try:
            while not self._stop.is_set() and not ws.closed:
                await asyncio.sleep(0.05)
                now = time.monotonic()
                if now - self._last_heartbeat_ok > self.config.heartbeat_timeout:
                    await self._safe_close(ws, 4000, "heartbeat timeout")
                    return
                if (
                    self._online_since is not None
                    and now - self._online_since >= self.config.reconnect_reset_after
                ):
                    self._backoff_step = 0
                if (
                    not self._online_notified
                    and self._online_since is not None
                    and self.on_online is not None
                    and now - self._online_since
                    >= self.config.reconnect_reset_after
                ):
                    self._online_notified = True
                    try:
                        self.on_online()
                    except Exception:  # noqa: BLE001
                        pass
        except asyncio.CancelledError:
            raise

    @staticmethod
    async def _safe_close(ws, code, reason):
        try:
            await ws.close(code=code, reason=reason)
        except Exception:  # noqa: BLE001
            pass


# Alias kept for callers that prefer an explicit transport name.
GatewayWsClient = WsClient
