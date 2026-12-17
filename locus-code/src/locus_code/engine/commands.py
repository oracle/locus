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
)

#: Handled by the engine itself, without a model call.
COMPACT = CommandInfo(
    name="compact",
    description="Summarize the conversation so far to free up context",
    hint="[what to keep]",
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
