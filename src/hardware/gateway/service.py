"""Gateway core state machine.

Bridges the durable ledger, the serial link to the Yolo:Bit and the
``michan.gateway.v3`` WebSocket session.  All mutable state that matters for
correctness is persisted before an acknowledgement is emitted.
"""

import asyncio
import logging
import time
import uuid
from datetime import datetime, timedelta, timezone

try:
    from . import models
    from .config import GatewayConfig
    from .led_arbiter import LedArbiter
    from .serial_link import SerialLink
    from .storage import DurableStorage
    from .ws_client import WsClient
except ImportError:  # pragma: no cover
    import models
    from config import GatewayConfig
    from led_arbiter import LedArbiter
    from serial_link import SerialLink
    from storage import DurableStorage
    from ws_client import WsClient

log = logging.getLogger(__name__)

AUTO_SOURCES = ("TEMP_RULE", "RECOMMENDER")


def _parse_ts(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def _now_utc():
    return datetime.now(timezone.utc)


def _seconds(value):
    return timedelta(seconds=float(value))


class GatewayService:
    def __init__(self, config=None, storage=None, serial_link=None):
        self.config = config or GatewayConfig.from_env()
        self.storage = storage or DurableStorage(self.config.db_path)
        self.serial = serial_link or SerialLink(
            port=self.config.serial_port,
            baudrate=self.config.baudrate,
            strict_crc=self.config.strict_crc,
        )
        self.ws = None
        self.arbiter = LedArbiter(
            self.storage,
            self.config.gateway_id,
            clock_status_provider=lambda: self.config.clock_status,
        )
        self.arbiter.restore(
            security=self.storage.get_alarm()["security"], disconnected=True
        )

        self.loop = None
        self._tasks = []
        self._stop_event = asyncio.Event()
        self._ack_waiters = {}
        self._device_locks = {}
        self._telemetry_inflight = {}
        self._telemetry_paused = False
        self._overlay_seq = 0
        self._led_synced = False
        self._started = False
        self._ever_had_ready = False

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    async def start(self):
        if self._started:
            return
        self._started = True
        self._stop_event.clear()
        self.loop = asyncio.get_running_loop()
        self.serial.on_telemetry = self._serial_telemetry
        self.serial.on_ack = self._serial_ack
        self.serial.on_error = self._serial_error
        self.serial.start()
        self._send_overlay()
        self.ws = WsClient(
            self.config,
            on_frame=self._handle_frame,
            on_ready=self._on_ready,
            on_disconnect=self._on_disconnect,
            on_error=self._on_ws_error,
        )
        self._tasks = [
            asyncio.create_task(self.ws.run(), name="gateway-ws"),
            asyncio.create_task(self._led_loop(), name="gateway-led"),
            asyncio.create_task(self._telemetry_loop(), name="gateway-telemetry"),
        ]

    async def run(self):
        await self.start()
        try:
            await self._stop_event.wait()
        finally:
            await self.stop(close_storage=True)

    def request_stop(self):
        self._stop_event.set()

    async def stop(self, close_storage=False):
        if not self._started:
            if close_storage:
                self.storage.close()
            return
        self._started = False
        self._stop_event.set()
        if self.ws is not None:
            self.ws.stop()
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            try:
                await task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        self._tasks = []
        try:
            self.serial.stop()
        except Exception:  # noqa: BLE001
            pass
        if close_storage:
            self.storage.close()

    # ------------------------------------------------------------------
    # Serial callbacks (reader thread -> loop)
    # ------------------------------------------------------------------
    def _call_soon(self, factory):
        if self.loop is None:
            return
        try:
            self.loop.call_soon_threadsafe(factory)
        except RuntimeError:
            # The event loop is already closed (normal during shutdown).
            pass

    def _serial_telemetry(self, frame):
        self._call_soon(lambda: asyncio.create_task(self._on_serial_telemetry(frame)))

    def _serial_ack(self, ack):
        self._call_soon(lambda: asyncio.create_task(self._handle_ack(ack)))

    def _serial_error(self, exc):
        if self.loop is not None:
            log.warning("serial error: %s", exc)

    def _on_ws_error(self, phase, exc):
        log.warning("websocket %s error: %s", phase, exc)

    # ------------------------------------------------------------------
    # Connection lifecycle
    # ------------------------------------------------------------------
    async def _on_ready(self, frame):
        self._telemetry_paused = False
        self._telemetry_inflight.clear()
        if self.ws is not None:
            self.ws.clear_telemetry_queue()
            self.ws.clear_control_queue()
        self._led_synced = False
        if self._ever_had_ready:
            self.arbiter.set_disconnected(False)
        else:
            # The boot-time OFFLINE state was never observed by the backend.
            self.arbiter.restore(disconnected=False)
        self._ever_had_ready = True
        for record in self.storage.list_unreceipted_evidence():
            await self.ws.send_control(
                models.build_frame(
                    "command.evidence",
                    self.config.gateway_id,
                    evidence=record["evidence"],
                )
            )
        settings = self.storage.get_settings()
        if settings is not None:
            await self.ws.send_control(
                models.build_frame(
                    "settings.applied",
                    self.config.gateway_id,
                    config_version=settings["version"],
                )
            )
        alarm = self.storage.get_alarm()
        if alarm.get("version"):
            await self.ws.send_control(
                models.build_frame(
                    "alarm.applied",
                    self.config.gateway_id,
                    version=alarm["version"],
                    delivery_status="SIMULATED",
                )
            )
        await self._replay_telemetry(force=False)
        self._send_overlay()

    def _on_disconnect(self, close_code):
        self._telemetry_inflight.clear()
        if self.ws is not None:
            self.ws.clear_telemetry_queue()
        self._led_synced = False
        self.arbiter.set_disconnected(True)
        self._send_overlay()
        log.info("gateway disconnected (code=%s)", close_code)

    # ------------------------------------------------------------------
    # Inbound frame dispatch
    # ------------------------------------------------------------------
    async def _handle_frame(self, frame):
        models.validate_envelope(frame, self.config.gateway_id)
        frame_type = frame["type"]
        if frame_type == "settings.snapshot":
            await self._handle_settings(frame)
        elif frame_type == "control.sync":
            await self._handle_control_sync(frame)
        elif frame_type == "alarm.desired":
            await self._handle_alarm(frame)
        elif frame_type == "command.execute":
            await self._handle_command(frame)
        elif frame_type == "command.receipt":
            self.storage.mark_command_receipt(
                frame["cmd_id"], frame["disposition"], frame["result_version"]
            )
        elif frame_type == "command.query":
            await self._handle_query(frame)
        elif frame_type == "telemetry.result":
            self._handle_telemetry_result(frame)
        elif frame_type == "protocol.error":
            log.warning(
                "backend protocol.error: %s (retry_after=%s)",
                frame.get("code"),
                frame.get("retry_after_seconds"),
            )

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------
    async def _handle_settings(self, frame):
        outcome = self.storage.save_settings(
            frame["config_version"], frame["settings"]
        )
        if outcome == "stale":
            return
        if outcome == "conflict":
            log.error(
                "settings conflict at version %s", frame["config_version"]
            )
            return
        if outcome in ("applied", "duplicate"):
            self._send_overlay()
            await self.ws.send_control(
                models.build_frame(
                    "settings.applied",
                    self.config.gateway_id,
                    config_version=frame["config_version"],
                )
            )

    # ------------------------------------------------------------------
    # Control sync / LED
    # ------------------------------------------------------------------
    async def _handle_control_sync(self, frame):
        try:
            result = self.storage.apply_control_sync(
                frame["sync_id"],
                frame["device_id"],
                frame["control_version"],
                frame["manual_override_until"],
                frame["source_revision_floor"],
                frame["expected_ledger_id"],
            )
        except models.LedgerMismatch:
            log.error(
                "control.sync expected_ledger_id mismatch for %s", frame["device_id"]
            )
            if frame["device_id"] == "led-01":
                self._led_synced = False
            return

        await self.ws.send_control(
            models.build_frame(
                "control.applied",
                self.config.gateway_id,
                sync_id=frame["sync_id"],
                device_id=frame["device_id"],
                control_version=result["control_version"],
                stored_manual_override_until=result["manual_override_until"],
                source_revision_floor=result["source_revision"],
                ledger_id=self.storage.ledger_id,
                clock_status=self.config.clock_status,
            )
        )
        self._send_overlay()
        if frame["device_id"] == "led-01":
            self._led_synced = True
            await self._emit_led(self.arbiter.bind_sync(frame["sync_id"]))

    async def _emit_led(self, frame):
        if self.ws is None or not self.ws.connected or not self._led_synced:
            return
        if frame.get("sync_id") is None:
            return
        await self.ws.send_control(frame)

    # ------------------------------------------------------------------
    # Alarm
    # ------------------------------------------------------------------
    async def _handle_alarm(self, frame):
        outcome = self.storage.save_alarm(
            frame["version"], frame["security"], frame["sound_requested"]
        )
        if outcome == "stale":
            return
        if outcome == "conflict":
            log.error("alarm conflict at version %s", frame["version"])
            return
        alarm = self.storage.get_alarm()
        snapshot = self.arbiter.set_security(alarm["security"])
        self._send_overlay()
        if snapshot is not None:
            await self._emit_led(snapshot)
        await self.ws.send_control(
            models.build_frame(
                "alarm.applied",
                self.config.gateway_id,
                version=alarm["version"],
                delivery_status="SIMULATED",
            )
        )

    # ------------------------------------------------------------------
    # Commands
    # ------------------------------------------------------------------
    async def _handle_command(self, frame):
        cmd = models.CommandExecute.from_frame(frame)
        lock = self._device_locks.setdefault(cmd.device_id, asyncio.Lock())
        async with lock:
            existing = self.storage.get_command(cmd.cmd_id)
            if existing is not None:
                if self.storage.immutable_payload(existing) != cmd.immutable_payload():
                    raise models.CommandConflict(
                        "same cmd_id with a different immutable payload"
                    )
                if cmd.manual_override_until is not None:
                    self.storage.update_manual_override(
                        cmd.device_id, cmd.manual_override_until
                    )
                if existing["evidence"] is not None:
                    await self._send_evidence(existing["evidence"])
                return

            if cmd.manual_override_until is not None:
                self.storage.update_manual_override(
                    cmd.device_id, cmd.manual_override_until
                )

            reason = self._refusal_reason(cmd)
            if reason is not None:
                evidence = self._never_forwarded(cmd, reason)
                self.storage.insert_command(
                    self._ledger_record(cmd, None),
                    "NEVER_FORWARDED",
                    evidence=evidence,
                )
                await self._send_evidence(evidence)
                return

            revision = self.storage.allocate_source_revision(cmd.device_id)
            record = self._ledger_record(cmd, revision)
            self.storage.insert_command(record, "MAY_SEND")

            if self._deadline_passed(cmd):
                evidence = self._never_forwarded(cmd, "COMMAND_EXPIRED")
                self.storage.save_command_evidence(
                    cmd.cmd_id, evidence, status="NEVER_FORWARDED"
                )
                await self._send_evidence(evidence)
                return

            future = self.loop.create_future()
            self._ack_waiters[cmd.cmd_id] = future
            try:
                self.serial.send_command(
                    cmd_id=cmd.cmd_id,
                    device_id=cmd.device_id,
                    device_sequence=cmd.device_sequence,
                    requested_state=cmd.requested_state,
                    source_revision=revision,
                )
                cached = self.serial.take_cached_ack(cmd.cmd_id)
                if cached is not None:
                    await self._handle_ack(cached)
                timeout = self._ack_timeout(cmd)
                try:
                    await asyncio.wait_for(future, timeout=timeout)
                except asyncio.TimeoutError:
                    log.warning("serial ack timeout for cmd %s", cmd.cmd_id)
            except Exception as exc:  # noqa: BLE001
                log.warning("serial dispatch failed for cmd %s: %s", cmd.cmd_id, exc)
            finally:
                self._ack_waiters.pop(cmd.cmd_id, None)

    def _deadline_passed(self, cmd):
        deadline = _parse_ts(cmd.execute_before)
        uncertainty = max(
            0.0, min(float(self.config.clock_uncertainty_seconds), 2.0)
        )
        return _now_utc() + _seconds(uncertainty) >= deadline

    def _ack_timeout(self, cmd):
        timeout = float(self.config.serial_ack_timeout)
        try:
            remaining = (
                _parse_ts(cmd.execute_before) - _now_utc()
            ).total_seconds()
            timeout = min(timeout, max(0.01, remaining))
        except Exception:  # noqa: BLE001
            pass
        return timeout

    def _refusal_reason(self, cmd):
        if self.config.clock_status != "TRUSTED":
            return "CLOCK_UNTRUSTED"
        if self._deadline_passed(cmd):
            return "COMMAND_EXPIRED"
        if cmd.device_id == "led-01" and self.arbiter.state == "ACTIVE":
            return "PRIORITY_BLOCKED"
        if cmd.command_source in AUTO_SOURCES:
            state = self.storage.get_device_state(cmd.device_id)
            until = _parse_ts(state.get("manual_override_until"))
            if until is not None and until > _now_utc():
                return "PRIORITY_BLOCKED"
        return None

    def _ledger_record(self, cmd, revision):
        return {
            "cmd_id": cmd.cmd_id,
            "device_id": cmd.device_id,
            "device_sequence": cmd.device_sequence,
            "intent": cmd.intent,
            "requested_state": cmd.requested_state,
            "accepted_at": cmd.accepted_at,
            "dispatch_started_at": cmd.dispatch_started_at,
            "execute_before": cmd.execute_before,
            "manual_override_until": cmd.manual_override_until,
            "original_connection_id": cmd.original_connection_id,
            "command_source": cmd.command_source,
            "source_revision": revision,
        }

    def _never_forwarded(self, cmd, error_code):
        now = models.now_rfc3339()
        return {
            "evidence_id": models.new_uuid(),
            "cmd_id": cmd.cmd_id,
            "gateway_id": self.config.gateway_id,
            "device_id": cmd.device_id,
            "device_sequence": cmd.device_sequence,
            "ledger_id": self.storage.ledger_id,
            "original_connection_id": cmd.original_connection_id,
            "kind": "NEVER_FORWARDED",
            "source_revision": None,
            "intent": cmd.intent,
            "requested_state": cmd.requested_state,
            "outcome": "NEVER_FORWARDED",
            "confirmed_state": None,
            "error_code": error_code,
            "applied_at": None,
            "gateway_ack_received_at": None,
            "clock_quality": self.config.clock_status,
            "durably_stored_at": now,
            "stored_manual_override_until": self.storage.get_device_state(
                cmd.device_id
            ).get("manual_override_until"),
        }

    async def _send_evidence(self, evidence):
        if self.ws is None:
            return
        await self.ws.send_control(
            models.build_frame(
                "command.evidence", self.config.gateway_id, evidence=evidence
            )
        )

    async def _handle_ack(self, ack):
        cmd_id = ack.get("cmd_id")
        record = self.storage.get_command(cmd_id)
        if record is None:
            return
        if record["status"] == "EVIDENCE":
            future = self._ack_waiters.get(cmd_id)
            if future is not None and not future.done():
                future.set_result(record["evidence"])
            return
        if record["status"] != "MAY_SEND":
            return

        now = models.now_rfc3339()
        outcome = ack.get("outcome")
        state = ack.get("state")
        if outcome == "APPLIED" and state != record["requested_state"]:
            log.error(
                "firmware APPLIED with wrong target for cmd %s: %s != %s",
                cmd_id,
                state,
                record["requested_state"],
            )
            future = self._ack_waiters.get(cmd_id)
            if future is not None and not future.done():
                future.set_result(None)
            return
        if outcome == "APPLIED":
            evidence = {
                "evidence_id": models.new_uuid(),
                "cmd_id": record["cmd_id"],
                "gateway_id": self.config.gateway_id,
                "device_id": record["device_id"],
                "device_sequence": record["device_sequence"],
                "ledger_id": self.storage.ledger_id,
                "original_connection_id": record["original_connection_id"],
                "kind": "MICROBIT_ACK",
                "source_revision": self._revision_or_one(record),
                "intent": record["intent"],
                "requested_state": record["requested_state"],
                "outcome": "APPLIED",
                "confirmed_state": state,
                "error_code": None,
                "applied_at": now,
                "gateway_ack_received_at": now,
                "clock_quality": self.config.clock_status,
                "durably_stored_at": now,
                "stored_manual_override_until": self.storage.get_device_state(
                    record["device_id"]
                ).get("manual_override_until"),
            }
        else:
            evidence = {
                "evidence_id": models.new_uuid(),
                "cmd_id": record["cmd_id"],
                "gateway_id": self.config.gateway_id,
                "device_id": record["device_id"],
                "device_sequence": record["device_sequence"],
                "ledger_id": self.storage.ledger_id,
                "original_connection_id": record["original_connection_id"],
                "kind": "MICROBIT_ACK",
                "source_revision": self._revision_or_one(record),
                "intent": record["intent"],
                "requested_state": record["requested_state"],
                "outcome": "FAILED",
                "confirmed_state": None,
                "error_code": "DEVICE_FAILURE",
                "applied_at": None,
                "gateway_ack_received_at": now,
                "clock_quality": self.config.clock_status,
                "durably_stored_at": now,
                "stored_manual_override_until": self.storage.get_device_state(
                    record["device_id"]
                ).get("manual_override_until"),
            }

        self.storage.save_command_evidence(record["cmd_id"], evidence)
        await self._send_evidence(evidence)
        future = self._ack_waiters.get(cmd_id)
        if future is not None and not future.done():
            future.set_result(evidence)

    @staticmethod
    def _revision_or_one(record):
        revision = record.get("source_revision")
        return int(revision) if revision is not None else 1

    async def _handle_query(self, frame):
        record = self.storage.get_command(frame["cmd_id"])
        if record is None:
            status = "NOT_SEEN"
            evidence = None
        elif record["evidence"] is not None:
            status = "EVIDENCE"
            evidence = record["evidence"]
        else:
            status = "UNRESOLVED"
            evidence = None

        await self.ws.send_control(
            models.build_frame(
                "command.query_result",
                self.config.gateway_id,
                query_id=frame["query_id"],
                cmd_id=frame["cmd_id"],
                device_id=frame["device_id"],
                device_sequence=frame["device_sequence"],
                lookup_status=status,
                evidence=evidence,
            )
        )

    # ------------------------------------------------------------------
    # Telemetry
    # ------------------------------------------------------------------
    async def _on_serial_telemetry(self, raw):
        try:
            seq = int(raw.get("seq", 0))
            dht = raw.get("dht") or {}
            light = raw.get("ldr") or {}
            door = raw.get("door") or {}
        except (TypeError, ValueError):
            return

        measured_at = models.now_rfc3339()
        events = (
            (
                "dht-01",
                {
                    "temperature": dht.get("temp"),
                    "humidity": dht.get("hum"),
                },
            ),
            ("ldr-01", {"light": light.get("light")}),
            ("reed-01", {"door_open": 1 if door.get("open") else 0}),
        )
        for sensor_id, measurements in events:
            event_id = "%s-%s-%s-%s" % (
                self.config.gateway_id,
                sensor_id,
                seq,
                uuid.uuid4().hex[:8],
            )
            frame = models.build_frame(
                "telemetry.event",
                self.config.gateway_id,
                event_id=event_id,
                sensor_id=sensor_id,
                measured_at=measured_at,
                is_replay=False,
                measurements=measurements,
            )
            if not self.storage.buffer_telemetry(
                event_id,
                sensor_id,
                measured_at,
                frame,
                capacity=self.config.telemetry_buffer_capacity,
            ):
                log.error("telemetry buffer full, dropping %s", event_id)
                continue
            await self._try_send_telemetry(event_id, frame, replay=False)

    async def _try_send_telemetry(self, event_id, frame, replay):
        if self.ws is None or not self.ws.connected or self._telemetry_paused:
            return False
        if event_id in self._telemetry_inflight:
            return False
        if len(self._telemetry_inflight) >= self.config.telemetry_inflight:
            return False
        payload = dict(frame)
        payload["is_replay"] = bool(replay)
        self._telemetry_inflight[event_id] = time.time()
        self.storage.mark_telemetry_sent(
            event_id, self.config.telemetry_retry_interval
        )
        await self.ws.send_telemetry(payload)
        return True

    def _expire_inflight(self):
        timeout = max(0.0, float(self.config.telemetry_retry_interval))
        now = time.time()
        for event_id, sent_at in list(self._telemetry_inflight.items()):
            if now - sent_at >= timeout:
                self._telemetry_inflight.pop(event_id, None)

    async def _replay_telemetry(self, force=False):
        self._expire_inflight()
        now_epoch = 1e18 if force else time.time()
        available = self.config.telemetry_inflight - len(self._telemetry_inflight)
        if available <= 0:
            return
        for record in self.storage.pending_telemetry(
            now_epoch=now_epoch, limit=available
        ):
            if record["event_id"] in self._telemetry_inflight:
                continue
            await self._try_send_telemetry(
                record["event_id"], record["frame"], replay=True
            )

    def _handle_telemetry_result(self, frame):
        event_id = frame["event_id"]
        event = frame.get("event") or {}
        if event:
            if event.get("gateway_id") not in (None, self.config.gateway_id):
                self.storage.quarantine_telemetry(event_id)
                self._telemetry_inflight.pop(event_id, None)
                return
            if event.get("event_id") not in (None, event_id):
                self.storage.quarantine_telemetry(event_id)
                self._telemetry_inflight.pop(event_id, None)
                return

        disposition = frame["disposition"]
        self._telemetry_inflight.pop(event_id, None)
        if disposition in ("ACCEPTED", "DUPLICATE"):
            self.storage.delete_telemetry(event_id)
        elif disposition in (
            "QUARANTINED",
            "VALIDATION_FAILED",
            "EVENT_ID_CONFLICT",
            "INVALID_ENVELOPE",
            "INVALID_TIMESTAMP",
            "UNKNOWN_ID",
            "RELATION_MISMATCH",
        ):
            self.storage.quarantine_telemetry(event_id)
        elif disposition in ("RATE_LIMITED", "BACKPRESSURE", "STORAGE_UNAVAILABLE"):
            retry_after = frame.get("retry_after_seconds")
            retry_after = max(
                float(self.config.telemetry_retry_floor),
                float(retry_after) if retry_after is not None else 0.0,
            )
            self.storage.set_telemetry_retry(event_id, time.time() + retry_after)
        elif disposition.startswith("SETUP") or disposition in (
            "CONFIGURATION_ERROR",
            "DATA_INTEGRITY_ERROR",
        ):
            self._telemetry_paused = True

    async def _telemetry_loop(self):
        try:
            while True:
                await asyncio.sleep(0.1)
                if self.ws is None or not self.ws.connected:
                    continue
                if self._telemetry_paused:
                    continue
                await self._replay_telemetry(force=False)
        except asyncio.CancelledError:
            raise

    # ------------------------------------------------------------------
    # LED refresh
    # ------------------------------------------------------------------
    async def _led_loop(self):
        try:
            while True:
                await asyncio.sleep(max(0.05, float(self.config.led_refresh_interval)))
                if self.ws is None or not self.ws.connected or not self._led_synced:
                    continue
                frame = self.arbiter.refresh()
                await self._emit_led(frame)
        except asyncio.CancelledError:
            raise

    # ------------------------------------------------------------------
    # Yolo overlay
    # ------------------------------------------------------------------
    def _send_overlay(self):
        if self.serial is None:
            return
        settings = self.storage.get_settings()
        alarm = self.storage.get_alarm()
        fan_state = self.storage.get_device_state("fan-01")
        until = _parse_ts(fan_state.get("manual_override_until"))
        fan_locked = until is not None and until > _now_utc()
        self._overlay_seq += 1
        payload = {
            "seq": self._overlay_seq,
            "offline_auto": bool(
                settings
                and settings["settings"]["automation_mode"] == "Auto"
                and (self.ws is None or not self.ws.connected)
            ),
            "led_alert": self.arbiter.state,
            "reasons": self.arbiter.reasons,
            "sound": bool(alarm.get("sound_requested")),
            "temp_threshold": (
                float(settings["settings"]["temperature_threshold"])
                if settings
                else 32.0
            ),
            "fan_locked": fan_locked,
        }
        try:
            self.serial.send_overlay(payload)
        except Exception as exc:  # noqa: BLE001
            log.warning("failed to send overlay: %s", exc)
