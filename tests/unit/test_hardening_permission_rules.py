# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Shell permission rules: an allow rule covers a whole line, a deny rule finds its command.

An allow rule must not let through a line that runs something the rule does
not name, and a deny or ask rule must still find its program when the line
hides it: behind a keyword, after a here-document, under another path, or on
a line the reader could not parse.

The lines are stand-ins: ``cat``, ``echo``, ``true`` and a made-up program
called ``marker``. Nothing is run. Each test reads the rule that decides.
"""

from __future__ import annotations

import pytest

from locus.control.permissions import PermissionRules


def _outcome(rules: PermissionRules, command: str) -> str | None:
    match = rules.match("bash", command=command)
    return match.outcome if match else None


ALLOW_READERS = PermissionRules.from_settings(
    {"allow": ["Bash(cat:*)", "Bash(echo:*)", "Bash(find:*)"]}
)
DENY_MARKER = PermissionRules.from_settings(
    {"allow": ["Bash(cat:*)", "Bash(echo:*)", "Bash(find:*)"], "deny": ["Bash(marker:*)"]}
)
ASK_MARKER = PermissionRules.from_settings({"allow": ["Bash"], "ask": ["Bash(marker:*)"]})


@pytest.mark.parametrize(
    "command",
    [
        # A quoting form the reader does not model: the rest of the line is unknown.
        "cat $'a\\'' ; marker x #'",
        'echo "${x#\'"\'}" ; marker x #\'""',
        # Only find has an -exec terminator.
        "cat -exec ; marker x",
        "echo -ok ; marker x",
        "find . -exec ; marker x",
        # A here-document ends at its delimiter, however that is quoted.
        "cat <<E'O'F\nbody\nEOF\nmarker x",
        "cat <<'E'OF\nbody\nEOF\nmarker x",
        # A shift in arithmetic is not a here-document.
        "echo $((1<<2))\nmarker x\n2",
        # A substitution inside a backtick substitution.
        "echo `echo \\`marker x\\``",
    ],
)
def test_an_allow_rule_does_not_cover_a_line_with_a_command_it_does_not_name(
    command: str,
) -> None:
    assert _outcome(ALLOW_READERS, command) is None


@pytest.mark.parametrize(
    "command",
    ["cat notes.txt", "cat a | cat b", "echo a; echo b", "find . -name x", "echo ';' marker"],
)
def test_an_allow_rule_still_covers_the_lines_it_names(command: str) -> None:
    assert _outcome(ALLOW_READERS, command) == "allow"


@pytest.mark.parametrize(
    "command",
    [
        # Behind a shell keyword.
        "for f in a b; do marker $f; done",
        "if true; then marker a; fi",
        "while true; do marker a; done",
        "case x in x) marker a;; esac",
        # After a command the reader used to run together with it.
        "cat -exec ; marker x",
        "find . -exec true ; marker x",
        "cat <<E'O'F\nbody\nEOF\nmarker x",
        "echo `echo \\`marker x\\``",
        # Under another path, or in another letter case.
        "/opt/tools/marker x",
        "./marker x",
        "echo a; ../bin/marker x",
        "sudo /opt/tools/marker x",
        "MARKER x",
        "Marker x",
    ],
)
def test_a_deny_rule_finds_its_program_wherever_the_line_puts_it(command: str) -> None:
    assert _outcome(DENY_MARKER, command) == "deny"
    assert _outcome(ASK_MARKER, command) == "ask"


@pytest.mark.parametrize(
    "command",
    [
        "cat $'a\\'' ; marker x #'",
        "echo $'x' ; /opt/tools/marker x",
        'echo "never closed\nmarker x',
        "echo $[1+1] && marker x",
        "cat <<$X\nbody\n$X\nmarker x",
    ],
)
def test_a_deny_rule_covers_a_line_that_cannot_be_parsed_when_its_text_names_the_program(
    command: str,
) -> None:
    # With no structure to go on, the rule is matched against the text.
    # Covering one line too many is the safe error for a rule that restricts.
    assert _outcome(DENY_MARKER, command) == "deny"
    assert _outcome(ASK_MARKER, command) == "ask"


@pytest.mark.parametrize(
    ("rule", "command"),
    [
        ("Bash(marker *)", "echo $'x' ; marker y"),
        ("Bash(marker --all)", "echo $'x' ; marker --all"),
        ("Bash(marker run:*)", "echo $'x' ; marker run now"),
    ],
)
def test_every_kind_of_shell_rule_is_matched_against_an_unparsed_line(
    rule: str, command: str
) -> None:
    rules = PermissionRules.from_settings({"deny": [rule]})
    assert _outcome(rules, command) == "deny"


@pytest.mark.parametrize(
    "command", ["echo $'x' markers", "echo $'x' ; supermarker y", "echo $'x' ; marker-tool y"]
)
def test_a_longer_word_on_an_unparsed_line_is_not_the_program(command: str) -> None:
    assert _outcome(PermissionRules.from_settings({"deny": ["Bash(marker:*)"]}), command) is None


def test_an_allow_rule_names_the_program_as_written() -> None:
    # An allow rule lifts a restriction, so it is matched on the exact words:
    # the same name under another path or in another case is another program.
    assert _outcome(ALLOW_READERS, "/opt/tools/cat notes.txt") is None
    assert _outcome(ALLOW_READERS, "./cat notes.txt") is None
    assert _outcome(ALLOW_READERS, "CAT notes.txt") is None


def test_a_line_that_cannot_be_parsed_is_never_allowed_by_a_rule() -> None:
    line = "cat $'x'"
    assert _outcome(PermissionRules.from_settings({"allow": [f"Bash({line})"]}), line) is None
    assert _outcome(PermissionRules.from_settings({"allow": ["Bash(cat:*)"]}), line) is None
