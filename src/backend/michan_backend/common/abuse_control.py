"""Exact rolling-window admission shared by all mounted API operations."""
from collections import deque
from threading import Lock

from .clock import Clock
from .config import Settings
from .errors import Problem

OPERATION_GROUPS = {
    "frontendEvents": "reads",
    "createVoiceCommand": "writes",
    "listSuggestions": "reads",
    "decideSuggestion": "writes",
    "listAlerts": "reads",
    "createCommand": "writes",
    "getCommand": "reads",
    "listCommandLogs": "reads",
    "login": "login",
    "getCurrentUser": "reads",
    "logout": "writes",
    "listUsers": "reads",
    "createUser": "writes",
    "changeUserRole": "writes",
    "readSystemSettings": "reads",
    "patchSystemSettings": "writes",
    "listGateways": "reads",
    "listDevices": "reads",
    "readLatestSensors": "reads",
    "listSensorLogs": "reads",
    "readSensorHistoryChart": "reads",
}
LIMITS = {
    "global": Settings.GLOBAL_IP_LIMIT,
    "login": Settings.LOGIN_IP_LIMIT,
    "reads": Settings.READ_USER_LIMIT,
    "writes": Settings.WRITE_USER_LIMIT,
}
WINDOW_NS = Settings.SPAM_WINDOW_SECONDS * 1_000_000_000


class AbuseControl:
    """Enforce process-local rolling quotas with atomic multi-bucket charging."""
    def __init__(self, clock: Clock) -> None:
        """Create empty quota buckets and an admission lock using the injected clock."""
        self.clock = clock
        self._lock = Lock()
        self._buckets: dict[tuple[str, str], deque[int]] = {}
        self._unavailable = False


    def _keys(self, ip: str, operation: str, user_id: str | None) -> list[tuple[str, str]]:
        """Select the global IP bucket and applicable login or user bucket."""
        group = OPERATION_GROUPS[operation]
        keys = [("global", ip)]
        if group == "login":
            keys.append(("login", ip))
        elif user_id is not None:
            keys.append((group, user_id))

        return keys


    def _prune(self, now: int) -> None:
        # Drop inactive keys too, so rotating IPs do not grow memory forever.
        """Discard expired timestamps and empty buckets under the admission lock."""
        for key, timestamps in list(self._buckets.items()):
            while timestamps and timestamps[0] <= now - WINDOW_NS:
                timestamps.popleft()

            if not timestamps:
                del self._buckets[key]


    def _check(self, keys: list[tuple[str, str]], now: int) -> None:
        """Raise RATE_LIMITED with the longest required wait across selected buckets."""
        wait = 0
        for key in keys:
            timestamps = self._buckets.get(key, ())
            if len(timestamps) >= LIMITS[key[0]]:
                wait = max(wait, timestamps[0] + WINDOW_NS - now)

        if wait:
            raise Problem("RATE_LIMITED", retry_after=(wait + 999_999_999) // 1_000_000_000)


    def _commit(self, updated: dict[tuple[str, str], deque[int]]) -> None:
        """Replace all updated buckets together after successful quota evaluation."""
        self._buckets = updated


    def _evaluate(self, ip: str, operation: str, user_id: str | None, commit: bool) -> None:
        """Check or charge quotas atomically; accounting failures disable admission."""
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


    def precheck(self, ip: str, operation: str) -> None:
        """Reject an exhausted IP budget before expensive authentication work."""
        self._evaluate(ip, operation, None, False)


    def admit(self, ip: str, operation: str, *, user_id: str | None = None) -> None:
        """Charge applicable IP and user budgets before role or payload validation."""
        self._evaluate(ip, operation, user_id, True)


    def snapshot(self) -> dict[tuple[str, str], tuple[int, ...]]:
        """Immutable diagnostic snapshot, with no token or credential keys."""
        with self._lock:
            return {key: tuple(values) for key, values in self._buckets.items()}
