# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The command-line reader: every command on a line is found, or the line is not parsed.

A gate that labels a shell line has to see every command the line runs. Where
the reader does not model what the shell would do, it has to say so
(``parsed=False``) instead of guessing, because a caller treats a line that is
not parsed as a command to ask about.

Every line here is a harmless stand-in: ``echo``, ``true``, ``cat`` and a
made-up program called ``marker``. Nothing is run, except in the last test,
which hands such lines to a real shell where each of those names is a shell
function that only notes that it was called.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from locus.control.shell import parse_command


def _programs(line: str) -> list[str]:
    return [c.name for c in parse_command(line).commands if c.argv]


# ------------------------------------------------- quoting the reader models --


@pytest.mark.parametrize(
    "line",
    [
        # ANSI-C quoting: a backslash escapes the quote, unlike in '...'.
        "echo $'a\\'' ; marker #'",
        "cat $'\\'' ; marker x #'",
        # Locale quoting.
        'echo $"a" ; marker',
        # Quotes inside a parameter expansion follow that expansion's rules.
        'echo "${x#\'"\'}" ; marker #\'""',
        "echo ${x:-'a b'}",
        "echo ${x//\\//_}",
        # The old arithmetic form.
        "echo $[1+1]",
    ],
)
def test_a_quoting_form_the_reader_does_not_model_is_not_parsed(line: str) -> None:
    parsed = parse_command(line)
    assert not parsed.parsed
    assert not parsed.is_single


@pytest.mark.parametrize(
    "line",
    [
        "echo $HOME",
        'echo "${HOME}/x" ${1:-.}',
        "echo ${name%.*} ${#name}",
        "echo \"it's\" 'a $b'",
        "printf '%s\\n' \"$x\"",
    ],
)
def test_ordinary_quoting_and_expansions_are_still_parsed(line: str) -> None:
    parsed = parse_command(line)
    assert parsed.parsed
    assert len(parsed.commands) == 1


def test_a_substitution_inside_a_parameter_expansion_is_found() -> None:
    parsed = parse_command("echo ${x:-$(marker a)} done")
    assert parsed.parsed
    assert parsed.has_substitution
    assert _programs(parsed.source) == ["echo", "marker"]


def test_a_backslash_in_backticks_is_read_the_way_the_shell_reads_it() -> None:
    # Inside backticks a backslash before a backtick makes an inner substitution.
    assert "marker" in _programs("echo `echo \\`marker x\\``")
    # One escaped backtick alone leaves the inner text unbalanced.
    assert not parse_command("echo `true \\` x`").parsed


# ------------------------------------- operators are operators, words are words --


@pytest.mark.parametrize(
    ("line", "argv"),
    [
        ("echo ';' marker", ("echo", ";", "marker")),
        ("echo a \\; marker", ("echo", "a", ";", "marker")),
        ('echo "&&" marker', ("echo", "&&", "marker")),
        ("echo '|' marker", ("echo", "|", "marker")),
        ("echo '(' marker ')'", ("echo", "(", "marker", ")")),
    ],
)
def test_a_quoted_or_escaped_operator_is_an_argument(line: str, argv: tuple[str, ...]) -> None:
    (only,) = parse_command(line).commands
    assert only.argv == argv


def test_a_quoted_angle_bracket_is_not_a_redirection() -> None:
    (only,) = parse_command("cat '>' marker").commands
    assert only.argv == ("cat", ">", "marker")
    assert only.redirects == ()
    assert not only.writes_files


@pytest.mark.parametrize(
    "line",
    [
        "cat -exec ; marker x",
        "echo -ok ; marker x",
        "cat -execdir ; marker x",
        "echo -okdir + ; marker x",
    ],
)
def test_only_find_has_an_exec_terminator(line: str) -> None:
    first, second = parse_command(line).commands
    assert second.name == "marker"
    assert second.connector == ";"
    assert "marker" not in first.argv


@pytest.mark.parametrize(
    "line",
    [
        "find . -exec true ; marker x",
        "find . -exec ; marker x",
        "find . -ok true + ; marker x",
    ],
)
def test_an_unescaped_semicolon_ends_the_find_command_too(line: str) -> None:
    parsed = parse_command(line)
    top = [c.name for c in parsed.top_level]
    assert top == ["find", "marker"]


def test_find_still_hands_its_exec_the_words_up_to_the_escaped_terminator() -> None:
    find, echo = parse_command("find . -name '*.py' -exec echo {} \\; -print").commands
    assert find.argv[-1] == "-print"
    assert echo.argv == ("echo", "{}")
    assert echo.origin == "exec"


# --------------------------------------------------------- here-documents --


@pytest.mark.parametrize(
    "header",
    ["E'O'F", "'E'OF", 'E"O"F', '"E"OF', "\\EOF", "E\\OF", "'EOF'", '"EOF"', "EOF"],
)
def test_a_here_document_ends_at_its_delimiter_however_it_is_quoted(header: str) -> None:
    parsed = parse_command(f"cat <<{header}\nbody line\nEOF\nmarker x")
    assert parsed.parsed
    assert _programs(parsed.source) == ["cat", "marker"]
    assert ("<<", "EOF") in parsed.commands[0].redirects


@pytest.mark.parametrize("header", ["E'O'F", 'E"O"F', "\\EOF", "'EOF'"])
def test_a_delimiter_quoted_in_any_part_runs_nothing_in_the_body(header: str) -> None:
    parsed = parse_command(f"cat <<{header}\n$(marker a) `marker b`\nEOF\ntrue")
    assert _programs(parsed.source) == ["cat", "true"]
    assert not parsed.has_substitution


@pytest.mark.parametrize(
    "line",
    [
        "cat <<$X\nbody\n$X\nmarker x",
        "cat <<`true`\nbody\nEOF\nmarker x",
        "cat <<'EOF\nbody\nEOF\nmarker x",
        "cat <<$'EOF'\nbody\nEOF\nmarker x",
    ],
)
def test_a_delimiter_the_reader_cannot_unquote_is_not_parsed(line: str) -> None:
    assert not parse_command(line).parsed


@pytest.mark.parametrize(
    "line",
    [
        "echo $((1<<2))\nmarker x\n2",
        "echo $(( 1 << 2 ))\nmarker x\n2",
        "(( n = 1 << 2 ))\nmarker x\n2",
    ],
)
def test_a_shift_inside_arithmetic_is_not_a_here_document(line: str) -> None:
    assert "marker" in _programs(line)


# ----------------------------------------------------------- shell keywords --


@pytest.mark.parametrize(
    ("line", "programs"),
    [
        ("for f in a b; do marker $f; done", ["marker"]),
        ("for f in a b\ndo\n  marker $f\ndone", ["marker"]),
        ("for f do marker $f; done", ["marker"]),
        ("select f in a b; do marker $f; done", ["marker"]),
        ("if true; then marker a; fi", ["true", "marker"]),
        ("if true; then echo a; elif true; then marker b; else cat c; fi", None),
        ("while true; do marker a; done", ["true", "marker"]),
        ("until true; do marker a; done", ["true", "marker"]),
        ("case x in a) marker a;; esac", ["marker"]),
        ("function f { marker a; }", ["marker"]),
        ("coproc marker a", ["marker"]),
        ("coproc job { marker a; }", ["marker"]),
        ("if ! marker a; then true; fi", ["marker", "true"]),
    ],
)
def test_a_keyword_is_looked_through_to_the_program(line: str, programs: list[str] | None) -> None:
    found = _programs(line)
    assert "marker" in found
    for keyword in ("for", "select", "do", "done", "if", "then", "elif", "else", "fi"):
        assert keyword not in found
    for keyword in ("while", "until", "case", "esac", "function", "coproc", "in"):
        assert keyword not in found
    if programs is not None:
        assert found == programs


def test_a_keyword_is_only_a_keyword_where_a_command_starts() -> None:
    (only,) = parse_command("echo if then do done").commands
    assert only.argv == ("echo", "if", "then", "do", "done")


def test_the_words_of_a_command_keep_the_keyword_as_written() -> None:
    commands = parse_command("for f in a; do marker x; done").commands
    by_program = {c.name: c for c in commands if c.argv}
    assert by_program["marker"].argv == ("marker", "x")
    assert by_program["marker"].words == ("do", "marker", "x")
    assert by_program["marker"].text == "do marker x"


# ------------------------------------------------ against a real shell --

#: Lines made only of the stand-ins below. Each is run by a real shell in
#: which ``echo``, ``true``, ``cat`` and ``marker`` are functions that write
#: their own name to a log and do nothing else.
DIFFERENTIAL_LINES = [
    "echo a; marker b",
    "echo a && marker b || true",
    "echo a | cat | marker",
    "echo ';' marker",
    "echo a \\; marker",
    "echo 'a b' \"c d\" marker",
    "echo $(marker a)",
    "echo `marker a`",
    "echo `echo \\`marker a\\``",
    'echo "$(marker a)"',
    "echo $'a\\'' ; marker #'",
    "cat -exec ; marker x",
    "echo -ok ; marker x",
    "cat <<E'O'F\nbody\nEOF\nmarker x",
    "cat <<'E'OF\nbody\nEOF\nmarker x",
    'cat <<E"O"F\nbody\nEOF\nmarker x',
    "cat <<\\EOF\nbody $(marker a)\nEOF\ntrue",
    "cat <<EOF\nbody $(marker a)\nEOF\ntrue",
    "cat <<-EOF\n\tbody\n\tEOF\nmarker x",
    "echo $((1<<2))\nmarker x\n2",
    "for f in a b; do marker $f; done",
    "for f in a b\ndo\n  marker $f\ndone",
    "if true; then marker a; else cat b; fi",
    "if ! true; then echo a; else marker b; fi",
    "while true; do marker a; break; done",
    "case x in x) marker a;; esac",
    "{ echo a; marker b; }",
    "(echo a; marker b)",
    "! marker a",
    "echo a # marker b",
    "echo a#b; marker c",
    "echo 'it''s' ; marker",
    'echo "a\\"; echo b; marker \\""',
    "echo ${x:-$(marker a)}",
    "echo a |\n marker",
    "echo a &&\n marker",
]

_PREAMBLE = """
note() { printf '%s\\n' "$1" >> "$LOCUS_TEST_LOG"; }
echo() { note echo; }
true() { note true; }
cat() { note cat; }
marker() { note marker; }
"""


def _real_shell() -> str | None:
    if sys.platform == "win32":
        return None
    return shutil.which("bash") or shutil.which("sh")


@pytest.mark.skipif(_real_shell() is None, reason="needs a POSIX shell")
@pytest.mark.parametrize("line", DIFFERENTIAL_LINES)
def test_every_command_a_real_shell_starts_is_one_the_reader_found(
    line: str, tmp_path: Path
) -> None:
    """What the shell ran is a subset of what the reader listed, or the line is not parsed.

    The shell may run fewer commands than the reader lists (``a || b`` skips
    ``b``); it must never run one the reader did not see.
    """
    shell = _real_shell()
    assert shell is not None
    log = tmp_path / "ran.log"
    log.write_text("")
    script = tmp_path / "line.sh"
    script.write_text(_PREAMBLE + line + "\n")
    subprocess.run(  # noqa: S603 - a fixed shell on a script of stand-in functions
        [shell, str(script)],
        cwd=tmp_path,
        env={"PATH": "/nonexistent", "LOCUS_TEST_LOG": str(log)},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=20,
        check=False,
    )
    ran = set(log.read_text().split())

    parsed = parse_command(line)
    if not parsed.parsed:
        return
    found = {c.name for c in parsed.commands if c.argv}
    assert ran <= found, f"the shell ran {sorted(ran - found)} unseen by the reader"
