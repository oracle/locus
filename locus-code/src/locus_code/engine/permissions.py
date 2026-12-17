# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The gate every tool call passes: mode, rules, and the person.

One :class:`PermissionGate` per session. It wraps each tool once, when the
toolset is built, so there is no path from the model to a tool body that does
not go through :meth:`PermissionGate._call`.

A call is decided in this order, first match wins:

1. **The floor.** A command the SDK classifies as never-run (a recursive
   delete of the root, a download piped into a shell) is refused in every
   mode, whatever the rules say.
2. **A deny rule** refuses.
3. **The agent's own bookkeeping** runs: its task list, reading or stopping a
   command it started.
4. **Plan mode** refuses anything that changes a file or runs a command.
5. **An ask rule** asks, in every mode.
6. **An allow rule**, from the settings files or added during the session
   with "don't ask again", runs the call.
7. **The mode's default** for the kind of action: reads run; file changes ask
   unless the mode accepts edits; commands and fetches ask unless the mode is
   ``auto``.

Asking means a :class:`~locus_code.engine.views.PermissionRequest` to the
host, with the diff or the command. Every decision, with who made it, is
recorded on the session's hash-chained audit trail through
:func:`locus.control.admit`.
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import json
import threading
from collections.abc import Awaitable, Callable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import urlparse

from locus.control import (
    VERDICT_POLICY,
    AdmissionError,
    AuditTrail,
    PermissionRules,
    admit,
    parse_command,
    resolve_action,
    verdict_action,
)
from locus.harness import KIND_EXEC, KIND_NETWORK, KIND_READ, KIND_WRITE, classify_command
from locus.tools.context import current_tool_context

from locus_code.engine import render
from locus_code.engine.views import (
    Diff,
    Host,
    PermissionOption,
    PermissionReply,
    PermissionRequest,
    ToolView,
)

if TYPE_CHECKING:
    from locus.harness import Harness
    from locus.tools.decorator import Tool

Outcome = Literal["allow", "ask", "deny"]

#: The id of the tool call running in this task or thread. The harness reports
#: file changes from a worker thread; this is how a change finds its call.
CURRENT_CALL: ContextVar[str | None] = ContextVar("locus_code_current_call", default=None)

FILE_TOOLS = frozenset({"edit", "multi_edit", "write", "apply_patch", "notebook_edit"})
#: Tools whose path is matched by ``Read(...)`` rules.
READ_TOOLS = frozenset({"read", "ls", "glob", "grep"})
#: Tools that act only on what the agent itself keeps or started: its task
#: list, the output of its own commands, stopping one of them. They never ask.
OWN_TOOLS = frozenset({"todo_write", "todo_read", "bash_output", "kill_shell", "fetch_tool_result"})

#: Commands with subcommands: "don't ask again" covers the subcommand
#: (``git status``), not the whole program.
_SUBCOMMAND_PROGRAMS = frozenset(
    {
        "git", "npm", "pnpm", "yarn", "bun", "npx", "cargo", "go", "docker", "kubectl", "uv",
        "pip", "pip3", "poetry", "make", "gradle", "mvn", "dotnet", "gh", "brew", "apt",
        "terraform", "helm", "oci", "rustup", "conda", "deno", "nx", "turbo", "just",
    }
)  # fmt: skip

#: Programs that run whatever they are handed. "Don't ask again" for one of
#: these covers the exact command line only, never the program.
_NO_PREFIX_PROGRAMS = frozenset(
    {
        "rm", "sudo", "su", "sh", "bash", "zsh", "fish", "python", "python3", "node", "ruby",
        "perl", "php", "curl", "wget", "ssh", "scp", "rsync", "eval", "exec", "xargs", "env",
        "dd", "chmod", "chown", "mv", "cp", "kill", "pkill", "killall", "nc", "ncat", "osascript",
        "powershell", "pwsh", "find", "awk", "sed", "tee", "source", ".",
    }
)  # fmt: skip

PLAN_REFUSAL = (
    "Refused: plan mode is on, so nothing is changed or run yet. Keep researching with the "
    "read-only tools. When the plan is ready, call exit_plan_mode with it and wait for the "
    "user's answer."
)
STOPPED_REFUSAL = "Not run: the user stopped the turn before this call started."


@dataclass(frozen=True)
class Pending:
    """A call, as the gate weighs it."""

    tool: str
    arguments: dict[str, Any]
    kind: str
    tags: frozenset[str] = frozenset()
    asset: str = ""
    #: Why the SDK flagged the command, when it did.
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class Decision:
    outcome: Outcome
    reason: str
    #: The rule that decided, as written in the settings.
    rule: str | None = None
    #: Which step decided: ``floor``, ``rule``, ``plan``, ``session``, ``mode``.
    by: str = "mode"


@dataclass
class CallRecord:
    """What the gate knows about one call, for the session to show."""

    decision: str = ""
    refused: bool = False
    #: A short label when refused: ``Declined``, ``Denied by rule``.
    label: str = ""
    diffs: list[Diff] = field(default_factory=list)


def _rule_text(match: Any) -> str:
    rule = match.rule
    return f"{rule.tool}({rule.specifier})" if rule.specifier else str(rule.tool)


def always_rule_for_command(command: str) -> tuple[str, str]:
    """The allow rule "don't ask again" adds for ``command``, and how to say it.

    A single simple command gets a prefix rule: its program, plus the
    subcommand for programs that have them. A compound line, one with a
    substitution, or a program that runs arbitrary input gets a rule for the
    exact line only.
    """
    exact = (f"Bash({command})", "this exact command")
    parsed = parse_command(command)
    if not parsed.parsed or parsed.has_substitution or len(parsed.commands) != 1:
        return exact
    simple = parsed.commands[0]
    argv = list(simple.argv)
    if not argv or simple.redirects or simple.wrappers:
        return exact
    program = argv[0]
    if "/" in program or program in _NO_PREFIX_PROGRAMS or "=" in program:
        return exact
    if program in _SUBCOMMAND_PROGRAMS:
        if len(argv) < 2 or argv[1].startswith("-"):
            return exact
        prefix = f"{program} {argv[1]}"
        # ``npm run build`` and ``uv run pytest`` name what runs one word later.
        if argv[1] in ("run", "exec", "x") and len(argv) > 2 and not argv[2].startswith("-"):
            prefix = f"{prefix} {argv[2]}"
        return f"Bash({prefix}:*)", f"{prefix} commands"
    return f"Bash({program}:*)", f"{program} commands"


class PermissionGate:
    """Decides, asks, records, and only then runs."""

    def __init__(
        self,
        *,
        cwd: Path,
        mode: str,
        rules: PermissionRules,
        host: Host,
        trail: AuditTrail,
        environment: str = "local",
        on_mode: Callable[[str], Awaitable[None]] | None = None,
        on_stop: Callable[[], None] | None = None,
    ) -> None:
        self.cwd = cwd
        self.mode = mode
        self.rules = rules
        self.host = host
        self.trail = trail
        self.environment = environment
        self.harness: Harness | None = None
        self._on_mode = on_mode
        self._on_stop = on_stop
        self._session_allow: list[str] = []
        self._session_rules = PermissionRules.from_settings({}, source="session", root=cwd)
        self._prompt = asyncio.Lock()
        self._lock = threading.Lock()
        self._records: dict[str, CallRecord] = {}
        #: What a PreToolUse hook said about a call that is about to arrive.
        self._hooked: dict[tuple[str, str], tuple[str, str]] = {}
        #: Set when the person declines without a reason: the turn is over, and
        #: calls still queued in the same step are not offered.
        self.halted = False

    # ----------------------------------------------------------- records --

    def record(self, call_id: str) -> CallRecord:
        with self._lock:
            return self._records.setdefault(call_id, CallRecord())

    def take(self, call_id: str) -> CallRecord:
        """The record of a finished call; it is forgotten once taken."""
        with self._lock:
            return self._records.pop(call_id, CallRecord())

    def on_change(self, change: Any) -> None:
        """The harness's ``on_change`` hook: a file was written. Thread-safe."""
        call_id = CURRENT_CALL.get()
        if call_id is None:
            context = current_tool_context()
            call_id = getattr(context, "tool_call_id", None) if context else None
        if call_id is None:
            return
        self.record(call_id).diffs.append(
            Diff(path=str(change.path), old=change.before, new=change.after or "")
        )

    def start_turn(self) -> None:
        self.halted = False
        self._hooked.clear()

    @staticmethod
    def _hook_key(tool: str, arguments: Mapping[str, Any]) -> tuple[str, str]:
        try:
            return tool, json.dumps(arguments, sort_keys=True, default=str)
        except (TypeError, ValueError):
            return tool, repr(arguments)

    def hook_decision(
        self, tool: str, arguments: dict[str, Any], decision: str, reason: str
    ) -> None:
        """A ``PreToolUse`` hook answered ``allow`` or ``ask`` for an upcoming call."""
        if decision in ("allow", "ask"):
            self._hooked[self._hook_key(tool, arguments)] = (decision, reason)

    # ------------------------------------------------------------- rules --

    @property
    def session_rules(self) -> list[str]:
        return list(self._session_allow)

    def allow_for_session(self, rule: str) -> None:
        if rule in self._session_allow:
            return
        self._session_allow.append(rule)
        self._session_rules = PermissionRules.from_settings(
            {"allow": self._session_allow}, source="session", root=self.cwd
        )

    def _match(self, rules: PermissionRules, call: Pending) -> Any:
        """The rule in ``rules`` that decides ``call``, or ``None``."""
        tool, args = call.tool, call.arguments
        if tool == "bash":
            return rules.match("bash", command=str(args.get("command", "")))
        if tool in READ_TOOLS:
            return rules.match("read", path=str(args.get("path") or "."))
        if tool == "apply_patch":
            # A patch names several files; the strictest answer among them holds.
            paths = render.patch_paths(str(args.get("input", "")))
            matches = [rules.match("edit", path=p) for p in paths]
            for wanted in ("deny", "ask"):
                for m in matches:
                    if m is not None and m.outcome == wanted:
                        return m
            if matches and all(m is not None and m.outcome == "allow" for m in matches):
                return matches[0]
            return None
        if tool in FILE_TOOLS:
            return rules.match(tool, path=str(args.get("path", "")))
        if tool == "web_fetch":
            return rules.match("web_fetch", url=str(args.get("url", "")))
        return rules.match(tool)

    def decide(self, call: Pending) -> Decision:
        """What happens to ``call``. Pure: asks nobody, records nothing."""
        if "exec:never" in call.tags:
            why = ", ".join(call.reasons) or "it is on the never-run list"
            return Decision("deny", f"this command is never run ({why})", by="floor")
        match = self._match(self.rules, call)
        if match is not None and match.outcome == "deny":
            return Decision("deny", "a permission rule denies it", _rule_text(match), by="rule")
        if call.tool in OWN_TOOLS:
            return Decision("allow", "the agent's own bookkeeping")
        if self.mode == "plan" and call.kind in (KIND_WRITE, KIND_EXEC):
            return Decision("deny", "plan mode is on", by="plan")
        if match is not None and match.outcome == "ask":
            return Decision("ask", "a permission rule asks for it", _rule_text(match), by="rule")
        hooked = self._hooked.get(self._hook_key(call.tool, call.arguments))
        if hooked is not None:
            # A hook is the person's own program speaking: its "ask" is a rule
            # to ask, and its "allow" is their answer given in advance.
            said, why = hooked
            return Decision(
                "ask" if said == "ask" else "allow",
                why or f"a hook said {said}",
                by="rule" if said == "ask" else "hook",
            )
        if match is not None and match.outcome == "allow":
            return Decision("allow", "a permission rule allows it", _rule_text(match), by="rule")
        session = self._match(self._session_rules, call)
        if session is not None and session.outcome == "allow":
            return Decision(
                "allow", "allowed earlier in this session", _rule_text(session), by="session"
            )
        return self._mode_default(call)

    def _mode_default(self, call: Pending) -> Decision:
        if call.kind == KIND_READ:
            return Decision("allow", "reads run")
        if self.mode == "auto":
            return Decision("allow", "auto mode")
        if call.kind == KIND_WRITE:
            if self.mode == "accept-edits":
                return Decision("allow", "the mode accepts edits")
            return Decision("ask", "changes a file")
        if call.kind == KIND_EXEC:
            return Decision("ask", "runs a command")
        if call.kind == KIND_NETWORK:
            return Decision("ask", "fetches from the network")
        return Decision("ask", "runs a tool that was not reviewed")

    # ---------------------------------------------------------- wrapping --

    def wrap(self, tool: Tool, spec: Any) -> Tool:
        """The ``wrap`` of :func:`locus.harness.build_harness`.

        ``spec`` is how the harness labels a call to this tool: an
        :class:`~locus.control.Action`, or a function of the call that
        returns one.
        """

        def describe(arguments: dict[str, Any]) -> Pending:
            action = resolve_action(spec, tool.name, arguments)
            reasons: tuple[str, ...] = ()
            if tool.name == "bash":
                reasons = tuple(classify_command(str(arguments.get("command", ""))).reasons)
            return Pending(
                tool=tool.name,
                arguments=arguments,
                kind=str(action.kind),
                tags=frozenset(action.tags),
                asset=str(action.asset),
                reasons=reasons,
            )

        return self._gated(tool, describe)

    def guard(self, tool: Tool, *, kind: str, asset: Callable[[dict[str, Any]], str]) -> Tool:
        """Gate a tool that is not the harness's: a fetch, an MCP tool."""

        def describe(arguments: dict[str, Any]) -> Pending:
            return Pending(tool=tool.name, arguments=arguments, kind=kind, asset=asset(arguments))

        return self._gated(tool, describe)

    def _gated(self, tool: Tool, describe: Callable[[dict[str, Any]], Pending]) -> Tool:
        inner = tool.fn
        signature = inspect.signature(inner)
        context_names = [name for name in signature.parameters if name in ("ctx", "context")]

        async def gated(**kwargs: Any) -> Any:
            context = next((kwargs[n] for n in context_names if kwargs.get(n) is not None), None)
            if context is None:
                context = current_tool_context()
            call_id = getattr(context, "tool_call_id", None) or f"call-{id(kwargs):x}"
            arguments = {k: v for k, v in kwargs.items() if k not in context_names}

            async def perform() -> Any:
                token = CURRENT_CALL.set(call_id)
                try:
                    if inspect.iscoroutinefunction(inner):
                        return await inner(**kwargs)
                    # A tool body that blocks (a command, a large read) must not
                    # block the loop that hears "stop".
                    result = await asyncio.to_thread(inner, **kwargs)
                    return await result if inspect.isawaitable(result) else result
                finally:
                    CURRENT_CALL.reset(token)

            return await self._call(describe(arguments), call_id, perform)

        # ``Tool.execute`` reads the signature to coerce argument types and to
        # hand over the tool context, so the wrapper presents the original's.
        gated.__signature__ = signature  # type: ignore[attr-defined]
        gated.__name__ = getattr(inner, "__name__", tool.name)
        gated.__doc__ = getattr(inner, "__doc__", None)
        return tool.model_copy(update={"fn": gated})

    # ------------------------------------------------------------ a call --

    async def _call(
        self, call: Pending, call_id: str, perform: Callable[[], Awaitable[Any]]
    ) -> Any:
        record = self.record(call_id)
        if self.halted:
            record.refused, record.label = True, "Not run"
            return STOPPED_REFUSAL
        decision = self.decide(call)
        if decision.outcome == "allow":
            record.decision = decision.reason
            return await self._admit(call, "allow", perform, decision)
        if decision.outcome == "deny":
            record.refused = True
            record.label = "Plan mode" if decision.by == "plan" else "Denied"
            return await self._refuse(call, decision)

        # It needs a person. One question at a time, and the answer to the
        # previous one may have settled this one.
        async with self._prompt:
            if self.halted:
                record.refused, record.label = True, "Not run"
                return STOPPED_REFUSAL
            decision = self.decide(call)
            if decision.outcome == "allow":
                record.decision = decision.reason
                return await self._admit(call, "allow", perform, decision)
            if decision.outcome == "deny":
                record.refused, record.label = True, "Denied"
                return await self._refuse(call, decision)
            if not self.host.can_approve:
                record.refused, record.label = True, "Needs approval"
                await self._hold(call, decision, "nobody is attending this run")
                return (
                    f"Refused: this call needs the user's approval ({decision.reason}) and nobody "
                    "is attending this run. Do not retry it. Say what you could not do and why."
                )
            request, refusal = self._request(call, call_id, decision)
            if request is None:
                # The tool itself would refuse (an edit to a file not read yet):
                # say so without bothering the person.
                record.refused, record.label = True, "Refused"
                return refusal
            reply = await self.host.permission(request)
            return await self._answered(call, record, decision, request, reply, perform)

    async def _answered(
        self,
        call: Pending,
        record: CallRecord,
        decision: Decision,
        request: PermissionRequest,
        reply: PermissionReply,
        perform: Callable[[], Awaitable[Any]],
    ) -> Any:
        chosen = next((o for o in request.options if o.id == reply.option), None)
        if chosen is not None and chosen.kind in ("allow_once", "allow_always"):
            if chosen.kind == "allow_always":
                await self._remember(call, request)
            record.decision = "approved by the user"
            return await self._admit(call, "ask", perform, decision, approved_by="user")
        record.refused, record.label = True, "Declined"
        feedback = (reply.feedback or "").strip()
        await self._hold(
            call, decision, "the user declined" + (": " + feedback if feedback else "")
        )
        if feedback:
            return (
                "The user declined this call and said:\n"
                f"{feedback}\n"
                "Follow that instead of retrying the same call."
            )
        # No reason given: stop and let them say what they want.
        self.halted = True
        if self._on_stop is not None:
            self._on_stop()
        return (
            "The user declined this call. Stop here: do not retry it or try another way. "
            "Wait for the user to say what they want."
        )

    async def _remember(self, call: Pending, request: PermissionRequest) -> None:
        """Apply a "don't ask again" answer."""
        if call.tool in FILE_TOOLS:
            if self.mode == "default" and self._on_mode is not None:
                await self._on_mode("accept-edits")
            return
        if request.rule:
            self.allow_for_session(request.rule)

    # ----------------------------------------------------------- request --

    def _request(
        self, call: Pending, call_id: str, decision: Decision
    ) -> tuple[PermissionRequest | None, str]:
        """The question to put to the person, or the reason there is none to put."""
        view = render.view_for(call_id, call.tool, call.arguments, str(self.cwd))
        view.status = "pending"
        rule: str | None = None
        always: str | None = None

        if call.tool in FILE_TOOLS:
            diffs, refusal = self._planned(call)
            if refusal is not None:
                return None, refusal
            view.diffs = diffs
            always = "Yes, and accept edits for the rest of this session"
        elif call.tool == "bash":
            command = str(call.arguments.get("command", ""))
            view.text = command
            rule, label = always_rule_for_command(command)
            always = f"Yes, and don't ask again for {label} in this session"
        elif call.tool == "web_fetch":
            url = str(call.arguments.get("url", ""))
            view.text = url
            host = urlparse(url).hostname or ""
            if host:
                rule = f"WebFetch(domain:{host})"
                always = f"Yes, and don't ask again for {host} in this session"
        else:
            view.text = json.dumps(call.arguments, indent=2, default=str)
            rule = call.tool
            always = (
                f"Yes, and don't ask again for {render.display_name(call.tool)} in this session"
            )

        options = [PermissionOption("allow_once", "allow_once", "Yes")]
        # A rule that says "ask" means ask every time: no shortcut around it.
        if always is not None and decision.by != "rule":
            options.append(PermissionOption("allow_always", "allow_always", always))
        options.append(
            PermissionOption(
                "reject_once", "reject_once", "No, and tell the agent what to do instead"
            )
        )
        return PermissionRequest(view=view, options=options, reason=decision.reason, rule=rule), ""

    def _planned(self, call: Pending) -> tuple[list[Diff], str | None]:
        """The change a file tool would make, or why it would be refused."""
        if self.harness is None:
            return [], None
        from locus.harness.tools import PLANNERS

        planner = PLANNERS.get(call.tool)
        if planner is None:
            return [], None
        try:
            plan = planner(self.harness.context, **call.arguments)
        except TypeError as exc:
            return [], f"Error: {call.tool} was called with the wrong arguments: {exc}"
        except Exception as exc:
            return [], f"Error: {exc}"
        if isinstance(plan, str):
            return [], plan
        return [Diff(path=str(c.path), old=c.before, new=c.after or "") for c in plan.changes], None

    # ------------------------------------------------------------- audit --

    def _action(self, call: Pending, outcome: str) -> Any:
        return verdict_action(
            call.tool,
            outcome,
            asset=call.asset[:500],
            kind=call.kind,
            environment=self.environment,
        )

    def _context(self, decision: Decision) -> Mapping[str, Any]:
        context: dict[str, Any] = {"mode": self.mode, "decided_by": decision.by}
        if decision.rule:
            context["rule"] = decision.rule
        return context

    async def _admit(
        self,
        call: Pending,
        outcome: str,
        perform: Callable[[], Awaitable[Any]],
        decision: Decision,
        approved_by: str | None = None,
    ) -> Any:
        return await admit(
            self._action(call, outcome),
            perform,
            policy=VERDICT_POLICY,
            trail=self.trail,
            approved_by=approved_by,
            context=self._context(decision),
        )

    async def _never(self) -> Any:  # pragma: no cover - admit refuses before calling it
        raise AssertionError("a refused call was performed")

    async def _refuse(self, call: Pending, decision: Decision) -> str:
        """Record a denial and word it for the model."""
        # ``admit`` writes the refusal on the trail and raises; the raise is expected.
        with contextlib.suppress(AdmissionError):
            await admit(
                self._action(call, "deny"),
                self._never,
                policy=VERDICT_POLICY,
                trail=self.trail,
                context=self._context(decision),
            )
        if decision.by == "plan":
            return PLAN_REFUSAL
        rule = f" ({decision.rule})" if decision.rule else ""
        return (
            f"Refused: {decision.reason}{rule}. Do not retry it or look for another way to do "
            "the same thing. If the task cannot be done without it, tell the user."
        )

    async def _hold(self, call: Pending, decision: Decision, why: str) -> None:
        """Record a call that needed a person and did not get a yes."""
        with contextlib.suppress(AdmissionError):
            await admit(
                self._action(call, "ask"),
                self._never,
                policy=VERDICT_POLICY,
                trail=self.trail,
                context={**self._context(decision), "answer": why},
            )


def plan_view(call_id: str, plan: str) -> ToolView:
    """The view of an ``exit_plan_mode`` call: the plan, for the person to judge."""
    return ToolView(
        id=call_id,
        tool="exit_plan_mode",
        title="Ready to code?",
        kind="switch_mode",
        status="pending",
        raw_input={"plan": plan},
        text=plan,
    )
