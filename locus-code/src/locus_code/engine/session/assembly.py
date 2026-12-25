# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Building what a session runs on: its workspace, its gate, its tools and subagents, and
the agent itself.
"""

from __future__ import annotations

import os
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from locus.agent import Agent, AgentSpec
from locus.harness import (
    DEFAULT_TOOLS,
    KIND_EXEC,
    KIND_READ,
    PATCH_TOOLS,
    Harness,
    HarnessConfig,
    build_harness,
)
from locus.memory.backends import FileCheckpointer
from locus.tools.decorator import Tool
from locus.tools.structured_output import StructuredOutputTool

from locus_code.engine import advisor as advisor_mod
from locus_code.engine import (
    background,
    dropped,
    extras,
    knowledge,
    mcpres,
    models,
    shells,
    websearch,
    zoom,
)
from locus_code.engine import browser as browser_mod
from locus_code.engine import commands as commands_mod
from locus_code.engine import ledger as ledger_mod
from locus_code.engine import lsp as lsp_mod
from locus_code.engine import memory as memory_mod
from locus_code.engine import prompt as prompt_mod
from locus_code.engine import teams as teams_mod
from locus_code.engine import tools as tools_mod
from locus_code.engine import wake as wake_mod
from locus_code.engine import workflows as workflows_mod
from locus_code.engine import worktree as worktree_mod
from locus_code.engine.instructions import git_branch, git_root, load_instructions
from locus_code.engine.permissions import (
    DISCARDS_WORK,
    KIND_NOTE,
    KIND_SERVER,
    PermissionGate,
    rules_from_settings,
)
from locus_code.engine.session.common import _as_arguments, _harness_wrap, _wait_shell
from locus_code.engine.workspace import (
    Workspace,
    command_environment,
    describe,
)

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session

#: Model calls a single turn may make. High on purpose: a real task is long,
#: and the person can stop it at any time.
MAX_ITERATIONS = 250


#: How many times a Stop hook may send the model back to work in one turn.
STOP_HOOK_ROUNDS = 3


def _edit_tools(edit_format: str) -> tuple[str, ...]:
    """The harness tools for a model, by how it edits files.

    Every model gets the replace family (``edit``, ``multi_edit``, ``write``).
    A model whose profile says it writes patches gets ``apply_patch`` as well,
    not instead: a patch is the compact way to make many changes and the only
    tool that deletes a file, but a model that gets one line prefix wrong has
    no other way to finish the edit when the patch tool is all it has.

    ``LOCUS_CODE_EDIT_TOOLS`` overrides the choice, for comparing them:
    ``patch`` (``apply_patch`` alone), ``replace`` or ``both``.
    """
    both = (*DEFAULT_TOOLS, *(name for name in PATCH_TOOLS if name not in DEFAULT_TOOLS))
    choice = os.environ.get("LOCUS_CODE_EDIT_TOOLS", "").strip().lower()
    if choice == "replace":
        return tuple(DEFAULT_TOOLS)
    if choice == "patch":
        return tuple(PATCH_TOOLS)
    if choice == "both":
        return both
    return both if edit_format == "apply_patch" else tuple(DEFAULT_TOOLS)


def _model(self: Session) -> tuple[models.ModelInfo, Any]:
    """The model the session runs on, and what is known about it."""
    settings = self.settings
    details = models.info(self.meta.model)
    model = models.build_model(
        self.meta.model,
        settings,
        effort=self.effort_wanted()[0],
        taken=self._effort_learned.get(self.meta.model),
    )
    if details.vision and not models.carries_pictures(model):
        details = replace(details, vision=False)
    self._model_info = details
    return details, model


def _gate(self: Session) -> None:
    """The workspace and the permission gate, with the rules as the settings have them now."""
    settings = self.settings
    if not hasattr(self, "backend"):
        self.backend = Workspace(self.cwd, env=settings.env, shell=shells.choose(settings.shell))
    shell = self.backend.shell
    if shell.problem and shell.problem not in self.problems:
        self.problems.append(shell.problem)
    # One entry at a time: a rule that cannot be read is reported and left
    # out, and every other rule stays in force.
    unread: list[str] = []
    rules = rules_from_settings(settings.permissions, self.cwd, unread)
    self.problems.extend(p for p in unread if p not in self.problems)
    if not hasattr(self, "gate"):
        self.store.dir.mkdir(parents=True, exist_ok=True)
        self.gate = PermissionGate(
            cwd=self.cwd,
            mode=self.meta.mode,
            rules=rules,
            host=self.host,
            trail=self._open_trail(),
            on_mode=self.set_mode,
            on_stop=self.stop_turn,
        )
    self.gate.rules = rules
    self.gate.language = shell.language
    # With only the administrator's allow rules in force, an answer allows
    # one call: "don't ask again" would be a rule of the person's own.
    self.gate.lasting = not settings.managed_rules_only
    self.gate.lasting_edits = "accept-edits" not in settings.disabled_modes
    self._box()
    self._review()


def _harness(self: Session, details: models.ModelInfo) -> Harness:
    """The coding harness: the file and shell tools, each behind the gate."""
    names = (*_edit_tools(details.edit_format), "fetch_tool_result")
    self._harness_names = names
    harness = build_harness(
        self.backend,
        tools=names,
        wrap=_harness_wrap(self.gate, self.shellbox),
        config=HarnessConfig(
            on_change=self._on_change,
            environment="local",
            # `read` hands a picture file to a model that can see it.
            vision=details.vision,
            # A command's output too long to show is kept whole, and
            # fetch_tool_result pages it back.
            result_store=self.store.results(),
        ),
    )
    self.gate.harness = harness
    self.harness = harness
    return harness


def _first_tools(self: Session, harness: Harness) -> list[Tool]:
    """The harness's tools, and the ones every session has beside them."""
    toolset = list(harness.tools)
    prompt_mod.name_the_shell(toolset, self.backend.shell)
    toolset.append(tools_mod.make_web_fetch(self.gate))
    toolset.append(tools_mod.make_enter_plan_mode(self))
    toolset.append(tools_mod.make_exit_plan_mode(self))
    if self._raw_host.can_ask:
        toolset.append(tools_mod.make_ask_user(self))
    return toolset


def _add_subagents(
    self: Session, toolset: list[Tool], details: models.ModelInfo, model: Any
) -> tuple[list[AgentSpec], list[Any], bool]:
    """The task tools.

    Returns the agents on offer, the pool a subagent chooses its tools from
    (filled later), and whether a background subagent may outlive its turn.
    """
    settings = self.settings
    problems: list[str] = []
    specs = tools_mod.subagent_specs(
        self.cwd, problems, trusted=settings.trusted, withheld=settings.withheld
    )
    self.problems.extend(problems)
    # What the task tools are given: an agent file's own effort level rides on the model name.
    wired = [self._wired(spec) for spec in specs]
    # Filled once every tool is made: a subagent chooses from the same
    # tools as the agent the person talks to, knowledge and servers included.
    subagent_pool: list[Any] = []
    child_options = {"context_window": models.working_window(details)}
    waiting_task = tools_mod.make_task(
        specs=wired,
        pool=lambda: subagent_pool,
        model=model,
        resolve_model=self._child_model,
        agent_kwargs=child_options,
        registry=self._task_registry,
    )
    # A background subagent outlives the turn that starts it. A run nobody
    # attends ends with its answer, so there every subagent is waited for.
    stays = bool(getattr(self._raw_host, "interactive", False))
    task = background.make_task(
        waiting_task,
        self.jobs if stays else None,
        specs=wired,
        pool=lambda: subagent_pool,
        model=model,
        resolve_model=self._child_model,
        registry=self._task_registry,
        max_iterations=tools_mod.SUBAGENT_STEPS,
        default_type="general",
        agent_kwargs=child_options,
        worktrees=(
            background.Isolation(
                make=self._isolated_make, end=self._isolated_end, again=self._isolated_again
            )
            if git_root(self.cwd) is not None
            else None
        ),
    )
    toolset.append(self.gate.guard(task, kind=_task_kind, asset=_task_asset))
    toolset.append(tools_mod.make_list_agents(specs))
    return specs, subagent_pool, stays


def _makes_worktree(arguments: dict[str, Any]) -> bool:
    """Whether a call of ``task`` would add a worktree and a branch to the repository."""
    wanted = str(arguments.get("isolation") or "").strip().lower()
    return wanted == "worktree" and not arguments.get("task_id")


def _task_kind(arguments: dict[str, Any]) -> str:
    """A subagent's own calls are each decided when it makes them, so starting one
    is weighed like a read. One that is given a worktree changes the repository
    first, like ``enter_worktree``: that is decided before anything is made.
    """
    return KIND_EXEC if _makes_worktree(arguments) else KIND_READ


def _task_asset(arguments: dict[str, Any]) -> str:
    label = str(arguments.get("description") or arguments.get("subagent_type") or "")
    if _makes_worktree(arguments):
        return f"git worktree add (a subagent: {label})"
    return f"a subagent: {label}"


def _add_worktrees(self: Session, toolset: list[Tool]) -> None:
    """Entering and leaving a git worktree, in a repository."""
    if git_root(self.cwd) is not None:
        enter, leave = worktree_mod.make_tools(self)
        toolset.append(
            self.gate.guard(
                enter,
                kind=KIND_EXEC,
                asset=lambda arguments: f"git worktree add {arguments.get('name') or ''}",
            )
        )
        toolset.append(
            self.gate.guard(
                leave,
                # Going back changes nothing; removing a worktree does.
                kind=lambda arguments: (
                    KIND_EXEC if arguments.get("action") == "remove" else KIND_READ
                ),
                asset=lambda arguments: f"git worktree {arguments.get('action') or 'keep'}",
                tags=lambda arguments: (
                    frozenset({DISCARDS_WORK})
                    if arguments.get("action") == "remove" and arguments.get("discard_changes")
                    else frozenset()
                ),
            )
        )


def _add_waiting(self: Session, toolset: list[Tool], stays: bool) -> None:
    """Tools for work that goes on meanwhile: background tasks, schedules, a shell to wait for."""
    if stays:
        toolset.extend(background.make_tools(self.jobs))
    if self.can_wake:
        toolset.extend(wake_mod.make_tools(self.waker, self._tell))
    toolset.append(_wait_shell(self.gate, self.backend))
    if self._shell_watch is None or self._shell_watch.backend is not self.backend:
        self._shell_watch = background.ShellWatch(self.backend)


def _add_mcp(self: Session, toolset: list[Tool]) -> None:
    """What the MCP servers offer to call and to read."""
    settings = self.settings
    toolset.extend(extras.on_demand(settings, self._mcp_tools))
    if self._mcp_resources:
        # What the servers publish to read, next to what they offer to call.
        lister, reader = mcpres.make_tools(
            lambda: self._mcp_clients,
            lambda: self.store.dir / "resources",
            lambda: self.sees_pictures,
        )
        toolset.append(
            self.gate.guard(
                lister,
                kind=KIND_READ,
                asset=lambda a: str(a.get("server") or "every MCP server"),
            )
        )
        toolset.append(
            self.gate.guard(
                reader,
                kind=extras.KIND_MCP,
                asset=lambda a: f"{a.get('server', '')}: {a.get('uri', '')}",
            )
        )


def _add_knowledge(self: Session, toolset: list[Tool]) -> list[str]:
    """Skills, the Locus documentation and web search. Returns what could not be loaded."""
    settings = self.settings
    problems: list[str] = []
    self.skills = extras.load_skills(self.cwd, problems)
    self._skills_seen = extras.skills_mark(self.cwd)
    self._uses_locus = knowledge.project_uses_locus(self.cwd)
    guide = next((s.path for s in self.skills if s.name == "locus" and s.path), None)
    if any(getattr(skill, "path", None) is not None for skill in self.skills):
        source = knowledge.source_root()
        mounts = {"locus": {"source": source}} if guide is not None and source else {}
        # A skill's files are read like any other: decided by the gate, with
        # a stored key taken out of what comes back.
        toolset.append(
            self.gate.guard(
                tools_mod.make_skill_file(self.skills, mounts),
                kind=KIND_READ,
                asset=lambda arguments: (
                    f"{arguments.get('skill_name', '')}/{arguments.get('path') or ''}"
                ),
            )
        )
    self.docs = knowledge.LocusDocs(
        base_url=str(settings.docs.get("url") or knowledge.DOCS_URL),
        online=settings.docs.get("online") is not False and not knowledge.offline(),
        guide=guide,
    )
    toolset.append(tools_mod.make_locus_docs(self.docs, self.gate))
    searcher = websearch.search_model(settings, self.meta.model)
    if searcher is not None:
        toolset.append(
            tools_mod.make_web_search(
                websearch.WebSearch(searcher, settings),
                self.docs,
                self.gate,
                on_usage=lambda usage: self.count_usage(usage, searcher),
            )
        )
    return problems


def _add_browser(self: Session, toolset: list[Tool]) -> None:
    """A browser to drive, where one is set up."""
    settings = self.settings
    if not self._browser_made:
        self.browser = browser_mod.for_session(settings, self.problems)
        self._browser_made = True
    if self.browser is not None:
        toolset.extend(browser_mod.make_tools(self.browser, self.gate, lambda: self.sees_pictures))


def _add_code_intelligence(self: Session, toolset: list[Tool]) -> lsp_mod.Servers | None:
    """The ``lsp`` tool, where a language server is installed."""
    settings = self.settings
    if not self._servers_found:
        found = lsp_mod.find_servers(settings)
        if found:
            environment = {**command_environment(), **settings.env}
            self.servers = lsp_mod.Servers(self.cwd, found, environment)
        self._servers_found = True
    servers = self.servers
    if servers is not None:
        toolset.append(
            self.gate.guard(
                lsp_mod.make_tool(servers, self.cwd),
                # Starting a server asks; a server that is running only reads.
                kind=lambda arguments: (
                    KIND_READ
                    if servers.running(servers.language_for(str(arguments.get("path", ""))))
                    else KIND_SERVER
                ),
                asset=lambda arguments: str(arguments.get("path") or "the project"),
            )
        )
    return servers


def _add_advisor(self: Session, toolset: list[Tool]) -> str | None:
    """The ``advisor`` tool. Returns the model that is consulted, if any."""
    settings = self.settings
    consulted = advisor_mod.advisor_model(settings)
    if consulted is not None:
        toolset.append(
            advisor_mod.make_tool(
                advisor_mod.Advisor(consulted, settings),
                lambda usage: self.count_usage(usage, consulted),
            )
        )
    return consulted


def _add_memory(self: Session, toolset: list[Tool]) -> None:
    """Notes kept from one session to the next, unless the settings turn them off."""
    settings = self.settings
    if settings.memory.get("enabled") is False:
        self.memory = self._memory_index = None
    elif self.memory is None:
        # A worktree is the same project: its notes are the repository's.
        try:
            main = worktree_mod.main_checkout(self.cwd)
        except worktree_mod.WorktreeError:
            main = None  # a machine without git: the folder is the project
        project = main or git_root(self.cwd) or self.cwd
        self.memory = memory_mod.Memory(project)
        self._memory_index = self.memory.index()
    if self.memory is not None:
        toolset.extend(_gated_notes(self, memory_mod.make_tools(self.memory)))


def _gated_notes(self: Session, tools: list[Tool]) -> list[Tool]:
    """The note tools, with ``remember`` behind the gate.

    A note for this project is the agent's own record of it and is weighed
    like a read. A note for the person is read by every later session in
    every project, so the person is asked about it and shown the note.
    """

    def kind(arguments: dict[str, Any]) -> str:
        return KIND_NOTE if arguments.get("scope") == "user" else KIND_READ

    def asset(arguments: dict[str, Any]) -> str:
        scope = "user" if arguments.get("scope") == "user" else "project"
        return f"{scope} note {arguments.get('title') or ''}".strip()

    return [
        self.gate.guard(tool, kind=kind, asset=asset) if tool.name == "remember" else tool
        for tool in tools
    ]


def _add_kept(self: Session, toolset: list[Tool], details: models.ModelInfo) -> None:
    """What a session records and looks at again: its ledger, media, dropped results, pictures."""
    toolset.extend(ledger_mod.make_tools(self.ledger, lambda: self.cwd))
    toolset.extend(self._media_tools())
    toolset.append(
        self.gate.guard(
            dropped.make_tool(self._dropped),
            kind=KIND_READ,
            asset=lambda arguments: str(arguments.get("call_id") or "the conversation"),
        )
    )
    cuts = zoom.cutter() if details.vision else None
    if cuts is not None:
        toolset.append(
            self.gate.guard(
                zoom.make_tool(lambda: self.cwd, lambda: self.sees_pictures, cuts),
                kind=KIND_READ,
                asset=lambda arguments: str(arguments.get("path") or "a picture"),
            )
        )


def _add_output(self: Session, toolset: list[Tool]) -> None:
    """The tool a turn answers with when the answer must match a schema."""
    self.output = (
        StructuredOutputTool(_as_arguments(self._output_schema), max_reminders=STOP_HOOK_ROUNDS)
        if self._output_schema is not None
        else None
    )
    if self.output is not None:
        toolset.append(self._output_tool(self.output))


def _finish_tools(
    self: Session, toolset: list[Tool], specs: list[AgentSpec], subagent_pool: list[Any]
) -> None:
    """Fills the pool subagents choose from, then adds the tools made from it.

    Those are programs, saved workflows and saved teams.
    """
    tools_mod.make_portable(toolset)
    held_back = (
        "advisor",
        *((self.output.name,) if self.output is not None else ()),
        *tools_mod.MAIN_ONLY,
        *browser_mod.NAMES,
        *memory_mod.NAMES,
        *ledger_mod.NAMES,
        *background.NAMES,
        *wake_mod.NAMES,
        *worktree_mod.NAMES,
    )
    subagent_pool.extend(t for t in toolset if t.name not in held_back)
    self._subagent_pool = subagent_pool
    self._note_held_workflows()
    # Made last: a program can call what a subagent could, and not itself.
    program = self._program_tool(subagent_pool)
    if program is not None:
        # A saved workflow is such a program, and may also start subagents.
        reach = [*subagent_pool, *(t for t in toolset if t.name in workflows_mod.REACHES)]
        toolset.append(program)
        toolset.append(self._workflow_tool(reach))
    self._agent_names = [spec.name for spec in specs if spec.is_subagent]
    toolset.append(
        self.gate.guard(
            teams_mod.make_tool(
                find=lambda: teams_mod.load(self.cwd), agents=lambda: self._agent_names
            ),
            kind=KIND_READ,
            asset=lambda arguments: f"the saved team {arguments.get('name') or ''}".strip(),
        )
    )
    self._tool_names = [t.name for t in toolset]


def _system_prompt(
    self: Session, harness: Harness, servers: lsp_mod.Servers | None, consulted: str | None
) -> str:
    """The instructions the agent is given, from the project and from what this session has."""
    self.instructions = load_instructions(self.cwd)
    self.commands = commands_mod.load_commands(self.cwd)
    top = git_root(self.cwd)
    self.worktree = worktree_mod.describe(self.cwd) if top is not None else None
    system = prompt_mod.system_prompt(
        cwd=self.cwd,
        model=self.meta.model,
        branch=git_branch(self.cwd),
        is_git=top is not None,
        workspace_label=describe(self.backend),
        shell=self.backend.shell,
        harness_fragment=harness.prompt_fragment,
        patch_tool="apply_patch" in self._harness_names,
        instructions=self.instructions,
        extra="\n\n".join(
            note
            for note in (
                prompt_mod.skills_note(self.skills),
                prompt_mod.browser_note(self.browser),
                prompt_mod.LSP_NOTE.format(languages=", ".join(servers.languages))
                if servers is not None
                else "",
                prompt_mod.ADVISOR_NOTE.format(model=consulted) if consulted else "",
                prompt_mod.SCHEDULE_NOTE if self.can_wake else "",
                prompt_mod.WORKTREE_NOTE.format(
                    path=self.worktree.path,
                    branch=self.worktree.branch or "no branch (detached)",
                    repo=self.worktree.repo,
                )
                if self.worktree is not None
                else "",
                self.output.instructions if self.output is not None else "",
                prompt_mod.memory_note(self._memory_index),
            )
            if note
        ),
    )
    return system


def _make_agent(
    self: Session,
    system: str,
    model: Any,
    toolset: list[Tool],
    details: models.ModelInfo,
    problems: list[str],
) -> None:
    """The agent itself, with its hooks and the check on its final answer."""
    settings = self.settings
    #: The instructions the agent was last built with.
    self.system_prompt = system
    if not hasattr(self, "checkpointer"):
        self.checkpointer = FileCheckpointer(self.store.checkpoints_dir)
    config: dict[str, Any] = {
        "model": model,
        "tools": toolset,
        "system_prompt": system,
        "checkpointer": self.checkpointer,
        "max_iterations": MAX_ITERATIONS,
        "context_window": models.working_window(details),
        "name": "locus-code",
    }
    cap = models.reply_cap(details)
    if cap is not None:
        config["max_tokens"] = cap
    if self.skills:
        config["plugins"] = [extras.skills_plugin(self.skills, uses_locus=self._uses_locus)]
    hooks = extras.build_hooks(
        settings,
        cwd=self.cwd,
        session_id=self.id,
        gate=self.gate,
        problems=problems,
        mode=lambda: self.meta.mode,
        on_run=self._on_hook_run,
    )
    self._hooks = hooks[0] if hooks else None
    self._program_hooks[:] = hooks
    self._stop_check = None
    # A result the agent dropped is left out of what the model is sent. What
    # the person types meanwhile comes in with the result of the next call.
    config["hooks"] = [*hooks, self._dropped, self._typed]
    if self._raw_host.can_ask:
        # An answer to a question the agent did not wait for comes in with
        # the result of its next tool call.
        config["hooks"].append(self._answers)
    if hooks and hooks[0].config.has("Stop"):
        # A Stop hook that blocks sends the model back to work.
        self._stop_check = hooks[0].verifier("Stop")
    config["final_answer_verifier"] = self._check_answer
    config["final_answer_verifier_max_replans"] = STOP_HOOK_ROUNDS
    for problem in problems:
        if problem not in self.problems:
            self.problems.append(problem)
    self.agent = Agent(**config)


def _build(self: Session) -> None:
    """Build the workspace, the gate, the tools and the agent."""
    details, model = _model(self)
    _gate(self)
    harness = _harness(self, details)
    toolset = _first_tools(self, harness)
    specs, subagent_pool, stays = _add_subagents(self, toolset, details, model)
    _add_worktrees(self, toolset)
    _add_waiting(self, toolset, stays)
    _add_mcp(self, toolset)
    problems = _add_knowledge(self, toolset)
    _add_browser(self, toolset)
    servers = _add_code_intelligence(self, toolset)
    consulted = _add_advisor(self, toolset)
    _add_memory(self, toolset)
    _add_kept(self, toolset, details)
    _add_output(self, toolset)
    _finish_tools(self, toolset, specs, subagent_pool)
    system = _system_prompt(self, harness, servers, consulted)
    _make_agent(self, system, model, toolset, details, problems)
