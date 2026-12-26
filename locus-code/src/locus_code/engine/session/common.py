# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Names the parts of a session share."""

from __future__ import annotations

import contextlib
import logging
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from locus.harness import KIND_READ

from locus_code.engine import background, connections
from locus_code.engine import commands as commands_mod
from locus_code.engine import goal as goal_mod
from locus_code.engine import login as login_mod
from locus_code.engine import sandbox as sandbox_mod
from locus_code.engine import tools as tools_mod
from locus_code.engine.answercheck.runs import Piece
from locus_code.engine.permissions import (
    PermissionGate,
)
from locus_code.engine.views import (
    Host,
    Question,
    Tokens,
    ToolView,
)
from locus_code.engine.workspace import (
    CALL,
    Call,
)

log = logging.getLogger("locus_code.session")


TITLE_MAX_CHARS = 120


#: Calls in a row that repeat an earlier call of the turn and return the same
#: thing, after which the turn is stopped. The SDK stops a step repeated back
#: to back and a cycle of up to three; a model going round a longer cycle of
#: reads learns nothing either, and would spend the whole step budget on it.
REPEATS_BEFORE_STOP = 16


#: Commands only a person runs: a scheduled prompt that names one is not sent,
#: and a loop is not started on one. They are the commands the engine answers
#: itself, without the model: moving the session, compacting it, its settings.
#: The list is the engine's own, so a command added there is covered here.
_PERSON_ONLY = commands_mod.ENGINE_HANDLED


BYPASS_WARNING = (
    "Every command, edit and tool call now runs without asking you first. Only the never-run "
    "list, your deny and ask rules and your hooks still stop a call. Shift+Tab leaves the mode."
)


def _harness_wrap(
    gate: PermissionGate, box: sandbox_mod.Sandbox | None = None
) -> Callable[[Any, Any], Any]:
    """The ``wrap`` of a harness: each tool behind ``gate``.

    A command also takes a description in plain words, which titles its row:
    the person watching should not have to read the command to follow along.
    With the sandbox ``box`` on, it can also ask to run outside it, and a
    command the sandbox stopped is told so in its result.
    """

    def wrap(tool: Any, spec: Any) -> Any:
        if tool.name == "bash":
            added: tuple[tools_mod.Extra, ...] = (tools_mod.EXPLAINED,)
            if box is None:
                tool = tools_mod.extend(tool, added)
            else:
                if box.on and box.policy.allow_unsandboxed:
                    added = (*added, tools_mod.UNSANDBOXED)
                tool = tools_mod.extend(
                    tool, added, around=_shell_call(box, gate), after=_stopped_by(box)
                )
        return gate.wrap(tool, spec)

    return wrap


def _wait_shell(gate: PermissionGate, backend: Any) -> Any:
    """The ``wait_shell`` tool for ``backend``, behind ``gate`` like every tool that reads.

    It returns what a background command printed. Through the gate a stored
    key is taken out of that, a deny rule refuses the call, and the call is
    on the record. A wait is the agent's own bookkeeping and never asks.
    """
    return gate.guard(
        background.make_wait_shell(backend),
        kind=KIND_READ,
        asset=lambda arguments: str(arguments.get("handle") or ""),
    )


def _background_handles(gate: PermissionGate) -> set[str]:
    """The background commands of the workspace ``gate`` decides for, by handle."""
    harness = gate.harness
    if harness is None:
        return set()
    try:
        return {str(job.handle) for job in harness.backend.list_background()}
    except Exception:
        return set()


def _shell_call(
    box: sandbox_mod.Sandbox, gate: PermissionGate
) -> Callable[[dict[str, Any]], contextlib.AbstractContextManager[Any]]:
    """The context one ``bash`` call runs in: whether it leaves the sandbox.

    The gate has put a call that asks to run outside to the person before it
    gets here. A command let out that is still running when the call returns
    was started in the background: the gate is told its handle, so that what
    is typed into it later is put to the person too.
    """

    @contextlib.contextmanager
    def around(values: dict[str, Any]) -> Any:
        outside = box.policy.allow_unsandboxed and sandbox_mod.asks_outside(values)
        let_out = bool(outside and box.on)
        before = _background_handles(gate) if let_out else set()
        token = CALL.set(Call(outside=outside))
        try:
            yield
        finally:
            CALL.reset(token)
            if let_out:
                gate.started_outside(_background_handles(gate) - before)

    return around


def _stopped_by(box: sandbox_mod.Sandbox) -> Callable[[dict[str, Any], Any], Any]:
    """Adds, to the result of a command that failed, what the sandbox stopped."""

    def after(values: dict[str, Any], result: Any) -> Any:
        call = CALL.get()
        wrapped = call.wrapped if call is not None else None
        if wrapped is None or not isinstance(result, str):
            return result
        status, _, output = result.partition("\n")
        code: int | None
        if status.startswith("exit "):
            try:
                code = int(status[5:].strip())
            except ValueError:
                return result
        elif status.startswith("timed out"):
            code = None
        else:
            return result
        note = box.explain(output, wrapped, exit_code=code)
        return f"{result}\n{note}" if note else result

    return after


@dataclass
class _Turn:
    """What a running turn has shown so far."""

    number: int
    message_no: int = 0
    #: Text streamed during the current model call.
    streamed: str = ""
    thought: str = ""
    #: What the model thought in this call after it had written text, and text
    #: that came after such a thought and is held back until the call ends: it
    #: may be the answer a second time (:mod:`~locus_code.engine.session.repeats`).
    afterthought: str = ""
    held: str = ""
    views: dict[str, ToolView] = field(default_factory=dict)
    running: set[str] = field(default_factory=set)
    #: Calls whose command was stopped because the person interrupted the turn.
    interrupted: set[str] = field(default_factory=set)
    tokens: Tokens = field(default_factory=Tokens)
    last_text: str = ""
    #: The last message as the model wrote it, with a second copy that was left out.
    last_whole: str = ""
    stop: str = "end_turn"
    error: str | None = None
    #: Calls the agent itself made this turn, each with what it returned.
    learned: set[str] = field(default_factory=set)
    #: How many calls in a row repeated one of those and got the same result.
    idle: int = 0
    #: The turn was stopped because of them.
    looped: bool = False
    #: The answer in the shape the caller asked for, once the agent delivered it.
    output: Any = None
    has_output: bool = False
    #: The last check of the session's goal in this turn, and how many sent the agent on.
    goal: goal_mod.Verdict | None = None
    goal_checks: int = 0
    #: The agent's own calls of this turn, each with what it returned, as the
    #: check of the answer reads them; and the answer that check has already seen.
    evidence: list[Piece] = field(default_factory=list)
    checked: str = ""
    #: What the person sent, as they typed it.
    asked: str = ""

    @property
    def message_id(self) -> str:
        return f"t{self.number}-m{self.message_no}"


def _as_arguments(schema: dict[str, Any]) -> dict[str, Any]:
    """``schema`` as it can be the parameters of a tool.

    The SDK passes a call's arguments as keywords next to a ``ctx`` of its own,
    so an answer with a property of that name cannot be called. Such a schema
    goes inside a ``value`` property, and the value is taken out again.
    """
    if schema.get("type") != "object" or "ctx" not in (schema.get("properties") or {}):
        return schema
    inner = {k: v for k, v in schema.items() if k not in ("$defs", "definitions")}
    boxed: dict[str, Any] = {
        "type": "object",
        "properties": {"value": inner},
        "required": ["value"],
        "additionalProperties": False,
    }
    for key in ("$defs", "definitions"):
        if key in schema:
            boxed[key] = schema[key]
    return boxed


class _HostPrompter:
    """The sign-in's questions, asked of the person through the session's host."""

    def __init__(self, host: Host) -> None:
        self._host = host

    async def _ask(self, question: Question, options: list[login_mod.Option]) -> str | None:
        answers = await self._host.ask("", [question])
        if not answers or not answers[0].strip():
            return None
        answer = answers[0]
        for option in options:
            if option.label == answer.strip():
                return option.value or option.label
        return answer

    @staticmethod
    def _shown(options: list[login_mod.Option]) -> list[dict[str, str]]:
        return [{"label": o.label, "description": o.description} for o in options]

    async def choose(
        self, question: str, options: list[login_mod.Option], *, header: str = ""
    ) -> str | None:
        return await self._ask(Question(question, header, False, self._shown(options)), options)

    async def text(
        self,
        question: str,
        *,
        header: str = "",
        secret: bool = False,
        options: list[login_mod.Option] | None = None,
    ) -> str | None:
        offered = options or []
        return await self._ask(
            Question(question, header, False, self._shown(offered), secret=secret), offered
        )

    async def say(self, text: str, *, problem: bool = False) -> None:
        await self._host.notice("warning" if problem else "info", text)


def _title(text: str) -> str:
    line = next((part.strip() for part in text.splitlines() if part.strip()), "")
    return line if len(line) <= 60 else line[:59] + "…"


def _relative(path: str, cwd: Path) -> str:
    if path.startswith("file://"):
        from urllib.parse import unquote, urlparse

        path = unquote(urlparse(path).path)
    candidate = Path(path)
    if candidate.is_absolute():
        with contextlib.suppress(ValueError):
            return candidate.resolve().relative_to(cwd.resolve()).as_posix()
        return str(candidate)
    return candidate.as_posix()


def _short(path: Path) -> str:
    """``path`` as a person writes it: ``~`` for their home folder."""
    try:
        return "~/" + path.relative_to(Path.home()).as_posix()
    except ValueError:
        return str(path)


def _many(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"


def _tokens(usage: dict[str, int]) -> Tokens:
    """A model call's usage as a tally.

    Providers count a cached prompt in two ways. OpenAI-style usage has it
    inside ``prompt_tokens`` and says how much of that was cached. Claude
    reports what it read from and wrote to the cache next to
    ``prompt_tokens``, which is then only the part that was not cached: the
    prompt is the three together.
    """

    def count(key: str) -> int:
        return int(usage.get(key, 0) or 0)

    read, written = count("cache_read_input_tokens"), count("cache_creation_input_tokens")
    return Tokens(
        input=count("prompt_tokens") + read + written,
        output=count("completion_tokens"),
        cached=count("cached_tokens") or read,
    )


#: A provider's own echo of the key it refused ("Incorrect API key provided: sk-…1234."),
#: which shows the key's first and last characters.
_ECHOED_KEY = re.compile(r"(Incorrect API key provided)\s*:\s*[^\s'\"]+")


def _error_text(exc: BaseException) -> str:
    """What went wrong, for the person and for the transcript: never with a key in it."""
    text = str(exc).strip() or type(exc).__name__
    # A provider may repeat the key it was sent, whole or in part.
    text = _ECHOED_KEY.sub(r"\1.", str(connections.scrub(text)))
    return text if len(text) <= 1200 else text[:1200] + "…"


def _plan_status(status: str) -> Any:
    return status if status in ("pending", "in_progress", "completed") else "pending"


def _view_dict(view: ToolView) -> dict[str, Any]:
    data = asdict(view)
    # A transcript is for showing again, not for redoing: keep it small.
    for diff in data.get("diffs", []):
        for key in ("old", "new"):
            value = diff.get(key)
            if isinstance(value, str) and len(value) > 200_000:
                diff[key] = value[:200_000]
    return data
