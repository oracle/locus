# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The ``locus`` command, end to end through ``main(argv)``.

The flow that matters is the one a person runs by hand: an agent pauses on a
held refund, someone approves it from the command line, the run resumes and the
refund happens once; then the exported audit trail verifies from a public key.
"""

from __future__ import annotations

import importlib.machinery
import json
import textwrap
from typing import TYPE_CHECKING, Any

import pytest

import locus.cli as cli_module
from locus.cli import EXIT_PAUSED, load_agent, main


if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(autouse=True)
def _no_coding_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests are of the SDK's own command, whatever else the environment has installed."""
    monkeypatch.setattr(cli_module, "_coding_agent", lambda: None)


_SIMPLE_APP = """
from locus.agent import Agent
from locus.testing import FunctionModel, text


def make():
    return Agent(
        model=FunctionModel(lambda messages, tools: text("hello from the agent")),
        tools=[],
        reflexion=False,
        grounding=False,
    )


agent = make()
not_an_agent = 42
"""

_HELD_APP = '''
import os
from pathlib import Path

from locus.agent import Agent
from locus.control import Action, ApprovalAuthority, ApproverRule, ControlPolicy, FileApprovals, gate_tool
from locus.core.messages import Role
from locus.memory.backends.file import FileCheckpointer
from locus.testing import FunctionModel, text, tool_call
from locus.tools.decorator import tool

ROOT = Path(os.environ["LOCUS_CLI_TEST_ROOT"])


@tool
def issue_refund(order_id: str, amount_usd: float) -> str:
    """Refund an order."""
    with open(ROOT / "refunds.log", "a") as log:
        log.write(f"{order_id} {amount_usd}\\n")
    return f"refunded {amount_usd} on {order_id}"


def _model(messages, tools):
    if any(m.role == Role.TOOL for m in messages):
        return text("refund issued")
    return tool_call("issue_refund", order_id="o1", amount_usd=250.0)


def make():
    refund = gate_tool(
        issue_refund,
        policy=ControlPolicy(require_verification_score=0.0, require_human_for=frozenset({"payment"})),
        action=lambda name, kwargs: Action(name=name, asset=kwargs["order_id"], kind="payment"),
        approval=FileApprovals(ROOT / "approvals.json"),
        on_refusal="interrupt",
        principal="svc-billing",
    )
    return Agent(
        model=FunctionModel(_model),
        tools=[refund],
        checkpointer=FileCheckpointer(ROOT / "checkpoints"),
        reflexion=False,
        grounding=False,
    )


authority = ApprovalAuthority(rules=(ApproverRule(approvers=frozenset({"alice"})),))
'''


def _write(tmp_path: Path, name: str, source: str) -> Path:
    path = tmp_path / name
    path.write_text(textwrap.dedent(source))
    return path


def test_run_streams_the_answer(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    app = _write(tmp_path, "simple_app.py", _SIMPLE_APP)

    assert main(["run", f"{app}:agent", "hi"]) == 0
    assert "hello from the agent" in capsys.readouterr().out


def test_a_factory_is_called(tmp_path: Path) -> None:
    app = _write(tmp_path, "simple_app.py", _SIMPLE_APP)

    from locus.agent import Agent

    assert isinstance(load_agent(f"{app}:make"), Agent)


@pytest.mark.parametrize(
    ("spec", "message"),
    [
        ("no-colon", "expected MODULE:ATTR"),
        ("missing.py:agent", "no such file"),
        ("no_such_module_xyz:agent", "cannot import"),
        ("{app}:missing", "has no attribute"),
        ("{app}:not_an_agent", "is not an Agent"),
    ],
)
def test_a_bad_agent_spec_is_a_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], spec: str, message: str
) -> None:
    app = _write(tmp_path, "simple_app.py", _SIMPLE_APP)

    assert main(["run", spec.format(app=app), "hi"]) == 2
    assert message in capsys.readouterr().err


def test_hold_approve_resume_from_the_command_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("LOCUS_CLI_TEST_ROOT", str(tmp_path))
    app = _write(tmp_path, "held_app.py", _HELD_APP)
    store = str(tmp_path / "approvals.json")

    assert main(["run", f"{app}:make", "refund o1", "--thread", "t1"]) == EXIT_PAUSED
    paused = capsys.readouterr().out
    approval_id = next(line.split()[-1] for line in paused.splitlines() if "approval:" in line)
    assert "locus resume" in paused
    assert not (tmp_path / "refunds.log").exists()

    assert main(["approvals", "--store", store, "list"]) == 0
    assert approval_id in capsys.readouterr().out
    assert main(["approvals", "--store", store, "list", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["tool"] == "issue_refund"

    assert main(["approvals", "--store", store, "approve", approval_id, "--by", "alice"]) == 0
    assert f"{approval_id}: approved" in capsys.readouterr().out

    code = main(["resume", f"{app}:make", "--thread", "t1", "--answer", "approved", "--perform"])
    out = capsys.readouterr().out
    assert code == 0
    assert "refund issued" in out
    assert (tmp_path / "refunds.log").read_text() == "o1 250.0\n"

    assert main(["approvals", "--store", store, "show", approval_id]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "consumed"
    assert main(["approvals", "--store", store, "list"]) == 0
    assert "no pending approvals" in capsys.readouterr().out


def test_decisions_are_checked_against_an_authority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("LOCUS_CLI_TEST_ROOT", str(tmp_path))
    app = _write(tmp_path, "held_app.py", _HELD_APP)
    store = str(tmp_path / "approvals.json")
    main(["run", f"{app}:make", "refund o1", "--thread", "t1"])
    approval_id = next(
        line.split()[-1] for line in capsys.readouterr().out.splitlines() if "approval:" in line
    )
    guarded = ["approvals", "--store", store, "--authority", f"{app}:authority"]

    assert main([*guarded, "approve", approval_id, "--by", "mallory"]) == 1
    assert "refused" in capsys.readouterr().err
    assert main([*guarded, "reject", approval_id, "--by", "alice"]) == 0
    assert f"{approval_id}: denied" in capsys.readouterr().out
    assert main(["approvals", "--store", store, "approve", approval_id, "--by", "alice"]) == 1
    assert "already denied" in capsys.readouterr().err
    assert main(["approvals", "--store", store, "show", "appr-nope"]) == 1
    assert main([*guarded[:4], f"{app}:make", "list"]) == 2


def test_audit_verify_from_public_keys(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pytest.importorskip("cryptography")
    from locus.control import AuditTrail, Ed25519Signer

    signer = Ed25519Signer.generate(key_id="audit-1")
    trail = AuditTrail(signer=signer)
    for i in range(3):
        trail.record("action-admission", {"action": f"refund-{i}"})
    export = tmp_path / "trail.jsonl"
    export.write_text(trail.export_jsonl())
    pem = tmp_path / "audit-1.pub.pem"
    pem.write_bytes(signer.public_key_pem())

    assert (
        main(["audit", "verify", str(export), "--key", f"audit-1={pem}", "--head", trail.head]) == 0
    )
    assert "verified: 3 record(s), signatures checked against 1 key(s), head matches" in (
        capsys.readouterr().out
    )
    assert main(["audit", "verify", str(export)]) == 0
    assert "chain only" in capsys.readouterr().out

    lines = export.read_text().splitlines()
    tampered = json.loads(lines[1])
    tampered["payload"]["action"] = "refund-forged"
    lines[1] = json.dumps(tampered)
    export.write_text("\n".join(lines))
    assert main(["audit", "verify", str(export), "--key", f"audit-1={pem}"]) == 1
    assert "FAILED" in capsys.readouterr().err

    assert main(["audit", "verify", str(export), "--key", "no-equals-sign"]) == 2
    assert main(["audit", "verify", str(export), "--key", f"audit-1={tmp_path / 'nope.pem'}"]) == 2
    assert main(["audit", "verify", str(tmp_path / "missing.jsonl")]) == 2


def test_audit_verify_as_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pytest.importorskip("cryptography")
    from locus.control import AuditTrail, Ed25519Signer

    signer = Ed25519Signer.generate(key_id="audit-1")
    trail = AuditTrail(signer=signer)
    for i in range(3):
        trail.record("action-admission", {"action": f"refund-{i}"})
    export = tmp_path / "trail.jsonl"
    export.write_text(trail.export_jsonl())
    pem = tmp_path / "audit-1.pub.pem"
    pem.write_bytes(signer.public_key_pem())
    key = f"audit-1={pem}"

    code = main(
        ["audit", "verify", str(export), "--key", key, "--head", trail.head, "--format", "json"]
    )
    captured = capsys.readouterr()
    assert code == 0
    assert captured.err == ""
    assert json.loads(captured.out) == {
        "file": str(export),
        "verified": True,
        "records": 3,
        "keys": 1,
        "head_checked": True,
    }

    assert main(["audit", "verify", str(export), "--format", "json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert (result["verified"], result["keys"], result["head_checked"]) == (True, 0, False)

    lines = export.read_text().splitlines()
    tampered = json.loads(lines[1])
    tampered["payload"]["action"] = "refund-forged"
    lines[1] = json.dumps(tampered)
    export.write_text("\n".join(lines))
    code = main(["audit", "verify", str(export), "--key", key, "--format", "json"])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.err == "", "the JSON form carries the verdict; nothing is printed to stderr"
    result = json.loads(captured.out)
    assert result["verified"] is False
    assert (result["records"], result["keys"], result["head_checked"]) == (3, 1, False)

    assert main(["audit", "verify", str(export), "--key", key]) == 1
    assert "FAILED" in capsys.readouterr().err


def test_serve_hands_the_agent_to_the_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    app = _write(tmp_path, "simple_app.py", _SIMPLE_APP)
    calls: list[dict[str, Any]] = []

    def fake_run(self: Any, host: str, port: int) -> None:
        calls.append({"host": host, "port": port, "api_key": self._api_key})

    monkeypatch.setattr("locus.server.app.AgentServer.run", fake_run)
    assert main(["serve", f"{app}:agent", "--port", "9123", "--api-key", "k"]) == 0
    assert calls == [{"host": "127.0.0.1", "port": 9123, "api_key": "k"}]

    def refusing_run(self: Any, host: str, port: int) -> None:
        raise RuntimeError("Refusing to bind")

    monkeypatch.setattr("locus.server.app.AgentServer.run", refusing_run)
    assert main(["serve", f"{app}:agent", "--host", "0.0.0.0"]) == 1  # noqa: S104
    assert "Refusing to bind" in capsys.readouterr().err


def test_version_is_printed(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.startswith("locus-sdk ")


# --------------------------------------------- the command shared with Locus Code --


def _installed(monkeypatch: pytest.MonkeyPatch, code: int | None = 0) -> list[list[str]]:
    """Locus Code is installed: its entry point records the lines it is given."""
    given: list[list[str]] = []

    def entry(line: list[str]) -> int | None:
        given.append(line)
        return code

    monkeypatch.setattr(cli_module, "_coding_agent", lambda: entry)
    return given


def test_without_locus_code_a_bare_command_is_a_usage_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main([])
    assert exit_info.value.code == 2
    assert "usage: locus" in capsys.readouterr().err


def test_with_locus_code_a_line_that_is_no_subcommand_starts_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    given = _installed(monkeypatch)
    lines = [[], ["fix the failing test"], ["-p", "what is here"], ["--version"], ["code", "eval"]]
    for line in lines:
        assert main(line) == 0
    assert given == lines


def test_with_locus_code_the_subcommands_stay_with_the_sdk(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    given = _installed(monkeypatch)
    app = tmp_path / "app.py"
    app.write_text(_SIMPLE_APP)
    assert main(["run", f"{app}:make", "say hello"]) == 0
    assert "hello from the agent" in capsys.readouterr().out
    with pytest.raises(SystemExit) as exit_info:
        main(["eval", "--help"])
    assert exit_info.value.code == 0
    assert given == []


def test_the_exit_status_of_locus_code_is_the_command_s(monkeypatch: pytest.MonkeyPatch) -> None:
    _installed(monkeypatch, code=7)
    assert main([]) == 7
    _installed(monkeypatch, code=None)
    assert main([]) == 0


def test_locus_code_is_found_by_its_entry_point(monkeypatch: pytest.MonkeyPatch) -> None:
    import sys
    import types

    monkeypatch.undo()  # the real lookup, not the fixture's
    package = types.ModuleType("locus_code")
    package.__path__ = []  # type: ignore[attr-defined]
    package.__spec__ = importlib.machinery.ModuleSpec("locus_code", None, is_package=True)
    command = types.ModuleType("locus_code.cli")
    command.__spec__ = importlib.machinery.ModuleSpec("locus_code.cli", None)
    monkeypatch.setitem(sys.modules, "locus_code", package)
    monkeypatch.setitem(sys.modules, "locus_code.cli", command)

    # An install from before the command was shared has no entry point for it.
    assert cli_module._coding_agent() is None
    command.locus = "not a function"  # type: ignore[attr-defined]
    assert cli_module._coding_agent() is None

    def entry(line: list[str]) -> int:
        return 0

    command.locus = entry  # type: ignore[attr-defined]
    assert cli_module._coding_agent() is entry


def test_a_broken_install_of_locus_code_leaves_the_sdk_command_working(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.undo()

    def broken(name: str) -> None:
        raise ImportError(f"{name} is half installed")

    monkeypatch.setattr(cli_module.importlib.util, "find_spec", broken)
    assert cli_module._coding_agent() is None
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.startswith("locus-sdk ")


# ------------------------------------- Locus Code installed outside this environment --


def _apart(monkeypatch: pytest.MonkeyPatch, command: str | None) -> None:
    """No Locus Code in this environment; ``command`` is what the PATH has for ``locus-code``."""
    monkeypatch.undo()
    monkeypatch.setattr(cli_module.importlib.util, "find_spec", lambda name: None)
    monkeypatch.setattr(cli_module.shutil, "which", lambda name: command)


def test_only_the_name_of_locus_code_is_looked_for_on_the_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[str] = []
    monkeypatch.undo()
    monkeypatch.setattr(cli_module.importlib.util, "find_spec", lambda name: None)
    monkeypatch.setattr(cli_module.shutil, "which", lambda name: asked.append(name))
    assert cli_module._coding_agent() is None
    assert asked == ["locus-code"]


def test_without_locus_code_anywhere_a_bare_command_is_a_usage_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _apart(monkeypatch, None)
    with pytest.raises(SystemExit) as exit_info:
        main([])
    assert exit_info.value.code == 2
    assert "usage: locus" in capsys.readouterr().err


def test_locus_code_in_this_environment_is_not_looked_for_on_the_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys
    import types

    monkeypatch.undo()
    package = types.ModuleType("locus_code")
    package.__path__ = []  # type: ignore[attr-defined]
    package.__spec__ = importlib.machinery.ModuleSpec("locus_code", None, is_package=True)
    command = types.ModuleType("locus_code.cli")
    command.__spec__ = importlib.machinery.ModuleSpec("locus_code.cli", None)
    monkeypatch.setitem(sys.modules, "locus_code", package)
    monkeypatch.setitem(sys.modules, "locus_code.cli", command)

    def never(name: str) -> str:
        raise AssertionError("the PATH was searched")

    monkeypatch.setattr(cli_module.shutil, "which", never)
    # Its package is here and has no entry point: nothing else is tried.
    assert cli_module._coding_agent() is None


@pytest.mark.skipif(cli_module.os.name == "nt", reason="a shell script stands in for Locus Code")
def test_locus_code_installed_apart_takes_a_line_that_is_no_subcommand(tmp_path: Path) -> None:
    import os
    import subprocess
    import sys

    # Locus Code as its installer leaves it: a `locus-code` on the PATH, and
    # no package of it in the environment the SDK's command runs in.
    stand_in = tmp_path / "bin" / "locus-code"
    stand_in.parent.mkdir()
    stand_in.write_text(
        '#!/bin/sh\nprintf "locus-code:"\nfor word in "$@"; do printf " [%s]" "$word"; done\n'
        "echo\nexit 7\n"
    )
    stand_in.chmod(0o755)
    program = (
        "import sys, importlib.util\n"
        "import locus.cli as cli\n"
        "found = importlib.util.find_spec\n"
        "cli.importlib.util.find_spec = lambda name: None if name == 'locus_code' else found(name)\n"
        "raise SystemExit(cli.main(sys.argv[1:]))\n"
    )
    env = {**os.environ, "PATH": f"{stand_in.parent}{os.pathsep}{os.environ['PATH']}"}

    def locus(*line: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603 — this test's own program
            [sys.executable, "-c", program, *line],
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )

    bare = locus()
    assert (bare.returncode, bare.stdout) == (7, "locus-code:\n")
    asked = locus("-p", "what is in this folder", "--model", "demo:coder")
    assert asked.returncode == 7
    assert asked.stdout == "locus-code: [-p] [what is in this folder] [--model] [demo:coder]\n"
    # A subcommand of the SDK is still the SDK's.
    kept = locus("eval", "--help")
    assert kept.returncode == 0
    assert "locus-code:" not in kept.stdout
    assert "usage: locus eval" in kept.stdout


def test_on_windows_locus_code_runs_below_the_command_and_reads_ctrl_c_itself(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import signal

    seen: dict[str, object] = {}

    def call(command: list[str]) -> int:
        seen["command"] = command
        seen["interrupt"] = signal.getsignal(signal.SIGINT)
        return 5

    def no_exec(*args: object) -> None:
        raise AssertionError("Windows has no exec")

    _apart(monkeypatch, r"C:\Users\me\AppData\Local\Programs\locus-code\bin\locus-code.cmd")
    monkeypatch.setattr(cli_module.os, "name", "nt")
    monkeypatch.setattr(cli_module.os, "execv", no_exec)
    monkeypatch.setattr(cli_module.subprocess, "call", call)
    before = signal.getsignal(signal.SIGINT)

    assert main(["-p", "what is here"]) == 5
    assert seen["command"] == [
        r"C:\Users\me\AppData\Local\Programs\locus-code\bin\locus-code.cmd",
        "-p",
        "what is here",
    ]
    assert seen["interrupt"] is signal.SIG_IGN
    assert signal.getsignal(signal.SIGINT) is before
