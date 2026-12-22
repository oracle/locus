# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""A small terminal emulator and a PTY driver, standard library only.

The emulator understands what a line-oriented TUI writes (cursor movement,
erasing, scrolling, auto-wrap) and ignores colours. It keeps the lines that
scrolled off the top, so a test can read the whole transcript, and it counts
how often a line ran past the right edge: a correct client never wraps.
"""

from __future__ import annotations

import contextlib
import os
import re
import select
import signal
import struct
import subprocess
import time
import unicodedata

if os.name == "posix":
    # The pseudo-terminal of the Terminal below. Windows has none: conpty.py
    # drives a console there, and takes the Screen from this file.
    import fcntl
    import pty
    import termios


def char_width(ch: str) -> int:
    if unicodedata.combining(ch):
        return 0
    if unicodedata.category(ch) in ("Mn", "Me", "Cf"):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


class Screen:
    """Rows of cells; a cell holds one character ('' continues a wide one)."""

    def __init__(self, columns: int, rows: int) -> None:
        self.columns = columns
        self.rows = rows
        self.grid: list[list[str]] = [self._blank() for _ in range(rows)]
        self.history: list[str] = []
        self.x = 0
        self.y = 0
        self.pending_wrap = False
        self.wraps = 0
        self.cursor_visible = True
        self.bracketed_paste = False
        self.clears = 0
        self._buffer = ""

    def _blank(self) -> list[str]:
        return [" "] * self.columns

    @staticmethod
    def _row_text(row: list[str]) -> str:
        return "".join(row).rstrip()

    # Output --------------------------------------------------------------------

    def lines(self) -> list[str]:
        return [self._row_text(row) for row in self.grid]

    def text(self) -> str:
        """The visible screen."""
        return "\n".join(self.lines()).rstrip("\n")

    def transcript(self) -> str:
        """Everything printed since the last clear: scrollback plus the screen."""
        return "\n".join(self.history + self.lines()).rstrip("\n")

    # Input ---------------------------------------------------------------------

    def feed(self, data: str) -> None:
        data = self._buffer + data
        self._buffer = ""
        i = 0
        n = len(data)
        while i < n:
            ch = data[i]
            if ch == "\x1b":
                consumed = self._escape(data, i)
                if consumed == 0:
                    # Incomplete sequence: wait for the rest.
                    self._buffer = data[i:]
                    return
                i += consumed
                continue
            i += 1
            if ch == "\n":
                self._linefeed()
            elif ch == "\r":
                self.x = 0
                self.pending_wrap = False
            elif ch == "\b":
                self.x = max(0, self.x - 1)
                self.pending_wrap = False
            elif ch == "\t":
                self.x = min(self.columns - 1, (self.x // 8 + 1) * 8)
            elif ch < " " or ch == "\x7f":
                continue
            else:
                self._put(ch)

    def _put(self, ch: str) -> None:
        width = char_width(ch)
        if width == 0:
            return
        if self.pending_wrap or self.x + width > self.columns:
            self.wraps += 1
            self.x = 0
            self.pending_wrap = False
            self._linefeed()
        row = self.grid[self.y]
        row[self.x] = ch
        if width == 2 and self.x + 1 < self.columns:
            row[self.x + 1] = ""
        self.x += width
        if self.x >= self.columns:
            self.x = self.columns - 1
            self.pending_wrap = True

    def _linefeed(self) -> None:
        self.pending_wrap = False
        if self.y == self.rows - 1:
            self.history.append(self._row_text(self.grid.pop(0)))
            self.grid.append(self._blank())
        else:
            self.y += 1

    _CSI = re.compile(r"\x1b\[([0-9;?<>=]*)([ -/]*)([@-~])")
    _OSC = re.compile(r"\x1b\].*?(?:\x07|\x1b\\)", re.S)

    def _escape(self, data: str, i: int) -> int:
        if i + 1 >= len(data):
            return 0
        kind = data[i + 1]
        if kind == "[":
            match = self._CSI.match(data, i)
            if not match:
                # Either incomplete or malformed; decide by what follows.
                rest = data[i + 2 :]
                return 0 if re.fullmatch(r"[0-9;?<>= -/]*", rest) else 2
            self._csi(match.group(1), match.group(3))
            return match.end() - i
        if kind == "]":
            match = self._OSC.match(data, i)
            return match.end() - i if match else 0
        if kind in "()":
            return 3 if i + 2 < len(data) else 0
        return 2

    def _csi(self, params: str, final: str) -> None:
        private = params[:1] in ("?", "<", ">", "=")
        numbers = (
            [int(p) if p.isdigit() else 0 for p in params.lstrip("?<>=").split(";")]
            if params
            else []
        )
        first = numbers[0] if numbers else 0

        if private:
            if params.startswith("?") and final in "hl":
                if first == 25:
                    self.cursor_visible = final == "h"
                elif first == 2004:
                    self.bracketed_paste = final == "h"
            return
        self.pending_wrap = False
        if final == "A":
            self.y = max(0, self.y - max(1, first))
        elif final == "B":
            self.y = min(self.rows - 1, self.y + max(1, first))
        elif final == "C":
            self.x = min(self.columns - 1, self.x + max(1, first))
        elif final == "D":
            self.x = max(0, self.x - max(1, first))
        elif final == "E":
            self.y = min(self.rows - 1, self.y + max(1, first))
            self.x = 0
        elif final == "F":
            self.y = max(0, self.y - max(1, first))
            self.x = 0
        elif final == "G":
            self.x = min(self.columns - 1, max(1, first) - 1)
        elif final in "Hf":
            row = numbers[0] if len(numbers) > 0 else 1
            col = numbers[1] if len(numbers) > 1 else 1
            self.y = min(self.rows - 1, max(1, row) - 1)
            self.x = min(self.columns - 1, max(1, col) - 1)
        elif final == "J":
            if first == 0:
                self.grid[self.y][self.x :] = [" "] * (self.columns - self.x)
                for row in range(self.y + 1, self.rows):
                    self.grid[row] = self._blank()
            elif first == 1:
                for row in range(0, self.y):
                    self.grid[row] = self._blank()
                self.grid[self.y][: self.x + 1] = [" "] * (self.x + 1)
            elif first == 2:
                self.grid = [self._blank() for _ in range(self.rows)]
                self.clears += 1
            elif first == 3:
                self.history = []
        elif final == "K":
            row = self.grid[self.y]
            if first == 0:
                row[self.x :] = [" "] * (self.columns - self.x)
            elif first == 1:
                row[: self.x + 1] = [" "] * (self.x + 1)
            else:
                self.grid[self.y] = self._blank()
        # SGR ("m") and everything else changes nothing the tests read.


class Terminal:
    """Runs a command under a pseudo-terminal and tracks its screen."""

    def __init__(
        self,
        argv: list[str],
        columns: int,
        rows: int,
        env: dict[str, str] | None = None,
        cwd: str | None = None,
    ) -> None:
        self.columns = columns
        self.rows = rows
        self.screen = Screen(columns, rows)
        self.raw = ""
        self.master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))
        self.initial_modes = termios.tcgetattr(slave)

        # Its own session, so the whole process group can be cleaned up. The
        # pseudo-terminal is not made the controlling terminal: the slave side
        # then stays readable after the client exits, to check its modes.
        self.process = subprocess.Popen(
            argv,
            stdin=slave,
            stdout=slave,
            stderr=slave,
            env=env,
            cwd=cwd,
            start_new_session=True,
            close_fds=True,
        )
        self.slave = slave
        self.closed = False
        self._decoder_tail = b""

    # Reading ---------------------------------------------------------------------

    def pump(self, seconds: float) -> None:
        """Reads output for up to `seconds`, returning early when the child is quiet."""
        deadline = time.monotonic() + seconds
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            ready, _, _ = select.select([self.master], [], [], min(remaining, 0.05))
            if not ready:
                continue
            try:
                chunk = os.read(self.master, 65536)
            except OSError:
                return
            if not chunk:
                return
            data = self._decoder_tail + chunk
            try:
                text = data.decode("utf-8")
                self._decoder_tail = b""
            except UnicodeDecodeError as error:
                text = data[: error.start].decode("utf-8", "replace")
                self._decoder_tail = data[error.start :]
                if len(self._decoder_tail) > 8:
                    text += self._decoder_tail.decode("utf-8", "replace")
                    self._decoder_tail = b""
            self.raw += text
            self.screen.feed(text)

    def wait_for(self, needle: str, timeout: float = 10.0, where: str = "screen") -> bool:
        """Waits until `needle` is on the screen (or in the transcript)."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            haystack = self.screen.text() if where == "screen" else self.screen.transcript()
            if needle in haystack:
                return True
            if self.process.poll() is not None:
                self.pump(0.2)
                haystack = self.screen.text() if where == "screen" else self.screen.transcript()
                return needle in haystack
            self.pump(0.05)
        return False

    def wait_gone(self, needle: str, timeout: float = 10.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if needle not in self.screen.text():
                return True
            self.pump(0.05)
        return False

    def wait_exit(self, timeout: float = 10.0) -> int | None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.pump(0.05)
            code = self.process.poll()
            if code is not None:
                self.pump(0.2)
                return code
        return None

    # Writing ---------------------------------------------------------------------

    def send(self, data: str) -> None:
        os.write(self.master, data.encode("utf-8"))

    def type(self, text: str, pause: float = 0.01) -> None:
        """Types one character at a time, as a person would."""
        for ch in text:
            self.send(ch)
            self.pump(pause)

    def resize(self, columns: int, rows: int) -> None:
        self.columns = columns
        self.rows = rows
        fcntl.ioctl(self.master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))
        screen = Screen(columns, rows)
        screen.history = self.screen.history
        self.screen = screen
        self.process.send_signal(signal.SIGWINCH)

    # Inspection ------------------------------------------------------------------

    def children(self) -> list[int]:
        """Process ids of the direct children of the client (the engine)."""
        result = subprocess.run(
            ["pgrep", "-P", str(self.process.pid)], capture_output=True, text=True, check=False
        )
        return [int(line) for line in result.stdout.split()]

    def terminal_restored(self) -> bool:
        """True when the terminal is back in the line mode it started in."""
        now = termios.tcgetattr(self.slave)
        lflag_then = self.initial_modes[3]
        lflag_now = now[3]
        mask = termios.ICANON | termios.ECHO | termios.ISIG
        return (lflag_now & mask) == (lflag_then & mask)

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        if self.process.poll() is None:
            with contextlib.suppress(OSError):
                os.killpg(self.process.pid, signal.SIGKILL)
            self.process.wait(timeout=5)
        for fd in (self.master, self.slave):
            with contextlib.suppress(OSError):
                os.close(fd)


#: A pause, under the name the Windows driver gives its own, which is not
#: ``time.sleep``: see ``conpty.nap``.
nap = time.sleep


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # A zombie still answers signal 0; it is not running.
    state = subprocess.run(
        ["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, check=False
    ).stdout.strip()
    return bool(state) and not state.startswith("Z")


ESC = "\x1b"
ENTER = "\r"
CTRL_C = "\x03"
CTRL_D = "\x04"
CTRL_O = "\x0f"
CTRL_L = "\x0c"
UP = "\x1b[A"
DOWN = "\x1b[B"
TAB = "\t"
SHIFT_TAB = "\x1b[Z"
