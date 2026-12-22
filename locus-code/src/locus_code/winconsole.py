# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The console of Windows, for what the launcher draws and asks before the interface starts.

On POSIX a terminal is a file: its settings are changed with ``termios``, keys
are read from it as bytes and escape sequences written to it are obeyed. A
Windows console is reached through an interface of its own, and has two modes
to set before it behaves the same way:

* its output reads escape sequences (colours, the cursor) once it is told to;
* its input is given key by key, unechoed, with the arrows as the sequences a
  terminal sends, once line input is switched off and terminal input on.

:class:`Console` is what is asked of the system. The rest of this file works
on any implementation of it, so it is tested where there is no Windows.
"""

from __future__ import annotations

import atexit
import contextlib
import sys
from types import TracebackType
from typing import Protocol

#: The input and the output of the process, as the system names them.
INPUT, OUTPUT = -10, -11

_PROCESSED_INPUT = 0x0001
_LINE_INPUT = 0x0002
_ECHO_INPUT = 0x0004
_TERMINAL_INPUT = 0x0200
_PROCESSED_OUTPUT = 0x0001
_TERMINAL_OUTPUT = 0x0004

#: How long a lone Esc is waited on for the rest of a longer key, in seconds.
ESC_WAIT = 0.05


class Console(Protocol):
    """What is asked of the console of the process."""

    def mode(self, which: int) -> int | None:
        """The mode of :data:`INPUT` or :data:`OUTPUT`; ``None`` when it is not a console."""

    def set_mode(self, which: int, mode: int) -> bool:
        """Set a mode. Whether the console took it."""

    def read(self) -> str:
        """What was typed, waited for; nothing once the console is gone."""

    def waiting(self, seconds: float) -> bool:
        """Whether a key is there to read within ``seconds``."""

    def forget(self) -> None:
        """Drop what was typed and not yet read."""


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _KEY_EVENT = 0x0001
    _SIGNALLED = 0

    class _KeyEvent(ctypes.Structure):
        _fields_ = (
            ("down", wintypes.BOOL),
            ("repeat", wintypes.WORD),
            ("key", wintypes.WORD),
            ("scan", wintypes.WORD),
            ("char", wintypes.WCHAR),
            ("state", wintypes.DWORD),
        )

    class _Event(ctypes.Union):
        _fields_ = (("key", _KeyEvent), ("other", ctypes.c_byte * 16))

    class _Record(ctypes.Structure):
        """``INPUT_RECORD``: something that happened at the console; a key is one kind."""

        _fields_ = (("kind", wintypes.WORD), ("event", _Event))

    class _Kernel:
        """The console of this process, through the system's own calls."""

        def __init__(self) -> None:
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.GetStdHandle.restype = wintypes.HANDLE
            kernel.GetStdHandle.argtypes = (wintypes.DWORD,)
            kernel.GetConsoleMode.argtypes = (wintypes.HANDLE, wintypes.LPDWORD)
            kernel.SetConsoleMode.argtypes = (wintypes.HANDLE, wintypes.DWORD)
            kernel.ReadConsoleW.argtypes = (
                wintypes.HANDLE,
                wintypes.LPVOID,
                wintypes.DWORD,
                wintypes.LPDWORD,
                wintypes.LPVOID,
            )
            kernel.PeekConsoleInputW.argtypes = (
                wintypes.HANDLE,
                ctypes.POINTER(_Record),
                wintypes.DWORD,
                wintypes.LPDWORD,
            )
            kernel.WaitForSingleObject.restype = wintypes.DWORD
            kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
            kernel.FlushConsoleInputBuffer.argtypes = (wintypes.HANDLE,)
            self._kernel = kernel

        def _handle(self, which: int) -> int | None:
            handle: int | None = self._kernel.GetStdHandle(which & 0xFFFFFFFF)
            return handle

        def mode(self, which: int) -> int | None:
            found = wintypes.DWORD()
            if not self._kernel.GetConsoleMode(self._handle(which), ctypes.byref(found)):
                return None
            return int(found.value)

        def set_mode(self, which: int, mode: int) -> bool:
            return bool(self._kernel.SetConsoleMode(self._handle(which), mode))

        def read(self) -> str:
            room = 1024
            typed = ctypes.create_unicode_buffer(room)
            count = wintypes.DWORD()
            took = self._kernel.ReadConsoleW(
                self._handle(INPUT), typed, room, ctypes.byref(count), None
            )
            return ctypes.wstring_at(typed, count.value) if took else ""

        def waiting(self, seconds: float) -> bool:
            handle = self._handle(INPUT)
            if self._kernel.WaitForSingleObject(handle, int(seconds * 1000)) != _SIGNALLED:
                return False
            # Not all that waits is a key: the window was resized, the mouse moved.
            records = (_Record * 16)()
            count = wintypes.DWORD()
            if not self._kernel.PeekConsoleInputW(handle, records, 16, ctypes.byref(count)):
                return False
            keys = [
                record.event.key for record in records[: count.value] if record.kind == _KEY_EVENT
            ]
            return any(key.down and key.char != "\0" for key in keys)

        def forget(self) -> None:
            self._kernel.FlushConsoleInputBuffer(self._handle(INPUT))

    def system() -> Console | None:
        """The console of this process."""
        return _Kernel()

else:

    def system() -> Console | None:
        """The console of this process: there is none where the terminal is a file."""
        return None


def attended(console: Console) -> bool:
    """Whether a person is at the console: it is what is typed at, and what is written to."""
    return console.mode(INPUT) is not None and console.mode(OUTPUT) is not None


#: The output mode found before it was changed here, to put it back as the process ends.
_found: list[tuple[Console, int]] = []


def _put_back() -> None:
    while _found:
        console, mode = _found.pop()
        with contextlib.suppress(Exception):
            console.set_mode(OUTPUT, mode)


def sequences(console: Console | None = None) -> bool:
    """Whether escape sequences written to the output are obeyed: colours, the cursor.

    A terminal obeys them. A Windows console does once it is told to: it is
    told here, and told back what it was when the process ends. ``False`` where
    the output is not a console, or is one too old to be told.
    """
    console = console or system()
    if console is None:
        return True
    mode = console.mode(OUTPUT)
    if mode is None:
        return False
    wanted = mode | _PROCESSED_OUTPUT | _TERMINAL_OUTPUT
    if mode == wanted:
        return True
    if not console.set_mode(OUTPUT, wanted):
        return False
    if not _found:
        atexit.register(_put_back)
    _found.append((console, mode))
    return True


def _key_by_key(mode: int) -> int:
    """The input mode in which keys arrive one by one, unechoed, Ctrl+C among them."""
    return (mode & ~(_LINE_INPUT | _ECHO_INPUT | _PROCESSED_INPUT)) | _TERMINAL_INPUT


def keys(console: Console) -> bool:
    """Whether the console gives its keys the way a terminal does. Tried, and put back."""
    mode = console.mode(INPUT)
    if mode is None:
        return False
    took = console.set_mode(INPUT, _key_by_key(mode))
    console.set_mode(INPUT, mode)
    return took


class Keyboard:
    """The console read key by key, as the bytes a terminal would have sent.

    While it is open nothing typed is echoed and Ctrl+C is a key like the
    others. What was typed before it opened is dropped: it was not an answer
    to a question that was not yet on the screen.
    """

    def __init__(self, console: Console) -> None:
        self._console = console
        self._saved: int | None = None
        #: The first half of a character that takes two units, read without its second.
        self._half = ""

    def __enter__(self) -> Keyboard:
        self._saved = self._console.mode(INPUT)
        if self._saved is not None:
            self._console.set_mode(INPUT, _key_by_key(self._saved))
            self._console.forget()
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        if self._saved is not None:
            self._console.set_mode(INPUT, self._saved)

    def read(self) -> bytes:
        """What was typed, as UTF-8; nothing once the console is gone."""
        while True:
            typed = self._console.read()
            if not typed:
                return b""
            if typed == "\x1b" and self._console.waiting(ESC_WAIT):
                # Not the Esc key: the start of an arrow, or of a paste.
                typed += self._console.read()
            text, self._half = self._half + typed, ""
            if "\ud800" <= text[-1] <= "\udbff":
                text, self._half = text[:-1], text[-1]
            whole = text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "ignore")
            if whole:
                return whole.encode("utf-8")


__all__ = ["INPUT", "OUTPUT", "Console", "Keyboard", "attended", "keys", "sequences", "system"]
