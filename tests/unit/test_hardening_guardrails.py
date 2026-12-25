# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Hardening: ``GuardrailsHook`` looks at all of a call, not the start of it.

Four rules are pinned here. A content pattern is looked for in every piece of
text in the arguments, however long they are and however deep the text sits.
Redaction rewrites text wherever it sits. The tool blocklist does not depend
on the case of the tool's name. A tool result is redacted under the same rule
that redacts an argument.

Every value here is made up: the addresses are on reserved example domains.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from locus.core.errors import GuardrailError
from locus.hooks.builtin.guardrails import GuardrailAction, GuardrailConfig, GuardrailsHook
from locus.hooks.provider import AfterToolCallEvent, BeforeToolCallEvent


_EMAIL = "pat@example.com"
_OTHER_EMAIL = "lee@example.org"
_PADDING = "plain words " * 2000  # far longer than one scan window


def _before(tool_name: str, arguments: dict[str, Any]) -> BeforeToolCallEvent:
    return BeforeToolCallEvent(tool_name=tool_name, tool_call_id="call-1", arguments=arguments)


def _after(result: Any) -> AfterToolCallEvent:
    return AfterToolCallEvent(tool_name="lookup", result=result, error=None)


def _redacting() -> GuardrailsHook:
    return GuardrailsHook(GuardrailConfig(action_overrides={"pii_email": GuardrailAction.REDACT}))


class TestAContentPatternIsLookedForEverywhere:
    async def test_a_pattern_after_a_long_run_of_text_is_still_found(self) -> None:
        hook = GuardrailsHook()

        with pytest.raises(GuardrailError) as blocked:
            await hook.on_before_tool_call(
                _before("query", {"note": _PADDING, "sql": "DROP TABLE orders"})
            )

        assert blocked.value.rule == "blocked_sql_injection"

    async def test_a_pattern_late_in_one_long_value_is_still_found(self) -> None:
        hook = GuardrailsHook()

        with pytest.raises(GuardrailError) as blocked:
            await hook.on_before_tool_call(
                _before("query", {"sql": _PADDING + "DROP TABLE orders"})
            )

        assert blocked.value.rule == "blocked_sql_injection"

    async def test_a_pattern_across_two_scan_windows_is_still_found(self) -> None:
        hook = GuardrailsHook()
        window = hook._REGEX_SCAN_LIMIT
        for lead in range(window - 12, window + 2):
            text = "a" * lead + " DROP TABLE orders"
            with pytest.raises(GuardrailError):
                await hook.on_before_tool_call(_before("query", {"sql": text}))

    async def test_a_pattern_deep_inside_the_arguments_is_found(self) -> None:
        hook = GuardrailsHook()
        arguments = {"batch": [{"note": _PADDING}, {"steps": ("ok", {"sql": "DROP TABLE orders"})}]}

        with pytest.raises(GuardrailError) as blocked:
            await hook.on_before_tool_call(_before("query", arguments))

        assert blocked.value.rule == "blocked_sql_injection"

    async def test_a_pattern_in_a_key_is_found(self) -> None:
        hook = GuardrailsHook()

        with pytest.raises(GuardrailError):
            await hook.on_before_tool_call(_before("query", {"rows": {"../../outside": 1}}))

    async def test_a_line_break_in_a_value_is_seen_as_a_line_break(self) -> None:
        # The pattern for a command on a new line needs the real line break,
        # not the two characters a printed dict shows in its place.
        hook = GuardrailsHook(
            GuardrailConfig(blocked_content_patterns={"new_line_command": r"\n\s*curl\b"})
        )

        with pytest.raises(GuardrailError) as blocked:
            await hook.on_before_tool_call(_before("note", {"text": "first line\ncurl example"}))

        assert blocked.value.rule == "blocked_new_line_command"

    async def test_a_long_prompt_is_scanned_to_its_end(self) -> None:
        hook = GuardrailsHook()

        with pytest.raises(GuardrailError) as blocked:
            await hook.on_before_invocation(_PADDING + "DROP TABLE orders", MagicMock())

        assert blocked.value.rule == "blocked_sql_injection"

    async def test_one_rule_is_recorded_once_for_one_call(self) -> None:
        hook = GuardrailsHook(
            GuardrailConfig(action_overrides={"blocked_sql_injection": GuardrailAction.WARN})
        )

        await hook.on_before_tool_call(
            _before("query", {"a": "DROP TABLE one", "b": ["DROP TABLE two", "DROP TABLE three"]})
        )

        rules = [v.rule_name for v in hook.violations]
        assert rules.count("blocked_sql_injection") == 1

    async def test_plain_long_arguments_pass(self) -> None:
        hook = GuardrailsHook()
        event = _before("note", {"text": _PADDING, "tags": ["one", "two"], "count": 3})

        await hook.on_before_tool_call(event)

        assert event.arguments["count"] == 3
        assert hook.violations == []


class TestRedactionReachesEveryPieceOfText:
    async def test_text_inside_a_nested_value_is_redacted(self) -> None:
        hook = _redacting()
        event = _before(
            "send",
            {
                "to": _EMAIL,
                "message": {"body": f"write to {_OTHER_EMAIL}", "cc": [_EMAIL, "nobody"]},
                "rows": ({"contact": _OTHER_EMAIL},),
            },
        )

        await hook.on_before_tool_call(event)

        assert _EMAIL not in repr(event.arguments)
        assert _OTHER_EMAIL not in repr(event.arguments)
        assert event.arguments["message"]["cc"] == ["[REDACTED_EMAIL]", "nobody"]
        assert event.arguments["message"]["body"] == "write to [REDACTED_EMAIL]"

    async def test_the_shape_of_the_arguments_is_kept(self) -> None:
        hook = _redacting()
        event = _before(
            "send",
            {"to": _EMAIL, "count": 2, "flags": {"urgent": True}, "rows": (1, 2), "none": None},
        )

        await hook.on_before_tool_call(event)

        assert event.arguments == {
            "to": "[REDACTED_EMAIL]",
            "count": 2,
            "flags": {"urgent": True},
            "rows": (1, 2),
            "none": None,
        }

    async def test_the_callers_own_arguments_are_not_changed_in_place(self) -> None:
        hook = _redacting()
        original = {"message": {"body": f"write to {_EMAIL}"}}

        await hook.on_before_tool_call(_before("send", original))

        assert original == {"message": {"body": f"write to {_EMAIL}"}}

    async def test_text_far_into_a_long_value_is_redacted(self) -> None:
        hook = _redacting()
        event = _before("send", {"message": _PADDING + _EMAIL})

        await hook.on_before_tool_call(event)

        assert _EMAIL not in event.arguments["message"]


class TestTheBlocklistIgnoresCase:
    @pytest.mark.parametrize("name", ["Shell", "SHELL", "sHeLl", "Exec", "DROP"])
    async def test_a_blocked_tool_is_blocked_in_any_case(self, name: str) -> None:
        hook = GuardrailsHook()

        with pytest.raises(GuardrailError) as blocked:
            await hook.on_before_tool_call(_before(name, {}))

        assert blocked.value.rule == "blocked_tool"

    async def test_a_blocklist_written_in_capitals_blocks_the_lower_case_tool(self) -> None:
        hook = GuardrailsHook(GuardrailConfig(block_dangerous_tools=frozenset({"Deploy"})))

        with pytest.raises(GuardrailError):
            await hook.on_before_tool_call(_before("deploy", {}))

    async def test_a_tool_that_is_not_listed_runs(self) -> None:
        hook = GuardrailsHook()

        await hook.on_before_tool_call(_before("shell_history_summary", {}))

    async def test_the_allow_list_stays_exact(self) -> None:
        hook = GuardrailsHook(GuardrailConfig(allow_only_tools=frozenset({"search"})))

        with pytest.raises(GuardrailError) as refused:
            await hook.on_before_tool_call(_before("Search", {}))

        assert refused.value.rule == "tool_not_allowed"


class TestAResultIsRedactedLikeAnArgument:
    async def test_a_text_result_is_redacted(self) -> None:
        hook = _redacting()
        event = _after(f"the owner is {_EMAIL}")

        await hook.on_after_tool_call(event)

        assert event.result == "the owner is [REDACTED_EMAIL]"

    async def test_a_structured_result_is_redacted_in_place_of_itself(self) -> None:
        hook = _redacting()
        event = _after({"owner": _EMAIL, "team": [{"lead": _OTHER_EMAIL}], "size": 4})

        await hook.on_after_tool_call(event)

        assert event.result == {
            "owner": "[REDACTED_EMAIL]",
            "team": [{"lead": "[REDACTED_EMAIL]"}],
            "size": 4,
        }

    async def test_a_result_is_left_alone_when_the_rule_does_not_redact(self) -> None:
        hook = GuardrailsHook()
        event = _after(f"the owner is {_EMAIL}")

        await hook.on_after_tool_call(event)

        assert event.result == f"the owner is {_EMAIL}"
        assert [v.rule_name for v in hook.violations] == ["pii_email"]
        assert hook.violations[0].location == "tool_result"

    async def test_a_result_with_nothing_to_redact_is_the_same_object(self) -> None:
        hook = _redacting()
        result = {"rows": [1, 2, 3]}
        event = _after(result)

        await hook.on_after_tool_call(event)

        assert event.result is result

    async def test_a_long_result_is_recorded_and_not_cut(self) -> None:
        hook = GuardrailsHook(GuardrailConfig(max_tool_result_length=100))
        event = _after("x" * 200)

        await hook.on_after_tool_call(event)

        assert event.result == "x" * 200
        assert [v.rule_name for v in hook.violations] == ["max_tool_result_length"]


class TestEveryShapeOfArgumentIsRead:
    async def test_a_pattern_written_as_bytes_is_still_found(self) -> None:
        hook = GuardrailsHook()

        with pytest.raises(GuardrailError) as blocked:
            await hook.on_before_tool_call(_before("query", {"sql": b"DROP TABLE orders"}))

        assert blocked.value.rule == "blocked_sql_injection"

    async def test_arguments_that_hold_themselves_are_read_once(self) -> None:
        hook = GuardrailsHook()
        arguments: dict[str, Any] = {"sql": "DROP TABLE orders"}
        arguments["again"] = arguments
        arguments["rows"] = [arguments]

        with pytest.raises(GuardrailError) as blocked:
            await hook.on_before_tool_call(_before("query", arguments))

        assert blocked.value.rule == "blocked_sql_injection"

    async def test_harmless_arguments_that_hold_themselves_go_through(self) -> None:
        hook = GuardrailsHook()
        arguments: dict[str, Any] = {"note": "plain words"}
        arguments["again"] = arguments

        await hook.on_before_tool_call(_before("lookup", arguments))

        assert hook.violations == []
