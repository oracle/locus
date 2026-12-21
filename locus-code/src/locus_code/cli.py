# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The ``locus`` command.

==============================  ==============================================
``locus``                       the terminal interface, in this directory
``locus "fix the test"``        the same, starting with that prompt
``locus -p "..."``         one prompt, the answer printed, no interface
``locus login``            sign in to a model provider (``logout`` removes one)
``locus acp``              the engine on stdio, for an editor to drive
``locus sessions``         the saved sessions of this directory
``locus doctor``           what is installed and what is missing
``locus code eval SUITE``       run it on a set of tasks and score the results
==============================  ==============================================

The interface is a Node.js program shipped inside this package; this command
finds Node, starts it, and tells it how to start the engine.

The Locus SDK installs a ``locus`` command of its own, with subcommands
(``locus run``, ``locus serve``, ...). The two share the name (:func:`route`):
a line that starts with one of the SDK's subcommands is the SDK's, and
everything else is Locus Code. ``locus code ...`` is always Locus Code, which
is how its own ``eval`` is reached. ``locus-code`` and ``python -m
locus_code`` are the same program without the sharing.
"""

from __future__ import annotations

import argparse
import asyncio
import functools
import json
import logging
import os
import re
import select
import shlex
import shutil
import stat
import subprocess
import sys
import warnings
from importlib import metadata
from pathlib import Path
from typing import Any

from locus_code import __version__

MIN_NODE = 22
MODES = ("default", "accept-edits", "plan", "auto", "bypass")
EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")
COMMANDS = ("acp", "sessions", "doctor", "login", "logout", "worktree", "eval")
#: What people type, and what it is called.
PROGRAM = "locus"
PRODUCT = "Locus Code"
#: The approved short name of the SDK that Locus Code is part of. The banner of
#: the interface shows the same line (``client/src/ui/banner.ts``).
OFFICIAL = "Oracle Generative AI \u2013 Multi-Agent Locus SDK"
#: Under the name ``locus`` this word is the SDK's own command.
SHARED = frozenset({"eval"})
#: Written first, a line is Locus Code's whatever follows.
OWN = "code"
#: Tries at the first sign-in before the person is left to start again.
FIRST_RUN_TRIES = 5


def client_path() -> Path:
    """Where the built terminal client lives inside the package."""
    override = os.environ.get("LOCUS_CODE_CLIENT")
    if override:
        return Path(override).expanduser()
    return Path(__file__).resolve().parent / "_client" / "cli.js"


@functools.cache
def node_version(node: str) -> tuple[int, int] | None:
    """The major and minor version of ``node``, or ``None`` when it does not say."""
    try:
        done = subprocess.run(
            [node, "--version"], capture_output=True, text=True, timeout=10, check=False
        )
        major, minor = done.stdout.strip().lstrip("v").split(".")[:2]
        return int(major), int(minor)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def find_node() -> tuple[str | None, int | None]:
    """The ``node`` to use and its major version, or ``(None, None)``."""
    node = os.environ.get("LOCUS_CODE_NODE") or shutil.which("node")
    if not node:
        return None, None
    version = node_version(node)
    return node, version[0] if version else None


def node_flags(version: tuple[int, int] | None) -> list[str]:
    """Node options for the interface.

    SIGUSR1 makes Node start its inspector: a debug port opens and a line is
    printed over the screen. The option that turns this off exists from Node
    22.14 and 23.7; an older Node would refuse to start with it.
    """
    if version is None:
        return []
    major, minor = version
    if major > 23 or (major == 23 and minor >= 7) or (major == 22 and minor >= 14):
        return ["--disable-sigusr1"]
    return []


def engine_command(model: str | None, mode: str | None, effort: str | None = None) -> list[str]:
    """How the client starts the engine: this interpreter, this package."""
    command = [sys.executable, "-m", "locus_code.engine"]
    if model:
        command += ["--model", model]
    if mode:
        command += ["--mode", mode]
    if effort:
        command += ["--effort", effort]
    return command


def version_line() -> str:
    """What ``--version`` prints: the product, and the SDK it runs on."""
    try:
        sdk = f" (Locus SDK {metadata.version('locus-sdk')})"
    except metadata.PackageNotFoundError:
        sdk = ""
    return f"{PRODUCT} {__version__}{sdk}"


def build_parser(sdk: frozenset[str] = frozenset()) -> argparse.ArgumentParser:
    """The parser of a session's command line. ``sdk`` names the SDK's commands for the help."""
    epilog = (
        "Commands: 'locus login' signs in to a model provider and 'locus logout' "
        "removes a sign-in; 'locus acp' runs the engine on stdio for an editor; "
        "'locus sessions' lists saved sessions; 'locus worktree' lists and removes "
        "the worktrees of sessions; 'locus code eval' runs it on a set of tasks and scores "
        "the results; 'locus doctor' checks the install."
    )
    if sdk:
        epilog += (
            " The Locus SDK's own commands are here too: "
            + ", ".join(sorted(sdk))
            + " ('locus <command> --help')."
        )
    parser = argparse.ArgumentParser(
        prog=PROGRAM,
        description="Locus Code: a coding agent in your terminal, built on the Locus SDK.",
        epilog=epilog,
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
        "--effort",
        choices=EFFORT_LEVELS,
        help="how hard the model thinks in this run, on a model that has the setting",
    )
    parser.add_argument(
        "--dangerously-skip-permissions",
        action="store_true",
        help=(
            "start in the bypass-permissions mode: nothing asks first. The never-run list, "
            "your deny and ask rules and your hooks still apply. The same as --mode bypass"
        ),
    )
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
    parser.add_argument(
        "--json-schema",
        metavar="SCHEMA",
        help="with -p: the answer is JSON that matches this JSON Schema (the schema, or a file)",
    )
    parser.add_argument("--cwd", help="work in this directory instead of the current one")
    parser.add_argument(
        "-w",
        "--worktree",
        nargs="?",
        const=True,
        default=None,
        metavar="NAME",
        help="work in a git worktree of its own, on its own branch: a new one, or the one named",
    )
    parser.add_argument(
        "--debug", action="store_true", help="log the engine and the wire to ~/.locus/logs"
    )
    parser.add_argument("-v", "--version", action="version", version=version_line())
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


def home_problem() -> str | None:
    """Why sessions cannot be kept in the home folder, or ``None`` when they can."""
    from locus_code.engine.store import sessions_root

    root = sessions_root()
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return f"cannot create {root}: {exc.strerror or exc}"
    if not os.access(root, os.W_OK | os.X_OK):
        return f"cannot write to {root}"
    return None


_WORD = re.compile(r"[a-z][a-z0-9-]*")


@functools.lru_cache(maxsize=1)
def sdk_commands() -> frozenset[str]:
    """The subcommands of the Locus SDK's own ``locus`` command, read from its parser."""
    try:
        from locus.cli import build_parser as sdk_parser

        parser = sdk_parser()
    except Exception:
        return frozenset()
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return frozenset(str(name) for name in action.choices)
    return frozenset()


def route(argv: list[str]) -> tuple[str, list[str]]:
    """Whose command line ``argv`` is under the name ``locus``: ``code`` or ``sdk``.

    Locus Code's: no argument, an option, a prompt, one of its own commands,
    and anything after the word ``code``. The SDK's: a line that starts with
    one of the SDK's subcommands. The SDK is asked for them only when the
    first word could be one, so that starting a session does not wait for it.
    """
    if not argv:
        return "code", argv
    first = argv[0]
    if first == OWN:
        return "code", argv[1:]
    if first in COMMANDS and first not in SHARED:
        return "code", argv
    if _WORD.fullmatch(first) and first in sdk_commands():
        return "sdk", argv
    return "code", argv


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
    try:
        cwd = Path(args.cwd).expanduser().resolve() if args.cwd else Path.cwd()
    except OSError:
        print("locus: the current directory no longer exists", file=sys.stderr)
        return 2
    if not cwd.is_dir():
        print(f"locus: {cwd} is not a directory", file=sys.stderr)
        return 2
    if not os.access(cwd, os.R_OK | os.X_OK):
        print(f"locus: {cwd} cannot be read", file=sys.stderr)
        return 2
    problem = home_problem()
    if problem:
        print(
            f"locus: {problem}\n"
            "  Sessions are kept there. Set LOCUS_CODE_HOME to a folder you can write to.",
            file=sys.stderr,
        )
        return 2
    prompt = " ".join(args.prompt).strip()

    schema: dict[str, Any] | None = None
    if args.json_schema is not None:
        if not args.headless:
            print(
                "locus: --json-schema is for a run without the interface: add -p",
                file=sys.stderr,
            )
            return 2
        from locus.tools.structured_output import SchemaError, load_schema

        try:
            schema = load_schema(args.json_schema)
        except SchemaError as exc:
            print(f"locus: --json-schema: {exc}", file=sys.stderr)
            return 2

    worktree: Path | None = None
    if args.worktree is not None:
        from locus_code.engine import worktree as worktrees

        try:
            made = worktrees.create(cwd, None if args.worktree is True else str(args.worktree))
        except worktrees.WorktreeError as exc:
            print(f"locus: {exc}", file=sys.stderr)
            return 2
        worktree = made.path
        if not (args.headless and args.quiet):
            how = "new, on" if made.created else "on"
            where = f"{made.path} ({how} branch {made.branch})"
            print(f"Worktree {made.name}: {where}", file=sys.stderr)
            if made.note:
                print(f"  Note: {made.note}.", file=sys.stderr)
        # The same place in the project as where the person stands.
        cwd = worktrees.place(cwd, made)

    if not args.headless and not args.model and _nothing_connected(cwd):
        # A first run: there is nothing to start a session on yet.
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            print(
                "locus: no model is connected yet. Sign in with: locus login",
                file=sys.stderr,
            )
            return 2
        # Before any question: a sign-in is no use to an interface that cannot start.
        _, problem = _interface()
        if problem:
            print(problem, file=sys.stderr)
            return 2
        if _first_run() != 0:
            return 2

    if args.headless:
        piped = _piped_input(wait=not prompt)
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
        if worktree is not None:
            from locus_code.engine import worktree as worktrees

            said = worktrees.finish(worktree)
            # A quiet run says only what the caller has to know: that a worktree is left.
            if not args.quiet or worktree.exists():
                for line in said:
                    print(line, file=sys.stderr)
        return code
    return _interactive(args, cwd, prompt, worktree)


def _interface() -> tuple[str, str]:
    """The Node.js that runs the interface, and why it cannot start (``""`` when it can)."""
    client = client_path()
    if not client.is_file():
        return "", (
            "locus: the terminal client is not built into this install.\n"
            f"  expected: {client}\n"
            "  From a source checkout, build it with:\n"
            "      cd client && npm install && npm run bundle:py\n"
            '  Without it you can still run one prompt:  locus -p "..."'
        )
    node, major = find_node()
    if node is None:
        return "", (
            f"locus: Node.js {MIN_NODE} or newer is needed for the terminal interface and "
            "was not found on PATH.\n"
            "  Install it from https://nodejs.org, or set LOCUS_CODE_NODE to the node binary.\n"
            '  Without it you can still run one prompt:  locus -p "..."'
        )
    if major is not None and major < MIN_NODE:
        return "", (
            f"locus: {node} is Node.js {major}; version {MIN_NODE} or newer is needed.\n"
            "  Install a newer one from https://nodejs.org, or set LOCUS_CODE_NODE to its binary."
        )
    return node, ""


def _interactive(
    args: argparse.Namespace, cwd: Path, prompt: str, worktree: Path | None = None
) -> int:
    node, problem = _interface()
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
    if worktree is not None:
        # The client runs this once the session and the engine are closed: a
        # worktree nothing was changed in is removed, another is reported.
        finish = [sys.executable, "-m", "locus_code", "worktree", "finish", str(worktree)]
        command += ["--at-exit", shlex.join(finish)]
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
    if name == "login":
        return _login(argv)
    if name == "logout":
        return _logout(argv)
    if name == "worktree":
        return _worktree(argv)
    if name == "eval":
        return _eval(argv)
    return _doctor(argv)


# ---------------------------------------------------------------- sign-in --


def _nothing_connected(cwd: Path) -> bool:
    """Whether a session would have no model to start on."""
    if os.environ.get("LOCUS_CODE_MODEL"):
        return False
    from locus_code.engine import connections
    from locus_code.engine.settings import load_settings

    return not connections.can_start(load_settings(cwd))


def _welcome() -> None:
    """What a person sees the first time: what this is, and the one thing to do next."""
    from locus_code import mark

    colour = mark.coloured()
    bold, dim, reset = (mark.BOLD, mark.DIM, mark.RESET) if colour else ("", "", "")
    said = [
        f"{bold}Welcome to {PRODUCT}{reset}",
        f"{dim}{OFFICIAL}{reset}",
        "",
        "A coding agent in your terminal. It reads your project,",
        "edits files and runs commands with you,",
        "and asks before it changes anything.",
    ]
    print()
    if mark.supported() and shutil.get_terminal_size().columns >= mark.MIN_COLUMNS:
        for drawn, text in zip(mark.lines(colour=colour), said, strict=True):
            print(f"  {drawn}   {text}".rstrip())
    else:
        for text in said:
            print(f"  {text}".rstrip())
    print()
    print("  To start, connect a model. One sign-in is enough: more are added later with /login.")
    print(f"  {dim}Nothing is sent anywhere until you choose.{reset}")


def _first_run() -> int:
    """Nothing is connected yet: welcome the person and sign them in. 0 when a session can start."""
    _welcome()
    for _ in range(FIRST_RUN_TRIES):
        _, ended = _sign_in([])
        if ended == "done":
            print()
            print("You are set. Three things to know before the first session:")
            print("  - Ask in plain words. It reads the project before it answers.")
            print("  - It asks before it changes a file or runs a command. Shift+Tab changes that.")
            print("  - /init writes an AGENTS.md that tells every session about this project;")
            print("    /help lists everything else.")
            print()
            return 0
        if ended == "cancelled":
            break
        print("\nThat did not work, and nothing was stored. Choose again, or leave empty to stop.")
    print(
        f"\nNo model is connected. Run `{PROGRAM}` again when you are ready, or look at the "
        f"interface without a model:  {PROGRAM} --model demo:coder"
    )
    return 2


class _Terminal:
    """The sign-in's questions, asked on this terminal."""

    def __init__(self, *, attended: bool = True) -> None:
        self.attended = attended
        #: The first question that could not be asked, when nobody is there.
        self.unasked = ""

    def _line(self, *, secret: bool) -> str | None:
        import getpass

        try:
            typed = getpass.getpass("> ") if secret else input("> ")
        except (EOFError, KeyboardInterrupt):
            print()
            return None
        return typed.strip()

    def _answer(self, question: str, options: list[Any], *, secret: bool, must: bool) -> str | None:
        if not self.attended:
            self.unasked = self.unasked or question
            return None
        print()
        print(question)
        width = max((len(o.label) for o in options), default=0)
        for number, option in enumerate(options, 1):
            print(f"  {number}. {option.label:<{width}}  {option.description}".rstrip())
        if options:
            hint = "A number" + (", or type another." if not must else ".")
            print(f"  {hint} Leave empty to cancel.")
        while True:
            typed = self._line(secret=secret)
            if not typed:
                return None
            if typed.isdigit() and options:
                if 1 <= int(typed) <= len(options):
                    chosen = options[int(typed) - 1]
                    return str(chosen.value or chosen.label)
                print(f"  Type a number from 1 to {len(options)}.")
                continue
            for option in options:
                if option.label.lower() == typed.lower():
                    return str(option.value or option.label)
            return typed

    async def choose(self, question: str, options: list[Any], *, header: str = "") -> str | None:
        return self._answer(question, options, secret=False, must=False)

    async def text(
        self,
        question: str,
        *,
        header: str = "",
        secret: bool = False,
        options: list[Any] | None = None,
    ) -> str | None:
        return self._answer(question, options or [], secret=secret, must=False)

    async def say(self, text: str, *, problem: bool = False) -> None:
        print(text, file=sys.stderr if problem else sys.stdout)


def _login(argv: list[str]) -> int:
    return _sign_in(argv)[0]


def _sign_in(argv: list[str]) -> tuple[int, str]:
    """The sign-in. The exit status, and how it ended: ``done``, ``cancelled`` or ``failed``."""
    parser = argparse.ArgumentParser(
        prog="locus login",
        description=(
            "Sign in to a model provider. Choose one, then connect it the way it works: an "
            "API key, a URL and a key, or the Oracle Cloud sign-in in the browser. Several "
            "can be kept side by side; /model moves a session between them."
        ),
        epilog=(
            "Examples:  locus login            choose from a menu\n"
            "           locus login anthropic  an API key\n"
            "           locus login openrouter\n"
            "           locus login oci        the Oracle Cloud sign-in\n"
            "           locus login --url https://gateway.example.com/v1 --name gateway\n"
            "           locus login --status   what is signed in"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "provider",
        nargs="?",
        default="",
        help="anthropic, openai, openrouter, oci, custom, or another provider by name",
    )
    parser.add_argument("--url", default="", help="the address of an endpoint of your own")
    parser.add_argument(
        "--api",
        default="",
        choices=("", "openai", "anthropic"),
        help="the API that endpoint speaks (asked when left out; openai with --key-stdin)",
    )
    parser.add_argument(
        "--name", default="", help="what to call it: its models are written name:model"
    )
    parser.add_argument("--model", default="", help="the model sessions on it start with")
    parser.add_argument(
        "--key-stdin", action="store_true", help="read the API key from standard input"
    )
    parser.add_argument(
        "--no-check", action="store_true", help="store the key without trying it first"
    )
    parser.add_argument("--status", action="store_true", help="show what is signed in, and stop")
    parser.add_argument("--all", action="store_true", help="offer every provider in the menu")
    args = parser.parse_args(argv)

    from locus_code.engine import connections
    from locus_code.engine import login as login_mod
    from locus_code.engine.settings import load_settings

    settings = load_settings(Path.cwd())
    if args.status:
        for line in login_mod.summary(connections.status(settings)):
            print(line)
        for problem in connections.problems():
            print(f"locus: {problem}", file=sys.stderr)
        return 0, "done"

    key: str | None = None
    attended = sys.stdin.isatty() and sys.stdout.isatty()
    if args.key_stdin:
        if not (args.provider or args.url):
            print("locus: --key-stdin needs the provider, or --url", file=sys.stderr)
            return 2, "failed"
        key = sys.stdin.read().strip()
        attended = False
    elif not attended:
        print(
            "locus: signing in asks questions and needs a terminal. In a script, name the "
            "provider and pass the key on standard input with --key-stdin.",
            file=sys.stderr,
        )
        return 2, "failed"

    terminal = _Terminal(attended=attended)
    try:
        outcome = asyncio.run(
            login_mod.login(
                terminal,
                provider=args.provider,
                name=args.name,
                url=args.url,
                # Nobody to ask: an endpoint is taken to speak the usual API.
                api=args.api or ("" if attended else "openai"),
                model=args.model,
                key=key,
                verify=not args.no_check,
                every=args.all,
            )
        )
    except KeyboardInterrupt:
        print("\nSign-in cancelled. Nothing was stored.")
        return 130, "cancelled"
    made = outcome.connection
    if made is None:
        if terminal.unasked:
            print(
                "locus: nothing was stored, because this could not be asked without a "
                f"terminal: {terminal.unasked}\n"
                "  Give it on the command line (--name, --model, --api), or --no-check to store "
                "a key that could not be tried.",
                file=sys.stderr,
            )
        else:
            print(outcome.message, file=sys.stderr)
        return 1, "cancelled" if outcome is login_mod.CANCELLED else "failed"
    print(outcome.message)
    print(f"Stored in {connections.path()}, readable by you only.")
    if outcome.model:
        pinned = os.environ.get("LOCUS_CODE_MODEL") or settings.model
        if pinned and pinned != outcome.model:
            print(
                f"Sessions still start on {pinned}, which is named in "
                f"{'LOCUS_CODE_MODEL' if os.environ.get('LOCUS_CODE_MODEL') else 'the settings'}."
                f"\nUse this one with:  locus --model {outcome.model}   (or /model inside)"
            )
        else:
            print(f"Sessions start on {outcome.model}. Other models: /model inside a session.")
    return 0, "done"


def _logout(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="locus logout", description="Remove a stored sign-in.")
    parser.add_argument("name", nargs="?", default="", help="the connection to remove")
    parser.add_argument("--all", action="store_true", help="remove every stored sign-in")
    args = parser.parse_args(argv)

    from locus_code.engine import connections
    from locus_code.engine import login as login_mod

    stored = connections.load()
    if not stored:
        print("No sign-in is stored on this machine.")
        return 0
    if args.all:
        names = sorted(stored)
    elif args.name:
        names = [args.name]
    elif len(stored) == 1:
        names = list(stored)
    else:
        print("Several sign-ins are stored. Say which:  locus logout <name>")
        for item in stored.values():
            print(f"  {item.name:<14} {connections.describe(item)}")
        return 2
    missing = 0
    for name in names:
        message = login_mod.logout(name)
        missing += message.startswith("There is no")
        print(message)
    return 1 if missing else 0


def _sessions(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="locus sessions", description="List saved sessions.")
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
    print("\nResume one with:  locus --resume <id>")
    return 0


def _worktree(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="locus worktree",
        description=(
            "The git worktrees that sessions started with --worktree work in. "
            "Without a command, they are listed."
        ),
    )
    commands = parser.add_subparsers(dest="command", metavar="{list,remove}")
    commands.add_parser("list", help="the worktrees of this repository and what each holds")
    removing = commands.add_parser("remove", help="remove a worktree and its branch")
    removing.add_argument("name", help="the worktree, as listed")
    removing.add_argument(
        "--force",
        action="store_true",
        help="also when it holds changes that are not committed or commits that are not merged",
    )
    finishing = commands.add_parser("finish")  # what the client runs when a session ends
    finishing.add_argument("path")
    args = parser.parse_args(argv)

    from locus_code.engine import worktree as worktrees

    try:
        if args.command == "finish":
            for line in worktrees.finish(Path(args.path)):
                print(line, file=sys.stderr)
            return 0
        if args.command == "remove":
            print(worktrees.remove(Path.cwd(), args.name, force=args.force))
            return 0
        found = worktrees.listing(Path.cwd())
    except worktrees.WorktreeError as exc:
        print(f"locus: {exc}", file=sys.stderr)
        return 2
    if not found:
        print("No worktrees. Start a session in one with:  locus --worktree [name]")
        return 0
    width = max(len(worktree.name) for worktree, _ in found)
    for worktree, held in found:
        what = held.describe() if held is not None else "its folder is missing"
        print(f"{worktree.name:<{width}}  {worktree.branch or '(no branch)'}  {what}")
        print(f"{'':<{width}}  {worktree.path}")
    print("\nGo back to one with:  locus --worktree <name> --continue")
    print("Remove one with:      locus worktree remove <name>")
    return 0


def _took(seconds: float) -> str:
    """A duration for a person: ``42s``, ``3m 05s``."""
    whole = round(seconds)
    return f"{whole}s" if whole < 60 else f"{whole // 60}m {whole % 60:02d}s"


def _eval(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="locus code eval",
        description=(
            "Run Locus Code on a set of tasks and score what it did. Each case gets a folder "
            "of its own and a session nobody attends; the case's commands check the folder "
            "afterwards. The exit status is 0 when the report clears the gate."
        ),
    )
    parser.add_argument(
        "suite",
        nargs="?",
        help="a cases file, a folder that holds one, or a suite that comes with Locus Code",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="list the cases of the suite, or with no suite the ones that come with Locus Code",
    )
    parser.add_argument("-m", "--model", help="the model the sessions run on")
    parser.add_argument(
        "--mode",
        choices=[mode for mode in MODES if mode != "bypass"],
        help="the permission mode of the sessions (default: auto)",
    )
    parser.add_argument("--effort", choices=EFFORT_LEVELS, help="how hard the model thinks")
    parser.add_argument(
        "--case", action="append", default=[], metavar="NAME", help="run only this case"
    )
    parser.add_argument(
        "--tag", action="append", default=[], metavar="TAG", help="run only cases with this tag"
    )
    parser.add_argument("--repeats", type=int, default=1, metavar="N", help="run each case N times")
    parser.add_argument("--jobs", type=int, default=1, metavar="N", help="cases run side by side")
    parser.add_argument(
        "--report", metavar="FILE", help="save the report: JSON, or Markdown for a name in .md"
    )
    parser.add_argument(
        "--baseline",
        metavar="FILE",
        help="a report saved earlier: a case that passed there and fails now fails the run",
    )
    parser.add_argument(
        "--min-pass-rate",
        type=float,
        default=1.0,
        metavar="RATE",
        help="the share of cases that must pass, from 0 to 1 (default: 1)",
    )
    parser.add_argument(
        "--keep", action="store_true", help="keep each case's folder and session, and say where"
    )
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(argv)

    from locus.evaluation import EvalGate

    from locus_code.engine import evals, models
    from locus_code.engine.settings import load_settings

    if args.suite is None:
        if not args.list:
            parser.error("name a suite, or use --list to see the ones that come with Locus Code")
        for name in evals.built_in():
            print(f"{name}  ({len(evals.load(name).cases)} cases)")
        return 0
    if not 0 <= args.min_pass_rate <= 1 or args.repeats < 1 or args.jobs < 1:
        parser.error("--min-pass-rate is from 0 to 1; --repeats and --jobs are 1 or more")
    try:
        suite = evals.load(args.suite).only(args.case, args.tag)
        baseline = evals.read_report(Path(args.baseline)) if args.baseline else None
    except evals.SuiteError as exc:
        print(f"locus: {exc}", file=sys.stderr)
        return 2
    if args.list:
        for case in suite.cases:
            tags = f"  [{', '.join(case.tags)}]" if case.tags else ""
            print(f"{case.name}{tags}\n    {' '.join(case.prompt.split())[:200]}")
        return 0
    problem = home_problem()
    if problem:
        print(f"locus: {problem}", file=sys.stderr)
        return 2
    try:
        models.ensure_demo_provider()
        model = models.choose_model(load_settings(Path.cwd()), args.model)
    except models.ModelError as exc:
        print(f"locus: {exc}", file=sys.stderr)
        return 2

    logging.basicConfig(stream=sys.stderr, level=os.environ.get("LOCUS_CODE_LOG", "ERROR").upper())
    warnings.filterwarnings("ignore", module=r"locus(\..*)?")

    def told(case: str, done: evals.Run | None) -> None:
        if done is None:
            print(f"  {case}: running", file=sys.stderr, flush=True)
            return
        checks = done.checks
        passed = sum(1 for check in checks if check.passed)
        parts = [_took(done.duration_ms / 1000), f"{len(done.tool_executions)} tool calls"]
        if done.metrics.cost_usd is not None:
            parts.append(f"${done.metrics.cost_usd:.2f}")
        if checks:
            parts.append(f"{passed} of {len(checks)} commands passed")
        print(f"  {case}: ended · {' · '.join(parts)}", file=sys.stderr, flush=True)
        if done.kept is not None:
            print(f"    kept in {done.kept}", file=sys.stderr, flush=True)

    mode = args.mode or evals.MODE
    count = len(suite.cases)
    print(
        f"Suite {suite.name}: {count} case{'s' if count != 1 else ''} on {model}, in {mode} mode",
        file=sys.stderr,
    )
    gate = EvalGate(min_pass_rate=args.min_pass_rate, no_regressions=baseline is not None)
    try:
        outcome = asyncio.run(
            evals.run(
                suite,
                model=args.model,
                mode=mode,
                effort=args.effort,
                repeats=args.repeats,
                jobs=args.jobs,
                keep=args.keep,
                gate=gate,
                baseline=baseline,
                told=told,
            )
        )
    except KeyboardInterrupt:
        print("locus: stopped", file=sys.stderr)
        return 130

    report = outcome.report
    if args.report:
        target = Path(args.report).expanduser()
        try:
            if target.suffix.lower() == ".md":
                target.write_text(report.to_markdown() + "\n", encoding="utf-8")
            else:
                report.save(target)
        except OSError as exc:
            print(f"locus: {target} was not written: {exc.strerror or exc}", file=sys.stderr)
            return 2
    if args.json:
        print(report.model_dump_json(indent=2))
    else:
        print()
        for result in report.results:
            failed = [name for name, ok in result.checks.items() if not ok]
            mark = "pass" if result.passed else "FAIL"
            print(f"{mark}  {result.case_name}  score {result.score:.2f}")
            for name in failed:
                print(f"      not met: {name}")
            if result.error:
                print(f"      {result.error}")
            # What a command that did not pass printed, and why a session failed.
            for done in outcome.runs:
                if done.case != result.case_name:
                    continue
                if done.error:
                    print(f"      the session: {done.error}")
                for check in done.checks:
                    if not check.passed:
                        print(f"      $ {check.command}")
                        for line in check.output.splitlines()[-12:]:
                            print(f"        {line}")
        spent = outcome.cost_usd
        cost = f" · ${spent:.2f}" if spent is not None else ""
        took = _took(sum(done.duration_ms for done in outcome.runs) / 1000)
        print(
            f"\n{report.passed} of {report.total_cases} passed · "
            f"average score {report.avg_score:.2f}{cost} · {took}"
        )
        if args.report:
            print(f"Report saved to {args.report}")
    if not outcome.gate.passed:
        if not args.json:
            print("Not passed: " + "; ".join(outcome.gate.reasons))
        return 1
    return 0


def _doctor(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="locus doctor", description="Check the install.")
    parser.parse_args(argv)
    ok = True

    def line(good: bool | None, label: str, detail: str) -> None:
        mark = "ok  " if good else ("--  " if good is None else "FAIL")
        print(f"  {mark}  {label:<18} {detail}")

    print(f"{PRODUCT} {__version__}")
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

    problem = home_problem()
    if problem:
        ok = False
        line(False, "home", f"{problem} (set LOCUS_CODE_HOME)")

    from locus_code.engine import models
    from locus_code.engine.settings import load_settings, managed_summary, settings_files

    cwd = Path.cwd()
    settings = load_settings(cwd)
    for path in settings_files(cwd):
        line(True if str(path) in settings.sources else None, "settings", str(path))
    managed = managed_summary(settings)
    if managed is not None:
        ok = ok and settings.managed_error is None
        line(settings.managed_error is None, "administrator", managed)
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

    from locus_code.engine import connections
    from locus_code.engine import login as login_mod

    signed = connections.status(settings)
    for row in login_mod.summary(signed):
        line(True if signed else None, "signed in", row)
    for problem in connections.problems():
        ok = False
        line(False, "signed in", problem)
    print("\nEverything needed is in place." if ok else "\nSomething is missing; see FAIL above.")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
