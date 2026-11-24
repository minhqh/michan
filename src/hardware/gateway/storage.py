"""Durable SQLite state for the Mi-chan gateway.

The ledger is deliberately append-only for commands: evidence and receipts are
never deleted because ``command.query`` must be answerable after restarts.
"""

import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager

try:
    from . import models
except ImportError:  # pragma: no cover
    import models


SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    version INTEGER NOT NULL,
    automation_mode TEXT NOT NULL,
    temperature_threshold REAL NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS device_control_state (
    device_id TEXT PRIMARY KEY,
    source_revision INTEGER NOT NULL DEFAULT 0,
    control_version INTEGER NOT NULL DEFAULT 0,
    manual_override_until TEXT,
    last_sync_id TEXT,
    confirmed_state TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS alarm_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    version INTEGER NOT NULL,
    security INTEGER NOT NULL,
    sound_requested INTEGER NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS command_ledger (
    cmd_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    device_sequence INTEGER NOT NULL,
    intent TEXT NOT NULL,
    requested_state TEXT NOT NULL,
    accepted_at TEXT NOT NULL,
    dispatch_started_at TEXT NOT NULL,
    execute_before TEXT NOT NULL,
    manual_override_until TEXT,
    original_connection_id TEXT NOT NULL,
    command_source TEXT NOT NULL,
    source_revision INTEGER,
    status TEXT NOT NULL,
    evidence_json TEXT,
    receipt_status TEXT,
    result_version INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS telemetry_buffer (
    event_id TEXT PRIMARY KEY,
    sensor_id TEXT NOT NULL,
    measured_at TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING',
    attempts INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    first_sent_at REAL,
    last_sent_at REAL,
    next_retry_at REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS led_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    sync_id TEXT,
    report_sequence INTEGER NOT NULL DEFAULT 0,
    source_revision INTEGER NOT NULL DEFAULT 0,
    state TEXT NOT NULL DEFAULT 'INACTIVE',
    reasons TEXT NOT NULL DEFAULT '[]',
    observed_at TEXT NOT NULL
);
"""


def _max_timestamp(left, right):
    if left is None:
        return right
    if right is None:
        return left
    try:
        left_dt = models.parse_timestamp(left)
        right_dt = models.parse_timestamp(right)
    except models.ProtocolError:
        return max(left, right)
    return left if left_dt >= right_dt else right


class DurableStorage:
    def __init__(self, path):
        self.path = str(path)
        self._lock = threading.RLock()
        self._closed = False
        self._conn = sqlite3.connect(
            self.path, check_same_thread=False, isolation_level=None
        )
        self._conn.row_factory = sqlite3.Row
        self._configure()
        self._init_schema()
        self.ledger_id = self._get_or_create_meta("ledger_id", str(uuid.uuid4()))

    # ------------------------------------------------------------------
    # Lifecycle / transactions
    # ------------------------------------------------------------------
    def _configure(self):
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA synchronous = FULL")
        try:
            self._conn.execute("PRAGMA journal_mode = WAL")
        except sqlite3.Error:
            pass

    def _init_schema(self):
        with self._lock:
            self._conn.executescript(SCHEMA)
            now = models.now_rfc3339()
            self._conn.execute(
                "INSERT OR IGNORE INTO led_state (id, sync_id, report_sequence, "
                "source_revision, state, reasons, observed_at) "
                "VALUES (1, NULL, 0, 0, 'INACTIVE', '[]', ?)",
                (now,),
            )
            self._conn.commit()

    @contextmanager
    def _atomic(self):
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._conn.close()

    def _get_or_create_meta(self, key, default):
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM meta WHERE key = ?", (key,)
            ).fetchone()
            if row is not None:
                return row["value"]
            self._conn.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?)", (key, str(default))
            )
            self._conn.commit()
            return str(default)

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------
    def get_settings(self):
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM settings_state WHERE id = 1"
            ).fetchone()
        if row is None:
            return None
        return {
            "version": row["version"],
            "settings": {
                "automation_mode": row["automation_mode"],
                "temperature_threshold": row["temperature_threshold"],
            },
            "updated_at": row["updated_at"],
        }

    def save_settings(self, version, settings):
        """Return applied/duplicate/conflict/stale while preserving max version."""
        models.validate_settings(settings)
        with self._lock:
            current = self.get_settings()
            if current is not None:
                if version < current["version"]:
                    return "stale"
                if version == current["version"]:
                    if current["settings"] == settings:
                        return "duplicate"
                    return "conflict"
            now = models.now_rfc3339()
            with self._atomic():
                self._conn.execute(
                    "INSERT INTO settings_state (id, version, automation_mode, "
                    "temperature_threshold, updated_at) VALUES (1, ?, ?, ?, ?) "
                    "ON CONFLICT(id) DO UPDATE SET version=excluded.version, "
                    "automation_mode=excluded.automation_mode, "
                    "temperature_threshold=excluded.temperature_threshold, "
                    "updated_at=excluded.updated_at",
                    (
                        version,
                        settings["automation_mode"],
                        float(settings["temperature_threshold"]),
                        now,
                    ),
                )
            return "applied"

    # ------------------------------------------------------------------
    # Per-device control state
    # ------------------------------------------------------------------
    def _ensure_device_locked(self, device_id, now=None):
        now = now or models.now_rfc3339()
        self._conn.execute(
            "INSERT OR IGNORE INTO device_control_state "
            "(device_id, source_revision, control_version, manual_override_until, "
            "last_sync_id, confirmed_state, updated_at) "
            "VALUES (?, 0, 0, NULL, NULL, NULL, ?)",
            (device_id, now),
        )
        return self._conn.execute(
            "SELECT * FROM device_control_state WHERE device_id = ?", (device_id,)
        ).fetchone()

    def get_device_state(self, device_id):
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM device_control_state WHERE device_id = ?", (device_id,)
            ).fetchone()
        if row is None:
            return {
                "device_id": device_id,
                "source_revision": 0,
                "control_version": 0,
                "manual_override_until": None,
                "last_sync_id": None,
                "confirmed_state": None,
            }
        return dict(row)

    def apply_control_sync(
        self,
        sync_id,
        device_id,
        control_version,
        manual_override_until,
        source_revision_floor,
        expected_ledger_id,
    ):
        with self._lock:
            if expected_ledger_id is not None and expected_ledger_id != self.ledger_id:
                raise models.LedgerMismatch(
                    "expected_ledger_id does not match the durable ledger"
                )
            now = models.now_rfc3339()
            with self._atomic():
                row = self._ensure_device_locked(device_id, now)
                new_source_revision = max(
                    int(row["source_revision"]), int(source_revision_floor)
                )
                new_lock = _max_timestamp(
                    row["manual_override_until"], manual_override_until
                )
                new_control_version = max(
                    int(row["control_version"]), int(control_version)
                )
                self._conn.execute(
                    "UPDATE device_control_state SET source_revision = ?, "
                    "control_version = ?, manual_override_until = ?, "
                    "last_sync_id = ?, updated_at = ? WHERE device_id = ?",
                    (
                        new_source_revision,
                        new_control_version,
                        new_lock,
                        sync_id,
                        now,
                        device_id,
                    ),
                )
                return {
                    "device_id": device_id,
                    "sync_id": sync_id,
                    "control_version": new_control_version,
                    "source_revision": new_source_revision,
                    "manual_override_until": new_lock,
                    "last_sync_id": sync_id,
                }

    def update_manual_override(self, device_id, until):
        if until is None:
            return self.get_device_state(device_id)["manual_override_until"]
        with self._lock:
            now = models.now_rfc3339()
            with self._atomic():
                row = self._ensure_device_locked(device_id, now)
                merged = _max_timestamp(row["manual_override_until"], until)
                self._conn.execute(
                    "UPDATE device_control_state SET manual_override_until = ?, "
                    "updated_at = ? WHERE device_id = ?",
                    (merged, now, device_id),
                )
                return merged

    def allocate_source_revision(self, device_id):
        with self._lock:
            now = models.now_rfc3339()
            with self._atomic():
                row = self._ensure_device_locked(device_id, now)
                revision = int(row["source_revision"]) + 1
                self._conn.execute(
                    "UPDATE device_control_state SET source_revision = ?, "
                    "updated_at = ? WHERE device_id = ?",
                    (revision, now, device_id),
                )
                return revision

    def set_confirmed_state(self, device_id, state):
        with self._lock:
            now = models.now_rfc3339()
            with self._atomic():
                self._ensure_device_locked(device_id, now)
                self._conn.execute(
                    "UPDATE device_control_state SET confirmed_state = ?, "
                    "updated_at = ? WHERE device_id = ?",
                    (state, now, device_id),
                )

    # ------------------------------------------------------------------
    # Alarm
    # ------------------------------------------------------------------
    def get_alarm(self):
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM alarm_state WHERE id = 1"
            ).fetchone()
        if row is None:
            return {"version": 0, "security": False, "sound_requested": False}
        return {
            "version": row["version"],
            "security": bool(row["security"]),
            "sound_requested": bool(row["sound_requested"]),
        }

    def save_alarm(self, version, security, sound_requested):
        with self._lock:
            current = self.get_alarm()
            if current["version"]:
                if version < current["version"]:
                    return "stale"
                if version == current["version"]:
                    if (
                        current["security"] == bool(security)
                        and current["sound_requested"] == bool(sound_requested)
                    ):
                        return "duplicate"
                    return "conflict"
            with self._atomic():
                self._conn.execute(
                    "INSERT INTO alarm_state (id, version, security, "
                    "sound_requested, updated_at) VALUES (1, ?, ?, ?, ?) "
                    "ON CONFLICT(id) DO UPDATE SET version=excluded.version, "
                    "security=excluded.security, "
                    "sound_requested=excluded.sound_requested, "
                    "updated_at=excluded.updated_at",
                    (
                        version,
                        int(bool(security)),
                        int(bool(sound_requested)),
                        models.now_rfc3339(),
                    ),
                )
            return "applied"

    # ------------------------------------------------------------------
    # Command ledger
    # ------------------------------------------------------------------
    def get_command(self, cmd_id):
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM command_ledger WHERE cmd_id = ?", (cmd_id,)
            ).fetchone()
        if row is None:
            return None
        record = dict(row)
        record["evidence"] = (
            json.loads(record["evidence_json"])
            if record.get("evidence_json")
            else None
        )
        return record

    def insert_command(self, record, status, evidence=None):
        with self._lock:
            now = models.now_rfc3339()
            with self._atomic():
                self._conn.execute(
                    "INSERT INTO command_ledger (cmd_id, device_id, "
                    "device_sequence, intent, requested_state, accepted_at, "
                    "dispatch_started_at, execute_before, manual_override_until, "
                    "original_connection_id, command_source, source_revision, "
                    "status, evidence_json, receipt_status, result_version, "
                    "created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?)",
                    (
                        record["cmd_id"],
                        record["device_id"],
                        int(record["device_sequence"]),
                        record["intent"],
                        record["requested_state"],
                        record["accepted_at"],
                        record["dispatch_started_at"],
                        record["execute_before"],
                        record.get("manual_override_until"),
                        record["original_connection_id"],
                        record["command_source"],
                        record.get("source_revision"),
                        status,
                        json.dumps(evidence, ensure_ascii=False)
                        if evidence is not None
                        else None,
                        now,
                        now,
                    ),
                )
            return self.get_command(record["cmd_id"])

    def save_command_evidence(self, cmd_id, evidence, status="EVIDENCE"):
        with self._lock:
            now = models.now_rfc3339()
            with self._atomic():
                self._conn.execute(
                    "UPDATE command_ledger SET status = ?, evidence_json = ?, "
                    "source_revision = ?, updated_at = ? WHERE cmd_id = ?",
                    (
                        status,
                        json.dumps(evidence, ensure_ascii=False),
                        evidence.get("source_revision"),
                        now,
                        cmd_id,
                    ),
                )
            if evidence.get("outcome") == "APPLIED" and evidence.get(
                "confirmed_state"
            ):
                state = self.get_device_state(evidence["device_id"])
                revision = evidence.get("source_revision")
                if revision is None or int(revision) >= int(
                    state.get("source_revision") or 0
                ):
                    self.set_confirmed_state(
                        evidence["device_id"], evidence["confirmed_state"]
                    )
            return self.get_command(cmd_id)

    def mark_command_receipt(self, cmd_id, disposition, result_version=None):
        with self._lock:
            with self._atomic():
                self._conn.execute(
                    "UPDATE command_ledger SET receipt_status = ?, "
                    "result_version = ?, updated_at = ? WHERE cmd_id = ?",
                    (
                        disposition,
                        result_version,
                        models.now_rfc3339(),
                        cmd_id,
                    ),
                )

    def list_unreceipted_evidence(self):
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM command_ledger "
                "WHERE status IN ('EVIDENCE', 'NEVER_FORWARDED') "
                "AND evidence_json IS NOT NULL "
                "AND receipt_status IS NULL ORDER BY created_at ASC"
            ).fetchall()
        result = []
        for row in rows:
            record = dict(row)
            if record.get("evidence_json"):
                record["evidence"] = json.loads(record["evidence_json"])
                result.append(record)
        return result

    @staticmethod
    def immutable_payload(record):
        return {
            "device_id": record["device_id"],
            "device_sequence": record["device_sequence"],
            "intent": record["intent"],
            "requested_state": record["requested_state"],
            "accepted_at": record["accepted_at"],
            "dispatch_started_at": record["dispatch_started_at"],
            "execute_before": record["execute_before"],
            "manual_override_until": record["manual_override_until"],
            "original_connection_id": record["original_connection_id"],
            "command_source": record["command_source"],
        }

    # ------------------------------------------------------------------
    # Telemetry buffer
    # ------------------------------------------------------------------
    def telemetry_count(self, status=None):
        with self._lock:
            if status is None:
                row = self._conn.execute(
                    "SELECT COUNT(*) AS n FROM telemetry_buffer"
                ).fetchone()
            else:
                row = self._conn.execute(
                    "SELECT COUNT(*) AS n FROM telemetry_buffer WHERE status = ?",
                    (status,),
                ).fetchone()
        return int(row["n"])

    def buffer_telemetry(self, event_id, sensor_id, measured_at, frame, capacity=5000):
        with self._lock:
            if self.telemetry_count() >= capacity:
                return False
            with self._atomic():
                self._conn.execute(
                    "INSERT OR IGNORE INTO telemetry_buffer (event_id, sensor_id, "
                    "measured_at, payload_json, status, attempts, created_at, "
                    "first_sent_at, last_sent_at, next_retry_at) "
                    "VALUES (?, ?, ?, ?, 'PENDING', 0, ?, NULL, NULL, 0)",
                    (
                        event_id,
                        sensor_id,
                        measured_at,
                        json.dumps(frame, ensure_ascii=False),
                        models.now_rfc3339(),
                    ),
                )
            return True

    def get_telemetry(self, event_id):
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM telemetry_buffer WHERE event_id = ?", (event_id,)
            ).fetchone()
        if row is None:
            return None
        record = dict(row)
        record["frame"] = json.loads(record["payload_json"])
        return record

    def pending_telemetry(self, now_epoch=None, limit=32):
        now_epoch = time.time() if now_epoch is None else float(now_epoch)
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM telemetry_buffer WHERE status = 'PENDING' "
                "AND next_retry_at <= ? ORDER BY measured_at ASC LIMIT ?",
                (now_epoch, int(limit)),
            ).fetchall()
        result = []
        for row in rows:
            record = dict(row)
            record["frame"] = json.loads(record["payload_json"])
            result.append(record)
        return result

    def mark_telemetry_sent(self, event_id, retry_interval, now_epoch=None):
        now_epoch = time.time() if now_epoch is None else float(now_epoch)
        with self._lock:
            with self._atomic():
                self._conn.execute(
                    "UPDATE telemetry_buffer SET attempts = attempts + 1, "
                    "first_sent_at = COALESCE(first_sent_at, ?), last_sent_at = ?, "
                    "next_retry_at = ? WHERE event_id = ?",
                    (
                        now_epoch,
                        now_epoch,
                        now_epoch + max(0.0, float(retry_interval)),
                        event_id,
                    ),
                )

    def delete_telemetry(self, event_id):
        with self._lock:
            with self._atomic():
                self._conn.execute(
                    "DELETE FROM telemetry_buffer WHERE event_id = ?", (event_id,)
                )

    def quarantine_telemetry(self, event_id):
        with self._lock:
            with self._atomic():
                self._conn.execute(
                    "UPDATE telemetry_buffer SET status = 'QUARANTINED', "
                    "next_retry_at = 0 WHERE event_id = ?",
                    (event_id,),
                )

    def set_telemetry_retry(self, event_id, retry_at_epoch):
        with self._lock:
            with self._atomic():
                self._conn.execute(
                    "UPDATE telemetry_buffer SET next_retry_at = ? WHERE event_id = ?",
                    (float(retry_at_epoch), event_id),
                )

    # ------------------------------------------------------------------
    # LED state / arbiter support
    # ------------------------------------------------------------------
    def led_snapshot(self):
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM led_state WHERE id = 1"
            ).fetchone()
        return {
            "sync_id": row["sync_id"],
            "report_sequence": int(row["report_sequence"]),
            "source_revision": int(row["source_revision"]),
            "state": row["state"],
            "reasons": json.loads(row["reasons"]),
            "observed_at": row["observed_at"],
        }

    def bind_led_sync(self, sync_id, state=None, reasons=None):
        """Bind a fresh ``control.sync`` while preserving valid LED identity.

        An LED observation keeps its own ``source_revision`` while its semantics
        are unchanged and that revision is not owned by a command. Otherwise a
        new revision above every revision known for the device is allocated so
        the observation cannot collide with command evidence on the Backend.
        """
        with self._lock:
            now = models.now_rfc3339()
            with self._atomic():
                snapshot = self.led_snapshot()
                device = self._ensure_device_locked("led-01", now)
                target_state = state if state is not None else snapshot["state"]
                target_reasons = (
                    sorted(set(reasons))
                    if reasons is not None
                    else list(snapshot["reasons"])
                )
                led_rev = int(snapshot["source_revision"])
                dev_rev = int(device["source_revision"])
                has_command_collision = (
                    self._conn.execute(
                        "SELECT 1 FROM command_ledger "
                        "WHERE device_id = 'led-01' AND ("
                        "source_revision = ? OR (evidence_json IS NOT NULL "
                        "AND json_extract(evidence_json, '$.source_revision') = ?)"
                        ") LIMIT 1",
                        (led_rev, led_rev),
                    ).fetchone()
                    is not None
                )
                same_semantics = (
                    target_state == snapshot["state"]
                    and target_reasons == snapshot["reasons"]
                )
                if led_rev >= 1 and same_semantics and not has_command_collision:
                    revision = led_rev
                    new_dev_rev = max(dev_rev, led_rev)
                elif led_rev <= 0 and dev_rev == 0:
                    revision = 1
                    new_dev_rev = 1
                else:
                    revision = max(dev_rev, led_rev) + 1
                    new_dev_rev = revision
                observed = models.strict_ts_now_after(snapshot["observed_at"])
                self._conn.execute(
                    "UPDATE device_control_state SET source_revision = ?, "
                    "updated_at = ? WHERE device_id = 'led-01'",
                    (new_dev_rev, now),
                )
                self._conn.execute(
                    "UPDATE led_state SET sync_id = ?, report_sequence = 0, "
                    "source_revision = ?, state = ?, reasons = ?, observed_at = ? "
                    "WHERE id = 1",
                    (
                        sync_id,
                        revision,
                        target_state,
                        json.dumps(target_reasons, ensure_ascii=False),
                        observed,
                    ),
                )
            return self.led_snapshot()

    def advance_led_report(self, state, reasons, bump_revision):
        with self._lock:
            with self._atomic():
                snapshot = self.led_snapshot()
                now = models.now_rfc3339()
                device = self._ensure_device_locked("led-01", now)
                dev_rev = int(device["source_revision"])
                led_rev = int(snapshot["source_revision"])
                if bump_revision:
                    revision = max(dev_rev, led_rev) + 1
                else:
                    revision = led_rev
                new_dev_rev = revision if bump_revision else max(dev_rev, led_rev)
                observed = models.strict_ts_now_after(snapshot["observed_at"])
                sequence = int(snapshot["report_sequence"]) + 1
                self._conn.execute(
                    "UPDATE device_control_state SET source_revision = ?, "
                    "updated_at = ? WHERE device_id = 'led-01'",
                    (new_dev_rev, now),
                )
                self._conn.execute(
                    "UPDATE led_state SET report_sequence = ?, source_revision = ?, "
                    "state = ?, reasons = ?, observed_at = ? WHERE id = 1",
                    (
                        sequence,
                        revision,
                        state,
                        json.dumps(sorted(set(reasons)), ensure_ascii=False),
                        observed,
                    ),
                )
            return self.led_snapshot()

    # ------------------------------------------------------------------
    # Diagnostics
    # ------------------------------------------------------------------
    def stats(self):
        with self._lock:
            commands = self._conn.execute(
                "SELECT COUNT(*) AS n FROM command_ledger"
            ).fetchone()["n"]
        return {
            "ledger_id": self.ledger_id,
            "commands": int(commands),
            "telemetry": self.telemetry_count(),
        }


# Alias kept for callers that prefer the shorter name.
Storage = DurableStorage
