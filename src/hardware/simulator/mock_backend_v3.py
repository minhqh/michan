"""Minimal ``michan.gateway.v3`` backend used by the end-to-end tests.

It performs the real handshake, answers heartbeats, records every inbound
frame and exposes helpers to drive settings / control / alarm / command flows.
"""

import asyncio
import json
import uuid
from datetime import datetime, timedelta, timezone

import websockets

SUBPROTOCOL = "michan.gateway.v3"
SCHEMA_VERSION = 3
DEFAULT_PATH = "/ws/v1/gateway"


def now_rfc3339():
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def future_rfc3339(seconds):
    return (
        (datetime.now(timezone.utc) + timedelta(seconds=float(seconds)))
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


class MockBackendV3:
    def __init__(self, host="127.0.0.1", port=0, gateway_id="gateway-01"):
        self.host = host
        self.port = int(port)
        self.gateway_id = gateway_id
        self.url = None
        self.received = []
        self.telemetry_events = []
        self.telemetry = self.telemetry_events
        self.connection_id = None
        self.auto_telemetry_result = True
        self.telemetry_disposition = "ACCEPTED"
        self.telemetry_retry_after = None
        self.connected_event = asyncio.Event()
        self._frame_event = asyncio.Event()
        self._connections = set()
        self._server = None
        self.handshakes = 0

    # ------------------------------------------------------------------
    # Server lifecycle
    # ------------------------------------------------------------------
    async def start(self):
        self._server = await websockets.serve(
            self._handler,
            self.host,
            self.port,
            subprotocols=[SUBPROTOCOL],
            ping_interval=None,
            max_size=16384,
        )
        socket = self._server.sockets[0]
        self.port = socket.getsockname()[1]
        self.url = "ws://%s:%d%s" % (self.host, self.port, DEFAULT_PATH)
        return self

    async def stop(self):
        for websocket in list(self._connections):
            try:
                await websocket.close()
            except Exception:  # noqa: BLE001
                pass
        self._connections.clear()
        self.connected_event.clear()
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def disconnect(self, code=1011, reason="test"):
        for websocket in list(self._connections):
            try:
                await websocket.close(code=code, reason=reason)
            except Exception:  # noqa: BLE001
                pass
        self._connections.clear()
        self.connected_event.clear()

    async def __aenter__(self):
        await self.start()
        return self

    async def __aexit__(self, exc_type, exc, tb):
        await self.stop()

    # ------------------------------------------------------------------
    # Connection handler
    # ------------------------------------------------------------------
    async def _handler(self, websocket, path=None):
        if websocket.subprotocol != SUBPROTOCOL:
            await websocket.close(code=1002, reason="subprotocol")
            return
        self.handshakes += 1
        connection_id = str(uuid.uuid4())
        self.connection_id = connection_id
        self._connections.add(websocket)
        ready = {
            "type": "connection.ready",
            "schema_version": SCHEMA_VERSION,
            "gateway_id": self.gateway_id,
            "server_time": now_rfc3339(),
            "connection_id": connection_id,
            "capabilities": [
                "settings",
                "control",
                "alarm",
                "command",
                "telemetry",
            ],
        }
        await websocket.send(json.dumps(ready, separators=(",", ":")))
        self.connected_event.set()
        try:
            async for raw in websocket:
                frame = json.loads(raw)
                if not isinstance(frame, dict):
                    continue
                gateway = frame.get("gateway_id")
                if isinstance(gateway, str):
                    self.gateway_id = gateway
                self.received.append(frame)
                self._frame_event.set()
                if frame.get("type") == "telemetry.event":
                    self.telemetry_events.append(frame)
                await self._auto_reply(websocket, frame)
        except websockets.ConnectionClosed:
            pass
        finally:
            self._connections.discard(websocket)
            if not self._connections:
                self.connected_event.clear()

    async def _auto_reply(self, websocket, frame):
        frame_type = frame.get("type")
        if frame_type == "telemetry.event" and self.auto_telemetry_result:
            disposition = self.telemetry_disposition
            if callable(disposition):
                disposition = disposition(frame)
            if disposition is None:
                return
            result = {
                "type": "telemetry.result",
                "schema_version": SCHEMA_VERSION,
                "gateway_id": self.gateway_id,
                "event_id": frame["event_id"],
                "disposition": disposition,
                "received_at": now_rfc3339(),
                "event": frame,
            }
            if self.telemetry_retry_after is not None:
                result["retry_after_seconds"] = float(self.telemetry_retry_after)
            await websocket.send(json.dumps(result, separators=(",", ":")))

    # ------------------------------------------------------------------
    # Sending helpers
    # ------------------------------------------------------------------
    def _envelope(self, frame_type, **fields):
        frame = {
            "type": frame_type,
            "schema_version": SCHEMA_VERSION,
            "gateway_id": self.gateway_id,
        }
        frame.update(fields)
        return frame

    async def send(self, frame):
        target = next(iter(self._connections), None)
        if target is None:
            raise RuntimeError("no gateway connected")
        await target.send(
            json.dumps(frame, separators=(",", ":"), ensure_ascii=False)
        )
        return frame

    async def send_settings(
        self, version=1, mode="Auto", threshold=32.0
    ):
        return await self.send(
            self._envelope(
                "settings.snapshot",
                config_version=int(version),
                settings={
                    "automation_mode": mode,
                    "temperature_threshold": float(threshold),
                },
            )
        )

    async def send_control_sync(
        self,
        device_id="led-01",
        sync_id=None,
        version=1,
        source_revision_floor=0,
        manual_override_until=None,
        expected_ledger_id=None,
    ):
        return await self.send(
            self._envelope(
                "control.sync",
                sync_id=sync_id or str(uuid.uuid4()),
                device_id=device_id,
                control_version=int(version),
                manual_override_until=manual_override_until,
                source_revision_floor=int(source_revision_floor),
                expected_ledger_id=expected_ledger_id,
            )
        )

    async def send_alarm(self, version=1, security=True, sound_requested=True):
        return await self.send(
            self._envelope(
                "alarm.desired",
                version=int(version),
                security=bool(security),
                sound_requested=bool(sound_requested),
            )
        )

    async def send_command(
        self,
        device_id="fan-01",
        requested_state="ON",
        cmd_id=None,
        device_sequence=1,
        intent="SET_STATE",
        command_source="UI_BUTTON",
        executes_in=5.0,
        manual_override_until=None,
        auto_lock=True,
        return_frame=False,
    ):
        if (
            auto_lock
            and command_source in ("TEMP_RULE", "RECOMMENDER")
            and manual_override_until is None
        ):
            manual_override_until = future_rfc3339(300)
        frame = self._envelope(
            "command.execute",
            cmd_id=cmd_id or str(uuid.uuid4()),
            device_id=device_id,
            device_sequence=int(device_sequence),
            intent=intent,
            requested_state=requested_state,
            accepted_at=now_rfc3339(),
            dispatch_started_at=now_rfc3339(),
            execute_before=future_rfc3339(executes_in),
            manual_override_until=manual_override_until,
            original_connection_id=self.connection_id or str(uuid.uuid4()),
            command_source=command_source,
        )
        await self.send(frame)
        return frame if return_frame else frame["cmd_id"]

    async def send_query(
        self, cmd_id, device_id="fan-01", device_sequence=1, query_id=None
    ):
        return await self.send(
            self._envelope(
                "command.query",
                query_id=query_id or str(uuid.uuid4()),
                cmd_id=cmd_id,
                device_id=device_id,
                device_sequence=int(device_sequence),
            )
        )

    async def send_receipt(self, cmd_id, evidence_id, disposition="ACCEPTED", result_version=1):
        return await self.send(
            self._envelope(
                "command.receipt",
                cmd_id=cmd_id,
                evidence_id=evidence_id,
                disposition=disposition,
                result_version=int(result_version),
            )
        )

    async def send_telemetry_result(
        self, event_id, disposition="ACCEPTED", retry_after_seconds=None, event=None
    ):
        frame = self._envelope(
            "telemetry.result",
            event_id=event_id,
            disposition=disposition,
            received_at=now_rfc3339(),
        )
        if retry_after_seconds is not None:
            frame["retry_after_seconds"] = float(retry_after_seconds)
        if event is not None:
            frame["event"] = event
        return await self.send(frame)

    async def send_heartbeat(self):
        heartbeat_id = uuid.uuid4().hex
        await self.send(
            self._envelope("heartbeat.request", heartbeat_id=heartbeat_id)
        )
        return await self.wait_for(
            "heartbeat.response",
            predicate=lambda frame: frame.get("heartbeat_id") == heartbeat_id,
        )

    # ------------------------------------------------------------------
    # Observation helpers
    # ------------------------------------------------------------------
    async def wait_for_frame(self, frame_type, timeout=3.0, predicate=None, after=0):
        return await self.wait_for(frame_type, timeout, predicate, after)

    def get_frames(self, frame_type=None):
        return self.frames(frame_type)

    def frames(self, frame_type=None):
        if frame_type is None:
            return list(self.received)
        return [f for f in self.received if f.get("type") == frame_type]

    def count(self, frame_type):
        return len(self.frames(frame_type))

    def last(self, frame_type):
        found = self.frames(frame_type)
        return found[-1] if found else None

    def clear(self):
        self.received.clear()
        self.telemetry_events.clear()

    async def wait_connected(self, timeout=5.0):
        await asyncio.wait_for(self.connected_event.wait(), timeout=timeout)

    async def wait_for(
        self, frame_type, timeout=3.0, predicate=None, after=0
    ):
        loop = asyncio.get_running_loop()
        deadline = loop.time() + float(timeout)
        while True:
            for frame in self.received[after:]:
                if frame.get("type") != frame_type:
                    continue
                if predicate is None or predicate(frame):
                    return frame
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise asyncio.TimeoutError(
                    "timed out waiting for %s" % frame_type
                )
            self._frame_event.clear()
            try:
                await asyncio.wait_for(self._frame_event.wait(), timeout=remaining)
            except asyncio.TimeoutError:
                pass

    async def wait_for_count(self, frame_type, count, timeout=5.0):
        loop = asyncio.get_running_loop()
        deadline = loop.time() + float(timeout)
        while self.count(frame_type) < count:
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise asyncio.TimeoutError(
                    "timed out waiting for %d x %s" % (count, frame_type)
                )
            await asyncio.sleep(min(0.01, remaining))
        return self.frames(frame_type)

    async def wait_for_telemetry(self, count=1, timeout=5.0):
        loop = asyncio.get_running_loop()
        deadline = loop.time() + float(timeout)
        while len(self.telemetry_events) < count:
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise asyncio.TimeoutError("timed out waiting for telemetry")
            await asyncio.sleep(min(0.01, remaining))
        return list(self.telemetry_events)
