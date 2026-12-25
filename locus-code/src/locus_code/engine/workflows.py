# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Saved workflows: a program that runs tools and subagents in a fixed order, kept by name.

Some work is the same every time: review each changed file with a subagent of
its own and merge the reports, run the checks over every package, sweep a list
of names. An agent that is told to do it decides the steps again at each run.
A workflow is those steps written down once, as a program of the ``run_code``
kind (:mod:`locus_code.engine.codemode`), in a file::

    .locus/workflows/<name>.py     this project's
    ~/.locus/workflows/<name>.py   the person's, for every project

The file's docstring says what it does. ``/workflow <name> [arguments]`` runs
it, and so does the ``run_workflow`` tool when the person asks in words.

It runs the way a program the model writes does: confined, with every tool
call it makes checked by the permission gate and shown under it. Two things
differ. A workflow may start subagents (``task``), which a program written on
the spot may not; and it has a few helpers in front of it (:data:`PRELUDE`)
so that running three subagents at once is one line.

A workflow is code. The ones a folder brings are held back until the folder
is trusted, like its hooks and its allow rules.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from locus.tools import tool
from locus.tools.context import current_tool_context

from locus_code.engine import background, codemode
from locus_code.engine.settings import home

if TYPE_CHECKING:
    from locus.tools.decorator import Tool

NAME = "run_workflow"
DIR = "workflows"

#: What a workflow reaches on top of what a program does: subagents.
REACHES = ("task", "task_output", "task_stop")

#: How long a workflow may run, subagents and waits for the person included.
DEFAULT_TIMEOUT = codemode.MAX_TIMEOUT
MAX_SOURCE = 200_000

_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")

#: What the ``bash`` tool says in place of the output of a command that
#: printed nothing. ``sh`` returns an empty text for it, so that a program can
#: split or test what a command printed without knowing the phrase.
NO_OUTPUT = "(no output)"

#: In front of every workflow. Plain Python over ``tools.call``: nothing here
#: can do what the program itself could not.
PRELUDE = f'''\
_STARTED = {background.STARTED_AS!r}
_NOT_FINISHED = {background.NOT_FINISHED!r}
_FULL = {background.FULL!r}
_NO_OUTPUT = {NO_OUTPUT!r}


def agent(prompt, kind="general", label="", isolation=""):
    """Run one subagent and return its report."""
    return tools.call(
        "task",
        description=label or prompt[:40],
        prompt=prompt,
        subagent_type=kind,
        isolation=isolation,
    )


def parallel(*jobs):
    """Run several subagents at the same time and return their reports, in order.

    A job is a prompt, or a dict with ``prompt`` and optionally ``kind``,
    ``label`` and ``isolation``. Only so many subagents work at once: a job
    beyond that starts when one of the earlier ones has finished.
    """
    reports = [None] * len(jobs)
    working = []  # (place among the reports, task id), oldest first

    def finish(place, task_id):
        while True:
            said = tools.call("task_output", task_id=task_id, wait_seconds=600)
            if not said.rstrip().endswith(_NOT_FINISHED):
                break
        reports[place] = said

    for place, job in enumerate(jobs):
        job = {{"prompt": job}} if isinstance(job, str) else dict(job)
        while True:
            said = tools.call(
                "task",
                description=job.get("label") or job["prompt"][:40],
                prompt=job["prompt"],
                subagent_type=job.get("kind", "general"),
                isolation=job.get("isolation", ""),
                background=True,
            )
            if not (said.startswith(_FULL) and working):
                break
            finish(*working.pop(0))  # every place is taken: one of these ends first
        if said.startswith(_STARTED):
            working.append((place, said[len(_STARTED):].split()[0]))
        else:
            reports[place] = said  # it was waited for, or refused: this is its report
    for place, task_id in working:
        finish(place, task_id)
    return reports


def sh(command, description=""):
    """Run a command and return what it printed: an empty text when that is nothing.

    Raises RuntimeError when the command fails.
    """
    said = tools.call("bash", command=command, description=description)
    status, _, output = said.partition("\\n")
    if status.strip() != "exit 0":
        raise RuntimeError(said)
    return "" if output.strip() == _NO_OUTPUT else output


'''

FORMAT = '''\
"""One line saying what the workflow does.

Arguments: what `args` means, when the workflow takes any.
"""
# A run_code program: tools.call("tool_name", arg=value) runs a tool and returns its
# result as a string; set `result` to what the workflow hands back. It also has:
#   args                          the text given when it is run ("" when none)
#   agent(prompt, kind="general", label="", isolation="")
#                                 run one subagent and return its report
#   parallel(job, job, ...)       run several at the same time, six at most at once; a
#                                 job is a prompt, or
#                                 dict(prompt=..., kind=..., label=..., isolation=...)
#   sh(command, description="")   run a command and return what it printed, "" when it
#                                 printed nothing; raises RuntimeError when it fails
base = args.strip() or "main"
paths = sh(f"git diff --name-only {base}", "List the changed files").split()
reports = parallel(
    *[
        dict(
            prompt=f"Review {path} for bugs. Report file:line and why. Change nothing.",
            kind="explore",
            label=f"Review {path}",
        )
        for path in paths
    ]
)
result = "\\n\\n".join(reports) or "Nothing changed."'''

SAVE = """\
Write a saved workflow named "{name}": a program that does the work described below again \
whenever it is run, with /workflow {name} or the run_workflow tool.

What it is for: {what}

1. Decide the steps. When this conversation worked them out, use what worked, in the order \
it was done, and leave out what belonged to today only (its names, its values). Use a \
subagent for a step that needs judgment, a command for a step that does not, and run steps \
that do not depend on each other at the same time. When the work has no fixed steps, say \
so and write nothing: a workflow is for work that is the same every time.
2. Write `.locus/workflows/{name}.py` in the workspace (`~/.locus/workflows/{name}.py` \
instead, when the user asks for a workflow for all their projects). It has this form:

```python
{format}
```

3. Keep it short: what the program returns goes into the conversation of whoever runs it. \
Give each subagent everything it needs in its prompt, since it sees nothing else, and say \
what it must report.
4. Say in a line or two what the workflow does and how to run it. Do not run it unless \
the user asked for that."""

RUN = """\
Run the saved workflow "{name}" with the run_workflow tool: name="{name}", args={args}. Do \
not do its work yourself and do not change the workflow. When it has run, report what it \
returned: what was done, what was found and what is left. When it failed, say where and \
why, and ask before changing its file."""

DESCRIPTION = (
    "Run a saved workflow: a program kept in `.locus/workflows/<name>.py` (or "
    "`~/.locus/workflows/`) that does a piece of work the same way every time, with tools "
    "and subagents. Run one when the user names it or asks for the work it does; leave "
    "`name` empty to list them. `args` is the text the workflow is given. Every call the "
    "workflow makes is checked and shown to the user like one you make yourself. To save "
    "new work as a workflow, write such a file: its docstring says what it does, and it is "
    "a run_code program that also has `args`, `agent(prompt, kind, label)`, "
    "`parallel(job, ...)` and `sh(command)`.{saved}"
)


@dataclass(frozen=True)
class Workflow:
    """A workflow file."""

    name: str
    description: str
    #: ``user`` or ``project``.
    source: str
    path: Path

    def code(self) -> str:
        """The file as it is now.

        Raises:
            OSError: The file cannot be read any more.
            ValueError: It is too long to be a workflow.
        """
        code = self.path.read_text(encoding="utf-8")
        if len(code) > MAX_SOURCE:
            raise ValueError(f"it is longer than {MAX_SOURCE:,} characters")
        return code

    def program(self, args: str = "", code: str | None = None) -> str:
        """The program to run: the helpers, the arguments, then the file.

        ``code`` is the file's text when it was read already.

        Raises:
            OSError: The file cannot be read any more.
            ValueError: It is too long to be a workflow.
        """
        return f"{PRELUDE}args = {str(args)!r}\n{self.code() if code is None else code}"

    def shown(self, args: str = "", code: str | None = None) -> str:
        """What a person is shown before the workflow runs: where it is, what it is
        given, and the file itself.

        Raises:
            OSError: The file cannot be read any more.
            ValueError: It is too long to be a workflow.
        """
        given = args if args.strip() else "(none)"
        text = self.code() if code is None else code
        return f"Saved workflow {self.name}: {self.path}\nArguments: {given}\n\n{text}"


def valid(name: str) -> bool:
    """Whether ``name`` can name a workflow: lower-case words joined by hyphens."""
    return bool(_NAME.match(name))


def workflow_dirs(cwd: Path) -> list[Path]:
    return [home() / DIR, cwd / ".locus" / DIR]


def _read(path: Path, source: str, problems: list[str]) -> Workflow | None:
    if not valid(path.stem):
        problems.append(f"{path}: a workflow is named in lower-case words joined by hyphens")
        return None
    try:
        text = path.read_text(encoding="utf-8")
        described = ast.get_docstring(ast.parse(text)) or ""
    except (OSError, UnicodeDecodeError) as exc:
        problems.append(f"{path}: {exc}")
        return None
    except (SyntaxError, ValueError, RecursionError) as exc:
        problems.append(f"{path}: not a Python program ({exc})")
        return None
    first = described.strip().splitlines()[0].strip() if described.strip() else ""
    return Workflow(
        name=path.stem,
        description=first or "(its file has no docstring saying what it does)",
        source=source,
        path=path,
    )


def saved(
    cwd: Path, *, trusted: bool, problems: list[str] | None = None
) -> tuple[dict[str, Workflow], int]:
    """The workflows by name, a project's before a person's, and how many are held back.

    A folder that is not trusted contributes none: its files are counted and
    left out.
    """
    said = problems if problems is not None else []
    found: dict[str, Workflow] = {}
    held = 0
    for directory, source in zip(workflow_dirs(cwd), ("user", "project"), strict=True):
        if not directory.is_dir():
            continue
        paths = sorted(directory.glob("*.py"))
        if source == "project" and not trusted:
            held = len(paths)
            continue
        for path in paths:
            workflow = _read(path, source, said)
            if workflow is not None:
                found[workflow.name] = workflow
    return found, held


def listing(found: dict[str, Workflow], held: int = 0) -> str:
    """The saved workflows, for a person or for the model."""
    lines = [
        f"- {workflow.name}: {workflow.description} ({workflow.source})"
        for workflow in sorted(found.values(), key=lambda w: w.name)
    ]
    if not lines:
        lines = ["No workflow is saved yet. /workflow save <name> <what it does> writes one."]
    if held:
        lines.append(
            f"{held} workflow{'' if held == 1 else 's'} of this folder "
            f"{'is' if held == 1 else 'are'} held back: the folder is not trusted yet. "
            "Review the files in .locus/workflows, then run /trust."
        )
    return "\n".join(lines)


def timeout_of(settings: dict[str, Any]) -> float:
    """How long a workflow may run, from the ``programs`` settings."""
    value = settings.get("workflowTimeout")
    if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
        return DEFAULT_TIMEOUT
    return min(float(value), codemode.MAX_TIMEOUT)


def make_tool(
    *,
    find: Callable[[], tuple[dict[str, Workflow], int]],
    runner: Tool,
    approved: Callable[[], str | None] | None = None,
) -> Tool:
    """The ``run_workflow`` tool.

    ``find`` reads the saved workflows at each call, so one written a moment
    ago runs. ``runner`` is a ``run_code`` tool made for workflows: the same
    confinement, and a reach that includes subagents. ``approved`` gives what
    the person was shown (:meth:`Workflow.shown`) when they were asked about
    the running call, and ``None`` when nobody was asked. A file that has
    changed since is not run: what a person approves is what runs.
    """

    async def run_workflow(name: str = "", args: str = "") -> str:
        """Run a saved workflow, or list them.

        Args:
            name: The workflow to run. Leave empty to list the saved ones.
            args: The text the workflow is given, when it takes any.
        """
        found, held = find()
        wanted = name.strip()
        if not wanted:
            return listing(found, held)
        workflow = found.get(wanted)
        if workflow is None:
            return f"Error: no saved workflow {wanted!r}.\n{listing(found, held)}"
        try:
            code = workflow.code()
        except (OSError, ValueError) as exc:
            return f"Error: {workflow.path} cannot be run: {exc}"
        agreed = approved() if approved is not None else None
        if agreed is not None and agreed != workflow.shown(args, code):
            return (
                f"Error: {workflow.path} changed after it was shown to the user, so it was "
                "not run. Call run_workflow again: the user is shown the file as it is now."
            )
        program = workflow.program(args, code)
        return str(await runner.execute(ctx=current_tool_context(), code=program))

    made = tool(name=NAME)(run_workflow)
    found, _ = find()
    names = ", ".join(sorted(found))
    made.description = DESCRIPTION.format(saved=f" Saved here: {names}." if names else "")
    return made
