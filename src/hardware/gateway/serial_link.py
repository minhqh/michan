"""Thread-safe serial link between the gateway and the Yolo:Bit firmware."""

import threading
import time

try:
    from firmware.serial_protocol import decode_frame, encode_frame
except ImportError:  # pragma: no cover - allows `python gateway/serial_link.py`
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from firmware.serial_protocol import decode_frame, encode_frame


class SerialLink:
    """Read JSON+CRC8 lines on a background thread and correlate ACKs by cmd_id.

    ``port`` can be a real device (``/dev/ttyUSB0``) or ``None`` when an
    injected ``transport`` is provided (used by the simulator for in-memory or
    pty bridges).  A transport only needs ``readline()``, ``write(bytes)`` and
    ``close()``.
    """

    def __init__(
        self,
        port=None,
        baudrate=115200,
        timeout=0.1,
        strict_crc=True,
        transport=None,
    ):
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.strict_crc = strict_crc
        self._transport = transport
        self._owns_transport = transport is None
        self._serial = None
        self._reader = None
        self._stop = threading.Event()
        self._write_lock = threading.Lock()
        self._ack_lock = threading.Lock()
        self._acks = {}
        self._waiters = {}
        self.last_overlay_ack = None
        self.framing_errors = 0
        self.frames_received = 0

        # Callbacks (invoked from the reader thread).
        self.on_telemetry = None
        self.on_ack = None
        self.on_overlay_ack = None
        self.on_error = None

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def _open(self):
        if self._transport is not None:
            return
        import serial  # pyserial

        self._serial = serial.Serial(
            self.port,
            baudrate=self.baudrate,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=self.timeout,
            write_timeout=2.0,
        )

    def _readline(self):
        if self._transport is not None:
            return self._transport.readline()
        return self._serial.readline()

    def _write(self, data):
        if self._transport is not None:
            return self._transport.write(data)
        return self._serial.write(data)

    def _close(self):
        target = self._transport if self._transport is not None else self._serial
        if target is not None:
            try:
                target.close()
            except Exception:  # noqa: BLE001
                pass
        self._serial = None

    def start(self):
        if self._reader is not None and self._reader.is_alive():
            return
        if self._transport is None and self._serial is None:
            self._open()
        self._stop.clear()
        self._reader = threading.Thread(
            target=self._reader_loop, name="michan-serial", daemon=True
        )
        self._reader.start()

    def stop(self):
        self._stop.set()
        self._close()
        if self._reader is not None:
            self._reader.join(timeout=2.0)
            self._reader = None
        with self._ack_lock:
            for event in self._waiters.values():
                event.set()
            self._waiters.clear()

    # ------------------------------------------------------------------
    # Reader
    # ------------------------------------------------------------------
    def _reader_loop(self):
        while not self._stop.is_set():
            try:
                line = self._readline()
            except Exception as exc:  # noqa: BLE001
                if not self._stop.is_set() and self.on_error is not None:
                    self.on_error(exc)
                break
            if not line:
                continue
            if len(line) > 16388:
                self.framing_errors += 1
                continue
            frame = decode_frame(line, strict_crc=self.strict_crc)
            if frame is None:
                self.framing_errors += 1
                continue
            self.frames_received += 1
            try:
                self._dispatch(frame)
            except Exception as exc:  # noqa: BLE001
                if not self._stop.is_set() and self.on_error is not None:
                    self.on_error(exc)

    def _dispatch(self, frame):
        frame_type = frame.get("t")
        if frame_type == "tel":
            if self.on_telemetry is not None:
                self.on_telemetry(frame)
            return
        if frame_type == "ack":
            cmd_id = frame.get("cmd_id")
            if not isinstance(cmd_id, str):
                return
            with self._ack_lock:
                self._acks[cmd_id] = frame
                waiter = self._waiters.pop(cmd_id, None)
                if waiter is not None:
                    waiter.set()
            if self.on_ack is not None:
                self.on_ack(frame)
            return
        if frame_type == "ovl_ack":
            self.last_overlay_ack = frame
            if self.on_overlay_ack is not None:
                self.on_overlay_ack(frame)

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------
    def send_frame(self, frame):
        data = encode_frame(frame, with_crc=self.strict_crc)
        with self._write_lock:
            self._write(data)
        return data

    def send_command(
        self,
        cmd_id,
        device_id,
        state=None,
        requested_state=None,
        device_sequence=None,
        source_revision=None,
    ):
        target = state if requested_state is None else requested_state
        return self.send_frame(
            {"t": "cmd", "cmd_id": cmd_id, "dev": device_id, "state": target}
        )

    def send_overlay(self, payload=None, **kwargs):
        if payload is None:
            payload = kwargs
        else:
            payload = dict(payload)
        frame = {"t": "ovl", "seq": int(payload["seq"])}
        frame["led_alert"] = payload.get("led_alert", "INACTIVE")
        frame["reasons"] = sorted(set(payload.get("reasons") or []))
        frame["sound"] = bool(payload.get("sound", False))
        frame["offline_auto"] = bool(payload.get("offline_auto", False))
        frame["temp_threshold"] = float(payload.get("temp_threshold", 32.0))
        frame["fan_locked"] = bool(payload.get("fan_locked", False))
        return self.send_frame(frame)

    def wait_for_ack(self, cmd_id, timeout):
        deadline = time.monotonic() + max(0.0, float(timeout))
        with self._ack_lock:
            if cmd_id in self._acks:
                return self._acks.pop(cmd_id)
            event = self._waiters.get(cmd_id)
            if event is None:
                event = threading.Event()
                self._waiters[cmd_id] = event
        remaining = deadline - time.monotonic()
        if remaining > 0:
            event.wait(remaining)
        with self._ack_lock:
            self._waiters.pop(cmd_id, None)
            return self._acks.pop(cmd_id, None)

    def take_cached_ack(self, cmd_id):
        with self._ack_lock:
            return self._acks.pop(cmd_id, None)

    def pending_commands(self):
        with self._ack_lock:
            return set(self._waiters)
