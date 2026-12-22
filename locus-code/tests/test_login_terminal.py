# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``locus login`` and ``logout`` on a terminal that can draw: the dialogs, and what stays."""

from __future__ import annotations

import codecs
import contextlib
import importlib.util
import json
import os
import re
import select
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest

from conftest import SRC
from locus_code import cli
from locus_code.cli import dialog, firstrun
from locus_code.engine import connections, login
from locus_code.engine.connections import Connection

# Made-up values, put together from parts so that no line of this file reads like a key.
KEY = "-".join(("sk", "test", "good", "key", "0123456789abcdef"))
WRONG = "-".join(("sk", "test", "wrong", "key", "0000000000000000"))
DOWN, UP, ENTER, ESC, CTRL_C = "\x1b[B", "\x1b[A", "\r", "\x1b", "\x03"


@pytest.fixture(autouse=True)
def clean_machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No provider key in the environment, and no OCI configuration of the developer's."""
    for spec in connections.providers():
        if spec.key_env:
            monkeypatch.delenv(spec.key_env, raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    for name in connections.OCI_PROFILE_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OCI_CONFIG_FILE", str(tmp_path / "no-oci-config"))
    monkeypatch.setenv("NO_COLOR", "1")


class Asked:
    """Stands where the dialog is drawn: answers from a list, and keeps what was asked."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *answers: str | BaseException | None):
        self.asks: list[dialog.Ask] = []
        self.answers = list(answers)
        monkeypatch.setattr(dialog, "capable", lambda env=None: True)
        monkeypatch.setattr(dialog, "ask", self)
        monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
        monkeypatch.setattr("sys.stdout.isatty", lambda: True, raising=False)

    def __call__(self, asked: dialog.Ask, **_: Any) -> str | None:
        self.asks.append(asked)
        if not self.answers:
            raise AssertionError(f"asked more than was answered: {asked.question}")
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer


def accepting(monkeypatch: pytest.MonkeyPatch, *good: str) -> None:
    """Have the provider accept only ``good`` keys."""

    def check(api: str, base_url: str, key: str) -> login.Checked:
        return login.Checked(True) if key in good else login.Checked(False, "no")

    monkeypatch.setattr(login.key, "check", check)


# ------------------------------------------------------- asked in dialogs --


def test_login_asks_in_dialogs_and_leaves_the_answers_on_the_terminal(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    accepting(monkeypatch, KEY)
    asked = Asked(monkeypatch, "anthropic", KEY)

    assert cli.main(["login"]) == 0

    said = capsys.readouterr()
    menu, key = asked.asks
    assert (menu.title, menu.secret, len(menu.choices)) == ("Sign in", False, 5)
    assert menu.question.startswith("Which provider do you want to connect?")
    assert (menu.choices[1].label, menu.choices[1].value) == ("Anthropic", "anthropic")
    assert (key.title, key.secret, key.choices) == ("API key", True, ())
    # What was chosen is named as the menu named it; the key is counted, never written.
    assert said.out.splitlines()[:5] == [
        "",
        "  Sign in         Anthropic",
        f"  API key         {len(KEY)} characters, not shown",
        "",
        "  ✓ Connected Anthropic.",
    ]
    told = " ".join(said.out.split())
    assert "Stored in " in told and "credentials.json, readable by you only." in told
    assert "Sessions start on anthropic:" in told
    assert KEY not in said.out + said.err and "\x1b[" not in said.out, "NO_COLOR is kept"
    assert list(connections.load()) == ["anthropic"]


def test_a_provider_can_be_typed_in_any_case_and_a_refused_key_is_asked_again(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    accepting(monkeypatch, KEY)
    asked = Asked(monkeypatch, "ANTHROPIC", WRONG, KEY)

    assert cli.main(["login"]) == 0

    said = capsys.readouterr()
    assert [each.title for each in asked.asks] == ["Sign in", "API key", "API key"]
    assert (
        said.out.count("characters, not shown") == 2 and "  Sign in         Anthropic" in said.out
    )
    assert said.err == "  ⚠ Anthropic did not accept that key. Try again.\n"
    assert WRONG not in said.out + said.err and KEY not in said.out + said.err


def test_leaving_a_dialog_stores_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    Asked(monkeypatch, None)
    assert cli.main(["login"]) == 1, "Esc at the menu"
    left = capsys.readouterr()
    assert left.out == "\n  Sign-in cancelled. Nothing was stored.\n" and left.err == ""

    Asked(monkeypatch, "anthropic", KeyboardInterrupt())
    assert cli.main(["login"]) == 130, "Ctrl+C at the key"
    stopped = capsys.readouterr()
    assert stopped.out.endswith("\n  Sign-in cancelled. Nothing was stored.\n")
    assert connections.load() == {}


def test_a_sign_in_that_fails_is_said_as_a_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    accepting(monkeypatch, KEY)
    Asked(monkeypatch, "anthropic", WRONG, WRONG, WRONG)

    assert cli.main(["login"]) == 1

    said = capsys.readouterr()
    assert said.err.endswith("\n  ✖ Anthropic did not accept the key. Nothing was stored.\n")
    assert "✓" not in said.out and connections.load() == {}


def test_logout_asks_which_sign_in_when_several_are_stored(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    connections.save(Connection("anthropic", "anthropic", api_key=KEY))
    connections.save(Connection("gateway", "custom", base_url="https://g", default_model="m"))

    asked = Asked(monkeypatch, None)
    assert cli.main(["logout"]) == 1, "left without choosing"
    assert capsys.readouterr().out == "\n  Nothing was removed.\n"
    assert sorted(connections.load()) == ["anthropic", "gateway"]
    which = asked.asks[0]
    assert (which.title, which.own) == ("Sign out", False), "one of the stored ones, no other"
    assert [choice.label for choice in which.choices] == ["anthropic", "gateway"]

    Asked(monkeypatch, "gateway")
    assert cli.main(["logout"]) == 0
    assert "  ✓ Signed out of gateway: its stored sign-in was removed." in capsys.readouterr().out
    assert list(connections.load()) == ["anthropic"]

    # One is left: it is the one, and nothing is asked.
    Asked(monkeypatch)
    assert cli.main(["logout", "nothing"]) == 1
    assert "  ✖ There is no stored sign-in called 'nothing'." in capsys.readouterr().err
    assert cli.main(["logout"]) == 0 and connections.load() == {}


def test_the_first_run_stands_in_line_with_its_dialogs(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    endings = iter(["failed", "left", "done"])
    monkeypatch.setattr(firstrun, "_sign_in", lambda argv, back=False: (0, next(endings)))
    monkeypatch.setattr(dialog, "capable", lambda env=None: True)

    assert firstrun._first_run() == 0

    said = capsys.readouterr().out
    assert "\n  That did not work, and nothing was stored. Choose again, or Esc to stop." in said
    assert "\n  Choose another way to connect, or Esc to stop." in said
    assert "\n  You are set. Three things to know before the first session:" in said
    assert max(len(line) for line in said.splitlines()) < 80, "nothing wraps on 80 columns"


def test_in_a_first_run_leaving_a_later_dialog_is_a_step_back(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Anthropic is chosen and its key dialog left with Esc: the providers are offered
    # again and OpenAI is connected, without starting the program again.
    accepting(monkeypatch, KEY)
    asked = Asked(monkeypatch, "anthropic", None, "openai", KEY)

    assert firstrun._first_run() == 0

    said = capsys.readouterr()
    assert [(each.title, each.leave) for each in asked.asks] == [
        ("Sign in", "cancel"),
        ("API key", "go back"),
        ("Sign in", "cancel"),
        ("API key", "go back"),
    ], "the keys under a later dialog say that Esc goes back"
    assert "Sign-in cancelled" not in said.out + said.err, "a step back is not a cancelled sign-in"
    assert said.out.count("\n  Choose another way to connect, or Esc to stop.") == 1
    assert "  ✓ Connected OpenAI." in said.out and set(connections.load()) == {"openai"}

    # Left at the list of providers, it ends; and in `locus login` a later dialog left is said.
    Asked(monkeypatch, None)
    connections.remove("openai")
    assert firstrun._first_run() == 2
    assert "No model is connected." in capsys.readouterr().out
    Asked(monkeypatch, "anthropic", None)
    assert cli.main(["login"]) == 1
    assert capsys.readouterr().out.endswith("\n  Sign-in cancelled. Nothing was stored.\n")


# ----------------------------------------------------------- a real terminal --


class Endpoint:
    """An OpenAI-compatible endpoint on this machine that knows one key."""

    def __init__(self) -> None:
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def do_GET(self) -> None:
                if self.headers.get("Authorization") != f"Bearer {KEY}":
                    self.send_response(401)
                    self.end_headers()
                    return
                body = json.dumps({"data": [{"id": "llama-test"}, {"id": "gpt-test"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

        self._server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


class Terminal:
    """``locus`` on a pseudo-terminal: what it wrote, and keys to send it."""

    def __init__(self, argv: list[str], home: Path, columns: int = 90, rows: int = 30) -> None:
        import fcntl
        import pty
        import struct
        import termios

        self.columns, self.rows = columns, rows
        self.master, self.slave = pty.openpty()
        fcntl.ioctl(self.slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))
        self.modes = termios.tcgetattr(self.slave)
        env = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": str(home.parent),
            "LOCUS_CODE_HOME": str(home),
            "OCI_CONFIG_FILE": str(home.parent / "no-oci-config"),
            "PYTHONPATH": str(SRC),
            "PYTHONUTF8": "1",
            "LANG": "en_US.UTF-8",
            "TERM": "xterm-256color",
            "NO_COLOR": "1",
        }
        self.process = subprocess.Popen(
            [sys.executable, "-m", "locus_code", *argv],
            stdin=self.slave,
            stdout=self.slave,
            stderr=self.slave,
            env=env,
            start_new_session=True,
        )
        self.raw = ""
        self._seen = 0
        # A letter of several bytes can be cut between two reads.
        self._decode = codecs.getincrementaldecoder("utf-8")("replace")

    @property
    def text(self) -> str:
        """What was written, without the codes that move the cursor."""
        return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", self.raw)

    def _read(self, seconds: float) -> None:
        if select.select([self.master], [], [], seconds)[0]:
            with contextlib.suppress(OSError):
                self.raw += self._decode.decode(os.read(self.master, 65536))

    def expect(self, needle: str, seconds: float = 20.0) -> None:
        """Wait until ``needle`` is written after what was expected before."""
        deadline = time.monotonic() + seconds
        while True:
            at = self.text.find(needle, self._seen)
            if at >= 0:
                self._seen = at + len(needle)
                return
            if time.monotonic() > deadline:
                raise AssertionError(f"{needle!r} was not written. So far:\n{self.text}")
            self._read(0.05)

    def send(self, keys: str) -> None:
        os.write(self.master, keys.encode())

    def wait(self, seconds: float = 20.0) -> int:
        deadline = time.monotonic() + seconds
        while self.process.poll() is None and time.monotonic() < deadline:
            self._read(0.05)
        self._read(0.2)
        assert self.process.returncode is not None, f"still running:\n{self.text}"
        return self.process.returncode

    def screen(self) -> list[str]:
        """What a person sees now: the rows of the terminal, down to the last one written."""
        emulator = SRC.parent / "client" / "test" / "e2e" / "vt.py"
        if not emulator.is_file():
            pytest.skip("the terminal emulator of the client's tests is not in this copy")
        spec = importlib.util.spec_from_file_location("locus_code_test_vt", emulator)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        seen = module.Screen(self.columns, self.rows)
        seen.feed(self.raw)
        return str(seen.text()).splitlines()

    def restored(self) -> bool:
        """Whether the terminal is back in the mode it was in: lines, echo, Ctrl+C."""
        import termios

        mask = termios.ICANON | termios.ECHO | termios.ISIG
        return (termios.tcgetattr(self.slave)[3] & mask) == (self.modes[3] & mask)

    def close(self) -> None:
        if self.process.poll() is None:
            with contextlib.suppress(OSError):
                os.killpg(self.process.pid, signal.SIGKILL)
            self.process.wait(timeout=5)
        for fd in (self.master, self.slave):
            with contextlib.suppress(OSError):
                os.close(fd)


needs_a_terminal = pytest.mark.skipif(
    sys.platform == "win32", reason="there is no pseudo-terminal to run it on"
)


@needs_a_terminal
def test_login_on_a_real_terminal_is_chosen_with_the_arrows(home: Path) -> None:
    endpoint = Endpoint()
    term = Terminal(["login", "--url", f"{endpoint.url}/v1", "--name", "gateway"], home)
    try:
        term.expect("╭─ API ─")
        term.expect("❯ 1. OpenAI-compatible  Most gateways and local servers")
        term.expect("↑↓ to move · enter to choose · esc to cancel")
        term.send(DOWN)
        term.expect("❯ 2. Anthropic")
        term.send(UP)
        term.expect("❯ 1. OpenAI-compatible")
        term.send(ENTER)

        term.expect("  API             OpenAI-compatible")
        term.expect("╭─ API key ─")
        term.send(WRONG)  # typing starts the answer: the row under the choices opens
        term.expect(f"{'•' * len(WRONG)}  {len(WRONG)} characters, not shown")
        term.send(ENTER)
        term.expect("⚠ 127.0.0.1")
        term.expect("did not accept that key. Try again.")
        term.expect("╭─ API key ─")
        term.send(f"\x1b[200~{KEY}\n\x1b[201~")  # pasted, with the line break a copy brings
        term.expect(f"{len(KEY)} characters, not shown")
        term.send(ENTER)

        term.expect("╭─ Model ─")
        term.expect("❯ 1. gpt-test")
        term.send("2")
        term.expect("❯ 2. llama-test")
        term.send(ENTER)
        code = term.wait()
        restored = term.restored()
    finally:
        term.close()
        endpoint.close()

    assert code == 0, term.text
    assert [row.rstrip() for row in term.screen()] == [
        "",
        "  API             OpenAI-compatible",
        f"  API key         {len(WRONG)} characters, not shown",
        f"  ⚠ 127.0.0.1:{endpoint.url.rsplit(':', 1)[1]} did not accept that key. Try again.",
        f"  API key         {len(KEY)} characters, not shown",
        "  Model           llama-test",
        "",
        "  ✓ Connected gateway.",
        "    Stored in ~/home/credentials.json, readable by you only.",
        "    Sessions start on gateway:llama-test.",
        "    Other models: /model inside a session.",
    ], "the dialogs are gone; the answers and the ending stay"
    assert KEY not in term.raw and WRONG not in term.raw, "a key is never written to the terminal"
    assert restored, "the terminal is handed back as it was"
    made = connections.load()["gateway"]
    assert (made.api_key, made.default_model) == (KEY, "llama-test")


@needs_a_terminal
@pytest.mark.parametrize(("key", "status"), [(ESC, 1), (CTRL_C, 130)])
def test_a_real_terminal_is_handed_back_when_the_sign_in_is_left(
    home: Path, key: str, status: int
) -> None:
    term = Terminal(["login", "anthropic"], home)
    try:
        term.expect("╭─ API key ─")
        term.expect("enter to confirm · esc to cancel")
        term.send(key)
        code = term.wait()
        restored = term.restored()
    finally:
        term.close()

    assert code == status
    assert [row.rstrip() for row in term.screen()] == [
        "",
        "  Sign-in cancelled. Nothing was stored.",
    ], "the dialog is gone"
    assert restored and term.raw.rstrip().endswith("\x1b[?2004l\r\n  Sign-in cancelled. Nothing "
                                                   "was stored.")  # fmt: skip
    assert connections.load() == {}


@needs_a_terminal
def test_a_terminal_that_is_closed_ends_the_sign_in(home: Path) -> None:
    term = Terminal(["login", "anthropic"], home)
    try:
        term.expect("enter to confirm · esc to cancel")
        os.close(term.slave)
        os.close(term.master)  # the window is gone, and nothing says so but the read
        term.slave = term.master = -1
        started = time.monotonic()
        term.process.wait(timeout=20)
    finally:
        term.close()

    assert time.monotonic() - started < 10, "it does not wait for keys that cannot come"
    assert connections.load() == {}


@needs_a_terminal
def test_a_terminal_that_cannot_draw_gets_the_numbered_lines(home: Path) -> None:
    term = Terminal(["login", "--all"], home, columns=38)
    try:
        term.expect("  2. Anthropic")
        term.expect("A number, or type another. Leave empty to cancel.")
        term.send("\n")
        code = term.wait()
    finally:
        term.close()

    assert code == 1 and "╭" not in term.text
