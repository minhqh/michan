"""Private test IPC around the unchanged hardware simulator, in its own environment.

The serial tap only observes bytes or holds original ACK/command bytes for fault tests.
It never rewrites a frame, supplies evidence, or replaces Gateway/firmware logic.
"""

import asyncio
import json
import logging
import os
import runpy
import signal
import sys
import threading
from pathlib import Path

HARDWARE = Path(__file__).resolve().parents[2] / "hardware"
sys.path.insert(0, str(HARDWARE))

from firmware.serial_protocol import decode_frame
from gateway.config import GatewayConfig
from gateway.serial_link import SerialLink
from gateway.service import GatewayService
from simulator.virtual_serial import VirtualSerialLink
from simulator.virtual_yolobit import VirtualYoloBit


class SerialTap:
    def __init__(self, transport):
        self.transport = transport
        self.lock = threading.Lock()
        self.hold_acks = False
        self.held = []
        self.hold_commands = False
        self.held_commands = []
        self.commands = []
        self.acks = []

    def readline(self):
        data = self.transport.readline()
        frame = decode_frame(data) if data else None
        if frame and frame.get("t") == "ack":
            with self.lock:
                self.acks.append(frame)
                if self.hold_acks:
                    self.held.append(data)
                    return b""
        return data

    def write(self, data):
        frame = decode_frame(data)
        if frame and frame.get("t") == "cmd":
            with self.lock:
                self.commands.append(frame)
                if self.hold_commands:
                    self.held_commands.append(data)
                    return None
        return self.transport.write(data)

    def close(self):
        self.transport.close()


async def main():
    logging.basicConfig(level=logging.ERROR)
    config = GatewayConfig(
        ws_url=os.environ["MICHAN_WS_URL"], gateway_id=os.environ["GATEWAY_ID"],
        credential=os.environ["GATEWAY_CREDENTIAL"], db_path=os.environ["MICHAN_GATEWAY_DB"],
        reconnect_max_seconds=0.2, led_refresh_interval=1.0, telemetry_rate_per_s=8.0,
    )
    link = VirtualSerialLink()
    tap = SerialTap(link.gateway)
    yolo = VirtualYoloBit(link.device, telemetry_period=1.0, sample_period=0.05)
    service = GatewayService(config, serial_link=SerialLink(transport=tap))
    requests = asyncio.Queue()
    loop = asyncio.get_running_loop()

    def read_requests():
        for line in sys.stdin:
            loop.call_soon_threadsafe(requests.put_nowait, json.loads(line))
        loop.call_soon_threadsafe(requests.put_nowait, {"action": "stop"})

    threading.Thread(target=read_requests, daemon=True).start()
    yolo.start()
    try:
        await service.start()
        while True:
            request = await requests.get()
            action = request["action"]
            result = {"ok": True}
            if action == "snapshot":
                with tap.lock:
                    serial = {"commands": list(tap.commands), "acks": list(tap.acks),
                              "held_acks": len(tap.held)}
                result.update(
                    connected=service.ws.connected, connection_id=service.ws.connection_id,
                    heartbeat_at=service.ws._last_heartbeat_ok,
                    subprotocol=service.ws._ws.subprotocol if service.ws._ws else None,
                    ledger_id=service.storage.ledger_id, settings=service.storage.get_settings(),
                    alarm=service.storage.get_alarm(), led=service.arbiter.current(),
                    controls={d: service.storage.get_device_state(d)
                              for d in ("fan-01", "led-01", "servo-01")},
                    pending_telemetry=service.storage.pending_telemetry(now_epoch=1e18, limit=5000),
                    serial=serial,
                    firmware={k: getattr(yolo.controller, k) for k in (
                        "fan_on", "servo_open", "led_on", "led_alert", "reasons", "sound",
                        "offline_auto", "temp_threshold", "fan_locked", "temperature")},
                    hal={k: getattr(yolo.hal, k) for k in (
                        "fan_on", "servo_open", "led_color", "buzzer_on", "apply_counts",
                        "fan_history", "servo_history", "buzzer_history", "lcd_lines")},
                    firmware_error=yolo.error is not None,
                )
            elif action == "sensors":
                yolo.hal.set_sensors(**request["values"])
            elif action == "sensor_fault":
                getattr(yolo.hal, "fail_" + request["sensor"])(request["failed"])
            elif action == "hold_acks":
                with tap.lock:
                    tap.hold_acks = request["enabled"]
            elif action == "release_acks":
                with tap.lock:
                    held, tap.held = tap.held, []
                    tap.hold_acks = False
                # Deliver the exact bytes captured from firmware; no manufactured time.
                for data in held:
                    link.device.write(data)
            elif action == "hold_commands":
                with tap.lock:
                    tap.hold_commands = request["enabled"]
            elif action == "release_commands":
                with tap.lock:
                    held, tap.held_commands = tap.held_commands, []
                    tap.hold_commands = False
                for data in held:
                    link.gateway.write(data)
            elif action == "offline":
                config.ws_url = request["unreachable_url"]
                if service.ws._ws is not None:
                    await service.ws._ws.close(code=1001)
            elif action == "online":
                config.ws_url = request["url"]
            elif action == "command_record":
                result["record"] = service.storage.get_command(request["cmd_id"])
            elif action == "crash":
                # Exit the actual interpreter, not only Windows' venv redirector.
                # Skip all cleanup to model a process crash with a volatile ACK ring.
                print(json.dumps(result), flush=True)
                os._exit(97)
            elif action == "stop":
                print(json.dumps(result), flush=True)
                break
            else:
                raise ValueError("Unknown private test action")
            print(json.dumps(result), flush=True)
    finally:
        yolo.stop()
        await service.stop(close_storage=True)
        link.close()


def run_main_cli():
    """Run the public CLI unchanged; private stdin only delivers normal Ctrl+C."""
    def stop_on_request():
        request = json.loads(sys.stdin.readline())
        assert request == {"action": "stop"}
        print(json.dumps({"ok": True}), flush=True)
        signal.raise_signal(signal.SIGINT)

    threading.Thread(target=stop_on_request, daemon=True).start()
    sys.argv = ["gateway.runner", "--simulate", "--log-level", "ERROR"]
    try:
        runpy.run_module("gateway.runner", run_name="__main__")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    # Fail before opening any persistent resource if the fixture didn't isolate it.
    assert os.environ.get("MICHAN_GATEWAY_DB")
    if sys.argv[1:] == ["--main"]:
        run_main_cli()
    else:
        asyncio.run(main())
