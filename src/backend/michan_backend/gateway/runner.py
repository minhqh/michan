"""Supported single-instance deployment entry point (no reload)."""
import argparse
from typing import Any

import uvicorn

from michan_backend.common.config import Settings


def options(settings: Settings, *, host: str = "127.0.0.1", port: int = 8000) -> dict[str, Any]:
    """Build the supported single-worker Uvicorn transport and trusted-proxy settings."""
    return {
        "app": "michan_backend.main:create_app",
        "factory": True,
        "host": host,
        "port": port,
        "workers": 1,
        "reload": False,
        "ws": "websockets",
        "ws_max_size": 16384,
        "ws_max_queue": 16,
        "ws_per_message_deflate": False,
        "ws_ping_interval": None,
        "ws_ping_timeout": None,
        "access_log": False,
        "proxy_headers": bool(settings.forwarded_allow_ips),
        "forwarded_allow_ips": settings.forwarded_allow_ips
    }


def main() -> None:
    """Parse local bind options and launch the backend through its application factory."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    uvicorn.run(**options(Settings(), host=args.host, port=args.port))


if __name__ == "__main__":
    main()
