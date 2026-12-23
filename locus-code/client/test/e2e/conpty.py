# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""Windows: a program in a console of its own, driven the way vt.Terminal drives a pty.

Windows has no pseudo-terminal of the POSIX kind. What stands in its place is
a pseudo-console (ConPTY): the program runs attached to a real console, and
this side reads what that console would draw and writes what a person would
type. ``pywinpty`` opens it; that package is needed by this file only and is
installed where the run happens (``pip install pywinpty``), not shipped.

Two things differ from a pty, and both are what a person's terminal sees too:

* the bytes read here went through the console: a recent one passes on what
  the program wrote, an older one keeps the screen and writes its own
  drawing of it;
* a key written here is turned into a key event by the console, and Node
  turns the event back into the bytes the client reads. The Esc key is the
  one that cannot be written as its byte: see ``_ESC_KEY``.

``LOCUS_E2E_CONSOLE=winpty`` runs the program in a console of the older kind
(a hidden console window, read by the winpty agent) in place of ConPTY.
"""

from __future__ import annotations

import contextlib
import ctypes
import functools
import os
import shutil
import subprocess
import time
from ctypes import wintypes
from typing import Any

from vt import Screen

#: A process that has not ended answers this to ``GetExitCodeProcess``.
_STILL_ACTIVE = 259
_QUERY_LIMITED = 0x1000
_SNAPSHOT_PROCESSES = 0x00000002
#: Programs the console starts for itself; they are not what the client started.
_OF_THE_CONSOLE = ("conhost.exe", "openconsole.exe", "winpty-agent.exe")
#: The console asks its terminal to send keys as records, and takes the request back.
_KEY_RECORDS_ON = "\x1b[?9001h"
_KEY_RECORDS_OFF = "\x1b[?9001l"
#: The Esc key as a terminal then sends it: one record for the key going down
#: and one for it coming up. A bare ESC byte is held back by the console until
#: the next input shows whether it began a sequence.
_ESC_KEY = "\x1b[27;1;27;1;0;1_\x1b[27;1;27;0;0;1_"


class _Entry(ctypes.Structure):
    """``PROCESSENTRY32W``."""

    _fields_ = (
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    )


@functools.cache
def _kernel() -> Any:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    kernel.Process32FirstW.argtypes = (wintypes.HANDLE, ctypes.POINTER(_Entry))
    kernel.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(_Entry))
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel.GetProcessTimes.argtypes = (
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
    )
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.Sleep.restype = None
    kernel.Sleep.argtypes = (wintypes.DWORD,)
    return kernel


#: How long the thread pywinpty leaves behind goes on waiting once the program
#: of a closed console has ended (its ``READER_DRAIN_IDLE_GRACE``, and a margin).
_LEFT_BEHIND = 0.3


def nap(seconds: float) -> None:
    """Waits ``seconds`` on no timer of this process: use it here, not ``time.sleep``.

    ``time.sleep`` waits on a timer made for the call, which answers once and
    to one waiter. pywinpty 3.1.2 (winpty-rs 1.0.8) keeps a thread per console
    that, once the program has ended, waits for a moment on a handle the
    console's teardown may have closed by then. Windows gives the number of a
    closed handle to the next one made, and a sleep makes one each time: the
    thread then waits on the timer of a sleep, takes its one answer, and the
    sleep never ends. It happens when a console is let go with its program
    still running (``close_window``), and was seen as a run that stood still
    in the first wait after it. ``Sleep`` waits on no handle.
    """
    _kernel().Sleep(max(1, round(seconds * 1000)))


def processes() -> dict[int, tuple[int, str]]:
    """Every process of the machine: its parent and the name of its program."""
    kernel = _kernel()
    snapshot = kernel.CreateToolhelp32Snapshot(_SNAPSHOT_PROCESSES, 0)
    found: dict[int, tuple[int, str]] = {}
    entry = _Entry()
    entry.dwSize = ctypes.sizeof(_Entry)
    try:
        more = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            found[int(entry.th32ProcessID)] = (int(entry.th32ParentProcessID), entry.szExeFile)
            more = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(snapshot)
    return found


def started(pid: int) -> int | None:
    """When ``pid`` was started, as Windows counts time; None when it cannot be asked."""
    kernel = _kernel()
    handle = kernel.OpenProcess(_QUERY_LIMITED, False, pid)
    if not handle:
        return None
    try:
        created, ended, in_kernel, in_user = (wintypes.FILETIME() for _ in range(4))
        answered = kernel.GetProcessTimes(
            handle,
            ctypes.byref(created),
            ctypes.byref(ended),
            ctypes.byref(in_kernel),
            ctypes.byref(in_user),
        )
        if not answered:
            return None
        return (int(created.dwHighDateTime) << 32) | int(created.dwLowDateTime)
    finally:
        kernel.CloseHandle(handle)


def _child_of(child: int, parent: int) -> bool:
    """Whether ``child``, which names ``parent`` as its parent, was started by it.

    Windows keeps the number of a parent that has ended and gives the number
    to a later process: a process older than the one that now has its
    parent's number was started by an earlier holder of that number.
    """
    born, parent_born = started(child), started(parent)
    return born is None or parent_born is None or born >= parent_born


def descendants(pid: int) -> list[int]:
    """Every process below ``pid``, children first, without the console's own."""
    table = processes()
    found: list[int] = []
    queue = [pid]
    while queue:
        parent = queue.pop(0)
        kids = [
            child
            for child, (above, name) in table.items()
            if above == parent
            and child != parent
            and name.lower() not in _OF_THE_CONSOLE
            and _child_of(child, parent)
        ]
        found.extend(kid for kid in kids if kid not in found)
        queue.extend(kids)
    return found


def command_of(pid: int) -> str:
    """The name of the program of ``pid`` (Windows keeps no command line to read cheaply)."""
    return processes().get(pid, (0, ""))[1]


def alive(pid: int) -> bool:
    kernel = _kernel()
    handle = kernel.OpenProcess(_QUERY_LIMITED, False, pid)
    if not handle:
        return False
    try:
        code = wintypes.DWORD()
        if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        return code.value == _STILL_ACTIVE
    finally:
        kernel.CloseHandle(handle)


class _Process:
    """What ``subprocess.Popen`` is to the pty driver: a pid, and how it ended."""

    def __init__(self, pty: Any) -> None:
        self._pty = pty
        self._handle: Any = None
        self.pid = int(pty.pid)
        self.returncode: int | None = None

    def poll(self) -> int | None:
        if self.returncode is not None:
            return self.returncode
        if self._pty is None:
            self.returncode = self._ended()
        elif not self._pty.isalive():
            code = self._pty.get_exitstatus()
            self.returncode = 0 if code is None else int(code)
        return self.returncode

    def _ended(self) -> int | None:
        """The exit status read from the process itself, once the console is let go of."""
        code = wintypes.DWORD()
        if not self._handle or not _kernel().GetExitCodeProcess(self._handle, ctypes.byref(code)):
            return None if alive(self.pid) else -1
        return None if code.value == _STILL_ACTIVE else int(code.value)

    def detach(self) -> None:
        """Let go of the console, so that it can be closed; how the process ends is still read."""
        self._handle = _kernel().OpenProcess(_QUERY_LIMITED, False, self.pid)
        self._pty = None

    def wait(self, timeout: float = 5.0) -> int | None:
        deadline = time.monotonic() + timeout
        while self.poll() is None and time.monotonic() < deadline:
            nap(0.05)
        return self.returncode


class Terminal:
    """Runs a command in a console of its own and tracks its screen."""

    def __init__(
        self,
        argv: list[str],
        columns: int,
        rows: int,
        env: dict[str, str] | None = None,
        cwd: str | None = None,
    ) -> None:
        from winpty import PTY, Backend  # type: ignore[import-not-found]

        self.columns = columns
        self.rows = rows
        self.screen = Screen(columns, rows)
        self.raw = ""
        env = dict(os.environ if env is None else env)
        older = os.environ.get("LOCUS_E2E_CONSOLE", "").lower() == "winpty"
        self.kind = "winpty" if older else "conpty"
        self.pty = PTY(columns, rows, backend=Backend.WinPTY if older else Backend.ConPTY)
        program = shutil.which(argv[0], path=env.get("PATH")) or argv[0]
        block = "\0".join(f"{name}={value}" for name, value in env.items()) + "\0"
        # The program is named apart from its arguments, which follow a blank.
        rest = " " + subprocess.list2cmdline(argv[1:]) if len(argv) > 1 else None
        self.pty.spawn(program, cmdline=rest, cwd=cwd or os.getcwd(), env=block)
        self.process = _Process(self.pty)
        self.closed = False
        #: Whether the console was closed with its program still running.
        self.left_running = False
        #: What the console asked this side, as a terminal is asked: counted, for the report.
        self.asked: list[str] = []
        #: Whether the console asked for keys as records (win32-input-mode).
        self.key_records = False

    # Reading ---------------------------------------------------------------------

    def _read(self) -> str:
        if self.pty is None:
            return ""
        try:
            try:
                return self.pty.read(65536, blocking=False) or ""
            except TypeError:  # a version whose read takes no length
                return self.pty.read(blocking=False) or ""
        except Exception:  # the console is gone: there is nothing more to read
            return ""

    def _answer(self, text: str) -> None:
        """Answer what a console asks the terminal it draws on, as a terminal does."""
        if "\x1b[6n" in text:
            self.asked.append("cursor position")
            self.send(f"\x1b[{self.screen.y + 1};{self.screen.x + 1}R")
        if "\x1b[c" in text or "\x1b[0c" in text:
            self.asked.append("device attributes")
            self.send("\x1b[?61c")
        if _KEY_RECORDS_ON in text or _KEY_RECORDS_OFF in text:
            self.key_records = text.rfind(_KEY_RECORDS_ON) > text.rfind(_KEY_RECORDS_OFF)

    def pump(self, seconds: float) -> None:
        """Reads output for up to ``seconds``, however much of it there is.

        The time is looked at after every read: a console that never goes
        quiet must not keep a wait from ending.
        """
        deadline = time.monotonic() + seconds
        while True:
            text = self._read()
            if text:
                self.raw += text
                self.screen.feed(text)
                self._answer(text)
            if time.monotonic() >= deadline:
                return
            if not text:
                nap(0.01)

    def wait_for(self, needle: str, timeout: float = 10.0, where: str = "screen") -> bool:
        """Waits until ``needle`` is on the screen (or in the transcript)."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            haystack = self.screen.text() if where == "screen" else self.screen.transcript()
            if needle in haystack:
                return True
            if self.process.poll() is not None:
                self.pump(0.3)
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
                self.pump(0.3)
                return code
        return None

    # Writing ---------------------------------------------------------------------

    def send(self, data: str) -> None:
        if data == "\x1b" and self.key_records:
            data = _ESC_KEY
        if self.pty is not None:
            with contextlib.suppress(Exception):
                self.pty.write(data)

    def type(self, text: str, pause: float = 0.01) -> None:
        """Types one character at a time, as a person would."""
        for ch in text:
            self.send(ch)
            self.pump(pause)

    def resize(self, columns: int, rows: int) -> None:
        self.columns = columns
        self.rows = rows
        screen = Screen(columns, rows)
        screen.history = self.screen.history
        self.screen = screen
        self.pty.set_size(columns, rows)

    # Inspection ------------------------------------------------------------------

    def children(self) -> list[int]:
        """Process ids of the direct children of the client (the engine)."""
        table = processes()
        return [
            child
            for child, (above, name) in table.items()
            if above == self.process.pid and name.lower() not in _OF_THE_CONSOLE
        ]

    def close_window(self) -> None:
        """What closing the terminal window does: the console goes, and says so to its programs."""
        self.left_running = self.process.poll() is None
        self.process.detach()
        self.pty = None

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        if self.left_running and self.process.wait(5) is not None:
            # What runs next may sleep the ordinary way: see ``nap``.
            nap(_LEFT_BEHIND)
        if self.process.poll() is None:
            taskkill = os.path.join(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32")
            subprocess.run(
                [os.path.join(taskkill, "taskkill.exe"), "/T", "/F", "/PID", str(self.process.pid)],
                capture_output=True,
                check=False,
            )
            self.process.wait(5)
        self.pty = None
