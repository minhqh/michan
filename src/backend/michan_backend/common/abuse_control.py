"""Exact rolling-window admission shared by all mounted API operations."""
from collections import deque
from threading import Lock

from .config import Settings
from .errors import Problem

OPERATION_GROUPS = {
    "login": "login", "getCurrentUser": "reads", "logout": "writes",
    "listUsers": "reads", "createUser": "writes", "changeUserRole": "writes",
    "readSystemSettings": "reads", "patchSystemSettings": "writes",
    "listGateways": "reads", "listDevices": "reads", "readLatestSensors": "reads",
    "listSensorLogs": "reads",
}
LIMITS = {
    "global": Settings.GLOBAL_IP_LIMIT, "login": Settings.LOGIN_IP_LIMIT,
    "reads": Settings.READ_USER_LIMIT, "writes": Settings.WRITE_USER_LIMIT,
}
WINDOW_NS = Settings.SPAM_WINDOW_SECONDS * 1_000_000_000


class AbuseControl:
    def __init__(self, clock):
        self.clock = clock
        self._lock = Lock()
        self._buckets = {}
        self._unavailable = False

    def _keys(self, ip, operation, user_id):
        group = OPERATION_GROUPS[operation]
        keys = [("global", ip)]
        if group == "login":
            keys.append(("login", ip))
        elif user_id is not None:
            keys.append((group, user_id))
        return keys

    def _prune(self, now):
        # Drop inactive keys too, so rotating IPs do not grow memory forever.
        for key, timestamps in list(self._buckets.items()):
            while timestamps and timestamps[0] <= now - WINDOW_NS:
                timestamps.popleft()
            if not timestamps:
                del self._buckets[key]

    def _check(self, keys, now):
        wait = 0
        for key in keys:
            timestamps = self._buckets.get(key, ())
            if len(timestamps) >= LIMITS[key[0]]:
                wait = max(wait, timestamps[0] + WINDOW_NS - now)
        if wait:
            raise Problem("RATE_LIMITED", retry_after=(wait + 999_999_999) // 1_000_000_000)

    def _commit(self, updated):
        self._buckets = updated

    def _evaluate(self, ip, operation, user_id, commit):
        with self._lock:
            if self._unavailable:
                raise Problem("ABUSE_CONTROL_UNAVAILABLE")
            try:
                now = self.clock.monotonic_ns()
                self._prune(now)
                keys = self._keys(ip, operation, user_id)
                self._check(keys, now)
                if commit:
                    # Build all changed deques before the single dictionary swap.
                    # No partially debited dictionary is visible to another request.
                    updated = self._buckets.copy()
                    for key in keys:
                        timestamps = deque(self._buckets.get(key, ()))
                        timestamps.append(now)
                        updated[key] = timestamps
                    self._commit(updated)
            except Problem:
                raise
            except Exception:  # noqa: BLE001 - Fail closed if admission accounting fails.
                self._unavailable = True
                raise Problem("ABUSE_CONTROL_UNAVAILABLE") from None

    def precheck(self, ip: str, operation: str):
        self._evaluate(ip, operation, None, False)

    def admit(self, ip: str, operation: str, *, user_id: str | None = None):
        self._evaluate(ip, operation, user_id, True)

    def snapshot(self):
        """Immutable diagnostic snapshot, with no token or credential keys."""
        with self._lock:
            return {key: tuple(values) for key, values in self._buckets.items()}
