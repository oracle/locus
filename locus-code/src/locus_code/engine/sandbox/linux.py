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
from collections import deque
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

from locus_code.engine.sandbox.base import (
    CHOSEN_DEPTH,
    GIT_NEVER_EMPTY,
    LINUX_HOME_SOCKETS,
    LINUX_RESOLVER,
    LINUX_RUNTIME,
    LINUX_RUNTIME_KEPT,
    LINUX_SOCKETS,
    MAX_ARGUMENTS,
    MAX_HIDDEN,
    MAX_SCANNED,
    PROTECTED_FILES,
    WORKTREES,
    SandboxError,
)
from locus_code.engine.sandbox.handover import forget, nothing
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


def _sockets(
    folders: Iterable[Path],
    *,
    apart: Sequence[Path] = (),
    spare: Sequence[Path] = (),
    depth: int | None = None,
    budget: int | None = None,
) -> tuple[list[Path], list[Path]]:
    """The Unix sockets under ``folders``, nearest first, and what was not looked into.

    The search goes level by level and looks at ``budget`` entries
    (:data:`MAX_SCANNED` when not given), or goes ``depth`` levels down. A
    folder in ``apart`` is not entered: it is searched on terms of its own.

    A folder the search did not get to is returned as well, to be hidden as
    a whole: a search that is cut short leaves nothing open. Never a folder
    that leads to one of ``spare``; such a folder is always looked into.
    """
    found: list[Path] = []
    unseen: list[Path] = []
    left = MAX_SCANNED if budget is None else budget
    seen: set[Path] = set()
    queue = deque((folder, 0) for folder in dict.fromkeys(folders))
    while queue:
        folder, level = queue.popleft()
        if folder in seen:
            continue
        seen.add(folder)
        if left <= 0 and not any(_within(path, folder) for path in spare):
            unseen.append(folder)
            continue
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    left -= 1
                    try:
                        mode = entry.stat(follow_symlinks=False).st_mode
                    except OSError:
                        continue
                    path = Path(entry.path)
                    if stat.S_ISSOCK(mode):
                        found.append(path)
                    elif (
                        stat.S_ISDIR(mode)
                        and path not in apart
                        and (depth is None or level < depth)
                    ):
                        queue.append((path, level + 1))
        except OSError:
            # A folder this user cannot look into: neither can a command.
            continue
    return found, unseen


def _whole(unseen: Sequence[Path], tops: Sequence[Path], spare: Sequence[Path]) -> list[Path]:
    """The folders to hide for ``unseen``: each as high up as hides nothing that is spared.

    Hiding a folder near the top of a temp folder takes fewer mounts than
    hiding each folder inside it that the search did not get to.
    """
    hidden: dict[Path, None] = {}
    for folder in unseen:
        highest = folder
        while (
            highest.parent not in tops
            and highest.parent != highest
            and not any(_within(path, highest.parent) for path in spare)
        ):
            highest = highest.parent
        hidden[highest] = None
    return list(hidden)


def _services() -> tuple[list[str], list[Path]]:
    """The mounts that hide where system services keep their sockets, and those folders.

    Each folder of :data:`LINUX_RUNTIME` is covered by an empty one. What a
    command still reads there is put back: a link at its top (a name for
    something kept elsewhere), the drives a person mounted, and the file
    that names the resolver.
    """
    arguments: list[str] = []
    hidden: list[Path] = []
    resolver = _real(LINUX_RESOLVER)
    for name in LINUX_RUNTIME:
        folder = _real(name)
        if folder in hidden or not _folder(folder):
            continue
        hidden.append(folder)
        arguments += ["--tmpfs", str(folder)]
        try:
            with os.scandir(folder) as entries:
                links = sorted(entry.path for entry in entries if entry.is_symlink())
        except OSError:
            links = []
        for link in links:
            with contextlib.suppress(OSError):
                arguments += ["--symlink", os.readlink(link), link]
        for kept in LINUX_RUNTIME_KEPT:
            if _folder(folder / kept) and not os.path.islink(folder / kept):
                arguments += ["--ro-bind", str(folder / kept), str(folder / kept)]
        if _within(resolver, folder) and resolver != folder and os.path.isfile(resolver):
            arguments += ["--ro-bind", str(resolver), str(resolver)]
    return arguments, hidden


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
    # With them, the folder the engine makes the project's worktrees in: an
    # empty one in its place takes no worktree from a command, which would
    # be one with settings of the command's own.
    for path in (*layout.protected, layout.root / WORKTREES):
        if os.path.lexists(path):
            continue
        first = path
        while first.parent != first and not os.path.lexists(first.parent):
            first = first.parent
        if not any(_within(first, folder) for folder in layout.writable):
            continue
        if first == path and _never_empty(path):
            continue
        if _closed(path, layout):
            continue
        folder = first != path or path.name not in PROTECTED_FILES
        found[first] = found.get(first, False) or folder
    # What is never written, wherever it is: the files a shell runs by
    # itself, the places credentials are kept. Only inside a folder a command
    # writes, which is the case when the project is the home folder.
    for path, kind in layout.named:
        if kind == "first" or os.path.lexists(path) or _kept(path, layout):
            continue
        if _closed(path, layout):
            continue
        first = path
        while first.parent != first and not os.path.lexists(first.parent):
            first = first.parent
        if not any(_within(first, folder) for folder in layout.writable):
            continue
        folder = first != path or kind == "folder"
        found[first] = found.get(first, False) or folder
    return sorted(found.items(), key=lambda item: str(item[0]))


def _closed(path: Path, layout: Layout) -> bool:
    """Whether ``path`` lies in a folder that is mounted read-only as a whole.

    Nothing inside such a folder needs a place of its own, and none could be
    made there: the folder is closed by the time a place would be made.
    """
    if any(shut != path and _within(path, shut) and _there(shut) for shut in layout.protected):
        return True
    return any(
        shut != path
        and _within(path, shut)
        and _there(shut)
        # A project inside it is open again, and what it holds with it.
        and not any(_within(path, folder) and _within(folder, shut) for folder in layout.kept)
        for shut in layout.never
    )


def _kept(path: Path, layout: Layout) -> bool:
    """Whether ``path`` is in a folder that is written although it is among the never written."""
    return any(_within(path, folder) or _within(folder, path) for folder in layout.kept)


def unheld(layout: Layout) -> list[Path]:
    """The files that a mount cannot hold while they do not exist.

    ``commondir`` names the folder git takes its hooks and its settings
    from, and ``gitdir`` the checkout a git folder belongs to. An empty file
    in the place of either would stop git, in the sandbox and outside it,
    for as long as a command runs. So nothing is put there: one that appears
    while a command runs is taken away when the command ends
    (:func:`_linux_line`), or later (:func:`sweep`).

    The same goes for the files of :data:`READ_FIRST` when the home folder
    is one a command writes.
    """
    shared = [path for path in layout.protected if path.name in GIT_NEVER_EMPTY]
    # A file a login reads in place of another: an empty one would hide the
    # person's own, so it is treated the same way.
    first = [path for path, kind in layout.named if kind == "first" and not _kept(path, layout)]
    return sorted(
        path
        for path in (*shared, *first)
        if not os.path.lexists(path)
        and os.path.lexists(path.parent)
        and any(_within(path, folder) for folder in layout.writable)
        and not _closed(path, layout)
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
    forget(home)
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
    handed: Path | None = None,
) -> str:
    """The line that runs ``run`` and then takes away what was put in place for it.

    The shell that runs the line stays, leaves its process number while the
    command runs, and tidies only when no other sandboxed command is running.
    What is in ``taken`` was not there before and no mount holds it: it is
    removed as soon as the command ends, whatever else runs. So is
    ``handed``, the file ``run`` reads its mounts from.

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
    spent = [*taken, handed] if handed is not None else taken
    gone = "".join(f"{rm} -f {_shell(str(path))} 2>/dev/null; " for path in spent)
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


def _emptied(path: Path, layout: Layout, private: Sequence[Path]) -> bool:
    """Whether ``path`` is in a temp folder given empty, outside every folder mounted into it."""
    around = [folder for folder in (*layout.writable, *private) if _within(path, folder)]
    return bool(around) and max(around, key=lambda folder: len(folder.parts)) in private


def _written(layout: Layout, private: Sequence[Path] = ()) -> list[str]:
    """The mounts for what a command writes, and for what it never writes inside that.

    A folder in ``private`` is a temp folder given to the command empty
    (:func:`_unreached`): what has rules of its own is mounted into it, and
    nothing else of it is shown.
    """
    arguments: list[str] = []
    # From the outside in: a mount made later covers what is below it. A
    # folder held in place above a writable one is mounted too, which is
    # what keeps it from being renamed.
    outer = [
        pin
        for pin in layout.pinned
        if _folder(pin) and any(_within(folder, pin) for folder in layout.writable)
    ]
    first = sorted(
        {folder for folder in (*layout.writable, *outer, *private) if _there(folder)},
        key=lambda folder: (len(folder.parts), str(folder)),
    )
    for folder in first:
        if folder in private:
            # Empty, and the command's own: what it writes there is gone
            # when it ends.
            arguments += ["--tmpfs", str(folder)]
        elif folder in layout.writable or not _emptied(folder, layout, private):
            # Not a folder between such a temp folder and the project: it
            # would bring along what is beside the project.
            arguments += _held_open(folder, layout)
    # A mount cannot be renamed or removed, which holds a folder in place.
    # These come before what is never written, so that a folder which is
    # both held and never written ends up closed, and from the outside in,
    # so that none covers one inside it.
    held = sorted(
        (pin for pin in layout.pinned if _folder(pin) and pin not in first),
        key=lambda pin: (len(pin.parts), str(pin)),
    )
    held = [pin for pin in held if not _emptied(pin, layout, private)]
    for pin in held:
        arguments += _held_open(pin, layout)
    for shut in layout.never:
        # A name that is a link is not mounted: a mount covers what the link
        # leads to, and that is among these by its own name.
        if os.path.islink(shut):
            continue
        if _there(shut) and any(_within(shut, folder) for folder in (*layout.writable, *private)):
            arguments += ["--ro-bind", str(shut), str(shut)]
    for folder in layout.kept:
        if _there(folder):
            arguments += ["--bind", str(folder), str(folder)]
    # A project that lies among the never written was mounted just now, over
    # the folders held in place inside it: those are held again.
    for pin in held:
        if any(pin != folder and _within(pin, folder) for folder in layout.kept):
            arguments += _held_open(pin, layout)
    return arguments


def _held_open(folder: Path, layout: Layout) -> list[str]:
    """The mount that holds ``folder`` in place, with what a command writes in it.

    The folder the engine makes the project's worktrees in takes no new one
    from a command: it is closed as a whole, and each worktree that is there
    is opened again by its own mount, which comes after.
    """
    how = "--ro-bind" if folder == layout.root / WORKTREES else "--bind"
    return [how, str(folder), str(folder)]


def _in_place(layout: Layout, empty: Path) -> list[str]:
    """The mounts for the protected files, and for what stands in for one that is not there.

    ``empty`` is the file that stands in for a file: empty, read and not
    written. Git reads its attributes on every command, and says so when it
    cannot.
    """
    arguments: list[str] = []
    for shut in layout.protected:
        if _there(shut) and not os.path.islink(shut):
            arguments += ["--ro-bind", str(shut), str(shut)]
    # What is protected and not there yet: something empty in its place.
    for missing, as_folder in absent(layout):
        if as_folder:
            arguments += ["--tmpfs", str(missing), "--remount-ro", str(missing)]
        else:
            arguments += ["--ro-bind", str(empty), str(missing)]
    # A protected name that is a link: a mount covers what the link leads
    # to, and the link itself is a name in its folder. That folder is closed
    # as a whole, after everything that is put in place inside it.
    for folder in dict.fromkeys(shut.parent for shut in layout.protected if os.path.islink(shut)):
        if _folder(folder):
            arguments += ["--ro-bind", str(folder), str(folder)]
    return arguments


def _unreached(
    policy: Policy, layout: Layout, *, cwd: Path, proxy_socket: Path | None, hidden: Sequence[Path]
) -> tuple[list[str], list[Path]]:
    """The mounts that hide sockets outside the folders of system services.

    ``hidden`` are the folders already hidden as a whole. No more than
    :data:`MAX_HIDDEN` places are hidden one by one. A temp folder that
    holds more is returned with the mounts: it is given to the command
    empty, which hides all of it with one mount (:func:`_written`).

    Raises:
        SandboxError: The folders the settings add hold more sockets than
            that. Such a folder is not emptied, so nothing is run.
    """

    def to_hide(path: Path) -> bool:
        return path != proxy_socket and not any(_within(path, folder) for folder in hidden)

    # A socket is a file here, and the way to a service outside the sandbox.
    # The ones known by name, and those in the temp folders, where agents
    # and desktop programs keep theirs.
    known = [Path(path) for path in LINUX_SOCKETS]
    known += [policy.user_home / name for name in LINUX_HOME_SOCKETS]
    sockets = [_real(path) for path in known if _there(path)]
    temp = [folder for folder in layout.temp if folder != layout.root]
    chosen = [path for path in layout.writable if path != layout.root and path not in temp]
    # Inside the temp folders, what has rules of its own is left as it is:
    # the project, a folder the settings name, the folder this program runs
    # from when that is a temp folder.
    named = [*chosen, *layout.never, *layout.readable]
    apart = [layout.root, *(path for path in named if any(_within(path, top) for top in temp))]
    spare = [*apart, *temp, cwd]
    if proxy_socket is not None:
        spare.append(proxy_socket)
    # A folder the settings add is the person's choice: searched near its
    # top, and never emptied for not having been searched further.
    sockets += _sockets(chosen, depth=CHOSEN_DEPTH)[0]
    sockets = [path for path in dict.fromkeys(sockets) if to_hide(path)]
    if len(sockets) > MAX_HIDDEN:
        raise SandboxError(
            f"there are {len(sockets)} sockets to hide in the folders the settings add, more "
            f"sockets than the sandbox hides one by one ({MAX_HIDDEN}), and a folder the "
            "settings add is not emptied"
        )
    found, unseen = _sockets(temp, apart=apart, spare=spare)
    closed = _whole(unseen, temp, spare)
    private: list[Path] = []
    folders: list[Path] = []
    for top in temp:
        mine = [path for path in dict.fromkeys(found) if _top(path, temp) == top and to_hide(path)]
        whole = [folder for folder in closed if _top(folder, temp) == top]
        if len(sockets) + len(folders) + len(mine) + len(whole) > MAX_HIDDEN:
            private.append(top)
            continue
        sockets += [path for path in mine if path not in sockets]
        folders += whole
    arguments: list[str] = []
    for socket_ in sockets:
        arguments += ["--ro-bind", "/dev/null", str(socket_)]
    # Empty and closed: a command that writes there is told so, where an
    # open one would take the file and lose it when the command ends.
    for folder in folders:
        arguments += ["--tmpfs", str(folder), "--remount-ro", str(folder)]
    return arguments, private


def _top(path: Path, temp: Sequence[Path]) -> Path | None:
    """The temp folder ``path`` is in: the innermost, when one lies in another."""
    around = [folder for folder in temp if _within(path, folder)]
    return max(around, key=lambda folder: len(folder.parts)) if around else None


def linux_arguments(
    policy: Policy,
    layout: Layout,
    *,
    bwrap: str,
    cwd: Path,
    proxy_socket: Path | None = None,
) -> list[str]:
    """The ``bwrap`` command line, up to the program it starts.

    Raises:
        SandboxError: It would be longer than ``bwrap`` takes.
    """
    return _mounts(policy, layout, bwrap=bwrap, cwd=cwd, proxy_socket=proxy_socket)[0]


def _mounts(
    policy: Policy,
    layout: Layout,
    *,
    bwrap: str,
    cwd: Path,
    proxy_socket: Path | None = None,
) -> tuple[list[str], list[Path]]:
    """:func:`linux_arguments`, and the temp folders the command is given empty."""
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
    # Where services keep their sockets: hidden first, so that a project or
    # a folder the settings name there is mounted over it afterwards.
    services, hidden = _services()
    arguments += services
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime and _folder(Path(runtime)):
        hidden.append(_real(runtime))
        arguments += ["--tmpfs", str(_real(runtime))]
    hides, private = _unreached(policy, layout, cwd=cwd, proxy_socket=proxy_socket, hidden=hidden)
    arguments += _written(layout, private)
    arguments += _in_place(layout, nothing(policy.home))
    for shut in layout.unreadable:
        if _folder(shut):
            arguments += ["--tmpfs", str(shut)]
        elif _there(shut):
            arguments += ["--ro-bind", "/dev/null", str(shut)]
    for open_ in layout.readable:
        if _there(open_):
            arguments += ["--ro-bind", str(open_), str(open_)]
    arguments += hides
    if _emptied(cwd, layout, private):
        # The folder the command starts in, when it is one that is not shown.
        arguments += ["--dir", str(cwd)]
    for folder in private:
        # Given empty, and no more the command's to write than it was: closed
        # again, after everything that is mounted into it.
        if not any(_within(folder, open_) for open_ in layout.writable):
            arguments += ["--remount-ro", str(folder)]
    arguments += ["--chdir", str(cwd), "--"]
    if len(arguments) > MAX_ARGUMENTS:
        raise SandboxError(
            f"the sandbox needs {len(arguments)} arguments for the mounts of this project, "
            f"more than bubblewrap takes ({MAX_ARGUMENTS}): it holds too many git folders, "
            "worktrees or closed places to keep each in place"
        )
    return arguments, private
