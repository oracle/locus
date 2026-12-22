# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The one way out of the sandbox for a command that may reach some hosts.

A sandboxed command has no network. When the settings name hosts it may reach
(``"network": {"allow": ["pypi.org", "*.github.com"]}``), the engine runs this
proxy, the sandbox lets the command connect to the proxy and to nothing else,
and the command is started with ``HTTPS_PROXY`` and its relatives pointing
here. The proxy then decides, host by host.

It speaks the two things an HTTP proxy is asked for:

- ``CONNECT host:port``, which is how every HTTPS client goes through a
  proxy. The proxy never sees inside the connection; it decides on the host
  name the client asked for.
- A plain ``GET http://host/…`` request, forwarded with ``Connection: close``
  so that each request is decided on its own.

A host that is not on the list is answered ``403`` with a sentence a person
can read, and remembered in :attr:`Proxy.refused` so the engine can tell the
agent why its command failed.

Two rules hold whatever the list says. A name that resolves to this machine
(loopback) or to a link-local address, where cloud metadata services live,
is refused unless the list names that host exactly: ``*`` and ``*.suffix``
never reach them. And the proxy connects to the address it checked, so a name
cannot resolve to one address for the check and another for the connection.

The proxy runs on a thread of its own with its own event loop, so it serves
commands whether the engine's loop is busy or not.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import os
import socket
import sys
import threading
import time
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

__all__ = ["Proxy", "Refusal", "host_allowed", "normal_host"]

#: How long a client has to send its request line and headers.
HEAD_SECONDS = 15.0
#: How long the proxy waits for the host to answer the connection.
CONNECT_SECONDS = 20.0
#: The most a request head may be. Anything longer is not a proxy request.
MAX_HEAD = 64 * 1024
#: How many refusals are remembered.
REMEMBERED = 200
START_SECONDS = 5.0

_HOP_BY_HOP = frozenset({"proxy-connection", "proxy-authorization", "connection", "keep-alive"})


@dataclass(frozen=True)
class Refusal:
    """One request the proxy turned away."""

    at: float
    host: str
    why: str


def normal_host(host: str) -> str:
    """``host`` the way it is compared: lower case, no trailing dot, no brackets."""
    text = host.strip().lower().rstrip(".")
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1]
    return text


def host_allowed(host: str, patterns: Iterable[str]) -> str | None:
    """The pattern that lets ``host`` through, or ``None``.

    A pattern is a host name (``pypi.org``), ``*.suffix`` for every name under
    a domain (``*.github.com`` covers ``api.github.com``, not ``github.com``),
    or ``*`` for any host.
    """
    name = normal_host(host)
    if not name:
        return None
    for raw in patterns:
        pattern = normal_host(raw)
        if pattern in ("*", name):
            return pattern
        if pattern.startswith("*.") and name.endswith(pattern[1:]) and len(name) > len(pattern) - 1:
            return pattern
    return None


#: Where a cloud's metadata service answers over IPv6, outside the link-local range.
_METADATA = ipaddress.ip_network("fd00:ec2::/32")


def _guarded(address: str) -> bool:
    """Whether ``address`` is this machine or link-local: reached only when named exactly."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return True
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    if ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast:
        return True
    if ip.version == 6 and ip in _METADATA:
        return True
    return _own(str(ip), socket.AF_INET6 if ip.version == 6 else socket.AF_INET)


def _own(address: str, family: int) -> bool:
    """Whether ``address`` is one this machine answers on: its address on a network.

    Asked of the system's routing, without sending anything: a datagram
    socket pointed at one of the machine's own addresses is given that same
    address to send from.
    """
    try:
        with socket.socket(family, socket.SOCK_DGRAM) as probe:
            probe.connect((address, 9))
            return bool(probe.getsockname()[0] == address)
    except OSError:
        return False


def _split_host_port(target: str, default: int) -> tuple[str, int] | None:
    """``host:port`` (or ``[v6]:port``, or a bare host) as its two parts."""
    text = target.strip()
    if not text:
        return None
    if text.startswith("["):
        end = text.find("]")
        if end < 0:
            return None
        host, rest = text[1:end], text[end + 1 :]
        if not rest:
            return host, default
        if not rest.startswith(":"):
            return None
        port_text = rest[1:]
    elif text.count(":") == 1:
        host, port_text = text.split(":")
    elif ":" in text:
        return text, default  # a bare IPv6 address
    else:
        return text, default
    if not port_text.isdigit() or not 0 < int(port_text) < 65536:
        return None
    return host, int(port_text)


class Proxy:
    """A forwarding proxy that lets through the hosts on a list.

    Args:
        allow: The host patterns (see :func:`host_allowed`).
        unix_path: Also listen on this Unix socket. A Linux sandbox has no
            route to this machine's loopback, and reaches the proxy this way.
    """

    def __init__(self, allow: Iterable[str], *, unix_path: Path | None = None) -> None:
        self.allow: tuple[str, ...] = tuple(allow)
        self.unix_path = unix_path
        self.port = 0
        #: The requests turned away, oldest first.
        self.refused: deque[Refusal] = deque(maxlen=REMEMBERED)
        self._refused_lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._servers: list[asyncio.base_events.Server] = []
        self._ready = threading.Event()
        self._failed: BaseException | None = None
        self._tasks: set[asyncio.Task[None]] = set()

    # -------------------------------------------------------------- life --

    def start(self) -> int:
        """Start listening. Returns the port on this machine's loopback."""
        if self._thread is not None:
            return self.port
        self._thread = threading.Thread(target=self._run, name="locus-code-netproxy", daemon=True)
        self._thread.start()
        if not self._ready.wait(START_SECONDS) or self._failed is not None:
            failed = self._failed
            self.stop()
            raise OSError(f"the sandbox's network proxy did not start: {failed or 'timed out'}")
        return self.port

    def stop(self) -> None:
        """Stop listening and close every connection."""
        loop, thread = self._loop, self._thread
        self._thread = None
        if loop is not None:
            # Also for a loop that has not begun to run yet: it stops at once
            # when it does. A closed one has nothing left to stop.
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(loop.stop)
        if thread is not None and thread is not threading.current_thread():
            thread.join(START_SECONDS)
        if self.unix_path is not None:
            with contextlib.suppress(OSError):
                self.unix_path.unlink()

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def refused_since(self, at: float) -> list[Refusal]:
        """The requests turned away at or after ``at`` (``time.time()``)."""
        with self._refused_lock:
            kept = list(self.refused)
        return [refusal for refusal in kept if refusal.at >= at]

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        self._loop = loop
        try:
            loop.run_until_complete(self._listen())
        except BaseException as exc:  # reported by start()
            self._failed = exc
            self._ready.set()
            loop.close()
            return
        self._ready.set()
        try:
            loop.run_forever()
        finally:
            for server in self._servers:
                server.close()
            tasks = list(self._tasks)
            for task in tasks:
                task.cancel()
            with contextlib.suppress(Exception):
                # Every connection is let go of before the loop is closed.
                loop.run_until_complete(asyncio.gather(*tasks, return_exceptions=True))
                loop.run_until_complete(asyncio.sleep(0))
            loop.close()

    async def _listen(self) -> None:
        server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        self._servers.append(server)
        self.port = server.sockets[0].getsockname()[1]
        # A socket in a folder is what the Linux sandbox reaches: Windows has no such.
        if sys.platform != "win32" and self.unix_path is not None:
            self.unix_path.parent.mkdir(parents=True, exist_ok=True)
            with contextlib.suppress(OSError):
                self.unix_path.unlink()
            unix = await asyncio.start_unix_server(self._serve, str(self.unix_path))
            os.chmod(self.unix_path, 0o600)
            self._servers.append(unix)

    # ----------------------------------------------------------- serving --

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        if task is not None:
            self._tasks.add(task)
        try:
            await self._handle(reader, writer)
        except (OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, TimeoutError):
            pass
        finally:
            if task is not None:
                self._tasks.discard(task)
            with contextlib.suppress(Exception):
                writer.close()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), HEAD_SECONDS)
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, TimeoutError):
            return
        if len(head) > MAX_HEAD:
            await self._answer(writer, 431, "The request head is too long.")
            return
        lines = head.decode("latin-1").split("\r\n")
        parts = lines[0].split()
        if len(parts) != 3:
            await self._answer(
                writer, 400, "This is an HTTP proxy: the request was not understood."
            )
            return
        method, target, version = parts
        if method.upper() == "CONNECT":
            await self._tunnel(target, reader, writer)
        else:
            await self._forward(method, target, version, lines[1:], reader, writer)

    async def _open(
        self, host: str, port: int, writer: asyncio.StreamWriter
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter] | None:
        """Connect to ``host`` when the list lets it through. Answers the client otherwise."""
        name = normal_host(host)
        pattern = host_allowed(name, self.allow)
        if pattern is None:
            await self._refuse(
                writer, name, f"{name} is not on the sandbox's network allow list (sandbox.network)"
            )
            return None
        loop = asyncio.get_running_loop()
        try:
            found = await asyncio.wait_for(
                loop.getaddrinfo(name, port, type=socket.SOCK_STREAM), CONNECT_SECONDS
            )
        except (OSError, TimeoutError):
            await self._answer(writer, 502, f"The name {name} could not be looked up.")
            return None
        addresses = list(dict.fromkeys(entry[4][0] for entry in found))
        # Reached through a wildcard: never this machine, never link-local.
        if pattern != name and any(_guarded(str(address)) for address in addresses):
            await self._refuse(
                writer,
                name,
                f"{name} is an address of this machine or a link-local address, and the "
                "sandbox's network allow list reaches those only when it names the host "
                "exactly",
            )
            return None
        last: BaseException | None = None
        for address in addresses:
            try:
                return await asyncio.wait_for(
                    asyncio.open_connection(str(address), port), CONNECT_SECONDS
                )
            except (OSError, TimeoutError) as exc:
                last = exc
        await self._answer(writer, 502, f"{name}:{port} did not answer ({last or 'no address'}).")
        return None

    async def _tunnel(
        self, target: str, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        where = _split_host_port(target, 443)
        if where is None:
            await self._answer(writer, 400, "CONNECT needs a host and a port.")
            return
        opened = await self._open(where[0], where[1], writer)
        if opened is None:
            return
        upstream_reader, upstream_writer = opened
        writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        await writer.drain()
        await _splice(reader, writer, upstream_reader, upstream_writer)

    async def _forward(
        self,
        method: str,
        target: str,
        version: str,
        headers: list[str],
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        lowered = target.lower()
        if not lowered.startswith("http://"):
            await self._answer(
                writer, 400, "Only http:// addresses are forwarded; HTTPS goes through CONNECT."
            )
            return
        rest = target[len("http://") :]
        authority, slash, path = rest.partition("/")
        where = _split_host_port(authority.rpartition("@")[2], 80)
        if where is None:
            await self._answer(writer, 400, "The address has no host.")
            return
        opened = await self._open(where[0], where[1], writer)
        if opened is None:
            return
        upstream_reader, upstream_writer = opened
        kept = [
            line
            for line in headers
            if line and line.partition(":")[0].strip().lower() not in _HOP_BY_HOP
        ]
        request = "\r\n".join(
            (f"{method} /{path if slash else ''} {version}", *kept, "Connection: close", "", "")
        )
        upstream_writer.write(request.encode("latin-1"))
        await upstream_writer.drain()
        await _splice(reader, writer, upstream_reader, upstream_writer)

    async def _refuse(self, writer: asyncio.StreamWriter, host: str, why: str) -> None:
        with self._refused_lock:
            self.refused.append(Refusal(at=time.time(), host=host, why=why))
        await self._answer(writer, 403, f"Locus Code sandbox: {why}.")

    @staticmethod
    async def _answer(writer: asyncio.StreamWriter, status: int, text: str) -> None:
        reasons = {400: "Bad Request", 403: "Forbidden", 431: "Request Header Fields Too Large"}
        body = (text + "\n").encode("utf-8")
        head = (
            f"HTTP/1.1 {status} {reasons.get(status, 'Bad Gateway')}\r\n"
            "Content-Type: text/plain; charset=utf-8\r\n"
            f"Content-Length: {len(body)}\r\n"
            "Connection: close\r\n\r\n"
        )
        with contextlib.suppress(OSError):
            writer.write(head.encode("latin-1") + body)
            await writer.drain()


async def _pump(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while chunk := await reader.read(65536):
            writer.write(chunk)
            await writer.drain()
    except (OSError, asyncio.IncompleteReadError):
        pass
    finally:
        with contextlib.suppress(Exception):
            if writer.can_write_eof():
                writer.write_eof()


async def _splice(
    client_reader: asyncio.StreamReader,
    client_writer: asyncio.StreamWriter,
    upstream_reader: asyncio.StreamReader,
    upstream_writer: asyncio.StreamWriter,
) -> None:
    """Carry bytes both ways until both sides are done."""
    try:
        await asyncio.gather(
            _pump(client_reader, upstream_writer), _pump(upstream_reader, client_writer)
        )
    finally:
        with contextlib.suppress(Exception):
            upstream_writer.close()
