# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The engine on a WebSocket of this machine: who may connect, and that the protocol holds.

Every test starts a real engine process with ``--port 0`` and talks to it over
a real socket, as an editor window or a desktop app would.
"""

from __future__ import annotations

import asyncio
import json
import os
import signal
import stat
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from conftest import SRC, Wire
from locus_code.engine import installed
from locus_code.engine.acp_agent import socket as on_socket

websockets = pytest.importorskip("websockets")


class Engine:
    """An engine process that listens, and what it wrote for its clients."""

    def __init__(self, proc: asyncio.subprocess.Process, home: Path, info: dict[str, Any]) -> None:
        self.proc = proc
        self.home = home
        self.url: str = info["url"]
        self.token: str = info["token"]
        self.port = int(self.url.rsplit(":", 1)[1].split("/")[0])

    @property
    def file(self) -> Path:
        return self.home / "serve" / f"{self.port}.json"

    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    async def client(self) -> SocketWire:
        return SocketWire(await websockets.connect(self.url, additional_headers=self.headers()))


class SocketWire(Wire):
    """The test client of ``conftest``, over a socket instead of the engine's own pipes."""

    def __init__(self, socket: Any) -> None:
        self.socket = socket
        super().__init__(proc=None)  # type: ignore[arg-type]

    async def _write(self, message: dict[str, Any]) -> None:
        await self.socket.send(json.dumps(message))

    async def _read(self) -> None:
        try:
            async for frame in self.socket:
                message = json.loads(frame)
                if "method" in message and "id" in message:
                    self.requests.append((message["method"], message["params"]))
                    self._answering.add(asyncio.create_task(self._answer(message)))
                elif "method" in message:
                    params = message.get("params") or {}
                    self.updates.append(params.get("update", params))
                else:
                    future = self._pending.pop(message.get("id"), None)
                    if future is not None and not future.done():
                        if "error" in message:
                            future.set_exception(RuntimeError(json.dumps(message["error"])))
                        else:
                            future.set_result(message.get("result"))
        except websockets.ConnectionClosed:
            pass

    async def close(self) -> tuple[int, str]:
        await self.socket.close()
        self._reader.cancel()
        return 0, ""


@pytest.fixture
async def engine(home: Path) -> AsyncIterator[Engine]:
    env = dict(
        os.environ,
        LOCUS_CODE_HOME=str(home),
        LOCUS_CODE_DEMO_DELAY="0",
        LOCUS_CODE_OFFLINE="1",
        PYTHONPATH=str(SRC),
    )
    env.pop(on_socket.TOKEN_ENV, None)
    proc = await asyncio.create_subprocess_exec(
        *(sys.executable, "-m", "locus_code.engine", "--port", "0", "--model", "demo:coder"),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
    )
    folder = home / "serve"
    deadline = asyncio.get_running_loop().time() + 30
    while not (folder.is_dir() and list(folder.glob("*.json"))):
        assert proc.returncode is None, "the engine ended before it listened"
        assert asyncio.get_running_loop().time() < deadline, "the engine never listened"
        await asyncio.sleep(0.05)
    made = Engine(proc, home, json.loads(next(folder.glob("*.json")).read_text(encoding="utf-8")))
    try:
        yield made
    finally:
        if proc.returncode is None:
            proc.terminate()
            await asyncio.wait_for(proc.wait(), 15)


async def new_session(wire: Wire, cwd: Path) -> str:
    await wire.initialize()
    return str(
        (await wire.request("session/new", {"cwd": str(cwd), "mcpServers": []}))["sessionId"]
    )


async def refused(engine: Engine, **how: Any) -> bool:
    try:
        async with websockets.connect(engine.url, **how):
            return False
    except websockets.InvalidStatus as exc:
        return exc.response.status_code == 403


# ------------------------------------------------------------ the protocol --


async def test_a_client_drives_a_session_over_the_socket(engine: Engine, project: Path) -> None:
    wire = await engine.client()
    session = await new_session(wire, project)

    done = await wire.prompt(session, "read README.md")

    assert done["stopReason"] == "end_turn"
    assert "Demo project" in wire.said() or wire.of("tool_call"), "the work came over the socket"
    assert [update["title"] for update in wire.of("tool_call")][:1] == ["Read(README.md)"]
    await wire.close()


async def test_the_engine_asks_the_client_before_a_change(engine: Engine, project: Path) -> None:
    wire = await engine.client()
    session = await new_session(wire, project)

    await wire.prompt(session, "write notes.txt")

    asked = [method for method, _ in wire.requests]
    assert asked == ["session/request_permission"], "the question went to the client"
    assert (project / "notes.txt").is_file(), "and the change was made once it said yes"
    await wire.close()


async def test_a_frame_that_is_not_a_message_is_answered_and_the_connection_holds(
    engine: Engine, project: Path
) -> None:
    socket = await websockets.connect(engine.url, additional_headers=engine.headers())
    for frame in ("{not json", "[" * 100_000, '"a string"'):
        await socket.send(frame)
        assert json.loads(await socket.recv())["error"]["code"] == -32700
    await socket.send(b"\x00binary")  # the protocol is text: this says nothing

    wire = SocketWire(socket)
    assert (await wire.initialize())["protocolVersion"] == 1
    await wire.close()


# --------------------------------------------------------- who may connect --


async def test_nobody_connects_without_the_token(engine: Engine) -> None:
    assert await refused(engine)
    assert await refused(engine, additional_headers={"Authorization": "Bearer not-the-token"})
    assert await refused(engine, additional_headers={"Authorization": engine.token})
    # A token in the address is not the token: an address ends up in logs.
    assert await refused(
        engine.__class__(
            engine.proc,
            engine.home,
            {
                "url": f"{engine.url}?token={engine.token}",
                "token": engine.token,
            },
        )
    )
    assert engine.proc.returncode is None, "and the engine goes on"


async def test_a_page_in_a_browser_does_not_connect_even_with_the_token(engine: Engine) -> None:
    # A browser sends an Origin with every WebSocket it opens, also to this machine.
    for origin in (
        "https://evil.example",
        "http://localhost:3000",
        f"http://127.0.0.1:{engine.port}",
    ):
        assert await refused(engine, additional_headers=engine.headers(), origin=origin), origin


async def test_the_engine_listens_on_this_machine_only(engine: Engine) -> None:
    assert engine.url == f"ws://127.0.0.1:{engine.port}/acp"
    # Not reachable on another address of the machine, where it has one.
    import socket as sockets

    try:
        other = sockets.gethostbyname(sockets.gethostname())
    except OSError:
        other = "127.0.0.1"
    if other.startswith("127."):
        pytest.skip("this machine has no other address to try")
    reader = asyncio.open_connection(other, engine.port)
    with pytest.raises((OSError, asyncio.TimeoutError)):
        await asyncio.wait_for(reader, 3)


@pytest.mark.skipif(sys.platform == "win32", reason="file modes are POSIX")
async def test_the_token_is_in_a_file_of_the_persons_own_and_printed_nowhere(
    engine: Engine,
) -> None:
    assert stat.S_IMODE(engine.file.stat().st_mode) == 0o600
    assert stat.S_IMODE(engine.file.parent.stat().st_mode) & 0o077 == 0
    assert json.loads(engine.file.read_text())["pid"] == engine.proc.pid
    assert len(engine.token) >= 32

    engine.proc.send_signal(signal.SIGTERM)
    out, err = await asyncio.wait_for(engine.proc.communicate(), 15)

    assert engine.token not in (out + err).decode()
    assert str(engine.file) in err.decode(), "the person is told where a client finds it"
    assert not engine.file.exists(), "and the file goes with the engine"
    assert engine.proc.returncode == 128 + signal.SIGTERM


# ------------------------------------------------------- more than one client --


async def test_each_connection_is_a_client_of_its_own(engine: Engine, project: Path) -> None:
    first, second = await engine.client(), await engine.client()
    ours, theirs = await new_session(first, project), await new_session(second, project)
    assert ours != theirs

    # A session of one client is not the other's to drive.
    with pytest.raises(RuntimeError):
        await second.prompt(ours, "hello")
    assert (await first.prompt(ours, "hello"))["stopReason"] == "end_turn"
    assert second.said() == "", "what one client's session says goes to that client"
    await first.close()
    await second.close()


async def test_a_client_that_goes_stops_its_work_and_can_take_the_session_up_again(
    engine: Engine, project: Path
) -> None:
    first = await engine.client()
    session = await new_session(first, project)
    await first.prompt(session, "write notes.txt")
    running = asyncio.create_task(first.prompt(session, "slow", timeout=60))
    await first.until(lambda: len(first.of("tool_call")) >= 2)

    await first.close()  # the window is closed in the middle of a long command
    running.cancel()

    # The session was saved: a client that comes back goes on with it.
    again = await engine.client()
    await again.initialize()
    await again.request(
        "session/load", {"sessionId": session, "cwd": str(project), "mcpServers": []}
    )
    replayed = [update["title"] for update in again.of("tool_call")]
    assert "Write(notes.txt)" in replayed, "the conversation is there"
    assert (await again.prompt(session, "hello"))["stopReason"] == "end_turn"
    await again.close()


# ----------------------------------------------------------- the option --


def test_a_port_that_cannot_be_listened_on_is_said(capsys: pytest.CaptureFixture[str]) -> None:
    import socket as sockets

    from locus_code import cli

    taken = sockets.socket()
    taken.bind(("127.0.0.1", 0))
    taken.listen()
    try:
        code = cli.main(["acp", "--port", str(taken.getsockname()[1])])
    finally:
        taken.close()
    assert code == 2 and "cannot be listened on" in capsys.readouterr().err

    with pytest.raises(SystemExit):
        cli.main(["acp", "--port", "70000"])
    assert "0 to 65535" in capsys.readouterr().err


def test_without_the_websocket_package_the_engine_says_how_to_add_it(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from locus_code import cli

    monkeypatch.setitem(sys.modules, "websockets", None)  # as if it were not installed
    monkeypatch.setattr(installed, "install_kind", lambda: "pip")

    assert cli.main(["acp", "--port", "0"]) == 2
    assert "pip install 'locus-code[serve]'" in capsys.readouterr().err
