# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``task`` and ``list_agents``: the kinds of subagent, where they are defined, and the tools that
start them.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from locus.agent import AgentSpec, load_agent_specs, task_tool
from locus.tools import tool

from locus_code.engine import effort as effort_mod
from locus_code.engine.settings import home
from locus_code.engine.tools.base import MAIN_ONLY

if TYPE_CHECKING:
    from locus.tools.decorator import Tool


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

    A name is the other thing a file sets. In a folder that is not trusted a
    project's file takes no name that is in use: ``explore`` stays the
    built-in type and the person's own ``reviewer`` stays theirs, because
    the agent that asks for one by name was told what that one may do.
    """
    specs: dict[str, AgentSpec] = {EXPLORE.name: EXPLORE, GENERAL.name: GENERAL}
    project_dir = cwd / ".locus" / "agents"
    sources = [d for d in agent_dirs(cwd) if d.is_dir()]
    if sources:

        def on_error(path: Path, exc: Exception) -> None:
            problems.append(f"{path}: {exc}")

        shadowing = 0
        try:
            if trusted:
                loaded = load_agent_specs(sources, on_error=on_error)
            else:
                # The person's own first, then the project's under the names still free.
                own = [folder for folder in sources if folder != project_dir]
                theirs = [folder for folder in sources if folder == project_dir]
                loaded = load_agent_specs(own, on_error=on_error)
                taken = set(specs) | set(loaded)
                for name, spec in load_agent_specs(theirs, on_error=on_error).items():
                    if name in taken:
                        shadowing += 1
                    else:
                        loaded[name] = spec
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
        notes = [
            (held, f".locus/agents: the model of {held} subagent(s)"),
            (costly, f".locus/agents: the effort level of {costly} subagent(s)"),
            (
                shadowing,
                f".locus/agents: {shadowing} subagent(s) named like a built-in one or one of yours",
            ),
        ]
        for count, note in notes:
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
