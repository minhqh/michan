"""Shared helpers for the hardware test suite (no pytest-asyncio needed)."""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from gateway.config import GatewayConfig
from gateway.serial_link import SerialLink
from gateway.service import GatewayService
from gateway.storage import DurableStorage
from simulator.mock_backend_v3 import MockBackendV3
from simulator.virtual_serial import VirtualSerialLink
from simulator.virtual_yolobit import VirtualYoloBit


def test_config(ws_url, db_path, **overrides):
    values = dict(
        ws_url=ws_url,
        db_path=str(db_path),
        gateway_id="gateway-01",
        reconnect_max_seconds=0.05,
        reconnect_reset_after=1.0,
        connect_timeout=2.0,
        handshake_timeout=2.0,
        heartbeat_timeout=10.0,
        telemetry_rate_per_s=1000.0,
        control_rate_per_s=1000.0,
        telemetry_retry_interval=0.1,
        telemetry_retry_floor=0.05,
        serial_ack_timeout=1.0,
        led_refresh_interval=0.5,
    )
    values.update(overrides)
    return GatewayConfig(**values)


class Harness:
    def __init__(self, backend, yolo, link, storage, service, config):
        self.backend = backend
        self.yolo = yolo
        self.link = link
        self.storage = storage
        self.service = service
        self.config = config
        self.hal = yolo.hal

    async def stop(self):
        if self.yolo is not None:
            self.yolo.stop()
        if self.service is not None:
            await self.service.stop(close_storage=False)
        if self.backend is not None:
            await self.backend.stop()
        if self.link is not None:
            self.link.close()
        if self.storage is not None:
            self.storage.close()


@asynccontextmanager
async def gateway_harness(
    tmp_path,
    telemetry_period=0.15,
    sample_period=0.05,
    auto_telemetry_result=True,
    **overrides,
):
    db_path = Path(tmp_path) / "ledger.db"
    link = VirtualSerialLink()
    yolo = VirtualYoloBit(
        link.device, telemetry_period=telemetry_period, sample_period=sample_period
    )
    yolo.start()
    backend = MockBackendV3()
    backend.auto_telemetry_result = auto_telemetry_result
    await backend.start()
    config = test_config(backend.url, db_path, **overrides)
    storage = DurableStorage(db_path)
    service = GatewayService(config, storage, SerialLink(transport=link.gateway))
    await service.start()
    await backend.wait_connected()
    harness = Harness(backend, yolo, link, storage, service, config)
    try:
        yield harness
    finally:
        await harness.stop()


async def wait_until(predicate, timeout=5.0, interval=0.01):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + float(timeout)
    while True:
        value = predicate()
        if value:
            return value
        remaining = deadline - loop.time()
        if remaining <= 0:
            raise asyncio.TimeoutError("condition not met before timeout")
        await asyncio.sleep(min(interval, remaining))
