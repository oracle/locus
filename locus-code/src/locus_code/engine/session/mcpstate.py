# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What a session knows of its MCP servers, and the steps ``/mcp`` shares.

Where each server stands, the servers read again and connected after a change,
and one connection made for a person who is there: with a sign-in in the
browser when the server's entry asks for one.
"""

from __future__ import annotations

import asyncio
import contextlib
import webbrowser
from typing import TYPE_CHECKING, Any

from locus_code.engine import mcpservers
from locus_code.engine.mcpservers import LOCAL, MANAGED, PROJECT, USER, Server
from locus_code.engine.session.common import _error_text, _HostPrompter, _many, _short
from locus_code.engine.settings import load_settings

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session

_KEPT = {
    USER: "your settings",
    PROJECT: "the project's settings",
    LOCAL: "your settings for this project",
    MANAGED: "the administrator's settings",
}


def _tools_of(self: Session, name: str) -> list[str]:
    prefix = f"mcp__{name}__"
    return sorted(tool.name for tool in self._mcp_tools if tool.name.startswith(prefix))


def _state(self: Session, server: Server) -> str:
    """Where the server stands in this session, in a few words."""
    if server.held:
        return "held back until this folder is trusted: /trust"
    reported = next((p for p in self.problems if p.startswith(f"mcpServers.{server.name}:")), "")
    if reported:
        return reported.partition(": ")[2]
    if any(getattr(client, "name", None) == server.name for client in self._mcp_clients):
        return f"connected, {_many(len(_tools_of(self, server.name)), 'tool')}"
    return "not connected: /mcp reconnect"


def _servers(self: Session) -> list[Server]:
    return mcpservers.listed(self.cwd, trusted=self.settings.trusted)


def _line(self: Session, server: Server) -> str:
    return f"{server.name}: {_state(self, server)} · {server.reached()} · {_KEPT[server.place]}"


async def _reconnect(self: Session) -> None:
    """Read the servers again from the settings files and connect them."""
    had = bool(self._mcp_tools or self._mcp_resources)
    self.problems[:] = [p for p in self.problems if not p.startswith("mcpServers")]
    fresh = load_settings(self.cwd, trusted=self.settings.trusted)
    self.settings.mcp_servers = dict(fresh.mcp_servers)
    await self._connect()
    if had and not (self._mcp_tools or self._mcp_resources):
        self._build()  # the agent still held the tools of servers that are gone


async def _left(self: Session) -> None:
    await self.host.notice("info", "Nothing was changed")


def _asks(self: Session) -> bool:
    return bool(getattr(self._raw_host, "can_ask", False))


async def _secret(self: Session, ask: _HostPrompter, question: str, header: str) -> str | None:
    """A value that is not shown as it is typed, or ``None`` when it cannot be asked for."""
    if not getattr(self._raw_host, "can_secret", False):
        # Typed here it would be shown, or kept in a log.
        await self.host.notice(
            "info",
            "Not asked for here",
            "This interface would show what is typed. Write the value into the server's "
            f"entry under mcpServers in {_short(mcpservers.file_of(USER, self.cwd))}, or "
            "add the server from a terminal session.",
        )
        return None
    typed = await ask.text(question, header=header, secret=True)
    return typed.strip() if typed is not None and typed.strip() else None


def _shower(self: Session, name: str) -> Any:
    """Hands the person the address to sign in at, and opens the browser on it."""

    async def show(url: str) -> None:
        await self.host.notice(
            "info",
            f"Sign in to {name} in the browser",
            "The browser opens for the sign-in. If it does not, open this address "
            f"yourself:\n{url}\nLocus Code waits up to five minutes for you to finish there.",
        )
        with contextlib.suppress(Exception):
            await asyncio.to_thread(webbrowser.open, url)

    return show


def _why(exc: BaseException) -> str:
    """Why a server could not be connected, in words a person can act on."""
    text = _error_text(exc)
    if "Registration failed" in text or "Registration" in type(exc).__name__:
        return (
            "the server does not let a new program register itself, so a sign-in in the "
            "browser cannot be started from here. Add it with a token it accepts instead"
        )
    return text


class Stopped(Exception):
    """The person pressed Esc while a server was being connected or signed in to."""


async def _connected(self: Session, name: str, spec: dict[str, Any]) -> list[str]:
    """Connect the server once, signing in through the browser if its entry says so.

    The wait can be long (a sign-in is given five minutes), so Esc stops it:
    :class:`Stopped` is raised, and nothing half-made is kept.
    """
    oauth = None
    if mcpservers.wants_browser(spec):
        # A sign-in starts from nothing: the answer comes back to an address
        # of this run, and an earlier registration names another.
        mcpservers.sign_out(name, spec)
        oauth = mcpservers.sign_in(name, spec, show=_shower(self, name))
    work = asyncio.ensure_future(mcpservers.tools_of(name, spec, oauth=oauth))
    self._own_wait = work
    try:
        return await work
    except asyncio.CancelledError:
        if oauth is not None:
            mcpservers.sign_out(name, spec)
        task = asyncio.current_task()
        if work.cancelled() and not (task is not None and task.cancelling()):
            raise Stopped(name) from None  # Esc stopped this wait, and nothing else
        work.cancel()
        raise
    except Exception:
        if oauth is not None:
            mcpservers.sign_out(name, spec)  # left unfinished: nothing half-made is kept
        raise
    finally:
        self._own_wait = None
