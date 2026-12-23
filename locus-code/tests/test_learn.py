# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``/learn`` turns what was done into a skill; ``/autofix-pr`` works on a pull request."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from locus.testing import text, tool_call

from conftest import RecordingHost, say
from locus_code.engine import commands, extras
from locus_code.engine import session as session_mod
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.session import Session

SKILL = """\
---
name: release-notes
description: Write the release notes for a tag from the merged pull requests. Use when \
cutting a release.
---

# Release notes

1. List the pull requests merged since the last tag.
2. Group them by label and write one line each.
"""


def writes(path: str, content: str, then: str = "Written.") -> Any:
    steps = [
        tool_call("write", call_id="w1", arguments={"path": path, "content": content}),
        text(then),
    ]
    sent: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        sent.append(prompt)
        return steps[min(len(results), len(steps) - 1)]

    script.sent = sent  # type: ignore[attr-defined]
    return script


def names(session: Session) -> set[str]:
    return {str(skill.name) for skill in session.skills}


async def test_learn_writes_a_skill_that_is_offered_from_the_next_message(
    project: Path, monkeypatch: pytest.MonkeyPatch, host: RecordingHost
) -> None:
    script = writes(".locus/skills/release-notes/SKILL.md", SKILL)
    monkeypatch.setattr(DemoModel, "_script", script)
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    assert "release-notes" not in names(session)
    built = session.agent

    await session.prompt(say("/learn how we write release notes"))

    assert script.sent[0].startswith("Turn what was worked out in this conversation into a skill")
    assert script.sent[0].rstrip().endswith("how we write release notes")
    assert "release-notes" in names(session)
    assert session.agent is not built, "the agent was built again with the skill"
    assert ("info", "Skills added release-notes", "Offered from the next message on.") in (
        host.notices
    )
    assert session._skills_seen == extras.skills_mark(project)

    quiet = len(host.notices)
    monkeypatch.setattr(DemoModel, "_script", lambda *a: text("ok"))
    again = session.agent
    await session.prompt(say("thanks"))
    assert session.agent is again, "a turn that wrote no skill builds nothing"
    assert not [n for n in host.notices[quiet:] if n[1].startswith("Skills")]
    await session.close()


async def test_a_skill_that_does_not_load_is_said_so(
    project: Path, monkeypatch: pytest.MonkeyPatch, host: RecordingHost
) -> None:
    broken = "---\nname: half-a-skill\n---\n\nNo description.\n"
    monkeypatch.setattr(DemoModel, "_script", writes(".locus/skills/half-a-skill/SKILL.md", broken))
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    await session.prompt(say("/learn"))

    assert "half-a-skill" not in names(session)
    (warning,) = [n for n in host.notices if n[1] == "A skill did not load"]
    # Outside the home folder a path of Windows is written its own way.
    assert "half-a-skill/SKILL.md" in warning[2].replace("\\", "/") and "description" in warning[2]
    await session.close()


async def test_improving_a_skill_says_updated(
    project: Path, monkeypatch: pytest.MonkeyPatch, host: RecordingHost
) -> None:
    where = project / ".locus" / "skills" / "release-notes"
    where.mkdir(parents=True)
    (where / "SKILL.md").write_text(SKILL, encoding="utf-8")
    better = SKILL + "3. Check the links.\n"
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    assert "release-notes" in names(session)
    steps = [
        tool_call("read", call_id="r1", arguments={"path": ".locus/skills/release-notes/SKILL.md"}),
        tool_call(
            "write",
            call_id="w1",
            arguments={"path": ".locus/skills/release-notes/SKILL.md", "content": better},
        ),
        text("Improved."),
    ]
    monkeypatch.setattr(
        DemoModel, "_script", lambda self, r, p, results, o: steps[min(len(results), 2)]
    )

    await session.prompt(say("/learn add the link check"))

    assert "Skills updated release-notes" in [n[1] for n in host.notices]
    (skill,) = [s for s in session.skills if str(s.name) == "release-notes"]
    assert "Check the links" in skill.instructions
    await session.close()


async def test_autofix_pr_is_a_prompt_a_schedule_can_run(
    project: Path, monkeypatch: pytest.MonkeyPatch, host: RecordingHost
) -> None:
    sent: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        sent.append(prompt)
        return text("There is no pull request for this branch.")

    monkeypatch.setattr(DemoModel, "_script", script)
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    listed = {c.name: c for c in session.command_infos()}
    assert listed["autofix-pr"].hint == "[number]" and "learn" in listed

    await session.prompt(say("/autofix-pr 412"))

    assert sent[0].startswith("Get the pull request of this branch to pass its checks")
    assert "`gh pr view 412 --json" in sent[0]
    assert "Never force-push, never merge or close" in sent[0]
    assert "$ARGUMENTS" not in sent[0]
    assert "autofix-pr" not in session_mod._PERSON_ONLY, "a schedule may look again"
    assert commands.split_command("/autofix-pr 412") == ("autofix-pr", "412")
    await session.close()
