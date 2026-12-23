# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Windows: a file that only its owner can read.

On macOS and Linux the file the sign-ins are stored in is closed to everybody
but its owner by its mode (``chmod 600``). Windows has no mode. Who may open a
file is a list kept with the file, and a new file takes the list of the folder
it is made in: under the person's own profile that already shuts other people
out, and anywhere else (``LOCUS_CODE_HOME`` on a shared drive) it usually lets
them read.

:func:`owner_only` gives a file a list of its own, with three entries: the
person, the system, and the administrators of the machine, who can read any
file there as ``root`` can elsewhere. Nothing is taken over from the folder
afterwards. The file itself stays what it is on every system: no key is put
under a second lock that could be lost with a password.
"""

from __future__ import annotations

import ctypes
import os
import re
import sys
from ctypes import wintypes
from functools import lru_cache
from typing import Any

_TOKEN_QUERY = 0x0008
_TOKEN_USER = 1
_SDDL_REVISION = 1
_FILE_OBJECT = 1
_DACL = 0x00000004
#: With it, the list is the file's own: nothing is added to it from the folder.
_PROTECTED_DACL = 0x80000000

#: One entry of an access list written as text: ``(A;;FA;;;SY)``.
_ENTRY = re.compile(r"\(([^)]*)\)")


class _Calls:
    """The system calls, made through ``ctypes``. Nothing in here exists on another system."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise OSError("access lists are a Windows facility")
        handle, dword, pointer = wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p
        out = ctypes.POINTER(pointer)
        self.kernel: Any = ctypes.WinDLL("kernel32", use_last_error=True)
        self.advapi: Any = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel: dict[str, tuple[Any, tuple[Any, ...]]] = {
            "GetCurrentProcess": (handle, ()),
            "CloseHandle": (wintypes.BOOL, (handle,)),
            "LocalFree": (pointer, (pointer,)),
        }
        advapi: dict[str, tuple[Any, tuple[Any, ...]]] = {
            "OpenProcessToken": (wintypes.BOOL, (handle, dword, ctypes.POINTER(handle))),
            "GetTokenInformation": (
                wintypes.BOOL,
                (handle, ctypes.c_int, pointer, dword, ctypes.POINTER(dword)),
            ),
            "ConvertSidToStringSidW": (wintypes.BOOL, (pointer, out)),
            "ConvertStringSecurityDescriptorToSecurityDescriptorW": (
                wintypes.BOOL,
                (wintypes.LPCWSTR, dword, out, pointer),
            ),
            "ConvertSecurityDescriptorToStringSecurityDescriptorW": (
                wintypes.BOOL,
                (pointer, dword, dword, out, pointer),
            ),
            "GetSecurityDescriptorDacl": (
                wintypes.BOOL,
                (pointer, ctypes.POINTER(wintypes.BOOL), out, ctypes.POINTER(wintypes.BOOL)),
            ),
            "GetNamedSecurityInfoW": (
                dword,
                (wintypes.LPCWSTR, ctypes.c_int, dword, out, out, out, out, out),
            ),
            "SetNamedSecurityInfoW": (
                dword,
                (wintypes.LPCWSTR, ctypes.c_int, dword, pointer, pointer, pointer, pointer),
            ),
        }
        for library, signatures in ((self.kernel, kernel), (self.advapi, advapi)):
            for name, (result, arguments) in signatures.items():
                function = getattr(library, name)
                function.restype, function.argtypes = result, arguments

    def refused(self, code: int | None = None) -> OSError:
        """The error of the call that just failed, or the one ``code`` names."""
        if sys.platform != "win32":
            return OSError("access lists are a Windows facility")
        return ctypes.WinError(ctypes.get_last_error() if code is None else code)

    def text(self, address: ctypes.c_void_p) -> str:
        """The text the system wrote at ``address``, which is then given back to it."""
        try:
            return ctypes.wstring_at(address.value or 0)
        finally:
            self.kernel.LocalFree(address)

    def person(self) -> str:
        """Who this process runs as, the way an access list names them (``S-1-5-21-...``)."""
        token = wintypes.HANDLE()
        if not self.advapi.OpenProcessToken(
            self.kernel.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)
        ):
            raise self.refused()
        try:
            size = wintypes.DWORD()
            self.advapi.GetTokenInformation(token, _TOKEN_USER, None, 0, ctypes.byref(size))
            held = ctypes.create_string_buffer(size.value)
            if not self.advapi.GetTokenInformation(
                token, _TOKEN_USER, held, size, ctypes.byref(size)
            ):
                raise self.refused()
            # What was written starts with where the person's identifier is.
            identifier = ctypes.cast(held, ctypes.POINTER(ctypes.c_void_p)).contents
            written = ctypes.c_void_p()
            if not self.advapi.ConvertSidToStringSidW(identifier, ctypes.byref(written)):
                raise self.refused()
            return self.text(written)
        finally:
            self.kernel.CloseHandle(token)

    def described(self, descriptor: ctypes.c_void_p) -> str:
        """An access list as text, the same text for the same list."""
        written = ctypes.c_void_p()
        if not self.advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW(
            descriptor, _SDDL_REVISION, _DACL, ctypes.byref(written), None
        ):
            raise self.refused()
        return self.text(written)

    def parsed(self, wanted: str) -> ctypes.c_void_p:
        """The access list ``wanted`` describes. The caller gives it back with ``LocalFree``."""
        descriptor = ctypes.c_void_p()
        if not self.advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            wanted, _SDDL_REVISION, ctypes.byref(descriptor), None
        ):
            raise self.refused()
        return descriptor

    def of(self, path: str) -> str:
        """The access list of the file ``path``, as text."""
        descriptor = ctypes.c_void_p()
        failed = self.advapi.GetNamedSecurityInfoW(
            path, _FILE_OBJECT, _DACL, None, None, None, None, ctypes.byref(descriptor)
        )
        if failed:
            raise self.refused(failed)
        try:
            return self.described(descriptor)
        finally:
            self.kernel.LocalFree(descriptor)

    def give(self, path: str, wanted: str) -> None:
        """Make ``wanted`` the whole access list of the file ``path``."""
        descriptor = self.parsed(wanted)
        try:
            present, defaulted = wintypes.BOOL(), wintypes.BOOL()
            entries = ctypes.c_void_p()
            if not self.advapi.GetSecurityDescriptorDacl(
                descriptor, ctypes.byref(present), ctypes.byref(entries), ctypes.byref(defaulted)
            ):
                raise self.refused()
            failed = self.advapi.SetNamedSecurityInfoW(
                path, _FILE_OBJECT, _DACL | _PROTECTED_DACL, None, None, entries, None
            )
            if failed:
                raise self.refused(failed)
        finally:
            self.kernel.LocalFree(descriptor)


@lru_cache(maxsize=1)
def _calls() -> _Calls:
    return _Calls()


def _shape(described: str) -> tuple[bool, frozenset[str]]:
    """What matters of an access list written as text: is it the file's own, and who is on it.

    ``D:PAI(A;;FA;;;SY)(A;;FA;;;BA)`` is the file's own (``P``) and has two
    entries. The order of the entries and the other letters before them say
    nothing about who can open the file.
    """
    head = described.partition("(")[0].partition("D:")[2]
    return "P" in head, frozenset(_ENTRY.findall(described))


@lru_cache(maxsize=1)
def _wanted() -> tuple[str, tuple[bool, frozenset[str]]]:
    """The list a closed file has: as it is asked for, and its shape as the system writes it."""
    calls = _calls()
    # Full access for the person, the system (SY) and the administrators (BA); P: nothing
    # is taken over from the folder.
    asked = f"D:P(A;;FA;;;{calls.person()})(A;;FA;;;SY)(A;;FA;;;BA)"
    descriptor = calls.parsed(asked)
    try:
        return asked, _shape(calls.described(descriptor))
    finally:
        calls.kernel.LocalFree(descriptor)


def is_owner_only(path: str | os.PathLike[str]) -> bool:
    """Whether the file can be opened by its owner, the system and the administrators only.

    Raises:
        OSError: The file's access list could not be read.
    """
    return _shape(_calls().of(os.fspath(path))) == _wanted()[1]


def owner_only(path: str | os.PathLike[str]) -> bool:
    """Close the file ``path`` to everybody but the person. Whether it is closed now.

    False where the system refused: the file is left as it was, and the
    caller says so.
    """
    try:
        if is_owner_only(path):
            return True
        _calls().give(os.fspath(path), _wanted()[0])
        return is_owner_only(path)
    except (OSError, AttributeError):
        return False
