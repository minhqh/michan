"""Entry point executed on the Yolo:Bit after flashing the ``firmware`` files.

Copy ``config.py``, ``serial_protocol.py``, ``hal_base.py``, ``hal_yolobit.py``,
``timing.py``, ``controller.py`` and ``main.py`` to the board, then reset it.  The firmware
speaks newline-delimited JSON+CRC8 over the REPL/UART at 115200 baud.
"""

import sys

try:  # MicroPython / CPython package import compatibility
    from .controller import FirmwareController
    from .timing import make_clock
except ImportError:  # pragma: no cover
    from controller import FirmwareController
    from timing import make_clock


def _build_hal():
    try:  # On the real board this import succeeds.
        from hal_yolobit import YoloBitHAL

        return YoloBitHAL()
    except Exception as exc:  # noqa: BLE001
        print("HAL init failed:", exc)
        raise


def _open_transport():
    """Prefer UART(1) when wired, otherwise fall back to the USB REPL stdio."""
    try:
        from machine import UART, Pin

        uart = UART(
            1,
            baudrate=115200,
            tx=Pin(17),
            rx=Pin(18),
            timeout=20,
        )
        return uart
    except Exception:  # noqa: BLE001
        return None


def main():  # pragma: no cover - runs on hardware
    hal = _build_hal()
    clock = make_clock()
    controller = FirmwareController(hal, strict_crc=True, clock=clock)
    uart = _open_transport()
    readline = uart.readline if uart is not None else sys.stdin.readline
    write = uart.write if uart is not None else sys.stdout.write
    last_tick = clock()

    while True:
        line = readline()
        if line:
            for response in controller.handle_line(line):
                write(response)
        now = clock()
        if now - last_tick >= 0.05:
            last_tick = now
            for frame in controller.tick(now):
                write(frame)


if __name__ == "__main__":  # pragma: no cover
    main()
