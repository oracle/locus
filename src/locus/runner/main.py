# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``python -m locus.runner``: one run's agent loop, inside its box.

The process the gateway starts in a box. It:

1. reads its gateway, run and workload token from the environment
   (:meth:`~locus.runner.client.RunnerConfig.from_env`), and its workspace
   when it is not ``/sandbox`` (``LOCUS_WORKSPACE``), and marks itself
   protects what it read once its runtime is built (:func:`~locus.runner.harden.protect`);
2. asks the gateway what to do (``GET /internal/v1/runner/next``): start,
   resume, or stop;
3. fetches the run's manifest and builds the agent from it
   (:func:`~locus.runner.build.build_runtime`);
4. runs it (or resumes it from the gateway's checkpoint, re-asking about the
   held call with its approval, or answering the question it asked),
   streaming progress to the run (:class:`~locus.runner.events.GatewayEvents`);
5. reports how it ended (``POST /internal/v1/runs/{id}/result``) and exits.

A run that waits on a person *parks*: the agent's state is checkpointed with
the gateway, what it waits for is written to ``/sandbox/.locus/parked.json``
and reported, and the process exits 0. The box stops; when the decision
comes the gateway starts it again and step 2 says ``resume``.

**The runner's own files.** The event spool, the next event number, what a
parked run waits for and the runner's log are kept in one directory:
``.locus`` in the workspace, or the directory ``LOCUS_RUNNER_STATE`` names.
The workspace is where the agent's commands write, so the runner does not
take those files at their word: what a parked run waits for is written and
never read back (a resume asks the run's checkpoint, which the gateway keeps,
which call was held), the spool is checked batch by batch
(:mod:`locus.runner.events`), and the next event number counts only as a
plain number. A gateway whose boxes keep a second directory from one start to
the next, outside the workspace, names it in ``LOCUS_RUNNER_STATE``; the
files in the workspace are then not used at all.

Exit codes: **0** done, parked or told to stop; **2** refused (the manifest
asks for what this runner cannot do); **1** error.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from locus.runner.build import DEFAULT_WORKSPACE, RunnerRefused, Runtime, build_runtime
from locus.runner.checkpoint import GatewayCheckpointer
from locus.runner.client import (
    ADMIT_TOKEN_VAR,
    GatewayClient,
    GatewayError,
    GatewayUnavailable,
    RunnerConfig,
)
from locus.runner.events import GatewayEvents
from locus.runner.handshake import fetch_manifest, next_op
from locus.runner.harden import protect, withheld_names
from locus.runner.outcome import RunResult, report_result


if TYPE_CHECKING:
    import httpx

    from locus.core.errors import ApprovalPendingError
    from locus.core.events import LocusEvent


__all__ = [
    "EXIT_DONE",
    "EXIT_ERROR",
    "EXIT_REFUSED",
    "STATE_VAR",
    "WORKSPACE_VAR",
    "event_for",
    "main",
    "run_box",
]

logger = logging.getLogger(__name__)

EXIT_DONE = 0
EXIT_ERROR = 1
EXIT_REFUSED = 2

#: Names the box's workspace when it is not ``/sandbox``. A runner started outside
#: OpenShell (a gateway's local box driver, a CI job) sets it to the directory it may
#: work in; inside a sandbox it is left unset.
WORKSPACE_VAR = "LOCUS_WORKSPACE"

#: Names the directory the runner keeps its own files in (the event spool, the next
#: event number, what a parked run waits for, its log). Unset, that is ``.locus`` in the
#: workspace, the one place every box keeps from one start to the next. A gateway whose
#: boxes keep another directory as well, one the agent is not working in, names it here.
STATE_VAR = "LOCUS_RUNNER_STATE"

#: The runner's directory inside the workspace, when ``LOCUS_RUNNER_STATE`` names none.
STATE_FOLDER = ".locus"

#: Characters of a tool result reported on ``tool_complete`` (the gateway
#: keeps what it needs; the run's stream is for watching, not evidence).
RESULT_CHARS = 4_000


def event_for(event: LocusEvent) -> dict[str, Any] | None:
    """The gateway event for one of the agent's events, or ``None`` to send none."""
    from locus.core.events import ModelChunkEvent, ThinkEvent, ToolCompleteEvent, ToolStartEvent

    if isinstance(event, ModelChunkEvent):
        if not event.content:
            return None
        return {"type": "token", "text": event.content}
    if isinstance(event, ThinkEvent):
        return {
            "type": "think",
            "iteration": event.iteration,
            "text": event.reasoning or "",
            "tool_calls": [{"id": call.id, "name": call.name} for call in event.tool_calls],
        }
    if isinstance(event, ToolStartEvent):
        return {
            "type": "tool_start",
            "call_id": event.tool_call_id,
            "tool": event.tool_name,
            "arguments": event.arguments,
        }
    if isinstance(event, ToolCompleteEvent):
        return {
            "type": "tool_complete",
            "call_id": event.tool_call_id,
            "tool": event.tool_name,
            "result": (event.result or "")[:RESULT_CHARS],
            "error": event.error,
            "duration_ms": event.duration_ms,
        }
    return None


def _state_dir(workspace: Path, state_dir: str | Path | None) -> Path:
    """Where the runner keeps its own files: ``state_dir``, else ``.locus`` in the workspace."""
    return Path(state_dir) if state_dir else workspace / STATE_FOLDER


def _parked_path(state: Path) -> Path:
    return state / "parked.json"


def _write_parked(state: Path, waiting: Mapping[str, Any]) -> None:
    """Leave what the run waits for, for whoever inspects the box.

    The runner never reads this file back. The gateway was told the same in the
    run's result, and a resume takes the held call from the run's checkpoint.
    """
    path = _parked_path(state)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(waiting)), encoding="utf-8")


#: The file holding the number of the next event this run's runner will send, kept across
#: the processes of one run: the box is stopped on a park and started on a resume, and its
#: workspace volume with it.
EVENTS_SEQ = "events.seq"

#: The event spool (:class:`~locus.runner.events.GatewayEvents`), in the same directory.
EVENTS_SPOOL = "events.jsonl"

#: The longest next-event number that is believed: 18 digits, well inside a 64-bit count.
_SEQ_DIGITS = 18


def _read_seq(state: Path) -> int:
    """The next event number a previous runner of this run left, or 0.

    The file may be in the workspace, where a command can rewrite it, so it is read
    as data: a regular file, not a link, holding ASCII digits and nothing else.
    Anything else counts from 0.
    """
    path = state / EVENTS_SEQ
    try:
        if path.is_symlink() or not path.is_file():
            return 0
        written = path.read_text(encoding="ascii").strip()
    except (OSError, ValueError):
        return 0
    if not written.isdigit() or len(written) > _SEQ_DIGITS:
        return 0
    return int(written)


def _write_seq(state: Path, seq: int) -> None:
    """Leave ``seq`` for the next runner of this run (best effort, atomic)."""
    path = state / EVENTS_SEQ
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(str(int(seq)))
        tmp.replace(path)
    except OSError:
        logger.warning("could not record the next event number")


async def _forward(runtime: Runtime, events: GatewayEvents, event: LocusEvent) -> None:
    from locus.core.events import ToolCompleteEvent

    mapped = event_for(event)
    if mapped is not None:
        await events.emit(mapped)
    if isinstance(event, ToolCompleteEvent):
        for record in runtime.drain_execs():
            await events.emit(
                {
                    "type": "harness.exec",
                    "call_id": event.tool_call_id,
                    "command_sha256": record.command_sha256,
                    "exit_code": record.exit_code,
                    "duration_s": record.duration_s,
                    "timed_out": record.timed_out,
                    "output_sha256": record.output_sha256,
                    "output_bytes": record.output_bytes,
                    "truncated": record.truncated,
                    "background": record.background,
                    "attested_by": "runner",
                }
            )


def _approval(call_id: str, tool: str, approval_id: str) -> dict[str, Any]:
    """What a run parked on a held call waits for, as the gateway is told."""
    return {"kind": "approval", "call_id": call_id, "tool": tool, "approval_id": approval_id}


def _waiting(runtime: Runtime, event: Any) -> dict[str, Any]:
    hold = runtime.gate.pending_hold(event.interrupt_id)
    if hold is not None:
        return _approval(hold.call_id, hold.tool, hold.approval_id)
    return {"kind": "question", "call_id": event.interrupt_id, "question": event.question}


def _still_waiting(runtime: Runtime, pending: ApprovalPendingError) -> dict[str, Any]:
    """What a resumed run still waits for, when its approval is not decided yet.

    From what this process was told: the hold the gateway answered with when the call
    was asked about again, else the interrupt the agent raised. Never from a file.
    """
    hold = runtime.gate.pending_hold(pending.interrupt_id)
    if hold is not None:
        return _approval(hold.call_id, hold.tool, hold.approval_id)
    return _approval(
        pending.interrupt_id,
        str(pending.metadata.get("tool") or ""),
        str(pending.metadata.get("approval_id") or ""),
    )


async def _drive(runtime: Runtime, events: GatewayEvents, stream: Any, state: Path) -> RunResult:
    try:
        return await _consume(runtime, events, stream, state)
    finally:
        # The loop checkpoints as its generator closes; close it while the
        # gateway client is still open, not at garbage collection.
        await stream.aclose()


async def _consume(runtime: Runtime, events: GatewayEvents, stream: Any, state: Path) -> RunResult:
    from locus.core.events import InterruptEvent, TerminateEvent

    async for event in stream:
        await _forward(runtime, events, event)
        if isinstance(event, InterruptEvent):
            waiting = _waiting(runtime, event)
            _write_parked(state, waiting)
            return RunResult(status="parked", waiting=waiting)
        if isinstance(event, TerminateEvent):
            _parked_path(state).unlink(missing_ok=True)
            if event.reason == "error":
                return RunResult(
                    status="error", error=event.error or "the run failed", stop_reason="error"
                )
            return RunResult(
                status="done",
                final_message=event.final_message,
                stop_reason=event.reason,
                usage_reported=event.usage,
                cost_usd_reported=event.reported_cost_usd
                if event.reported_cost_usd is not None
                else event.cost_usd,
            )
    return RunResult(status="error", error="the agent stopped without an answer")


async def _held_call(runtime: Runtime, approval_id: str) -> str | None:
    """The call ``approval_id`` was asked for, from the run's checkpoint.

    The checkpoint names the calls the run is paused on, each with its approval
    (:mod:`locus.control.holds`), and the gateway keeps it. A file in the box is not
    asked: the agent's commands can write there.

    A hold whose approval the gateway has since replaced is still the held call, so
    with no hold of that exact approval the newest one is taken.
    """
    from locus.control.holds import pending_holds

    holds = await pending_holds(GatewayCheckpointer(runtime.client), runtime.thread_id)
    if not holds:
        return None
    named = [hold for hold in holds if hold.approval_id == approval_id]
    return (named or holds)[-1].tool_call_id


async def _stream(runtime: Runtime, op: Any) -> Any:
    agent = runtime.agent
    thread = runtime.thread_id
    if op.op == "start":
        return agent.run(runtime.manifest.input, thread_id=thread, stream_tokens=True)
    if op.approval_id:
        call_id = await _held_call(runtime, op.approval_id)
        if call_id:
            runtime.gate.prime(call_id, op.approval_id)
        return agent.resume(op.decision or "approved", thread_id=thread, perform_dangling=True)
    return agent.resume(str(op.resume.get("answer", "")), thread_id=thread)


#: The runner's own log in the box, where its gateway can read it back when the box
#: ends without a report (``tail`` of it goes into the run's error). No values in it.
RUNNER_LOG = "runner.log"


def _log_to_state(state: Path) -> logging.Handler | None:
    """Also write this process's log lines to ``runner.log`` in ``state`` (best effort)."""
    try:
        path = state / RUNNER_LOG
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(path, encoding="utf-8")
    except OSError:
        return None
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.getLogger().addHandler(handler)
    return handler


async def run_box(
    env: Mapping[str, str] | None = None,
    *,
    workspace: str | Path = DEFAULT_WORKSPACE,
    state_dir: str | Path | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    model: Any | None = None,
    poll_interval_s: float = 2.0,
) -> int:
    """Run (or resume) this box's run to its end or its next park. Returns the exit code.

    ``state_dir`` is where the runner keeps its own files (``LOCUS_RUNNER_STATE``);
    ``.locus`` in the workspace when it is not given.
    """
    from locus.core.errors import ApprovalPendingError

    try:
        config = RunnerConfig.from_env(env)
    except ValueError as exc:
        logger.error("%s", exc)  # noqa: TRY400 — names a variable, never a value
        return EXIT_ERROR
    root = Path(workspace)
    state = _state_dir(root, state_dir)
    log_file = _log_to_state(state)
    client = GatewayClient(config, transport=transport)
    # A resumed runner is a new process: it numbers its events on from where the last one
    # stopped, or the gateway (which drops a batch whose numbers it has seen) loses them.
    # Both files are read here, once, before the agent of this process has run anything.
    events = GatewayEvents(client, spool=state / EVENTS_SPOOL, start_seq=_read_seq(state))
    try:
        op = await next_op(client)
        if op.op == "stop":
            logger.info("the gateway said stop: %s", op.reason or "no reason given")
            return EXIT_DONE
        manifest = await fetch_manifest(client)
        try:
            runtime = build_runtime(
                manifest,
                client,
                workspace=root,
                model=model,
                environ=env,
                transport=transport,
                poll_interval_s=poll_interval_s,
            )
        except RunnerRefused as exc:
            await report_result(client, RunResult(status="refused", error=str(exc)))
            return EXIT_REFUSED
        # Read, built: no command has run yet. From here on nothing the runner holds
        # is readable from a command it starts (locus.runner.harden).
        protect(
            withheld_names(
                [
                    ADMIT_TOKEN_VAR,
                    manifest.model.api_key_env,
                    *(mount.credential_env for mount in manifest.mcp),
                    *(connector.credential_env for connector in manifest.api),
                ]
            ),
            environ=env,
        )
        try:
            result = await _drive(runtime, events, await _stream(runtime, op), state)
        except ApprovalPendingError as pending:
            waiting = _still_waiting(runtime, pending)
            _write_parked(state, waiting)
            result = RunResult(status="parked", waiting=waiting)
        except Exception as exc:  # noqa: BLE001 — every failure is reported, then exits 1
            logger.exception("the run failed")
            result = RunResult(status="error", error=f"{type(exc).__name__}: {exc}")
        await events.flush()
        _write_seq(state, events.next_seq)
        await report_result(client, result)
        return EXIT_ERROR if result.status == "error" else EXIT_DONE
    except (GatewayError, GatewayUnavailable) as exc:
        logger.error("the gateway could not be used: %s", exc)  # noqa: TRY400
        return EXIT_ERROR
    finally:
        await client.aclose()
        if log_file is not None:
            logging.getLogger().removeHandler(log_file)
            log_file.close()


def main(argv: list[str] | None = None) -> int:
    """The console entry point."""
    del argv  # the runner takes everything from its environment
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    workspace = os.environ.get(WORKSPACE_VAR) or DEFAULT_WORKSPACE
    state_dir = os.environ.get(STATE_VAR) or None
    return asyncio.run(run_box(workspace=workspace, state_dir=state_dir))


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
