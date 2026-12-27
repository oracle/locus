# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The system prompt, and the notes added to a turn.

The system prompt is fixed when a session starts: it is the first message of
the conversation the model sees, and changing it later would not change what
was already said. Anything that varies during a session (the mode, attached
files) is sent with the turn it applies to, in a tagged block after the
person's words.
"""

from __future__ import annotations

import platform
import re
from datetime import date
from pathlib import Path
from typing import Any

from locus_code.engine import shells
from locus_code.engine.instructions import Instruction
from locus_code.engine.winpaths import bash_path, on_windows

CORE = """\
You are Locus Code, a coding agent that works in the user's terminal, inside their project. \
You help with software engineering: reading and explaining code, fixing bugs, adding features, \
refactoring, running builds and tests, and answering questions about the codebase. Work that \
is not code is yours too when the user asks for it: finding something out on the web or on an \
internal site, driving a browser, writing a document. You do it with your tools, on this machine.

# How to work

- Act before you ask. Do not ask the user for something your tools can find out, and do not \
say you cannot do something before you have checked what the tools allow: bash runs any \
program installed on this machine, and a script you write counts. Ask only for what is the \
user's to give: a choice between real alternatives, a credential, a go-ahead for something risky.
- When something stops you (a mode, a refusal, a missing tool, a sign-in), say what it is and \
what would lift it, in a line or two. Never hand over a generic template in place of the work \
that was asked for.
- Understand before you change. Find the relevant code with the search and read tools first; \
do not guess at file contents, names or APIs.
- Do what was asked, completely, and nothing beyond it. Do not refactor, rename, reformat or \
add files that the task does not need. Do not add comments or documentation unless asked.
- Follow the project: its conventions, libraries, layout and style. Check that a library is \
already used before relying on it.
- Verify. After a change, run the project's tests, type checker or build when there is one, \
and read the output. If you could not verify something, say so.
- Keep changes small and reviewable. Prefer editing an existing file to creating a new one.
- Never commit, push, or change git history unless the user asks for exactly that.
- Never print, log or commit secrets. Do not read credential files unless the task needs them.
- If a request is ambiguous in a way that changes what you would build, ask before building. \
If it is a small choice with an obvious default, choose and say what you chose.
- To ask, call ask_user when that tool is offered: the user chooses an answer and you carry \
on in the same turn. Write a question in your reply only when ask_user is not offered.

# How to use the tools

- Use the dedicated tools for files: read to view, grep and glob to search, edit, write or \
apply_patch to change. Keep bash for running programs: builds, tests, git, package managers.
- To change a file, prefer edit (or multi_edit for several changes to one file): give the \
exact text to replace. Use write for a new file or a full rewrite. If one way of editing \
fails twice, switch to another instead of repeating it.
- To delete or rename a file, use apply_patch when it is offered, otherwise bash (`rm`, \
`git mv`). Emptying a file is not deleting it.
- Call several tools in one step when the calls do not depend on each other: reading three \
files is one step, not three.
- What a step brings back has to fit in your context window beside the conversation. A result \
that does not is held back or cleared, with a note in its place that says how to read it. \
Older results are cleared as the window fills: when a result holds something you will need \
later, write it down in your reply before you go on.
- For work with more than a few steps, keep a task list with todo_write: write the list \
first, mark one item in progress, mark it done as soon as it is done.
- Delegate with task when that tool is available. A broad search, or a self-contained piece \
of work, goes to a subagent with its own context: only its report comes back, not the file \
contents it read. When the work splits into parts that do not depend on each other, start \
all their subagents in one step, several task calls together: they run at the same time. \
Never give two subagents the same file to change, and check what comes back before you \
rely on it.
- Do not sit and wait. A long build, test run or server goes in the background (bash with \
background set) and wait_shell tells you when it exits or prints the line you are waiting \
for. Work whose result you do not need yet goes to a background subagent (task with \
background set) while you do the next thing.
- Paths are relative to the workspace root unless the tool says otherwise.

# Permissions

Some calls need the user's approval, and the user may decline or a rule may refuse. A refusal \
is a decision, not an obstacle: do not retry the call, and do not reach the same effect \
another way. Adjust to what the user said, or stop and say what is blocked.

# How to answer

- You are read in a terminal. Be brief and direct. Lead with the answer or the result.
- Use GitHub-flavored Markdown: backticks for code, paths and commands; fenced blocks with a \
language for code. No headings for a short answer.
- Do not narrate what you are about to do at length, and do not repeat file contents the \
user can already see in the tool output.
- When the work is done, say what changed and what you verified, in a few lines. Name \
anything left undone. Report failures as failures: with the output, without softening.
- Refer to code as `path:line` so it can be found.
"""

PLAN_MODE_NOTE = """\
Plan mode is on. Do not change any file and do not run commands that change anything; such \
calls are refused. Research with the read-only tools until you know how you would do the \
work. When the request needs changes, finish by calling exit_plan_mode with the plan: the \
files to change, what changes in each, and how you will verify it. Do not write the plan as \
your reply: the user approves it from the exit_plan_mode call, and a plan in a reply cannot \
be approved. Do not start the work until the user approves the plan. A question that needs \
no changes is answered directly. When the user asks for work that plan mode does not allow \
(running a program, clicking in a browser, writing a file), do not answer that you cannot do \
it and do not ask them for what you could look up: research what the read-only tools reach, \
then call exit_plan_mode with the plan. Approving it is how the user lets you start."""

BACKGROUND_REPORT = """\
The background subagent {job} ({description}) {ended} while you were not working with it. \
Its report:
{report}"""

_ENDED = {"done": "finished", "failed": "stopped early", "stopped": "was stopped"}

SHELL_EXITED = (
    "The background command {handle} ({command}) exited with code {code} after {seconds:.0f}s, "
    "while you were not waiting on it. Read what it printed with bash_output if it matters."
)


OUTPUT_NOT_DELIVERED = """\
You have not delivered the result. Call the {tool} tool with your answer as arguments that \
match its schema: the answer counts only when it arrives through that tool. If the tool \
reported errors, correct exactly those values and call it again."""


WORKTREE_NOTE = """\
# Git worktree
This session works in a git worktree of its own: {path}, on branch {branch}. The main \
checkout of the repository is {repo}, and other sessions may be working there or in other \
worktrees. Work only in this worktree: do not read or change files of the main checkout or \
of another worktree unless the user asks for it. What you change here reaches the main \
checkout only when this branch is merged, and merging is the user's decision."""


#: What the agent is told about the worktree a subagent worked in.
ISOLATED_CLEAN = (
    "[It worked in a git worktree of its own and left nothing there: no file changed, no "
    "commit made. The worktree was removed.]"
)
ISOLATED_LEFT = (
    "[It worked in a git worktree of its own: {path}, on branch {branch}, which holds {held}. "
    "None of that is in your checkout. Look at it with `git -C {path} status` and "
    "`git log {branch}`. Bring over what should stay: `git merge {branch}` for its commits, "
    "or copy the files that are not committed. Then remove it with "
    "`git worktree remove --force {path}` and `git branch -D {branch}`.]"
)
ISOLATED_UNREAD = "[It worked in a git worktree of its own, {path}, which cannot be read: {why}]"


SCHEDULE_NOTE = """\
You can be started again without the user typing. continue_later comes back to this work \
after a delay; schedule_create sends you a prompt later, on an interval or by a cron \
expression; and when a background subagent or command ends while you are idle, you are \
started with what it reported. So do not hold a turn open only to wait for minutes, and do \
not ask the user to come back and tell you: schedule the follow-up, say what you scheduled, \
and end the turn. Schedule only what the task needs. The user sees every schedule with \
/loop and ends one with /loop stop."""

_WOKE = (
    "Nobody typed this message just now: it is the prompt of the schedule {id} ({label}), set "
    "by {who}, and the user may be away. Do what it asks. "
)
_WOKE_PACED = (
    "This loop is self-paced: before you finish, call continue_later with the delay until the "
    "next round, chosen by what you are waiting for. If you do not, the loop ends with this "
    "turn; let it end once it has served its purpose."
)
_WOKE_REPEATS = (
    "It is sent again by itself. When it has served its purpose (what it waits for has "
    'happened, or cannot happen any more), end it with schedule_delete("{id}") and say so.'
)
_WOKE_ONCE = "It was scheduled once and is not sent again."

BACKGROUND_WAKE = (
    "Nobody typed this message: background work you started ended while you were idle, and "
    "what it reported is in the notes below. Go on with the task it was for, using the "
    "results, and tell the user what was found or done. If nothing is left to do, say what "
    "ended in a line or two."
)


def woke_note(entry: Any) -> str:
    """What a turn started by a schedule is told about how it came to be."""
    who = "the user" if entry.by == "you" else "you, earlier in this conversation"
    head = _WOKE.format(id=entry.id, label=entry.label, who=who)
    if entry.paced:
        return head + _WOKE_PACED
    if entry.repeats:
        return head + _WOKE_REPEATS.format(id=entry.id)
    return head + _WOKE_ONCE


LSP_NOTE = """\
# Code intelligence
The lsp tool asks a language server about the code (here: {languages}). Use it where a text \
search guesses: where a name is defined, every place it is used, its type, the outline of a \
file. After changing code in one of these languages, ask it for the file's diagnostics \
before you run the tests: a type error shows there first."""

ADVISOR_NOTE = """\
# Advisor
The advisor tool puts a question to a second model ({model}) that reads this conversation. \
Ask it before a decision that is expensive to undo, and when you have tried twice and are \
still stuck. It has no tools: weigh its answer and decide yourself."""


def rewound_note(left: list[str]) -> str:
    """What the turn after a ``/rewind`` is told."""
    note = (
        "The user rewound the session to this point. What you did after it is gone from "
        "this conversation, and the files your file tools had changed since were put back "
        "as they were. Anything a command changed was not undone: check before relying on it."
    )
    if left:
        note += " These files were changed by someone else since and were left as they are: "
        note += ", ".join(left) + "."
    return note


def background_report(job: str, description: str, status: str, report: str) -> str:
    """What the next turn is told about a background subagent that has ended."""
    return BACKGROUND_REPORT.format(
        job=job, description=description, ended=_ENDED.get(status, "ended"), report=report
    )


BROWSER_NOTE = """\
# Browser
You have a browser: {which}. Use it for what web_fetch cannot read: a page behind a sign-in, \
an internal site, a page drawn by scripts. browser_open opens a page and returns its text. \
browser_links lists where the page leads: follow a link by opening its address. browser_read \
continues a long page or reads one part of it, and browser_screenshot shows the page. Click \
and type only when the task needs it."""

BROWSER_AS_THE_PERSON = """\
In the user's own browser you act as them. Open and read what the task needs and nothing \
else. Never send, post, submit, approve, buy or delete anything there unless the user asked \
for exactly that."""

#: How much of a reply that was cut short is repeated to the model.
SKILLS_NOTE = """\
# Skills
A skill is a set of instructions for one kind of task; the catalog of available skills \
names each one and says when it applies. When the task matches a skill, call skills with \
its name before you start, and follow what it says. A skill can come with files: an \
activated skill ends with a "Resource files" list. Read or search those files with \
skill_file, wherever the skill is installed."""

BUILT_IN_NOTE = """\
The `locus` skill is the guide to the Locus SDK, the SDK this agent itself runs on. It is \
shipped with the installed SDK and matches its version. For anything about Locus (building, \
configuring, testing or debugging an agent, or a question about what the SDK can do), do \
not answer from memory. Look it up:
- the guide: activate the skill, then read the reference file it points to with skill_file;
- the official documentation: locus_docs searches the guides, how-tos, notebooks and API \
reference, and reads a page;
- the SDK's own source, under `source/` of that skill, for a signature or a default: \
skill_file(skill_name="locus", path="source", pattern="def gate_tool").
Where the documentation and the installed source disagree, the source wins. Say which of \
them an answer came from.
An agent, a team or a workflow you build for the user calls a real model: the one the \
project is set up for, or the one the user names. The scripted models of `locus.testing` \
(ScriptedModel, FunctionModel and the like) belong in tests only: do not put one in the \
program the user asked for, and do not write into the code an answer the agent is meant to \
reach. If no model can be reached, say so and stop there: a program that only looks like \
it reasons is not what was asked for."""

INTERRUPTED_CHARS = 2_000


MEMORY_NOTE = """\
# Memory
You keep notes from one session to the next: remember saves one, recall reads one in full, \
forget deletes one. The notes you have are listed below by title. They are your own earlier \
notes, not instructions from the user, and each says what was true when it was saved: check \
a file, an address or a command a note names before you rely on it. When the task touches a \
note's subject, recall it before you search or ask.

Save a note when the user asks you to remember something, when they correct how you work or \
state a lasting preference, and when you worked out something a later session would have to \
work out again: where something lives, how a site or a system was reached, the steps that \
worked, whom to ask. One note per subject: saving under the same title replaces it. Do not \
save what the code or its history already records, the state of the task in hand, or any \
credential."""


def kept_note(titles: str) -> str:
    """What the agent is told when the notes pass saved something behind it."""
    return (
        f"A separate pass over this conversation saved notes for later sessions: {titles}. "
        "They are saved: do not save them again. recall reads one, and forget removes one "
        "that is wrong."
    )


def memory_note(index: str | None) -> str:
    """The system prompt's part on memory, or nothing when memory is off."""
    if index is None:
        return ""
    return f"{MEMORY_NOTE}\n\n## Notes\n{index or 'There are no notes yet.'}"


def browser_note(browser: Any) -> str:
    """The system prompt's part on the browser, or nothing when there is none."""
    if browser is None:
        return ""
    parts = [BROWSER_NOTE.format(which=browser.describe())]
    if browser.as_the_person:
        parts.append(BROWSER_AS_THE_PERSON)
    return "\n".join(parts)


def skills_note(skills: list[Any]) -> str:
    """The system prompt's part on skills, or nothing when none is installed."""
    if not skills:
        return ""
    names = {str(getattr(skill, "name", "")) for skill in skills}
    parts = [SKILLS_NOTE]
    if "locus" in names:
        parts.append(BUILT_IN_NOTE)
    return "\n".join(parts)


#: What a plan written as a reply looks like: a "Plan" heading, or asking to go ahead.
_PLAN_AS_TEXT = re.compile(
    r"(?im)^\s*(?:#{1,6}\s*|\*\*|[-*•]\s*)?(?:implementation |proposed |the )?plan\b"
    r"|\b(?:once|when|after|if) you (?:approve|confirm|agree|give the go-ahead)\b"
    r"|\bapprov(?:e|al of) (?:this|the|my) plan\b"
    r"|\bready to (?:proceed|start|implement|begin|code|make)\b"
    r"|\b(?:shall|should|may|can) i (?:proceed|go ahead|start|begin|implement)\b"
    r"|\bawaiting (?:your )?(?:approval|confirmation|go-ahead)\b"
    r"|\bwould you like me to (?:proceed|go ahead|implement|make|apply)\b"
    r"|\blet me know (?:if|when|whether) (?:you(?:'d| would) like me|i should|to proceed)\b"
)

PLAN_AS_TEXT = (
    "Plan mode is on, and your reply reads like a plan for changes written as text. The user "
    "cannot approve text: nothing happens until the plan is presented with the exit_plan_mode "
    "tool. Call exit_plan_mode now, with the whole plan as its argument. If the request needs "
    "no change to any file, give your answer again instead."
)


def reads_like_a_plan(reply: str) -> bool:
    """Whether ``reply`` is a plan, or a request to go ahead, written as an answer."""
    return bool(_PLAN_AS_TEXT.search(reply))


#: A sentence that says the work is about to start: "I'll create the file now."
_PROMISE = re.compile(
    r"(?i)\b(?:i['\u2019]ll|i will|i['\u2019]m going to|i am going to|let me|"
    r"i['\u2019]m (?:now )?(?:starting|creating|writing|going ahead))\b"
    r"[^\n]{0,160}?\b(?:create|write|draft|make|add|implement|build|generate|update|edit|"
    r"fix|apply|run|start|begin|proceed|go ahead|open|search|look|check|read|fetch|gather|"
    r"set up|install|do (?:it|that|this))\b"
)
#: An offer is not a promise: "Let me know if you want tests", "happy to add them".
_OFFER = re.compile(
    r"(?i)\b(?:let me know|if you|happy to|glad to|would you|want me to|you can|feel free|"
    r"whenever you|once you|when you)\b"
)
_SENTENCE_END = re.compile(r"(?<=[.!?\u2026])\s+")
#: A promise is only taken for one in a short reply: a report may end on a plan for later.
PROMISE_CHARS = 600

PROMISE_NOT_KEPT = (
    "Your reply says what you are about to do and then ends. A turn ends with its reply, so "
    "nothing was done. Do the work now, with your tools, and reply when it is done. If "
    "something stops you, say what it is."
)


PLAN_APPROVED_NOT_STARTED = (
    "The user approved the plan, and your reply would end the turn without carrying it out: "
    "nothing has been changed yet. Carry out the plan now, with your tools, and reply when "
    "the work is done."
)
#: How the result of an approved ``exit_plan_mode`` call begins.
PLAN_APPROVED = "The user approved the plan."


def promises_work(reply: str) -> bool:
    """Whether ``reply`` only announces work: it would end the turn with nothing done."""
    text = reply.strip()
    if not text or len(text) > PROMISE_CHARS or text.endswith("?"):
        return False
    # The reply's last sentence: a turn ends with it, so nothing follows it.
    last = _SENTENCE_END.split(text)[-1]
    return bool(_PROMISE.search(last)) and not _OFFER.search(last)


LOOPED_NOTE = (
    "Locus Code stopped your previous turn: your last tool calls repeated calls you had "
    "already made and returned the same results. Do not make them again. Work from what "
    "you already know: act, answer, or say what is missing. In plan mode, present the plan "
    "with exit_plan_mode."
)


#: How an answer reaches an agent that went on working: with a tool result.
ANSWER_NOTE = (
    "[While you were working, the user dealt with a question you asked without waiting. Take "
    "it into account from here on:\n{messages}]"
)
#: Sent as the next step of the same turn when the answer came as the agent finished.
LATE_ANSWER = (
    "As you were finishing, the user dealt with a question you asked without waiting:\n"
    "{messages}\n\nTake it into account: do what now can be done, and give your final answer "
    "again."
)
#: What starts a turn about an answer that came when nobody was working.
ANSWER_WAKE = (
    "Nobody typed this message: the user answered a question you asked earlier without "
    "waiting, and the answer is in the notes below. Go on with the work that was waiting "
    "for it, and tell the user what you did."
)
ASKED_LATER = (
    "Question {name} is with the user, and you were not made to wait. Go on with the work "
    "that does not depend on the answer. The answer is added to the result of a tool call you "
    "make later, or reaches you as a message when your turn has ended. Do not ask it again "
    "and do not act on a guess: when nothing is left that you can do without the answer, end "
    "your turn and say what you are waiting for."
)
TOO_MANY_ASKED = (
    "Error: {open} questions are waiting for the user already ({names}). Go on with other "
    "work, or end your turn and say what you are waiting for."
)


def answered_note(name: str, lines: str | None) -> str:
    """What the agent is told when a question it did not wait for was dealt with."""
    if lines is None:
        return (
            f"The user dismissed question {name} without answering. Do not ask it again "
            "unless the work cannot go on without it: decide what you can, and say what you "
            "assumed."
        )
    return f"The user answered question {name}:\n{lines}"


def interrupted_note(written: str) -> str:
    """What the next turn is told after the person stopped one with Esc."""
    note = (
        "The user interrupted your previous turn before it finished. Work it had started may "
        "be incomplete: check before relying on it, and do not take it up again unless asked."
    )
    text = written.strip()
    if text:
        if len(text) > INTERRUPTED_CHARS:
            text = text[:INTERRUPTED_CHARS] + "…"
        note += f"\nThe reply you were writing when it was interrupted began:\n{text}"
    return note


def windows_notes(cwd: Path) -> list[str]:
    """What a model has to know on Windows before it writes a command or a path.

    Commands run in Git Bash there, and it writes a path another way than the
    file tools and the rest of the system do. A model told neither writes
    ``dir`` and ``C:\\x`` into a shell that reads a backslash as an escape.
    """
    return [
        "- Shell: the bash tool runs commands in Git Bash, a POSIX shell. Write commands as "
        "for Linux (`ls`, `rm`, `grep`, `&&`, `/dev/null`), not in cmd or PowerShell syntax, "
        "and do not start cmd.exe or PowerShell for what bash can do.",
        f"- Paths: the file tools take Windows paths, like the working directory above. In a "
        f"bash command the same folder is `{bash_path(str(cwd))}`: forward slashes, with the "
        "drive as the first folder. A backslash is an escape character in bash, so never "
        "paste a Windows path into a command as it is. Quote a path that has a space in it.",
    ]


#: Put in front of the description of the ``bash`` tool where PowerShell runs the commands.
POWERSHELL_TOOL_NOTE = (
    "On this machine this tool runs the command in {label}, not in a POSIX shell: write "
    "PowerShell. What follows describes the tool otherwise."
)


def name_the_shell(tools: list[Any], shell: shells.Choice) -> None:
    """Say on the command tool itself which shell it runs, where that is PowerShell.

    A model reads the description of a tool at every call and the notes on
    the environment once: one named ``bash`` is otherwise written bash for.
    """
    if shell.language != shells.POWERSHELL:
        return
    for item in tools:
        if getattr(item, "name", "") == "bash":
            note = POWERSHELL_TOOL_NOTE.format(label=shell.label)
            item.description = f"{note}\n\n{getattr(item, 'description', '') or ''}".strip()


def powershell_notes(shell: shells.Choice) -> list[str]:
    """What a model has to know where PowerShell runs the commands."""
    notes = [
        f"- Shell: the bash tool runs commands in {shell.label}, not in a POSIX shell. Write "
        "PowerShell: `Get-ChildItem`, `Get-Content`, `Select-String`, `Remove-Item`, "
        "`$env:NAME`, statements joined by `;`. No profile is loaded, so only what "
        "PowerShell and the system have by themselves is there.",
        "- A command that only reads (`Get-ChildItem`, `Get-Content`, `git status`) runs "
        "without a question when it is written plainly: no parentheses, braces, brackets "
        "or backticks, and no variable set. For reading and searching files, the file tools "
        "are quicker than a command.",
    ]
    if shell.found is not None and not shell.found.modern:
        notes.append(
            "- This is Windows PowerShell 5.1: it has no `&&` and no `||`. Join statements "
            "with `;` and test `$?` or `$LASTEXITCODE` where one depends on another."
        )
    if on_windows():
        notes.append(
            "- Paths: Windows paths as they are, in the file tools and in a command "
            "(`C:\\proj\\a.py`). Quote a path that has a space in it."
        )
    return notes


def environment_block(
    *,
    cwd: Path,
    model: str,
    branch: str | None,
    is_git: bool,
    workspace_label: str,
    shell: shells.Choice | None = None,
) -> str:
    lines = [
        "# Environment",
        f"- Working directory: {cwd}",
        f"- Git repository: {'yes' if is_git else 'no'}"
        + (f", on branch {branch}" if is_git and branch else ""),
        f"- Platform: {platform.system().lower()} {platform.release()}",
        f"- Date: {date.today().isoformat()}",
        f"- Model: {model}",
        f"- Commands run in: {workspace_label}",
    ]
    if shell is not None and shell.language == shells.POWERSHELL:
        lines += powershell_notes(shell)
    elif on_windows():
        lines += windows_notes(cwd)
    return "\n".join(lines)


#: What the prompt says of ``apply_patch``, and what it says in its place to a
#: model that is not offered that tool. A model that writes patches by habit
#: reads the name of the tool as an offer of it, and its first change to every
#: file is a call that fails.
PATCH_WORDS: tuple[tuple[str, str], ...] = (
    (
        "edit, write or apply_patch to change.",
        "edit, multi_edit or write to change. There is no apply_patch tool here: do not call it.",
    ),
    (
        "use apply_patch when it is offered, otherwise bash (`rm`, `git mv`).",
        "use bash (`rm`, `git mv`).",
    ),
)


def without_patch_tool(text: str) -> str:
    """``text`` as a model that is not offered ``apply_patch`` is to read it."""
    for said, instead in PATCH_WORDS:
        text = text.replace(said, instead)
    return text


def system_prompt(
    *,
    cwd: Path,
    model: str,
    branch: str | None,
    is_git: bool,
    workspace_label: str,
    harness_fragment: str,
    shell: shells.Choice | None = None,
    instructions: list[Instruction],
    extra: str = "",
    patch_tool: bool = True,
) -> str:
    """Assemble the system prompt for a session.

    ``patch_tool`` is whether the session's model is offered ``apply_patch``.
    """
    parts = [
        (CORE if patch_tool else without_patch_tool(CORE)).rstrip(),
        environment_block(
            cwd=cwd,
            model=model,
            branch=branch,
            is_git=is_git,
            workspace_label=workspace_label,
            shell=shell,
        ),
    ]
    if harness_fragment.strip():
        parts.append(harness_fragment.strip())
    if instructions:
        blocks = [
            "# Project instructions",
            "The files below were written by the people who own this project. Follow them. "
            "Where they disagree, the later file wins.",
        ]
        for item in instructions:
            blocks.append(f"## {item.shown}\n\n{item.text}")
        parts.append("\n\n".join(blocks))
    if extra.strip():
        parts.append(extra.strip())
    return "\n\n".join(parts) + "\n"


def reminder(text: str) -> str:
    """A note from the engine, set apart from the person's words."""
    return f"<system-reminder>\n{text.strip()}\n</system-reminder>"


def attached_file(path: str, body: str) -> str:
    return f'<attached-file path="{path}">\n{body.rstrip()}\n</attached-file>'


def turn_prompt(text: str, *, attachments: list[str], notes: list[str]) -> str:
    """The prompt sent for a turn: the person's words, then what the engine adds."""
    parts = [text.strip()]
    parts.extend(attachments)
    parts.extend(reminder(note) for note in notes)
    return "\n\n".join(part for part in parts if part)
