"""Elapsed-time clock shared by MicroPython firmware and CPython simulation."""

import time


def make_clock():
    """Return a seconds clock, using wrap-safe ticks on MicroPython.

    The ticks clock must be read at least once per half ticks period, as
    required by ticks_diff. The firmware loop normally reads it every 20 ms.
    """
    if hasattr(time, "monotonic"):
        return time.monotonic

    ticks_ms = time.ticks_ms
    ticks_diff = time.ticks_diff
    previous = ticks_ms()
    elapsed_ms = 0

    def clock():
        nonlocal previous, elapsed_ms
        current = ticks_ms()
        elapsed_ms += ticks_diff(current, previous)
        previous = current
        return elapsed_ms / 1000.0

    return clock
