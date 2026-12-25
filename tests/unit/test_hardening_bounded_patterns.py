# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A pattern from a model or a schema is run within limits.

A regular expression that arrives in a tool call or in a schema document is
somebody else's program. Wherever one is run, its own length is limited and
so is the length of each string it is run against, so that the cost of a
search does not grow with a file's longest line or a value's size.

The tests are about what is searched, not how long it takes: a match that
lies past the limit is not looked for.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from locus.core.json_schema import (
    MAX_PATTERN_CHARS,
    MAX_SUBJECT_CHARS,
    SchemaError,
    bounded_pattern,
    bounded_search,
    check_schema,
    validate,
)
from locus.deepagent.backends.filesystem import FilesystemBackend
from locus.deepagent.backends.state import StateBackend
from locus.harness import build_harness
from locus.harness.local import LocalBackend
from locus.harness.state import MemoryBackend


TOO_LONG = "a" * (MAX_PATTERN_CHARS + 1)
AT_THE_LIMIT = "a" * MAX_PATTERN_CHARS

#: One line longer than the limit: a word inside it, and a word past it.
LONG_LINE = "early " + "x" * MAX_SUBJECT_CHARS + " late"
TEXT = f"first line\n{LONG_LINE}\nlast line with late in it\n"


# ---------------------------------------------------------------- the helper --


def test_a_pattern_over_the_limit_is_refused_as_a_bad_pattern() -> None:
    with pytest.raises(re.error, match="longer than"):
        bounded_pattern(TOO_LONG)


def test_a_pattern_at_the_limit_is_compiled() -> None:
    assert bounded_pattern(AT_THE_LIMIT).pattern == AT_THE_LIMIT
    assert bounded_pattern(r"\d+").search("line 42") is not None


def test_a_malformed_pattern_is_still_reported_as_one() -> None:
    with pytest.raises(re.error):
        bounded_pattern("(unclosed")


def test_a_search_looks_at_the_start_of_a_long_string_only() -> None:
    assert bounded_search(bounded_pattern("early"), LONG_LINE)
    assert not bounded_search(bounded_pattern("late"), LONG_LINE)
    assert bounded_search(bounded_pattern("late"), "a short line, late")


def test_a_string_at_the_limit_is_searched_to_its_end() -> None:
    line = "x" * (MAX_SUBJECT_CHARS - 4) + "late"
    assert bounded_search(bounded_pattern("late$"), line)


# ------------------------------------------------------- the three searches --


def _local(tmp_path: Path) -> LocalBackend:
    (tmp_path / "notes.txt").write_text(TEXT)
    return LocalBackend(tmp_path)


def _on_disk(tmp_path: Path) -> FilesystemBackend:
    (tmp_path / "notes.txt").write_text(TEXT)
    return FilesystemBackend(tmp_path)


def _in_memory(tmp_path: Path) -> StateBackend:
    backend = StateBackend()
    backend.write("/notes.txt", TEXT)
    return backend


def _harness_in_memory(tmp_path: Path) -> MemoryBackend:
    return MemoryBackend({"notes.txt": TEXT})


BACKENDS = [_local, _on_disk, _in_memory, _harness_in_memory]


@pytest.mark.parametrize("make", BACKENDS)
def test_a_grep_refuses_a_pattern_over_the_limit(make, tmp_path: Path) -> None:
    with pytest.raises(re.error, match="longer than"):
        make(tmp_path).grep(TOO_LONG)


@pytest.mark.parametrize("make", BACKENDS)
def test_a_grep_matches_within_the_limit_of_each_line(make, tmp_path: Path) -> None:
    backend = make(tmp_path)
    assert [hit.line for hit in backend.grep("early")] == [2]
    # The word past the limit on line 2 is not looked for; line 3 is short.
    assert [hit.line for hit in backend.grep("late")] == [3]


@pytest.mark.parametrize("make", BACKENDS)
def test_a_grep_still_finds_ordinary_matches(make, tmp_path: Path) -> None:
    assert [hit.line for hit in make(tmp_path).grep(r"^(first|last) line")] == [1, 3]


async def test_the_grep_tool_reports_an_over_long_pattern_as_a_bad_pattern(
    tmp_path: Path,
) -> None:
    harness = build_harness(MemoryBackend({"notes.txt": TEXT}), tools=["grep"])
    answer = await harness.tool("grep").execute(pattern=TOO_LONG)
    assert answer.startswith("bad regex: pattern is longer than")


# ------------------------------------------------------------- JSON Schema --


def test_a_schema_with_a_pattern_over_the_limit_is_unusable() -> None:
    schema = {"type": "string", "pattern": TOO_LONG}
    with pytest.raises(SchemaError, match="longer than"):
        check_schema(schema)
    with pytest.raises(SchemaError, match="longer than"):
        validate("aaa", schema)


def test_a_schema_with_a_property_pattern_over_the_limit_is_unusable() -> None:
    schema = {"type": "object", "patternProperties": {TOO_LONG: {"type": "string"}}}
    with pytest.raises(SchemaError, match="longer than"):
        check_schema(schema)
    with pytest.raises(SchemaError, match="longer than"):
        validate({"name": "x"}, schema)


def test_a_malformed_property_pattern_is_reported_up_front() -> None:
    with pytest.raises(SchemaError, match="bad pattern"):
        check_schema({"type": "object", "patternProperties": {"(unclosed": {}}})


def test_a_string_too_long_to_check_does_not_pass_its_pattern() -> None:
    schema = {"type": "string", "pattern": "^[a-z]+$"}
    assert validate("a" * MAX_SUBJECT_CHARS, schema) == []
    errors = validate("a" * (MAX_SUBJECT_CHARS + 1), schema)
    assert len(errors) == 1
    assert "too long to check against a pattern" in errors[0]


def test_a_long_string_with_no_pattern_is_not_limited() -> None:
    assert validate("a" * (MAX_SUBJECT_CHARS + 1), {"type": "string", "minLength": 1}) == []


def test_a_property_name_too_long_to_check_is_an_error() -> None:
    schema = {"type": "object", "patternProperties": {"^x_": {"type": "string"}}}
    assert validate({"x_name": "ok"}, schema) == []
    errors = validate({"x_" + "n" * MAX_SUBJECT_CHARS: 1}, schema)
    assert len(errors) == 1
    assert "too long to check against a pattern" in errors[0]


def test_patterns_within_the_limits_validate_as_before() -> None:
    schema = {
        "type": "object",
        "properties": {"id": {"type": "string", "pattern": "^[a-z0-9]+(-[a-z0-9]+)*$"}},
        "patternProperties": {"^x-": {"type": "integer"}},
        "additionalProperties": False,
    }
    check_schema(schema)
    assert validate({"id": "blue-green-7", "x-count": 3}, schema) == []
    assert len(validate({"id": "Blue Green", "x-count": "3"}, schema)) == 2
