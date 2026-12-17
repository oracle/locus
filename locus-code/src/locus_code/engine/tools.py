# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The tools Locus Code adds to the SDK's coding harness.

The harness brings the file, search, shell and task-list tools. These are the
ones that need a person or a session: asking a question, presenting a plan,
fetching a page through the gate, and delegating to a subagent.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from locus.agent import AgentSpec, load_agent_specs, task_tool
from locus.harness import KIND_NETWORK
from locus.tools import tool
from locus.tools.context import ToolContext, current_tool_context
from pydantic import BaseModel, Field

from locus_code.engine.permissions import PermissionGate, plan_view
from locus_code.engine.settings import home
from locus_code.engine.views import (
    Host,
    PermissionOption,
    PermissionRequest,
    Question,
)

if TYPE_CHECKING:
    from locus.tools.decorator import Tool

#: Tool names that only make sense for the agent the person is talking to.
MAIN_ONLY = ("ask_user", "exit_plan_mode", "task")

FETCH_CHARS = 40_000


class Services(Protocol):
    """What these tools need from the session they belong to."""

    host: Host
    gate: PermissionGate

    @property
    def mode(self) -> str: ...

    async def set_mode(self, mode: str) -> None: ...

    def stop_turn(self) -> None: ...


def _call_id(ctx: ToolContext | None, fallback: str) -> str:
    context = ctx or current_tool_context()
    return getattr(context, "tool_call_id", None) or fallback


# ---------------------------------------------------------------- ask_user --


class AnswerOption(BaseModel):
    """One suggested answer."""

    label: str = Field(description="The answer, in a few words.")
    description: str = Field(default="", description="What choosing it means.")


class AskedQuestion(BaseModel):
    """One question for the user."""

    question: str = Field(description="The full question, ending with a question mark.")
    header: str = Field(default="", description="A label of one or two words.")
    options: list[AnswerOption] = Field(
        default_factory=list, description="Two to four suggested answers."
    )
    multi_select: bool = Field(default=False, description="Whether several answers may be chosen.")


def make_ask_user(services: Services) -> Tool:
    """The ``ask_user`` tool: a question to the person, with suggested answers."""

    async def ask_user(questions: list[AskedQuestion], ctx: ToolContext | None = None) -> str:
        """Ask the user one to four questions and wait for the answers.

        Use it when the next step depends on a decision that is the user's to
        make and that you cannot settle from the request or the code: which of
        two designs, which library, whether to keep a behaviour. Do not use it
        for things you can look up, or to ask whether to continue.

        The user can always type their own answer instead of choosing one.

        Args:
            questions: The questions. Each has the question text, a short
                header, and two to four suggested answers.
        """
        parsed: list[Question] = []
        for item in questions[:4]:
            q = item if isinstance(item, AskedQuestion) else AskedQuestion.model_validate(item)
            parsed.append(
                Question(
                    question=q.question,
                    header=q.header,
                    multi_select=q.multi_select,
                    options=[{"label": o.label, "description": o.description} for o in q.options],
                )
            )
        if not parsed:
            return "Error: no question was given."
        answers = await services.host.ask(_call_id(ctx, "ask_user"), parsed)
        if answers is None:
            services.stop_turn()
            return (
                "The user dismissed the question without answering. Stop here and wait for "
                "them to say what they want."
            )
        lines = [f"- {question}\n  Answer: {answer}" for question, answer in answers.items()]
        return "The user answered:\n" + "\n".join(lines)

    return tool(name="ask_user", read_only=True)(ask_user)


# ---------------------------------------------------------- exit_plan_mode --


def make_exit_plan_mode(services: Services) -> Tool:
    """The ``exit_plan_mode`` tool: present the plan and ask to start."""

    async def exit_plan_mode(plan: str, ctx: ToolContext | None = None) -> str:
        """Present your plan to the user and ask to start the work.

        Call it in plan mode once you know how you would do the task. The
        user sees the plan and approves it, or says what to change.

        Args:
            plan: The plan, in Markdown: the files to change, what changes in
                each, and how you will verify the result. Concrete and short.
        """
        if services.mode != "plan":
            return "Plan mode is not on, so there is nothing to approve. Carry on with the work."
        if not services.host.can_approve:
            return (
                "Nobody is attending this run to approve the plan, so nothing may be changed. "
                "Give the plan as your final answer."
            )
        call_id = _call_id(ctx, "exit_plan_mode")
        request = PermissionRequest(
            view=plan_view(call_id, plan),
            options=[
                PermissionOption("plan_accept_edits", "allow_always", "Yes, and accept edits"),
                PermissionOption("plan_default", "allow_once", "Yes, and ask before each change"),
                PermissionOption(
                    "plan_keep", "reject_once", "No, keep planning and say what to change"
                ),
            ],
            reason="the plan is ready",
        )
        reply = await services.host.permission(request)
        if reply.option == "plan_accept_edits":
            await services.set_mode("accept-edits")
            return (
                "The user approved the plan. Plan mode is off and file edits no longer ask. "
                "Carry out the plan now."
            )
        if reply.option == "plan_default":
            await services.set_mode("default")
            return (
                "The user approved the plan. Plan mode is off; changes ask first. "
                "Carry out the plan now."
            )
        feedback = (reply.feedback or "").strip()
        if feedback:
            return (
                "The user did not approve the plan and said:\n"
                f"{feedback}\n"
                "Plan mode is still on. Revise the plan and call exit_plan_mode again."
            )
        services.stop_turn()
        return (
            "The user did not approve the plan. Plan mode is still on. Stop here and wait for "
            "them to say what to change."
        )

    return tool(name="exit_plan_mode", read_only=True)(exit_plan_mode)


# --------------------------------------------------------------- web_fetch --


def make_web_fetch(gate: PermissionGate) -> Tool:
    """The ``web_fetch`` tool: one page as text, through the gate."""

    async def web_fetch(url: str) -> str:
        """Fetch a web page and return its text.

        For documentation, a changelog, an issue the user linked. The page is
        returned as plain text and cut when it is long. Addresses on a private
        network are refused.

        Args:
            url: The page's full address, starting with https://.
        """
        from locus.providers.web_fetch import HTTPXWebFetcher

        try:
            page = await HTTPXWebFetcher(timeout_seconds=20, block_private=True).fetch(
                url, max_chars=FETCH_CHARS
            )
        except Exception as exc:
            return f"Error: could not fetch {url}: {exc}"
        head = f"{page.title}\n{page.url} (HTTP {page.status})\n\n" if page.title else ""
        cut = "\n\n[the page is longer; this is its beginning]" if page.truncated else ""
        return f"{head}{page.text}{cut}"

    made = tool(name="web_fetch", read_only=True)(web_fetch)
    return gate.guard(
        made, kind=KIND_NETWORK, asset=lambda arguments: str(arguments.get("url", ""))
    )


# -------------------------------------------------------------------- task --

EXPLORE = AgentSpec(
    name="explore",
    description=(
        "Read-only research across the codebase: finding files, searching code, working out "
        "how something is built. Cannot change anything. Give it a specific question."
    ),
    prompt=(
        "You are a research subagent of a coding agent. Answer the question you are given by "
        "searching and reading the workspace. You cannot change files or run commands. Be "
        "thorough in the search and brief in the report: findings first, each with its "
        "`path:line`, and nothing you did not verify by reading."
    ),
    tools=("read", "ls", "glob", "grep"),
    mode="subagent",
)

GENERAL = AgentSpec(
    name="general",
    description=(
        "A self-contained sub-task with several steps, using the same tools as you. Give it "
        "everything it needs to know: it does not see this conversation."
    ),
    prompt=(
        "You are a subagent of a coding agent, given one self-contained task. Do it "
        "completely with the tools you have, verify the result, and report what you did and "
        "what you found in a few lines. You cannot ask the user questions."
    ),
    disallowed_tools=MAIN_ONLY,
    mode="subagent",
)


def agent_dirs(cwd: Path) -> list[Path]:
    """Where user-defined subagents live, most general first."""
    return [home() / "agents", cwd / ".locus" / "agents"]


def subagent_specs(
    cwd: Path,
    problems: list[str],
    *,
    trusted: bool = True,
    withheld: list[str] | None = None,
) -> list[AgentSpec]:
    """The built-in subagent types and any the user or project defines.

    An agent file narrows what a subagent may do and never widens it, so a
    project's files load whether or not the folder is trusted. The one
    setting that reaches outside the workspace is ``model``: it decides which
    provider receives the code. In a folder that is not trusted it is left
    out, the subagent runs on the session's model, and ``withheld`` says so.
    """
    specs: dict[str, AgentSpec] = {EXPLORE.name: EXPLORE, GENERAL.name: GENERAL}
    project_dir = cwd / ".locus" / "agents"
    sources = [d for d in agent_dirs(cwd) if d.is_dir()]
    if sources:
        try:
            loaded = load_agent_specs(
                sources, on_error=lambda path, exc: problems.append(f"{path}: {exc}")
            )
        except Exception as exc:
            problems.append(f"subagents: {exc}")
            loaded = {}
        held = 0
        for spec in loaded.values():
            if spec.mode == "primary":
                continue
            from_project = bool(spec.source) and (
                Path(str(spec.source)).resolve().parent == project_dir.resolve()
            )
            if spec.model and from_project and not trusted:
                spec = spec.model_copy(update={"model": None})
                held += 1
            specs[spec.name] = spec
        if held and withheld is not None:
            note = f".locus/agents: the model of {held} subagent(s)"
            if note not in withheld:
                withheld.append(note)
    return list(specs.values())


def make_task(
    *,
    specs: list[AgentSpec],
    pool: Callable[[], list[Tool]],
    model: Any,
    resolve_model: Callable[[str], Any] | None = None,
    agent_kwargs: dict[str, Any] | None = None,
) -> Tool:
    """The ``task`` tool: hand a sub-task to a subagent with its own context."""
    return task_tool(
        specs,
        tools=pool,
        model=model,
        resolve_model=resolve_model,
        max_depth=1,
        max_iterations=40,
        default_type="general",
        agent_kwargs=agent_kwargs or {},
    )


StopTurn = Callable[[], None]
SetMode = Callable[[str], Awaitable[None]]
