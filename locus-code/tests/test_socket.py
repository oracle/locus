# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The engine on a WebSocket of this machine: who may connect, and that the protocol holds.

Every test starts a real engine process with ``--port 0`` and talks to it over
a real socket, as an editor window or a desktop app would.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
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
        #: Every notification the engine sent, by its method.
        self.notes: list[tuple[str, dict[str, Any]]] = []
        super().__init__(proc=None)  # type: ignore[arg-type]

    def ended(self) -> list[dict[str, Any]]:
        """What the engine said of turns that ended after their first client went."""
        return [params for method, params in self.notes if method == "_locus/turn_ended"]

    async def load(self, session: str, cwd: Path) -> dict[str, Any]:
        """Take ``session`` up; returns the status the engine answers with."""
        await self.initialize()
        loaded = await self.request(
            "session/load", {"sessionId": session, "cwd": str(cwd), "mcpServers": []}
        )
        return dict(loaded["_meta"]["locus"])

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
                    self.notes.append((message["method"], params))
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


@contextlib.asynccontextmanager
async def started(home: Path, *options: str, **variables: str) -> AsyncIterator[Engine]:
    """An engine that listens, started with ``options`` and ``variables``; ended afterwards."""
    env = dict(
        os.environ,
        LOCUS_CODE_HOME=str(home),
        LOCUS_CODE_DEMO_DELAY="0",
        LOCUS_CODE_OFFLINE="1",
        PYTHONPATH=str(SRC),
        **variables,
    )
    if on_socket.TOKEN_ENV not in variables:
        env.pop(on_socket.TOKEN_ENV, None)
    command = (sys.executable, "-m", "locus_code.engine", "--port", "0", "--model", "demo:coder")
    proc = await asyncio.create_subprocess_exec(
        *command,
        *options,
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


@pytest.fixture
async def engine(home: Path) -> AsyncIterator[Engine]:
    async with started(home) as made:
        yield made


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

    # A session of one client is not the other's to drive, or to open beside it.
    with pytest.raises(RuntimeError):
        await second.prompt(ours, "hello")
    with pytest.raises(RuntimeError, match="open in another client of this engine"):
        await second.request(
            "session/load", {"sessionId": ours, "cwd": str(project), "mcpServers": []}
        )
    assert (await first.prompt(ours, "hello"))["stopReason"] == "end_turn"
    assert second.said() == "", "what one client's session says goes to that client"
    await first.close()
    await second.close()


def runs(command: str) -> str:
    """A prompt that has the demo model run ``command``."""
    return "json " + json.dumps({"tool": "bash", "args": {"command": command}})


async def test_a_turn_goes_on_when_its_client_goes_and_one_that_comes_back_finds_it_at_work(
    engine: Engine, project: Path
) -> None:
    first = await engine.client()
    session = await new_session(first, project)
    await first.prompt(session, "write notes.txt")
    asked = asyncio.create_task(first.prompt(session, runs("sleep 4; echo after-the-reload")))
    await first.until(lambda: any("sleep 4" in str(u.get("title")) for u in first.of("tool_call")))

    await first.close()  # the window is reloaded in the middle of the command
    asked.cancel()

    again = await engine.client()
    status = await again.load(session, project)
    assert status["turnRunning"] is True
    titles = [str(update.get("title")) for update in again.of("tool_call")]
    assert "Write(notes.txt)" in titles, "the conversation so far is shown again"
    assert any("sleep 4" in title for title in titles), "and the call that is still running"

    # The command was not stopped: it ends, and the client is told how the turn did.
    await again.until(lambda: bool(again.ended()), timeout=30)
    assert again.ended() == [{"sessionId": session, "stopReason": "end_turn"}]
    done = [u for u in again.of("tool_call_update") if u.get("status") == "completed"]
    assert any("after-the-reload" in json.dumps(update) for update in done)
    assert (await again.request("_locus/status", {"sessionId": session}))["turnRunning"] is False
    assert (await again.prompt(session, "hello"))["stopReason"] == "end_turn"
    await again.close()


async def test_a_question_waits_for_a_client_and_nothing_is_approved_meanwhile(
    engine: Engine, project: Path
) -> None:
    first = await engine.client()
    session = await new_session(first, project)
    first.handlers["session/request_permission"] = lambda params: asyncio.sleep(3600)
    asked = asyncio.create_task(first.prompt(session, "write notes.txt"))
    await first.until(lambda: bool(first.requests))

    await first.close()  # gone with the question on its screen
    asked.cancel()
    await asyncio.sleep(1.5)
    assert not (project / "notes.txt").exists(), "nobody said yes"

    again = await engine.client()
    await again.load(session, project)
    await again.until(lambda: bool(again.requests))  # the same question, put to the one who came

    assert [method for method, _ in again.requests] == ["session/request_permission"]
    await again.until(lambda: bool(again.ended()), timeout=30)
    assert (project / "notes.txt").is_file(), "written once the client that came back said yes"
    await again.close()


async def test_a_turn_nobody_comes_back_to_is_stopped_and_its_session_saved(
    home: Path, project: Path
) -> None:
    async with started(home, LOCUS_CODE_SERVE_LINGER="1") as engine:
        first = await engine.client()
        session = await new_session(first, project)
        asked = asyncio.create_task(first.prompt(session, runs("sleep 30; echo never > reached")))
        await first.until(lambda: bool(first.of("tool_call")))
        await first.close()
        asked.cancel()

        await asyncio.sleep(4)  # longer than the engine waits for a client

        assert not (project / "reached").exists()
        again = await engine.client()
        status = await again.load(session, project)
        assert status["turnRunning"] is False, "loaded from what was saved: nothing is at work"
        assert again.ended() == []
        assert (await again.prompt(session, "hello"))["stopReason"] == "end_turn"
        await again.close()


async def test_with_no_time_to_linger_a_turn_ends_with_its_connection(
    home: Path, project: Path
) -> None:
    async with started(home, LOCUS_CODE_SERVE_LINGER="0") as engine:
        first = await engine.client()
        session = await new_session(first, project)
        asked = asyncio.create_task(first.prompt(session, runs("sleep 30; echo never > reached")))
        await first.until(lambda: bool(first.of("tool_call")))
        await first.close()
        asked.cancel()

        again = await engine.client()
        status = await again.load(session, project)

        assert status["turnRunning"] is False
        assert (await again.prompt(session, "hello"))["stopReason"] == "end_turn"
        await again.close()


async def test_an_engine_nobody_uses_ends_by_itself_when_asked_to(
    home: Path, project: Path
) -> None:
    # The engine is started as `locus acp --port 0 --idle-exit 2` starts it.
    async with started(home, "--idle-exit", "2") as engine:
        wire = await engine.client()
        session = await new_session(wire, project)
        await asyncio.sleep(3.5)
        assert engine.proc.returncode is None, "a client is connected: the engine stays"
        assert (await wire.prompt(session, "hello"))["stopReason"] == "end_turn"
        await wire.close()

        assert await asyncio.wait_for(engine.proc.wait(), 20) == 0
        assert not engine.file.exists(), "and its connection file goes with it"


async def test_the_engine_listens_before_it_says_where(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import socket as sockets

    reached: list[bool] = []
    write = on_socket._write_connection

    def connect_at_once(port: int, token: str) -> Path:
        # What a client does that was waiting for the file: it connects the moment it is there.
        try:
            sockets.create_connection(("127.0.0.1", port), timeout=2).close()
            reached.append(True)
        except OSError:
            reached.append(False)
        return write(port, token)

    monkeypatch.setattr(on_socket, "_write_connection", connect_at_once)

    code = await asyncio.wait_for(
        on_socket.serve_socket(port=0, model="demo:coder", idle_exit=0.4), 30
    )

    assert reached == [True], "the connection was taken, not refused"
    assert code == 0 and not list((home / "serve").glob("*.json"))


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
    # Ending when idle is for an engine that listens.
    with pytest.raises(SystemExit):
        cli.main(["acp", "--idle-exit", "60"])
    assert "goes with --port" in capsys.readouterr().err


def test_without_the_websocket_package_the_engine_says_how_to_add_it(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from locus_code import cli

    monkeypatch.setitem(sys.modules, "websockets", None)  # as if it were not installed
    monkeypatch.setattr(installed, "install_kind", lambda: "pip")

    assert cli.main(["acp", "--port", "0"]) == 2
    assert "pip install 'locus-code[serve]'" in capsys.readouterr().err


# ------------------------------------------------- the client an editor has --

PROBE = """
import { readFileSync } from "node:fs";
if (typeof WebSocket === "undefined") { console.log("no-websocket"); process.exit(0); }
const info = JSON.parse(readFileSync(process.argv[2], "utf8"));
const attempt = (init) => new Promise((resolve) => {
  const socket = new WebSocket(info.url, init);
  const timer = setTimeout(() => { resolve("timed-out"); socket.close(); }, 10000);
  socket.addEventListener("open", () => socket.send(JSON.stringify(
    { jsonrpc: "2.0", id: 1, method: "initialize",
      params: { protocolVersion: 1, clientCapabilities: {} } })));
  socket.addEventListener("message", (event) => {
    clearTimeout(timer);
    resolve("protocol-" + JSON.parse(event.data).result.protocolVersion);
    socket.close();
  });
  socket.addEventListener("error", () => { clearTimeout(timer); resolve("refused"); });
});
console.log(await attempt(undefined));
console.log(await attempt({ headers: { Authorization: "Bearer " + info.token } }));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
async def test_the_websocket_client_node_comes_with_connects_with_the_token(
    engine: Engine, tmp_path: Path
) -> None:
    # What an editor's extension has at hand: no package, the client of its own runtime.
    script = tmp_path / "probe.mjs"
    script.write_text(PROBE, encoding="utf-8")
    node = await asyncio.create_subprocess_exec(
        str(shutil.which("node")),
        str(script),
        str(engine.file),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await asyncio.wait_for(node.communicate(), 60)
    said = out.decode().split()
    if said == ["no-websocket"]:
        pytest.skip("this Node.js has no WebSocket client of its own (it came with 22)")

    assert said == ["refused", "protocol-1"], err.decode()
