# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Finding things: glob by name, grep by content.

When the workspace has ripgrep (``BackendCapabilities.has_rg``) both run it
through the workspace's own shell: it is faster, it reads ``.gitignore``,
and ``grep`` stops as soon as it has a page of results instead of reading a
million matches to print three hundred. Otherwise — or when ripgrep refuses
a pattern Python accepts, such as a look-behind — they fall back to the
backend's own walk, which skips the same noise directories.

Both tools are reads, so the program they start is not looked up by name
each time. It is found once per session, as an absolute path in a folder of
the ``PATH`` that is itself absolute and outside the workspace root, and
started by that path. A ripgrep inside the workspace is not used, and the
script around it starts no other program: what it needs besides ripgrep is
built into the shell.
"""

from __future__ import annotations

import re
import shlex
from datetime import UTC, datetime

from locus.core.json_schema import bounded_pattern
from locus.deepagent.backends.protocol import BackendError
from locus.harness.backend import SKIP_DIRS
from locus.harness.tools.common import HarnessContext, outside
from locus.tools.decorator import Tool, tool


__all__ = ["GLOB_LIMIT", "GREP_LIMIT", "SEARCH_TIMEOUT", "make_glob", "make_grep"]

#: How many results glob and grep return per call. ``offset`` pages past it.
GLOB_LIMIT = 500
GREP_LIMIT = 300

#: Seconds a search may take.
SEARCH_TIMEOUT = 60

_MARK = "__locus_rg_exit="

#: Finds ripgrep through the workspace's shell, for a backend that does not
#: say where it is. Shell builtins only, so the search for one program does
#: not start another by name. It prints the first ``rg`` that is a regular
#: file, not a link, in a folder of ``PATH`` given as an absolute path whose
#: real location is outside the workspace root (``{root}``).
_FIND_RG = (
    "root=$(cd -P -- {root} 2>/dev/null && pwd -P) || exit 0; "
    "old=$IFS; IFS=:; set -f; "
    "for d in $PATH; do "
    "IFS=$old; set +f; "
    'case "$d" in /*) ;; *) continue ;; esac; '
    '[ -f "$d/rg" ] && [ -x "$d/rg" ] && [ ! -L "$d/rg" ] || continue; '
    'dir=$(cd -P -- "$d" 2>/dev/null && pwd -P) || continue; '
    'case "$dir/" in "${{root%/}}"/*) continue ;; esac; '
    'printf "%s\\n" "$dir/rg"; exit 0; '
    "done"
)


class _Ripgrep:
    """Where one session's ripgrep is, as an absolute path to start it by.

    A backend that says where it is (``rg_program``) is asked each time, so
    the answer follows a workspace whose root or confinement changes. Any
    other workspace is asked once, through its shell.
    """

    def __init__(self, h: HarnessContext) -> None:
        self._h = h
        self._looked = False
        self._program: str | None = None

    def program(self) -> str | None:
        """The absolute path to start, or ``None`` when there is no ripgrep to use."""
        if hasattr(self._h.backend, "rg_program"):
            return self._find()
        if not self._looked:
            self._program = self._find()
            self._looked = True
        return self._program

    def _find(self) -> str | None:
        backend = self._h.backend
        caps = backend.capabilities
        if not (caps.has_rg and caps.can_exec):
            return None
        if hasattr(backend, "rg_program"):
            # The host backend knows (``LocalBackend.rg_program``).
            known = backend.rg_program
            return known if isinstance(known, str) and known else None
        try:
            result = backend.exec(
                _FIND_RG.format(root=shlex.quote(caps.root)), timeout=SEARCH_TIMEOUT, cwd=caps.root
            )
        except BackendError:
            return None
        if result.timed_out or result.exit_code != 0:
            return None
        lines = result.output.decode("utf-8", errors="replace").splitlines()
        found = lines[-1] if lines else ""
        if not found.startswith("/") or not found.endswith("/rg") or not found.isprintable():
            return None
        if _under(found, caps.root):
            return None
        return found


def _under(path: str, root: str) -> bool:
    """Whether ``path`` is ``root`` or lies under it, by its text."""
    prefix = root.rstrip("/") + "/"
    return path == root or path.startswith(prefix)


def _rg_excludes() -> str:
    """The directories the walk skips, for when they are not ignored."""
    out = ["--hidden", "--glob", "'!.git'"]
    for name in sorted(SKIP_DIRS - {".git"}):
        out += ["--glob", shlex.quote(f"!{name}")]
    return " ".join(out)


def _page(items: list[str], offset: int, limit: int) -> str:
    """One page of results, and how to ask for the next."""
    shown = items[offset : offset + limit]
    if not shown:
        return f"{len(items):,} results — offset {offset} is past the end"
    rest = len(items) - (offset + len(shown))
    tail = f"\n... {rest:,} more — call again with offset={offset + len(shown)}"
    return "\n".join(shown) + (tail if rest > 0 else "")


def _rel(path: str, top: str) -> str:
    prefix = top.rstrip("/") + "/"
    return path.removeprefix(prefix) if path.startswith(prefix) else path


def _ripgrep(h: HarnessContext, command: str, cwd: str, keep: int | None) -> list[str] | None:
    """Run ripgrep in the workspace; its lines, or None when it could not search.

    ``command`` starts ripgrep by its absolute path. The exit status
    survives the pipe by way of descriptor 4, so "found nothing" (1) and
    "could not run this search" (2) stay different things. The first
    ``keep`` lines are passed on by a loop of the shell's own, not by
    ``head``: nothing here is started by name.
    """
    first = ""
    if keep:
        first = (
            f' | {{ n=0; while [ "$n" -lt {int(keep)} ] && IFS= read -r line; do '
            'printf "%s\\n" "$line"; n=$((n + 1)); done; }'
        )
    script = (
        f"exec 3>&1; s=$( {{ {{ {command} 2>/dev/null; echo $? >&4; }}{first} >&3; }} 4>&1 ); "
        f'echo "{_MARK}$s"'
    )
    try:
        result = h.backend.exec(script, timeout=SEARCH_TIMEOUT, cwd=cwd)
    except BackendError:
        return None
    lines = result.output.decode("utf-8", errors="replace").splitlines()
    status = lines.pop() if lines and lines[-1].startswith(_MARK) else ""
    code = status.removeprefix(_MARK).strip()
    if result.timed_out or not code.isdigit():
        return None
    # 0 found, 1 found nothing, 141 stopped once the reader had enough.
    if int(code) not in (0, 1, 141) and not lines:
        return None
    return [line.removeprefix("./") for line in lines if line]


def make_glob(h: HarnessContext) -> Tool:
    """The ``glob`` tool over ``h``."""
    ripgrep = _Ripgrep(h)

    def glob(pattern: str, path: str = ".", offset: int = 0) -> str:
        """Find files by name pattern, newest first. Honours .gitignore.

        Args:
            pattern: A glob like ``**/*.py`` or ``test_*.py``.
            path: Directory to search from.
            offset: Skip this many results, to page through a long listing.
        """
        try:
            top = h.backend.resolve(path)
        except BackendError:
            return outside(path, h.backend.capabilities.root)
        found: list[str] | None = None
        program = ripgrep.program()
        if program is not None:
            found = _ripgrep(
                h,
                f"{shlex.quote(program)} --files --sortr modified {_rg_excludes()} "
                f"--glob {shlex.quote(pattern)} .",
                top,
                None,
            )
        if found is None:
            try:
                infos = h.backend.glob(pattern, path=path, timeout_s=SEARCH_TIMEOUT)
            except BackendError:
                infos = []
            oldest = datetime.min.replace(tzinfo=UTC)
            infos.sort(key=lambda i: (i.modified_at or oldest, i.path), reverse=True)
            found = [_rel(i.path, top) for i in infos]
        if not found:
            return f"no files matching {pattern}"
        return _page(found, max(0, int(offset)), GLOB_LIMIT)

    return tool(glob)


def make_grep(h: HarnessContext) -> Tool:
    """The ``grep`` tool over ``h``."""
    ripgrep = _Ripgrep(h)

    def grep(pattern: str, path: str = ".", glob_filter: str = "*", offset: int = 0) -> str:
        """Search file contents with a regular expression. Honours .gitignore.

        Args:
            pattern: Python regular expression.
            path: Directory or file to search.
            glob_filter: Only search files matching this name pattern.
            offset: Skip this many matches, to page through a long result.
        """
        try:
            # The same limit whichever engine runs the search, so a pattern
            # is refused here and not halfway into the fallback.
            bounded_pattern(pattern)
        except re.error as exc:
            return f"bad regex: {exc}"
        caps = h.backend.capabilities
        try:
            target = h.backend.resolve(path)
        except BackendError:
            return outside(path, caps.root)
        start = max(0, int(offset))
        want = start + GREP_LIMIT
        hits: list[str] | None = None
        program = ripgrep.program()
        if program is not None:
            where = _rel(target, caps.root) if target != caps.root else "."
            argv = f"{shlex.quote(program)} --line-number --no-heading --with-filename "
            argv += "--color never "
            argv += _rg_excludes()
            if glob_filter and glob_filter != "*":
                argv += f" --glob {shlex.quote(glob_filter)}"
            argv += f" --regexp {shlex.quote(pattern)} -- {shlex.quote(where)}"
            # One more than the page, to know there is another.
            raw = _ripgrep(h, argv, caps.root, want + 1)
            if raw is not None:
                hits = []
                for line in raw:
                    name, _, rest = line.partition(":")
                    number, _, text = rest.partition(":")
                    hits.append(f"{name}:{number}: {text.strip()[:200]}")
        if hits is None:
            # No ripgrep, or a pattern its engine refused (look-behind,
            # back-references): the walk reads it the way Python does.
            try:
                matches = h.backend.grep(
                    pattern, path=path, glob_filter=glob_filter or "*", limit=want + 1
                )
            except BackendError:
                matches = []
            hits = [f"{_rel(m.path, caps.root)}:{m.line}: {m.text.strip()[:200]}" for m in matches]
        if not hits:
            return f"no matches for {pattern}"
        # One more than the page was collected only to know there are more;
        # how many more is not worth reading the rest of the tree to find out.
        shown = hits[start:want]
        if len(hits) > want:
            return "\n".join(shown) + (
                f"\n... more matches — narrow the pattern, or call again with offset={want}"
            )
        if not shown:
            return f"no matches for {pattern} past offset {start}"
        return "\n".join(shown)

    return tool(grep)
