"""Scripted v2/v3 peer for backend transport checks; no device execution ledger."""

import json
import time
from datetime import UTC, datetime
from uuid import uuid4

from tests.command_contract_support import wire_validator


class CommandPeer:
    def __init__(self, host, *, clock_status="TRUSTED", alert="INACTIVE", version=2):
        self.host = host
        self.version = version
        self.socket = host.connect(subprotocols=[f"michan.gateway.v{version}"])
        self.ledger = str(uuid4())
        self.clock_status, self.alert = clock_status, alert
        self.revisions = {}
        self.syncs = {}
        self.ready = self.receive()
        assert self.ready["type"] == "connection.ready"
        assert self.ready["schema_version"] == version
        assert set(self.ready["capabilities"]) == {
            "durable-command-v1",
            "source-order-v1",
            "override-sync-v1",
            "led-alert-v1",
        }
        while len(self.syncs) < 3:
            self.handle(self.receive())

    def validate(self, frame):
        wire_validator(self.version).validate(frame)

    def close(self):
        self.socket.close()

    def receive(self):
        from decimal import Decimal

        # The independent v2 contract loader uses JSON floats; the v3
        # contract validator uses Decimal. Keep instance/schema numeric types
        # aligned without changing either wire constraint.
        frame = json.loads(
            self.socket.recv(timeout=10),
            parse_float=Decimal if self.version == 3 else float,
        )
        self.validate(frame)
        return frame

    def send(self, frame):
        frame = dict(frame, schema_version=self.version)
        self.validate(frame)
        self.socket.send(json.dumps(frame))

    def handle(self, frame):
        kind = frame["type"]
        if kind == "alarm.desired":
            self.send(
                {
                    "type": "alarm.applied",
                    "schema_version": 3,
                    "gateway_id": "test-gateway",
                    "version": frame["version"],
                    "delivery_status": "UNSUPPORTED",
                }
            )
        elif kind == "heartbeat.request":
            self.send(
                {
                    "type": "heartbeat.response",
                    "schema_version": 2,
                    "gateway_id": "test-gateway",
                    "heartbeat_id": frame["heartbeat_id"],
                }
            )
        elif kind == "control.sync":
            device = frame["device_id"]
            self.syncs[device] = frame
            self.revisions[device] = max(
                self.revisions.get(device, 0), frame["source_revision_floor"]
            )
            self.send(
                {
                    "type": "control.applied",
                    "schema_version": 2,
                    "gateway_id": "test-gateway",
                    "device_id": device,
                    "sync_id": frame["sync_id"],
                    "control_version": frame["control_version"],
                    "ledger_id": self.ledger,
                    "source_revision_floor": self.revisions[device],
                    "stored_manual_override_until": frame["manual_override_until"],
                    "clock_status": self.clock_status,
                }
            )
            if device == "led-01":
                self.revisions[device] += 1
                self.send(
                    {
                        "type": "led.alert.state",
                        "schema_version": 2,
                        "gateway_id": "test-gateway",
                        "device_id": device,
                        "ledger_id": self.ledger,
                        "sync_id": frame["sync_id"],
                        "report_sequence": 1,
                        "source_revision": self.revisions[device],
                        "state": self.alert,
                        "reasons": ["SECURITY"] if self.alert == "ACTIVE" else [],
                        "observed_at": datetime.now(UTC).isoformat(),
                        "clock_status": self.clock_status,
                    }
                )
        elif kind == "command.query":
            self.send(
                dict(
                    frame,
                    type="command.query_result",
                    lookup_status="UNRESOLVED",
                    evidence=None,
                )
            )
        else:
            assert kind == "settings.snapshot", frame

    def until(self, kind):
        deadline = time.monotonic() + 10
        while True:
            assert time.monotonic() < deadline, (
                f"Expected {kind} before overall deadline"
            )
            frame = self.receive()
            if frame["type"] == kind:
                return frame
            self.handle(frame)

    def evidence(self, execute, *, success=True):
        device = execute["device_id"]
        self.revisions[device] += 1
        now = datetime.now(UTC).isoformat()
        proof = {
            key: execute[key]
            for key in (
                "cmd_id",
                "gateway_id",
                "device_id",
                "device_sequence",
                "original_connection_id",
                "intent",
                "requested_state",
            )
        }
        proof.update(
            evidence_id=str(uuid4()),
            ledger_id=self.ledger,
            kind="MICROBIT_ACK",
            source_revision=self.revisions[device],
            outcome="APPLIED" if success else "FAILED",
            confirmed_state=execute["requested_state"] if success else None,
            error_code=None if success else "DEVICE_FAILURE",
            applied_at=now,
            gateway_ack_received_at=now,
            clock_quality="TRUSTED",
            durably_stored_at=now,
            stored_manual_override_until=execute["manual_override_until"],
        )
        self.send(
            {
                "type": "command.evidence",
                "schema_version": 2,
                "gateway_id": "test-gateway",
                "evidence": proof,
            }
        )
        return proof
