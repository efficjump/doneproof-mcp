"""Command-line entrypoint."""

from __future__ import annotations

import argparse
import os
from collections.abc import Sequence

from doneproof_mcp.server import create_server


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run DoneProof MCP")
    parser.add_argument("--transport", choices=("stdio", "streamable-http"), default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8767)
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        raise SystemExit("--port must be between 1 and 65535")
    if (
        args.transport == "streamable-http"
        and args.host not in {"127.0.0.1", "::1", "localhost"}
        and os.getenv("DONEPROOF_ALLOW_NETWORK_BIND") != "1"
    ):
        raise SystemExit("non-loopback binding requires DONEPROOF_ALLOW_NETWORK_BIND=1")
    create_server(host=args.host, port=args.port).run(transport=args.transport)


if __name__ == "__main__":
    main()
