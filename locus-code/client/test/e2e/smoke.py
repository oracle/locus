#!/usr/bin/env python3
# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""End-to-end check of the built client under a pseudo-terminal.

Starts `dist/cli.js` in a pseudo-terminal, types as a person would and reads
the screen through the small emulator in vt.py. Standard library only.

    python3 test/e2e/smoke.py                  mock engine, 80x24 and 120x40
    python3 test/e2e/smoke.py --engine real    the Python engine with its offline demo model
    python3 test/e2e/smoke.py --size 100x30    another size (repeatable)
    python3 test/e2e/smoke.py --frames         print the captured screens
    python3 test/e2e/smoke.py --debug          keep the client's debug log and say where it is
    python3 test/e2e/smoke.py --cli PATH       test another copy of the bundle (the packaged one)

On Windows the client runs in a console of its own (conpty.py; `pip install
pywinpty` where the run happens). What only POSIX has is left out there: a
signal that asks the client to end, and suspending under a shell with job
control. In their place the console window is closed in the middle of a turn,
and the client is started from cmd and from PowerShell.

The exit status is 0 when every check passed.
"""

from __future__ import annotations

import argparse
import faulthandler
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from vt import CTRL_C, DOWN, ENTER, ESC, SHIFT_TAB, TAB, UP  # noqa: E402

# Windows has no pseudo-terminal: there the client runs in a console of its
# own (conpty.py), and the processes it started are found another way.
WINDOWS = os.name == "nt"
if WINDOWS:
    import conpty as host
else:
    import vt as host
Terminal = host.Terminal
alive = host.alive

CLIENT = HERE.parents[1]
REPO = CLIENT.parent
CLI = CLIENT / "dist" / "cli.js"
MOCK = CLIENT / "dist-test" / "mock-engine.js"

# The first row of the Locus mark in the banner (see src/render/mark.ts).
MARK_TOP = "⣠⠞⠳⣄"
# On Windows the mark is drawn by a terminal that names itself with one of these.
NAMES_A_TERMINAL = ("WT_SESSION", "TERM_PROGRAM", "TERMINAL_EMULATOR")
# The console window of old, in place of a pseudo-console (see conpty.py).
OLDER_CONSOLE = WINDOWS and os.environ.get("LOCUS_E2E_CONSOLE", "").lower() == "winpty"
# The banner shows the mark from this size up; under it the banner is compact.
MARK_MIN = (60, 16)

# A shell with job control on the pseudo-terminal, to suspend the client from.
JOB_CONTROL_SHELL = (
    "import fcntl, os, termios\n"
    "fcntl.ioctl(0, termios.TIOCSCTTY, 0)\n"
    "os.execv('/bin/bash', ['bash', '--norc', '--noprofile', '-i'])\n"
)
SHELL_PROMPT = "SHELL$"

# The shells of Windows a person starts the client from, each with the prompt above.
_POWERSHELL = [
    "-NoLogo",
    "-NoProfile",
    "-NoExit",
    "-Command",
    f"function prompt {{ '{SHELL_PROMPT} ' }}",
]
WINDOWS_SHELLS = {
    "cmd": ["cmd.exe", "/D"],
    "powershell": ["powershell.exe", *_POWERSHELL],
    "pwsh": ["pwsh.exe", *_POWERSHELL],
}
# What a console keeps for the programs in it, printed by a program run in it:
# asked before the client is started from a shell and after it has left.
MODES = "modes.py"
MODES_LINE = r"console input=0x[0-9a-f]+ output=0x[0-9a-f]+"
CONSOLE_MODES = """import ctypes
from ctypes import wintypes

kernel = ctypes.windll.kernel32
kernel.GetStdHandle.restype = wintypes.HANDLE
kernel.GetConsoleMode.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
found = []
for which in (-10, -11):
    mode = wintypes.DWORD()
    kernel.GetConsoleMode(kernel.GetStdHandle(which), ctypes.byref(mode))
    found.append(mode.value)
print("console input=%#06x output=%#06x" % tuple(found))
"""

# A 1x1 PNG, and the marks a terminal puts around pasted text.
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000"
    "000d4944415478da6338ee66f21f00055a024126902e400000000049454e44ae426082"
)
# Erases a whole row. A frame that rewrites every row under the transcript
# writes it once for each, some thirty times a second while a turn runs.
ERASE_ROW = "\x1b[2K"
# Whole rows a turn may erase in a second, on average, and still count as steady.
ERASED_A_SECOND = 10
PASTE_START = "\x1b[200~"
PASTE_END = "\x1b[201~"

CALC = """def add(a, b):
    return a + b


def subtract(a, b):
    return a - b
"""


#: The seconds one run is given, by engine. The runs of the mock engine take
#: about ten; a model answers the real one, in its own time.
FLOW_LIMIT = {"mock": 180, "real": 1800}


class Stop(Exception):
    """A step could not go on; the run is closed and reported."""


def command_of(pid: int) -> str:
    return subprocess.run(
        ["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True, check=False
    ).stdout.strip()


def state_of(pid: int) -> str:
    """The process state letters of `ps` (T: stopped)."""
    return subprocess.run(
        ["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, check=False
    ).stdout.strip()


def descendants(pid: int) -> list[int]:
    """Every process below `pid`, children first."""
    found: list[int] = []
    queue = [pid]
    while queue:
        result = subprocess.run(
            ["pgrep", "-P", str(queue.pop(0))], capture_output=True, text=True, check=False
        )
        kids = [int(line) for line in result.stdout.split()]
        found.extend(kids)
        queue.extend(kids)
    return found


if WINDOWS:
    command_of = host.command_of
    descendants = host.descendants


#: A pause. On Windows it is not ``time.sleep``, and the console driver says why: ``conpty.nap``.
nap = host.nap


def named(pids: list[int]) -> list[str]:
    """Each process with the program it runs: what a failed check has to say."""
    return [f"{pid} ({command_of(pid).strip() or 'no name'})" for pid in pids]


def dragged(path: Path) -> str:
    """What a terminal types for a file dragged into it: its path, as one word."""
    if WINDOWS:
        return f'"{path}"'
    return str(path).replace(" ", "\\ ")


class Run:
    """One client process in one terminal size, with its checks."""

    def __init__(
        self,
        label: str,
        columns: int,
        rows: int,
        engine: str,
        engine_env: dict[str, str],
        colour: bool,
        frames: bool,
        debug: bool,
        argv: list[str] | None = None,
        root: Path | None = None,
        shell: str = "",
    ) -> None:
        self.label = label
        self.columns = columns
        self.rows = rows
        self.colour = colour
        self.show_frames = frames
        self.failures: list[str] = []
        self.passed = 0
        self.frames: dict[str, str] = {}
        self.step_name = "start"
        self.settings = (engine, engine_env, colour, frames, debug)

        # A private home: the workspace shows as ~/project and nothing of the
        # person's own settings, history or sessions is read or written.
        self.owns_root = root is None
        self.root = root or Path(os.path.realpath(tempfile.mkdtemp(prefix="locus-code-e2e-")))
        self.workspace = self.root / "project"
        if self.owns_root:
            (self.workspace / "src").mkdir(parents=True)
            (self.workspace / "src" / "calc.py").write_text(CALC)
            (self.workspace / "README.md").write_text("# Project\n\nA small calculator.\n")
        self.home = self.root / ".locus"
        #: How the client shows the workspace: under the home folder, with the system's slash.
        self.shown = "~\\project" if WINDOWS else "~/project"

        # The terminal of a person, wherever this runs. On a build server the
        # interface would otherwise draw nothing that changes: with CI or
        # CONTINUOUS_INTEGRATION set, it prints only what scrolls away.
        dropped = ("LOCUS_", "FORCE_COLOR", "NO_COLOR", "COLORTERM")
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(dropped) and key not in ("CI", "CONTINUOUS_INTEGRATION")
        }
        env.update(HOME=str(self.root), LOCUS_CODE_HOME=str(self.home))
        # The marks are the same on every machine, whatever fonts it has.
        env["LOCUS_CODE_GLYPHS"] = "full"
        if WINDOWS:
            # A console of Windows names no terminal and no locale, and the
            # home folder of a person is in a variable of its own.
            for name in ("TERM", "LANG", "LC_ALL", "LC_CTYPE", *NAMES_A_TERMINAL):
                env.pop(name, None)
            env["USERPROFILE"] = str(self.root)
            # A pseudo-console is what Windows Terminal gives a program, and
            # Windows Terminal says so. The console of the older kind is the
            # console window, which names nothing: there the banner is compact.
            if not OLDER_CONSOLE:
                env["WT_SESSION"] = "5d2f7c1e-8a4b-4c3d-9e6f-0a1b2c3d4e5f"
        else:
            env.update(TERM="xterm-256color", LANG="en_US.UTF-8")
        if not colour:
            env["NO_COLOR"] = "1"
        elif not WINDOWS:
            env["COLORTERM"] = "truecolor"
        env.update(engine_env)
        command = [
            "node",
            str(CLI),
            "--engine",
            engine,
            *(["--debug"] if debug else []),
            *(argv or []),
        ]
        self.debug = debug
        # Under a shell the client is started by typing this line at its prompt.
        self.client_command = shlex.join(command)
        if shell in WINDOWS_SHELLS:
            command = self.under_windows_shell(shell, env, engine)
        elif shell:
            env["PS1"] = f"{SHELL_PROMPT} "
            env["BASH_SILENCE_DEPRECATION_WARNING"] = "1"
            # A bash of version 5.1 or later turns bracketed paste on at every
            # prompt of its own. The run checks what the client leaves behind
            # when it is suspended, so the shell is told to keep out of it.
            inputrc = self.root / "inputrc"
            inputrc.write_text("set enable-bracketed-paste off\n", encoding="utf-8")
            env["INPUTRC"] = str(inputrc)
            command = [sys.executable, "-c", JOB_CONTROL_SHELL]
        self.term = Terminal(command, columns, rows, env=env, cwd=str(self.workspace))

    def under_windows_shell(self, shell: str, env: dict[str, str], engine: str) -> list[str]:
        """The command of a Windows shell, in which the client is then typed.

        The line typed has to read the same in cmd and in PowerShell, whose
        quoting differs: the engine goes in the environment, and what is left
        is a program and one path between double quotes.
        """
        env["LOCUS_CODE_ENGINE"] = engine
        self.client_command = f'node "{CLI}"'
        env["PROMPT"] = f"{SHELL_PROMPT.replace('$', '$$')}$S"
        env["POWERSHELL_UPDATECHECK"] = "Off"
        env["POWERSHELL_TELEMETRY_OPTOUT"] = "1"
        # The program that prints the console modes, run as `python ..\modes.py`.
        env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
        (self.root / MODES).write_text(CONSOLE_MODES, encoding="utf-8")
        return WINDOWS_SHELLS[shell]

    # Checks --------------------------------------------------------------------

    def step(self, name: str) -> None:
        self.step_name = name

    def check(self, ok: bool, what: str) -> bool:
        if ok:
            self.passed += 1
        else:
            self.failures.append(f"[{self.label}] {self.step_name}: {what}")
        return ok

    def text(self, where: str = "screen") -> str:
        return self.term.screen.text() if where == "screen" else self.term.screen.transcript()

    def wait(self, needle: str, timeout: float = 20.0, where: str = "screen") -> None:
        """Waits for text; a step cannot go on without it."""
        if not self.check(
            self.term.wait_for(needle, timeout, where),
            f"expected {needle!r} on the {where} within {timeout:.0f}s",
        ):
            raise Stop(needle)

    def see(self, needle: str, where: str = "screen") -> bool:
        return self.check(needle in self.text(where), f"expected {needle!r} on the {where}")

    def see_wrapped(self, needle: str, where: str = "screen") -> bool:
        """Like `see`, for a sentence that a narrow terminal may break across lines."""
        flowed = " ".join(self.text(where).split())
        return self.check(needle in flowed, f"expected {needle!r} on the {where}")

    def absent(self, needle: str, where: str = "screen") -> bool:
        return self.check(
            needle not in self.text(where), f"did not expect {needle!r} on the {where}"
        )

    def banner(self) -> None:
        """The banner carries the Locus mark on a terminal large enough for it."""
        if self.columns >= MARK_MIN[0] and self.rows >= MARK_MIN[1] and not OLDER_CONSOLE:
            self.see(f"│ {' ' * 4}{MARK_TOP}{' ' * 4}  Locus Code  v")
            self.absent("● Locus Code  v")
        else:
            self.see("│ ● Locus Code  v")
            self.absent(MARK_TOP)

    def idle(self, timeout: float = 30.0) -> None:
        """Waits until the turn is over: no working line and no dialog."""
        deadline = time.monotonic() + timeout
        quiet_since: float | None = None
        while time.monotonic() < deadline:
            self.term.pump(0.05)
            screen = self.term.screen.text()
            busy = (
                "esc to interrupt" in screen
                or "Stopping…" in screen
                or "Do you want to proceed?" in screen
            )
            if busy:
                quiet_since = None
            elif quiet_since is None:
                quiet_since = time.monotonic()
            elif time.monotonic() - quiet_since > 0.4:
                self.passed += 1
                return
        self.check(False, f"the turn did not end within {timeout:.0f}s")
        raise Stop("idle")

    def submit(self, text: str) -> None:
        self.term.type(text)
        self.term.pump(0.05)
        self.term.send(ENTER)

    def steady(self, written: int, started: float) -> None:
        """While a turn ran, the frames wrote the rows that changed and left the others.

        `written` is how much output there was when the turn began, `started`
        the time. A frame that erases every row under the transcript before
        it writes them back is seen half-drawn by a terminal that shows it in
        pieces: the prompt flashes for as long as the agent works.
        """
        if WINDOWS:
            # A console of Windows draws the screen itself: the output is not the client's.
            return
        erased = self.term.raw[written:].count(ERASE_ROW)
        seconds = max(1.0, time.monotonic() - started)
        self.check(
            erased <= ERASED_A_SECOND * seconds,
            f"{erased} whole rows erased in {seconds:.1f}s of a turn: the frames rewrite every row",
        )

    def frame(self, name: str) -> None:
        self.term.pump(0.25)
        body = "\n".join(self.term.screen.lines())
        self.frames[name] = body
        if self.show_frames:
            print(f"----- {self.label}: {name} -----")
            print(body.rstrip("\n"))
            print("-----")

    # The end -------------------------------------------------------------------

    def leave(self, expected_code: int = 0) -> None:
        """Ctrl+C twice, then everything a clean exit must leave behind."""
        self.step("exit")
        term = self.term
        engine_tree = descendants(term.process.pid)
        self.check(len(engine_tree) >= 1, "the client has an engine process")
        term.send(CTRL_C)
        self.wait("Press Ctrl+C again to exit", 5)
        term.send(CTRL_C)
        self.finish(engine_tree, expected_code)

    def finish(self, engine_tree: list[int], expected_code: int) -> None:
        term = self.term
        code = term.wait_exit(12)
        self.check(code == expected_code, f"exit status {expected_code}, got {code}")
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline and any(alive(pid) for pid in engine_tree):
            nap(0.1)
        left = named([pid for pid in engine_tree if alive(pid)])
        self.check(not left, f"no engine process remains, still running: {left}")
        if not WINDOWS:
            # A console keeps its modes where only a program in it can read them:
            # windows_shell_flow starts the client from a shell and asks there.
            self.check(term.terminal_restored(), "the terminal is back in line mode")
        self.check(term.screen.cursor_visible, "the cursor is visible again")
        self.check(not term.screen.bracketed_paste, "bracketed paste is switched off")
        self.check(
            term.screen.wraps == 0,
            f"no line ran past column {self.columns} ({term.screen.wraps} wrapped)",
        )
        longest = max((len(line) for line in term.screen.transcript().split("\n")), default=0)
        self.check(longest <= self.columns, f"the longest line has {longest} characters")
        # A console of the older kind writes its own drawing of the screen,
        # styles included: what the client wrote cannot be read there.
        if not self.colour and getattr(term, "kind", "") != "winpty":
            styled = re.findall(r"\x1b\[[0-9;]*m", term.raw)
            self.check(
                not styled, f"NO_COLOR: no colour or style sequence is written, got {styled[:3]}"
            )

    def successor(self, argv: list[str]) -> Run:
        """A second client on the same home and workspace, after this one has exited."""
        engine, engine_env, colour, frames, debug = self.settings
        self.term.close()
        return Run(
            self.label,
            self.columns,
            self.rows,
            engine,
            engine_env,
            colour,
            frames,
            debug,
            argv,
            self.root,
        )

    def adopt(self, other: Run) -> None:
        """Takes over the results of a successor."""
        self.passed += other.passed
        self.failures.extend(other.failures)
        self.frames.update(other.frames)

    def close(self) -> None:
        self.term.close()
        if not self.owns_root:
            return
        if self.debug:
            print(f"[{self.label}] debug log under {self.home / 'logs'}")
        else:
            shutil.rmtree(self.root, ignore_errors=True)


# Scenarios against the mock engine ----------------------------------------------


def mock_flow(run: Run) -> None:
    term = run.term

    run.step("banner")
    run.wait("/help for commands")
    run.see("Locus Code")
    run.see(run.shown)
    run.see("model oci:openai.gpt-4.1")
    run.banner()
    run.frame("banner")

    run.step("tab takes the example shown in an empty prompt")
    run.wait('│ > Try "')
    shown = re.search(r'│ > Try "(.+?)"', run.text())
    example = shown.group(1) if shown else ""
    run.check(bool(example), "the empty prompt shows an example to try")
    run.see("tab to use it")
    term.send(TAB)
    run.wait(f"│ > {example}")
    run.absent('Try "')
    run.frame("the example in the prompt")
    term.send(CTRL_C)
    run.wait('│ > Try "')

    run.step("/effort: a level chosen from the list")
    run.absent("effort")
    run.submit("/effort")
    run.wait("Effort for gpt-4.1")
    run.see("more thought on each step")
    run.see("default  (current)")
    run.frame("effort list")
    term.send(UP)
    term.send(ENTER)
    run.wait("Effort is now high", where="transcript")
    run.wait("gpt-4.1 · high effort")
    run.absent("Effort for gpt-4.1")

    run.step("streamed answer")
    written, started = len(term.raw), time.monotonic()
    run.submit("why does the login test fail on CI?")
    run.wait("esc to interrupt", 10)
    run.wait("session.expires_at = now() + TTL", where="transcript")
    run.idle()
    run.steady(written, started)
    run.see("> why does the login test fail on CI?", "transcript")
    run.see("● Session handling", "transcript")
    run.see("│ src/auth/login.py", "transcript")
    run.absent("**two places**", "transcript")
    run.frame("streamed answer")

    run.step("permission: allow an edit")
    run.submit("edit")
    run.wait("Do you want to proceed?")
    run.see("Edit file")
    run.see("Update src/auth/session.py (")
    run.see("❯ 1. Yes")
    run.frame("permission dialog")
    term.send(ENTER)
    run.wait("Updated src/auth/session.py with", where="transcript")
    run.wait("renews the session row together", where="transcript")
    run.idle()
    run.absent("Do you want to proceed?")
    run.frame("tool call with diff")

    run.step("permission: decline and say what to do instead")
    run.submit("write")
    run.wait("Do you want to proceed?")
    run.see("Create file")
    run.see("Create notes/todo.md (4 lines)")
    term.send("3")
    run.wait("type what to do instead")
    term.type("use tabs instead")
    run.wait("enter to send")
    run.frame("feedback entry")
    term.send(ENTER)
    run.wait("Understood: use tabs instead", where="transcript")
    run.idle()
    run.see("> use tabs instead", "transcript")

    run.step("mode cycling")
    term.send(SHIFT_TAB)
    run.wait("accept edits on")
    term.send(SHIFT_TAB)
    run.wait("plan mode on")
    term.send(SHIFT_TAB)
    run.wait("auto mode on")
    run.submit("/status")
    run.wait("Auto-mode check", where="transcript")
    run.see("on, no call looked at yet", "transcript")
    for _ in range(4):
        if "mode on" not in run.text() and "accept edits on" not in run.text():
            break
        term.send(SHIFT_TAB)
        term.pump(0.4)
    run.absent("plan mode on")

    run.step("interrupt")
    run.submit("slow")
    run.wait("Bash(sleep 30)")
    run.wait("esc to interrupt")
    term.pump(0.5)
    term.send(ESC)
    run.check(term.wait_gone("esc to interrupt", 10), "the working line goes away after esc")
    run.idle()
    run.see("Interrupted", "transcript")
    run.frame("after interrupt")

    run.leave()


def mock_swarm_flow(run: Run) -> None:
    """Several subagents at once: their rows under the prompt, and the keys on them."""
    term = run.term
    run.step("banner")
    run.wait("/help for commands")

    run.step("rows under the prompt")
    written, started = len(term.raw), time.monotonic()
    run.submit("swarm")
    run.wait(" Map the printer · explorer · ")
    screen = run.text().splitlines()
    box = max(i for i, ln in enumerate(screen) if ln.startswith("╰"))
    under = [ln for ln in screen[box + 1 :] if ln.strip()]
    rows = [ln for ln in under if " · explorer · " in ln]
    run.check(len(rows) == 3, f"three rows under the prompt, saw {rows}")
    run.check(
        [ln.split(" · ")[0].strip(" ●○") for ln in rows]
        == ["Map the parser", "Map the lexer", "Map the printer"],
        f"the rows name the subagents in the order they started: {rows}",
    )
    run.check(all("Read(src/" in ln for ln in rows), f"each row says the call being made: {rows}")
    above = "\n".join(screen[:box])
    for part in ("parser", "lexer", "printer"):
        run.check(f"Task(Map the {part})" in above, f"the transcript keeps a row for the {part}")
    run.check("Read(src/" not in above, "the calls are not listed above the prompt")
    run.absent("earlier tool use")
    run.frame("swarm rows")

    run.step("down moves onto the rows")
    term.send(DOWN)
    run.wait("enter to view")
    run.check(
        bool(re.search(r"❯ [●○] Map the parser", run.text())), "the pointer is on the first row"
    )
    term.send(DOWN)
    term.pump(0.3)
    run.check(
        bool(re.search(r"❯ [●○] Map the lexer", run.text())), "down moves the pointer to the next"
    )
    run.check(not re.search(r"❯ [●○] Map the parser", run.text()), "the pointer left the first row")
    run.frame("swarm row chosen")

    run.step("enter shows its calls")
    term.send(ENTER)
    run.wait("↑↓ to scroll")
    run.wait("Read(src/lexer/file1.py)")
    screen = run.text().splitlines()
    box = max(i for i, ln in enumerate(screen) if ln.startswith("╰"))
    above = "\n".join(screen[:box])
    run.check("Read(src/parser/" not in above, "only the chosen subagent's calls are shown")
    run.check(" Map the lexer · explorer · " in above, "the view is headed by the subagent")
    run.check("Edit(src/lexer/tokens.py)" in above, "the view lists the call that changed a file")
    run.check(
        "Updated src/lexer/tokens.py with 1 addition and 1 removal" in above,
        "the change is under its call",
    )
    run.check(
        bool(re.search(r"2 -\s+return text\.split\(\)", above))
        and bool(re.search(r"2 \+\s+return text\.split\(None\)", above)),
        "the lines it removed and added are shown",
    )
    run.frame("swarm calls")

    run.step("esc goes back to the rows, then to the prompt")
    term.send(ESC)
    run.wait("enter to view")
    run.see("esc to interrupt")
    term.send(ESC)
    run.check(term.wait_gone("enter to view", 5), "esc leaves the rows")
    run.see("esc to interrupt")
    run.see("Task(Map the parser)")

    run.step("typing goes to the prompt")
    term.send(DOWN)
    run.wait("enter to view")
    term.send("n")
    run.check(term.wait_gone("enter to view", 5), "a letter leaves the rows")
    run.wait("│ > n")
    term.send("\x7f")

    run.step("the rows go when the subagents report")
    run.wait("All three parts reported", 30, where="transcript")
    run.idle()
    run.steady(written, started)
    run.absent(" · explorer · ")
    for part in ("parser", "lexer", "printer"):
        run.see(f"● Task(Map the {part})", "transcript")
        run.see(f"The {part} has six files.", "transcript")
    run.check(
        run.text("transcript").count("Mapped ") == 3, "each report is printed once with its summary"
    )
    run.frame("swarm done")

    run.step("down walks the history again when nothing works")
    term.send(DOWN)
    term.pump(0.3)
    run.absent("enter to view")

    run.leave()


def mock_crash_flow(run: Run) -> None:
    """The engine dies in the middle of a turn: the screen says so, nothing is left behind."""
    term = run.term
    run.step("banner")
    run.wait("/help for commands")

    run.step("engine crash")
    engine_tree = descendants(term.process.pid)
    run.check(len(engine_tree) >= 1, "the client has an engine process")
    run.submit("crash")
    run.wait("The engine stopped unexpectedly (exit code 3)")
    run.see("RuntimeError: mock engine crashed on purpose")
    run.see_wrapped("Type /exit to quit")
    run.frame("engine crash")

    run.step("exit after a crash")
    run.submit("/exit")
    run.finish(engine_tree, 1)


def mock_glyphs_flow(run: Run) -> None:
    """A machine without the rare marks: each is drawn as its stand-in, and none as itself."""
    term = run.term
    run.step("banner")
    run.wait("/help for commands")

    run.step("the result of a call is under a corner every font has")
    term.send("!echo batched\r")
    run.wait("! echo batched", where="transcript")
    run.idle()
    run.see("  └  ran: echo batched", "transcript")
    run.absent("⎿", "transcript")

    run.step("the modes are marked with what every font has")
    term.send(SHIFT_TAB)
    run.wait("►► accept edits on")
    term.send(SHIFT_TAB)
    run.wait("‖ plan mode on")
    term.send(SHIFT_TAB)
    run.wait("►►► auto mode on")
    run.absent("⏵")
    run.absent("⏸")
    run.frame("stand-in marks")

    run.step("exit")
    engine_tree = descendants(term.process.pid)
    run.submit("/exit")
    run.finish(engine_tree, 0)


def mock_signal_flow(run: Run) -> None:
    """The client is told to terminate in the middle of a turn: it cleans up first."""
    term = run.term
    run.step("banner")
    run.wait("/help for commands")

    run.step("terminated while a turn runs")
    run.submit("slow")
    run.wait("esc to interrupt")
    engine_tree = descendants(term.process.pid)
    run.check(len(engine_tree) >= 1, "the client has an engine process")
    os.kill(term.process.pid, signal.SIGTERM)
    run.finish(engine_tree, 143)


def mock_fixes_flow(run: Run) -> None:
    """Defects found by driving the terminal: each one stays fixed."""
    term = run.term
    run.step("banner")
    run.wait("/help for commands")

    run.step("!command written in one chunk is a shell command")
    term.send("!echo batched\r")
    run.wait("! echo batched", where="transcript")
    run.wait("ran: echo batched", where="transcript")
    run.absent("> !echo batched", "transcript")
    run.idle()

    run.step("a picture file dragged into the terminal is sent as a picture")
    shot = run.workspace / "shot of the bug.png"
    shot.write_bytes(PNG)
    # What a terminal types for a dragged file: its path as one word (spaces
    # escaped; on Windows, between double quotes), as a paste.
    term.send(PASTE_START + dragged(shot) + " " + PASTE_END)
    run.wait("[Image #1]")
    run.absent("shot of the bug.png")
    term.type("what is this")
    run.wait("> [Image #1] what is this")
    term.send(ENTER)
    run.wait("1 picture received", where="transcript")
    run.see(f"image/png {len(PNG)} bytes", "transcript")
    run.see("> [Image #1] what is this", "transcript")
    run.idle()
    # The same path inside a sentence is words.
    term.send(PASTE_START + f"look at {shot}" + PASTE_END)
    run.wait("bug.png")
    run.absent("[Image #2]")
    term.send(CTRL_C)
    run.check(term.wait_gone("bug.png", 5), "ctrl+c clears the pasted text")

    run.step("ctrl+c in a dialog shows the hint before it leaves")
    run.submit("edit")
    run.wait("Do you want to proceed?")
    term.send(CTRL_C)
    run.wait("Press Ctrl+C again to exit", 5)
    run.see("Do you want to proceed?")
    run.check(term.process.poll() is None, "the client is still running after one ctrl+c")
    run.check(term.wait_gone("Press Ctrl+C again to exit", 6), "the hint goes away")
    run.wait("enter to confirm", 5)
    term.send(ESC)
    run.idle()

    run.step("/clear during a turn drops what was queued")
    run.submit("slow")
    run.wait("Bash(sleep 30)")
    run.wait("esc to interrupt")
    run.submit("a message for the old session")
    run.wait("queued: a message for the old session")
    run.submit("/clear")
    run.check(term.wait_gone("queued:", 10), "the queued row goes with the session")
    run.wait("/help for commands")
    run.idle()
    run.absent("Bash(sleep 30)", "transcript")
    run.submit("why does the login test fail on CI?")
    run.wait("session.expires_at = now() + TTL", where="transcript")
    run.idle()
    run.absent("a message for the old session", "transcript")

    run.step("a failed /resume changes nothing")
    run.submit("/resume no-such-session")
    run.wait("No session no-such-session in this directory", where="transcript")
    run.see("> why does the login test fail on CI?", "transcript")
    run.see("session.expires_at = now() + TTL", "transcript")
    run.submit("/status")
    run.wait("● Status", where="transcript")

    run.step("quitting during a turn keeps the running tool row")
    run.submit("slow")
    run.wait("Bash(sleep 30)")
    run.wait("esc to interrupt")
    engine_tree = descendants(term.process.pid)
    run.check(len(engine_tree) >= 1, "the client has an engine process")
    run.submit("/exit")
    run.finish(engine_tree, 0)
    # Without colour the bullet of an interrupted call is hollow: look for the title.
    final = run.text("transcript")
    run.check("Bash(sleep 30)" in final, "the tool row of the cut turn is on the last screen")
    run.check(
        "⎿  Interrupted" in final[final.rfind("Bash(sleep 30)") :], "the row is marked interrupted"
    )
    run.frame("after quitting during a turn")


def shell_prompts(run: Run) -> int:
    """How many prompts the shell above the client has written."""
    return run.text("transcript").count(SHELL_PROMPT)


def wait_for_shell(run: Run, seen: int, what: str, timeout: float = 8.0) -> None:
    """Waits for a prompt of the shell after the ``seen`` ones; the step cannot go on without it."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and shell_prompts(run) <= seen:
        run.term.pump(0.05)
    if not run.check(shell_prompts(run) > seen, what):
        raise Stop(what)


def mock_suspend_flow(run: Run) -> None:
    """Under a shell with job control: ctrl+z stops the client, fg brings it back."""
    term = run.term

    def prompts() -> int:
        return shell_prompts(run)

    def back_at_shell(seen: int, what: str) -> None:
        wait_for_shell(run, seen, what)

    run.step("shell")
    run.wait(SHELL_PROMPT, 10)
    term.type(run.client_command, 0.001)
    term.send(ENTER)
    run.step("banner")
    run.wait("/help for commands")
    clients = [pid for pid in descendants(term.process.pid) if "cli.js" in command_of(pid)]
    if not run.check(len(clients) == 1, f"one client process under the shell, got {clients}"):
        raise Stop("client")
    client = clients[0]

    run.step("ctrl+z suspends")
    term.type("a draft")
    seen = prompts()
    term.send("\x1a")
    back_at_shell(seen, "the shell prompt comes back after ctrl+z")
    run.check("T" in state_of(client), f"the client is stopped, state {state_of(client)!r}")
    run.check(not term.screen.bracketed_paste, "bracketed paste is off while suspended")
    run.check(term.screen.cursor_visible, "the cursor is visible while suspended")
    term.type("echo shell-is-usable")
    term.send(ENTER)
    run.wait("shell-is-usable\n", 5, "transcript")

    run.step("fg resumes")
    term.type("fg")
    term.send(ENTER)
    run.wait("│ > a draft", 8)
    run.check("T" not in state_of(client), "the client runs again")
    term.type(" that goes on")
    term.send(ENTER)
    run.wait("> a draft that goes on", where="transcript")
    run.idle()

    run.step("stopped from outside, then fg")
    seen = prompts()
    os.kill(client, signal.SIGTSTP)
    back_at_shell(seen, "the shell prompt comes back after SIGTSTP")
    run.check("T" in state_of(client), f"the client is stopped, state {state_of(client)!r}")
    term.type("fg")
    term.send(ENTER)
    run.wait("│ > ", 8)
    run.submit("why does the login test fail on CI?")
    run.wait("> why does the login test fail on CI?", where="transcript")
    run.idle()

    run.step("exit")
    seen = prompts()
    term.send(CTRL_C)
    run.wait("Press Ctrl+C again to exit", 5)
    term.send(CTRL_C)
    back_at_shell(seen, "the shell prompt comes back after the client exits")
    run.check(not alive(client), "the client process is gone")
    term.type("exit")
    term.send(ENTER)
    run.check(term.wait_exit(5) is not None, "the shell exits")


# Windows only -------------------------------------------------------------------

# The exit status of a client that left because its terminal went away.
HUNG_UP = 129


def mock_window_flow(run: Run) -> None:
    """The console window is closed in the middle of a turn: the client cleans up and ends."""
    term = run.term
    run.step("banner")
    run.wait("/help for commands")

    run.step("the window is closed while a turn runs")
    run.submit("slow")
    run.wait("esc to interrupt")
    client = term.process.pid
    engine_tree = descendants(client)
    run.check(len(engine_tree) >= 1, "the client has an engine process")
    term.close_window()
    # Windows ends what is left in a closed console after some seconds: a
    # client that had not left by itself would end with another status.
    code = term.process.wait(20)
    run.check(code == HUNG_UP, f"the client leaves with exit status {HUNG_UP}, got {code}")
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline and any(alive(pid) for pid in engine_tree):
        nap(0.1)
    left = named([pid for pid in engine_tree if alive(pid)])
    run.check(not left, f"no engine process remains, still running: {left}")


def console_modes(run: Run) -> str:
    """What the console keeps for its programs now, asked from the shell."""
    term = run.term

    def answers() -> list[str]:
        return re.findall(MODES_LINE, run.text("transcript"))

    seen = len(answers())
    term.type(f"python ..{os.sep}{MODES}", 0.002)
    term.send(ENTER)
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline and len(answers()) <= seen:
        term.pump(0.05)
    if not run.check(len(answers()) > seen, "the console modes are printed"):
        raise Stop(MODES)
    return answers()[-1]


def windows_shell_flow(run: Run) -> None:
    """Started from a shell of Windows: the keys arrive, the console is handed back as it was."""
    term = run.term

    run.step("shell")
    run.wait(SHELL_PROMPT, 40)
    before = console_modes(run)
    term.type(run.client_command, 0.002)
    term.send(ENTER)

    run.step("banner")
    run.wait("/help for commands", 30)
    run.see(run.shown)
    run.banner()
    run.frame("banner under the shell")
    clients = [pid for pid in term.children() if command_of(pid).lower() == "node.exe"]
    if not run.check(len(clients) == 1, f"one client process under the shell, got {clients}"):
        raise Stop("client")
    client = clients[0]
    engine_tree = descendants(client)
    run.check(len(engine_tree) >= 1, "the client has an engine process")

    run.step("ctrl+z says that Windows does not suspend")
    term.type("a draft")
    term.send("\x1a")
    run.wait("Cannot suspend on Windows", 5)
    run.see("│ > a draft")
    run.check(alive(client), "the client goes on running")
    term.type(" that goes on")
    term.send(ENTER)
    run.wait("> a draft that goes on", where="transcript")
    run.idle()

    run.step("/help lists the commands and the keys")
    run.submit("/help")
    run.wait("clear the input; twice on an empty input quits", where="transcript")
    run.see("/status", "transcript")
    run.see("shift+tab", "transcript")
    run.absent("fg in the shell", "transcript")
    run.frame("help")

    run.step("exit")
    seen = shell_prompts(run)
    term.send(CTRL_C)
    run.wait("Press Ctrl+C again to exit", 5)
    term.send(CTRL_C)
    wait_for_shell(run, seen, "the shell prompt comes back after the client exits", 15)
    run.check(not alive(client), "the client process is gone")
    left = named([pid for pid in engine_tree if alive(pid)])
    run.check(not left, f"no engine process remains, still running: {left}")
    run.check(term.screen.cursor_visible, "the cursor is visible again")
    run.check(not term.screen.bracketed_paste, "bracketed paste is switched off")

    run.step("the console is handed back as it was")
    after = console_modes(run)
    run.check(after == before, f"the console modes are as before ({before}), got {after}")
    term.type("echo shell-is-usable")
    term.send(ENTER)
    # Once where it was typed, once where the shell printed it.
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and run.text("transcript").count("shell-is-usable") < 2:
        term.pump(0.05)
    run.check(
        run.text("transcript").count("shell-is-usable") == 2, "the shell echoes and runs a line"
    )
    run.frame("back in the shell")
    term.type("exit")
    term.send(ENTER)
    run.check(term.wait_exit(10) is not None, "the shell exits")


# What `--at-exit` runs in the options scenario, and the file it leaves in the workspace.
CLOSED = "closed.marker"
# Windows has no `touch`: Node, which is there wherever the client runs, makes the file.
MAKE_CLOSED = f"touch {CLOSED}"
if WINDOWS:
    MAKE_CLOSED = f"node -e \"require('fs').writeFileSync('{CLOSED}','')\""
OPTIONS_ARGV = [
    *("--model", "oci:xai.grok-code-fast-1"),
    *("--mode", "plan"),
    *("--cwd", "src"),
    *("--at-exit", MAKE_CLOSED),
    "--debug",
    *("--", "explain", "the", "session", "code"),
]


def without_a_terminal(run: Run, *argv: str, **more: str) -> subprocess.CompletedProcess[str]:
    """The client started the way a script would: no terminal, only what it prints."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("LOCUS_")}
    env.update(LOCUS_CODE_HOME=str(run.home), **more)
    return subprocess.run(
        ["node", str(CLI), *argv],
        cwd=run.workspace,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def mock_options_flow(run: Run) -> None:
    """Every option of the client itself, on the built bundle."""
    term = run.term
    engine = run.settings[0]

    run.step("--version and --help answer and stop")
    version = without_a_terminal(run, "--version")
    run.check(version.returncode == 0, f"--version exits 0, got {version.returncode}")
    number = version.stdout.strip()
    run.check(
        re.fullmatch(r"\d+\.\d+\.\d+\S*", number) is not None,
        f"--version prints the version alone, got {version.stdout!r}",
    )
    short = without_a_terminal(run, "-v")
    run.check(short.stdout == version.stdout, "-v prints what --version prints")
    usage = without_a_terminal(run, "--help")
    run.check(usage.returncode == 0, f"--help exits 0, got {usage.returncode}")
    run.check(usage.stdout.startswith("Usage: locus [prompt...]"), "--help prints the usage")
    for option in (
        "--engine",
        "--cwd",
        "--model",
        "--mode",
        "--resume",
        "--continue",
        "--at-exit",
        "--debug",
        "--version",
        "--help",
    ):
        run.check(f"\n  {option} " in usage.stdout, f"the usage names {option}")
    run.check(without_a_terminal(run, "-h").stdout == usage.stdout, "-h prints what --help prints")

    run.step("a command line that cannot be run is refused with 2")
    refused = [
        (["--nonsense"], {}, "locus: unknown option: --nonsense\n\nUsage: locus"),
        (["--engine", engine, "--model"], {}, "locus: --model needs a value\n\nUsage: locus"),
        ([], {}, "locus: no engine to talk to: pass --engine"),
        (["--engine", "node 'unfinished"], {}, "locus: cannot read the engine command line"),
        (["--engine", engine, "--cwd", "no-such-folder"], {}, "locus: not a directory: "),
        (["--engine", engine], {}, "locus: an interactive terminal is needed"),
        # The engine named in the environment gets as far as the one named by the option.
        ([], {"LOCUS_CODE_ENGINE": engine}, "locus: an interactive terminal is needed"),
    ]
    for argv, more, said in refused:
        done = without_a_terminal(run, *argv, **more)
        shown = " ".join(argv) or "no argument"
        run.check(done.returncode == 2, f"{shown}: exit status 2, got {done.returncode}")
        run.check(
            done.stderr.startswith(said) and done.stdout == "",
            f"{shown}: expected {said!r} on standard error, got {done.stderr[:120]!r}",
        )
    run.check(not (run.workspace / CLOSED).exists(), "nothing was run at exit by a refusal")

    run.step("--model, --mode, --cwd and the prompt are used when the session opens")
    run.wait("That is the whole fix", where="transcript")
    run.idle()
    run.see("> explain the session code", "transcript")
    run.see(f"v{number}", "transcript")
    run.see_wrapped("model oci:xai.grok-code-fast-1", "transcript")
    run.see(f"{run.shown}{os.sep}src", "transcript")
    run.see("plan mode on")
    run.frame("options")

    run.step("--debug keeps a log of the engine and the wire")
    logs = sorted((run.home / "logs").glob("client-*.log"))
    run.check(len(logs) == 1, f"one debug log under {run.home / 'logs'}, found {len(logs)}")
    written = logs[0].read_text(encoding="utf-8") if logs else ""
    run.check(f"locus {number} engine=" in written, "the log starts with the client and its engine")
    run.check('"method":"session/prompt"' in written, "the log holds what was sent to the engine")

    run.step("--at-exit runs once the session has closed")
    run.check(not (run.workspace / CLOSED).exists(), "nothing was run while the session was open")
    engine_tree = descendants(term.process.pid)
    run.submit("/quit")
    run.finish(engine_tree, 0)
    run.check((run.workspace / CLOSED).is_file(), f"{CLOSED} was made in the folder it started in")

    last = run
    for argv, session in (
        (["--resume", "mock-session-b"], "mock-session-b"),
        (["-r", "mock-session-b"], "mock-session-b"),
        (["--continue"], "mock-session-a"),
        (["-c"], "mock-session-a"),
    ):
        last = resumed_with(run, last, argv, session)

    asked = last.successor(["--resume"])
    try:
        asked.step("--resume alone opens the list of sessions")
        asked.wait("Resume a session")
        asked.see("Fix the flaky login test")
        asked.see("Add retry to the upload client")
        asked.term.send(ESC)
        # Waited for: an Esc with Ctrl+C right behind it reads as one key, not two.
        asked.check(asked.term.wait_gone("Resume a session", 10), "esc closes the list")
        asked.leave()
    finally:
        run.adopt(asked)
        asked.close()


def resumed_with(run: Run, previous: Run, argv: list[str], session: str) -> Run:
    """A client started after ``previous`` with ``argv``: it opens on the session named."""
    opened = previous.successor(argv)
    try:
        opened.step(f"{' '.join(argv)} opens on {session}")
        opened.wait("── resumed session ─", where="transcript")
        opened.see("why does the login test fail on CI?", "transcript")
        opened.submit("/status")
        opened.wait(session, where="transcript")
        opened.leave()
    finally:
        run.adopt(opened)
    return opened


# Scenarios against the Python engine with its offline demo model ---------------------


def real_engine() -> tuple[str, dict[str, str]]:
    python = REPO / ".venv" / ("Scripts/python.exe" if WINDOWS else "bin/python")
    if not python.exists():
        raise SystemExit(
            f"no Python environment at {python}; create it before running with --engine real"
        )
    command = f"{shlex.quote(str(python))} -m locus_code.engine --model demo:coder"
    return command, {"PYTHONPATH": str(REPO / "src"), "LOCUS_CODE_DEMO_DELAY": "0"}


# A key for a provider nobody calls in these runs, made up and built from parts.
NO_KEY = "-".join(["made", "up", "key"])
OPUS = "anthropic:claude-opus-5-5"


def kept_effort(run: Run) -> dict[str, str]:
    """The effort levels the engine keeps for later sessions, by model."""
    path = run.home / "preferences.json"
    if not path.exists():
        return {}
    return dict(json.loads(path.read_text(encoding="utf-8")).get("effort", {}))


def real_effort_flow(run: Run) -> None:
    """The effort level of a model that has one: shown, chosen from the list, typed, forgotten.

    No message is sent to the model: the key is made up.
    """
    term = run.term

    run.step("banner")
    run.wait("/help for commands", 30)
    run.see(f"model {OPUS} · medium effort")
    run.wait("claude-opus-5-5 · medium effort")

    run.step("/effort lists the levels of the model")
    run.submit("/effort")
    run.wait("Effort for claude-opus-5-5")
    run.see("medium  (current)")
    for level in ("low", "high", "xhigh", "max", "default"):
        run.see(f"  {level} ")
    run.frame("effort list")
    term.send(DOWN)
    term.send(ENTER)
    run.wait("Effort is now high", where="transcript")
    run.see_wrapped(f"It is kept for later sessions on {OPUS}.", "transcript")
    run.wait("claude-opus-5-5 · high effort")
    run.check(kept_effort(run) == {OPUS: "high"}, "the level is kept for the model")

    run.step("a level typed after the command")
    run.submit("/effort max")
    run.wait("Effort is now max", where="transcript")
    run.see_wrapped("max holds for this session only", "transcript")
    run.wait("claude-opus-5-5 · max effort")
    run.check(kept_effort(run) == {OPUS: "high"}, "the costliest level is not kept")

    run.step("a word that is not a level")
    run.submit("/effort loud")
    run.wait("Effort was not changed", where="transcript")
    run.see("claude-opus-5-5 · max effort")

    run.step("/effort default forgets the choice")
    run.submit("/effort default")
    run.wait("Effort is medium", where="transcript")
    run.wait("claude-opus-5-5 · medium effort")
    run.check(kept_effort(run) == {}, "nothing is kept after default")

    run.step("/status names the level")
    run.submit("/status")
    # The report is taller than a small terminal: its top is in the scrollback.
    run.wait("● Status", where="transcript")
    run.check(
        re.search(r"Effort +medium", run.text("transcript")) is not None,
        "/status has an Effort row",
    )

    run.leave()


def option_number(run: Run, label: str) -> str:
    """The number key of the dialog option whose label starts with `label`.

    The screen may be read while the dialog is being drawn again, with its
    options not yet back: the option is waited for, briefly.
    """
    deadline = time.monotonic() + 5.0
    while True:
        for line in run.text().split("\n"):
            match = re.search(r"(\d)\. " + re.escape(label), line)
            if match:
                return match.group(1)
        if time.monotonic() >= deadline:
            break
        run.term.pump(0.05)
    run.check(False, f"the dialog has an option starting with {label!r}")
    raise Stop(label)


def real_flow(run: Run) -> None:
    """Banner, an answer, an approved edit, a declined write, a command, an interrupt, exit."""
    term = run.term

    run.step("banner")
    run.wait("/help for commands", 30)
    run.see("Locus Code")
    run.see("model demo:coder")
    run.see(run.shown)
    run.banner()
    run.frame("banner")

    run.step("streamed answer")
    run.submit("hello")
    run.wait("This is the offline demo model", where="transcript")
    run.idle()
    run.see("> hello", "transcript")
    run.see("● This is the offline demo model", "transcript")
    run.frame("streamed answer")

    run.step("permission: allow an edit")
    run.submit("edit src/calc.py")
    run.wait("Do you want to proceed?")
    run.see("Edit file")
    run.see("Update src/calc.py (1 addition)")
    run.see("❯ 1. Yes")
    run.frame("permission dialog")
    term.send(ENTER)
    run.wait("Updated src/calc.py with 1 addition", where="transcript")
    run.idle()
    run.check((run.workspace / "src" / "calc.py").read_text() != CALC, "the file on disk changed")
    run.frame("tool call with diff")

    run.step("permission: decline and say what to do instead")
    run.submit("write notes.txt")
    run.wait("Do you want to proceed?")
    run.see("Create file")
    run.see("Create notes.txt (1 line)")
    term.send(option_number(run, "No"))
    run.wait("type what to do instead")
    term.type("put it under docs")
    run.wait("enter to send")
    run.frame("feedback entry")
    term.send(ENTER)
    run.idle()
    run.check(not (run.workspace / "notes.txt").exists(), "the declined file was not written")
    run.see("⎿  Declined", "transcript")
    run.see("> put it under docs", "transcript")
    run.see("notes.txt was not written", "transcript")
    run.absent("Interrupted", "transcript")
    run.frame("after declining")

    run.step("permission: run a command")
    # A command that writes a file, so that it is asked about.
    run.submit("run echo locus-e2e | tee e2e-out.txt")
    run.wait("Do you want to proceed?")
    run.see("Bash command")
    run.see("echo locus-e2e | tee e2e-out.txt")
    term.send(ENTER)
    run.wait("exit 0", where="transcript")
    run.idle()
    run.see("     locus-e2e", "transcript")
    run.frame("command output")

    run.step("a harmless command runs without a question")
    run.submit("run echo locus-harmless")
    run.wait("exit 0", where="transcript")
    run.idle()
    run.see("     locus-harmless", "transcript")
    run.absent("Do you want to proceed?")

    run.step("a command's output while it runs, and a message sent meanwhile")
    # The raw tool call makes the demo model repeat the whole result afterwards.
    run.submit(
        'json {"tool": "bash", "args": {"command": "echo live-one; sleep 5; echo live-two"}}'
    )
    run.wait("     live-one", 10)
    run.see("esc to interrupt")
    run.absent("     live-two")
    run.frame("output while the command runs")
    run.submit("keep the notes short")
    run.wait("[The user typed this", 20, where="transcript")
    run.idle()
    run.see("     live-two", "transcript")
    term.pump(1.0)
    asked = run.text("transcript").count("> keep the notes short")
    run.check(asked == 1, f"the message is in the conversation once, not {asked} times")
    run.absent("esc to interrupt")
    run.frame("after the message was read")

    run.step("interrupt")
    # A sleep changes nothing, so it starts without a question.
    run.submit("slow")
    run.wait("Bash(sleep 30; echo finished)")
    run.wait("esc to interrupt")
    term.pump(1.0)
    run.check(
        any("sleep 30" in command_of(pid) for pid in descendants(term.process.pid)),
        "the command is running",
    )
    term.send(ESC)
    run.check(term.wait_gone("esc to interrupt", 10), "the working line goes away after esc")
    run.idle()
    run.see("Interrupted", "transcript")
    run.frame("after interrupt")
    nap(0.3)
    sleepers = [pid for pid in descendants(term.process.pid) if "sleep 30" in command_of(pid)]
    run.check(
        not sleepers, f"the interrupted command is not running any more, still there: {sleepers}"
    )

    run.leave()


def real_more_flow(run: Run) -> None:
    """The task list, a subagent, a question, Markdown, /status and /audit."""
    term = run.term
    run.step("banner")
    run.wait("/help for commands", 30)

    run.step("task list")
    run.submit("todo")
    run.wait("All three steps are done", where="transcript")
    run.idle()
    run.see("☒ Look at the workspace", "transcript")
    run.see("☒ Report", "transcript")
    run.frame("task list")

    run.step("subagent")
    run.submit("explore")
    run.wait("The subagent reported", where="transcript")
    run.idle()
    run.see("● Task(", "transcript")
    run.see("tool use)", "transcript")
    run.frame("subagent")

    run.step("question")
    run.submit("ask")
    run.wait("Which test runner does this project use?")
    run.see("❯ 1. pytest")
    run.see("Other…")
    run.frame("question dialog")
    term.send("2")
    term.pump(0.2)
    term.send(ENTER)
    run.wait("You answered vitest", where="transcript")
    run.idle()

    run.step("markdown")
    run.submit("markdown")
    run.wait("Nothing above was computed", where="transcript")
    run.idle()
    run.see("│ Tool │ Kind    │ Asks first │", "transcript")
    run.see("    def greet(name: str) -> str:", "transcript")
    run.see_wrapped(
        "Text can be bold, italic, inline code, or a link (https://docs.oracle.com).", "transcript"
    )
    run.absent("```", "transcript")
    run.frame("markdown")

    run.step("/status")
    run.submit("/status")
    run.wait("● Status", where="transcript")
    run.wait("Client        locus-code-cli", where="transcript")
    run.see("Model         demo:coder", "transcript")
    run.see(f"Directory     {run.shown}", "transcript")

    run.step("/audit")
    run.submit("/audit")
    run.wait("● Audit log", where="transcript")
    run.wait("Chain    verified", where="transcript")
    records = re.search(r"Records +(\d+)", run.text("transcript"))
    run.check(records is not None and int(records.group(1)) > 0, "the audit log counts its records")
    run.frame("audit")

    run.leave()


#: Makes the demo model start a subagent that writes a file and then runs a command for
#: a few seconds: long enough at work for its row to be read and the keys on it to be tried.
SLOW_SUBAGENT = "json " + json.dumps(
    {
        "tool": "task",
        "args": {
            "description": "Slow part",
            "prompt": "json "
            + json.dumps(
                [
                    {"tool": "write", "args": {"path": "part.txt", "content": "one\ntwo\n"}},
                    {"tool": "bash", "args": {"command": "sleep 6"}},
                ]
            ),
            "subagent_type": "general",
        },
    }
)


def real_subagent_row_flow(run: Run) -> None:
    """A subagent of the engine at work: its row under the prompt, and the keys on it."""
    term = run.term
    run.step("banner")
    run.wait("/help for commands", 30)

    run.step("the row under the prompt")
    written, started = len(term.raw), time.monotonic()
    run.submit(SLOW_SUBAGENT)
    run.wait(" Slow part · general · ", 30)
    # It writes its file at once; the command is what it is at for the seconds that follow.
    run.wait("2 tool uses · Bash(", 30)
    screen = run.text().splitlines()
    box = max(i for i, ln in enumerate(screen) if ln.startswith("╰"))
    row = next((ln for ln in screen[box + 1 :] if " Slow part · general · " in ln), "")
    run.check(bool(row), "the subagent's row is under the prompt")
    run.check("2 tool uses" in row and "Bash(" in row, f"the row says what it is doing: {row!r}")
    above = "\n".join(screen[:box])
    run.check("Task(Slow part)" in above, "the transcript keeps one row for it")
    run.check("Bash(sleep 6)" not in above, "its call is not listed above the prompt")
    run.frame("subagent row")

    run.step("the keys on it")
    term.send(DOWN)
    run.wait("enter to view", 5)
    term.send(ENTER)
    run.wait("↑↓ to scroll", 5)
    screen = run.text().splitlines()
    box = max(i for i, ln in enumerate(screen) if ln.startswith("╰"))
    above = "\n".join(screen[:box])
    run.check("Bash(sleep 6)" in above, "enter shows the subagent's calls")
    run.check("Write(part.txt)" in above, "the call that wrote a file is among them")
    run.check("Created part.txt with 2 lines" in above, "what it wrote is under its call")
    run.check(
        bool(re.search(r"1 \+ one", above)) and bool(re.search(r"2 \+ two", above)),
        "the lines it wrote are shown",
    )
    run.frame("subagent calls")
    term.send(ESC)
    run.wait("enter to view", 5)
    term.send(ESC)
    run.check(term.wait_gone("enter to view", 5), "esc leaves the row")
    run.see("esc to interrupt")

    run.step("the row goes with the report")
    run.check(term.wait_gone(" Slow part · general · ", 30), "the row goes when it reports")
    run.idle()
    run.steady(written, started)
    run.see("● Task(Slow part)", "transcript")
    run.see("tool use", "transcript")

    run.leave()


def real_plan_flow(run: Run) -> None:
    """Started in plan mode: the plan is shown for approval, kept once, then approved."""
    term = run.term
    run.step("banner")
    run.wait("/help for commands", 30)
    # The banner is drawn when the session opens; the mode it opened in follows.
    run.wait("plan mode on")

    run.step("plan approval: keep planning")
    run.submit("hello")
    run.wait("Do you want to proceed?")
    run.see("Ready to code?")
    run.see("1. Create PLAN_DEMO.md describing the change.")
    run.frame("plan approval")
    term.send(option_number(run, "No"))
    run.wait("type what to do instead")
    term.type("also cover the tests")
    run.wait("enter to send")
    term.send(ENTER)
    run.idle()
    run.see("plan mode on")
    run.check(not (run.workspace / "PLAN_DEMO.md").exists(), "nothing was written while planning")

    run.step("plan approval: accept")
    run.submit("hello")
    run.wait("Do you want to proceed?")
    term.send(ENTER)
    run.wait("Created PLAN_DEMO.md with", where="transcript")
    run.idle()
    run.see("accept edits on")
    run.check((run.workspace / "PLAN_DEMO.md").exists(), "the approved plan was carried out")
    run.frame("plan approved")

    run.leave()


def real_resume_flow(run: Run) -> None:
    """A second client continues the session of the first: the transcript comes back."""
    run.step("first session")
    run.wait("/help for commands", 30)
    run.submit("read README.md")
    run.wait("README.md has 3 lines", where="transcript")
    run.idle()
    run.leave()

    second = run.successor(["--continue"])
    try:
        second.step("continued session")
        second.wait("resumed session", 30, "transcript")
        second.see("> read README.md", "transcript")
        second.see("● Read(README.md)", "transcript")
        second.see("README.md has 3 lines", "transcript")
        second.frame("continued session")

        second.step("a turn in the continued session")
        second.submit("search calculator")
        second.wait("for calculator", where="transcript")
        second.idle()

        second.step("session picker")
        second.submit("/clear")
        second.check(second.term.wait_gone("resumed session", 10), "/clear starts a clean screen")
        second.wait("/help for commands")
        second.absent("search calculator", "transcript")
        second.submit("/resume")
        second.wait("Resume a session")
        second.see("❯ read README.md")
        second.frame("session picker")
        second.term.send(ENTER)
        second.wait("resumed session", 30, "transcript")
        second.see("> search calculator", "transcript")
        second.leave()
    except Stop:
        print(f"----- {second.label}: screen when the step '{second.step_name}' stopped -----")
        print(second.term.screen.text())
        print("-----")
    finally:
        run.adopt(second)
        second.close()


def real_fixes_flow(run: Run) -> None:
    """The same defects against the Python engine."""
    term = run.term
    run.step("banner")
    run.wait("/help for commands", 30)

    run.step("!command written in one chunk is a shell command")
    term.send("!echo batched\r")
    run.wait("! echo batched", where="transcript")
    run.idle()
    run.see("  ⎿  batched", "transcript")
    run.absent("> !echo batched", "transcript")

    run.step("a picture is not attached for a model that cannot see it")
    # The engine says of each model whether it sees pictures; the offline
    # demo model does not, and the client says so in place of attaching.
    shot = run.workspace / "shot.png"
    shot.write_bytes(PNG)
    term.send(PASTE_START + str(shot) + PASTE_END)
    run.wait("Picture not attached", where="transcript")
    run.see_wrapped(
        "demo:coder cannot see pictures. Choose another model with /model.", "transcript"
    )
    run.absent("[Image #1]")
    run.absent("shot.png")

    run.step("ctrl+c in a dialog shows the hint before it leaves")
    run.submit("write hint.txt")
    run.wait("Do you want to proceed?")
    term.send(CTRL_C)
    run.wait("Press Ctrl+C again to exit", 5)
    run.see("Do you want to proceed?")
    run.check(term.wait_gone("Press Ctrl+C again to exit", 6), "the hint goes away")
    term.send(ESC)
    run.idle()
    run.check(not (run.workspace / "hint.txt").exists(), "the cancelled file was not written")

    run.step("/clear during a turn drops what was queued")
    run.submit("slow")
    run.wait("Bash(sleep 30; echo finished)")
    run.wait("esc to interrupt")
    run.submit("echo queued-message")
    run.wait("queued: echo queued-message")
    run.submit("/clear")
    run.check(term.wait_gone("queued:", 10), "the queued row goes with the session")
    run.wait("/help for commands")
    run.idle()
    run.submit("echo next-message")
    run.wait("● next-message", where="transcript")
    run.idle()
    term.pump(1.0)
    run.absent("queued-message", "transcript")

    run.step("a failed /resume changes nothing")
    run.submit("/status")
    run.wait("● Status", where="transcript")
    term.pump(0.3)
    before = re.findall(r"Session +(\S+)", run.text("transcript"))
    run.submit("/resume no-such-session")
    run.wait("No session no-such-session in this directory", where="transcript")
    run.see("● next-message", "transcript")
    run.submit("/status")
    term.pump(1.0)
    after = re.findall(r"Session +(\S+)", run.text("transcript"))
    run.check(
        len(after) == len(before) + 1 and after[-1] == before[-1],
        f"the session is the same one, {before[-1:]} then {after[-1:]}",
    )

    run.step("quitting during a turn keeps the running tool row")
    run.submit("slow")
    run.wait("Bash(sleep 30; echo finished)")
    run.wait("esc to interrupt")
    term.pump(0.5)
    run.see("Bash(sleep 30; echo finished)")
    run.leave()
    final = run.text("transcript")
    run.check(
        "Bash(sleep 30; echo finished)" in final,
        "the tool row of the cut turn is on the last screen",
    )
    run.check(
        "⎿  Interrupted" in final[final.rfind("Bash(sleep 30; echo finished)") :],
        "the row is marked interrupted",
    )
    run.frame("after quitting during a turn")


def real_crash_flow(run: Run) -> None:
    """A turn that fails says so once; the session goes on."""
    run.step("banner")
    run.wait("/help for commands", 30)

    run.step("failed turn")
    run.submit("crash")
    run.wait("The turn failed", where="transcript")
    run.idle()
    run.check(
        run.text("transcript").count("the demo model was asked to fail") == 1,
        "the failure is reported once",
    )
    run.frame("failed turn")

    run.step("the session goes on")
    run.submit("hello")
    run.wait("This is the offline demo model", where="transcript")
    run.idle()

    run.leave()


# Entry point --------------------------------------------------------------------------


# The shell a scenario runs the client under, by the suffix of its label.
SHELL_OF = {" suspend": "bash", **{f" from {shell}": shell for shell in WINDOWS_SHELLS}}


def mock_flows() -> list[tuple[str, object, list[str], dict[str, str]]]:
    """The scenarios against the mock engine, for the system this runs on."""
    if not WINDOWS:
        return [
            ("", mock_flow, [], {}),
            (" swarm", mock_swarm_flow, [], {}),
            (" crash", mock_crash_flow, [], {}),
            (" glyphs", mock_glyphs_flow, [], {"LOCUS_CODE_GLYPHS": "common"}),
            (" signal", mock_signal_flow, [], {}),
            (" fixes", mock_fixes_flow, [], {}),
            (" suspend", mock_suspend_flow, [], {}),
            (" options", mock_options_flow, OPTIONS_ARGV, {}),
        ]
    # No signal asks a Windows program to end and no shell suspends one: the
    # window is closed instead, and the client is started from each shell.
    shells = [shell for shell, command in WINDOWS_SHELLS.items() if shutil.which(command[0])]
    return [
        ("", mock_flow, [], {}),
        (" swarm", mock_swarm_flow, [], {}),
        (" crash", mock_crash_flow, [], {}),
        (" glyphs", mock_glyphs_flow, [], {"LOCUS_CODE_GLYPHS": "common"}),
        (" window", mock_window_flow, [], {}),
        (" fixes", mock_fixes_flow, [], {}),
        *((f" from {shell}", windows_shell_flow, [], {}) for shell in shells),
        (" options", mock_options_flow, OPTIONS_ARGV, {}),
    ]


def parse_size(value: str) -> tuple[int, int]:
    columns, _, rows = value.partition("x")
    return int(columns), int(rows)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="End-to-end check of the built client under a pseudo-terminal."
    )
    parser.add_argument("--engine", choices=["mock", "real"], default="mock")
    parser.add_argument(
        "--size",
        action="append",
        type=parse_size,
        help="COLUMNSxROWS, repeatable; default 80x24 and 120x40",
    )
    parser.add_argument("--frames", action="store_true", help="print the captured screens")
    parser.add_argument(
        "--debug", action="store_true", help="run the client with --debug and keep its files"
    )
    parser.add_argument("--cli", type=Path, help="the client bundle to test (default: dist/cli.js)")
    args = parser.parse_args()

    if WINDOWS:
        # What is printed holds the characters of the screens; a pipe on
        # Windows takes them only when they are written as UTF-8.
        for stream in (sys.stdout, sys.stderr):
            stream.reconfigure(encoding="utf-8", errors="replace")
    # Each line is written when it is printed: a run that is ended from
    # outside, or by the limit below, has still said how far it got.
    sys.stdout.reconfigure(line_buffering=True)

    global CLI
    if args.cli:
        CLI = args.cli.resolve()
    if not CLI.exists():
        raise SystemExit(f"{CLI} is missing: run `npm run build` first")
    if args.engine == "mock":
        if not MOCK.exists():
            raise SystemExit(f"{MOCK} is missing: run `npm run build:test` first")
        engine, engine_env = f"node {shlex.quote(str(MOCK))} --delay 5", {}
        flows = mock_flows()
    else:
        engine, engine_env = real_engine()
        flows = [
            ("", real_flow, [], {}),
            (" more", real_more_flow, [], {}),
            (" subagent row", real_subagent_row_flow, ["--mode", "auto"], {}),
            (" plan", real_plan_flow, ["--mode", "plan"], {}),
            (" failure", real_crash_flow, [], {}),
            (" resume", real_resume_flow, [], {}),
            (" fixes", real_fixes_flow, [], {}),
            (" effort", real_effort_flow, ["--model", OPUS], {"ANTHROPIC_API_KEY": NO_KEY}),
        ]

    sizes = args.size or [(80, 24), (120, 40)]
    plan = [
        (columns, rows, index % 2 == 1, *flow)
        for index, (columns, rows) in enumerate(sizes)
        for flow in flows
    ]
    failures: list[str] = []
    passed = 0
    # The first size runs without colour, the next with: both paths are driven.
    for columns, rows, colour, suffix, flow, argv, extra in plan:
        label = f"{args.engine}{suffix} {columns}x{rows}{' colour' if colour else ''}"
        started = time.monotonic()
        # A run that stops moving says where it stands and ends with a failure:
        # no wait in it is longer than a part of this, so only a run that is
        # stuck outside its own waits gets here.
        faulthandler.dump_traceback_later(FLOW_LIMIT[args.engine], exit=True)
        run = Run(
            label,
            columns,
            rows,
            engine,
            {**engine_env, **extra},
            colour,
            args.frames,
            args.debug,
            argv,
            shell=SHELL_OF.get(suffix, ""),
        )
        try:
            flow(run)
        except Stop:
            print(f"----- {label}: screen when the step '{run.step_name}' stopped -----")
            print(run.term.screen.text())
            print("-----")
        finally:
            run.close()
        passed += run.passed
        failures.extend(run.failures)
        state = "ok" if not run.failures else f"{len(run.failures)} FAILED"
        print(f"{label}: {run.passed} checks passed, {state} ({time.monotonic() - started:.1f}s)")

    faulthandler.cancel_dump_traceback_later()
    for failure in failures:
        print(f"FAIL {failure}")
    shown_sizes = ", ".join(f"{c}x{r}" for c, r in sizes)
    print(
        f"e2e ({args.engine} engine): {len(plan)} runs at {shown_sizes}; "
        f"{passed} checks passed, {len(failures)} failed"
    )
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
