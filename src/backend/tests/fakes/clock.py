from datetime import UTC, datetime, timedelta


class FakeClock:
    def __init__(self):
        self.wall = datetime(2026, 11, 10, tzinfo=UTC)
        self.ticks = 0

    def utcnow(self):
        return self.wall

    def monotonic_ns(self):
        return self.ticks

    def advance(self, *, wall_seconds=0, monotonic_ns=0):
        self.wall += timedelta(seconds=wall_seconds)
        self.ticks += monotonic_ns
