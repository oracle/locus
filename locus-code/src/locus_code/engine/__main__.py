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
        description="The Locus Code engine, speaking the Agent Client Protocol on stdio.",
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
    parser.add_argument("--version", action="version", version=f"locus-code engine {__version__}")
    args = parser.parse_args(argv)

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

    try:
        return asyncio.run(serve(model=args.model, mode=args.mode, effort=args.effort))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
