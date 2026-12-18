# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Commands the engine runs when a prompt starts with ``/<name>``.

A command is a prompt with a name. The built-in ones are below; a project
adds its own as Markdown files in ``.locus/commands/`` (and a person in
``~/.locus/commands/``): the file name is the command, the body is the prompt,
and ``$ARGUMENTS`` in the body is replaced by what was typed after the name.
An optional front matter block sets the description::

    ---
    description: Write a changelog entry for the staged changes
    argument-hint: [version]
    ---
    Read the staged diff and write a changelog entry for $ARGUMENTS ...

Commands that act on the session itself (``/model``, ``/clear``, ``/resume``)
belong to the client and never reach the engine. ``/compact`` and ``/trust``
are the ones the engine handles without the model's help.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from locus_code.engine.settings import home
from locus_code.engine.views import CommandInfo

INIT = """\
Analyze this codebase and write an AGENTS.md file at the workspace root: the instructions \
a coding agent needs to work here.

Find out, by reading the repository rather than guessing:
- how to build, lint, type-check and test it, including how to run a single test;
- the high-level architecture: the main components and how they fit together, the parts \
that take reading several files to understand;
- conventions that differ from the defaults of the language or framework.

Read the README and any existing agent instruction files (AGENTS.md, CLAUDE.md, \
.cursorrules, .github/copilot-instructions.md) and carry over what is still true.

Keep it short and specific to this repository. Leave out generic advice, anything obvious \
from the file tree, and anything you did not verify. If AGENTS.md already exists, improve \
it in place instead of replacing it. $ARGUMENTS"""

REVIEW = """\
Review the changes on this branch as a careful colleague would.

Look at the uncommitted changes first (`git status`, `git diff`, `git diff --staged`); if \
there are none, review the commits this branch adds to the default branch. Read enough of \
the surrounding code to judge each change in context.

Report real problems, most serious first: bugs, broken edge cases, security issues, \
missing error handling, tests that do not test the change. For each: `path:line`, what is \
wrong, and a concrete input or situation that triggers it. Do not pad the review with \
style opinions or praise. If you find nothing wrong, say so. Do not change any file. \
$ARGUMENTS"""


SWARM = """\
Work on the goal below as the lead of a team of subagents.

1. Look at the code just enough to split the goal into two to six parts that do not depend \
on each other. If it does not split, say so and do the work yourself.
2. Start one subagent per part, all in one step (several task calls together), so they run \
at the same time. Use `explore` for a part that only needs reading and `general` for a part \
that changes files. Give each one everything it needs: its part, the files it owns, the \
checks to run and what to report. No two subagents may change the same file.
3. When they report, read what they changed, fix what does not fit together, and run the \
project's checks yourself.
4. Report what each part did, what you verified, and what is left.

Goal: $ARGUMENTS"""


REMEMBER = """\
Keep what follows for later sessions, with the remember tool: one note, or several when it \
covers more than one subject. Choose the title and the one-line description yourself, and \
the scope that fits: "user" when it is about me and how I like to work, "project" otherwise. \
Then say in one line what you saved.

$ARGUMENTS"""


@dataclass(frozen=True)
class Command:
    """A named prompt."""

    name: str
    description: str
    body: str
    hint: str | None = None
    source: str = "built-in"

    def info(self) -> CommandInfo:
        return CommandInfo(name=self.name, description=self.description, hint=self.hint)

    def expand(self, arguments: str) -> str:
        """The prompt for this command with ``arguments`` filled in."""
        if "$ARGUMENTS" in self.body:
            return self.body.replace("$ARGUMENTS", arguments).strip()
        return f"{self.body.strip()}\n\n{arguments}".strip()


BUILT_IN: tuple[Command, ...] = (
    Command("init", "Write an AGENTS.md describing this codebase", INIT),
    Command("review", "Review the changes on this branch", REVIEW),
    Command(
        "swarm",
        "Split a goal into parts and work on them with several subagents at once",
        SWARM,
        hint="<goal>",
    ),
    Command("remember", "Keep a note for later sessions", REMEMBER, hint="<what to keep>"),
)

#: Handled by the engine itself, without a model call.
COMPACT = CommandInfo(
    name="compact",
    description="Summarize the conversation so far to free up context",
    hint="[what to keep]",
)

RENAME = CommandInfo(
    name="rename",
    description="Give this session a title",
    hint="<title>",
)

FORK = CommandInfo(
    name="fork",
    description="Save the conversation so far as a second session, to try another way from here",
    hint="[title]",
)

MEMORY = CommandInfo(
    name="memory",
    description="Show the notes kept between sessions, and where they are",
)

EXPORT = CommandInfo(
    name="export",
    description="Write the conversation to a Markdown file",
    hint="[file]",
)

LOGIN = CommandInfo(
    name="login",
    description="Sign in to a model provider: an API key, a URL and a key, or Oracle Cloud",
    hint="[provider | status]",
)

LOGOUT = CommandInfo(
    name="logout",
    description="Remove a stored sign-in",
    hint="[name]",
)

GOAL = CommandInfo(
    name="goal",
    description=(
        "Set a condition to work toward: the agent goes on until a check says it is met. "
        "/goal shows it, /goal clear drops it"
    ),
    hint="<condition> | clear",
)

LOOP = CommandInfo(
    name="loop",
    description=(
        "Run a prompt again and again: /loop 5m <prompt> every five minutes, /loop <prompt> "
        "at the agent's own pace; /loop lists what is scheduled, /loop stop [id] ends it"
    ),
    hint="[interval] <prompt> | stop [id]",
)

REWIND = CommandInfo(
    name="rewind",
    description="Go back to before a turn: the conversation, and the files the agent changed",
    hint="[turn | last]",
)

TASKS = CommandInfo(
    name="tasks",
    description="Show what is running in the background; /tasks stop [id] ends it",
    hint="[stop [id]]",
)

#: Offered only while the folder's own settings are held back.
TRUST = CommandInfo(
    name="trust",
    description="Trust this folder: put its own settings (allow rules, hooks, servers) in force",
)

_FRONT_MATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?", re.DOTALL)
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


def command_dirs(cwd: Path) -> list[Path]:
    return [home() / "commands", cwd / ".locus" / "commands"]


def _parse(path: Path, source: str) -> Command | None:
    name = path.stem
    if not _NAME.match(name):
        return None
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    description, hint = "", None
    match = _FRONT_MATTER.match(text)
    if match:
        text = text[match.end() :]
        for line in match.group(1).splitlines():
            key, _, value = line.partition(":")
            value = value.strip().strip("\"'")
            if key.strip() == "description":
                description = value
            elif key.strip() == "argument-hint":
                hint = value or None
    body = text.strip()
    if not body:
        return None
    if not description:
        description = body.splitlines()[0][:80]
    return Command(name=name, description=description, body=body, hint=hint, source=source)


def load_commands(cwd: Path) -> dict[str, Command]:
    """Every prompt command for a project, by name. A project's wins over a person's."""
    commands = {c.name: c for c in BUILT_IN}
    for directory, source in zip(command_dirs(cwd), ("user", "project"), strict=True):
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.md")):
            command = _parse(path, source)
            if command is not None:
                commands[command.name] = command
    return commands


def split_command(text: str) -> tuple[str, str] | None:
    """``("name", "the rest")`` when ``text`` is a ``/name`` invocation."""
    stripped = text.lstrip()
    if not stripped.startswith("/") or len(stripped) < 2:
        return None
    head = stripped[1:].partition(" ")[0]
    name = head.strip().splitlines()[0] if head.strip() else ""
    if not _NAME.match(name):
        return None
    after = stripped[1 + len(name) :]
    return name, after.strip()
