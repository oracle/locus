# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Code mode: where the program runs, and what its inner calls answer to.

Three rules these tests pin:

* ``code_mode=True`` says where the model-written program runs. Either a
  sandbox that can hold an interpreter open, or an opt-in whose name says the
  program runs on this machine. Neither is an error that names both.
* A call the program makes carries the run it belongs to, and runs through
  the agent's tool executor, so a limit a hook keeps per run (a playbook's
  step, a skill's allowed tools) holds inside the program as it does in the
  loop.
* A program that runs past its time limit is ended together with the
  processes it started.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from locus.agent import Agent
from locus.agent.hook_orchestrator import HookOrchestrator
from locus.hooks.provider import HookPriority, HookProvider
from locus.playbooks.models import Playbook, PlaybookStep
from locus.testing import ScriptedModel, text, tool_call
from locus.tools import sandbox as sandbox_module
from locus.tools.code_mode import create_code_tool
from locus.tools.decorator import tool
from locus.tools.registry import create_registry
from locus.tools.sandbox import DockerSandbox, SubprocessSandbox


LOOKUPS: list[str] = []


@tool
def lookup(table: str) -> str:
    """Read a table's row count."""
    LOOKUPS.append(table)
    return f"{table}: 3 rows"


@tool
def report(summary: str) -> str:
    """File the summary."""
    return f"filed: {summary}"


@pytest.fixture(autouse=True)
def _reset() -> None:
    LOOKUPS.clear()


class _OnThisMachine:
    """A stand-in sandbox: starts the interpreter it is asked for, and counts."""

    def __init__(self) -> None:
        self.started: list[list[str]] = []
        self.closed = 0

    def interpreter(self, args: Any) -> Any:
        from locus.tools.sandbox import SandboxedInterpreter

        self.started.append(list(args))
        return SandboxedInterpreter(argv=[sys.executable, *args], close=self._close)

    def _close(self) -> None:
        self.closed += 1


# =============================================================================
# Where the program runs
# =============================================================================


class TestWhereTheProgramRuns:
    def test_code_mode_alone_is_refused_and_names_both_choices(self) -> None:
        with pytest.raises(ValueError) as refused:
            Agent(model=ScriptedModel(["ok"]), tools=[lookup], code_mode=True)

        message = str(refused.value)
        assert "code_mode_sandbox" in message
        assert "code_mode_runs_on_host" in message

    def test_the_host_opt_in_registers_run_code(self) -> None:
        agent = Agent(
            model=ScriptedModel(["ok"]),
            tools=[lookup],
            code_mode=True,
            code_mode_runs_on_host=True,
        )

        assert "run_code" in agent.tools

    def test_both_choices_at_once_are_refused(self) -> None:
        with pytest.raises(ValueError, match="one of"):
            Agent(
                model=ScriptedModel(["ok"]),
                tools=[lookup],
                code_mode=True,
                code_mode_sandbox=_OnThisMachine(),
                code_mode_runs_on_host=True,
            )

    @pytest.mark.parametrize("local", ["subprocess", "local", SubprocessSandbox()])
    def test_the_subprocess_provider_is_not_a_sandbox_for_a_program(self, local: Any) -> None:
        """It runs on this machine, so it cannot stand in for the opt-in."""
        with pytest.raises(ValueError, match="code_mode_runs_on_host"):
            Agent(
                model=ScriptedModel(["ok"]),
                tools=[lookup],
                code_mode=True,
                code_mode_sandbox=local,
            )

    @pytest.mark.asyncio
    async def test_with_a_sandbox_the_program_starts_through_it(self) -> None:
        box = _OnThisMachine()
        agent = Agent(
            model=ScriptedModel(["ok"]),
            tools=[lookup],
            code_mode=True,
            code_mode_sandbox=box,
        )

        out = json.loads(
            await agent._tool_registry.get_or_raise("run_code").execute(
                code="result = tools.call('lookup', table='orders')"
            )
        )

        assert out["result"] == "'orders: 3 rows'"
        assert len(box.started) == 1, "the interpreter must come from the sandbox"
        assert box.started[0][:2] == ["-I", "-c"]
        assert box.closed == 1, "the sandbox is told when the program has ended"

    @pytest.mark.asyncio
    async def test_the_builder_takes_a_sandbox_too(self) -> None:
        box = _OnThisMachine()
        run_code = create_code_tool(create_registry(lookup), HookOrchestrator([]), sandbox=box)

        out = json.loads(await run_code.execute(code="result = 1 + 1"))

        assert out["result"] == "2"
        assert (len(box.started), box.closed) == (1, 1)


class TestDockerHoldsTheInterpreter:
    """The container flags are the boundary, so they are pinned without a daemon."""

    def test_the_interpreter_container_is_locked_down(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[list[str]] = []

        def fake_run(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
            calls.append(list(argv))
            return subprocess.CompletedProcess(argv, 0, "", "")

        monkeypatch.setattr(sandbox_module.shutil, "which", lambda name: f"/usr/bin/{name}")
        monkeypatch.setattr(sandbox_module.subprocess, "run", fake_run)

        held = DockerSandbox().interpreter(["-I", "-c", "pass"])

        created = calls[0]
        assert created[:2] == ["/usr/bin/docker", "create"]
        assert "--interactive" in created
        assert created[created.index("--network") + 1] == "none"
        assert "--read-only" in created
        assert created[created.index("--cap-drop") + 1] == "ALL"
        assert created[created.index("--security-opt") + 1] == "no-new-privileges"
        assert "--mount" not in created, "the program needs no folder of this machine"
        assert created[-5:] == ["python:3.12-slim", "python", "-I", "-c", "pass"]
        name = created[created.index("--name") + 1]
        assert held.argv == ["/usr/bin/docker", "start", "--attach", "--interactive", name]

        assert held.close is not None
        held.close()
        assert calls[-1] == ["/usr/bin/docker", "rm", "--force", name]

    def test_a_container_that_cannot_be_created_is_an_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fake_run(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(argv, 125, "", "no such image")

        monkeypatch.setattr(sandbox_module.shutil, "which", lambda name: f"/usr/bin/{name}")
        monkeypatch.setattr(sandbox_module.subprocess, "run", fake_run)

        with pytest.raises(sandbox_module.SandboxError, match="no such image"):
            DockerSandbox().interpreter(["-I", "-c", "pass"])


# =============================================================================
# What a program's calls answer to
# =============================================================================


class _Runs(HookProvider):
    """Records the run each call of ``lookup`` was dispatched with."""

    def __init__(self) -> None:
        self.seen: list[Any] = []

    @property
    def name(self) -> str:
        return "runs"

    @property
    def priority(self) -> int:
        return HookPriority.SECURITY_DEFAULT

    async def on_before_tool_call(self, event: Any) -> None:
        if event.tool_name == "lookup":
            self.seen.append(event.run)


_TWO_STEPS = Playbook(
    id="count-then-report",
    name="Count, then report",
    steps=[
        PlaybookStep(id="count", description="Count the rows once.", expected_tools=["lookup"]),
        PlaybookStep(
            id="report",
            description="Report what was counted.",
            expected_tools=["run_code", "report"],
        ),
    ],
)


class TestInnerCallsBelongToTheRun:
    @pytest.mark.asyncio
    async def test_a_hook_sees_the_run_on_a_call_the_program_makes(self) -> None:
        runs = _Runs()
        model = ScriptedModel(
            [
                tool_call("run_code", code="result = tools.call('lookup', table='orders')"),
                text("done"),
            ]
        )
        agent = Agent(
            model=model,
            tools=[lookup],
            hooks=[runs],
            code_mode=True,
            code_mode_runs_on_host=True,
        )

        result = await agent.arun("count", thread_id="thread-7", metadata={"tenant": "acme"})

        assert LOOKUPS == ["orders"]
        [run] = runs.seen
        assert run is not None, "a program's call must carry the run it belongs to"
        assert run.run_id == result.state.run_id
        assert run.thread_id == "thread-7"
        assert run.metadata["tenant"] == "acme"

    @pytest.mark.asyncio
    async def test_a_playbook_step_holds_inside_the_program(self) -> None:
        """The plan moved on from the counting step; a program cannot go back to it."""
        program = (
            "try:\n"
            "    tools.call('lookup', table='payments')\n"
            "    result = 'counted again'\n"
            "except ToolRefused as refusal:\n"
            "    result = 'refused'\n"
        )
        model = ScriptedModel(
            [
                tool_call("lookup", table="orders"),
                tool_call("run_code", code=program),
                text("done"),
            ]
        )
        agent = Agent(
            model=model,
            tools=[lookup, report],
            playbook=_TWO_STEPS,
            code_mode=True,
            code_mode_runs_on_host=True,
        )

        result = await agent.arun("count, then report")

        assert LOOKUPS == ["orders"], "the step limit must hold for a call a program makes"
        ran = next(e for e in result.state.tool_executions if e.tool_name == "run_code")
        outcome = json.loads(ran.result)
        assert outcome["result"] == "'refused'"
        assert outcome["tool_calls"] == [{"name": "lookup", "refused": True}]

    @pytest.mark.asyncio
    async def test_an_inner_call_gets_the_tool_context_of_the_run(self) -> None:
        seen: dict[str, Any] = {}

        @tool
        def whoami(ctx: Any = None) -> str:
            """Report the run this call belongs to."""
            seen["run_id"] = getattr(ctx, "run_id", None)
            seen["tenant"] = ctx.get_metadata("tenant") if ctx is not None else None
            return "ok"

        model = ScriptedModel(
            [tool_call("run_code", code="result = tools.call('whoami')"), text("done")]
        )
        agent = Agent(model=model, tools=[whoami], code_mode=True, code_mode_runs_on_host=True)

        result = await agent.arun("who", metadata={"tenant": "acme"})

        assert seen == {"run_id": result.state.run_id, "tenant": "acme"}


# =============================================================================
# The time limit ends everything the program started
# =============================================================================


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _gone_within(pid: int, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not _alive(pid):
            return True
        time.sleep(0.05)
    return not _alive(pid)


def _program_with_a_child(note: Path) -> str:
    """A program that starts a sleeping child, notes its pid, and never returns."""
    return (
        "import subprocess, sys, time\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
        f"open({str(note)!r}, 'w').write(str(child.pid))\n"
        "time.sleep(30)\n"
    )


@pytest.mark.skipif(sys.platform == "win32", reason="process groups; Windows uses taskkill")
class TestTheTimeLimitEndsTheWholeTree:
    @pytest.mark.asyncio
    async def test_code_mode_ends_what_the_program_started(self, tmp_path: Path) -> None:
        note = tmp_path / "child.pid"
        run_code = create_code_tool(create_registry(lookup), HookOrchestrator([]), timeout=2.0)
        started = time.monotonic()

        out = json.loads(await run_code.execute(code=_program_with_a_child(note)))

        took = time.monotonic() - started
        child = int(note.read_text())
        try:
            assert "timed out" in out["error"]
            assert took < 15.0, f"the call waited {took:.0f}s for a process it should have ended"
            assert _gone_within(child, 3.0), "the program's own child outlived the time limit"
        finally:
            if _alive(child):
                os.kill(child, 9)

    def test_the_subprocess_sandbox_ends_what_the_code_started(self, tmp_path: Path) -> None:
        note = tmp_path / "child.pid"
        started = time.monotonic()

        result = SubprocessSandbox().run_code(_program_with_a_child(note), timeout=2.0)

        took = time.monotonic() - started
        child = int(note.read_text())
        try:
            assert result.timed_out
            assert took < 15.0, f"the call waited {took:.0f}s for a process it should have ended"
            assert _gone_within(child, 3.0), "the code's own child outlived the time limit"
        finally:
            if _alive(child):
                os.kill(child, 9)


class TestEndingATreeOnWindows:
    """Windows has no process groups to signal: the tree is ended with ``taskkill``."""

    def test_the_tree_is_ended_by_pid(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from locus.tools import process_tree

        calls: list[list[str]] = []

        def fake_run(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
            calls.append(list(argv))
            return subprocess.CompletedProcess(argv, 0, "", "")

        monkeypatch.setattr(process_tree, "_WINDOWS", True)
        monkeypatch.setattr(process_tree.subprocess, "run", fake_run)

        process_tree.end_process_tree(4242)

        assert calls == [["taskkill", "/F", "/T", "/PID", "4242"]]
