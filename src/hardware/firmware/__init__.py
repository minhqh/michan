"""Yolo:Bit (MicroPython) firmware for the Mi-chan smart home kit.

The package is import-safe on CPython so the exact same controller logic can be
executed by the hardware-in-the-loop simulator under ``src/hardware/simulator``.
"""

__all__ = [
    "config",
    "serial_protocol",
    "hal_base",
    "hal_mock",
    "controller",
]
