# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The engine keeps to the sizes the client's lint rules keep it to.

A file stays within 500 lines of code and a function within 100: blank lines,
comments and docstrings are not counted, as ``max-lines`` and
``max-lines-per-function`` do not count them in ``client/eslint.config.js``.
Complexity is ruff's to check (``C901`` in ``pyproject.toml``).
"""

from __future__ import annotations

import ast
import functools
import io
import tokenize
from pathlib import Path

from conftest import SRC

MAX_FILE_LINES = 500
MAX_FUNCTION_LINES = 100

_NOT_CODE = (
    tokenize.COMMENT,
    tokenize.NL,
    tokenize.NEWLINE,
    tokenize.INDENT,
    tokenize.DEDENT,
    tokenize.ENDMARKER,
)


def code_lines(source: str) -> tuple[ast.Module, set[int]]:
    """The tree of ``source``, and the numbers of its lines that hold code."""
    tree = ast.parse(source)
    docstrings: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        first = node.body[0] if node.body else None
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
        ):
            docstrings |= set(range(first.lineno, (first.end_lineno or first.lineno) + 1))
    held: set[int] = set()
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type not in _NOT_CODE:
            held |= set(range(token.start[0], token.end[0] + 1))
    return tree, held - docstrings


@functools.cache
def sizes() -> tuple[dict[str, int], dict[str, int]]:
    """Lines of code in each file of the package, and in each of its functions."""
    files: dict[str, int] = {}
    functions: dict[str, int] = {}
    for path in sorted((SRC / "locus_code").rglob("*.py")):
        name = str(path.relative_to(SRC))
        tree, code = code_lines(path.read_text(encoding="utf-8"))
        files[name] = len(code)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                span = set(range(node.lineno, (node.end_lineno or node.lineno) + 1))
                functions[f"{name}:{node.lineno} {node.name}"] = len(code & span)
    return files, functions


def test_what_counts_as_a_line_of_code() -> None:
    source = (
        '"""A module."""\n'
        "\n"
        "# a comment\n"
        "def f(\n"
        "    a: int,\n"
        ") -> int:\n"
        '    """Says what it does.\n'
        "\n"
        "    Over three lines.\n"
        '    """\n'
        "    b = a + 1  # counted: there is code on the line\n"
        "\n"
        "    return b\n"
    )
    _, code = code_lines(source)
    assert sorted(code) == [4, 5, 6, 11, 13]


def test_no_file_is_over_the_limit() -> None:
    files, _ = sizes()
    assert len(files) > 100, f"the package was not found under {Path(SRC)}"
    over = {name: lines for name, lines in files.items() if lines > MAX_FILE_LINES}
    assert not over, f"over {MAX_FILE_LINES} lines of code, to be split by topic: {over}"


def test_no_function_is_over_the_limit() -> None:
    _, functions = sizes()
    over = {name: lines for name, lines in functions.items() if lines > MAX_FUNCTION_LINES}
    assert not over, f"over {MAX_FUNCTION_LINES} lines of code, to be split into steps: {over}"
