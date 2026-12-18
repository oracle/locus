# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The tools Locus Code adds to the SDK's coding harness.

The harness brings the file, search, shell and task-list tools. These are the
ones that need a person or a session: asking a question, presenting a plan,
fetching a page through the gate, delegating to a subagent, and reading the
files a skill comes with.
"""

from __future__ import annotations

import contextlib
import copy
import inspect
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from locus.agent import AgentSpec, load_agent_specs, task_tool
from locus.harness import KIND_NETWORK, KIND_READ
from locus.tools import tool
from locus.tools.context import ToolContext, current_tool_context
from pydantic import BaseModel, Field

from locus_code.engine import effort as effort_mod
from locus_code.engine import sandbox
from locus_code.engine.knowledge import LocusDocs, about_locus, window
from locus_code.engine.permissions import PermissionGate, plan_view
from locus_code.engine.settings import home
from locus_code.engine.views import (
    Host,
    PermissionOption,
    PermissionRequest,
    Question,
)
from locus_code.engine.websearch import SearchError, WebSearch

if TYPE_CHECKING:
    from locus.tools.decorator import Tool

#: Tool names that only make sense for the agent the person is talking to.
MAIN_ONLY = (
    "ask_user",
    "enter_plan_mode",
    "exit_plan_mode",
    "task",
    "list_agents",
    "drop_tool_result",
    "team",
    "run_workflow",
)

FETCH_CHARS = 40_000

#: The most ``skill_file`` returns in one call: lines, then characters.
SKILL_FILE_LINES = 1_000
SKILL_FILE_CHARS = 60_000
SKILL_FILES_LISTED = 40
SKILL_SEARCH_HITS = 60
SKILL_SEARCH_WIDTH = 200
#: The files a search reads: text, not compiled or packed files.
SKILL_TEXT_SUFFIXES = frozenset(
    {
        "", ".py", ".pyi", ".md", ".txt", ".rst", ".json", ".yaml", ".yml", ".toml", ".cfg",
        ".ini", ".j2", ".jinja", ".html", ".css", ".js", ".ts", ".sh", ".sql", ".csv",
    }
)  # fmt: skip


class Services(Protocol):
    """What these tools need from the session they belong to."""

    host: Host
    gate: PermissionGate

    @property
    def mode(self) -> str: ...

    async def set_mode(self, mode: str) -> None: ...

    def stop_turn(self) -> None: ...

    def ask_later(self, call_id: str, questions: list[Question]) -> str:
        """Put ``questions`` to the person without waiting. What the agent is told."""
        ...


def _call_id(ctx: ToolContext | None, fallback: str) -> str:
    context = ctx or current_tool_context()
    return getattr(context, "tool_call_id", None) or fallback


# ------------------------------------------------------------ tool schemas --

_DEFINITIONS = ("$defs", "definitions")
_NAMED_SCHEMAS = ("properties", "patternProperties")
_LITERALS = ("default", "const", "enum", "examples")


def inline_refs(schema: Any) -> Any:
    """A JSON Schema with each local ``$ref`` replaced by the schema it names.

    A tool whose argument is a nested model describes it with ``$defs`` and
    ``$ref``. Some model APIs refuse both in a function declaration, and the
    whole request fails with them. A reference that names nothing, or that
    names itself, becomes a plain object.
    """
    return _inline(schema, {}, ())


def _inline(schema: Any, known: dict[str, Any], open_refs: tuple[str, ...]) -> Any:
    if isinstance(schema, list):
        return [_inline(item, known, open_refs) for item in schema]
    if not isinstance(schema, dict):
        return schema
    scope = dict(known)
    for key in _DEFINITIONS:
        found = schema.get(key)
        if isinstance(found, dict):
            scope.update({f"#/{key}/{name}": body for name, body in found.items()})
    out: dict[str, Any] = {}
    for key, value in schema.items():
        if key == "$ref" or key in _DEFINITIONS:
            continue
        if key in _LITERALS:
            out[key] = value
        elif key in _NAMED_SCHEMAS and isinstance(value, dict):
            out[key] = {name: _inline(body, scope, open_refs) for name, body in value.items()}
        else:
            out[key] = _inline(value, scope, open_refs)
    ref = schema.get("$ref")
    if isinstance(ref, str):
        target = scope.get(ref)
        if target is None or ref in open_refs:
            named: Any = {"type": "object"}
        else:
            named = _inline(target, scope, (*open_refs, ref))
        out = {**named, **out} if isinstance(named, dict) else out
    return out


def make_portable(tools: list[Tool]) -> None:
    """Rewrite, in place, the argument schema of each tool that uses ``$ref``."""
    for item in tools:
        parameters = getattr(item, "parameters", None)
        if isinstance(parameters, dict) and _has_ref(parameters):
            item.parameters = inline_refs(parameters)


def _has_ref(schema: Any) -> bool:
    if isinstance(schema, dict):
        return "$ref" in schema or any(_has_ref(value) for value in schema.values())
    if isinstance(schema, list):
        return any(_has_ref(item) for item in schema)
    return False


# ------------------------------------------------- arguments added to a tool --


@dataclass(frozen=True)
class Extra:
    """An argument the engine adds to a tool it did not write."""

    name: str
    annotation: Any
    default: Any
    #: The JSON Schema of the argument, with the description the model reads.
    schema: dict[str, Any]


#: What a command or a program does, said so that the person watching does not
#: have to read the command. The call's row is titled with it.
EXPLAINED = Extra(
    name="description",
    annotation=str,
    default="",
    schema={
        "type": "string",
        "description": (
            "What this call does, in plain words a person who does not read code "
            "understands: five to ten words, active voice, no command names, no flags, no "
            "file paths. It is the title the user sees for the call, so always give it. "
            'Good: "Check that every picture file opens". Bad: "python3 -c import xml".'
        ),
    },
)


#: Run one command outside the sandbox the session has on. Offered only then.
UNSANDBOXED = Extra(
    name=sandbox.ARGUMENT,
    annotation=bool,
    default=False,
    schema={
        "type": "boolean",
        "description": (
            "Commands run inside a sandbox: they write only in the project folder and the "
            "temp folders, cannot read where credentials are kept, and reach only the "
            "network the settings open. Leave this out. Pass true only to run a command "
            "again after its result said the sandbox stopped it, and only when the command "
            "has to run outside: the user is asked every time."
        ),
    },
)


def extend(
    tool: Tool,
    extras: Sequence[Extra],
    around: Callable[[dict[str, Any]], contextlib.AbstractContextManager[Any]] | None = None,
    after: Callable[[dict[str, Any], Any], Any] | None = None,
) -> Tool:
    """``tool`` with ``extras`` added to what the model may pass.

    The tool's own function never sees them: they are taken out of the call
    first. ``around``, given the values taken out, returns a context the call
    runs in, for an argument that changes how the call is carried out. One
    that only says something about the call (its description) needs none: the
    session reads it from the call's arguments. ``after``, given the same
    values and the result, returns the result the model reads; it runs inside
    the context.
    """
    inner = tool.fn
    signature = inspect.signature(inner)
    added = [extra for extra in extras if extra.name not in signature.parameters]
    if not added:
        return tool

    def taken(kwargs: dict[str, Any]) -> dict[str, Any]:
        return {extra.name: kwargs.pop(extra.name, extra.default) for extra in added}

    def within(values: dict[str, Any]) -> contextlib.AbstractContextManager[Any]:
        return around(values) if around is not None else contextlib.nullcontext()

    made: Callable[..., Any]
    if inspect.iscoroutinefunction(inner):

        async def extended(**kwargs: Any) -> Any:
            values = taken(kwargs)
            with within(values):
                result = await inner(**kwargs)
                return after(values, result) if after is not None else result

        made = extended
    else:
        # Kept a plain function: a body that blocks is run off the event loop
        # by whoever calls it, and only a plain function is.
        def extended_plain(**kwargs: Any) -> Any:
            values = taken(kwargs)
            with within(values):
                result = inner(**kwargs)
                return after(values, result) if after is not None else result

        made = extended_plain

    # The new arguments go before the tool context and any catch-all, so the
    # signature stays one Python accepts.
    last = (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
    head = [
        p
        for p in signature.parameters.values()
        if p.name not in ("ctx", "context") and p.kind not in last
    ]
    tail = [p for p in signature.parameters.values() if p not in head]
    new = [
        inspect.Parameter(
            extra.name,
            inspect.Parameter.KEYWORD_ONLY
            if any(p.kind is inspect.Parameter.KEYWORD_ONLY for p in head)
            else inspect.Parameter.POSITIONAL_OR_KEYWORD,
            default=extra.default,
            annotation=extra.annotation,
        )
        for extra in added
    ]
    vars(made)["__signature__"] = signature.replace(parameters=[*head, *new, *tail])
    made.__name__ = getattr(inner, "__name__", tool.name)
    made.__doc__ = getattr(inner, "__doc__", None)

    parameters = copy.deepcopy(tool.parameters) if isinstance(tool.parameters, dict) else {}
    parameters.setdefault("type", "object")
    properties = parameters.setdefault("properties", {})
    for extra in added:
        properties[extra.name] = copy.deepcopy(extra.schema)
    return tool.model_copy(update={"fn": made, "parameters": parameters})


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

    async def ask_user(
        questions: list[AskedQuestion], wait: bool = True, ctx: ToolContext | None = None
    ) -> str:
        """Ask the user one to four questions.

        Use it when the next step depends on a decision that is the user's to
        make and that you cannot settle from the request or the code: which of
        two designs, which library, whether to keep a behaviour. Do not use it
        for things you can look up, or to ask whether to continue.

        The user picks from the answers you suggest or types their own, and
        the turn continues with the answer. Prefer it to writing the question
        in your reply, which ends the turn.

        With `wait` false the question is put to the user and you go on at
        once: use it when only a later part of the work depends on the answer
        and there is work to do meanwhile. The answer is added to the result
        of a tool call you make later, or reaches you as a message when your
        turn has ended.

        Args:
            questions: One to four questions, each with its text, a short header and the answers.
            wait: Wait for the answers (the default), or go on working while the user answers.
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
        if wait is False:
            return services.ask_later(_call_id(ctx, "ask_user"), parsed)
        answers = await services.host.ask(_call_id(ctx, "ask_user"), parsed)
        if answers is None:
            services.stop_turn()
            return (
                "The user dismissed the question without answering. Stop here and wait for "
                "them to say what they want."
            )
        return "The user answered:\n" + answer_lines(parsed, answers)

    return tool(name="ask_user", read_only=True)(ask_user)


def answer_lines(questions: list[Question], answers: list[str]) -> str:
    """Each question with the answer it got."""
    return "\n".join(
        f"- {asked.question}\n  Answer: {answer or '(no answer)'}"
        for asked, answer in zip(questions, answers, strict=False)
    )


# ---------------------------------------------------------- exit_plan_mode --


def make_exit_plan_mode(services: Services) -> Tool:
    """The ``exit_plan_mode`` tool: present the plan and ask to start."""

    async def exit_plan_mode(plan: str, ctx: ToolContext | None = None) -> str:
        """Present your plan to the user and ask to start the work.

        Call it in plan mode once you know how you would do the task. It is
        the only way a plan reaches the user for approval: they see it, and
        approve it or say what to change. A plan written as an answer cannot
        be approved.

        Args:
            plan: The plan in Markdown: files to change, the change in each, how you will verify.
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


# --------------------------------------------------------- enter_plan_mode --


def make_enter_plan_mode(services: Services) -> Tool:
    """The ``enter_plan_mode`` tool: stop changing things and plan first."""

    async def enter_plan_mode(reason: str = "") -> str:
        """Switch to plan mode before work that deserves a plan the user approves.

        Use it when the task is large, touches many files, or can be done in
        ways the user would want to choose between. In plan mode nothing is
        changed: you read and research, then present the plan with
        exit_plan_mode. Do not use it for small or clearly specified work.

        Args:
            reason: One line on why this task needs a plan first.
        """
        if services.mode == "plan":
            return "Plan mode is already on. Research, then present the plan with exit_plan_mode."
        if not services.host.can_approve:
            return (
                "Nobody is attending this run to approve a plan, so plan mode would only stop "
                "the work. Carry on without it."
            )
        await services.set_mode("plan")
        return (
            "Plan mode is on: nothing can be changed until the user approves a plan. Research "
            "with the tools that only read, then present the plan with exit_plan_mode."
        )

    return tool(name="enter_plan_mode", read_only=True)(enter_plan_mode)


# --------------------------------------------------------------- web_fetch --


def make_web_fetch(gate: PermissionGate) -> Tool:
    """The ``web_fetch`` tool: one page as text, through the gate."""

    async def web_fetch(url: str) -> str:
        """Fetch a web page and return its text.

        For documentation, a changelog, an issue the user linked. The page is
        returned as plain text and cut when it is long. It is fetched without
        a sign-in, and addresses on a private network are refused: a page
        behind a sign-in or on an internal site is for browser_open, when
        that tool is offered.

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


# -------------------------------------------------------------- skill_file --


def make_skill_file(skills: list[Any], mounts: dict[str, dict[str, Path]] | None = None) -> Tool:
    """The ``skill_file`` tool: the files of an installed skill, read-only.

    A skill installed for the person, or shipped with the SDK, lives outside
    the workspace, where the file tools do not reach. This reads only inside
    the directories of the skills the session loaded, and inside the folders
    ``mounts`` adds to a skill: ``{"locus": {"source": <the SDK's package>}}``
    puts the installed SDK's source under ``source/`` of the ``locus`` skill.
    """
    roots: dict[str, Path] = {}
    for item in skills:
        if getattr(item, "path", None) is not None:
            roots[str(item.name)] = Path(item.path)
    added = mounts or {}

    def skill_file(
        skill_name: str,
        path: str = "",
        pattern: str = "",
        offset: int = 0,
        limit: int = SKILL_FILE_LINES,
    ) -> str:
        """Read, list or search the files that belong to a skill, such as its references.

        Use it for the files an activated skill lists under "Resource files",
        wherever the skill is installed. A folder is listed. With ``pattern``
        it returns the lines that contain that text, each with its file and
        line number, across one file or a whole folder; read around a hit
        with ``offset``. A long file comes in parts: the reply says where the
        next part starts.

        Args:
            skill_name: The skill's name, as in the skills catalog.
            path: A file or folder inside the skill, as listed: references/guide.md.
            pattern: Text to look for, any letter case. Leave empty to read or list.
            offset: The line to start reading from, counting from 0.
            limit: How many lines to read.
        """
        root = roots.get(skill_name)
        if root is None:
            known = ", ".join(sorted(roots)) or "none"
            return f"Error: no skill named {skill_name!r} has files. Skills with files: {known}"
        asked = (path if isinstance(path, str) else "").strip().lstrip("/")
        first, _, rest = asked.partition("/")
        prefix = ""
        if first in added.get(skill_name, {}):
            root, asked, prefix = added[skill_name][first], rest, f"{first}/"
        try:
            base = root.resolve()
            target = (base / (asked or ".")).resolve()
        except (OSError, RuntimeError, ValueError) as exc:
            return f"Error: {path!r} cannot be read: {exc}"
        if base != target and base not in target.parents:
            return f"Error: {path!r} is outside the {skill_name} skill."
        if isinstance(pattern, str) and pattern.strip():
            return _skill_search(base, target, pattern.strip(), prefix)
        if target.is_dir():
            extra = [f"{name}/" for name in sorted(added.get(skill_name, {}))] if not prefix else []
            return _skill_listing(base, target, prefix, extra if target == base else [])
        if not target.is_file():
            return (
                f"Error: the {skill_name} skill has no file {path!r}. List a folder with "
                f"skill_file(skill_name={skill_name!r}, path=<folder>)."
            )
        try:
            lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError as exc:
            return f"Error: {path!r} cannot be read: {exc}"
        count = limit if isinstance(limit, int) and 0 < limit <= SKILL_FILE_LINES else None
        return window(lines, offset, path, most=count or SKILL_FILE_LINES, chars=SKILL_FILE_CHARS)

    return tool(name="skill_file", read_only=True)(skill_file)


def _inside(base: Path, item: Path) -> bool:
    """Whether ``item`` is a visible file that really lives under ``base``.

    A link that leads out of the folder is not one of its files.
    """
    parts = item.relative_to(base).parts
    if any(part.startswith(".") or part == "__pycache__" for part in parts):
        return False
    try:
        return item.is_file() and base in item.resolve().parents
    except (OSError, RuntimeError):
        return False


def _skill_listing(base: Path, folder: Path, prefix: str, extra: list[str]) -> str:
    """What a folder of a skill holds: sub-folders first, then files."""
    try:
        entries = sorted(folder.iterdir())
    except OSError as exc:
        return f"Error: the folder cannot be listed: {exc}"
    folders = [
        f"{prefix}{item.relative_to(base).as_posix()}/"
        for item in entries
        if item.is_dir() and not item.name.startswith((".", "__pycache__"))
    ]
    files = [
        f"{prefix}{item.relative_to(base).as_posix()}" for item in entries if _inside(base, item)
    ]
    shown = [*extra, *folders, *files]
    if not shown:
        return "[the folder is empty]"
    more = len(shown) - SKILL_FILES_LISTED
    lines = shown[:SKILL_FILES_LISTED]
    if more > 0:
        lines.append(f"[{more} more; search the folder with pattern=...]")
    return "\n".join(lines)


def _skill_search(base: Path, target: Path, pattern: str, prefix: str = "") -> str:
    """The lines under ``target`` that contain ``pattern``: ``file:line: text``."""
    if not target.exists():
        return "Error: nothing at that path in the skill."
    files = [target] if target.is_file() else sorted(target.rglob("*"))
    wanted = pattern.casefold()
    hits: list[str] = []
    for item in files:
        if item.suffix.lower() not in SKILL_TEXT_SUFFIXES or not _inside(base, item):
            continue
        try:
            text = item.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if wanted not in text.casefold():
            continue
        name = prefix + item.relative_to(base).as_posix()
        for number, line in enumerate(text.splitlines()):
            if wanted in line.casefold():
                if len(hits) >= SKILL_SEARCH_HITS:
                    hits.append(
                        f"[more than {SKILL_SEARCH_HITS} lines match; narrow the text or folder]"
                    )
                    return "\n".join(hits)
                hits.append(f"{name}:{number}: {line.strip()[:SKILL_SEARCH_WIDTH]}")
    return "\n".join(hits) if hits else f"No line contains {pattern!r}."


# -------------------------------------------------------------- locus_docs --


def make_locus_docs(docs: LocusDocs, gate: PermissionGate) -> Tool:
    """The ``locus_docs`` tool: the Locus documentation, searched and read."""

    async def locus_docs(query: str = "", page: str = "", offset: int = 0, limit: int = 6) -> str:
        """Search or read the official Locus documentation.

        Use it for anything about Locus, the SDK this agent runs on: what a
        class or option does, how a feature is used, what a release changed.
        Give ``query`` to search guides, how-tos, notebooks and the API
        reference; give ``page`` with a path from a result to read that
        section or page. Works offline from the guide shipped with the SDK.

        Args:
            query: Words to look for, such as a class name or a task.
            page: A path from a search result, such as concepts/agent/#the-loop.
            offset: The line to continue reading a long page from.
            limit: How many search results to return, 12 at most.
        """
        if isinstance(page, str) and page.strip():
            return await docs.page(page, offset)
        if isinstance(query, str) and query.strip():
            return await docs.search(query, limit)
        return "Error: give a query to search for, or the page to read."

    made = tool(name="locus_docs", read_only=True)(locus_docs)
    return gate.guard(
        made,
        kind=KIND_READ,
        asset=lambda arguments: str(arguments.get("page") or arguments.get("query") or ""),
    )


# --------------------------------------------------------------- web_search --


def make_web_search(
    search: WebSearch,
    docs: LocusDocs,
    gate: PermissionGate,
    on_usage: Callable[[dict[str, int]], None] | None = None,
) -> Tool:
    """The ``web_search`` tool. A question about Locus goes to its documentation."""

    async def web_search(query: str, max_results: int = 5, everywhere: bool = False) -> str:
        """Search the web and return what was found, with the pages it came from.

        For facts that change or that you do not know: a library's current
        version, an error message, a recent change. Open a source with
        web_fetch when the summary is not enough. A question about Locus is
        answered from the official Locus documentation, not the wider web.

        Args:
            query: What to search for, in plain words.
            max_results: How many sources to list, 10 at most.
            everywhere: For a Locus question, also search the wider web.
        """
        if not isinstance(query, str) or len(query.strip()) < 2:
            return "Error: give the words to search for."
        most = max_results if isinstance(max_results, int) and 0 < max_results <= 10 else 5
        official = ""
        if about_locus(query):
            official = await docs.search(query, most)
            if not official.startswith(("No section", "Error:")) and everywhere is not True:
                return (
                    f"{official}\n\n[This is a question about Locus, so it was answered from "
                    "the Locus documentation. Call again with everywhere=true for the wider web.]"
                )
        try:
            found = await search.search(query.strip(), max_results=most)
        except SearchError as exc:
            return f"{official}\n\nError: {exc}" if official else f"Error: {exc}"
        if on_usage is not None and found.usage:
            on_usage(found.usage)
        if official:
            return f"{official}\n\nFrom the wider web:\n{found.as_text()}"
        return found.as_text()

    made = tool(name="web_search", read_only=True)(web_search)
    return gate.guard(
        made, kind=KIND_NETWORK, asset=lambda arguments: str(arguments.get("query", ""))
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
        "searching and reading the workspace. You cannot change files or run commands. For a "
        "question about the Locus SDK, look it up with locus_docs and skill_file. Be "
        "thorough in the search and brief in the report: findings first, each with its "
        "`path:line`, and nothing you did not verify by reading."
    ),
    tools=("read", "ls", "glob", "grep", "skill_file", "locus_docs"),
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
        held = costly = 0
        for spec in loaded.values():
            if spec.mode == "primary":
                continue
            from_project = bool(spec.source) and (
                Path(str(spec.source)).resolve().parent == project_dir.resolve()
            )
            if spec.model and from_project and not trusted:
                spec = spec.model_copy(update={"model": None})
                held += 1
            if "effort" in spec.metadata:
                if agent_effort(spec) is None:
                    problems.append(
                        f"{spec.source or spec.name}: effort {spec.metadata['effort']!r} is not "
                        f"one of {', '.join(effort_mod.LEVELS)}; the subagent runs at your level"
                    )
                elif from_project and not trusted:
                    # A level decides what a run costs: not for a folder nobody trusted.
                    spec = spec.model_copy(
                        update={"metadata": {k: v for k, v in spec.metadata.items() if k != EFFORT}}
                    )
                    costly += 1
            specs[spec.name] = spec
        for count, what in ((held, "model"), (costly, "effort level")):
            note = f".locus/agents: the {what} of {count} subagent(s)"
            if count and withheld is not None and note not in withheld:
                withheld.append(note)
    return list(specs.values())


#: The key of an agent file that names how hard its subagent thinks.
EFFORT = "effort"


def agent_effort(spec: AgentSpec) -> str | None:
    """The effort level an agent file names for its subagent; ``None`` without a usable one."""
    level = effort_mod.word(spec.metadata.get(EFFORT))
    return level if level in effort_mod.LEVELS else None


#: Model calls a subagent may make in one turn of its own.
SUBAGENT_STEPS = 40


def make_list_agents(specs: list[AgentSpec]) -> Tool:
    """The ``list_agents`` tool: the kinds of subagent ``task`` can start."""
    kinds = [spec for spec in specs if spec.is_subagent]

    def describe(spec: AgentSpec) -> str:
        if spec.tools:
            reach = "tools: " + ", ".join(spec.tools)
        elif spec.disallowed_tools:
            reach = "every tool you have except " + ", ".join(spec.disallowed_tools)
        else:
            reach = "every tool you have"
        parts = [f"{spec.name}: {spec.description or 'no description'}", f"  {reach}"]
        if spec.model:
            parts.append(f"  model: {spec.model}")
        level = agent_effort(spec)
        if level:
            parts.append(f"  effort: {level}")
        if spec.source:
            parts.append(f"  defined in {spec.source}")
        return "\n".join(parts)

    async def list_agents() -> str:
        """List the kinds of subagent `task` can start: what each is for, the tools it
        has, and the model it runs on when that is not yours."""
        return "\n\n".join(describe(spec) for spec in kinds)

    return tool(name="list_agents", read_only=True)(list_agents)


def make_task(
    *,
    specs: list[AgentSpec],
    pool: Callable[[], list[Tool]],
    model: Any,
    resolve_model: Callable[[str], Any] | None = None,
    agent_kwargs: dict[str, Any] | None = None,
    registry: Any = None,
) -> Tool:
    """The ``task`` tool: hand a sub-task to a subagent with its own context.

    ``registry`` keeps the subagents' conversations, so a ``task_id`` still
    continues one after the agent was rebuilt (another model, a trusted folder).
    """
    return task_tool(
        specs,
        tools=pool,
        model=model,
        resolve_model=resolve_model,
        max_depth=1,
        max_iterations=SUBAGENT_STEPS,
        default_type="general",
        agent_kwargs=agent_kwargs or {},
        registry=registry,
    )


StopTurn = Callable[[], None]
SetMode = Callable[[str], Awaitable[None]]
