"""Separate wall time for persistence from monotonic time for admission."""
from datetime import UTC, datetime
from time import monotonic_ns
from typing import Protocol


class Clock(Protocol):
    """Injectable wall and monotonic clocks for deterministic deadline handling."""
    def utcnow(self) -> datetime:
        """Return an aware UTC timestamp for persistence and public responses."""
        ...

    def monotonic_ns(self) -> int:
        """Return monotonic nanoseconds for elapsed-time and quota calculations."""
        ...


class SystemClock:
    """Clock backed by UTC wall time and the system monotonic counter."""
    def utcnow(self) -> datetime:
        """Read the current aware UTC timestamp."""
        return datetime.now(UTC)

    def monotonic_ns(self) -> int:
        """Read monotonic nanoseconds, unaffected by wall-clock adjustments."""
        return monotonic_ns()


def utc_rfc3339(value: datetime) -> str:
    """Serialize an aware datetime as a UTC RFC 3339 value ending in Z."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("An aware datetime is required")

    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
