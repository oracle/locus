# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``/mcp``: the MCP servers of a session, listed, added, signed in to and removed.

The command with nothing after it lists the servers and, in the interface,
lets one be chosen and acted on. Adding a server is in ``mcpadd``; what the
steps here and there share is in ``mcpstate``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from locus_code.engine import mcpfiles, mcpservers
from locus_code.engine.login import Option
from locus_code.engine.mcpservers import MANAGED, Server
from locus_code.engine.session.common import _HostPrompter, _many, _short
from locus_code.engine.session.mcpadd import _add
from locus_code.engine.session.mcpstate import (
    _KEPT,
    Stopped,
    _asks,
    _connected,
    _line,
    _reconnect,
    _servers,
    _state,
    _tools_of,
    _why,
)
from locus_code.engine.views import TurnResult

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session

USAGE = (
    "/mcp lists the servers. /mcp add [name] adds one, /mcp login <name> signs in to one "
    "in the browser, /mcp logout <name> forgets its sign-in or token, /mcp tools <name> lists "
    "its tools, /mcp reconnect connects them all again, /mcp remove <name> removes one."
)

_ADD = "\x00add"


async def _overview(self: Session, *, choose: bool) -> None:
    servers = _servers(self)
    lines = [_line(self, server) for server in servers]
    if not (choose and _asks(self)):
        await self.host.notice(
            "info",
            "MCP servers",
            "\n".join(lines) if lines else "None is set. /mcp add adds one.",
        )
        return
    ask = _HostPrompter(self._raw_host)
    picked = await ask.choose(
        "Which server?" if servers else "No MCP server is set yet.",
        [
            *[Option(s.name, f"{_state(self, s)} · {s.reached()}") for s in servers],
            Option("Add a server", "A program on this machine, or a server at an address", _ADD),
        ],
        header="MCP servers",
    )
    if picked is None:
        return
    if picked == _ADD:
        await _add(self, "")
        return
    server = next((s for s in servers if s.name == picked.strip()), None)
    if server is None:
        await self.host.notice("info", f"There is no server called {picked.strip()}", USAGE)
        return
    await _act(self, ask, server)


async def _act(self: Session, ask: _HostPrompter, server: Server) -> None:
    """What to do with one server, chosen from what can be done with it."""
    options = []
    if _tools_of(self, server.name):
        options.append(Option("Show its tools", "", "tools"))
    if server.url and not server.held:
        options.append(Option("Sign in", "In the browser, as the server asks", "login"))
    if server.browser and mcpservers.signed_in(server.name, server.spec):
        options.append(Option("Sign out", "Forget the stored sign-in", "logout"))
    elif server.url and mcpfiles.has(server.name, server.spec):
        options.append(Option("Sign out", "Forget the token that is kept for it", "logout"))
    options.append(Option("Reconnect", "Connect the servers again", "reconnect"))
    if server.place != MANAGED:
        options.append(Option("Remove", f"Take it out of {_KEPT[server.place]}", "remove"))
    picked = await ask.choose(f"{server.name}: {_state(self, server)}", options, header=server.name)
    if picked == "tools":
        await _tools(self, server.name)
    elif picked == "login":
        await _login(self, server.name)
    elif picked == "logout":
        await _logout(self, server.name)
    elif picked == "reconnect":
        await _reconnect_told(self)
    elif picked == "remove":
        await _remove(self, server.name)


async def _tools(self: Session, name: str) -> None:
    if not name:
        await self.host.notice("info", "Say which", "/mcp tools <name>")
        return
    tools = _tools_of(self, name)
    await self.host.notice(
        "info",
        f"{name}: {_many(len(tools), 'tool')}",
        "\n".join(tools) if tools else "None is connected under that name. /mcp lists the servers.",
    )


async def _reconnect_told(self: Session) -> None:
    await _reconnect(self)
    lines = [_line(self, server) for server in _servers(self)]
    await self.host.notice(
        "info", "MCP servers", "\n".join(lines) if lines else "None is set. /mcp add adds one."
    )


async def _named(self: Session, name: str, verb: str, *, only_addresses: bool) -> Server | None:
    """The server a command names, or the one chosen when it names none."""
    servers = [s for s in _servers(self) if s.url or not only_addresses]
    if not name and _asks(self) and servers:
        picked = await _HostPrompter(self._raw_host).choose(
            "Which server?",
            [Option(s.name, f"{_state(self, s)} · {s.reached()}") for s in servers],
            header="MCP servers",
        )
        if picked is None:
            return None
        name = picked.strip()
    if not name:
        known = ", ".join(s.name for s in servers) or "none"
        await self.host.notice("info", "Say which", f"/mcp {verb} <name>: {known}")
        return None
    server = mcpservers.get(self.cwd, name, trusted=self.settings.trusted)
    if server is None:
        known = ", ".join(s.name for s in _servers(self)) or "none"
        await self.host.notice("info", f"There is no server called {name}", f"Set: {known}.")
    return server


async def _login(self: Session, name: str) -> None:
    """``/mcp login``: sign in to a server in the browser, and keep what it returns."""
    server = await _named(self, name, "login", only_addresses=True)
    if server is None:
        return
    if not server.url:
        await self.host.notice(
            "info",
            f"{server.name} is a program on this machine",
            "A sign-in in the browser is for a server at an address. A program takes "
            "what it needs from its environment: the env of its entry.",
        )
        return
    if server.held:
        await self.host.notice(
            "info", f"{server.name} is held back", "Trust this folder first, with /trust."
        )
        return
    if not mcpfiles.NAME.fullmatch(server.name):
        # No file is named after it, so there is nowhere to keep a sign-in.
        await self.host.notice(
            "info",
            f"{server.name} cannot be signed in to",
            f"Its entry is in {_short(server.file)}, and {mcpfiles.RENAME}.",
        )
        return
    if not _asks(self):
        # Nobody is there to finish it: no browser is opened from a script.
        await self.host.notice(
            "info",
            "Sign in from the interface",
            f"Run /mcp login {server.name} in a session in the terminal: the sign-in "
            "is finished in the browser.",
        )
        return
    if not server.browser and server.place == MANAGED:
        await self.host.notice(
            "info",
            f"{server.name} is set by the administrator",
            f"Its entry in {server.file} does not ask for a sign-in in the browser.",
        )
        return
    spec = {**server.spec, "oauth": server.spec.get("oauth") or True}
    try:
        tools = await _connected(self, server.name, spec)
    except Stopped:
        await _reconnect(self)  # the earlier sign-in is gone: the list says so
        await self.host.notice(
            "info",
            f"The sign-in to {server.name} was stopped",
            f"/mcp login {server.name} starts it again.",
        )
        return
    except Exception as exc:
        mcpservers.sign_out(server.name, spec)
        await _reconnect(self)
        await self.host.notice("warning", f"The sign-in to {server.name} did not finish", _why(exc))
        return
    if not server.browser:
        # From now on a session connects it with the sign-in that was stored.
        try:
            mcpservers.add(self.cwd, server.place, server.name, spec)
        except ValueError as exc:
            await self.host.notice("warning", f"{server.name} was not changed", str(exc))
            return
    await _reconnect(self)
    await self.host.notice(
        "info",
        f"Signed in to {server.name}: {_many(len(tools), 'tool')}",
        "The sign-in is kept on this machine and renewed without you. "
        f"/mcp logout {server.name} forgets it.",
    )


async def _logout(self: Session, name: str) -> None:
    server = await _named(self, name, "logout", only_addresses=True)
    if server is None:
        return
    if not server.url:
        await self.host.notice(
            "info",
            f"{server.name} is a program on this machine",
            f"There is no sign-in to forget. /mcp remove {server.name} takes it out, "
            "with what was typed for it.",
        )
        return
    signed = mcpservers.sign_out(server.name, server.spec)
    typed = mcpfiles.forget(server.name, server.spec)
    if not (signed or typed):
        await self.host.notice(
            "info", "Nothing to sign out of", f"No sign-in to {server.name} is stored."
        )
        return
    await _reconnect(self)
    if signed:
        await self.host.notice(
            "info",
            f"Signed out of {server.name}: its stored sign-in was removed",
            f"/mcp login {server.name} signs in again.",
        )
    else:
        await self.host.notice(
            "info",
            f"Signed out of {server.name}: the token kept for it was removed",
            f"/mcp add {server.name} {server.url} asks for it again.",
        )


async def _remove(self: Session, name: str) -> None:
    server = await _named(self, name, "remove", only_addresses=False)
    if server is None:
        return
    try:
        mcpservers.remove(server)
    except ValueError as exc:
        await self.host.notice("warning", f"{server.name} was not removed", str(exc))
        return
    await _reconnect(self)
    await self.host.notice(
        "info", f"Removed {server.name}", f"Its entry was taken out of {_short(server.file)}."
    )


async def _mcp_turn(self: Session, arguments: str) -> TurnResult:
    """``/mcp``: list the MCP servers, add one, sign in to one, remove one."""
    done = TurnResult(stop_reason="end_turn")
    verb, _, rest = arguments.strip().partition(" ")
    verb, rest = verb.lower(), rest.strip()
    if verb in ("", "list", "status"):
        await _overview(self, choose=not verb)
    elif verb == "add":
        await _add(self, rest)
    elif verb in ("remove", "rm"):
        await _remove(self, rest)
    elif verb == "login":
        await _login(self, rest)
    elif verb == "logout":
        await _logout(self, rest)
    elif verb == "tools":
        await _tools(self, rest)
    elif verb == "reconnect":
        await _reconnect_told(self)
    else:
        await self.host.notice("info", "/mcp", USAGE)
    return done
