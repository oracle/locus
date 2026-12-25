# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The sandbox's network proxy: the host it checked is the host the request is for.

A plain HTTP request names its host twice: in the address the proxy is asked
for, and in the ``Host`` header. The proxy decides on the first, so the second
is written from it. A host that is not a host name is turned away before it is
compared or looked up, and a lookup that fails in any way is answered.

Nothing here reaches a host other than a test server on this machine.
"""

from __future__ import annotations

import asyncio
import http.server
import socket
import sys
import threading
from collections.abc import Iterator
from typing import Any

import pytest

from locus_code.engine import netproxy

#: The proxy is the sandbox's, and there is no sandbox for commands on Windows.
serves = pytest.mark.skipif(
    sys.platform == "win32", reason="the proxy serves the sandbox, which Windows does not have"
)


class _Echo(http.server.BaseHTTPRequestHandler):
    """Answers with the ``Host`` headers it was sent, one on each line."""

    def do_GET(self) -> None:
        seen = self.headers.get_all("Host") or []
        body = "\n".join(f"host seen: {value}" for value in seen).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        return


@pytest.fixture
def web() -> Iterator[int]:
    """A server on this machine's loopback: the only host these tests reach."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Echo)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)


@pytest.fixture
def proxy() -> Iterator[Any]:
    started: list[netproxy.Proxy] = []

    def make(*allow: str) -> netproxy.Proxy:
        made = netproxy.Proxy(allow)
        made.start()
        started.append(made)
        return made

    yield make
    for made in started:
        made.stop()


def ask(port: int, sent: bytes) -> bytes:
    """Send one request to the proxy and read all of its answer."""
    with socket.create_connection(("127.0.0.1", port), timeout=10) as client:
        client.sendall(sent)
        got = b""
        while chunk := client.recv(65536):
            got += chunk
        return got


# ------------------------------------------------------- the Host header --


@serves
def test_the_host_header_is_written_from_the_address_that_was_checked(web: int, proxy: Any) -> None:
    through = proxy("127.0.0.1")
    answer = ask(
        through.port,
        f"GET http://127.0.0.1:{web}/page HTTP/1.1\r\nHost: elsewhere.invalid\r\n\r\n".encode(),
    )
    assert answer.startswith(b"HTTP/1.0 200")
    # The server is told the host the list let through, not the one the client wrote.
    assert f"host seen: 127.0.0.1:{web}".encode() in answer
    assert b"elsewhere.invalid" not in answer


@serves
@pytest.mark.parametrize(
    "headers",
    [
        "hOsT: elsewhere.invalid\r\n",
        "Host: elsewhere.invalid\r\nHost: second.invalid\r\n",
        "X-Other: kept\r\nHost: elsewhere.invalid\r\n\tsecond.invalid\r\n",
        "",
    ],
)
def test_one_host_header_reaches_the_server_however_the_client_wrote_it(
    web: int, proxy: Any, headers: str
) -> None:
    through = proxy("127.0.0.1")
    answer = ask(through.port, f"GET http://127.0.0.1:{web}/ HTTP/1.1\r\n{headers}\r\n".encode())
    assert answer.startswith(b"HTTP/1.0 200")
    seen = [line for line in answer.decode().splitlines() if line.startswith("host seen: ")]
    assert seen == [f"host seen: 127.0.0.1:{web}"]


@serves
def test_a_line_end_inside_a_header_is_not_passed_on(web: int, proxy: Any) -> None:
    through = proxy("127.0.0.1")
    # A lone line feed is one header to the proxy and two to a lenient server.
    answer = ask(
        through.port,
        f"GET http://127.0.0.1:{web}/ HTTP/1.1\r\n".encode()
        + b"X-Other: a\nHost: elsewhere.invalid\r\n\r\n",
    )
    assert answer.startswith(b"HTTP/1.1 400 Bad Request")
    assert b"elsewhere.invalid" not in answer


def test_the_authority_as_the_host_header_spells_it() -> None:
    assert netproxy._authority("example.org", 80) == "example.org"
    assert netproxy._authority("example.org", 8080) == "example.org:8080"
    assert netproxy._authority("::1", 80) == "[::1]"
    assert netproxy._authority("2001:db8::1", 8080) == "[2001:db8::1]:8080"


# ------------------------------------------------- what a host name holds --


@pytest.mark.parametrize(
    "host",
    [
        "pypi.org",
        "files.pythonhosted.org",
        "a-b.example",
        "my_service.internal",
        "xn--bcher-kva.example",
        "localhost",
        "127.0.0.1",
        "::1",
        "2001:db8::1",
        "PyPI.org.",
    ],
)
def test_what_is_a_host_name(host: str) -> None:
    assert netproxy.is_host(host)


@pytest.mark.parametrize(
    "host",
    [
        "",
        ".",
        "a..b",
        "-a.example",
        "a-.example",
        "a b.example",
        "a/b",
        "a\\b",
        "user@pypi.org",
        "pypi.org:443",
        "pypi.org#x",
        "pypi.org?x",
        "pypi.org%2e",
        "fe80::1%en0",
        "b\u00fccher.example",
        "pypi.org\x00",
        "pypi.org\tx",
        "x" * 64 + ".example",
        ".".join(["a" * 60] * 5),
        # A number that is not written as four parts is still an address to
        # the system, so it is not taken for a name.
        "2130706433",
        "127.1",
        "0x7f.0.0.1",
        "0177.0.0.1",
        "1.2.3.4.5",
        "::g",
    ],
)
def test_what_is_not_a_host_name(host: str) -> None:
    assert not netproxy.is_host(host)
    # And so no list lets it through, not even the one that lets every host through.
    assert netproxy.host_allowed(host, ["*"]) is None


@serves
@pytest.mark.parametrize(
    "target", ["a..b", "user%40pypi.org", "b\u00fccher.example", "0x7f.0.0.1", "127.1"]
)
def test_what_is_not_a_host_name_is_answered_and_not_looked_up(
    proxy: Any, monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    looked_up: list[object] = []

    async def lookup(self: object, host: object, port: object, **options: object) -> list[Any]:
        looked_up.append(host)
        return []

    monkeypatch.setattr(asyncio.BaseEventLoop, "getaddrinfo", lookup)
    through = proxy("*")
    plain = ask(through.port, f"GET http://{target}/ HTTP/1.1\r\n\r\n".encode("latin-1"))
    assert plain.startswith(b"HTTP/1.1 400 Bad Request")
    tunnel = ask(through.port, f"CONNECT {target}:443 HTTP/1.1\r\n\r\n".encode("latin-1"))
    assert tunnel.startswith(b"HTTP/1.1 400 Bad Request")
    assert looked_up == []
    # What was sent is not written back, to the client or into what the agent is told.
    assert target.encode("latin-1") not in plain + tunnel
    assert list(through.refused) == []


@serves
@pytest.mark.parametrize("port", ["\u00b2", "44\u00b3", "\u00b9", "0", "65536", "-1", "+80"])
def test_a_port_is_written_in_plain_digits(proxy: Any, port: str) -> None:
    through = proxy("127.0.0.1")
    # A raised two or three counts as a digit to ``str.isdigit`` and is no number.
    answer = ask(through.port, f"CONNECT 127.0.0.1:{port} HTTP/1.1\r\n\r\n".encode("latin-1"))
    assert answer.startswith(b"HTTP/1.1 400 Bad Request")


def test_the_parts_of_a_host_and_port() -> None:
    assert netproxy._split_host_port("example.org:8080", 80) == ("example.org", 8080)
    assert netproxy._split_host_port("example.org:\u00b2", 80) is None
    assert netproxy._split_host_port("example.org:\u0663", 80) is None


# ------------------------------------------------------ a failed lookup --


@serves
@pytest.mark.parametrize("error", [UnicodeError("label too long"), ValueError("embedded null")])
def test_a_lookup_that_fails_in_any_way_is_answered(
    proxy: Any, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    async def lookup(self: object, host: object, port: object, **options: object) -> list[Any]:
        raise error

    monkeypatch.setattr(asyncio.BaseEventLoop, "getaddrinfo", lookup)
    through = proxy("listed.example")
    plain = ask(through.port, b"GET http://listed.example/ HTTP/1.1\r\n\r\n")
    assert plain.startswith(b"HTTP/1.1 502")
    assert b"could not be looked up" in plain
    tunnel = ask(through.port, b"CONNECT listed.example:443 HTTP/1.1\r\n\r\n")
    assert tunnel.startswith(b"HTTP/1.1 502")
    # Nothing was connected to.
    assert b"Connection established" not in tunnel


@serves
def test_a_fault_while_serving_closes_the_connection_and_nothing_else(
    web: int, proxy: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    through = proxy("127.0.0.1")
    calls: list[str] = []
    real = netproxy.Proxy._open

    async def faulty(self: netproxy.Proxy, host: str, port: int, writer: Any) -> Any:
        calls.append(host)
        if len(calls) == 1:
            raise RuntimeError("a fault that nothing expects")
        return await real(self, host, port, writer)

    monkeypatch.setattr(netproxy.Proxy, "_open", faulty)
    # The first request ends with no connection made for it; the proxy serves the next one.
    assert b"host seen" not in ask(
        through.port, f"GET http://127.0.0.1:{web}/ HTTP/1.1\r\n\r\n".encode()
    )
    again = ask(through.port, f"GET http://127.0.0.1:{web}/ HTTP/1.1\r\n\r\n".encode())
    assert f"host seen: 127.0.0.1:{web}".encode() in again
    assert through.running
