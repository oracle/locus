# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The files ``/mcp`` writes: a settings file, and what a person typed, kept apart.

A settings file is read by the agent's file tools, and a project's can be
committed. So nothing a person types at a question that does not show it (a
token, the value of a header, the value of a variable a program needs) is
written into one. It is kept in the Locus Code home folder, beside the
sign-ins made in the browser: one file a server, which only its owner can
read, which the agent's file tools are refused and which a sandboxed command
cannot read. The server's entry names what is kept and holds no value::

    "search": {"url": "https://mcp.example.com/mcp", "kept": {"headers": ["Authorization"]}}

What is kept belongs to the address or the command line it was typed for: an
entry of the same name that leads elsewhere is not given it.

A project's settings file is written where it is and nowhere else. A
repository can ship a link in its place, and what is written through a link
lands where the link says.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import secrets
import stat
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from locus_code.engine import winacl
from locus_code.engine.settings import home

#: The folder, in the Locus Code home, where sign-ins to servers are kept.
TOKENS = "mcp-tokens"
#: The parts of an entry that can hold a value a person typed.
PARTS = ("headers", "env")
#: A server's name as ``/mcp add`` takes it. Only such a name becomes part of a file's name.
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,31}")
#: What is said of an entry, written by hand, whose name is not such a name.
RENAME = (
    "its name cannot name a file, so the server cannot hold a sign-in or a value that "
    "was typed for it. Rename the entry: a letter first, then letters, digits, - and _ "
    "(32 at most)"
)


def tokens_dir() -> Path:
    return home() / TOKENS


def checked(name: str) -> str:
    """``name``, when a file can be named after it. ``ValueError`` otherwise.

    A name in a settings file is whatever was written there, by a person or
    by a repository. No path is ever built from one that could lead out of
    the folder: ``../..``, a separator of either kind, a drive.
    """
    if not NAME.fullmatch(name):
        raise ValueError(RENAME)
    return name


def leads_to(spec: dict[str, Any]) -> str:
    """What the entry leads to: its command line, or its address."""
    if spec.get("command"):
        return "\0".join([str(spec["command"]), *[str(a) for a in spec.get("args") or []]])
    return str(spec.get("url") or "")


# ------------------------------------------------------- a settings file --


def target(path: Path, *, own: bool) -> Path:
    """The file that is written for the settings file ``path``.

    ``own`` says it is the person's own file, in the Locus Code home. A link
    there is theirs (settings kept with their other dotfiles) and is
    followed. A project's file is never written through a link:
    ``ValueError``, which names the path.
    """
    if own:
        return Path(os.path.realpath(path))
    folder = path.parent
    inside = os.path.join(os.path.realpath(folder.parent), folder.name, path.name)
    apart = os.path.normcase(os.path.realpath(path)) != os.path.normcase(inside)
    if folder.is_symlink() or path.is_symlink() or apart:
        raise ValueError(
            f"{path} is a link, or is reached through one, and a project's settings are "
            "not written through a link: it could lead anywhere. Nothing was written. "
            "Keep the server in your own settings, or put a file in the link's place."
        )
    return path


def write_settings(path: Path, data: dict[str, Any], *, own: bool) -> Path:
    """Write a settings file whole: beside it, then moved into place. Returns the file.

    The file keeps the mode it had. What is written beside it has a name
    nobody could have put a link at, and is refused if somebody did.
    ``ValueError`` when the file cannot be written.
    """
    real = target(path, own=own)
    temporary = real.with_name(f".{real.name}.{secrets.token_hex(6)}.new")
    made = False
    try:
        real.parent.mkdir(parents=True, exist_ok=True)
        mode = stat.S_IMODE(real.stat().st_mode) if real.exists() else None
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        handle = os.open(temporary, flags, 0o666)
        made = True
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(json.dumps(data, indent=2) + "\n")
        if os.name == "posix" and mode is not None:
            os.chmod(temporary, mode)
        os.replace(temporary, real)
    except OSError as exc:
        if made:
            with contextlib.suppress(OSError):
                os.unlink(temporary)
        raise ValueError(f"{path} cannot be written: {exc.strerror or exc}") from exc
    return real


# ------------------------------------------------- a file only its owner reads --


def closed_to_others(path: Path) -> bool:
    """Close ``path`` to the other accounts of this machine. Whether it is closed now."""
    if sys.platform == "win32":
        return winacl.owner_only(path)
    os.chmod(path, 0o600)
    return True


def private(path: Path, text: str) -> None:
    """Write ``text`` to ``path``, which only the person can read.

    Written beside the file and moved into place, and closed before anything
    is in it. ``OSError`` when it cannot be written or cannot be closed:
    nothing is kept then.
    """
    folder = path.parent
    folder.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        with contextlib.suppress(OSError):
            os.chmod(folder, 0o700)
    handle, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(folder))
    try:
        if not closed_to_others(Path(temporary)):
            raise PermissionError(
                "it could not be closed to the other accounts of this machine, so it was not kept"
            )
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            handle = -1
            out.write(text)
        os.replace(temporary, path)
    except BaseException:
        if handle != -1:
            with contextlib.suppress(OSError):
                os.close(handle)
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise


# ------------------------------------------------- what a person typed --


def named(spec: dict[str, Any]) -> dict[str, list[str]]:
    """The headers and variables the entry says are kept apart, by part."""
    kept = spec.get("kept")
    if not isinstance(kept, dict):
        return {}
    found: dict[str, list[str]] = {}
    for part in PARTS:
        names = kept.get(part)
        wanted = [n for n in names if isinstance(n, str) and n] if isinstance(names, list) else []
        if wanted:
            found[part] = wanted
    return found


def apart(spec: dict[str, Any]) -> tuple[dict[str, Any], dict[str, dict[str, str]]]:
    """``(entry, values)``: the entry as it is written, and what was typed for it.

    Every header and variable of ``spec`` was typed at a question that does
    not show it. The entry names them under ``kept`` and holds no value.
    """
    values = {
        part: {str(k): str(v) for k, v in spec[part].items()}
        for part in PARTS
        if isinstance(spec.get(part), dict) and spec[part]
    }
    entry = {key: value for key, value in spec.items() if key not in PARTS}
    if values:
        entry["kept"] = {part: sorted(typed) for part, typed in values.items()}
    return entry, values


def kept_file(name: str, spec: dict[str, Any]) -> Path:
    """Where what was typed for the server ``name`` is kept.

    The address or the command line is part of the name: an entry that
    leads elsewhere has another file, and so starts with nothing.
    ``ValueError`` for a name no file is named after.
    """
    digest = hashlib.sha256(leads_to(spec).encode("utf-8")).hexdigest()[:16]
    return tokens_dir() / f"{checked(name)}-{digest}.kept.json"


def keep(name: str, entry: dict[str, Any], values: dict[str, dict[str, str]]) -> Path | None:
    """Keep what was typed for the server ``name``. Returns the file, ``None`` with nothing typed.

    ``ValueError`` when it cannot be kept closed: nothing is kept then.
    """
    if not values:
        return None
    path = kept_file(name, entry)
    try:
        private(path, json.dumps(values, indent=2) + "\n")
    except OSError as exc:
        raise ValueError(
            f"What was typed for {name} could not be kept: {exc.strerror or exc}."
        ) from exc
    return path


def _kept(name: str, spec: dict[str, Any]) -> dict[str, dict[str, str]]:
    try:
        data = json.loads(kept_file(name, spec).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        part: {str(k): str(v) for k, v in data[part].items()}
        for part in PARTS
        if isinstance(data.get(part), dict)
    }


def filled(name: str, spec: dict[str, Any]) -> dict[str, Any]:
    """The entry with what is kept for it put in: what the server's client is built from.

    A value the entry itself holds, written by hand, is used as it is.
    ``ValueError`` when the entry names a value that is not kept on this
    machine.
    """
    wanted = named(spec)
    if not wanted:
        return spec
    checked(name)
    kept = _kept(name, spec)
    full = dict(spec)
    for part, names in wanted.items():
        written = spec.get(part)
        own = {str(k): str(v) for k, v in written.items()} if isinstance(written, dict) else {}
        have = kept.get(part, {})
        gone = [n for n in names if n not in have and n not in own]
        if gone:
            raise ValueError(
                f"the value of {gone[0]} is not kept on this machine: "
                f"add the server again with /mcp add {name}"
            )
        full[part] = {**{n: have[n] for n in names if n in have}, **own}
    return full


def has(name: str, spec: dict[str, Any]) -> bool:
    """Whether the entry names something kept apart, and all of it is there."""
    if not named(spec):
        return False
    try:
        filled(name, spec)
    except ValueError:
        return False
    return True


def forget(name: str, spec: dict[str, Any]) -> bool:
    """Forget what was typed for the server ``name`` as ``spec`` reaches it. Whether any was.

    That file and no other: a server of the same name in another project,
    at another address, keeps what was typed for it.
    """
    try:
        kept_file(name, spec).unlink()
    except (OSError, ValueError):
        return False
    return True


# ------------------------------------------- what a tool's output may show --

#: What stands in a tool's output where a sign-in to a server was.
WITHHELD = "[withheld: a sign-in to an MCP server]"
#: Shorter than this, a value is left in place: replacing it would mangle ordinary text.
_SECRET_MIN = 12
#: What a sign-in file holds that signs somebody in.
_SIGNS_IN = frozenset(
    {"access_token", "refresh_token", "id_token", "client_secret", "registration_access_token"}
)
_known: tuple[tuple[tuple[str, int, int], ...], list[str]] | None = None


def _stamps() -> tuple[tuple[str, int, int], ...]:
    """Each file of the folder with when it changed: what the list of secrets is good for."""
    found = []
    try:
        with os.scandir(tokens_dir()) as entries:
            for entry in entries:
                if not entry.name.endswith(".json"):
                    continue
                with contextlib.suppress(OSError):
                    seen = entry.stat()
                    found.append((entry.name, seen.st_mtime_ns, seen.st_size))
    except OSError:
        return ()
    return tuple(sorted(found))


def _signing(value: Any, typed: bool) -> Iterator[str]:
    """The strings of a file that sign somebody in. In a file of typed values, every one."""
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(item, str):
                if typed or key in _SIGNS_IN:
                    yield item
                    # ``Bearer abc``: the token is a secret without its scheme too.
                    yield item.partition(" ")[2]
            else:
                yield from _signing(item, typed)
    elif isinstance(value, list):
        for item in value:
            yield from _signing(item, typed)


def sign_ins() -> list[str]:
    """Every sign-in to a server kept on this machine, longest first."""
    global _known
    stamps = _stamps()
    if _known is not None and _known[0] == stamps:
        return _known[1]
    found: set[str] = set()
    for name, _, _ in stamps:
        try:
            data = json.loads((tokens_dir() / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        typed = name.endswith(".kept.json")
        found.update(text for text in _signing(data, typed) if len(text) >= _SECRET_MIN)
    known = sorted(found, key=len, reverse=True)
    _known = (stamps, known)
    return known


def scrub(value: Any) -> Any:
    """``value`` with every sign-in to a server taken out of its text.

    What a tool returns is read by the model and kept in the transcript. A
    sign-in has no business in either, however it got into the output.
    """
    known = sign_ins()
    if not known:
        return value
    return _scrubbed(value, known)


def _scrubbed(value: Any, known: list[str]) -> Any:
    if isinstance(value, str):
        for secret in known:
            if secret in value:
                value = value.replace(secret, WITHHELD)
        return value
    if isinstance(value, dict):
        return {key: _scrubbed(item, known) for key, item in value.items()}
    if isinstance(value, list):
        return [_scrubbed(item, known) for item in value]
    if isinstance(value, tuple):
        return tuple(_scrubbed(item, known) for item in value)
    return value
