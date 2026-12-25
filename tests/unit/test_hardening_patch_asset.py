# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The audit record of an ``apply_patch`` call names the files the patch changes.

An action's asset is what the audit trail says was touched. For a patch that
is every file it adds, updates or deletes, and where a moved file ends up.

Nothing is applied: each test reads the action a call is labelled with.
"""

from __future__ import annotations

from locus.control.action import resolve_action
from locus.harness import action_spec


def _asset(patch: str) -> str:
    action = resolve_action(
        action_spec("apply_patch", environment="dev"), "apply_patch", {"input": patch}
    )
    return action.asset


def test_the_asset_names_the_file_a_patch_updates() -> None:
    patch = "*** Begin Patch\n*** Update File: src/app.py\n@@\n-a\n+b\n*** End Patch\n"
    assert _asset(patch) == "src/app.py"


def test_the_asset_names_every_file_in_the_order_written() -> None:
    patch = (
        "*** Begin Patch\n"
        "*** Add File: docs/new.md\n+hello\n"
        "*** Update File: src/app.py\n@@\n-a\n+b\n"
        "*** Delete File: old/notes.txt\n"
        "*** End Patch\n"
    )
    assert _asset(patch) == "docs/new.md, src/app.py, old/notes.txt"


def test_the_asset_names_where_a_moved_file_ends_up() -> None:
    patch = (
        "*** Begin Patch\n"
        "*** Update File: src/old_name.py\n"
        "*** Move to: src/new_name.py\n"
        "@@\n-a\n+b\n"
        "*** End Patch\n"
    )
    assert _asset(patch) == "src/old_name.py -> src/new_name.py"


def test_a_move_among_other_files_keeps_its_destination() -> None:
    patch = (
        "*** Begin Patch\n"
        "*** Add File: a.txt\n+x\n"
        "*** Update File: b.txt\n*** Move to: moved/b.txt\n@@\n-a\n+b\n"
        "*** Delete File: c.txt\n"
        "*** End Patch\n"
    )
    assert _asset(patch) == "a.txt, b.txt -> moved/b.txt, c.txt"


def test_a_file_named_twice_is_listed_once() -> None:
    patch = (
        "*** Begin Patch\n"
        "*** Update File: a.txt\n@@\n-a\n+b\n"
        "*** Update File: a.txt\n@@\n-c\n+d\n"
        "*** End Patch\n"
    )
    assert _asset(patch) == "a.txt"


def test_a_patch_that_names_no_file_is_still_called_a_patch() -> None:
    assert _asset("*** Begin Patch") == "patch"
    assert _asset("") == "patch"


def test_a_line_break_inside_a_name_does_not_start_a_new_record_line() -> None:
    # The asset is one line of the audit trail, whatever the patch holds.
    patch = "*** Begin Patch\n*** Add File: a\r.txt\n+x\n*** End Patch\n"
    assert "\n" not in _asset(patch)
    assert "\r" not in _asset(patch)
