# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``python -m locus_code.engine``: the engine on standard input and output."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import warnings

from locus_code import __version__
from locus_code.engine.effort import LEVELS as EFFORT_LEVELS
from locus_code.engine.views import BYPASS, MODE_IDS


def main(argv: list[str] | None = None, *, prog: str = "python -m locus_code.engine") -> int:
    parser = argparse.ArgumentParser(
        prog=prog,
        description=(
            "The Locus Code engine, speaking the Agent Client Protocol on stdio, or on a "
            "WebSocket of this machine with --port."
        ),
    )
    parser.add_argument("--model", help="the model new sessions start on (provider:model)")
    parser.add_argument(
        "--mode", choices=[*sorted(MODE_IDS), BYPASS], help="the mode new sessions start in"
    )
    parser.add_argument(
        "--effort",
        choices=EFFORT_LEVELS,
        help="how hard the model thinks in the sessions of this run",
    )
    parser.add_argument(
        "--port",
        type=int,
        metavar="PORT",
        help=(
            "speak the protocol on a WebSocket of this machine instead of stdio, at "
            "ws://127.0.0.1:PORT/acp (0: any free port). Clients need the token in "
            "~/.locus/serve/<port>.json"
        ),
    )
    parser.add_argument(
        "--idle-exit",
        type=float,
        metavar="SECONDS",
        help="with --port: end once no client has been connected for this long",
    )
    parser.add_argument("--version", action="version", version=f"locus-code engine {__version__}")
    args = parser.parse_args(argv)
    if args.idle_exit is not None and (args.port is None or args.idle_exit <= 0):
        parser.error("--idle-exit is a number of seconds above zero, and goes with --port")

    # Standard output is the wire. Everything a person might read goes to
    # standard error, and nothing a library prints may land in the protocol.
    level = os.environ.get("LOCUS_CODE_LOG", "WARNING").upper()
    logging.basicConfig(
        stream=sys.stderr,
        level=getattr(logging, level, logging.WARNING),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    warnings.simplefilter("ignore")

    from locus_code.engine.acp_agent import serve

    options = {"model": args.model, "mode": args.mode, "effort": args.effort}
    try:
        if args.port is None:
            return asyncio.run(serve(**options))
        from locus_code.engine.acp_agent import socket as on_socket

        if not 0 <= args.port <= 65535:
            parser.error("--port is a port of this machine: 0 to 65535")
        try:
            return asyncio.run(
                on_socket.serve_socket(port=args.port, idle_exit=args.idle_exit, **options)
            )
        except on_socket.Unavailable as exc:
            print(f"locus acp: {exc}", file=sys.stderr)
            return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
