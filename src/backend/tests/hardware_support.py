"""Real backend / unmodified hardware process harness with isolated persistence."""

import json
import os
import queue
import socket
import subprocess
import threading
import time
from pathlib import Path
from uuid import uuid4

import pytest

from tests.gateway_transport_support import HIDDEN, GatewayHost
from tests.integration.test_core_transport import eventually

HARDWARE = Path(__file__).resolve().parents[2] / "hardware"
PROCESS = Path(__file__).with_name("hardware_process.py")


class HardwareProcess:
    def __init__(self, host, directory):
        default = HARDWARE / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        self.python = Path(os.environ.get("HARDWARE_PYTHON", default))
        assert self.python.is_file(), "Create hardware's separate environment or set HARDWARE_PYTHON"
        self.host, self.directory = host, directory
        self.process = None
        self.ledger = directory / "hardware-ledger.db"
        self.env = {**os.environ, "GATEWAY_ID": "test-gateway",
                    "GATEWAY_CREDENTIAL": host.credential, "MICHAN_WS_URL": host.ws_url,
                    "MICHAN_GATEWAY_DB": str(self.ledger), "PYTHONDONTWRITEBYTECODE": "1"}
        # Reserve a separate non-listening port to simulate network loss deterministically.
        self.unreachable = socket.socket()
        self.unreachable.bind(("127.0.0.1", 0))
        self.unreachable_url = f"ws://127.0.0.1:{self.unreachable.getsockname()[1]}/ws/v1/gateway"

    def start(self, *, main=False):
        self.env["MICHAN_WS_URL"] = self.host.ws_url
        self.log = (self.directory / "hardware.log").open("a", encoding="utf-8")
        self.process = subprocess.Popen(
            [str(self.python), "-B", str(PROCESS), *(["--main"] if main else [])],
            cwd=self.directory, env=self.env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log,
            text=True, encoding="utf-8", creationflags=HIDDEN,
        )
        self.replies = queue.Queue()

        def read():
            for line in self.process.stdout:
                self.replies.put(json.loads(line))

        self.reader = threading.Thread(target=read, daemon=True)
        self.reader.start()
        if not main:
            self.wait(lambda s: s["connected"] and s["settings"] is not None)
        return self

    def command(self, action, **values):
        assert self.process.poll() is None, "Hardware process exited; inspect sanitized hardware.log"
        self.process.stdin.write(json.dumps({"action": action, **values}) + "\n")
        self.process.stdin.flush()
        return self.replies.get(timeout=15)

    def snapshot(self):
        value = self.command("snapshot")
        assert not value["firmware_error"]
        return value

    def wait(self, predicate, seconds=15):
        return eventually(self.snapshot, predicate, seconds=seconds)

    def offline(self):
        self.command("offline", unreachable_url=self.unreachable_url)
        return self.wait(lambda s: not s["connected"] and "DISCONNECT" in s["firmware"]["reasons"])

    def online(self):
        self.command("online", url=self.host.ws_url)
        return self.wait(lambda s: s["connected"] and "DISCONNECT" not in s["firmware"]["reasons"])

    def stop(self, *, crash=False):
        if self.process is None:
            return
        try:
            if self.process.poll() is None:
                self.command("crash" if crash else "stop")
                self.process.wait(timeout=10)
                if crash:
                    assert self.process.returncode == 97, "Crash injection did not exit abruptly"
        finally:
            if self.process.poll() is None:
                self.kill_owned_process()
                self.process.wait(timeout=10)
            self.process.stdin.close()
            self.reader.join(5)
            self.process.stdout.close()
            self.log.close()
            self.process = None

    def kill_owned_process(self):
        """Reap a Windows venv redirector and its owned interpreter, never other PIDs."""
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(self.process.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=HIDDEN, check=True, timeout=10)
        else:
            self.process.kill()

    def close(self):
        try:
            self.stop()
        finally:
            self.unreachable.close()


class Integration:
    def __init__(self, host, hardware):
        self.host, self.hardware = host, hardware
        self.headers = host.login()

    def get(self, path):
        response = self.host.http.get("/api/v1/" + path, headers=self.headers)
        assert response.status_code == 200, response.text
        return response.json()

    def ready(self):
        eventually(lambda: self.get("system-settings"),
                   lambda s: s["gateway_sync"]["status"] == "SYNCED")
        eventually(lambda: self.get("alerts"), lambda a: a["alarm_output"] is not None
                   and a["alarm_output"]["delivery_status"] == "SIMULATED")
        eventually(lambda: self.get("devices"), lambda d: all(
            item["led_alert"]["state"] == "INACTIVE" for item in d["items"] if item["type"] == "LED"))

    def settings(self, **values):
        current = self.get("system-settings")
        result = self.host.http.patch("/api/v1/system-settings", headers=self.headers,
            json={"expected_version": current["settings_version"], **values})
        assert result.status_code == 200, result.text
        version = result.json()["gateway_sync"]["desired_gateway_version"]
        self.hardware.wait(lambda s: s["settings"]["version"] == version)
        return result.json()

    def submit(self, device, target, request_id=None):
        body = {"client_request_id": request_id or str(uuid4()),
                "device_id": device, "requested_state": target}
        return self.host.http.post("/api/v1/commands", headers=self.headers, json=body)

    def outcome(self, cmd_id, status="SUCCEEDED", seconds=15):
        return eventually(lambda: self.get("commands/" + cmd_id),
                          lambda c: c["executed_status"] == status, seconds=seconds)

    def execute(self, device, target):
        response = self.submit(device, target)
        assert response.status_code == 202, response.text
        return self.outcome(response.json()["cmd_id"])

    def quiet(self, seconds=1.2):
        # Observe a whole telemetry period; don't poll HTTP beyond production quotas.
        time.sleep(seconds)

    def unlocked_fan_off(self):
        """Seed an OFF observation through real execution, with an explicit mock AI proposal.

        Confirmation with override disabled avoids aging/rewriting locks or evidence.
        The proposal provider is mocked; admission, wire, ACK and firmware are real.
        """
        from tests.recommender_support import item, response

        self.settings(confirm_override_enabled=False)
        proposal = item("ACTION_SCENARIO", intent="TURN_OFF_FAN")
        proposal["actions"][1] = {"device_id": "servo-01", "intent": "CLOSE_DOOR",
                                   "action_key": "servo-01:CLOSE_DOOR"}
        self.host.command("recommendation", payload=response(proposal))
        suggestion = self.get("suggestions")["items"][0]
        answer = self.host.http.post("/api/v1/suggestions/" + suggestion["suggestion_id"] + "/decision",
                                    headers=self.headers, json={"decision": "CONFIRM"})
        assert answer.status_code == 200, answer.text
        for command in answer.json()["commands"]:
            result = self.outcome(command["cmd_id"])
            assert result["override_at_accept"] is None
        assert self.hardware.snapshot()["controls"]["fan-01"]["manual_override_until"] is None
        return answer.json()


@pytest.fixture
def real_hardware(dashboard, database_settings, db_engine, tmp_path):
    host = GatewayHost(database_settings, db_engine, tmp_path)
    host.env.update(NLP_URL="", RECOMMEND_URL="", AI_CREDENTIAL="")
    hardware = None
    try:
        host.start()
        hardware = HardwareProcess(host, tmp_path)
        hardware.start()
        integration = Integration(host, hardware)
        integration.ready()
        yield integration
    finally:
        try:
            if hardware is not None:
                hardware.close()
        finally:
            host.stop()
