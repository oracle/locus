# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``/mcp add``: one MCP server, asked for, tried and then stored.

Adding a server asks for what that server needs and for nothing else: a name,
then a command line or an address. An address is asked how it is reached
before anything else is asked of the person: one that answers is added as it
is, and one that asks for a sign-in is signed in to, in the browser or with a
token. The server is tried before it is stored, and its tools join the
session at once.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
from typing import TYPE_CHECKING, Any

from locus_code.engine import mcpfiles, mcpservers
from locus_code.engine.login import Option
from locus_code.engine.mcpservers import LOCAL, MANAGED, PROJECT, USER, Server
from locus_code.engine.session.common import _HostPrompter, _many, _short
from locus_code.engine.session.mcpstate import (
    Stopped,
    _asks,
    _connected,
    _left,
    _reconnect,
    _secret,
    _state,
    _why,
)

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session

_NONE = "\x00none"
_HEADER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*$")


def _is_address(text: str) -> bool:
    return text.strip().lower().startswith(("http://", "https://"))


async def _program(self: Session, ask: _HostPrompter, given: str) -> dict[str, Any] | None:
    """The entry of a server that is a program: its command line and what it needs."""
    while True:
        if not given.strip():
            typed = await ask.text(
                "The command that starts it, written as in a terminal. "
                "For example: python3 notes_server.py",
                header="Command",
            )
            if typed is None:
                return None
            given = typed
        try:
            words = mcpservers.command_words(given)
        except ValueError as exc:
            await ask.say(str(exc), problem=True)
            words = []
        if words:
            break
        given = ""
    while True:
        names = await ask.text(
            "Which environment variables does the program need? Type their names with "
            "spaces between. Each value is asked for next, and is not shown.",
            header="Environment",
            options=[Option("None", "It needs none", _NONE)],
        )
        if names is None:
            return None
        wanted = [] if names == _NONE else names.replace(",", " ").split()
        wrong = [name for name in wanted if not mcpservers.VARIABLE.match(name)]
        if not wrong:
            break
        await ask.say(
            f"{wrong[0]} is not the name of a variable. Type names only: the values come next.",
            problem=True,
        )
    env: dict[str, str] = {}
    for variable in wanted:
        value = await _secret(self, ask, f"The value of {variable}. It is not shown.", variable)
        if value is None:
            return None
        env[variable] = value
    return mcpservers.program_spec(words, env)


async def _signed(self: Session, ask: _HostPrompter, url: str) -> dict[str, Any] | None:
    """The entry of a server that asked for a sign-in, by the way the person signs in."""
    while True:
        how = await ask.choose(
            "The server asks for a sign-in. How do you sign in to it?",
            [
                Option(
                    "In the browser",
                    "It opens for the sign-in, and the server's answer comes back here",
                    "browser",
                ),
                Option(
                    "With a token", "One you were given, sent as Authorization: Bearer", "token"
                ),
                Option("With a header", "A header of another name, as the server says", "header"),
            ],
            header="Sign-in",
        )
        if how is None:
            return None
        if how in ("browser", "token", "header"):
            break
        await ask.say("Choose one of the three.", problem=True)
    if url.startswith("http://") and not mcpservers.is_local(url):
        # Whichever way: a token, and what a sign-in returns, are sent to it.
        go_on = await ask.choose(
            f"{url} is not HTTPS: what you send would travel unprotected. Use it anyway?",
            [Option("Cancel", "Store nothing", "no"), Option("Use it anyway", "", "yes")],
            header="Not HTTPS",
        )
        if go_on != "yes":
            return None
    if how == "browser":
        return mcpservers.address_spec(url, browser=True)
    head = "Authorization"
    if how == "header":
        typed = await ask.text("The header's name, for example X-API-Key", header="Header")
        if typed is None:
            return None
        head = typed.strip().rstrip(":")
        if not _HEADER.match(head):
            await ask.say(f"{head!r} cannot name a header.", problem=True)
            return None
    value = await _secret(
        self,
        ask,
        "Paste the token. It is not shown."
        if how == "token"
        else f"The value of {head}. It is not shown.",
        "Token" if how == "token" else head,
    )
    if value is None:
        return None
    if how == "token" and not value.lower().startswith("bearer "):
        value = f"Bearer {value}"
    return mcpservers.address_spec(url, {head: value})


async def _address(
    self: Session, ask: _HostPrompter, given: str
) -> tuple[dict[str, Any], bool] | None:
    """The entry of a server at an address, and whether it is still to be tried."""
    while True:
        if not given.strip():
            typed = await ask.text(
                "The server's address, for example https://mcp.example.com/mcp", header="URL"
            )
            if typed is None:
                return None
            given = typed
        url, problem = mcpservers.normal_url(given)
        if not problem:
            break
        await ask.say(problem, problem=True)
        given = ""
    answer, detail = await asyncio.to_thread(mcpservers.probe, url)
    if answer == mcpservers.OPEN:
        return mcpservers.address_spec(url), True
    if answer == mcpservers.SIGN_IN:
        spec = await _signed(self, ask, url)
        return None if spec is None else (spec, True)
    keep = await ask.choose(
        f"{detail}. Add it anyway?",
        [
            Option("Cancel", "Store nothing", "no"),
            Option("Add it anyway", "It is tried again when a session starts", "yes"),
        ],
        header="Not reached",
    )
    return (mcpservers.address_spec(url), False) if keep == "yes" else None


async def _tried(
    self: Session, ask: _HostPrompter, name: str, spec: dict[str, Any]
) -> list[str] | None:
    """The tools the server has, an empty list when it is added untried, ``None`` when left."""
    try:
        return await _connected(self, name, spec)
    except Stopped:
        return None
    except Exception as exc:
        keep = await ask.choose(
            f"{name} could not be connected: {_why(exc)}. Add it anyway?",
            [
                Option("Cancel", "Store nothing", "no"),
                Option("Add it anyway", "It is tried again when a session starts", "yes"),
            ],
            header="Not connected",
        )
        return [] if keep == "yes" else None


async def _place(self: Session, ask: _HostPrompter, spec: dict[str, Any]) -> str | None:
    options = [
        Option("For you, in every project", _short(mcpservers.file_of(USER, self.cwd)), USER),
        Option("For you, in this project", ".locus/settings.local.json", LOCAL),
    ]
    if not mcpservers.holds_secret(spec):
        # A server with a token of the person's own is theirs, not the team's.
        options.append(
            Option("For the project, shared with the team", ".locus/settings.json", PROJECT)
        )
    picked = await ask.choose("Where should it be kept?", options, header="Kept in")
    # Only a place that was offered: one typed in its stead is not taken.
    return picked if picked in [option.value for option in options] else None


def _moved(earlier: Server, place: str, name: str, entry: dict[str, Any]) -> list[str]:
    """Take the earlier entry of that name out of its file, and forget what only it had."""
    if earlier.place not in (place, MANAGED):
        try:
            mcpservers.remove(earlier, forget=False)
        except ValueError as exc:
            # The new entry is written: this one is left where it is, and said.
            return [f"The earlier entry is still in {_short(earlier.file)}: {exc}"]
    mcpservers.replaced(name, earlier.spec, entry)
    return []


def _beside(earlier: Server, place: str, entry: dict[str, Any]) -> list[str]:
    """What is said when the settings a team shares name the server as well."""
    said = [
        "The settings the team shares name a server of that name as well, and were "
        "left as they are."
    ]
    if place != USER:
        return said  # the person's entry for this project is the one in force
    same = mcpfiles.leads_to(earlier.spec) == mcpfiles.leads_to(entry)
    if same and mcpfiles.named(earlier.spec) == mcpfiles.named(entry):
        uses = ", and it uses what you typed." if mcpfiles.named(entry) else "."
        said.append("Their entry is the one in force in this project" + uses)
    else:
        said.append(
            "Their entry is the one in force in this project: keep yours for this "
            "project to use it here."
        )
    return said


async def _stored(
    self: Session, name: str, spec: dict[str, Any], place: str, tools: list[str] | None
) -> None:
    """Write the entry, connect the servers again and say what happened.

    What was typed for the server is not in the entry: it is kept apart.
    """
    earlier = mcpservers.get(self.cwd, name, trusted=self.settings.trusted)
    try:
        path = mcpservers.store(self.cwd, place, name, spec)
    except ValueError as exc:
        await self.host.notice("warning", f"{name} was not added", str(exc))
        return
    entry = mcpfiles.apart(spec)[0]
    said = [f"Kept in {_short(path)}."]
    if mcpfiles.named(entry):
        said.append("What you typed for it is kept apart, in the Locus Code home folder.")
    if earlier is not None and earlier.place == PROJECT and place != PROJECT:
        # The file a team shares is changed only when the server is kept in it.
        said.extend(_beside(earlier, place, entry))
    elif earlier is not None:
        said.extend(_moved(earlier, place, name, entry))
    await _reconnect(self)
    held = place in (PROJECT, LOCAL) and not self.settings.trusted
    if held:
        said.append("This folder is not trusted, so the server is held back until /trust.")
    elif tools:
        said.append(f"Its tools are named mcp__{name}__<tool> and ask before they run.")
    else:
        current = mcpservers.get(self.cwd, name, trusted=self.settings.trusted)
        if current is not None:
            said.append(f"Now: {_state(self, current)}.")
    title = f"Added {name}" + (f": {_many(len(tools), 'tool')}" if tools else "")
    await self.host.notice("info", title, " ".join(said))


async def _add(self: Session, rest: str) -> None:
    name, _, given = rest.strip().partition(" ")
    given = given.strip()
    if not _asks(self):
        await _add_told(self, name, given)
        return
    ask = _HostPrompter(self._raw_host)
    while True:
        if not name:
            typed = await ask.text(
                "A short name for the server. Its tools are named mcp__<name>__<tool>.",
                header="Name",
            )
            if typed is None:
                await _left(self)
                return
            name = typed.strip()
        problem = mcpservers.valid_name(name)
        if not problem:
            break
        await ask.say(problem, problem=True)
        name = ""
    earlier = mcpservers.get(self.cwd, name, trusted=self.settings.trusted)
    if earlier is not None:
        if earlier.place == MANAGED:
            await self.host.notice(
                "info",
                f"{name} is set by the administrator",
                f"Its entry is in {earlier.file}. Choose another name.",
            )
            return
        again = await ask.choose(
            f"There is already a server called {name}: {earlier.reached()}. Replace it?",
            [Option("Cancel", "Keep it as it is", "no"), Option("Replace it", "", "yes")],
            header="Replace",
        )
        if again != "yes":
            await _left(self)
            return
    if not given:
        kind = await ask.choose(
            "How is the server reached?",
            [
                Option(
                    "A program on this machine",
                    "Locus Code starts it and talks to it directly",
                    "program",
                ),
                Option("An address", "A server that answers over HTTP, here or elsewhere", "url"),
            ],
            header="Server",
        )
        if kind is None:
            await _left(self)
            return
        if kind not in ("program", "url"):
            given = kind  # typed in place of a choice: an address or a command line
    else:
        kind = ""
    if kind == "url" or (given and _is_address(given)):
        found = await _address(self, ask, given)
        if found is None:
            await _left(self)
            return
        spec, to_try = found
    else:
        made = await _program(self, ask, given)
        if made is None:
            await _left(self)
            return
        spec, to_try = made, True
    tools: list[str] | None = []
    if to_try:
        tools = await _tried(self, ask, name, spec)
        if tools is None:
            if mcpservers.wants_browser(spec):
                mcpservers.sign_out(name, spec)
            await _left(self)
            return
    place = await _place(self, ask, spec)
    if place is None:
        if mcpservers.wants_browser(spec):
            mcpservers.sign_out(name, spec)
        await _left(self)
        return
    await _stored(self, name, spec, place, tools)


async def _add_told(self: Session, name: str, given: str) -> None:
    """Add a server from one line, where nothing can be asked: kept in the person's settings."""
    if not name or not given:
        await self.host.notice(
            "info",
            "Say what to add",
            "/mcp add <name> <address>, or /mcp add <name> <command and its arguments>. "
            "In the interface, /mcp add asks for each of them.",
        )
        return
    problem = mcpservers.valid_name(name)
    if problem:
        await self.host.notice("warning", f"{name} was not added", problem)
        return
    earlier = mcpservers.get(self.cwd, name, trusted=self.settings.trusted)
    if earlier is not None and earlier.place == MANAGED:
        await self.host.notice(
            "warning",
            f"{name} was not added",
            f"It is set by the administrator, in {earlier.file}.",
        )
        return
    tools: list[str] | None = None
    if _is_address(given):
        url, problem = mcpservers.normal_url(given)
        if problem:
            await self.host.notice("warning", f"{name} was not added", problem)
            return
        answer, _ = await asyncio.to_thread(mcpservers.probe, url)
        # No browser is opened where nobody is asked: the sign-in waits for /mcp login.
        spec = mcpservers.address_spec(url, browser=answer == mcpservers.SIGN_IN)
    else:
        try:
            words = mcpservers.command_words(given)
        except ValueError as exc:
            await self.host.notice("warning", f"{name} was not added", str(exc))
            return
        spec = mcpservers.program_spec(words)
    if not mcpservers.wants_browser(spec):
        with contextlib.suppress(Exception):
            tools = await mcpservers.tools_of(name, spec)
    await _stored(self, name, spec, USER, tools)
