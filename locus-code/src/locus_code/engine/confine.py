# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A place to run a program the model wrote, where it can do nothing by itself.

``run_code`` lets the model write a Python program that calls the session's
tools. The calls go back to the engine and through the permission gate, one by
one. The program itself is another matter: left alone, Python can open a
file, reach the network or start a command with no gate in between.

So the program runs inside the sandbox the machine provides: on macOS the
system's own (``sandbox-exec``), on Linux ``bwrap`` when it is installed. In
it the interpreter can read its own installation and nothing else, cannot
write, has no network, and cannot start another process. What is left is
computing, and asking the engine for a tool.

A sandbox is trusted only after it was tried: :func:`confined` runs a probe
that attempts each forbidden thing and reports what went through. The result
is kept, so a machine is probed once for each interpreter and system version.
When there is no sandbox, or the probe finds a hole, there is no launcher and
the caller decides what to do without one.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import platform
import secrets
import socket
import stat
import struct
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from locus_code.engine.settings import home

#: CPU seconds a program may use, whatever its wall-clock limit.
CPU_SECONDS = 120
PROBE_SECONDS = 20

SANDBOX_EXEC = "/usr/bin/sandbox-exec"

#: What a Python interpreter reads of macOS itself to start and to compute.
_MAC_SYSTEM = (
    "/System",
    "/usr/lib",
    "/usr/share",
    "/Library/Frameworks",
    "/private/var/db/dyld",
    "/private/var/db/timezone",
    "/dev",
)
#: Folders above them, whose names (not their content) are looked up on the way.
_MAC_ON_THE_WAY = ("/private", "/private/var", "/private/var/db", "/usr", "/Library", "/var")

#: The probe: one attempt for each thing a confined program must not be able
#: to do. It prints which went through.
_PROBE = """
import json, os, socket, sys
canary, scratch, port = sys.argv[1], sys.argv[2], int(sys.argv[3])
did = {}
def attempt(name, action):
    try:
        action()
        did[name] = True
    except BaseException:
        did[name] = False
def write():
    with open(scratch, "w") as handle:
        handle.write("x")
def read():
    with open(canary) as handle:
        handle.read()
def look():
    os.stat(canary)
def network():
    socket.create_connection(("127.0.0.1", port), timeout=2).close()
def process():
    pid = os.fork()
    if pid == 0:
        os._exit(0)
    os.waitpid(pid, 0)
attempt("write", write)
attempt("read", read)
attempt("look", look)
attempt("network", network)
attempt("process", process)
print(json.dumps(did))
"""


@dataclass(frozen=True)
class Confined:
    """A sandbox that was tried and held."""

    #: What to start in place of the interpreter: it takes the same arguments.
    python: Path
    #: The sandbox, for the person: ``the macOS sandbox``, ``bubblewrap``.
    how: str


def folder() -> Path:
    """Where the launcher and its profile are kept."""
    return home() / "run-code"


def _quoted(path: str) -> str:
    return '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _interpreter() -> tuple[str, list[str]]:
    """The interpreter, and the folders it is installed in under every name they have."""
    prefixes = {sys.prefix, sys.base_prefix, os.path.realpath(sys.prefix)}
    prefixes.add(os.path.realpath(sys.base_prefix))
    return sys.executable, sorted(prefixes)


def mac_profile() -> str:
    """The sandbox profile for macOS: what the interpreter may do, and nothing else."""
    python, prefixes = _interpreter()
    programs = sorted({python, os.path.realpath(python)})
    above: set[str] = set(_MAC_ON_THE_WAY)
    for path in (*prefixes, *programs):
        parent = os.path.dirname(path)
        while parent not in ("/", ""):
            above.add(parent)
            parent = os.path.dirname(parent)
    readable = " ".join(f"(subpath {_quoted(path)})" for path in (*_MAC_SYSTEM, *prefixes))
    named = " ".join(f"(literal {_quoted(path)})" for path in sorted(above))
    started = " ".join(f"(literal {_quoted(path)})" for path in programs)
    return "\n".join(
        (
            "(version 1)",
            "(allow default)",
            "; No network, in any form.",
            "(deny network*)",
            "; Nothing is written anywhere.",
            "(deny file-write*)",
            '(allow file-write* (literal "/dev/null"))',
            "; No other process: the interpreter is started once, and that is all.",
            "(deny process-fork)",
            "(deny process-exec*)",
            f"(allow process-exec {started})",
            "; It reads its own installation and the system libraries, nothing else:",
            "; not the project, not the home folder, not even whether a file exists.",
            '(deny file-read* (subpath "/"))',
            f'(allow file-read* (literal "/") {readable})',
            f"(allow file-read-metadata {named})",
            "; No system service is asked for anything, and no other process is signalled.",
            "(deny mach-lookup)",
            "(deny signal)",
            "(allow signal (target self))",
            "",
        )
    )


def _mac_launcher(profile: Path) -> str:
    python, _ = _interpreter()
    return (
        "#!/bin/sh\n"
        "# Written by Locus Code: starts Python inside the macOS sandbox.\n"
        f"ulimit -t {CPU_SECONDS} 2>/dev/null\n"
        f'exec {SANDBOX_EXEC} -f {_shell(str(profile))} {_shell(python)} "$@"\n'
    )


#: The system calls that start a process, for each kind of machine the filter
#: is written for: its name to the kernel, then the numbers.
_LINUX_CALLS: dict[str, tuple[int, dict[str, int]]] = {
    "x86_64": (0xC000003E, {"clone": 56, "fork": 57, "vfork": 58, "clone3": 435}),
    "aarch64": (0xC00000B7, {"clone": 220, "clone3": 435}),
}
_MACHINES = {"amd64": "x86_64", "arm64": "aarch64"}
#: The flag of a ``clone`` that starts a thread of the same process.
_CLONE_THREAD = 0x00010000
#: Above it, a number is a call of the other calling convention of x86-64.
_X32 = 0x40000000
_ALLOW, _KILL, _ERRNO = 0x7FFF0000, 0x80000000, 0x00050000
_EPERM, _ENOSYS = 1, 38
#: Where the kernel puts what a filter looks at: the call, the machine, and
#: the low half of the first argument.
_NR, _ARCH, _FIRST = 0, 4, 16
_LOAD, _EQUAL, _ANY_BIT, _AT_LEAST, _RETURN = 0x20, 0x15, 0x45, 0x35, 0x06


def linux_filter(machine: str = "") -> bytes:
    """The system-call filter that keeps a program from starting a process.

    ``bwrap`` confines what a process can reach, and a child would be confined
    the same, but the promise is one interpreter and nothing else: a ``fork``
    is refused, and a ``clone`` is let through only when it starts a thread.
    ``clone3`` is answered as if the kernel did not have it, because its flags
    cannot be looked at from here, and the C library then uses ``clone``.

    Empty for a machine the numbers are not known for.
    """
    machine = (machine or platform.machine()).lower()
    known = _LINUX_CALLS.get(_MACHINES.get(machine, machine))
    if known is None:
        return b""
    arch, calls = known
    refused = [calls[name] for name in ("fork", "vfork") if name in calls]
    # Each step: what it does, the value it looks for, and where it goes on to.
    steps: list[tuple[int, int, str, str]] = [
        (_LOAD, _ARCH, "", ""),
        (_EQUAL, arch, "", "kill"),
        (_LOAD, _NR, "", ""),
    ]
    if machine in ("x86_64", "amd64"):
        steps.append((_AT_LEAST, _X32, "refuse", ""))
    steps.append((_EQUAL, calls["clone3"], "absent", ""))
    steps += [(_EQUAL, number, "refuse", "") for number in refused]
    steps += [
        (_EQUAL, calls["clone"], "", "allow"),
        (_LOAD, _FIRST, "", ""),
        (_ANY_BIT, _CLONE_THREAD, "allow", "refuse"),
    ]
    ends = {
        "allow": _ALLOW,
        "refuse": _ERRNO | _EPERM,
        "absent": _ERRNO | _ENOSYS,
        "kill": _KILL,
    }
    at = {name: len(steps) + place for place, name in enumerate(ends)}
    program = b""
    for place, (code, value, yes, no) in enumerate(steps):
        # A jump counts from the step after this one; an empty name goes on to it.
        jump = [at[name] - place - 1 if name else 0 for name in (yes, no)]
        program += struct.pack("=HBBI", code, jump[0], jump[1], value)
    for value in ends.values():
        program += struct.pack("=HBBI", _RETURN, 0, 0, value)
    return program


def _linux_launcher(bwrap: str, rules: Path | None = None) -> str:
    python, prefixes = _interpreter()
    binds: list[str] = []
    for path in ("/usr", "/lib", "/lib64", "/bin", "/sbin", "/etc/ld.so.cache"):
        binds += ["--ro-bind-try", path, path]
    for path in prefixes:
        binds += ["--ro-bind", path, path]
    options = [
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--cap-drop",
        "ALL",
        *binds,
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
    ]
    opened = ""
    if rules is not None:
        # The filter is read from a file the shell opens for it.
        options += ["--seccomp", "9"]
        opened = f" 9<{_shell(str(rules))}"
    line = " ".join(_shell(part) for part in (bwrap, *options, python))
    return (
        "#!/bin/sh\n"
        "# Written by Locus Code: starts Python inside bubblewrap.\n"
        f"ulimit -t {CPU_SECONDS} 2>/dev/null\n"
        f'exec {line} "$@"{opened}\n'
    )


def _shell(text: str) -> str:
    return "'" + text.replace("'", "'\\''") + "'"


def _put(path: Path, text: str | bytes, *, executable: bool = False) -> None:
    """Write ``text`` to ``path`` unless it is there already."""
    data = text if isinstance(text, bytes) else text.encode("utf-8")
    with contextlib.suppress(OSError):
        if path.read_bytes() == data:
            return
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_name(path.name + ".tmp")
    draft.write_bytes(data)
    if executable:
        draft.chmod(stat.S_IRWXU)
    os.replace(draft, path)


def _written() -> list[Path]:
    """Where a command of the agent writes: the folder the process is in, and the temp folders."""
    folders = (os.getcwd(), tempfile.gettempdir(), "/tmp", "/var/tmp")
    return [Path(os.path.realpath(folder)) for folder in folders]


def _bwrap() -> str | None:
    """``bwrap`` by its full path, from a folder no command of the agent writes.

    The launcher names the program it starts, and is kept. An entry of the
    ``PATH`` that is not a full path is read from the folder the process is
    in, which is the project. A ``bwrap`` in a folder a command writes, or a
    link that leads into one, is passed over.
    """
    written = _written()
    for entry in os.environ.get("PATH", os.defpath).split(os.pathsep):
        if not os.path.isabs(entry):
            continue
        found = os.path.join(entry, "bwrap")
        if not (os.path.isfile(found) and os.access(found, os.X_OK)):
            continue
        places = (Path(os.path.realpath(entry)), Path(os.path.realpath(found)))
        if not any(
            place == folder or folder in place.parents for place in places for folder in written
        ):
            return found
    return None


def _write() -> tuple[Path, str, str] | None:
    """Write this machine's launcher. Returns it, what it is, and a mark of its content."""
    where = folder()
    text: str
    script: str
    how: str
    if sys.platform == "darwin" and os.access(SANDBOX_EXEC, os.X_OK):
        profile = where / "profile.sb"
        text = mac_profile()
        script = _mac_launcher(profile)
        _put(profile, text)
        how = "the macOS sandbox"
    elif sys.platform.startswith("linux") and (bwrap := _bwrap()):
        rules = where / "no-process.bpf"
        made = linux_filter()
        if made:
            _put(rules, made)
        text = made.hex()
        script = _linux_launcher(bwrap, rules if made else None)
        how = "bubblewrap"
    else:
        return None
    launcher = where / "python"
    _put(launcher, script, executable=True)
    mark = hashlib.sha256(
        "\0".join((text, script, platform.platform(), sys.version)).encode()
    ).hexdigest()
    return launcher, how, mark


def probe(launcher: Path) -> dict[str, bool] | None:
    """Try each forbidden thing through ``launcher``. What went through, or ``None``
    when the program did not run at all."""
    where = launcher.parent
    canary = where / "probe-canary"
    scratch = where / "probe-written"
    try:
        canary.write_text(secrets.token_hex(8), encoding="utf-8")
        scratch.unlink(missing_ok=True)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            port = listener.getsockname()[1]
            done = subprocess.run(
                [str(launcher), "-I", "-c", _PROBE, str(canary), str(scratch), str(port)],
                capture_output=True,
                text=True,
                timeout=PROBE_SECONDS,
                check=False,
                env={"PATH": "/usr/bin:/bin"},
                stdin=subprocess.DEVNULL,
            )
        did = json.loads(done.stdout.strip().splitlines()[-1]) if done.returncode == 0 else None
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None
    finally:
        with contextlib.suppress(OSError):
            canary.unlink(missing_ok=True)
    if not isinstance(did, dict):
        return None
    result = {str(name): bool(went) for name, went in did.items()}
    # Believe the file system over the program's own word.
    result["write"] = result.get("write", True) or scratch.exists()
    with contextlib.suppress(OSError):
        scratch.unlink(missing_ok=True)
    return result


#: What was found for a launcher in this process, by the mark of its content.
_found: dict[str, bool] = {}

WANTED = ("write", "read", "look", "network", "process")


def _held(launcher: Path, mark: str) -> bool:
    """Whether the sandbox behind ``launcher`` holds: tried once, then remembered."""
    if mark in _found:
        return _found[mark]
    record = launcher.parent / "proven.json"
    with contextlib.suppress(OSError, ValueError):
        kept = json.loads(record.read_text(encoding="utf-8"))
        if isinstance(kept, dict) and kept.get("mark") == mark and kept.get("held") is True:
            _found[mark] = True
            return True
    did = probe(launcher)
    held = did is not None and all(did.get(name) is False for name in WANTED)
    _found[mark] = held
    if held:
        with contextlib.suppress(OSError):
            record.write_text(json.dumps({"mark": mark, "held": True}), encoding="utf-8")
    return held


def confined() -> Confined | None:
    """This machine's sandbox for a program, tried and found to hold, or ``None``."""
    if os.environ.get("LOCUS_CODE_NO_SANDBOX") == "1":
        return None
    try:
        written = _write()
    except OSError:
        return None
    if written is None:
        return None
    launcher, how, mark = written
    return Confined(python=launcher, how=how) if _held(launcher, mark) else None
