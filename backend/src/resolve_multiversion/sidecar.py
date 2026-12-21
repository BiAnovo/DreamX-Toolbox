from __future__ import annotations

import argparse
import os
from collections.abc import Sequence


SERVICE_HOST = "127.0.0.1"


def configure_environment(*, port: int) -> None:
    """Set desktop-safe defaults before the API module creates its process state."""
    if not 1 <= port <= 65535:
        raise ValueError("port must be an integer from 1 to 65535")
    os.environ.setdefault("RESOLVE_MV_BRIDGE", "resolve")
    os.environ["RESOLVE_MV_PORT"] = str(port)


def run(*, port: int) -> None:
    configure_environment(port=port)
    import uvicorn
    from .api import app

    uvicorn.run(app, host=SERVICE_HOST, port=port, log_level="warning", access_log=False, reload=False, workers=1)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Resolve Multi-Version embedded Electron sidecar.")
    parser.add_argument("--port", required=True, type=int, help="Local loopback port assigned by Electron.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    run(port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
