# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
r"""mkdocs hook: a pipe in the code of a table cell is shown as a pipe.

A table row is split into cells at ``|``, so a command that holds one is
written with a backslash in front::

    | `git diff \| locus -p "review this diff"` | the diff as part of the prompt |

GitHub drops the backslash when it shows the row. Python-Markdown does not
split a cell inside a code span, and keeps the span as written: the page
shows ``git diff \| locus``, which fails when it is copied into a shell.

This takes the backslash out of ``\|`` in the inline code of table cells, so
the same source reads the same on GitHub and on the site. Code outside a
table is left as written, and so is the Markdown that hooks/llms_txt.py
publishes beside each page.
"""

from __future__ import annotations

import re
from typing import Any


_CELL = re.compile(r"(<t[dh]\b[^>]*>)(.*?)(</t[dh]>)", re.DOTALL)
_CODE = re.compile(r"(<code(?:\s[^>]*)?>)(.*?)(</code>)", re.DOTALL)


def _in_code(found: re.Match[str]) -> str:
    return found.group(1) + found.group(2).replace("\\|", "|") + found.group(3)


def _in_cell(found: re.Match[str]) -> str:
    body = found.group(2)
    if "\\|" not in body:
        return found.group(0)
    return found.group(1) + _CODE.sub(_in_code, body) + found.group(3)


def unescape_pipes(html: str) -> str:
    """Return ``html`` with ``\\|`` shown as ``|`` in the inline code of table cells."""
    if "\\|" not in html:
        return html
    return _CELL.sub(_in_cell, html)


def on_page_content(html: str, page: Any, config: Any, files: Any) -> str:  # noqa: ARG001
    return unescape_pipes(html)
