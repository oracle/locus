# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""MCP servers as a person keeps them: listed, added, removed and signed in to.

A server is an entry under ``mcpServers`` in a settings file: a program this
machine starts, or an address a server answers at. ``/mcp`` reads and writes
those entries through this module, so that nobody has to edit a file by hand
to connect one.

A server at an address may ask for a sign-in in the browser (OAuth). Its
entry then carries ``"oauth": true``, and what the sign-in returns is kept in
the Locus Code home folder, one file a server, readable by its owner only. A
session never opens a browser by itself: it uses what was stored, renews it
without a person, and says when a sign-in is needed.

What a person types for a server at a question that does not show it (a
token, a header's value, a variable's value) is never written into a settings
file: ``mcpfiles`` keeps it beside the sign-ins, and the entry names it.
"""

from __future__ import annotations

import contextlib
import hashlib
import http.client
import json
import os
import re
import shlex
import urllib.error
import urllib.request
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from locus_code import __version__
from locus_code.engine import mcpfiles
from locus_code.engine import settings as settings_mod
from locus_code.engine.mcpfiles import NAME as NAME
from locus_code.engine.mcpfiles import TOKENS as TOKENS
from locus_code.engine.mcpfiles import tokens_dir as tokens_dir

#: An environment variable's name, as a program is given it.
VARIABLE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

#: The settings file a server is kept in.
USER = "user"
PROJECT = "project"
LOCAL = "local"
MANAGED = "managed"

#: How long a sign-in in the browser is waited for.
SIGN_IN_SECONDS = 300.0
#: How long an address is given to answer a first request.
PROBE_SECONDS = 15

#: What an address answered a first request with.
OPEN = "open"
SIGN_IN = "sign-in"
REFUSED = "refused"
UNREACHABLE = "unreachable"


@dataclass(frozen=True)
class Server:
    """One server the settings name, and the file its entry is in."""

    name: str
    spec: dict[str, Any]
    place: str
    file: Path
    #: A project's server in a folder that is not trusted: it is not connected.
    held: bool = False

    @property
    def program(self) -> bool:
        return bool(self.spec.get("command"))

    @property
    def url(self) -> str:
        return "" if self.program else str(self.spec.get("url") or "")

    @property
    def browser(self) -> bool:
        return wants_browser(self.spec)

    def reached(self) -> str:
        """How it is reached, in one line. No value of a header or a variable."""
        if self.program:
            words = [str(self.spec["command"]), *[str(a) for a in self.spec.get("args") or []]]
            return shlex.join(words)
        return self.url or "neither a command nor an address"


def valid_name(name: str) -> str | None:
    """Why ``name`` cannot name a server, or ``None`` when it can."""
    if NAME.fullmatch(name):
        return None
    return (
        "A server's name starts with a letter and has only letters, digits, - and _ "
        "(32 at most): its tools are named mcp__<name>__<tool>."
    )


def files(cwd: Path) -> list[tuple[str, Path]]:
    """The settings files that can name a server, lowest precedence first."""
    user, project, local = settings_mod.settings_files(cwd)
    return [
        (USER, user),
        (PROJECT, project),
        (LOCAL, local),
        (MANAGED, settings_mod.managed_file()),
    ]


def file_of(place: str, cwd: Path) -> Path:
    return dict(files(cwd))[place]


def _entries(path: Path) -> dict[str, dict[str, Any]]:
    """The servers one settings file names. A file that cannot be read names none."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    if not isinstance(servers, dict):
        return {}
    return {str(name): spec for name, spec in servers.items() if isinstance(spec, dict)}


def listed(cwd: Path, *, trusted: bool) -> list[Server]:
    """Every server the settings name, each from the file whose entry is the one in force."""
    found: dict[str, Server] = {}
    for place, path in files(cwd):
        held = place in (PROJECT, LOCAL) and not trusted
        for name, spec in _entries(path).items():
            if held and name in found:
                continue  # the entry in force is the one that is not held back
            found[name] = Server(name, spec, place, path, held)
    return sorted(found.values(), key=lambda server: server.name.lower())


def get(cwd: Path, name: str, *, trusted: bool) -> Server | None:
    return next((s for s in listed(cwd, trusted=trusted) if s.name == name), None)


def _document(path: Path) -> dict[str, Any]:
    """A settings file as it is, to be written back whole. Raises when it cannot be kept."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"{path} cannot be read: {getattr(exc, 'strerror', None) or exc}") from exc
    if not text.strip():
        return {}
    try:
        data = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise ValueError(
            f"{path} is not valid JSON. Correct it first: nothing was changed."
        ) from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path} does not hold a JSON object. Nothing was changed.")
    return data


def add(cwd: Path, place: str, name: str, spec: dict[str, Any]) -> Path:
    """Write the entry ``spec`` of the server ``name`` into the settings file of ``place``.

    Returns the file that was written: the one a link leads to, for the
    person's own file. ``ValueError`` when the entry cannot be written, and
    for a project's file that is a link.
    """
    problem = valid_name(name)
    if problem:
        raise ValueError(problem)
    if place == MANAGED:
        raise ValueError("The administrator's settings are not written from here.")
    path = file_of(place, cwd)
    data = _document(path)
    servers = data.get("mcpServers")
    if not isinstance(servers, dict):
        servers = {}
    servers[name] = spec
    data["mcpServers"] = servers
    return mcpfiles.write_settings(path, data, own=place == USER)


def store(cwd: Path, place: str, name: str, spec: dict[str, Any]) -> Path:
    """Add the server ``name`` as a person gave it. Returns the settings file written.

    ``spec`` holds what was typed for it. None of that goes into the settings
    file: the entry names it, and it is kept beside the sign-ins.
    """
    problem = valid_name(name)
    if problem:
        raise ValueError(problem)
    entry, values = mcpfiles.apart(spec)
    if place != MANAGED:
        # Before anything is kept: a file that cannot take the entry.
        path = file_of(place, cwd)
        _document(path)
        mcpfiles.target(path, own=place == USER)
    kept = mcpfiles.keep(name, entry, values)
    try:
        return add(cwd, place, name, entry)
    except ValueError:
        if kept is not None:
            with contextlib.suppress(OSError):
                kept.unlink()
        raise


def replaced(name: str, earlier: dict[str, Any], entry: dict[str, Any]) -> None:
    """Forget what the ``earlier`` entry of the server ``name`` had and ``entry`` does not use."""
    same = mcpfiles.leads_to(earlier) == mcpfiles.leads_to(entry)
    if not (same and mcpfiles.named(entry)):
        mcpfiles.forget(name, earlier)
    if not (same and wants_browser(entry)):
        sign_out(name, earlier)


def remove(server: Server, *, forget: bool = True) -> None:
    """Take ``server`` out of the file its entry is in, and forget what is kept for it.

    ``forget=False`` keeps its sign-in and what was typed for it: the entry
    is being moved to another file.
    """
    if server.place == MANAGED:
        raise ValueError(
            f"{server.name} is set by the administrator of this machine, in {server.file}."
        )
    data = _document(server.file)
    servers = data.get("mcpServers")
    if isinstance(servers, dict) and server.name in servers:
        del servers[server.name]
        if not servers:
            del data["mcpServers"]
        mcpfiles.write_settings(server.file, data, own=server.place == USER)
    if forget:
        sign_out(server.name, server.spec)
        mcpfiles.forget(server.name, server.spec)


# ------------------------------------------------------- what a person typed --


def command_words(line: str) -> list[str]:
    """A command line as its words, read the way a shell would read it."""
    try:
        words = shlex.split(line, posix=os.name != "nt")
    except ValueError as exc:
        raise ValueError(f"That command line cannot be read: {exc}.") from exc
    if os.name == "nt":
        # There a backslash is part of a path, so the words are split without
        # escapes, and the quotes around a word are still on it.
        words = [
            word[1:-1] if len(word) >= 2 and word[0] == word[-1] and word[0] in "\"'" else word
            for word in words
        ]
    return words


def normal_url(text: str) -> tuple[str, str]:
    """``(url, problem)``: the address as it is stored, or why it cannot be used."""
    url = text.strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return "", "Write the address in full, for example https://mcp.example.com/mcp."
    if parsed.username or parsed.password:
        return "", "Leave the token out of the address: it is asked for next."
    return url, ""


def is_local(url: str) -> bool:
    host = urlparse(url).hostname or ""
    return host in ("localhost", "127.0.0.1", "::1") or host.endswith(".localhost")


def program_spec(words: list[str], env: dict[str, str] | None = None) -> dict[str, Any]:
    spec: dict[str, Any] = {"command": words[0]}
    if words[1:]:
        spec["args"] = words[1:]
    if env:
        spec["env"] = dict(env)
    return spec


def address_spec(
    url: str, headers: dict[str, str] | None = None, *, browser: bool = False
) -> dict[str, Any]:
    spec: dict[str, Any] = {"url": url}
    if headers:
        spec["headers"] = dict(headers)
    if browser:
        spec["oauth"] = True
    return spec


def holds_secret(spec: dict[str, Any]) -> bool:
    """Whether the server has a token, a header's value or a variable's value of its own.

    Such a server is one person's, so it is not offered the file a team shares.
    """
    return bool(spec.get("headers")) or bool(spec.get("env")) or bool(mcpfiles.named(spec))


# ------------------------------------------------------- a first look at an address --


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """The request goes to the address the person gave, and to no other."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def _answered(url: str, headers: dict[str, str] | None, *, greeting: bool) -> int:
    """The status ``url`` answers with: to a first MCP request, or to a request with no body."""
    body = None
    sent = {
        "Accept": "application/json, text/event-stream",
        "User-Agent": f"locus-code/{__version__}",
    }
    if greeting:
        body = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "locus-code", "version": __version__},
                },
            }
        ).encode("utf-8")
        sent["Content-Type"] = "application/json"
    request = urllib.request.Request(
        url, data=body, method="POST" if greeting else "GET", headers={**sent, **(headers or {})}
    )
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=PROBE_SECONDS) as got:
            return int(got.status)
    except urllib.error.HTTPError as exc:
        return int(exc.code)


def _cut_off(exc: BaseException) -> bool:
    """Whether the connection was made and then lost before the answer was read.

    A server that closes without reading the request can do so while the
    request is still being sent: the loss then shows as a broken pipe.
    """
    reason = getattr(exc, "reason", None)
    lost = (
        ConnectionResetError,
        ConnectionAbortedError,
        BrokenPipeError,
        http.client.RemoteDisconnected,
    )
    return isinstance(exc, lost) or isinstance(reason, lost)


def probe(url: str, headers: dict[str, str] | None = None) -> tuple[str, str]:
    """What ``url`` answers a first request with. Blocking; never raises.

    ``(OPEN, "")`` when it answers without a sign-in, ``(SIGN_IN, "")`` when it
    asks for one, ``(REFUSED, why)`` when what was sent is not accepted, and
    ``(UNREACHABLE, why)`` otherwise.

    A server may answer "sign in first" and close without reading what it was
    sent. On Windows that answer can be lost on the way. The address is then
    asked once more with nothing for the server to leave unread.
    """
    host = urlparse(url).netloc or url
    greeted = True
    try:
        try:
            status = _answered(url, headers, greeting=True)
        except (OSError, http.client.HTTPException) as exc:
            if not _cut_off(exc):
                raise
            greeted = False
            status = _answered(url, headers, greeting=False)
    except (OSError, ValueError, http.client.HTTPException) as exc:
        reason = getattr(exc, "reason", None) or exc
        return (
            UNREACHABLE,
            f"{host} could not be reached ({str(reason).strip() or type(exc).__name__})",
        )
    if status == 401:
        return (REFUSED, f"{host} did not accept what was sent") if headers else (SIGN_IN, "")
    if status == 403:
        return REFUSED, f"{host} refused the request"
    if 300 <= status < 400:
        return UNREACHABLE, f"{host} sends the request on to another address"
    # Without the greeting a server may say the method is not for it (405):
    # it is there and asked for no sign-in, and the connection is tried next.
    if 200 <= status < 300 or (not greeted and status in (400, 405, 406)):
        return OPEN, ""
    return UNREACHABLE, f"{host} answered {status}: it may not be the address of an MCP server"


# ------------------------------------------------------------ signing in --


def wants_browser(spec: dict[str, Any]) -> bool:
    """Whether the entry says the server is signed in to through the browser."""
    return bool(spec.get("url")) and not spec.get("command") and bool(spec.get("oauth"))


def token_file(name: str, url: str) -> Path:
    """Where the sign-in to the server ``name`` at ``url`` is kept.

    The address is part of the name: a sign-in is for the server that gave
    it, and an entry whose address was changed starts without one.
    ``ValueError`` for a name no file is named after.
    """
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]
    return tokens_dir() / f"{mcpfiles.checked(name)}-{digest}.json"


def needs_rename(name: str, spec: dict[str, Any]) -> str:
    """Why the entry cannot hold what it asks for, or ``""`` when it can.

    An entry written by hand can have any name. One that asks for a sign-in
    in the browser, or names a value kept apart, needs a file of its own.
    """
    if NAME.fullmatch(name) or not (wants_browser(spec) or mcpfiles.named(spec)):
        return ""
    return mcpfiles.RENAME


def signed_in(name: str, spec: dict[str, Any]) -> bool:
    """Whether a sign-in to the server is stored."""
    try:
        data = json.loads(token_file(name, str(spec.get("url") or "")).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and isinstance(data.get("tokens"), dict)


def sign_out(name: str, spec: dict[str, Any]) -> bool:
    """Forget the stored sign-in of the server ``name`` at its address. Whether there was one.

    That file and no other: a server of the same name in another project,
    at another address, stays signed in.
    """
    try:
        token_file(name, str(spec.get("url") or "")).unlink()
    except (OSError, ValueError):
        return False
    return True


def holds_sign_in(target: Path) -> bool:
    """Whether ``target`` is in the folder the sign-ins to servers are kept in."""
    try:
        folder = tokens_dir().resolve()
        resolved = target.resolve()
    except OSError:
        return False
    return resolved == folder or folder in resolved.parents


def needs_sign_in(name: str) -> str:
    """The line a session reports for a server that waits for a sign-in."""
    return f"mcpServers.{name}: needs a sign-in in the browser: /mcp login {name}"


class SignInNeeded(Exception):
    """A server asked for a sign-in where no browser may be opened."""


def _store(path: Path) -> Any:
    from locus.integrations.mcp_auth import FileTokenStore

    class Kept(FileTokenStore):
        """The SDK's token file, closed to other accounts before the sign-in is in it.

        On Windows as well. A file that cannot be closed is not written:
        ``OSError``, and the sign-in stops there.
        """

        def _write(self, data: dict[str, Any]) -> None:
            mcpfiles.private(self.path, json.dumps(data))

    return Kept(path)


def sign_in(
    name: str,
    spec: dict[str, Any],
    *,
    show: Callable[[str], Awaitable[None]] | None = None,
    asked: list[str] | None = None,
) -> Any:
    """How the server ``name`` is signed in to: the SDK's ``MCPOAuth`` for its entry.

    With ``show`` a person is there: it is handed the address to sign in at,
    and the server's answer is waited for on this machine. Without it no
    browser is opened: a server that asks for a sign-in is named in ``asked``
    and the connection stops.
    """
    from locus.integrations.mcp_auth import MCPOAuth

    async def refuse(url: str) -> None:
        if asked is not None:
            asked.append(name)
        raise SignInNeeded(name)

    wanted = spec.get("oauth")
    scopes = wanted.get("scopes") if isinstance(wanted, dict) else None
    return MCPOAuth(
        client_name="Locus Code",
        scopes=scopes if isinstance(scopes, str) and scopes.strip() else None,
        store=_store(token_file(name, str(spec.get("url") or ""))),
        timeout=SIGN_IN_SECONDS,
        redirect_handler=show or refuse,
    )


# --------------------------------------------------------------- clients --


def client_for(
    name: str, spec: dict[str, Any], *, oauth: Any = None, wait: float | None = None
) -> Any:
    """The SDK's client for the server ``name``, not yet connected.

    What is kept apart for the entry is put in here, and nowhere before.
    ``ImportError`` when the MCP client is not installed, ``ValueError`` when
    the entry has neither a command nor an address, or names a value that is
    not kept on this machine.
    """
    from locus.integrations import MCPClient

    spec = mcpfiles.filled(name, spec)
    prefix = f"mcp__{name}__"
    more: dict[str, Any] = {} if wait is None else {"connect_timeout": wait}
    if spec.get("command"):
        command = [str(spec["command"]), *[str(a) for a in spec.get("args") or []]]
        return MCPClient(
            server_command=command,
            env={str(k): str(v) for k, v in (spec.get("env") or {}).items()} or None,
            name=name,
            prefix=prefix,
            **more,
        )
    if spec.get("url"):
        if oauth is not None:
            more["oauth"] = oauth
        return MCPClient(
            base_url=str(spec["url"]),
            headers={str(k): str(v) for k, v in (spec.get("headers") or {}).items()},
            name=name,
            prefix=prefix,
            # The address is the person's own setting, never the model's
            # choice: a server on this machine or on the office network is
            # the usual case.
            allow_private_url=True,
            **more,
        )
    raise ValueError('needs a "command" or a "url"')


async def tools_of(name: str, spec: dict[str, Any], *, oauth: Any = None) -> list[str]:
    """Connect the server once and return the names of its tools. Raises when it cannot."""
    wait = SIGN_IN_SECONDS + 30 if oauth is not None else None
    client = client_for(name, spec, oauth=oauth, wait=wait)
    try:
        await client.connect()
        return [str(tool.get("name", "")) for tool in await client.list_tools()]
    finally:
        with contextlib.suppress(Exception):
            await client.close()
