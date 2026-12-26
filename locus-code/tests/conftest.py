# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Shared fixtures: a throwaway home, a throwaway project, a host that records."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest

from locus_code.engine import settings as settings_mod
from locus_code.engine.session import Session
from locus_code.engine.views import (
    NullHost,
    PermissionReply,
    PermissionRequest,
    PlanItem,
    Question,
    ToolView,
    UsageView,
)

# The host a remote workspace is tested against: a fixture for any test file.
from remote_support import host_machine  # noqa: F401

SRC = Path(__file__).resolve().parents[1] / "src"


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Every test gets its own ``~/.locus`` and an instant demo model."""
    directory = tmp_path / "home"
    directory.mkdir()
    monkeypatch.setenv("LOCUS_CODE_HOME", str(directory))
    monkeypatch.setenv("LOCUS_CODE_DEMO_DELAY", "0")
    monkeypatch.setenv("LOCUS_CODE_OFFLINE", "1")
    monkeypatch.delenv("LOCUS_CODE_MODEL", raising=False)
    monkeypatch.delenv("LOCUS_CODE_BUDGET", raising=False)
    monkeypatch.delenv("LOCUS_CODE_WORKSPACE", raising=False)
    # The machine the tests run on may have an administrator's settings file:
    # a test reads the one it wrote itself, and none otherwise.
    managed = tmp_path / "administrator" / settings_mod.MANAGED_FILE
    monkeypatch.setattr(settings_mod, "managed_file", lambda: managed)
    return directory


@pytest.fixture
def administrator(tmp_path: Path) -> Callable[[Any], Path]:
    """Writes the administrator's settings file: JSON for an object, a string as it is."""

    def write(settings: Any) -> Path:
        path = tmp_path / "administrator" / settings_mod.MANAGED_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        text = settings if isinstance(settings, str) else json.dumps(settings)
        path.write_text(text, encoding="utf-8")
        return path

    return write


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    # The same bytes on every system: Windows would end each line with two characters.
    (root / "README.md").write_text("# Demo project\n\nA sample.\n", encoding="utf-8", newline="\n")
    (root / "src" / "calc.py").write_text(
        "def add(a, b):\n    return a + b\n", encoding="utf-8", newline="\n"
    )
    return root


def shown(path: Path) -> str:
    """A folder as the engine writes it for a person: from ``~`` under the home folder.

    The folder tests work in is under the home folder on Windows and outside
    it on macOS and Linux, so what a test expects is worked out here.
    """
    try:
        return "~/" + path.relative_to(Path.home()).as_posix()
    except ValueError:
        return str(path)


Answer = Callable[[PermissionRequest], PermissionReply]


class RecordingHost(NullHost):
    """A host that remembers everything it was told and answers from a script."""

    can_ask = True
    can_approve = True

    def __init__(self, answer: str | Answer | None = "allow_once") -> None:
        self.answer = answer
        self.texts: dict[str, str] = {}
        self.thoughts: list[str] = []
        self.user: list[str] = []
        self.tools: dict[str, ToolView] = {}
        self.tool_events: list[tuple[str, str, bool]] = []
        self.plans: list[list[PlanItem]] = []
        self.usages: list[UsageView] = []
        self.modes: list[str] = []
        self.models: list[str] = []
        self.notices: list[tuple[str, str, str]] = []
        self.requests: list[PermissionRequest] = []
        self.questions: list[list[Question]] = []
        self.command_names: list[str] = []
        self.titles: list[str] = []
        self.answers: list[str] | None = []
        #: Set to hold a permission request open until the test releases it.
        self.gate: asyncio.Event | None = None

    @property
    def text(self) -> str:
        return "\n".join(self.texts.values())

    def tool(self, name: str) -> ToolView:  # type: ignore[override]
        raise NotImplementedError

    def by_tool(self, name: str) -> list[ToolView]:
        return [view for view in self.tools.values() if view.tool == name]

    async def agent_text(self, text: str, message_id: str) -> None:
        self.texts[message_id] = self.texts.get(message_id, "") + text

    async def agent_thought(self, text: str, message_id: str) -> None:
        self.thoughts.append(text)

    async def user_text(self, text: str, message_id: str) -> None:
        self.user.append(text)

    async def plan(self, items: list[PlanItem]) -> None:
        self.plans.append(items)

    async def usage(self, usage: UsageView) -> None:
        self.usages.append(usage)

    async def mode(self, mode: str) -> None:
        self.modes.append(mode)

    async def model(self, model: str) -> None:
        self.models.append(model)

    async def commands(self, commands: list[Any]) -> None:
        self.command_names = [c.name for c in commands]

    async def info(self, title: str, updated_at: str) -> None:
        self.titles.append(title)

    async def notice(self, severity: str, title: str, description: str = "") -> None:  # type: ignore[override]
        self.notices.append((severity, title, description))

    async def permission(self, request: PermissionRequest) -> PermissionReply:
        self.requests.append(request)
        if self.gate is not None:
            await self.gate.wait()
        if callable(self.answer):
            return self.answer(request)
        return PermissionReply(option=self.answer)

    async def ask(self, tool_call_id: str, questions: list[Question]) -> list[str] | None:
        self.questions.append(questions)
        if self.answers is None:
            return None
        return self.answers or [q.options[0]["label"] for q in questions]


# ``tool`` is a Host method taking (view, started=); defined after the helpers
# above so the recorder keeps a readable API.
async def _tool(self: RecordingHost, view: ToolView, *, started: bool) -> None:
    self.tools[view.id] = view
    self.tool_events.append((view.id, view.status, started))


RecordingHost.tool = _tool  # type: ignore[method-assign,assignment]


@pytest.fixture
def host() -> RecordingHost:
    return RecordingHost()


@pytest.fixture
async def session(project: Path, host: RecordingHost) -> AsyncIterator[Session]:
    made = await Session.create(cwd=project, host=host, model="demo:coder")
    try:
        yield made
    finally:
        await made.close()


def say(text: str) -> list[dict[str, Any]]:
    return [{"type": "text", "text": text}]


class Wire:
    """A minimal Agent Client Protocol client over a real engine process."""

    def __init__(self, proc: asyncio.subprocess.Process) -> None:
        self.proc = proc
        self._ids = iter(range(1, 1_000_000))
        self._pending: dict[int, asyncio.Future[Any]] = {}
        self.updates: list[dict[str, Any]] = []
        self.requests: list[tuple[str, dict[str, Any]]] = []
        #: ``method -> callable(params) -> result`` for requests the engine sends.
        self.handlers: dict[str, Callable[[dict[str, Any]], Any]] = {
            "session/request_permission": lambda p: {
                "outcome": {"outcome": "selected", "optionId": p["options"][0]["optionId"]}
            },
        }
        self._answering: set[asyncio.Task[None]] = set()
        self._reader = asyncio.create_task(self._read())

    @classmethod
    async def start(cls, home: Path, *args: str) -> Wire:
        env = dict(
            os.environ,
            LOCUS_CODE_HOME=str(home),
            LOCUS_CODE_DEMO_DELAY="0",
            LOCUS_CODE_OFFLINE="1",
            PYTHONPATH=str(SRC),
        )
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "locus_code.engine",
            *args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
            limit=2**24,
        )
        return cls(proc)

    async def _write(self, message: dict[str, Any]) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write((json.dumps(message) + "\n").encode())
        await self.proc.stdin.drain()

    async def _read(self) -> None:
        assert self.proc.stdout is not None
        while True:
            line = await self.proc.stdout.readline()
            if not line:
                break
            message = json.loads(line)
            if "method" in message and "id" in message:
                self.requests.append((message["method"], message["params"]))
                # Answered in its own task: a handler that waits must not stop
                # this loop from reading what the engine sends meanwhile.
                self._answering.add(asyncio.create_task(self._answer(message)))
            elif "method" in message:
                params = message.get("params") or {}
                self.updates.append(params.get("update", params))
            else:
                future = self._pending.pop(message.get("id"), None)
                if future is None or future.done():
                    continue
                if "error" in message:
                    future.set_exception(WireError(message["error"]))
                else:
                    future.set_result(message.get("result"))

    async def _answer(self, message: dict[str, Any]) -> None:
        handler = self.handlers.get(message["method"])
        if handler is None:
            reply: dict[str, Any] = {"error": {"code": -32601, "message": "Method not found"}}
        else:
            result = handler(message["params"])
            if asyncio.iscoroutine(result):
                result = await result
            reply = {"result": result}
        await self._write({"jsonrpc": "2.0", "id": message["id"], **reply})

    async def request(self, method: str, params: dict[str, Any], timeout: float = 30) -> Any:
        number = next(self._ids)
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._pending[number] = future
        await self._write({"jsonrpc": "2.0", "id": number, "method": method, "params": params})
        return await asyncio.wait_for(future, timeout)

    async def notify(self, method: str, params: dict[str, Any]) -> None:
        await self._write({"jsonrpc": "2.0", "method": method, "params": params})

    async def initialize(self, *, ask_user: bool = True) -> Any:
        return await self.request(
            "initialize",
            {
                "protocolVersion": 1,
                "clientCapabilities": {
                    "fs": {"readTextFile": False, "writeTextFile": False},
                    "terminal": False,
                    "_meta": {"locus": {"askUser": ask_user}},
                },
                "clientInfo": {"name": "tests", "version": "0"},
            },
        )

    async def prompt(self, session_id: str, text: str, timeout: float = 30) -> Any:
        return await self.request(
            "session/prompt",
            {"sessionId": session_id, "prompt": [{"type": "text", "text": text}]},
            timeout,
        )

    def of(self, kind: str) -> list[dict[str, Any]]:
        return [u for u in self.updates if u.get("sessionUpdate") == kind]

    def said(self) -> str:
        return "".join(u["content"]["text"] for u in self.of("agent_message_chunk"))

    async def until(self, predicate: Callable[[], bool], timeout: float = 10) -> None:
        deadline = asyncio.get_running_loop().time() + timeout
        while not predicate():
            if asyncio.get_running_loop().time() > deadline:
                raise AssertionError("timed out waiting for the engine")
            await asyncio.sleep(0.02)

    async def close(self) -> tuple[int, str]:
        assert self.proc.stdin is not None and self.proc.stderr is not None
        self.proc.stdin.close()
        try:
            await asyncio.wait_for(self.proc.wait(), 10)
        except TimeoutError:
            self.proc.kill()
            await self.proc.wait()
        self._reader.cancel()
        for task in self._answering:
            task.cancel()
        stderr = (await self.proc.stderr.read()).decode()
        return self.proc.returncode or 0, stderr


class WireError(Exception):
    def __init__(self, error: dict[str, Any]) -> None:
        super().__init__(json.dumps(error))
        self.code = error.get("code")
        self.error = error


@pytest.fixture
async def wire(home: Path) -> AsyncIterator[Wire]:
    client = await Wire.start(home, "--model", "demo:coder")
    try:
        yield client
    finally:
        await client.close()


def git_init(root: Path) -> None:
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True)
