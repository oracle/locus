# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A ``Read`` rule holds for the picture ``zoom_image`` is pointed at.

``zoom_image`` reads the file a path names and shows part of it to the model.
A rule that keeps a file from being read keeps it from being looked at this
way too, and a rule that asks about it asks. The path is weighed as the tool
reads it: from the session's folder, with ``~`` as the home folder.

No picture is opened here: the tests assert on the decision.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from locus.harness import KIND_READ

from conftest import RecordingHost
from locus_code.engine import zoom
from locus_code.engine.permissions import Pending
from locus_code.engine.session import Session


def user_settings(home: Path, **data: Any) -> None:
    (home / "settings.json").write_text(json.dumps(data), encoding="utf-8")


def looked_at(session: Session, path: str) -> tuple[str, str]:
    decision = session.gate.decide(Pending(zoom.NAME, {"path": path}, KIND_READ))
    return decision.outcome, decision.by


async def test_a_read_rule_decides_which_pictures_are_looked_at(project: Path, home: Path) -> None:
    user_settings(
        home,
        permissions={
            "deny": ["Read(private/**)", "Read(~/kept-pictures/**)"],
            "ask": ["Read(drafts/**)"],
        },
    )
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    assert looked_at(session, "private/shot.png") == ("deny", "rule")
    assert looked_at(session, str(project / "private" / "shot.png")) == ("deny", "rule")
    assert looked_at(session, "src/../private/shot.png") == ("deny", "rule")
    assert looked_at(session, "~/kept-pictures/shot.png") == ("deny", "rule")
    assert looked_at(session, "drafts/shot.png") == ("ask", "rule")
    assert looked_at(session, "shots/shot.png") == ("allow", "mode"), "any other picture is read"
    await session.close()


async def test_a_rule_for_the_tool_itself_still_holds(project: Path, home: Path) -> None:
    user_settings(home, permissions={"deny": [zoom.NAME]})
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    assert looked_at(session, "shots/shot.png") == ("deny", "rule")
    await session.close()
