# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A file write into a repository's ``.git`` is labelled as a command.

A git folder names what git runs later: its hooks, and the programs its
configuration points at (a file-system monitor, a pager, a diff driver). A
``write`` that changes one of those and a ``git status`` that follows are a
write and a read by their tools, and a command by their effect. So the write
is labelled ``workspace.exec``, which the documented policy holds for a person.

Nothing is written here: each test reads the label of a call that is never made.
"""

from __future__ import annotations

import pytest

from locus.control import ControlPolicy, approve
from locus.control.action import resolve_action
from locus.harness import KIND_EXEC, KIND_READ, KIND_WRITE, action_spec


#: The policy the harness documentation shows: hold every command for a person.
ASK_BEFORE_COMMANDS = ControlPolicy(
    require_verification_score=0.0, require_human_for=frozenset({"workspace.exec"})
)


def _decision(tool: str, **arguments: object) -> str:
    """What the documented policy decides for one harness call: ``allow`` or ``ask``."""
    action = resolve_action(action_spec(tool, environment="dev"), tool, arguments)
    decision = approve(action, policy=ASK_BEFORE_COMMANDS)
    return "allow" if decision.allowed else "ask"


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("write", {"path": ".git/config", "content": "[core]\n"}),
        ("write", {"path": ".git/hooks/pre-commit", "content": "true\n"}),
        ("edit", {"path": ".git/config", "old": "a", "new": "b"}),
        ("multi_edit", {"path": "./.git/info/attributes", "edits": []}),
        ("write", {"path": "vendor/lib/.git/config", "content": ""}),
        ("write", {"path": "/work/project/.git/config", "content": ""}),
        ("write", {"path": "a/../.git/config", "content": ""}),
        # The pointer file a worktree or a submodule has in place of the folder.
        ("write", {"path": ".git", "content": "gitdir: elsewhere\n"}),
        ("write", {"path": "sub/.git", "content": "gitdir: elsewhere\n"}),
        # Other spellings a file system may fold onto the same name.
        ("write", {"path": ".GIT/config", "content": ""}),
        ("write", {"path": ".Git/hooks/post-checkout", "content": ""}),
        ("write", {"path": ".git./config", "content": ""}),
        ("write", {"path": ".git\\config", "content": ""}),
        ("write", {"path": "GIT~1/config", "content": ""}),
        ("write", {"path": ".g\u200cit/config", "content": ""}),
        (
            "apply_patch",
            {"input": "*** Begin Patch\n*** Add File: .git/hooks/pre-commit\n+true\n*** End Patch"},
        ),
        (
            "apply_patch",
            {
                "input": "*** Begin Patch\n*** Update File: notes.txt\n"
                "*** Move to: .git/config\n@@\n-a\n+b\n*** End Patch"
            },
        ),
        (
            "apply_patch",
            {"input": "*** Begin Patch\n*** Delete File: .git/config\n*** End Patch"},
        ),
    ],
)
def test_a_file_write_into_a_git_folder_is_labelled_as_a_command(
    tool: str, arguments: dict[str, object]
) -> None:
    # What git runs later is named in there: hooks, and the programs the
    # configuration points at. Changing it is as much as running a command.
    action = resolve_action(action_spec(tool, environment="dev"), tool, arguments)
    assert action.kind == KIND_EXEC
    assert "exec:vcs-control" in action.tags
    assert tool in action.tags
    assert _decision(tool, **arguments) == "ask"


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("write", {"path": "notes.txt", "content": ""}),
        ("write", {"path": ".gitignore", "content": ""}),
        ("write", {"path": ".github/workflows/ci.yml", "content": ""}),
        ("edit", {"path": "src/.gitkeep", "old": "a", "new": "b"}),
        ("write", {"path": "docs/git/intro.md", "content": ""}),
        ("write", {"path": "my.git.notes/readme", "content": ""}),
        (
            "apply_patch",
            {"input": "*** Begin Patch\n*** Add File: docs/.gitattributes\n+x\n*** End Patch"},
        ),
    ],
)
def test_other_file_writes_stay_writes(tool: str, arguments: dict[str, object]) -> None:
    action = resolve_action(action_spec(tool, environment="dev"), tool, arguments)
    assert action.kind == KIND_WRITE
    assert "exec:vcs-control" not in action.tags
    assert _decision(tool, **arguments) == "allow"


def test_a_read_of_a_git_folder_is_still_a_read() -> None:
    action = resolve_action(action_spec("read"), "read", {"path": ".git/config"})
    assert action.kind == KIND_READ


def test_the_patch_headers_read_here_are_the_ones_the_tool_reads() -> None:
    from locus.harness import labels
    from locus.harness.tools import patch

    assert set(labels._PATCH_FILE_HEADERS) == {patch.ADD, patch.UPDATE, patch.DELETE}
    assert labels._PATCH_MOVE_HEADER == patch.MOVE
