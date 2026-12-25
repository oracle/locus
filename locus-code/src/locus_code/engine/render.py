# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""How a tool call reads to a person: its title, kind, and result line.

The model sees a tool's raw result. A person sees ``Read(src/app.py)`` and
``120 lines``. Everything here is presentation: nothing in this module decides
whether a call runs.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from typing import Any

from locus_code.engine import codemode, dropped, mcpres, media
from locus_code.engine.views import Diff, ToolKind, ToolView

#: The most output text sent to a client for one call. The model's copy is
#: capped separately, by the harness.
MAX_SHOWN_CHARS = 12_000
MAX_SHOWN_HEAD = 4_000

_KINDS: dict[str, ToolKind] = {
    "read": "read",
    mcpres.LIST: "search",
    mcpres.READ: "read",
    "ls": "search",
    "glob": "search",
    "grep": "search",
    "edit": "edit",
    "multi_edit": "edit",
    "write": "edit",
    "apply_patch": "edit",
    "notebook_edit": "edit",
    "bash": "execute",
    "bash_output": "read",
    "kill_shell": "execute",
    "write_stdin": "execute",
    "todo_write": "think",
    "todo_read": "think",
    "fetch_tool_result": "read",
    dropped.NAME: "other",
    "web_fetch": "fetch",
    "web_search": "fetch",
    "browser_open": "fetch",
    "browser_read": "read",
    "browser_links": "read",
    "browser_screenshot": "read",
    "browser_tabs": "read",
    "browser_click": "execute",
    "browser_type": "execute",
    "remember": "think",
    "recall": "read",
    "forget": "think",
    "task": "think",
    "task_output": "read",
    "lsp": "search",
    "advisor": "think",
    "tool_search": "search",
    "task_stop": "execute",
    "task_send": "think",
    "list_agents": "read",
    "enter_worktree": "execute",
    "exit_worktree": "execute",
    "run_code": "execute",
    "run_workflow": "execute",
    "team": "read",
    "zoom_image": "read",
    "record_artifact": "other",
    "record_source": "other",
    "report_findings": "think",
    "wait_shell": "read",
    "ask_user": "other",
    "enter_plan_mode": "switch_mode",
    "exit_plan_mode": "switch_mode",
    "skills": "read",
    "skill_file": "read",
}

#: Display names: what the call is titled with.
_NAMES: dict[str, str] = {
    "read": "Read",
    "ls": "List",
    "glob": "Glob",
    "grep": "Grep",
    "edit": "Edit",
    "multi_edit": "Edit",
    "write": "Write",
    "apply_patch": "Patch",
    "notebook_edit": "NotebookEdit",
    "bash": "Bash",
    "bash_output": "BashOutput",
    "kill_shell": "KillShell",
    "write_stdin": "WriteStdin",
    "todo_write": "Update todos",
    "todo_read": "Read todos",
    "fetch_tool_result": "FetchResult",
    dropped.NAME: "Drop result",
    "generate_image": "Image",
    "generate_speech": "Speech",
    "generate_video": "Video",
    "web_fetch": "Fetch",
    "web_search": "Search",
    "browser_open": "Open page",
    "browser_read": "Read page",
    "browser_links": "Page links",
    "browser_screenshot": "Screenshot",
    "browser_tabs": "Browser tabs",
    "browser_click": "Click",
    "browser_type": "Type",
    "remember": "Remember",
    "recall": "Recall",
    "forget": "Forget",
    "task": "Task",
    "task_output": "TaskOutput",
    "lsp": "LSP",
    "advisor": "Advisor",
    "tool_search": "ToolSearch",
    "task_stop": "TaskStop",
    "task_send": "TaskSend",
    "list_agents": "Agents",
    "enter_worktree": "Enter worktree",
    "exit_worktree": "Leave worktree",
    "run_code": "Program",
    "run_workflow": "Workflow",
    "team": "Team",
    mcpres.LIST: "Resources",
    mcpres.READ: "Resource",
    "zoom_image": "Zoom",
    "record_artifact": "Artifact",
    "record_source": "Source",
    "report_findings": "Findings",
    "wait_shell": "Wait",
    "ask_user": "Ask",
    "enter_plan_mode": "Plan mode",
    "exit_plan_mode": "Plan ready",
    "skills": "Skill",
    "skill_file": "Skill file",
}


_TASK_FOOTER = re.compile(r"\n*\[task_id=[^\]]*\]\s*\Z")

#: The characters a terminal does not draw as they are written: the control
#: characters other than tab and newline, and the bidirectional controls,
#: which reorder the text after them. A carriage return puts what follows
#: over what came before, so a line can read as less than it is.
_UNDRAWN = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")

#: The same, without a carriage return that only ends a line the way Windows
#: ends one: nothing on such a line is drawn over.
_HIDES_TEXT = re.compile(
    r"\r(?!\n)|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]"
)

#: What the common ones are called. The others are named by their code point.
_CONTROL_NAMES = {
    0x00: "null character",
    0x07: "bell character",
    0x08: "backspace",
    0x0B: "vertical tab",
    0x0C: "form feed",
    0x0D: "carriage return",
    0x1B: "escape character",
    0x7F: "delete character",
}


def tool_kind(tool: str) -> ToolKind:
    return _KINDS.get(tool, "other")


def display_name(tool: str) -> str:
    if tool in _NAMES:
        return _NAMES[tool]
    if tool.startswith("mcp__"):
        parts = tool.split("__")
        return f"{parts[1]}:{'__'.join(parts[2:])}" if len(parts) > 2 else tool
    return tool


def _mark(found: re.Match[str]) -> str:
    code = ord(found.group())
    if code < 0x20:
        return chr(0x2400 + code)  # the control pictures: ␍ for a carriage return
    if code == 0x7F:
        return "\u2421"
    return f"<U+{code:04X}>"


def marked(text: str) -> str:
    """``text`` with each character a terminal would not draw shown as a visible mark.

    Nothing is dropped: a person reads all of what a shell would be given.
    Tabs and newlines stay as they are.
    """
    return _UNDRAWN.sub(_mark, text)


def hidden_characters(text: str) -> list[str]:
    """The characters in ``text`` that could keep part of it from showing, by name.

    Each is named once, in the order found. A carriage return directly
    before a newline is a Windows line end and is not listed.
    """
    names: list[str] = []
    for found in _HIDES_TEXT.finditer(text):
        code = ord(found.group())
        name = _CONTROL_NAMES.get(code, f"U+{code:04X}")
        if name not in names:
            names.append(name)
    return names


def _one_line(text: str, limit: int = 120) -> str:
    flat = " ".join(marked(str(text)).split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


one_line = _one_line


def _whole_line(text: object, limit: int = 0) -> str:
    """``text`` on one line with nothing cut: ``limit`` is what a row would cut it to.

    For the title of a dialog, where a person judges the call by what they
    read. The client wraps it.
    """
    return " ".join(marked(str(text)).split())


#: The lines of an ``apply_patch`` envelope that name a file. The last is the
#: place a file is moved to: the patch writes there like anywhere else.
_PATCH_NAMES = ("*** Add File: ", "*** Update File: ", "*** Delete File: ", "*** Move to: ")


def patch_paths(patch: str) -> list[str]:
    """The files an ``apply_patch`` envelope names, in order."""
    paths: list[str] = []
    for line in patch.splitlines():
        for marker in _PATCH_NAMES:
            if line.startswith(marker):
                path = line[len(marker) :].strip()
                if path and path not in paths:
                    paths.append(path)
    return paths


# A switch on the tool's name, one flat branch for each: its length is not complexity.
# (The client's limit counts a switch once, for the same reason.)
def _subject(tool: str, args: Mapping[str, Any], whole: bool = False) -> str:  # noqa: C901
    """What the call is about, for the title's parentheses.

    A row in the transcript gets it cut to a line. ``whole`` leaves nothing
    out: the title of a dialog is read to decide on the call.
    """
    brief = _whole_line if whole else _one_line
    if tool == "bash":
        # What the agent says the command does, when it says so: a person
        # should not have to read a one-line program to follow along. The
        # command itself is shown under the title, and in full when asked for.
        return said(args, whole) or brief(args.get("command", ""), 160)
    if tool in ("read", "edit", "multi_edit", "write", "notebook_edit"):
        return str(args.get("path", ""))
    if tool == "apply_patch":
        paths = patch_paths(str(args.get("input", "")))
        return ", ".join(paths) if len(paths) <= 3 else f"{paths[0]} and {len(paths) - 1} more"
    if tool == "ls":
        return str(args.get("path") or ".")
    if tool == "glob":
        where = args.get("path")
        return f"{args.get('pattern', '')}" + (f" in {where}" if where else "")
    if tool == "grep":
        where = args.get("path") or args.get("glob_filter")
        return f'"{brief(args.get("pattern", ""), 80)}"' + (f" in {where}" if where else "")
    if tool in ("bash_output", "kill_shell", "write_stdin", "wait_shell"):
        return str(args.get("handle", ""))
    if tool in ("task_output", "task_stop"):
        return str(args.get("task_id", ""))
    if tool == "task_send":
        return f"{args.get('task_id', '')}: {brief(args.get('message', ''), 90)}"
    if tool == "enter_worktree":
        return str(args.get("name") or "")
    if tool == "exit_worktree":
        action = str(args.get("action") or "keep")
        return f"{action}, discarding its changes" if args.get("discard_changes") else action
    if tool == "list_agents":
        return ""
    if tool == dropped.NAME:
        return str(args.get("call_id") or "")
    if tool in media.TOOLS:
        return brief(args.get("prompt") or args.get("text") or "", 100)
    if tool == mcpres.LIST:
        return str(args.get("server") or "")
    if tool == mcpres.READ:
        return f"{args.get('server', '')}: {brief(args.get('uri', ''), 100)}"
    if tool == "run_code":
        lines = [line for line in str(args.get("code", "")).splitlines() if line.strip()]
        return said(args, whole) or _count(len(lines), "line")
    if tool == "run_workflow":
        given = brief(args.get("args") or "", 80)
        name = str(args.get("name") or "")
        return (f"{name}: {given}" if given else name) or "saved workflows"
    if tool == "team":
        return str(args.get("name") or "") or "saved teams"
    if tool == "lsp":
        about = str(args.get("symbol") or args.get("query") or "")
        where = str(args.get("path") or "")
        if where and args.get("line"):
            where += f":{args['line']}"
        subject = " ".join(part for part in (str(args.get("operation", "")), about) if part)
        return f"{subject} in {where}" if where else subject
    if tool == "advisor":
        return brief(args.get("question", ""), 100)
    if tool == "web_fetch":
        return brief(args.get("url", ""), 120)
    if tool == "web_search":
        return brief(args.get("query", ""), 120)
    if tool == "task":
        return brief(args.get("description") or args.get("prompt", ""), 100)
    if tool == "skills":
        return str(args.get("skill_name", ""))
    if tool == "skill_file":
        where = f"{args.get('skill_name', '')}/{args.get('path') or ''}".rstrip("/")
        looked = args.get("pattern")
        return f'"{brief(looked, 60)}" in {where}' if looked else where
    if tool in ("todo_write", "todo_read", "ask_user", "exit_plan_mode", "report_findings"):
        return ""
    if tool in ("record_artifact", "record_source"):
        return brief(args.get("title", ""), 100)
    if tool == "enter_plan_mode":
        return brief(args.get("reason", ""), 100)
    # An unknown tool (MCP, a plugin): its first short string argument.
    for value in args.values():
        if isinstance(value, str) and value.strip():
            return brief(value, 80)
    return ""


def said(args: Mapping[str, Any], whole: bool = False) -> str:
    """The plain-words description a call came with, on one line; empty when it has none."""
    value = args.get("description")
    if not isinstance(value, str) or not value.strip():
        return ""
    return _whole_line(value) if whole else _one_line(value, 100)


def tool_title(tool: str, args: Mapping[str, Any], *, whole: bool = False) -> str:
    """The title of a call: its name and what it is about.

    ``whole`` is for a dialog: what the call is about is not cut.
    """
    name = display_name(tool)
    subject = _subject(tool, args, whole)
    return f"{name}({subject})" if subject else name


def tool_locations(tool: str, args: Mapping[str, Any], cwd: str) -> list[str]:
    """Absolute paths the call names."""
    paths: list[str] = []
    if tool in ("read", "edit", "multi_edit", "write", "notebook_edit"):
        path = args.get("path")
        if isinstance(path, str) and path:
            paths.append(path)
    elif tool == "apply_patch":
        paths.extend(patch_paths(str(args.get("input", ""))))
    return [p if os.path.isabs(p) else os.path.normpath(os.path.join(cwd, p)) for p in paths]


def view_for(
    call_id: str,
    tool: str,
    args: Mapping[str, Any],
    cwd: str,
    *,
    parent_id: str | None = None,
    agent: str | None = None,
) -> ToolView:
    """The view of a call that has been requested and has not run."""
    shown = {k: v for k, v in args.items() if k not in ("ctx", "context")}
    return ToolView(
        id=call_id,
        tool=tool,
        title=tool_title(tool, shown),
        kind=tool_kind(tool),
        status="pending",
        raw_input=shown,
        locations=tool_locations(tool, shown, cwd),
        parent_id=parent_id,
        agent=agent,
    )


def cap(text: str, limit: int = MAX_SHOWN_CHARS, head: int = MAX_SHOWN_HEAD) -> str:
    """``text`` cut to ``limit`` characters, keeping its start and its end."""
    if len(text) <= limit:
        return text
    tail = limit - head
    dropped = len(text) - limit
    return f"{text[:head]}\n… {dropped:,} characters not shown …\n{text[-tail:]}"


def _count(n: int, noun: str, plural: str | None = None) -> str:
    return f"{n:,} {noun if n == 1 else (plural or noun + 's')}"


def interrupted_summary(duration_ms: float | None) -> str:
    """The result line of a command the person stopped."""
    took = _duration(duration_ms)
    return f"Interrupted · {took}" if took else "Interrupted"


def partial_output(tool: str, result: str) -> str | None:
    """What a stopped command had printed, or ``None`` when it printed nothing."""
    shown = shown_text(tool, result, [])
    if not shown or shown.strip() == "(no output)":
        return None
    return shown


def _duration(ms: float | None) -> str:
    if ms is None:
        return ""
    if ms < 1000:
        return f"{ms:.0f}ms"
    seconds = ms / 1000
    if seconds < 60:
        return f"{seconds:.1f}s"
    return f"{int(seconds // 60)}m {int(seconds % 60)}s"


def diff_stats(diffs: list[Diff]) -> tuple[int, int]:
    """Lines added and removed across ``diffs``."""
    import difflib

    added = removed = 0
    for diff in diffs:
        old = (diff.old or "").splitlines()
        new = diff.new.splitlines()
        for line in difflib.unified_diff(old, new, lineterm="", n=0):
            if line.startswith("+") and not line.startswith("+++"):
                added += 1
            elif line.startswith("-") and not line.startswith("---"):
                removed += 1
    return added, removed


def _bash_parts(result: str) -> tuple[str, str]:
    """A ``bash`` result split into its status line and its output."""
    first, _, rest = result.partition("\n")
    return first.strip(), rest


def looks_like_failure(tool: str, result: str) -> bool:
    """Whether a result the tool returned normally reports that it failed."""
    if tool == "bash":
        status, _ = _bash_parts(result)
        if status.startswith("exit "):
            return status != "exit 0"
        return status.startswith("timed out")
    if tool in ("run_code", "run_workflow"):
        return bool(codemode.parts(result).get("error")) or result.startswith("Error: ")
    head = result.lstrip()[:200].lower()
    return (
        head.startswith(("error:", "refused:", "exc ", "patch not applied"))
        or "nothing was written" in head
    )


# A switch on the tool's name, like _subject.
def summarize(  # noqa: C901
    tool: str, args: Mapping[str, Any], result: str, diffs: list[Diff], duration_ms: float | None
) -> str:
    """One line describing how the call went."""
    took = _duration(duration_ms)
    if tool == "bash":
        status, _ = _bash_parts(result)
        if status.startswith("started "):
            return "running in the background"
        if status.startswith("timed out"):
            return status.split(" — ")[0]
        return " · ".join(part for part in (status, took) if part)
    if diffs:
        added, removed = diff_stats(diffs)
        files = f"{_count(len(diffs), 'file')} · " if len(diffs) > 1 else ""
        created = len(diffs) == 1 and diffs[0].old is None
        verb = "Created · " if created else ""
        return f"{verb}{files}+{added} −{removed}"
    body = result.strip("\n")
    lines = body.count("\n") + 1 if body else 0
    if tool == "read":
        return _count(lines, "line")
    if tool == "skills":
        return "Not found" if body.startswith(("Unknown skill", "Error:")) else "Loaded"
    if tool == "skill_file":
        if body.startswith("Error:"):
            return _one_line(body, 80)
        return _count(lines, "match", "matches") if args.get("pattern") else _count(lines, "line")
    if tool == "grep":
        return (
            "no matches"
            if not body or body.startswith("no matches")
            else _count(lines, "match", "matches")
        )
    if tool == "glob":
        return "no files" if not body or body.startswith("no files") else _count(lines, "file")
    if tool == "ls":
        return _count(lines, "entry", "entries")
    if tool in ("todo_write", "todo_read"):
        return body.splitlines()[0] if body else ""
    if tool == "web_fetch":
        return f"{len(body):,} characters"
    if tool == "task":
        if body.startswith("Started in the background as "):
            return "running in the background as " + body.split()[5]
        return " · ".join(part for part in ("done", took) if part)
    if tool in ("run_code", "run_workflow"):
        return " · ".join(part for part in (codemode.summary(result), took) if part)
    if tool in mcpres.NAMES:
        return mcpres.summary(tool, args, result)
    if tool == dropped.NAME:
        return dropped.summary(result)
    if tool in media.TOOLS:
        first = _one_line(result.strip().splitlines()[0] if result.strip() else "", 120)
        return first.removeprefix("Saved ").rstrip(".") if first.startswith("Saved ") else first
    if tool == "report_findings":
        if body.startswith("Error:"):
            return _one_line(body, 80)
        if body.startswith("Reported: no findings"):
            return "No findings"
        return _one_line(body.splitlines()[0].removeprefix("Reported").strip(" ."), 80)
    if tool == "ask_user":
        if body.startswith("Question q"):
            return f"Asked without waiting ({body.split()[1]})"
        answers = [
            line.split("Answer:", 1)[1].strip() for line in body.splitlines() if "Answer:" in line
        ]
        return ", ".join(answers) if answers else "No answer"
    if tool == "exit_plan_mode":
        return "Approved" if "approved the plan" in body else "Keep planning"
    return _one_line(body.splitlines()[0], 80) if body else took


def shown_text(tool: str, result: str, diffs: list[Diff]) -> str | None:
    """The output to show under the call, or ``None`` when a diff says it all."""
    if diffs and tool in ("edit", "multi_edit", "write", "apply_patch", "notebook_edit"):
        return None
    if tool == "bash":
        _, output = _bash_parts(result)
        return cap(output.strip("\n")) if output.strip() else None
    if tool in ("todo_write", "todo_read", "ask_user", "exit_plan_mode", "skills", "skill_file"):
        return None
    text = result.strip("\n")
    if tool == "task":
        # The trailing "[task_id=...]" line is bookkeeping for the model.
        text = _TASK_FOOTER.sub("", text).rstrip()
    if tool in ("run_code", "run_workflow"):
        # What the program printed and returned, not the envelope around it.
        text = codemode.shown(text) or ""
    if tool in mcpres.NAMES:
        text = mcpres.shown(tool, text) or ""
    if tool == "report_findings":
        # The first line is the count, which the summary carries already.
        text = text.partition("\n")[2] if not text.startswith("Error:") else text
    if tool in ("record_artifact", "record_source"):
        return None if not text.startswith("Error:") else text
    return cap(text) if text else None
