# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""How Windows writes things: a path, the address of a file, the name of a program.

The engine reads paths and command lines as text in a few places: a path rule
is matched against a path, a ``file:`` address is turned into a path, a rule
for a command is tested against the name of its program. Each of them takes
forward slashes and exact names for granted. The conversions Windows needs
are here, in one place, and the code that uses them asks :func:`on_windows`
first: on any other system nothing changes.
"""

from __future__ import annotations

import contextlib
import ntpath
import sys
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname


def on_windows() -> bool:
    """Whether this is Windows. Asked at each call, so a test can say that it is."""
    return sys.platform == "win32"


def slashed(path: str) -> str:
    r"""A Windows path as patterns are compared with it: ``C:/proj/a.py``.

    Forward slashes, and the drive letter in capitals: ``c:\proj`` and
    ``C:\proj`` are the same folder whatever the volume does with case.
    """
    text = path.replace("\\", "/")
    if text[1:2] == ":" and text[0].isalpha():
        text = text[0].upper() + text[1:]
    return text


def bash_path(path: str) -> str:
    r"""A Windows path as Git Bash writes it: ``C:\proj\a.py`` is ``/c/proj/a.py``."""
    text = slashed(path)
    if text[1:2] == ":" and text[0].isalpha():
        return f"/{text[0].lower()}{text[2:]}"
    return text


def uri_path(uri: str) -> str:
    """The path a ``file:`` address names.

    On Windows the path part of ``file:///C:/proj/a.py`` is ``/C:/proj/a.py``.
    Taken as it stands that is a folder named ``C:`` at the top of the current
    drive, and the file is not found.
    """
    parts = urlparse(uri)
    if on_windows():
        # A host is a share on another machine: \\host\share\a.py.
        host = parts.netloc if parts.netloc not in ("", "localhost") else ""
        # Refused when the path has a second colon in it: no Windows path does.
        with contextlib.suppress(OSError):
            return url2pathname(f"//{host}{parts.path}" if host else parts.path)
    return unquote(parts.path)


#: What Windows adds to the name of a program by itself: ``git`` starts ``git.exe``.
PROGRAM_SUFFIXES = (".exe", ".cmd", ".bat", ".com")


def names_folder(word: str) -> bool:
    r"""Whether a command word says where its program is, the Windows way: ``C:\Git\git``."""
    return "\\" in word or (word[1:2] == ":" and word[0].isalpha())


def program_name(word: str) -> str:
    r"""The program a command word starts on Windows: ``C:\Git\cmd\GIT.EXE`` is ``git``.

    One program goes by several names there. The folder is set off by either
    slash or by a drive letter, capitals do not count, the suffix may be left
    out, and dots and spaces at the end of a name are dropped.
    """
    base = ntpath.basename(word).lower()
    # Not down to nothing: ``.`` is the shell's own command for reading a script.
    base = base.rstrip(". ") or base
    for suffix in PROGRAM_SUFFIXES:
        if base.endswith(suffix) and base != suffix:
            return base[: -len(suffix)]
    return base


#: The names Windows keeps for devices, in whichever folder they are written.
_DEVICES = frozenset(
    {"con", "prn", "aux", "nul", "conin$", "conout$"}
    | {f"{port}{number}" for port in ("com", "lpt") for number in "0123456789\u00b9\u00b2\u00b3"}
)


def device_name(name: str) -> bool:
    """Whether Windows keeps ``name`` for a device: ``nul``, ``con.txt``, ``COM1``.

    Such a name is no folder and no file there, with or without an ending.
    """
    return name.split(".", 1)[0].rstrip().lower() in _DEVICES


def odd_name(path: str) -> str | None:
    r"""Why Windows would open something else than the file ``path`` reads as, if it would.

    Windows opens more than a name says. ``notes.txt.`` and ``notes.txt `` are
    ``notes.txt``. ``key.pem::$DATA`` is the content of ``key.pem``, and
    ``build.log:kept`` a second content stored beside ``build.log``. ``nul``,
    ``con`` and ``com1`` are devices in any folder, and ``\\.\`` leads to all
    of them. A rule is read against the name as it is written, so each of
    these is a way past a rule, and a device can keep a tool waiting for ever.
    """
    if path.replace("/", "\\").startswith(("\\\\.\\", "\\\\?\\")):
        return "a path into the devices of the system"
    for part in ntpath.splitdrive(path)[1].replace("/", "\\").split("\\"):
        if part in ("", ".", ".."):
            continue
        if ":" in part:
            return "a second content stored beside a file (the part after the colon)"
        if part != part.rstrip(". "):
            return "a name that ends in a dot or a space, which Windows leaves out"
        if device_name(part):
            return "a device of the system, not a file"
    return None


def program_files() -> str:
    r"""The folder programs are installed in for everybody: ``C:\Program Files``.

    Read from where the system itself keeps it, not from the environment: a
    person can set a variable for their own programs, and what is looked for
    in this folder is there to bind them.
    """
    if sys.platform == "win32":
        with contextlib.suppress(OSError, ImportError, AttributeError):
            import winreg

            where = r"SOFTWARE\Microsoft\Windows\CurrentVersion"
            access = winreg.KEY_READ | winreg.KEY_WOW64_64KEY
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, where, 0, access) as key:
                folder, _ = winreg.QueryValueEx(key, "ProgramFilesDir")
            if isinstance(folder, str) and ntpath.isabs(folder):
                return folder
    return r"C:\Program Files"
