import runpy
import time
from pathlib import Path

import pytest

from firmware import main, timing
from firmware.controller import FirmwareController
from firmware.hal_mock import MockHAL
from firmware.serial_protocol import decode_frame


class TicksTime:
    """MicroPython time surface without monotonic, with a short wrap period."""

    def __init__(self):
        self.value = 4000

    def ticks_ms(self):
        return self.value % 4096

    @staticmethod
    def ticks_diff(current, previous):
        return (current - previous + 2048) % 4096 - 2048


def test_cpython_uses_native_monotonic():
    assert timing.make_clock() is time.monotonic


def test_ticks_clock_accumulates_across_multiple_wraps(monkeypatch):
    board_time = TicksTime()
    monkeypatch.setattr(timing, "time", board_time)
    clock = timing.make_clock()
    assert clock() == 0.0
    for step in range(1, 101):
        board_time.value += 100
        assert clock() == pytest.approx(step / 10)


def test_controller_default_clock_keeps_telemetry_and_alert_timing(monkeypatch):
    board_time = TicksTime()
    monkeypatch.setattr(timing, "time", board_time)
    hal = MockHAL()
    controller = FirmwareController(hal, telemetry_period=1.0)
    controller.handle_overlay(
        {"led_alert": "ACTIVE", "reasons": ["SECURITY"], "sound": True}
    )
    assert hal.buzzer_on is True
    assert len(controller.tick()) == 1
    board_time.value += 600  # Cross the ticks wrap boundary.
    assert controller.tick() == []
    assert hal.buzzer_on is False
    board_time.value += 400
    assert len(controller.tick()) == 1
    assert hal.buzzer_on is True


def test_main_starts_and_emits_telemetry_without_monotonic(monkeypatch):
    board_time = TicksTime()
    monkeypatch.setattr(timing, "time", board_time)
    hal = MockHAL()
    frames = []

    class StopLoop(Exception):
        pass

    class UART:
        def readline(self):
            if len(frames) >= 2:
                raise StopLoop
            board_time.value += 100
            return None

        def write(self, frame):
            frames.append(decode_frame(frame))

    monkeypatch.setattr(main, "_build_hal", lambda: hal)
    monkeypatch.setattr(main, "_open_transport", UART)
    with pytest.raises(StopLoop):
        main.main()
    assert [frame["seq"] for frame in frames] == [1, 2]
    assert all(frame["t"] == "tel" for frame in frames)


def test_board_flat_file_imports(monkeypatch):
    firmware_dir = Path(main.__file__).parent
    monkeypatch.syspath_prepend(str(firmware_dir))
    board_modules = runpy.run_path(str(firmware_dir / "main.py"))
    assert callable(board_modules["main"])
    assert callable(board_modules["make_clock"]())
