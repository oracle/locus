# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A ``Read`` rule holds for the file the ``lsp`` tool is pointed at.

``lsp`` hands a file to a language server and shows the model lines of it:
where a name is defined, what refers to it, what the server says is wrong. A
rule that keeps a file from being read keeps it from being read this way too,
and a rule that asks about it asks. The path is weighed as the tool reads it.

No server is started here: the tests assert on the decision.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from locus.harness import KIND_READ

from conftest import RecordingHost
from locus_code.engine.permissions import Pending
from locus_code.engine.session import Session


def user_settings(home: Path, **data: Any) -> None:
    (home / "settings.json").write_text(json.dumps(data), encoding="utf-8")


def asked_of(session: Session, path: str) -> tuple[str, str]:
    call = Pending("lsp", {"action": "symbols", "path": path}, KIND_READ)
    decision = session.gate.decide(call)
    return decision.outcome, decision.by


async def test_a_read_rule_decides_which_files_a_server_is_handed(
    project: Path, home: Path
) -> None:
    user_settings(
        home,
        permissions={"deny": ["Read(private/**)"], "ask": ["Read(drafts/**)"]},
    )
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    assert asked_of(session, "private/keys.py") == ("deny", "rule")
    assert asked_of(session, str(project / "private" / "keys.py")) == ("deny", "rule")
    assert asked_of(session, "src/../private/keys.py") == ("deny", "rule")
    assert asked_of(session, "drafts/plan.py") == ("ask", "rule")
    assert asked_of(session, "src/calc.py") == ("allow", "mode"), "any other file is read"
    await session.close()


async def test_a_rule_for_the_tool_itself_still_holds(project: Path, home: Path) -> None:
    user_settings(home, permissions={"deny": ["lsp"]})
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    assert asked_of(session, "src/calc.py") == ("deny", "rule")
    await session.close()
