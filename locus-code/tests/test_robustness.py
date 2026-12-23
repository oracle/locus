# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Damaged files, odd names and other things a session must survive."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from conftest import SRC, RecordingHost
from locus_code.engine import tools as tools_mod
from locus_code.engine.acp_agent import AcpHost
from locus_code.engine.session import Session
from locus_code.engine.settings import is_trusted, load_settings
from locus_code.engine.store import SessionStore, find_session, list_sessions, valid_session_id
from locus_code.engine.views import Question
from locus_code.engine.workspace import FileIndex

NOT_TEXT = b"\x00\xff\xfe"


# ------------------------------------------------------------ damaged files --


def test_settings_that_are_not_text_are_reported_not_fatal(project: Path) -> None:
    folder = project / ".locus"
    folder.mkdir()
    (folder / "settings.json").write_bytes(NOT_TEXT)

    settings = load_settings(project)

    assert any("not UTF-8 text" in problem for problem in settings.problems)


def test_a_rule_written_without_its_list_is_still_a_rule(home: Path, project: Path) -> None:
    (home / "settings.json").write_text('{"permissions": {"deny": "Bash(rm:*)"}}')

    settings = load_settings(project)

    assert settings.permissions["deny"] == ["Bash(rm:*)"] and not settings.problems


@pytest.mark.parametrize(
    ("written", "said"),
    [
        ('{"permissions": {"deny": {"Bash(rm:*)": true}}}', "permissions.deny is not a list"),
        ('{"permissions": {"ask": ["Bash(git push:*)", 7]}}', "permissions.ask has 1 entry"),
        ('{"permissions": ["Bash(rm:*)"]}', "permissions is not an object"),
    ],
)
def test_permissions_that_cannot_be_read_as_rules_are_said(
    home: Path, project: Path, written: str, said: str
) -> None:
    (home / "settings.json").write_text(written)

    settings = load_settings(project)

    assert any(said in problem for problem in settings.problems), settings.problems
    assert settings.permissions.get("ask", []) in ([], ["Bash(git push:*)"])


def test_a_damaged_trust_file_trusts_nothing(home: Path, project: Path) -> None:
    (home / "trusted.json").write_bytes(NOT_TEXT)

    assert is_trusted(project) is False


@pytest.mark.parametrize("content", [NOT_TEXT, b"[]", b'"text"', b"{", b""])
async def test_a_damaged_session_record_is_skipped(project: Path, content: bytes) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    await session.prompt([{"type": "text", "text": "hello"}])
    await session.close()
    store = SessionStore(project, session.id)
    store.meta_path.write_bytes(content)

    assert store.load_meta() is None
    assert [meta.session_id for meta in list_sessions(project)] == []


async def test_a_damaged_byte_costs_one_transcript_line(project: Path) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    await session.prompt([{"type": "text", "text": "hello"}])
    await session.close()
    store = SessionStore(project, session.id)
    before = len(store.transcript())
    with store.transcript_path.open("ab") as handle:
        handle.write(
            b'{"kind": "notice", "text": "\xff\xfe"}\n{"kind": "notice", "text": "kept"}\n'
        )

    entries = store.transcript()

    assert len(entries) == before + 2
    assert entries[-1]["text"] == "kept"


def test_a_home_that_cannot_be_written_is_one_clear_line(tmp_path: Path, project: Path) -> None:
    locked = tmp_path / "locked"
    if os.name == "posix":
        if os.geteuid() == 0:
            pytest.skip("root can write anywhere")
        locked.mkdir()
        locked.chmod(0o555)
    else:
        # Windows has no mode that takes the writing away: a home that cannot be made at all.
        locked.write_text("a file, where a folder is asked for", encoding="utf-8")
    env = dict(os.environ, LOCUS_CODE_HOME=str(locked), PYTHONPATH=str(SRC))
    try:
        done = subprocess.run(
            [sys.executable, "-m", "locus_code", "-p", "hello", "-m", "demo:coder"],
            cwd=project,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    finally:
        locked.chmod(0o755)

    assert done.returncode == 2
    assert "Traceback" not in done.stderr
    assert "LOCUS_CODE_HOME" in done.stderr and str(locked) in done.stderr
    assert len(done.stderr.strip().splitlines()) == 2


# --------------------------------------------------------------- file names --


def test_file_names_from_git_are_the_real_names(project: Path) -> None:
    # Windows has no file name with a double quote in it.
    quoted = "quo'te\"d.txt" if os.name == "posix" else "quo'ted.txt"
    names = ["日本語ファイル.txt", "café.md", "my file.txt", quoted]
    for name in names:
        (project / name).write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)

    index = FileIndex(project)

    assert index.search("日本") == ["日本語ファイル.txt"]
    assert index.search("caf") == ["café.md"]  # codespell:ignore caf
    assert index.search("my") == ["my file.txt"]
    assert index.search("quo") == [quoted]


# ---------------------------------------------------------------- questions --


class _Conn:
    def __init__(self, reply: Any) -> None:
        self.reply = reply

    async def ext_method(self, method: str, params: dict[str, Any]) -> Any:
        return self.reply


def _questions(*texts: str) -> list[Question]:
    return [Question(question=text, header="", multi_select=False, options=[]) for text in texts]


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ({"answers": ["two", "four"]}, ["two", "four"]),
        ({"answers": ["two"]}, ["two", ""]),  # a short list leaves the rest unanswered
        ({"answers": ["two", "four", "six"]}, ["two", "four"]),
        ({"answers": {"First?": "one", "Second?": "three"}}, ["one", "three"]),  # earlier form
        ({"cancelled": True}, None),
        ({"answers": "two"}, None),
        (None, None),
    ],
)
async def test_answers_are_read_in_the_order_of_the_questions(
    reply: Any, expected: list[str] | None
) -> None:
    host = AcpHost(_Conn(reply), "s1", can_ask=True, owner=None)  # type: ignore[arg-type]

    assert await host.ask("call-1", _questions("First?", "Second?")) == expected


async def test_two_questions_with_the_same_text_keep_both_answers() -> None:
    class Host:
        async def ask(self, tool_call_id: str, questions: list[Question]) -> list[str]:
            return ["two", "four"]

    class Services:
        host = Host()
        gate = None
        mode = "default"

    made = tools_mod.make_ask_user(Services())  # type: ignore[arg-type]
    result = await made.fn(questions=[{"question": "Same?"}, {"question": "Same?"}])

    assert result == "The user answered:\n- Same?\n  Answer: two\n- Same?\n  Answer: four"


# ------------------------------------------------------------------- output --


async def test_the_users_own_command_is_shown_cut_like_any_other(project: Path) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    result = await session.shell("python3 -c \"print('x' * 100000)\"")

    assert result["exitCode"] == 0
    assert len(result["output"]) < 13_000
    assert "characters not shown" in result["output"]
    await session.close()


# --------------------------------------------------------------- session ids --


@pytest.mark.parametrize(
    "text",
    ["", ".", "..", "../x", "a/b", "a\\b", "x" * 300, "abc def", "a\x1b[31m", "~", "-rf"],
)
def test_an_id_that_is_not_a_plain_name_finds_nothing(home: Path, text: str) -> None:
    (home / "sessions").mkdir()

    assert valid_session_id(text) is False
    assert find_session(text) is None


async def test_a_session_is_found_by_its_id_or_a_unique_prefix(project: Path) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    await session.prompt([{"type": "text", "text": "hello"}])
    await session.close()

    assert valid_session_id(session.id)
    for given in (session.id, session.id[:8]):
        found = find_session(given)
        assert found is not None and found.session_id == session.id
