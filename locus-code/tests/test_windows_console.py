# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``locus`` in a real Windows console: the sign-in dialogs, the first run, and a session.

What ``test_login_terminal.py`` proves on a pseudo-terminal is proven here in
a console, 80 columns wide. The launcher runs in a console of its own, opened
by the driver of the client's end-to-end run (``client/test/e2e/conpty.py``),
which needs ``pywinpty`` where the tests run (``pip install pywinpty``); they
are skipped without it, and off Windows.

``LOCUS_E2E_CONSOLE=winpty`` runs them in a console of the older kind, the
console window, in place of the pseudo-console a terminal gives.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from conftest import SRC
from locus_code import mark
from locus_code.engine import connections
from locus_code.engine.connections import Connection
from test_login_terminal import KEY, WRONG, Endpoint

E2E = SRC.parent / "client" / "test" / "e2e"
BUNDLE = SRC.parent / "client" / "dist" / "cli.js"

conpty: Any = None
if (
    sys.platform == "win32"
    and (E2E / "conpty.py").is_file()
    and importlib.util.find_spec("winpty") is not None
):
    sys.path.insert(0, str(E2E))
    import conpty

pytestmark = pytest.mark.skipif(conpty is None, reason="needs a Windows console and pywinpty")

#: The console window of old, in place of what Windows Terminal gives a program.
OLDER = os.environ.get("LOCUS_E2E_CONSOLE", "").lower() == "winpty"
DOWN, UP, ENTER, ESC, CTRL_C = "\x1b[B", "\x1b[A", "\r", "\x1b", "\x03"
CODES = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

# Runs the launcher in the console it was started in, and writes what the console keeps
# for its programs before the launcher and after it.
WRAPPER = """import ctypes, json, signal, subprocess, sys
from ctypes import wintypes

kernel = ctypes.windll.kernel32
kernel.GetStdHandle.restype = wintypes.HANDLE
kernel.GetConsoleMode.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))


def modes():
    found = []
    for which in (-10, -11):
        mode = wintypes.DWORD()
        kernel.GetConsoleMode(kernel.GetStdHandle(which), ctypes.byref(mode))
        found.append(mode.value)
    return found


signal.signal(signal.SIGINT, signal.SIG_IGN)
before = modes()
code = subprocess.call([sys.executable, "-m", "locus_code", *sys.argv[2:]])
with open(sys.argv[1], "w", encoding="utf-8") as kept:
    json.dump({"before": before, "after": modes()}, kept)
sys.exit(code)
"""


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


class Console:
    """``locus`` in a console of its own: its screen, and keys to send it."""

    def __init__(
        self,
        argv: list[str],
        home: Path,
        columns: int = 80,
        rows: int = 30,
        *,
        colour: bool = False,
        cwd: Path | None = None,
        **more: str,
    ) -> None:
        self._kept = home.parent / "console-modes.json"
        wrapper = home.parent / "in_the_console.py"
        wrapper.write_text(WRAPPER, encoding="utf-8")
        # The console of a person, wherever this runs: no terminal or locale is named but
        # by the test, and on a build server (CI set) the interface would draw nothing
        # that changes.
        named = ("TERM", "LANG", "LC_ALL", "LC_CTYPE", "NO_COLOR", *mark.NAMED_ON_WINDOWS)
        named += ("CI", "CONTINUOUS_INTEGRATION")
        env = {
            name: value
            for name, value in os.environ.items()
            if name not in named and not name.startswith("PYTHON")
        }
        env.update(
            USERPROFILE=str(home.parent),
            HOME=str(home.parent),
            LOCUS_CODE_HOME=str(home),
            PYTHONPATH=str(SRC),
            **more,
        )
        if not colour:
            env["NO_COLOR"] = "1"
        if not OLDER:
            # A pseudo-console is what Windows Terminal gives a program, and it says so.
            env["WT_SESSION"] = "7b1d5e2a-3c4f-4a6b-8d9e-0f1a2b3c4d5e"
        command = [sys.executable, str(wrapper), str(self._kept), *argv]
        self.term = conpty.Terminal(command, columns, rows, env=env, cwd=str(cwd or home.parent))

    @property
    def raw(self) -> str:
        return str(self.term.raw)

    def said(self) -> str:
        """Everything that was written, without the codes that move the cursor."""
        return CODES.sub("", self.raw)

    def rows(self) -> list[str]:
        """What a person sees now, down to the last row written."""
        return [row.rstrip() for row in str(self.term.screen.text()).rstrip("\n").split("\n")]

    def _state(self) -> str:
        """What there is to know when something expected did not come."""
        code = self.term.process.poll()
        running = [conpty.command_of(pid) for pid in conpty.descendants(self.term.process.pid)]
        how = "still running" if code is None else f"ended with status {code}"
        return f"the launcher {how}; below it: {running}\nlast written: {self.raw[-600:]!r}"

    def see(self, *needles: str, seconds: float = 30.0) -> None:
        """Wait until every one of ``needles`` is on the screen."""
        deadline = time.monotonic() + seconds
        while True:
            shown = str(self.term.screen.text())
            if all(needle in shown for needle in needles):
                return
            if time.monotonic() > deadline or self.term.process.poll() is not None:
                missing = [needle for needle in needles if needle not in shown]
                raise AssertionError(f"{missing} not on the screen:\n{shown}\n{self._state()}")
            self.term.pump(0.05)

    def hear(self, needle: str, seconds: float = 30.0) -> None:
        """Wait until ``needle`` was written, wherever the console broke the line."""

        def packed(text: str) -> str:
            return "".join(text.split())

        deadline = time.monotonic() + seconds
        while packed(needle) not in packed(self.said()):
            if time.monotonic() > deadline:
                raise AssertionError(f"{needle!r} was not written:\n{self.said()}\n{self._state()}")
            self.term.pump(0.05)

    def send(self, keys: str) -> None:
        self.term.send(keys)

    def type(self, text: str) -> None:
        self.term.type(text)

    def wait(self, seconds: float = 30.0) -> int:
        code = self.term.wait_exit(seconds)
        assert code is not None, f"still running:\n{self.term.screen.text()}"
        return int(code)

    def handed_back(self) -> bool:
        """Whether the console keeps for its programs what it kept before the launcher."""
        kept = json.loads(self._kept.read_text(encoding="utf-8"))
        return bool(kept["before"] == kept["after"])

    def close(self) -> None:
        self.term.close()


# ---------------------------------------------------------------- sign-in --


def test_login_in_a_console_is_chosen_with_the_arrows(home: Path) -> None:
    endpoint = Endpoint()
    port = endpoint.url.rsplit(":", 1)[1]
    term = Console(["login", "--url", f"{endpoint.url}/v1", "--name", "gateway"], home)
    try:
        term.see(
            "╭─ API ─", "❯ 1. OpenAI-compatible", "↑↓ to move · enter to choose · esc to cancel"
        )
        term.send(DOWN)
        term.see("❯ 2. Anthropic")
        term.send(UP)
        term.see("❯ 1. OpenAI-compatible")
        term.send(ENTER)

        term.see("  API             OpenAI-compatible", "╭─ API key ─")
        term.type(WRONG)  # typing starts the answer: the row under the choices opens
        term.see(f"{'•' * len(WRONG)}  {len(WRONG)} characters, not shown")
        term.send(ENTER)
        term.see("did not accept that key. Try again.", "╭─ API key ─", "❯ 1. No key")
        term.send(f"\x1b[200~{KEY}\r\n\x1b[201~")  # pasted, with the line break a copy brings
        term.see(f"{'•' * len(KEY)}  {len(KEY)} characters, not shown")
        term.send(ENTER)

        term.see("╭─ Model ─", "❯ 1. gpt-test")
        term.send("2")
        term.see("❯ 2. llama-test")
        term.send(ENTER)
        code = term.wait()
    finally:
        term.close()
        endpoint.close()

    assert code == 0, term.said()
    assert term.rows() == [
        "",
        "  API             OpenAI-compatible",
        f"  API key         {len(WRONG)} characters, not shown",
        f"  ⚠ 127.0.0.1:{port} did not accept that key. Try again.",
        f"  API key         {len(KEY)} characters, not shown",
        "  Model           llama-test",
        "",
        "  ✓ Connected gateway.",
        "    Stored in ~\\home\\credentials.json, readable by you only.",
        "    Sessions start on gateway:llama-test.",
        "    Other models: /model inside a session.",
    ], "the dialogs are gone; the answers and the ending stay"
    assert KEY not in term.raw and WRONG not in term.raw, "a key is never written to the console"
    assert term.handed_back(), "the console is handed back as it was"
    made = connections.load()["gateway"]
    assert (made.api_key, made.default_model) == (KEY, "llama-test")


@pytest.mark.parametrize(("key", "status"), [(ESC, 1), (CTRL_C, 130)])
def test_a_console_is_handed_back_when_the_sign_in_is_left(
    home: Path, key: str, status: int
) -> None:
    term = Console(["login", "anthropic"], home)
    try:
        term.see("╭─ API key ─", "enter to confirm · esc to cancel")
        term.send(key)
        code = term.wait()
    finally:
        term.close()

    assert code == status
    assert term.rows() == ["", "  Sign-in cancelled. Nothing was stored."], "the dialog is gone"
    assert term.handed_back()
    assert connections.load() == {}


def test_a_console_window_that_is_closed_ends_the_sign_in(home: Path) -> None:
    term = Console(["login", "anthropic"], home)
    try:
        term.see("enter to confirm · esc to cancel")
        term.term.close_window()
        started = time.monotonic()
        ended = term.term.process.wait(20)
    finally:
        term.close()

    assert ended is not None, "it does not wait for keys that cannot come"
    assert time.monotonic() - started < 15
    assert connections.load() == {}


def test_a_console_too_narrow_for_the_dialog_gets_the_numbered_lines(home: Path) -> None:
    term = Console(["login", "--all"], home, columns=38)
    try:
        term.hear("  3. Anthropic")
        term.hear("Leave empty to cancel.")
        term.send(ENTER)
        code = term.wait()
    finally:
        term.close()

    assert code == 1 and "╭" not in term.said()
    assert term.handed_back()


def test_logout_in_a_console_asks_which_sign_in(home: Path) -> None:
    connections.save(Connection("anthropic", "anthropic", api_key=KEY))
    connections.save(Connection("gateway", "custom", base_url="https://g", default_model="m"))
    term = Console(["logout"], home)
    try:
        term.see("╭─ Sign out ─", "❯ 1. anthropic", "↑↓ to move · enter to choose · esc to cancel")
        term.send(DOWN)
        term.see("❯ 2. gateway")
        term.send(ENTER)
        code = term.wait()
    finally:
        term.close()

    assert code == 0, term.said()
    assert term.rows() == ["", "  ✓ Signed out of gateway: its stored sign-in was removed."]
    assert term.handed_back()
    assert list(connections.load()) == ["anthropic"]


# -------------------------------------------------------------- first run --


def test_the_first_run_in_a_console_welcomes_in_colour_and_asks_in_a_dialog(
    home: Path, project: Path
) -> None:
    if shutil.which("node") is None:
        pytest.skip("the first run looks for Node.js before it asks anything")
    # Any file stands for the interface here: it is looked for, and not started.
    term = Console(
        [], home, rows=50, colour=True, cwd=project, LOCUS_CODE_CLIENT=str(Path(__file__))
    )
    try:
        term.see("Welcome to Locus Code", "To start, connect a model.", "╭─ Sign in ─")
        term.see("↑↓ to move · enter to choose · esc to cancel")
        welcome = "\n".join(term.rows())
        term.send(ESC)
        term.hear("No model is connected.")
        code = term.wait()
    finally:
        term.close()

    assert code != 0
    # The mark is drawn where the terminal names itself; the console window stays without.
    assert (mark.ROWS[2][0] in welcome) is (not OLDER)
    # A pseudo-console passes on what was written; the console window shows what it made of it.
    assert OLDER or "\x1b[1mWelcome to Locus Code" in term.raw, "colour is written"
    assert "[1m" not in welcome and "[0m" not in welcome, "and obeyed, not shown as letters"
    assert term.term.screen.wraps == 0, "nothing wraps on 80 columns"
    assert term.handed_back()
    assert connections.load() == {}


# ---------------------------------------------------------------- a session --


def test_a_session_started_by_the_launcher_answers_in_a_console(home: Path, project: Path) -> None:
    if shutil.which("node") is None or not BUNDLE.is_file():
        pytest.skip("needs Node.js and the built client (cd client && npm run build)")
    term = Console(
        ["--model", "demo:coder"], home, rows=30, cwd=project, LOCUS_CODE_CLIENT=str(BUNDLE)
    )
    try:
        term.see("/help for commands", "model demo:coder", seconds=60)
        term.type("hello")
        term.send(ENTER)
        term.hear("This is the offline demo model", 60)
        term.term.wait_gone("esc to interrupt", 30)
        # The launcher, the interface it started, and the engine the interface started.
        below = conpty.descendants(term.term.process.pid)
        started = sorted(conpty.command_of(pid).lower() for pid in below)
        term.send(CTRL_C)
        term.see("Press Ctrl+C again to exit")
        term.send(CTRL_C)
        code = term.wait()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and any(conpty.alive(pid) for pid in below):
            conpty.nap(0.1)
        left = [conpty.command_of(pid) for pid in below if conpty.alive(pid)]
    finally:
        term.close()

    assert code == 0, term.said()
    assert started.count("node.exe") == 1 and started.count("python.exe") >= 2, started
    assert not left, "the interface and its engine end with the session"
    assert term.handed_back(), "the console is handed back as it was"
