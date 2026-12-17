# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The ``locus-code`` command.

==============================  ==============================================
``locus-code``                  the terminal interface, in this directory
``locus-code "fix the test"``   the same, starting with that prompt
``locus-code -p "..."``         one prompt, the answer printed, no interface
``locus-code acp``              the engine on stdio, for an editor to drive
``locus-code sessions``         the saved sessions of this directory
``locus-code doctor``           what is installed and what is missing
==============================  ==============================================

The interface is a Node.js program shipped inside this package; this command
finds Node, starts it, and tells it how to start the engine.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import select
import shlex
import shutil
import stat
import subprocess
import sys
from importlib import metadata
from pathlib import Path

from locus_code import __version__

MIN_NODE = 22
MODES = ("default", "accept-edits", "plan", "auto")
COMMANDS = ("acp", "sessions", "doctor")


def client_path() -> Path:
    """Where the built terminal client lives inside the package."""
    override = os.environ.get("LOCUS_CODE_CLIENT")
    if override:
        return Path(override).expanduser()
    return Path(__file__).resolve().parent / "_client" / "cli.js"


def find_node() -> tuple[str | None, int | None]:
    """The ``node`` to use and its major version, or ``(None, None)``."""
    node = os.environ.get("LOCUS_CODE_NODE") or shutil.which("node")
    if not node:
        return None, None
    try:
        done = subprocess.run(
            [node, "--version"], capture_output=True, text=True, timeout=10, check=False
        )
        major = int(done.stdout.strip().lstrip("v").split(".")[0])
    except (OSError, ValueError, subprocess.SubprocessError):
        return node, None
    return node, major


def engine_command(model: str | None, mode: str | None) -> list[str]:
    """How the client starts the engine: this interpreter, this package."""
    command = [sys.executable, "-m", "locus_code.engine"]
    if model:
        command += ["--model", model]
    if mode:
        command += ["--mode", mode]
    return command


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="locus-code",
        description="Locus Code: a coding agent in your terminal, built on the Locus SDK.",
        epilog=(
            "Commands: 'locus-code acp' runs the engine on stdio for an editor; "
            "'locus-code sessions' lists saved sessions; 'locus-code doctor' checks the install."
        ),
    )
    parser.add_argument("prompt", nargs="*", help="start with this prompt")
    parser.add_argument(
        "-p",
        "--print",
        dest="headless",
        action="store_true",
        help="run the prompt, print the answer and exit (no interface)",
    )
    parser.add_argument("-m", "--model", help="the model, as provider:model (oci:openai.gpt-4.1)")
    parser.add_argument("--mode", choices=MODES, help="the permission mode to start in")
    parser.add_argument(
        "-c",
        "--continue",
        dest="continue_last",
        action="store_true",
        help="continue the most recent session of this directory",
    )
    parser.add_argument(
        "-r",
        "--resume",
        nargs="?",
        const=True,
        default=None,
        metavar="ID",
        help="resume a saved session: choose from a list, or name its id",
    )
    parser.add_argument(
        "--output-format",
        choices=("text", "json", "stream-json"),
        default="text",
        help="with -p: what is printed (default: text)",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="with -p: do not print tool activity to standard error",
    )
    parser.add_argument("--cwd", help="work in this directory instead of the current one")
    parser.add_argument(
        "--debug", action="store_true", help="log the engine and the wire to ~/.locus/logs"
    )
    parser.add_argument("-v", "--version", action="version", version=f"locus-code {__version__}")
    return parser


#: How long a prompt given as an argument waits for piped input to start.
PIPE_WAIT_SECONDS = 3.0


def _piped_input(*, wait: bool) -> str:
    """What was piped or redirected into standard input, if anything.

    With no prompt argument the input *is* the prompt, so this reads to the
    end however long that takes (``wait``). With one, input is an optional
    attachment: a pipe that stays silent, as one inherited from a parent
    process that never writes to it does, must not hang the run.
    """
    stream = sys.stdin
    if stream is None or stream.closed or stream.isatty():
        return ""
    try:
        mode = os.fstat(stream.fileno()).st_mode
    except (OSError, ValueError):
        return ""
    if not wait:
        if not (stat.S_ISFIFO(mode) or stat.S_ISREG(mode)):
            return ""
        if stat.S_ISFIFO(mode):
            ready, _, _ = select.select([stream], [], [], PIPE_WAIT_SECONDS)
            if not ready:
                return ""
    return stream.read().strip()


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in COMMANDS:
        return _command(argv[0], argv[1:])

    args = build_parser().parse_args(argv)
    cwd = Path(args.cwd).expanduser().resolve() if args.cwd else Path.cwd()
    if not cwd.is_dir():
        print(f"locus-code: {cwd} is not a directory", file=sys.stderr)
        return 2
    prompt = " ".join(args.prompt).strip()

    if args.headless:
        piped = _piped_input(wait=not prompt)
        if piped:
            # The request first, then what it is about: `git diff | locus-code -p "review"`.
            prompt = f"{prompt}\n\n{piped}" if prompt else piped
        if not prompt:
            print(
                "locus-code: -p needs a prompt, as an argument or on standard input",
                file=sys.stderr,
            )
            return 2
        from locus_code.engine.headless import run_headless

        return asyncio.run(
            run_headless(
                prompt,
                cwd=cwd,
                model=args.model,
                mode=args.mode,
                fmt=args.output_format,
                resume=args.resume if isinstance(args.resume, str) else None,
                continue_last=args.continue_last,
                quiet=args.quiet,
            )
        )
    return _interactive(args, cwd, prompt)


def _interactive(args: argparse.Namespace, cwd: Path, prompt: str) -> int:
    client = client_path()
    if not client.is_file():
        print(
            "locus-code: the terminal client is not built into this install.\n"
            f"  expected: {client}\n"
            "  From a source checkout, build it with:\n"
            "      cd client && npm install && npm run bundle:py\n"
            '  Without it you can still run one prompt:  locus-code -p "..."',
            file=sys.stderr,
        )
        return 2
    node, major = find_node()
    if node is None:
        print(
            f"locus-code: Node.js {MIN_NODE} or newer is needed for the terminal interface and "
            "was not found on PATH.\n"
            "  Install it from https://nodejs.org, or set LOCUS_CODE_NODE to the node binary.\n"
            '  Without it you can still run one prompt:  locus-code -p "..."',
            file=sys.stderr,
        )
        return 2
    if major is not None and major < MIN_NODE:
        print(
            f"locus-code: {node} is Node.js {major}; version {MIN_NODE} or newer is needed.",
            file=sys.stderr,
        )
        return 2

    command = [node, str(client), "--engine", shlex.join(engine_command(args.model, args.mode))]
    command += ["--cwd", str(cwd)]
    if args.model:
        command += ["--model", args.model]
    if args.mode:
        command += ["--mode", args.mode]
    if args.continue_last:
        command.append("--continue")
    if args.resume is True:
        command.append("--resume")
    elif isinstance(args.resume, str):
        command += ["--resume", args.resume]
    if args.debug:
        command.append("--debug")
    if prompt:
        command += ["--", prompt]

    if os.name == "posix":
        # Become the client: the terminal, its signals and its exit code are
        # the client's own, with no parent in between.
        os.execv(node, command)
    return subprocess.call(command)


def _command(name: str, argv: list[str]) -> int:
    if name == "acp":
        from locus_code.engine.__main__ import main as engine_main

        return engine_main(argv)
    if name == "sessions":
        return _sessions(argv)
    return _doctor(argv)


def _sessions(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="locus-code sessions", description="List saved sessions.")
    parser.add_argument("--all", action="store_true", help="every project, not only this directory")
    parser.add_argument("--json", action="store_true", help="print JSON")
    args = parser.parse_args(argv)

    from locus_code.engine.store import list_sessions

    saved = list_sessions(None if args.all else Path.cwd())
    if args.json:
        # The same spelling as the result object of `-p --output-format json`.
        listed = [
            {
                "sessionId": meta.session_id,
                "cwd": meta.cwd,
                "title": meta.title,
                "model": meta.model,
                "mode": meta.mode,
                "turns": meta.turns,
                "createdAt": meta.created_at,
                "updatedAt": meta.updated_at,
                "costUsd": meta.cost_usd,
            }
            for meta in saved
        ]
        print(json.dumps(listed, indent=2))
        return 0
    if not saved:
        print("No saved sessions" + ("." if args.all else " for this directory."))
        return 0
    for meta in saved:
        where = f"  {meta.cwd}" if args.all else ""
        print(
            f"{meta.session_id[:8]}  {meta.updated_at}  {meta.turns:>3} turns  {meta.title}{where}"
        )
    print("\nResume one with:  locus-code --resume <id>")
    return 0


def _doctor(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="locus-code doctor", description="Check the install.")
    parser.parse_args(argv)
    ok = True

    def line(good: bool | None, label: str, detail: str) -> None:
        mark = "ok  " if good else ("--  " if good is None else "FAIL")
        print(f"  {mark}  {label:<18} {detail}")

    print(f"locus-code {__version__}")
    line(True, "python", f"{sys.version.split()[0]}  ({sys.executable})")
    try:
        line(True, "locus-sdk", metadata.version("locus-sdk"))
    except metadata.PackageNotFoundError:
        ok = False
        line(False, "locus-sdk", "not installed")

    node, major = find_node()
    if node is None:
        line(
            False,
            "node",
            f"not found: the interface needs Node.js {MIN_NODE}+ (-p works without it)",
        )
        ok = False
    elif major is not None and major < MIN_NODE:
        line(False, "node", f"v{major} at {node}: version {MIN_NODE}+ is needed")
        ok = False
    else:
        line(True, "node", f"v{major}  ({node})")

    client = client_path()
    if client.is_file():
        line(True, "terminal client", str(client))
    else:
        ok = False
        line(False, "terminal client", f"not built: {client}")

    from locus_code.engine import models
    from locus_code.engine.settings import load_settings, settings_files

    cwd = Path.cwd()
    settings = load_settings(cwd)
    for path in settings_files(cwd):
        line(True if str(path) in settings.sources else None, "settings", str(path))
    for problem in settings.problems:
        ok = False
        line(False, "settings", problem)
    try:
        model = models.choose_model(settings)
        details = models.info(model)
        window = (
            f"{details.context_window:,} token window"
            if details.context_window
            else "window unknown"
        )
        line(True, "model", f"{model}  ({window})")
    except models.ModelError as exc:
        ok = False
        line(False, "model", str(exc))
    print("\nEverything needed is in place." if ok else "\nSomething is missing; see FAIL above.")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
