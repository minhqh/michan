"""Runs the real ``FirmwareController`` against a ``MockHAL`` in a thread."""

import logging
import threading
import time

from firmware.controller import FirmwareController
from firmware.hal_mock import MockHAL
from firmware.serial_protocol import encode_frame

log = logging.getLogger(__name__)


class VirtualYoloBit:
    def __init__(
        self,
        transport,
        hal=None,
        telemetry_period=None,
        sample_period=None,
        poll_interval=0.005,
    ):
        self.hal = hal or MockHAL()
        self.transport = transport
        self.poll_interval = float(poll_interval)
        self.controller = FirmwareController(
            self.hal,
            telemetry_period=telemetry_period,
            sample_period=sample_period,
        )
        self._stop = threading.Event()
        self._thread = None
        self.error = None
        self.frames_sent = 0

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name="michan-virtual-yolobit", daemon=True
        )
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def is_running(self):
        return self._thread is not None and self._thread.is_alive()

    # ------------------------------------------------------------------
    # Loop
    # ------------------------------------------------------------------
    def _run(self):
        try:
            while not self._stop.is_set():
                line = self.transport.readline()
                if line:
                    for response in self.controller.handle_line(line):
                        self._write(response)
                for frame in self.controller.tick():
                    self._write(frame)
                time.sleep(self.poll_interval)
        except Exception as exc:  # noqa: BLE001
            self.error = exc
            log.exception("virtual Yolo:Bit crashed")

    def _write(self, data):
        if isinstance(data, dict):
            data = encode_frame(data)
        self.transport.write(data)
        self.frames_sent += 1
