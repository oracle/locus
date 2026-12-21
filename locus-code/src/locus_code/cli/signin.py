# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``locus login`` and ``logout``, asked in the terminal."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from locus_code.engine.login.base import Outcome
    from locus_code.engine.settings import Settings


def _nothing_connected(cwd: Path) -> bool:
    """Whether a session would have no model to start on."""
    if os.environ.get("LOCUS_CODE_MODEL"):
        return False
    from locus_code.engine import connections
    from locus_code.engine.settings import load_settings

    return not connections.can_start(load_settings(cwd))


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


def _login_parser() -> argparse.ArgumentParser:
    """The arguments of ``locus login``."""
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
    return parser


def _told(outcome: Outcome, terminal: _Terminal, settings: Settings) -> tuple[int, str]:
    """Say how a sign-in ended; the exit code, and ``done``, ``cancelled`` or ``failed``."""
    from locus_code.engine import connections
    from locus_code.engine import login as login_mod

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


def _login(argv: list[str]) -> int:
    return _sign_in(argv)[0]


def _sign_in(argv: list[str]) -> tuple[int, str]:
    """The sign-in. The exit status, and how it ended: ``done``, ``cancelled`` or ``failed``."""
    args = _login_parser().parse_args(argv)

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
    return _told(outcome, terminal, settings)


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
