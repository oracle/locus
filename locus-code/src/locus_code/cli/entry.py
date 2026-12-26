# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``locus``: read the arguments, then start the client, run one prompt, or run a command.

Under the name ``locus`` the Locus SDK's own subcommands are handed to the SDK first
(:func:`locus`); ``locus-code`` is :func:`main`, without the sharing.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import os
import select
import shlex
import signal
import stat
import subprocess
import sys
import threading
import warnings
from pathlib import Path
from typing import Any, TextIO

from locus_code import winconsole
from locus_code.cli.base import COMMANDS, OWN, home_problem
from locus_code.cli.doctor import _doctor
from locus_code.cli.evals import _eval
from locus_code.cli.firstrun import _first_run
from locus_code.cli.node import client_path, engine_command, interface, node_flags, node_version
from locus_code.cli.parser import build_parser
from locus_code.cli.routing import route, sdk_commands
from locus_code.cli.sessions import _sessions
from locus_code.cli.signin import _login, _logout, _nothing_connected
from locus_code.cli.upgrade import _upgrade, notice
from locus_code.cli.worktree import _worktree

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
            if sys.platform == "win32":
                return _read_once_started(stream, PIPE_WAIT_SECONDS).strip()
            ready, _, _ = select.select([stream], [], [], PIPE_WAIT_SECONDS)
            if not ready:
                return ""
    return stream.read().strip()


def _read_once_started(stream: TextIO, seconds: float) -> str:
    """All a pipe holds, when something arrives in it within ``seconds``; else nothing.

    Windows cannot be asked whether a pipe has input: ``select`` takes sockets
    only there. A thread reads instead, and this waits for its first bytes.
    The read is the system's own, below Python's buffer, so a thread left
    waiting on a silent pipe holds no lock the interpreter needs at exit.
    """
    chunks: list[bytes] = []
    started = threading.Event()

    def read() -> None:
        with contextlib.suppress(OSError, ValueError):
            while chunk := os.read(stream.fileno(), 65536):
                chunks.append(chunk)
                started.set()
        started.set()  # the end of the input, or a pipe that cannot be read

    reader = threading.Thread(target=read, name="locus-piped-input", daemon=True)
    reader.start()
    if not started.wait(seconds):
        return ""
    reader.join()
    text = b"".join(chunks).decode(stream.encoding or "utf-8", stream.errors or "strict")
    # The line ends a text stream would have translated.
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _utf8_streams() -> None:
    """On Windows, read and write UTF-8 where the stream is a pipe or a file.

    Such a stream uses the code page of the system there. An answer with a
    character outside it would end the run with an encoding error, and what
    ``git diff`` pipes in would be read as other text. The console is not
    touched by this: it takes every character as it is.
    """
    if sys.platform != "win32":
        return
    for stream, errors in ((sys.stdin, "replace"), (sys.stdout, None), (sys.stderr, None)):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        with contextlib.suppress(OSError, ValueError):
            if errors is None:
                reconfigure(encoding="utf-8")
            else:
                reconfigure(encoding="utf-8", errors=errors)


class _Refused(Exception):
    """The command line cannot be run as given. Why has been printed."""


def _folder(args: argparse.Namespace) -> Path:
    """The folder the session works in, once a session can work there."""
    try:
        cwd = Path(args.cwd).expanduser().resolve() if args.cwd else Path.cwd()
    except OSError:
        print("locus: the current directory no longer exists", file=sys.stderr)
        raise _Refused from None
    if not cwd.is_dir():
        print(f"locus: {cwd} is not a directory", file=sys.stderr)
        raise _Refused
    if not os.access(cwd, os.R_OK | os.X_OK):
        print(f"locus: {cwd} cannot be read", file=sys.stderr)
        raise _Refused
    problem = home_problem()
    if problem:
        print(
            f"locus: {problem}\n"
            "  Sessions are kept there. Set LOCUS_CODE_HOME to a folder you can write to.",
            file=sys.stderr,
        )
        raise _Refused
    return cwd


def _schema(args: argparse.Namespace) -> dict[str, Any] | None:
    """The schema the answer of a run without the interface has to fit, when one was named."""
    schema: dict[str, Any] | None = None
    if args.json_schema is not None:
        if not args.headless:
            print(
                "locus: --json-schema is for a run without the interface: add -p",
                file=sys.stderr,
            )
            raise _Refused
        from locus.tools.structured_output import SchemaError, load_schema

        try:
            schema = load_schema(args.json_schema)
        except SchemaError as exc:
            print(f"locus: --json-schema: {exc}", file=sys.stderr)
            raise _Refused from None
    return schema


def _in_worktree(args: argparse.Namespace, cwd: Path) -> tuple[Path | None, Path]:
    """The worktree made for this run, when one was asked for, and the folder to work in."""
    worktree: Path | None = None
    if args.worktree is not None:
        from locus_code.engine import worktree as worktrees

        try:
            made = worktrees.create(cwd, None if args.worktree is True else str(args.worktree))
        except worktrees.WorktreeError as exc:
            print(f"locus: {exc}", file=sys.stderr)
            raise _Refused from None
        worktree = made.path
        if not (args.headless and args.quiet):
            how = "new, on" if made.created else "on"
            where = f"{made.path} ({how} branch {made.branch})"
            print(f"Worktree {made.name}: {where}", file=sys.stderr)
            if made.note:
                print(f"  Note: {made.note}.", file=sys.stderr)
        # The same place in the project as where the person stands.
        cwd = worktrees.place(cwd, made)
    return worktree, cwd


def _first_sign_in(args: argparse.Namespace, cwd: Path) -> None:
    """On a first run, with nothing to start a session on, sign in before anything else."""
    if not args.headless and not args.model and _nothing_connected(cwd):
        # A first run: there is nothing to start a session on yet.
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            print(
                "locus: no model is connected yet. Sign in with: locus login",
                file=sys.stderr,
            )
            raise _Refused
        # Before any question: a sign-in is no use to an interface that cannot start.
        _, problem = interface()
        if problem:
            print(problem, file=sys.stderr)
            raise _Refused
        if _first_run() != 0:
            raise _Refused


def _headless(
    args: argparse.Namespace,
    cwd: Path,
    prompt: str,
    schema: dict[str, Any] | None,
    worktree: Path | None,
) -> int:
    """One prompt, the answer printed, no interface."""
    piped = _piped_input(wait=not prompt)
    # On Windows a program the session starts must not be handed this run's
    # own input: a pipe nobody writes to would hold it at its first step.
    from locus_code.engine import winstdin

    winstdin.withhold()
    if piped:
        # The request first, then what it is about: `git diff | locus -p "review"`.
        prompt = f"{prompt}\n\n{piped}" if prompt else piped
    if not prompt:
        print(
            "locus: -p needs a prompt, as an argument or on standard input",
            file=sys.stderr,
        )
        return 2
    from locus_code.engine.headless import run_headless

    # What a library logs is not part of the answer. A retry or a refusal
    # reaches the person as a notice from the session; the raw log line,
    # which can carry provider details, is for whoever asks for it.
    level = "DEBUG" if args.debug else os.environ.get("LOCUS_CODE_LOG", "ERROR").upper()
    logging.basicConfig(
        stream=sys.stderr,
        level=getattr(logging, level, logging.ERROR),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    warnings.simplefilter("ignore")
    code = asyncio.run(
        run_headless(
            prompt,
            cwd=cwd,
            model=args.model,
            mode=args.mode,
            effort=args.effort,
            fmt=args.output_format,
            resume=args.resume if isinstance(args.resume, str) else None,
            continue_last=args.continue_last,
            quiet=args.quiet,
            schema=schema,
        )
    )
    if not args.quiet and sys.stderr.isatty():
        newer = notice()
        if newer:
            print(newer, file=sys.stderr)
    if worktree is not None:
        from locus_code.engine import worktree as worktrees

        said = worktrees.finish(worktree)
        # A quiet run says only what the caller has to know: that a worktree is left.
        if not args.quiet or worktree.exists():
            for line in said:
                print(line, file=sys.stderr)
    return code


def locus(argv: list[str] | None = None) -> int:
    """The ``locus`` command: Locus Code, and the Locus SDK's own commands beside it."""
    argv = list(sys.argv[1:] if argv is None else argv)
    whose, rest = route(argv)
    if whose == "sdk":
        from locus.cli import main as sdk_main

        return int(sdk_main(rest) or 0)
    return main(rest, shared=True)


def main(argv: list[str] | None = None, *, shared: bool = False) -> int:
    """Locus Code's own command line. ``shared`` says the name is shared with the SDK."""
    argv = list(sys.argv[1:] if argv is None else argv)
    _utf8_streams()
    if argv and argv[0] == OWN:
        argv = argv[1:]
    if argv and argv[0] in COMMANDS:
        try:
            Path.cwd()
        except OSError:
            print("locus: the current directory no longer exists", file=sys.stderr)
            return 2
        return _command(argv[0], argv[1:])

    asks_help = shared and bool({"-h", "--help"} & set(argv))
    args = build_parser(sdk_commands() if asks_help else frozenset()).parse_args(argv)
    if args.dangerously_skip_permissions:
        args.mode = "bypass"
    if args.budget:
        # The engine reads it where it starts, in this process or under the interface.
        os.environ["LOCUS_CODE_BUDGET"] = args.budget
    if args.workspace:
        if args.worktree is not None:
            print(
                "locus: --worktree makes a folder on this machine, and --workspace works on "
                "another one: name one of the two",
                file=sys.stderr,
            )
            return 2
        os.environ["LOCUS_CODE_WORKSPACE"] = args.workspace
    try:
        cwd = _folder(args)
        prompt = " ".join(args.prompt).strip()
        schema = _schema(args)
        worktree, cwd = _in_worktree(args, cwd)
        _first_sign_in(args, cwd)
    except _Refused:
        return 2
    if args.headless:
        return _headless(args, cwd, prompt, schema, worktree)
    return _interactive(args, cwd, prompt, worktree)


def _interactive(
    args: argparse.Namespace, cwd: Path, prompt: str, worktree: Path | None = None
) -> int:
    node, problem = interface()
    if problem:
        print(problem, file=sys.stderr)
        return 2
    client = client_path()

    command = [node, *node_flags(node_version(node)), str(client)]
    command += ["--engine", shlex.join(engine_command(args.model, args.mode, args.effort))]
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
    newer = notice()
    if newer:
        command += ["--notice", newer]
    if worktree is not None:
        # The client runs this once the session and the engine are closed: a
        # worktree nothing was changed in is removed, another is reported.
        # With -P, like every start of this package: see engine_command.
        finish = [sys.executable, "-P", "-m", "locus_code", "worktree", "finish", str(worktree)]
        command += ["--at-exit", shlex.join(finish)]
    if prompt:
        command += ["--", prompt]

    if os.name == "posix":
        # Become the client: the terminal, its signals and its exit code are
        # the client's own, with no parent in between.
        os.execv(node, command)
    return _wait_for_client(command)


def _wait_for_client(command: list[str]) -> int:
    """Run the client and wait for it, where this process cannot become it (Windows).

    A Ctrl+C typed while the client is not reading keys is sent to both
    processes. It is the client's to answer; here it must not end the wait
    for the client's exit code with a traceback.
    """
    console = winconsole.system()
    found = {
        which: console.mode(which) if console else None
        for which in (winconsole.INPUT, winconsole.OUTPUT)
    }
    previous = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        return subprocess.call(command)
    finally:
        signal.signal(signal.SIGINT, previous)
        # Node.js tells the console to obey escape sequences and does not tell
        # it back: the shell gets the console as it was before the session.
        for which, mode in found.items():
            if console is not None and mode is not None:
                with contextlib.suppress(Exception):
                    console.set_mode(which, mode)


def _command(name: str, argv: list[str]) -> int:
    if name == "acp":
        from locus_code.engine.__main__ import main as engine_main

        return engine_main(argv, prog="locus acp")
    if name == "sessions":
        return _sessions(argv)
    if name == "login":
        return _login(argv)
    if name == "logout":
        return _logout(argv)
    if name == "worktree":
        return _worktree(argv)
    if name == "eval":
        return _eval(argv)
    if name == "upgrade":
        return _upgrade(argv)
    return _doctor(argv)
