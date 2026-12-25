# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Linux: the ``bwrap`` command line, and the sockets and mount points made for it."""

from __future__ import annotations

import contextlib
import json
import os
import stat
import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

from locus_code.engine.sandbox.base import (
    GIT_NEVER_EMPTY,
    LINUX_SOCKETS,
    MAX_SOCKETS,
    PROTECTED_FILES,
    SandboxError,
)
from locus_code.engine.sandbox.paths import _folder, _program, _real, _shell, _there, _within
from locus_code.engine.sandbox.policy import Layout, Policy

#: Runs inside the sandbox's own network, in front of the command: listens on
#: its loopback and carries each connection to the engine's proxy over a Unix
#: socket, the one thing that crosses.
_RELAY = """
import os, socket, sys, threading
path, port = sys.argv[1], int(sys.argv[2])
listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
listener.bind(("127.0.0.1", port))
listener.listen(64)
child = os.fork()
if child == 0:
    listener.close()
    os.execv(sys.argv[3], sys.argv[3:])
def pump(source, sink):
    try:
        while True:
            data = source.recv(65536)
            if not data:
                break
            sink.sendall(data)
    except OSError:
        pass
    try:
        sink.shutdown(socket.SHUT_WR)
    except OSError:
        pass
def serve():
    while True:
        try:
            client, _ = listener.accept()
        except OSError:
            return
        upstream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            upstream.connect(path)
        except OSError:
            client.close()
            continue
        threading.Thread(target=pump, args=(client, upstream), daemon=True).start()
        threading.Thread(target=pump, args=(upstream, client), daemon=True).start()
threading.Thread(target=serve, daemon=True).start()
_, status = os.waitpid(child, 0)
code = os.waitstatus_to_exitcode(status)
os._exit(code if code >= 0 else 128 - code)
"""


#: The port the relay listens on inside the sandbox. The sandbox's network is
#: its own, so the number never meets another program's.
RELAY_PORT = 3128


def _sockets(folders: Iterable[Path], *, depth: int) -> list[Path]:
    """The Unix sockets in ``folders``, a few levels down."""
    found: list[Path] = []

    def look(folder: Path, left: int) -> None:
        if len(found) >= MAX_SOCKETS:
            return
        try:
            entries = list(os.scandir(folder))[:512]
        except OSError:
            return
        for entry in entries:
            try:
                mode = entry.stat(follow_symlinks=False).st_mode
            except OSError:
                continue
            if stat.S_ISSOCK(mode):
                found.append(Path(entry.path))
            elif stat.S_ISDIR(mode) and left > 0:
                look(Path(entry.path), left - 1)

    for folder in folders:
        look(folder, depth)
    return found[:MAX_SOCKETS]


def _never_empty(path: Path) -> bool:
    """Whether ``path`` is a file git stops on when it is empty."""
    return path.name in GIT_NEVER_EMPTY


def absent(layout: Layout) -> list[tuple[Path, bool]]:
    """What Linux has to hold in place although it is not there yet.

    A mount covers what exists, so a protected file that does not exist could
    simply be created: a settings file the engine reads later, a git folder
    with hooks of the command's own. Something is put where it would be: the
    first missing part of each such path, as an empty file when that part is
    the file itself, and as a folder that stays empty otherwise. Each one is
    returned with whether it is a folder.

    ``bwrap`` makes them on the real file system. They are taken away when the
    command ends (:func:`_linux_line`), or later (:func:`sweep`).

    Not every name can be held this way: see :func:`unheld`.
    """
    found: dict[Path, bool] = {}
    for path in layout.protected:
        if os.path.lexists(path):
            continue
        first = path
        while first.parent != first and not os.path.lexists(first.parent):
            first = first.parent
        if not any(_within(first, folder) for folder in layout.writable):
            continue
        if first == path and _never_empty(path):
            continue
        # Inside something that is closed as a whole, nothing needs a place.
        if any(shut != path and _within(path, shut) and _there(shut) for shut in layout.protected):
            continue
        folder = first != path or path.name not in PROTECTED_FILES
        found[first] = found.get(first, False) or folder
    return sorted(found.items(), key=lambda item: str(item[0]))


def unheld(layout: Layout) -> list[Path]:
    """The files in a git folder that a mount cannot hold while they do not exist.

    ``commondir`` names the folder git takes its hooks and its settings
    from. An empty file in its place would stop git, in the sandbox and
    outside it, for as long as a command runs. So nothing is put there: one
    that appears while a command runs is taken away when the command ends
    (:func:`_linux_line`), or later (:func:`sweep`).
    """
    return sorted(
        path
        for path in layout.protected
        if path.name == "commondir"
        and not os.path.lexists(path)
        and os.path.lexists(path.parent)
        and any(_within(path, folder) for folder in layout.writable)
    )


def _running(home: Path) -> Path:
    """Where each sandboxed command on Linux leaves its process number while it runs."""
    return home / "sandbox" / "running"


def _ledger(home: Path) -> Path:
    return home / "sandbox" / "put-in-place.json"


#: In the ledger, a file that was not there and is removed whatever it holds.
TAKEN = "taken"


def _noted(home: Path) -> dict[str, bool | str]:
    with contextlib.suppress(OSError, ValueError):
        kept = json.loads(_ledger(home).read_text(encoding="utf-8"))
        if isinstance(kept, dict):
            return {
                str(path): TAKEN if kind == TAKEN else bool(kind) for path, kind in kept.items()
            }
    return {}


def _note(home: Path, held: Sequence[tuple[Path, bool]], taken: Sequence[Path] = ()) -> None:
    """Remember what is about to be put in place, for a command that never gets to take it away.

    And what is to be taken away if it appears (:func:`unheld`).
    """
    if not held and not taken:
        return
    known = _noted(home)
    known.update({str(path): folder for path, folder in held})
    known.update({str(path): TAKEN for path in taken})
    ledger = _ledger(home)
    with contextlib.suppress(OSError):
        ledger.parent.mkdir(parents=True, exist_ok=True)
        draft = ledger.with_name(f"{ledger.name}.{os.getpid()}.tmp")
        draft.write_text(json.dumps(known), encoding="utf-8")
        os.replace(draft, ledger)


def sweep(home: Path) -> None:
    """Take away what a command that was stopped left in place.

    Nothing is touched while a sandboxed command still runs: taking a mount's
    place away from outside lets go of the mount inside. Only what is still
    empty is removed, and a file noted as one to take away if it appears.
    """
    known = _noted(home)
    if not known:
        return
    try:
        marks = list(_running(home).iterdir())
    except OSError:
        marks = []
    for mark in marks:
        try:
            os.kill(int(mark.name), 0)
        except (ValueError, ProcessLookupError):
            with contextlib.suppress(OSError):
                mark.unlink()
        except OSError:
            return
        else:
            return
    for text, kind in known.items():
        path = Path(text)
        with contextlib.suppress(OSError):
            if kind == TAKEN:
                if path.is_file() or path.is_symlink():
                    path.unlink()
            elif kind:
                path.rmdir()
            elif path.is_file() and not path.is_symlink() and path.stat().st_size == 0:
                path.unlink()
    with contextlib.suppress(OSError):
        _ledger(home).unlink()


#: The programs the line around ``bwrap`` tidies with. The rest of that line
#: is the shell's own.
TIDY = ("mkdir", "rm", "rmdir")


def programs(layout: Layout) -> dict[str, str]:
    """``bwrap`` and the programs the line tidies with, each by its full path.

    The line runs outside the sandbox. A program in a folder a sandboxed
    command can write could be one an earlier command put there, so such a
    folder is passed over, and so is a link that leads into one.

    Raises:
        SandboxError: One of them is nowhere else.
    """

    def out_of_reach(found: Path) -> bool:
        spelled = _real(found.parent) / found.name
        return all(layout.blocks_write(path) is not None for path in (spelled, found))

    where: dict[str, str] = {}
    for name in ("bwrap", *TIDY):
        found = _program(name, out_of_reach)
        if found is None:
            called = "bubblewrap (bwrap)" if name == "bwrap" else f"the {name} program"
            if _program(name) is None:
                raise SandboxError(f"{called} is not installed")
            raise SandboxError(
                f"{called} was found only in a folder a sandboxed command can write, "
                "and the sandbox starts no program from there"
            )
        where[name] = found
    return where


def _linux_line(
    run: str,
    held: Sequence[tuple[Path, bool]],
    home: Path,
    *,
    programs: Mapping[str, str],
    taken: Sequence[Path] = (),
) -> str:
    """The line that runs ``run`` and then takes away what was put in place for it.

    The shell that runs the line stays, leaves its process number while the
    command runs, and tidies only when no other sandboxed command is running.
    What is in ``taken`` was not there before and no mount holds it: it is
    removed as soon as the command ends, whatever else runs.

    ``programs`` names :data:`TIDY` by full path (:func:`programs`): the line
    looks nothing up by its bare name.
    """
    mkdir, rm, rmdir = (_shell(programs[name]) for name in TIDY)
    undo = []
    for path, folder in held:
        name = _shell(str(path))
        if folder:
            undo.append(f"{rmdir} {name} 2>/dev/null")
        else:
            undo.append(f"{{ [ -f {name} ] && [ ! -s {name} ] && {rm} -f {name}; }}")
    gone = "".join(f"{rm} -f {_shell(str(path))} 2>/dev/null; " for path in taken)
    return (
        f"m={_shell(str(_running(home)))}; "
        f'{mkdir} -p "$m" 2>/dev/null && : > "$m/$$"; '
        f"{run}; "
        f's=$?; {gone}{rm} -f "$m/$$"; b=; '
        'for f in "$m"/*; do [ -e "$f" ] || continue; '
        f'if kill -0 "${{f##*/}}" 2>/dev/null; then b=1; else {rm} -f "$f"; fi; done; '
        f'[ -n "$b" ] || {{ {"; ".join(undo) or ":"}; }}; '
        "exit $s"
    )


def linux_arguments(
    policy: Policy,
    layout: Layout,
    *,
    bwrap: str,
    cwd: Path,
    proxy_socket: Path | None = None,
) -> list[str]:
    """The ``bwrap`` command line, up to the program it starts."""
    arguments = [
        bwrap,
        "--die-with-parent",
        # No terminal of the person's to push keystrokes into.
        "--new-session",
        "--unshare-pid",
        "--unshare-ipc",
        "--unshare-uts",
        "--ro-bind",
        "/",
        "/",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
    ]
    if sys.platform != "win32" and os.getuid() == 0:
        arguments += ["--cap-drop", "ALL"]
    if policy.network.mode != "all":
        arguments.append("--unshare-net")
    # From the outside in: a mount made later covers what is below it. A
    # folder held in place above a writable one is mounted too, which is
    # what keeps it from being renamed.
    outer = [
        pin
        for pin in layout.pinned
        if _folder(pin) and any(_within(folder, pin) for folder in layout.writable)
    ]
    first = sorted(
        {folder for folder in (*layout.writable, *outer) if _there(folder)},
        key=lambda folder: (len(folder.parts), str(folder)),
    )
    for folder in first:
        arguments += ["--bind", str(folder), str(folder)]
    for shut in layout.never:
        if _there(shut) and any(_within(shut, folder) for folder in layout.writable):
            arguments += ["--ro-bind", str(shut), str(shut)]
    for folder in layout.kept:
        if _there(folder):
            arguments += ["--bind", str(folder), str(folder)]
    # A mount cannot be renamed or removed, which holds the folder in place.
    for pin in layout.pinned:
        if _folder(pin) and pin not in first:
            arguments += ["--bind", str(pin), str(pin)]
    for shut in layout.protected:
        if _there(shut) and not os.path.islink(shut):
            arguments += ["--ro-bind", str(shut), str(shut)]
    # What is protected and not there yet: something empty in its place.
    for missing, as_folder in absent(layout):
        if as_folder:
            arguments += ["--tmpfs", str(missing), "--remount-ro", str(missing)]
        else:
            arguments += ["--ro-bind", "/dev/null", str(missing)]
    # A protected name that is a link: a mount covers what the link leads
    # to, and the link itself is a name in its folder. That folder is closed
    # as a whole, after everything that is put in place inside it.
    for folder in dict.fromkeys(shut.parent for shut in layout.protected if os.path.islink(shut)):
        if _folder(folder):
            arguments += ["--ro-bind", str(folder), str(folder)]
    for shut in layout.unreadable:
        if _folder(shut):
            arguments += ["--tmpfs", str(shut)]
        elif _there(shut):
            arguments += ["--ro-bind", "/dev/null", str(shut)]
    for open_ in layout.readable:
        if _there(open_):
            arguments += ["--ro-bind", str(open_), str(open_)]
    # A socket is a file here, and the way to a service outside the sandbox.
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    hidden: list[Path] = []
    if runtime and _folder(Path(runtime)):
        hidden.append(_real(runtime))
        arguments += ["--tmpfs", str(_real(runtime))]
    sockets = [_real(path) for path in LINUX_SOCKETS if _there(Path(path))]
    sockets += _sockets([Path("/run")], depth=2)
    sockets += _sockets([path for path in layout.writable if path != layout.root], depth=2)
    for found in dict.fromkeys(sockets):
        if found == proxy_socket or any(_within(found, folder) for folder in hidden):
            continue
        arguments += ["--ro-bind", "/dev/null", str(found)]
    arguments += ["--chdir", str(cwd), "--"]
    return arguments
