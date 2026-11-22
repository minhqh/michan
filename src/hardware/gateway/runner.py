"""Process entry point for the Mi-chan IoT gateway."""

import argparse
import asyncio
import logging
import signal

try:
    from .config import GatewayConfig
    from .serial_link import SerialLink
    from .service import GatewayService
except ImportError:  # pragma: no cover
    from config import GatewayConfig
    from serial_link import SerialLink
    from service import GatewayService

log = logging.getLogger("michan.gateway")


def build_parser():
    parser = argparse.ArgumentParser(description="Mi-chan gateway (michan.gateway.v3)")
    parser.add_argument("--ws-url", dest="ws_url")
    parser.add_argument("--gateway-id", dest="gateway_id")
    parser.add_argument("--serial-port", dest="serial_port")
    parser.add_argument("--baudrate", dest="baudrate", type=int)
    parser.add_argument("--db", dest="db_path")
    parser.add_argument("--log-level", default="INFO")
    parser.add_argument(
        "--simulate",
        action="store_true",
        help="run the gateway against the in-memory Virtual Yolo:Bit",
    )
    return parser


def config_from_args(args):
    overrides = {}
    for name in ("ws_url", "gateway_id", "serial_port", "baudrate", "db_path"):
        value = getattr(args, name)
        if value is not None:
            overrides[name] = value
    return GatewayConfig.from_env(**overrides)


async def run_gateway(config, simulate=False):
    simulator = None
    if simulate:
        from simulator.virtual_serial import VirtualSerialLink
        from simulator.virtual_yolobit import VirtualYoloBit

        link = VirtualSerialLink()
        yolo = VirtualYoloBit(link.device)
        yolo.start()
        simulator = (link, yolo)
        service = GatewayService(
            config, serial_link=SerialLink(transport=link.gateway)
        )
    else:
        service = GatewayService(config)

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, service.request_stop)
        except NotImplementedError:  # pragma: no cover - non-POSIX
            pass

    try:
        await service.run()
    finally:
        if simulator is not None:
            link, yolo = simulator
            yolo.stop()
            link.close()


def main(argv=None):
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=getattr(logging, str(args.log_level).upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    asyncio.run(run_gateway(config_from_args(args), simulate=args.simulate))


if __name__ == "__main__":
    main()
