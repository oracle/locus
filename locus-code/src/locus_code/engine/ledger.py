# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What a session produced, kept with the session.

A conversation scrolls away; three kinds of things are worth finding again
without reading it:

- an **artifact** is a file the agent made for the person to take away: a
  report, a diagram, a migration plan;
- a **source** is what a piece of research rests on: a page, a document, a
  file, with a line on what was taken from it;
- a **finding** is one problem a review found: where it is, how serious, what
  is wrong, and what sets it off.

The agent records them with ``record_artifact``, ``record_source`` and
``report_findings``. They are kept in ``produced.json`` in the session's
folder, ``/artifacts`` lists them, and a run nobody attends hands them over
with its result. A report of findings replaces the one before it, so that a
review reported again after its fixes shows what became of each finding.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Literal

from locus.tools.decorator import Tool, tool
from pydantic import BaseModel, Field

log = logging.getLogger(__name__)

#: The tools, as the model names them. A subagent does not get them: what a
#: session hands over is decided by the agent that talks to the person.
NAMES = ("record_artifact", "record_source", "report_findings")

SEVERITIES = ("serious", "moderate", "minor")
OUTCOMES = ("", "fixed", "left")

TITLE_CHARS = 120
TEXT_CHARS = 600
MOST_ARTIFACTS = 200
MOST_SOURCES = 400
MOST_FINDINGS = 100


@dataclass
class Artifact:
    path: str
    title: str
    description: str = ""


@dataclass
class Source:
    where: str
    title: str
    note: str = ""


@dataclass
class Finding:
    path: str
    line: int
    severity: str
    problem: str
    trigger: str = ""
    #: What became of it after the fixes: ``fixed``, ``left``, or nothing yet.
    outcome: str = ""

    def place(self) -> str:
        return f"{self.path}:{self.line}" if self.line > 0 else self.path


@dataclass
class Produced:
    artifacts: list[Artifact] = field(default_factory=list)
    sources: list[Source] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    #: Whether a review reported at all: an empty report is still a report.
    reviewed: bool = False

    def __bool__(self) -> bool:
        return bool(self.artifacts or self.sources or self.findings or self.reviewed)


def _line(text: Any, most: int) -> str:
    said = " ".join(str(text or "").split())
    return said if len(said) <= most else said[: most - 1].rstrip() + "…"


def _made(kind: type, entry: Any) -> Any:
    """``entry`` as a ``kind``, or ``None`` when it is not one."""
    if not isinstance(entry, dict):
        return None
    try:
        return kind(**{f.name: entry[f.name] for f in fields(kind) if f.name in entry})
    except TypeError:
        return None


class Ledger:
    """What one session produced, read from and written to its folder."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.produced = self._read()

    def _read(self) -> Produced:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            return Produced()
        if not isinstance(data, dict):
            return Produced()

        def listed(name: str, kind: type) -> list[Any]:
            entries = data.get(name)
            made = [_made(kind, entry) for entry in entries] if isinstance(entries, list) else []
            return [entry for entry in made if entry is not None]

        return Produced(
            artifacts=listed("artifacts", Artifact),
            sources=listed("sources", Source),
            findings=listed("findings", Finding),
            reviewed=data.get("reviewed") is True,
        )

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            draft = self.path.with_suffix(".tmp")
            draft.write_text(json.dumps(asdict(self.produced), indent=2) + "\n", encoding="utf-8")
            draft.replace(self.path)
        except OSError:
            log.debug("what the session produced was not saved", exc_info=True)

    def artifact(self, entry: Artifact) -> bool:
        """Record ``entry``. ``False`` when it replaced the record of the same file."""
        kept = [a for a in self.produced.artifacts if a.path != entry.path]
        new = len(kept) == len(self.produced.artifacts)
        self.produced.artifacts = [*kept, entry][-MOST_ARTIFACTS:]
        self._save()
        return new

    def source(self, entry: Source) -> bool:
        """Record ``entry``. ``False`` when it replaced the record of the same place."""
        kept = [s for s in self.produced.sources if s.where != entry.where]
        new = len(kept) == len(self.produced.sources)
        self.produced.sources = [*kept, entry][-MOST_SOURCES:]
        self._save()
        return new

    def report(self, findings: list[Finding]) -> None:
        """Replace the report of findings."""
        self.produced.findings = findings[:MOST_FINDINGS]
        self.produced.reviewed = True
        self._save()

    def as_dict(self) -> dict[str, Any]:
        """What was produced, for a result handed to a program."""
        data = asdict(self.produced)
        data.pop("reviewed")
        return {name: entries for name, entries in data.items() if entries}


def counted(findings: list[Finding]) -> str:
    """``3 findings: 1 serious, 2 minor``."""
    if not findings:
        return "No findings"
    parts = []
    for severity in SEVERITIES:
        number = sum(1 for finding in findings if finding.severity == severity)
        if number:
            parts.append(f"{number} {severity}")
    noun = "finding" if len(findings) == 1 else "findings"
    settled = sum(1 for finding in findings if finding.outcome == "fixed")
    tail = f"; {settled} fixed" if settled else ""
    return f"{len(findings)} {noun}: {', '.join(parts)}{tail}"


def findings_text(findings: list[Finding]) -> str:
    """The findings as a numbered list, most serious first as they were reported."""
    lines: list[str] = []
    for number, finding in enumerate(findings, 1):
        mark = f" [{finding.outcome}]" if finding.outcome else ""
        lines.append(f"{number}. {finding.severity}{mark}  {finding.place()}")
        lines.append(f"   {finding.problem}")
        if finding.trigger:
            lines.append(f"   When: {finding.trigger}")
    return "\n".join(lines)


def shown(produced: Produced, relative: Any = str) -> str:
    """Everything produced, for the person. ``relative`` shortens a path for showing."""
    parts: list[str] = []
    if produced.artifacts:
        lines = ["Artifacts"]
        for artifact in produced.artifacts:
            lines.append(f"  {relative(artifact.path)}  {artifact.title}")
            if artifact.description:
                lines.append(f"    {artifact.description}")
        parts.append("\n".join(lines))
    if produced.findings or produced.reviewed:
        head = f"Findings ({counted(produced.findings).lower()})"
        body = findings_text(produced.findings)
        parts.append(head + ("\n" + _indent(body) if body else ""))
    if produced.sources:
        lines = ["Sources"]
        for source in produced.sources:
            lines.append(f"  {source.title}  {source.where}")
            if source.note:
                lines.append(f"    {source.note}")
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


def _indent(text: str) -> str:
    return "\n".join(f"  {line}" for line in text.splitlines())


class FoundProblem(BaseModel):
    """One problem a review found."""

    path: str = Field(description="The file, relative to the workspace.")
    line: int = Field(default=0, description="The line the problem is at; 0 when it is the file.")
    severity: Literal["serious", "moderate", "minor"] = Field(
        description=(
            "serious: wrong results, lost data, a security hole, a crash. moderate: a broken "
            "edge case or a missing check. minor: worth fixing, harms little."
        )
    )
    problem: str = Field(description="What is wrong, in a sentence or two.")
    trigger: str = Field(
        default="", description="A concrete input or situation that sets the problem off."
    )
    outcome: Literal["", "fixed", "left"] = Field(
        default="",
        description=(
            "Only when reporting again after fixes: fixed, or left (with the reason in problem)."
        ),
    )


def make_tools(ledger: Ledger, cwd: Any) -> list[Tool]:
    """``record_artifact``, ``record_source`` and ``report_findings``, bound to ``ledger``.

    ``cwd`` is called for the folder a relative path is read against: a
    session can move.
    """

    async def record_artifact(path: str, title: str, description: str = "") -> str:
        """Record a file you made as something the user takes away from this session.

        Use it for a deliverable: a report, a document, a diagram, a plan, a
        data file. Not for the source files of the change you were asked for:
        those are in the diff. Write the file first; this only records it, so
        that the user finds it without reading the conversation.

        Args:
            path: The file, as written.
            title: A few words naming it.
            description: One line on what it holds and what it is for.
        """
        name = _line(title, TITLE_CHARS)
        if not name or not str(path or "").strip():
            return "Error: an artifact needs the path of a file and a title."
        found = Path(path).expanduser()
        if not found.is_absolute():
            found = Path(cwd()) / found
        try:
            if not found.is_file():
                return (
                    f"Error: there is no file at {path}. Write it first, then record it."
                    if not found.exists()
                    else f"Error: {path} is not a file."
                )
            whole = str(found.resolve())
        except OSError as exc:
            return f"Error: {path} could not be read: {exc}"
        new = ledger.artifact(Artifact(whole, name, _line(description, TEXT_CHARS)))
        return f'{"Recorded" if new else "Updated the record of"} "{name}" ({whole}).'

    async def record_source(where: str, title: str, note: str = "") -> str:
        """Record a source your answer rests on: a page, a document, a file.

        Use it while researching, for each source you actually took something
        from, so that the user can check where a claim comes from.

        Args:
            where: The address of the page, or the path of the file.
            title: The title of the source.
            note: One line on what you took from it.
        """
        place, name = _line(where, TEXT_CHARS), _line(title, TITLE_CHARS)
        if not place or not name:
            return "Error: a source needs where it is and a title."
        new = ledger.source(Source(place, name, _line(note, TEXT_CHARS)))
        return f'{"Recorded" if new else "Updated"} the source "{name}".'

    async def report_findings(findings: list[FoundProblem]) -> str:
        """Report what a review found, as a list the user can act on.

        Call it once at the end of a review with the problems that survived
        your checking, most serious first; an empty list when none did. Each
        call replaces the report before it: after fixing, report the same
        findings again with `outcome` set on each.

        Report a problem only when you read the code that has it and can say
        what sets it off. Style opinions and praise are not findings.

        Args:
            findings: The problems: path, line, severity, problem, trigger.
        """
        parsed: list[Finding] = []
        for item in findings or []:
            try:
                found = (
                    item if isinstance(item, FoundProblem) else FoundProblem.model_validate(item)
                )
            except ValueError as exc:
                return f"Error: a finding could not be read: {_line(exc, TEXT_CHARS)}"
            problem = _line(found.problem, TEXT_CHARS)
            if not found.path.strip() or not problem:
                return "Error: every finding needs a path and what is wrong."
            parsed.append(
                Finding(
                    path=found.path.strip(),
                    line=max(0, found.line),
                    severity=found.severity,
                    problem=problem,
                    trigger=_line(found.trigger, TEXT_CHARS),
                    outcome=found.outcome,
                )
            )
        if len(parsed) > MOST_FINDINGS:
            return (
                f"Error: {len(parsed)} findings, and a report holds {MOST_FINDINGS}. "
                "Report the most serious."
            )
        ledger.report(parsed)
        if not parsed:
            return "Reported: no findings. The user sees the report."
        return f"Reported {counted(parsed).lower()}.\n{findings_text(parsed)}"

    made = [
        tool(name="record_artifact")(record_artifact),
        tool(name="record_source")(record_source),
        tool(name="report_findings")(report_findings),
    ]
    assert tuple(t.name for t in made) == NAMES
    return made
