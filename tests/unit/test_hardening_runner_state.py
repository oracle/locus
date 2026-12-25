# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The box runner does not take its own files at their word.

The runner keeps four files of its own: the event spool, the next event
number, what a parked run waits for, and its log. By default they are in the
workspace, which the agent's commands can write. So:

- the runner sends only event batches it queued itself, or that the previous
  runner of the run left and that pass the same checks again;
- what a parked run waits for is written for whoever inspects the box and is
  never read back: a resume asks the gateway's checkpoint which call was held;
- a gateway can name a directory outside the workspace for all four
  (``LOCUS_RUNNER_STATE``), and the workspace's copies are then ignored.
"""

# Tokens here are test values the fake gateway hands out.
# ruff: noqa: S105, S106

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest

import locus.runner.main as runner_main
from locus.runner import (
    ADMIT_TOKEN_VAR,
    ADMIT_URL_VAR,
    ALLOWED_TYPES,
    RUN_ID_VAR,
    GatewayClient,
    GatewayError,
    GatewayEvents,
    RunnerConfig,
    run_box,
)
from locus.runner.main import EXIT_DONE
from locus.testing import ScriptedModel, text, tool_call


RUN_ID = "run-1"
TOKEN = "wl-test-token"
MODEL_KEY_ENV = "LOCUS_MODEL_KEY"
EVENTS = f"/internal/v1/runs/{RUN_ID}/events"

needs_symlinks = pytest.mark.skipif(
    sys.platform == "win32", reason="creating a symlink needs a privilege on Windows"
)


# ── a gateway for the spool ──────────────────────────────────────────────────


@dataclass
class Gateway:
    """Takes event batches; can be down, or refuse the next batch."""

    batches: list[dict[str, Any]] = field(default_factory=list)
    down: bool = False
    refuse_next: bool = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("gateway unreachable", request=request)
        if self.refuse_next:
            self.refuse_next = False
            return httpx.Response(422, json={"detail": "refused"})
        self.batches.append(json.loads(request.content))
        return httpx.Response(200, json={})

    @property
    def sent_events(self) -> list[dict[str, Any]]:
        return [event for batch in self.batches for event in batch["events"]]


def _client(gateway: Any) -> GatewayClient:
    config = RunnerConfig(url="http://gateway.test", run_id=RUN_ID, token=TOKEN)
    return GatewayClient(config, transport=httpx.MockTransport(gateway))


def _line(batch: Any) -> str:
    return json.dumps(batch) + "\n"


#: A well-formed batch of an allowed type that the runner never queued.
PLANTED = {
    "seq_from": 0,
    "events": [{"type": "harness.exec", "attested_by": "runner", "exit_code": 0}],
}


async def test_a_spool_file_that_appears_during_the_run_is_not_sent(tmp_path: Path) -> None:
    gateway = Gateway()
    spool = tmp_path / "events.jsonl"
    events = GatewayEvents(_client(gateway), spool=spool, start_seq=3)
    spool.write_text(_line(PLANTED), encoding="utf-8")

    await events.emit({"type": "token", "text": "real"})
    assert await events.flush()

    assert gateway.batches == [{"seq_from": 3, "events": [{"type": "token", "text": "real"}]}]
    # Nor is it left for a later flush, or for the next runner of the run.
    assert await events.flush()
    assert len(gateway.batches) == 1
    assert not spool.exists()


async def test_a_spool_file_rewritten_during_an_outage_is_not_sent(tmp_path: Path) -> None:
    gateway = Gateway(down=True)
    spool = tmp_path / "events.jsonl"
    events = GatewayEvents(_client(gateway), spool=spool)
    await events.emit({"type": "think", "text": "a"})
    assert not await events.flush()
    assert events.spooled == 1
    spool.write_text(_line(PLANTED), encoding="utf-8")

    gateway.down = False
    assert await events.flush()
    assert gateway.batches == [{"seq_from": 0, "events": [{"type": "think", "text": "a"}]}]


async def test_batches_left_by_the_previous_runner_are_checked_again(tmp_path: Path) -> None:
    gateway = Gateway()
    spool = tmp_path / "events.jsonl"
    kept = {"seq_from": 3, "events": [{"type": "token", "text": "x"}, {"type": "think"}]}
    lines = [
        _line(kept),
        "\n",
        _line({"seq_from": 0, "events": [{"type": "decision", "outcome": "allow"}]}),
        "not json\n",
        _line([1, 2]),
        _line({"seq_from": -1, "events": [{"type": "token"}]}),
        _line({"seq_from": True, "events": [{"type": "token"}]}),
        _line({"seq_from": "0", "events": [{"type": "token"}]}),
        _line({"seq_from": 0, "events": {"type": "token"}}),
        _line({"seq_from": 0, "events": []}),
        _line({"seq_from": 0, "events": ["token"]}),
        _line({"seq_from": 0, "events": [{"type": ["token"]}]}),
        _line({"seq_from": 0, "events": [{"type": "token"}, {"type": "run_end"}]}),
        # Numbers the run has not given out yet: the next event is number 5.
        _line({"seq_from": 5, "events": [{"type": "token"}]}),
        _line({"seq_from": 4, "events": [{"type": "token"}, {"type": "token"}]}),
    ]
    spool.write_text("".join(lines), encoding="utf-8")

    events = GatewayEvents(_client(gateway), spool=spool, start_seq=5)
    assert events.spooled == 1
    assert await events.flush()
    assert gateway.batches == [kept]
    assert {event["type"] for event in gateway.sent_events} <= ALLOWED_TYPES


async def test_only_the_batch_itself_is_sent_from_a_loaded_line(tmp_path: Path) -> None:
    gateway = Gateway()
    spool = tmp_path / "events.jsonl"
    spool.write_text(
        _line({"seq_from": 0, "events": [{"type": "token"}], "run_id": "another-run"}),
        encoding="utf-8",
    )
    events = GatewayEvents(_client(gateway), spool=spool, start_seq=1)
    assert await events.flush()
    assert gateway.batches == [{"seq_from": 0, "events": [{"type": "token"}]}]


async def test_what_the_runner_spooled_reaches_the_gateway_from_the_next_runner(
    tmp_path: Path,
) -> None:
    gateway = Gateway(down=True)
    spool = tmp_path / "state" / "events.jsonl"
    first = GatewayEvents(_client(gateway), spool=spool, batch_size=2)
    for word in ("a", "b", "c"):
        await first.emit({"type": "token", "text": word})
    assert not await first.flush()
    assert first.spooled == 2

    gateway.down = False
    second = GatewayEvents(_client(gateway), spool=spool, start_seq=first.next_seq)
    assert second.spooled == 2
    await second.emit({"type": "token", "text": "d"})
    assert await second.flush()
    assert [batch["seq_from"] for batch in gateway.batches] == [0, 2, 3]
    assert [event["text"] for event in gateway.sent_events] == ["a", "b", "c", "d"]
    assert not spool.exists()


async def test_a_spool_that_cannot_be_read_as_text_is_left_out(tmp_path: Path) -> None:
    gateway = Gateway()
    spool = tmp_path / "events.jsonl"
    spool.write_bytes(b"\xff\xfe not text\n")
    events = GatewayEvents(_client(gateway), spool=spool, start_seq=4)
    assert events.spooled == 0
    assert await events.flush()
    assert gateway.batches == []


async def test_a_directory_where_the_spool_should_be_does_not_stop_a_flush(
    tmp_path: Path,
) -> None:
    gateway = Gateway()
    spool = tmp_path / "events.jsonl"
    spool.mkdir()
    events = GatewayEvents(_client(gateway), spool=spool)
    await events.emit({"type": "token", "text": "a"})
    assert await events.flush()
    assert [event["text"] for event in gateway.sent_events] == ["a"]


@needs_symlinks
async def test_a_spool_that_is_a_link_is_not_read(tmp_path: Path) -> None:
    gateway = Gateway()
    elsewhere = tmp_path / "elsewhere.jsonl"
    elsewhere.write_text(_line({"seq_from": 0, "events": [{"type": "token"}]}), encoding="utf-8")
    spool = tmp_path / "events.jsonl"
    spool.symlink_to(elsewhere)

    events = GatewayEvents(_client(gateway), spool=spool, start_seq=1)
    assert events.spooled == 0
    assert await events.flush()
    assert gateway.batches == []
    # The link is removed; what it pointed at is left alone.
    assert not spool.is_symlink()
    assert elsewhere.is_file()


async def test_a_refused_batch_leaves_the_spool(tmp_path: Path) -> None:
    gateway = Gateway(down=True)
    spool = tmp_path / "events.jsonl"
    events = GatewayEvents(_client(gateway), spool=spool)
    await events.emit({"type": "token", "text": "a"})
    assert not await events.flush()
    await events.emit({"type": "token", "text": "b"})
    assert not await events.flush()

    gateway.down = False
    gateway.refuse_next = True
    with pytest.raises(GatewayError, match="refused"):
        await events.flush()
    # Sending it again would be refused again, so it is gone; the rest goes on.
    assert events.spooled == 1
    assert await events.flush()
    assert [event["text"] for event in gateway.sent_events] == ["b"]


# ── the next event number ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("12", 12),
        ("12\n", 12),
        ("0", 0),
        ("", 0),
        ("-3", 0),
        ("1e3", 0),
        ("12 13", 0),
        ("\uff19", 0),  # a digit that is not ASCII
        ("9" * 40, 0),
        ("not a number", 0),
    ],
)
def test_the_next_event_number_is_read_as_data(tmp_path: Path, content: str, expected: int) -> None:
    (tmp_path / "events.seq").write_text(content, encoding="utf-8")
    assert runner_main._read_seq(tmp_path) == expected


def test_a_missing_or_odd_event_number_file_counts_from_zero(tmp_path: Path) -> None:
    assert runner_main._read_seq(tmp_path) == 0
    (tmp_path / "events.seq").mkdir()
    assert runner_main._read_seq(tmp_path) == 0


@needs_symlinks
def test_an_event_number_file_that_is_a_link_is_not_read(tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.write_text("41", encoding="utf-8")
    (tmp_path / "events.seq").symlink_to(elsewhere)
    assert runner_main._read_seq(tmp_path) == 0


# ── a whole run: park, then resume ───────────────────────────────────────────


def _env() -> dict[str, str]:
    return {
        ADMIT_URL_VAR: "http://gateway.test",
        ADMIT_TOKEN_VAR: TOKEN,
        RUN_ID_VAR: RUN_ID,
        MODEL_KEY_ENV: "openshell:resolve:env:v1_model_KEY",
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
    }


def _manifest() -> dict[str, Any]:
    return {
        "run_id": RUN_ID,
        "tenant": "acme",
        "agent": "box-agent",
        "definition": {"name": "box-agent", "environment": "dev"},
        "instructions": "You fix things.",
        "input": "make it so",
        "tools": [{"name": "bash", "runs": "box"}],
        "budgets": {"park_ttl_s": 0},
        "model": {
            "model": "spark-only",
            "base_url": "http://llm.test/v1",
            "api_key_env": MODEL_KEY_ENV,
        },
    }


@dataclass
class World:
    """A gateway that holds every ``bash`` call for a person (approval ``ap-1``)."""

    next_ops: list[dict[str, Any]] = field(default_factory=lambda: [{"op": "start"}])
    still_pending: bool = False
    checkpoints: dict[str, Any] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)

    def bodies(self, path: str) -> list[Any]:
        return [json.loads(r.content) for r in self.requests if r.url.path == path and r.content]

    def __call__(self, request: httpx.Request) -> httpx.Response:  # noqa: PLR0911
        self.requests.append(request)
        path = request.url.path
        body = json.loads(request.content) if request.content else None
        if path == "/internal/v1/runner/next":
            return httpx.Response(200, json=self.next_ops.pop(0))
        if path == "/internal/v1/runner/manifest":
            return httpx.Response(200, json=_manifest())
        if path == "/v1/admit":
            if body.get("approval_id") == "ap-1" and not self.still_pending:
                token = f"dt-{body['call_id']}"
                return httpx.Response(
                    200, json={"outcome": "allow", "allowed": True, "decision_token": token}
                )
            held = {"outcome": "require_human", "approval_id": "ap-1", "reason": "exec"}
            return httpx.Response(200, json=held)
        if path.startswith("/v1/admit/approval/"):
            return httpx.Response(200, json={"state": "pending"})
        if path.endswith("/checkpoint") and request.method == "PUT":
            self.checkpoints[body["thread_id"]] = body["state"]
            return httpx.Response(200, json={"checkpoint_id": f"cp{len(self.checkpoints)}"})
        if path.endswith("/checkpoint") and request.method == "GET":
            state = self.checkpoints.get(request.url.params["thread_id"])
            if state is None:
                return httpx.Response(404, json={"detail": "none"})
            return httpx.Response(200, json={"checkpoint_id": "cp", "state": state})
        if path.endswith("/checkpoints"):
            return httpx.Response(200, json={"checkpoint_ids": list(self.checkpoints)})
        if path.endswith(("/events", "/result")):
            return httpx.Response(200, json={})
        return httpx.Response(404, json={"detail": f"no route {path}"})

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)

    @property
    def results(self) -> list[dict[str, Any]]:
        return self.bodies(f"/internal/v1/runs/{RUN_ID}/result")

    @property
    def event_batches(self) -> list[dict[str, Any]]:
        return self.bodies(EVENTS)


class _NoHolds:
    """A gate that was not told about any hold."""

    def pending_hold(self, call_id: str) -> None:
        return None


@dataclass
class _FakeRuntime:
    """The two things the helpers under test read from a runtime."""

    client: Any = None
    gate: Any = field(default_factory=_NoHolds)
    thread_id: str = RUN_ID


async def _park(world: World, workspace: Path, **kwargs: Any) -> None:
    """Run until the gateway holds call ``c1`` and the runner parks on it."""
    model = ScriptedModel([tool_call("bash", call_id="c1", command="echo held"), text("unused")])
    code = await run_box(
        _env(), workspace=workspace, transport=world.transport, model=model, **kwargs
    )
    assert code == EXIT_DONE
    assert world.results[-1]["status"] == "parked"


def _resume(world: World) -> None:
    world.next_ops = [{"op": "resume", "resume": {"approval_id": "ap-1", "decision": "approve"}}]


async def test_a_resume_asks_the_checkpoint_which_call_was_held_not_a_file(
    tmp_path: Path,
) -> None:
    world = World()
    await _park(world, tmp_path)
    parked = tmp_path / ".locus" / "parked.json"
    assert json.loads(parked.read_text())["call_id"] == "c1"
    # The file now names another call. The checkpoint, kept by the gateway, does not.
    parked.write_text(json.dumps({"kind": "approval", "call_id": "c9"}), encoding="utf-8")

    _resume(world)
    code = await run_box(
        _env(), workspace=tmp_path, transport=world.transport, model=ScriptedModel([text("done")])
    )
    assert code == EXIT_DONE
    assert world.results[-1]["status"] == "done"
    approved = [body for body in world.bodies("/v1/admit") if body.get("approval_id")]
    assert [(body["call_id"], body["approval_id"]) for body in approved] == [("c1", "ap-1")]


async def test_a_resume_works_with_no_parked_file_at_all(tmp_path: Path) -> None:
    world = World()
    await _park(world, tmp_path)
    (tmp_path / ".locus" / "parked.json").unlink()

    _resume(world)
    await run_box(
        _env(), workspace=tmp_path, transport=world.transport, model=ScriptedModel([text("done")])
    )
    assert world.results[-1]["status"] == "done"


async def test_a_run_still_pending_reports_the_hold_the_gateway_named(tmp_path: Path) -> None:
    world = World()
    await _park(world, tmp_path)
    forged = {"kind": "approval", "call_id": "c9", "tool": "write", "approval_id": "ap-other"}
    parked = tmp_path / ".locus" / "parked.json"
    parked.write_text(json.dumps(forged), encoding="utf-8")

    world.still_pending = True
    _resume(world)
    code = await run_box(
        _env(), workspace=tmp_path, transport=world.transport, model=ScriptedModel([text("x")])
    )
    assert code == EXIT_DONE
    held = {"kind": "approval", "call_id": "c1", "tool": "bash", "approval_id": "ap-1"}
    assert world.results[-1] == {"status": "parked", "waiting": held}
    assert json.loads(parked.read_text()) == held


async def test_an_approval_the_gateway_replaced_still_reaches_the_held_call(
    tmp_path: Path,
) -> None:
    world = World()
    await _park(world, tmp_path)
    # The checkpoint holds c1 under ap-1; the gateway now names a newer approval.
    world.next_ops = [{"op": "resume", "resume": {"approval_id": "ap-2", "decision": "approve"}}]
    await run_box(
        _env(), workspace=tmp_path, transport=world.transport, model=ScriptedModel([text("x")])
    )
    named = [body for body in world.bodies("/v1/admit") if body.get("approval_id")]
    assert [(body["call_id"], body["approval_id"]) for body in named] == [("c1", "ap-2")]


async def test_with_no_hold_in_the_checkpoint_the_call_is_asked_about_without_an_approval(
    tmp_path: Path,
) -> None:
    world = World()
    await _park(world, tmp_path)
    world.checkpoints[RUN_ID]["metadata"].pop("_locus_pending_holds")

    _resume(world)
    await run_box(
        _env(), workspace=tmp_path, transport=world.transport, model=ScriptedModel([text("x")])
    )
    # No approval was attached to a call the checkpoint did not hold: the gateway
    # decides it afresh, holds it again, and the run parks again.
    assert not [body for body in world.bodies("/v1/admit") if body.get("approval_id")]
    assert world.results[-1]["status"] == "parked"


async def test_no_call_is_named_when_the_checkpoint_holds_none(tmp_path: Path) -> None:
    world = World()
    client = _client(world)
    try:
        runtime = _FakeRuntime(client=client)
        assert await runner_main._held_call(runtime, "ap-1") is None  # type: ignore[arg-type]
    finally:
        await client.aclose()


def test_a_run_still_pending_is_reported_from_the_interrupt_when_the_gate_has_no_hold() -> None:
    from locus.core.errors import ApprovalPendingError

    pending = ApprovalPendingError(
        "still awaiting a decision",
        interrupt_id="c1",
        metadata={"tool": "bash", "approval_id": "ap-1"},
    )
    waiting = runner_main._still_waiting(_FakeRuntime(), pending)  # type: ignore[arg-type]
    assert waiting == {"kind": "approval", "call_id": "c1", "tool": "bash", "approval_id": "ap-1"}


async def test_a_named_state_directory_holds_every_file_of_the_runner(tmp_path: Path) -> None:
    world = World()
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    state = tmp_path / "state"
    await _park(world, workspace, state_dir=state)

    assert json.loads((state / "parked.json").read_text())["call_id"] == "c1"
    assert (state / "runner.log").is_file()
    assert int((state / "events.seq").read_text()) > 0
    assert not (workspace / ".locus").exists()


async def test_with_a_state_directory_the_workspace_copies_are_ignored(tmp_path: Path) -> None:
    world = World()
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    state = tmp_path / "state"
    await _park(world, workspace, state_dir=state)
    parked_batches = len(world.event_batches)

    # Files with the runner's names, in the place the agent's commands can write.
    inside = workspace / ".locus"
    inside.mkdir()
    (inside / "events.seq").write_text("0", encoding="utf-8")
    (inside / "events.jsonl").write_text(_line(PLANTED), encoding="utf-8")
    (inside / "parked.json").write_text(json.dumps({"call_id": "c9"}), encoding="utf-8")

    _resume(world)
    await run_box(
        _env(),
        workspace=workspace,
        state_dir=state,
        transport=world.transport,
        model=ScriptedModel([text("done")]),
    )
    assert world.results[-1]["status"] == "done"
    batches = world.event_batches
    assert len(batches) > parked_batches
    expected = 0
    for batch in batches:  # numbered on across both processes, nothing sent twice
        assert batch["seq_from"] == expected
        expected += len(batch["events"])
    sent = [event for batch in batches for event in batch["events"]]
    assert PLANTED["events"][0] not in sent
    assert (inside / "events.jsonl").is_file(), "the workspace copy is not the runner's to touch"


def test_main_takes_the_state_directory_from_the_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: dict[str, object] = {}

    async def fake_run_box(env: object = None, **kwargs: object) -> int:
        seen.update(kwargs)
        return EXIT_DONE

    monkeypatch.setattr(runner_main, "run_box", fake_run_box)
    monkeypatch.setenv(runner_main.STATE_VAR, str(tmp_path))
    assert runner_main.main([]) == EXIT_DONE
    assert seen["state_dir"] == str(tmp_path)

    monkeypatch.delenv(runner_main.STATE_VAR)
    assert runner_main.main([]) == EXIT_DONE
    assert seen["state_dir"] is None
