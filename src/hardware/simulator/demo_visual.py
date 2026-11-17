"""Visual step-by-step hardware & gateway v3 simulation demo.

Run from ``src/hardware``::

    python3 -m simulator.demo_visual

This script wires together:
1. A real Linux pseudo-terminal pair (``/dev/pts/X``) via ``open_pty_pair()``
   (falling back to ``VirtualSerialLink`` if pty is unavailable).
2. ``VirtualYoloBit`` running ``FirmwareController`` + ``MockHAL`` (DHT20, LDR,
   Ultrasonic door sensor, Fan PWM, SG90 Servo, 4x RGB NeoPixel, 16x2 LCD,
   Buzzer).
3. ``GatewayService`` with a real SQLite ``ledger.db`` speaking
   ``michan.gateway.v3`` (``schema_version: 3``).
4. ``MockBackendV3`` acting as the FastAPI Backend WebSocket server.
"""

import asyncio
import json
import tempfile
from pathlib import Path

from gateway.serial_link import SerialLink
from gateway.service import GatewayService
from gateway.storage import DurableStorage
from simulator.mock_backend_v3 import MockBackendV3
from simulator.virtual_serial import VirtualSerialLink, open_pty_pair
from simulator.virtual_yolobit import VirtualYoloBit
from tests.support import test_config, wait_until


def _render_state(title, yolo, storage, arbiter):
    hal = yolo.hal
    line1, line2 = hal.lcd_lines
    led_r, led_g, led_b = hal.led_color
    fan_str = f"ON ({int(hal.fan_duty * 100)}% PWM)" if hal.fan_on else "OFF (0% PWM)"
    servo_str = (
        f"OPEN ({hal.servo_angle}°)"
        if hal.servo_open
        else f"CLOSED ({hal.servo_angle}°)"
    )
    alarm_active = yolo.controller.sound and "SECURITY" in yolo.controller.reasons
    buzzer_str = (
        "PULSING 2200Hz (ALARM ACTIVE)"
        if alarm_active
        else ("BEEPING" if hal.buzzer_on else "SILENT")
    )
    print(f"\n{'=' * 68}")
    print(f"  {title}")
    print(f"{'=' * 68}")
    print("  +------------------+   [Yolo:Home Kit Physical State]")
    print(f"  | {line1} |   * DHT20      : {hal.temperature:.1f}°C, {hal.humidity:.0f}% (ok={hal.dht_ok})")
    print(f"  | {line2} |   * Light (LDR): {hal.light} raw (0..1023)")
    print(
        f"  +------------------+   * Ultrasonic : {hal.distance_cm:.1f} cm (door_open={yolo.controller.door_open})"
    )
    print("       LCD 16x2 (I2C)    * Mini Fan   : {}".format(fan_str))
    print("                         * SG90 Servo : {}".format(servo_str))
    print(
        f"                         * 4x RGB LED : RGB({led_r}, {led_g}, {led_b}) | Arbiter={arbiter.state} {arbiter.reasons}"
    )
    print("                         * Buzzer     : {}".format(buzzer_str))
    print(
        f"                         * SQLite DB  : ledger_id={storage.ledger_id[:8]}... | commands={storage.stats()['commands']}"
    )


async def run_visual_demo():
    with tempfile.TemporaryDirectory(prefix="michan-hw-demo-") as tmp:
        db_path = Path(tmp) / "ledger.db"
        try:
            gw_transport, dev_transport, pty_path = open_pty_pair()
            serial_desc = f"Linux PTY ({pty_path})"
            close_all = lambda: (gw_transport.close(), dev_transport.close())
        except Exception:
            link = VirtualSerialLink()
            gw_transport, dev_transport = link.gateway, link.device
            serial_desc = "In-Memory Virtual Serial"
            close_all = link.close

        yolo = VirtualYoloBit(
            dev_transport, telemetry_period=0.25, sample_period=0.05
        )
        yolo.start()

        backend = MockBackendV3()
        await backend.start()

        config = test_config(backend.url, db_path, led_refresh_interval=1.0)
        storage = DurableStorage(db_path)
        service = GatewayService(
            config, storage, SerialLink(transport=gw_transport)
        )
        await service.start()
        await backend.wait_connected()

        try:
            print("Khoi tao thanh cong he thong mo phong Mi-chan Hardware (v3)!")
            print(f"  - WebSocket Backend : {backend.url} (subprotocol: michan.gateway.v3)")
            print(f"  - Serial Transport  : {serial_desc} @ 115200 8N1 (JSON + CRC8)")
            print(f"  - Durable SQLite DB : {db_path}")

            # Step 1: Handshake, Settings & Control Sync
            await backend.send_settings(version=1, mode="Auto", threshold=32.0)
            await backend.wait_for("settings.applied")
            for dev in ("fan-01", "servo-01", "led-01"):
                await backend.send_control_sync(dev)
                await backend.wait_for(
                    "control.applied", predicate=lambda f, d=dev: f["device_id"] == d
                )
            await backend.wait_for("led.alert.state")
            await backend.wait_for_telemetry(3, timeout=3.0)
            _render_state(
                "BUOC 1: Khoi dong, Dong bo Settings/Control & Doc Cam bien ban dau",
                yolo,
                storage,
                service.arbiter,
            )

            # Step 2: Turn ON Fan & Open Servo Door via Backend Command
            fan_cmd = await backend.send_command(
                "fan-01", "ON", intent="TURN_ON_FAN", command_source="VOICE"
            )
            fan_ev = (
                await backend.wait_for(
                    "command.evidence",
                    predicate=lambda f: f["evidence"]["cmd_id"] == fan_cmd,
                )
            )["evidence"]
            await backend.send_receipt(fan_cmd, fan_ev["evidence_id"], "ACCEPTED")

            servo_cmd = await backend.send_command(
                "servo-01", "OPEN", intent="OPEN_DOOR", command_source="UI_BUTTON"
            )
            servo_ev = (
                await backend.wait_for(
                    "command.evidence",
                    predicate=lambda f: f["evidence"]["cmd_id"] == servo_cmd,
                )
            )["evidence"]
            await backend.send_receipt(servo_cmd, servo_ev["evidence_id"], "ACCEPTED")

            _render_state(
                "BUOC 2: Dieu khien Quat (ON) va Chot cua SG90 (OPEN) + Nhan ACK goc",
                yolo,
                storage,
                service.arbiter,
            )
            print(
                "  -> Evidence (fan-01):",
                json.dumps(
                    {
                        "cmd_id": fan_ev["cmd_id"],
                        "kind": fan_ev["kind"],
                        "outcome": fan_ev["outcome"],
                        "confirmed_state": fan_ev["confirmed_state"],
                        "source_revision": fan_ev["source_revision"],
                    }
                ),
            )

            # Step 3: Ultrasonic detects door opened (> 15cm) + Security Alarm
            yolo.hal.set_sensors(distance_cm=28.5)
            await wait_until(lambda: yolo.controller.door_open == 1, timeout=2.0)
            await backend.send_alarm(version=1, security=True, sound_requested=True)
            await backend.wait_for("alarm.applied")
            await backend.wait_for(
                "led.alert.state", predicate=lambda f: f["state"] == "ACTIVE"
            )
            await wait_until(
                lambda: yolo.hal.lcd_lines[0].startswith("! CANH BAO"), timeout=2.0
            )

            # Try sending normal LED command while alert is ACTIVE -> Refused!
            blocked_cmd = await backend.send_command(
                "led-01", "ON", intent="TURN_ON_LIGHT"
            )
            blocked_ev = (
                await backend.wait_for(
                    "command.evidence",
                    predicate=lambda f: f["evidence"]["cmd_id"] == blocked_cmd,
                )
            )["evidence"]

            _render_state(
                "BUOC 3: Mo cua (Sieu am 28.5cm) -> Kich hoat Canh bao An ninh & Chan lenh LED thuong",
                yolo,
                storage,
                service.arbiter,
            )
            print(
                "  -> Lenh LED thuong bi chan tai Gateway:",
                json.dumps(
                    {
                        "kind": blocked_ev["kind"],
                        "outcome": blocked_ev["outcome"],
                        "error_code": blocked_ev["error_code"],
                    }
                ),
            )

            # Step 4: Clear Alarm, Turn Fan OFF, Simulate Disconnect & Offline Auto
            yolo.hal.set_sensors(distance_cm=6.0)
            await wait_until(lambda: yolo.controller.door_open == 0, timeout=2.0)
            await backend.send_alarm(version=2, security=False, sound_requested=False)
            await backend.wait_for(
                "alarm.applied", predicate=lambda f: f["version"] == 2
            )
            off_cmd = await backend.send_command(
                "fan-01",
                "OFF",
                intent="TURN_OFF_FAN",
                command_source="TEMP_RULE",
                manual_override_until=None,
                auto_lock=False,
            )
            await backend.wait_for(
                "command.evidence",
                predicate=lambda f: f["evidence"]["cmd_id"] == off_cmd,
            )

            # Disconnect backend & raise temperature to 35.5C in Offline Auto mode
            await backend.stop()
            await wait_until(lambda: service.arbiter.disconnected, timeout=3.0)
            yolo.hal.set_sensors(temperature=35.5, humidity=65.0)
            await wait_until(lambda: yolo.hal.fan_on is True, timeout=2.0)

            _render_state(
                "BUOC 4: Mat ket noi Backend (Offline Mode) + Nhiet do 35.5C > 32C -> Tu dong bat Quat",
                yolo,
                storage,
                service.arbiter,
            )
            print(f"\n{'=' * 68}")
            print("  HOAN TAT DEMO! Toan bo luong Phan cung + Gateway v3 hoat dong chinh xac.")
            print(f"{'=' * 68}\n")

        finally:
            yolo.stop()
            await service.stop(close_storage=True)
            await backend.stop()
            close_all()


if __name__ == "__main__":
    asyncio.run(run_visual_demo())
