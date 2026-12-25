# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Gated programmatic tool calling — code mode (#176).

The model writes a Python program; the program calls tools. Everyone ships
this now (it is the year's real execution-model change, with 38–64% token
reductions), and every implementation so far has the same flaw: in-sandbox
tool calls bypass the framework's hook layer, so the fast path and the
governed path fork.

Locus's version refuses the fork. The program runs in a separate interpreter
with **no tool implementations inside** — ``tools.call(name, ...)`` is an RPC
back to the host, and the host routes every inner call through the exact seam
the loop uses: ``on_before_tool_call`` with the run the call belongs to (a
cancel is honoured — the program receives a refusal string, not the effect),
hook-modified arguments, execution via the registered Tool and the agent's
tool executor (so a ``gate_tool`` wrapper and its ``admit()`` still stand
between the call and the side effect), then ``on_after_tool_call`` (result
replacement applies). The model gets the token savings; the gate never learns
to be optional.

Where the program runs
----------------------

That seam governs the calls the program makes through ``tools``. It does not
govern the program itself: Python can open a file, reach the network or start
a process with no tool in between. What stops that is where the interpreter
runs, and the caller chooses it:

- ``sandbox=``: a provider that can hold an interpreter open
  (:class:`~locus.tools.sandbox.InterpreterSandbox`, for example
  :class:`~locus.tools.sandbox.DockerSandbox`). The program runs inside it.
- ``python=``: a launcher that starts a confined interpreter (a wrapper around
  the operating system's own sandbox). The program runs under it.
- neither: ``python -I`` on this machine with a scrubbed environment. That
  keeps the host's environment variables from the program and nothing else:
  the program has the files, the network and the processes of the user the
  agent runs as. It is not a sandbox.

``AgentConfig(code_mode=True)`` refuses the third choice unless the developer
asks for it by name (``code_mode_runs_on_host=True``). This builder takes
what it is given: a host that calls it directly decides, and answers for,
where the program runs.

The RPC channel is the child's stdout (JSON frames); the program's own
``print`` output is captured and returned separately.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import sys
import textwrap
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from locus.core.events import RunInfo
from locus.core.messages import ToolCall
from locus.tools.context import ToolContext, current_tool_context, forward_event
from locus.tools.decorator import Tool, tool
from locus.tools.executor import ToolContextFactory
from locus.tools.process_tree import end_process_tree, own_group
from locus.tools.sandbox import (
    InterpreterSandbox,
    SandboxedInterpreter,
    SandboxSpec,
    resolve_sandbox,
)


if TYPE_CHECKING:
    from locus.agent.hook_orchestrator import HookOrchestrator
    from locus.tools.executor import ToolExecutor
    from locus.tools.registry import ToolRegistry

#: Given a run id, the run as the loop hands it to hooks, or ``None``.
RunLookup = Callable[[str], Any]

#: The error for ``code_mode=True`` with nothing said about where the program
#: runs. It names both choices, so the fix is in the message.
WHERE_THE_PROGRAM_RUNS = (
    "code_mode=True needs to know where the model-written program runs. Pass one of: "
    "code_mode_sandbox=<provider>, for example locus.tools.sandbox.DockerSandbox(), to run "
    "it inside a sandbox; or code_mode_runs_on_host=True to run it on this machine, where "
    "the program can read and write files, use the network and start processes as the "
    "user the agent runs as."
)

#: Provider names that run code on this machine: not a boundary for a program.
_HOST_PROVIDER_NAMES = frozenset({"subprocess", "local"})

_HARNESS = textwrap.dedent(
    """
    import io, json, sys

    _rpc_out = sys.stdout
    sys.stdout = _user_out = io.StringIO()


    class _Refused(Exception):
        pass


    class _Tools:
        def call(self, name, *args, **kwargs):
            if args:
                kwargs["__positional__"] = list(args)
            _rpc_out.write(json.dumps({"rpc": "call", "name": name, "args": kwargs}) + "\\n")
            _rpc_out.flush()
            resp = json.loads(sys.stdin.readline())
            if resp.get("refused"):
                raise _Refused(resp["refused"])
            if resp.get("error"):
                raise RuntimeError(resp["error"])
            return resp.get("result")


    tools = _Tools()
    _ns = {"tools": tools, "ToolRefused": _Refused}
    _err = None
    try:
        exec(compile(json.loads(sys.argv[1]), "<agent-code>", "exec"), _ns)
    except _Refused as exc:
        _err = "refused: " + str(exc)
    except BaseException as exc:
        _err = type(exc).__name__ + ": " + str(exc)
    _rpc_out.write(
        json.dumps(
            {
                "rpc": "done",
                "stdout": _user_out.getvalue(),
                "result": repr(_ns.get("result")) if "result" in _ns else None,
                "error": _err,
            }
        )
        + "\\n"
    )
    _rpc_out.flush()
    """
).strip()

_RESULT_CAP = 20_000

# How long to wait for an ended program's pipes to close.
_REAP_SECONDS = 5.0

# The environment of an interpreter started without a sandbox: the host's own
# variables (keys, tokens) never reach the program.
_HOST_ENV = {"PATH": "/usr/bin:/bin"}


def resolve_code_mode_sandbox(sandbox: Any) -> InterpreterSandbox:
    """The provider a code-mode program runs in, from ``code_mode_sandbox``.

    Accepts a provider object, or the name of one (``"docker"``, or a name
    registered under the ``locus.sandbox_providers`` entry-point group).

    Raises:
        ValueError: The value is the subprocess provider, which runs on this
            machine, or a provider that cannot hold an interpreter open. The
            message says what to pass instead.
    """
    provider = sandbox
    if isinstance(provider, str):
        if provider.lower() in _HOST_PROVIDER_NAMES:
            raise ValueError(
                f"code_mode_sandbox={provider!r} is not a sandbox for a program: that "
                "provider runs on this machine. " + WHERE_THE_PROGRAM_RUNS
            )
        provider = resolve_sandbox(SandboxSpec(provider=provider))
    if isinstance(provider, InterpreterSandbox):
        return provider
    raise ValueError(
        f"code_mode_sandbox={sandbox!r} cannot run a code-mode program: the provider needs "
        "an interpreter(args) method that starts Python inside the sandbox with its "
        "standard streams attached (locus.tools.sandbox.InterpreterSandbox). "
        + WHERE_THE_PROGRAM_RUNS
    )


class _ProgramRun:
    """The run a program's calls belong to, rebuilt from the tool call in flight.

    Hook events read three things from the run they are bound to: ``info``
    (the identity a hook keys its state on), ``emit`` and ``integrity``. A
    host that hands over its own run object (``run_lookup``) gets exactly
    that. Without one, the executor's :class:`~locus.tools.context.ToolContext`
    for the ``run_code`` call still names the run, so its calls are not
    dispatched as if they belonged to no run at all. The conversation thread
    is not part of that context and stays unknown here.
    """

    #: Inner calls are not signed by the model's turn, so there is no chain
    #: of custody to extend.
    integrity = None

    def __init__(self, ctx: ToolContext) -> None:
        self.info = RunInfo.build(
            run_id=ctx.run_id,
            thread_id=None,
            metadata=ctx.invocation_metadata,
            agent_name=ctx.agent_id,
        )

    def emit(self, event: Any, *, tool_call_id: str | None = None) -> None:  # noqa: ARG002 — the run's emit signature
        """Put a hook's UI-only event on the agent's stream, when one is listening."""
        forward_event(event)


def _is_refusal(error_type: str) -> bool:
    """Whether an error of this type is a gate holding, not a tool failing."""
    return "Admission" in error_type


def create_code_tool(
    registry: ToolRegistry,
    orchestrator: HookOrchestrator,
    *,
    timeout: float = 60.0,
    python: str | None = None,
    sandbox: InterpreterSandbox | None = None,
    executor: ToolExecutor | None = None,
    run_lookup: RunLookup | None = None,
) -> Tool:
    """Build the ``run_code`` tool bound to a registry and hook seam.

    Auto-registered by the initializer under ``AgentConfig(code_mode=True)``.
    Inner calls may reach any registered tool except ``run_code`` itself.

    Args:
        registry: The tools a program may call.
        orchestrator: The hooks every inner call passes, before and after.
        timeout: Seconds the program may run, its tool calls included. At the
            limit the program is ended together with the processes it started.
        python: The interpreter to start, or a launcher that starts a
            confined one. Ignored when ``sandbox`` is given.
        sandbox: The sandbox the program runs in. With neither this nor a
            confining ``python`` launcher the program runs on this machine
            with a scrubbed environment and no other limit (see the module
            docstring); the caller then answers for that.
        executor: The agent's tool executor. When given, an inner call runs
            through it as a call from the loop does: the tool receives the
            run's :class:`~locus.tools.context.ToolContext`, and what the
            executor enforces (a circuit breaker, say) applies. Without it
            the tool is called directly.
        run_lookup: ``run_id -> run``, the object the loop hands to hooks for
            that run. With it, hooks see ``event.run`` on an inner call
            exactly as on a call from the loop.
    """

    def _run_in_flight() -> tuple[Any, ToolContext | None]:
        """The run this ``run_code`` call belongs to, and the call's own context."""
        outer = current_tool_context()
        if outer is None or not outer.run_id:
            return None, None
        found = run_lookup(outer.run_id) if run_lookup is not None else None
        return (found if found is not None else _ProgramRun(outer)), outer

    def _inner_context(outer: ToolContext | None) -> ToolContextFactory | None:
        """Contexts for the program's calls: the run's, as ``run_code`` received it."""
        if outer is None:
            return None
        return ToolContextFactory(
            run_id=outer.run_id,
            agent_id=outer.agent_id,
            iteration=outer.iteration,
            state=outer.state,
            invocation_metadata=outer.invocation_metadata,
            ephemeral_metadata=outer.ephemeral_metadata,
        )

    async def _perform(
        name: str, call_id: str, arguments: dict[str, Any], contexts: ToolContextFactory | None
    ) -> tuple[Any, str | None, bool]:
        """Run one inner call. Returns ``(result, error, refused)``.

        ``refused`` marks an error that is a gate holding (an admission
        error), which the program can catch as ``ToolRefused``.
        """
        if executor is not None:
            [done] = await executor.execute(
                [ToolCall(id=call_id, name=name, arguments=arguments)], registry, contexts
            )
            if done.success:
                return done.content, None, False
            error = done.error or "the tool failed without a message"
            # The executor words an exception as "<Type>: <message>".
            error_type, _, message = error.partition(": ")
            if _is_refusal(error_type):
                return None, message or error, True
            return None, error, False
        try:
            return await registry.get_or_raise(name).execute(**arguments), None, False
        except Exception as exc:  # noqa: BLE001 — tool bodies (and gates) raise freely; the program gets words
            return None, str(exc), _is_refusal(type(exc).__name__)

    async def _serve(
        proc: asyncio.subprocess.Process,
        call_seq: list[dict[str, Any]],
        run: Any,
        contexts: ToolContextFactory | None,
    ) -> dict[str, Any]:
        assert proc.stdout is not None
        assert proc.stdin is not None
        while True:
            line = await proc.stdout.readline()
            if not line:
                return {"error": "sandbox exited without a done frame"}
            try:
                frame = json.loads(line)
            except ValueError:
                continue  # stray write on the RPC channel; user prints are captured separately
            if frame.get("rpc") == "done":
                return dict(frame)
            if frame.get("rpc") != "call":
                continue
            # Models address tools loosely: a "functions." prefix, positional
            # arguments. Meet them — a retry loop over addressing trivia
            # burns the tokens this mode exists to save.
            name = str(frame.get("name", "")).rsplit(".", 1)[-1]
            args = dict(frame.get("args") or {})
            positional = args.pop("__positional__", None)
            reply: dict[str, Any] | None = None
            resolved = None if name == "run_code" else registry.get(name)
            if resolved is None:
                reply = {"error": f"unknown tool: {name!r}"}
            elif positional:
                param_names = list((resolved.parameters.get("properties") or {}).keys())
                if len(positional) > len(param_names):
                    reply = {"error": f"{name} takes at most {len(param_names)} argument(s)"}
                else:
                    args.update(dict(zip(param_names, positional, strict=False)))
            if reply is None:
                # The same seam as a loop-issued call, for the same run:
                # before-hooks (cancel is a refusal the program must handle,
                # not a bypassed effect), modified arguments, the Tool itself
                # (any gate included), after-hooks (result replacement lands
                # in what the program reads).
                call_id = f"code:{len(call_seq)}"
                before = await orchestrator.run_before_tool(name, call_id, dict(args), run=run)
                if before.cancel:
                    msg = before.cancel if isinstance(before.cancel, str) else "Cancelled by hook"
                    call_seq.append({"name": name, "refused": True})
                    reply = {"refused": msg}
                else:
                    run_args = before.arguments
                    # ``secret_arguments`` ride only on the invocation: hooks
                    # after the call see the arguments without them.
                    secret = getattr(before, "secret_arguments", None)
                    invoke_args = {**run_args, **secret} if secret else run_args
                    raw, error, refused = await _perform(name, call_id, invoke_args, contexts)
                    after = await orchestrator.run_after_tool(
                        name, raw, error, tool_call_id=call_id, arguments=run_args, run=run
                    )
                    if error is None:
                        replaced = after.result if after.result is not None else raw
                        call_seq.append({"name": name, "refused": False})
                        reply = {"result": replaced if isinstance(replaced, str) else str(replaced)}
                    else:
                        call_seq.append({"name": name, "refused": True})
                        # An AdmissionError is the gate holding, not a bug —
                        # surface it as the catchable refusal.
                        reply = {"refused" if refused else "error": error}
            proc.stdin.write((json.dumps(reply) + "\n").encode())
            await proc.stdin.drain()

    async def _start(code: str) -> tuple[asyncio.subprocess.Process, SandboxedInterpreter | None]:
        """Start the interpreter with the program: in the sandbox, or as told."""
        args = ["-I", "-c", _HARNESS, json.dumps(code)]
        held: SandboxedInterpreter | None = None
        if sandbox is not None:
            # Preparing a box can block (a container is created), so off the loop.
            held = await asyncio.to_thread(sandbox.interpreter, args)
            argv, env = held.argv, None
        else:
            argv, env = [python or sys.executable, *args], _HOST_ENV
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
                # Its own process group, so the time limit can end everything
                # the program started and not only the interpreter.
                **own_group(),
            )
        except BaseException:
            if held is not None and held.close is not None:
                await asyncio.to_thread(held.close)
            raise
        return proc, held

    @tool(
        name="run_code",
        description=(
            "Run a Python program that can call your other tools in a loop "
            "without round-tripping each result through the conversation. "
            "Inside the program, call tools as tools.call('tool_name', "
            "arg=value); the return value is the tool's string result. A "
            "call a policy refuses raises ToolRefused — catch it if you can "
            "continue without that call. Set a variable named `result` to "
            "return a value; print() output is also returned. Use for "
            "multi-step tool workflows (loops, filtering large results, "
            "aggregation) where intermediate data does not need to be seen."
        ),
        labels={"code-exec"},
    )
    async def run_code(code: str) -> str:
        run, outer = _run_in_flight()
        proc, held = await _start(code)
        call_seq: list[dict[str, Any]] = []
        try:
            done = await asyncio.wait_for(
                _serve(proc, call_seq, run, _inner_context(outer)), timeout=timeout
            )
        except TimeoutError:
            return json.dumps({"error": f"code timed out after {timeout}s", "tool_calls": call_seq})
        finally:
            # However the run ended, nothing of it stays behind: the
            # interpreter, the processes it started, and the sandbox's box.
            if proc.returncode is None:
                end_process_tree(proc.pid)
            if held is not None and held.close is not None:
                await asyncio.to_thread(held.close)
            # The wait ends when the program's pipes close. It is bounded, so
            # a process that left the program's group and kept a pipe cannot
            # hold the result back.
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(proc.wait(), timeout=_REAP_SECONDS)
        out = {
            "stdout": (done.get("stdout") or "")[:_RESULT_CAP],
            "result": (done.get("result") or "")[:_RESULT_CAP] or None,
            "error": done.get("error"),
            "tool_calls": call_seq,
        }
        return json.dumps({k: v for k, v in out.items() if v})

    return run_code


__all__ = [
    "WHERE_THE_PROGRAM_RUNS",
    "RunLookup",
    "create_code_tool",
    "resolve_code_mode_sandbox",
]
