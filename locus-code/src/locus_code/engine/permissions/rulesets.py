# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Rules: read from the settings, and how a rule's pattern is matched against a path."""

from __future__ import annotations

import fnmatch
import ntpath
import os
import re
import sys
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

from locus.control import (
    PermissionMatch,
    PermissionRule,
    PermissionRules,
)
from locus.control.permissions import OUTCOMES

from locus_code.engine.winpaths import on_windows, slashed

if TYPE_CHECKING:
    pass


def rules_from_settings(
    permissions: Mapping[str, Any] | None,
    root: Path,
    problems: list[str],
    source: str = "settings",
) -> PermissionRules:
    """The rules a ``permissions`` block holds, taken one entry at a time.

    An entry that is not a rule is added to ``problems``, with the list it is
    in, and left out. Every other entry stays in force: a typo, or a project
    file somebody else wrote, must not switch off the person's own rules.
    """
    kept: dict[str, list[PermissionRule]] = {"allow": [], "ask": [], "deny": []}
    for outcome, rules in kept.items():
        raw = (permissions or {}).get(outcome)
        if raw is None:
            continue
        if isinstance(raw, (str, bytes, Mapping)) or not isinstance(raw, Iterable):
            problems.append(
                f"permissions.{outcome} must be a list of rules, not {type(raw).__name__}, so it "
                "is ignored. The other rules stay in force."
            )
            continue
        for entry in raw:
            try:
                if not isinstance(entry, str):
                    raise ValueError("not text")
                rules.append(PermissionRule.parse(entry, source=source))
            except ValueError:
                shown = repr(entry)
                shown = shown if len(shown) <= 80 else shown[:79] + "…"
                problems.append(
                    f"permissions.{outcome}: {shown} is not a permission rule (expected Tool or "
                    "Tool(pattern)), so this entry is ignored. The other rules stay in force."
                )
    return PermissionRules(
        allow=tuple(kept["allow"]), ask=tuple(kept["ask"]), deny=tuple(kept["deny"]), root=root
    )


#: Rule names whose pattern is a path.
_PATH_RULES = frozenset(
    {"read", "edit", "write", "multi_edit", "multiedit", "notebook_edit", "append", "*"}
)


_GLOB = re.compile(r"[*?]")


def _fold(text: str) -> str:
    """``text`` the way a volume that ignores case compares it."""
    return unicodedata.normalize("NFC", text).casefold()


def _anchored(spec: str, root: Path) -> str | None:
    """The absolute pattern a path rule stands for; ``None`` for a bare name.

    Anchored as the SDK's matcher anchors it: ``//abs``, ``~/home``, and
    everything else under the project.
    """
    if on_windows():
        return _anchored_windows(spec, str(root))
    if "/" not in spec:
        return None
    if spec.startswith("//"):
        return spec[1:]
    if spec.startswith("~/"):
        return str(Path.home()) + spec[1:]
    if spec.startswith("/"):
        return str(root) + spec
    return str(root / spec.removeprefix("./"))


def _resolved(pattern: str) -> str:
    """An absolute pattern, with the symbolic links of its literal part followed."""
    parts = pattern.split("/")
    literal = next((at for at, part in enumerate(parts) if _GLOB.search(part)), len(parts))
    head = "/".join(parts[:literal]) or "/"
    if on_windows():
        # ``C:`` alone is the folder last used on the drive, not the top of it.
        head = slashed(os.path.realpath(head + "/" if head.endswith(":") else head))
    else:
        head = os.path.realpath(head)
    return "/".join([head.rstrip("/"), *parts[literal:]]) if literal < len(parts) else head


def _absolute(pattern: str) -> str:
    """An anchored pattern, written as the rule for an absolute path: ``//abs``."""
    if on_windows() and not pattern.startswith("/"):
        return "//" + pattern  # it begins with its drive, not with a slash
    return "/" + pattern


# ------------------------------------------------------------------ Windows --
#
# The SDK's matcher splits a path and a pattern on ``/`` alone, so on Windows a
# pattern with a folder in it matches no path at all: ``./secrets/**`` does not
# cover ``C:\proj\secrets\key.pem``, and a deny rule for a folder does nothing.
# Until the SDK compares the two in one form, path rules are matched here on
# Windows, by the same reading of a pattern.


_DRIVE = re.compile(r"[A-Za-z]:")


def _anchored_windows(spec: str, root: str) -> str | None:
    r""":func:`_anchored` on Windows, in the form :func:`slashed` gives a path.

    A rule is written there with either slash. One that begins with a drive
    is absolute as it stands (``C:/Users/me/keys/**``), and so is the same
    after ``//``, as on other systems. ``//Users/me`` is on the project's
    drive.
    """
    spec = spec.replace("\\", "/")
    if "/" not in spec:
        return None
    if spec.startswith("//"):
        rest = spec[2:] if _DRIVE.match(spec, 2) else spec[1:]
    elif spec.startswith("~/"):
        rest = ntpath.join(str(Path.home()), spec[2:])
    else:
        rest = spec.removeprefix("./").lstrip("/")
    return slashed(ntpath.normpath(ntpath.join(root, rest)))


@lru_cache(maxsize=512)
def _glob(pattern: str) -> re.Pattern[str]:
    """A path pattern as the SDK reads one.

    ``**`` crosses folders, ``*`` and ``?`` do not, and ``/**`` at the end
    covers the folder itself as well as what is in it.
    """
    out: list[str] = []
    at = 0
    while at < len(pattern):
        if pattern.startswith("/**", at) and at + 3 == len(pattern):
            out.append("(?:/.*)?")
            at += 3
        elif pattern.startswith("**/", at):
            out.append("(?:.*/)?")
            at += 3
        elif pattern.startswith("**", at):
            out.append(".*")
            at += 2
        elif pattern[at] == "*":
            out.append("[^/]*")
            at += 1
        elif pattern[at] == "?":
            out.append("[^/]")
            at += 1
        else:
            out.append(re.escape(pattern[at]))
            at += 1
    return re.compile("".join(out))


def _covers_windows(spec: str | None, path: str, root: str) -> bool:
    """Whether a rule's pattern covers ``path``, both brought to one form first."""
    if spec is None:
        return True
    if spec.startswith("domain:"):
        return False
    target = slashed(ntpath.normpath(ntpath.join(root, path)))
    anchored = _anchored_windows(spec, root)
    if anchored is None:
        return fnmatch.fnmatchcase(target.rsplit("/", 1)[-1], spec)
    return _glob(anchored).fullmatch(target) is not None


def _decides(rules: PermissionRules, tool: str, path: str) -> PermissionMatch | None:
    """The rule in ``rules`` that decides what ``tool`` may do with ``path``.

    The SDK's answer everywhere but on Windows, where its matcher cannot give
    one; there the strongest outcome wins in the same order.
    """
    if not on_windows():
        return rules.match(tool, path=path)
    root = str(rules.root or Path.cwd())
    for outcome in OUTCOMES:
        for rule in getattr(rules, outcome):
            if _covers(rule, tool, rules.aliases) and _covers_windows(rule.specifier, path, root):
                return PermissionMatch(outcome=outcome, rule=rule)
    return None


@dataclass(frozen=True)
class _Paths:
    """A rule set, ready to be asked about a path under each of the path's names."""

    #: The rules as written, and with their patterns' symbolic links followed.
    spelled: tuple[PermissionRules, ...]
    #: The same with case set aside, for a volume that ignores it.
    folded: tuple[PermissionRules, ...]
    #: Each rewritten rule, back to the rule as it was written.
    written: Mapping[PermissionRule, PermissionRule]

    @classmethod
    def of(cls, rules: PermissionRules, root: Path) -> _Paths:
        written: dict[PermissionRule, PermissionRule] = {}

        def rewritten(given: PermissionRules, rewrite: Callable[[str], str]) -> PermissionRules:
            def each(group: tuple[PermissionRule, ...]) -> tuple[PermissionRule, ...]:
                out: list[PermissionRule] = []
                for rule in group:
                    spec = rule.specifier
                    if (
                        spec is None
                        or rule.tool.lower() not in _PATH_RULES
                        or spec.startswith("domain:")
                    ):
                        out.append(rule)
                        continue
                    changed = replace(rule, specifier=rewrite(spec))
                    if changed != rule:
                        written[changed] = written.get(rule, rule)
                    out.append(changed)
                return tuple(out)

            return replace(
                given, allow=each(given.allow), ask=each(given.ask), deny=each(given.deny)
            )

        def followed(spec: str) -> str:
            anchored = _anchored(spec, root)
            return spec if anchored is None else _absolute(_resolved(anchored))

        def folded(spec: str) -> str:
            anchored = _anchored(spec, root)
            return _fold(spec if anchored is None else _absolute(anchored))

        resolved = rewritten(rules, followed)
        spelled = (rules,) if resolved == rules else (rules, resolved)
        return cls(
            spelled=spelled,
            folded=tuple(rewritten(each, folded) for each in spelled),
            written=written,
        )


def _covers(rule: PermissionRule, tool: str, aliases: Mapping[str, frozenset[str]]) -> bool:
    """Whether a rule's name covers ``tool``, as the SDK matches names."""
    named = PermissionRules(allow=(PermissionRule(rule.tool),), aliases=aliases)
    return named.match(tool) is not None


@dataclass(frozen=True)
class _Views:
    """One rule set, prepared for the questions the gate puts to it."""

    rules: PermissionRules
    #: The deny and ask rules alone, and the allow rules alone.
    limits: PermissionRules
    grants: PermissionRules
    #: For paths: every rule, then the deny and ask rules alone.
    paths: _Paths
    limit_paths: _Paths
    #: Allow rules that spell out one whole command line, by that line.
    exact: Mapping[str, PermissionRule]
    #: Whether any deny or ask rule is about the shell, and about reading.
    limits_bash: bool
    limits_read: bool

    @classmethod
    def of(cls, rules: PermissionRules, cwd: Path) -> _Views:
        root = rules.root or cwd
        limits = replace(rules, allow=())
        exact: dict[str, PermissionRule] = {}
        for rule in rules.allow:
            spec = rule.specifier
            if spec is not None and "*" not in spec and _covers(rule, "bash", rules.aliases):
                exact.setdefault(spec.strip(), rule)
        limiting = (*rules.deny, *rules.ask)
        return cls(
            rules=rules,
            limits=limits,
            grants=replace(rules, deny=(), ask=()),
            paths=_Paths.of(rules, root),
            limit_paths=_Paths.of(limits, root),
            exact=exact,
            limits_bash=any(_covers(rule, "bash", rules.aliases) for rule in limiting),
            limits_read=any(_covers(rule, "read", rules.aliases) for rule in limiting),
        )


def _strictest(matches: Iterable[Any]) -> Any:
    """The deny among ``matches``, else the ask, else nothing."""
    found = [m for m in matches if m is not None]
    for wanted in ("deny", "ask"):
        for match in found:
            if match.outcome == wanted:
                return match
    return None


@lru_cache(maxsize=512)
def _ignores_case(directory: str) -> bool:
    """Whether the volume ``directory`` is on treats ``A`` and ``a`` as one name."""
    if on_windows():
        # Case counts there only in a folder somebody set up for it, so a rule
        # is read the strict way: ``Secrets`` and ``secrets`` are one folder.
        return True
    swapped = directory.swapcase()
    if swapped == directory:
        return sys.platform in ("darwin", "win32")
    try:
        return os.path.samefile(directory, swapped)
    except OSError:
        return False
