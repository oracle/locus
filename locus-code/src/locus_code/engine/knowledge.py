# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What the agent knows about Locus itself, and where it looks it up.

Nothing here is trained in. The agent reads three things, all read-only:

- the guide the installed ``locus-sdk`` ships: a skill with reference files,
  so it matches the version the agent runs on and works with no network;
- the installed SDK's own source, the final word on a signature;
- the documentation site: its search index, fetched once and kept on disk,
  and the Markdown twin of each page.

A query never leaves the machine: the index is downloaded whole and searched
here.
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import json
import logging
import math
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from locus_code import __version__
from locus_code.engine.settings import home

if TYPE_CHECKING:
    from collections.abc import Iterable

log = logging.getLogger("locus_code.knowledge")

#: The documentation site. A settings file may name a mirror.
DOCS_URL = "https://locusagents.ai/"
INDEX_PATH = "search/search_index.json"
#: Sites published in a folder of the documentation site, each with a search
#: index of its own: Locus Code's own pages.
PARTS = ("code/",)
#: How long a downloaded index or page is used before it is fetched again.
FRESH_SECONDS = 24 * 3600
INDEX_MAX_BYTES = 48 * 1024 * 1024
PAGE_MAX_BYTES = 4 * 1024 * 1024
FETCH_SECONDS = 20.0

HITS = 6
MAX_HITS = 12
EXCERPT_CHARS = 280
PAGE_LINES = 600
PAGE_CHARS = 40_000

#: A message, a query or a file that concerns the SDK.
_ABOUT_LOCUS = re.compile(r"(?<![\w/.-])locus(?:[-_ ]?sdk|agents)?(?![\w-])", re.IGNORECASE)
#: Files that say a project depends on the SDK, cheapest first.
_DEPENDENCY_FILES = (
    "pyproject.toml",
    "requirements.txt",
    "requirements-dev.txt",
    "setup.cfg",
    "setup.py",
    "uv.lock",
)
_DEPENDS = re.compile(r"locus[-_]sdk", re.IGNORECASE)

_STOP = frozenset(
    {
        "a", "about", "after", "all", "an", "and", "any", "are", "as", "at", "be", "before",
        "but", "by", "can", "do", "does", "for", "from", "get", "has", "have", "how", "i", "if",
        "in", "into", "is", "it", "its", "make", "me", "my", "need", "not", "of", "on", "or",
        "so", "some", "that", "the", "then", "there", "this", "to", "use", "using", "want",
        "was", "we", "what", "when", "where", "which", "will", "with", "would", "you", "your",
    }
)  # fmt: skip
#: A word, or a version number kept whole: ``6.10.0``.
_WORD = re.compile(r"[0-9]+(?:\.[0-9]+)+|[a-z0-9_]+")
_DOTTED = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+")
#: Words that ask what a release changed.
_HISTORY = frozenset({"changed", "change", "changelog", "release", "released", "new", "version"})
_TAG = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"\s+")

#: How much a section counts by the part of the site it is in.
_WEIGHT = (
    ("legal/", 0.2),
    ("notebooks/", 0.6),
    ("api/", 0.9),
)


def offline() -> bool:
    """Whether the person asked for no network: ``LOCUS_CODE_OFFLINE=1``."""
    return os.environ.get("LOCUS_CODE_OFFLINE", "").strip().lower() in ("1", "true", "yes")


def about_locus(text: str) -> bool:
    """Whether ``text`` names Locus, the SDK or its documentation site."""
    return bool(_ABOUT_LOCUS.search(text or ""))


def project_uses_locus(cwd: Path) -> bool:
    """Whether the project in ``cwd`` depends on the SDK, or is the SDK."""
    if (cwd / "src" / "locus" / "__init__.py").is_file():
        return True
    for name in _DEPENDENCY_FILES:
        try:
            with (cwd / name).open(encoding="utf-8", errors="replace") as handle:
                if _DEPENDS.search(handle.read(2_000_000)):
                    return True
        except OSError:
            continue
    return False


def sdk_version() -> str:
    try:
        from importlib.metadata import version

        return version("locus-sdk")
    except Exception:
        return "unknown"


def source_root() -> Path | None:
    """The installed SDK's package directory, or ``None`` when it cannot be found."""
    try:
        import locus

        found = Path(locus.__file__).resolve().parent
    except Exception:
        return None
    return found if found.is_dir() else None


# ------------------------------------------------------------------- text --


def plain(markup: str) -> str:
    """One line of text from a fragment of the site's HTML."""
    return _SPACE.sub(" ", html.unescape(_TAG.sub(" ", markup))).strip()


_BLOCKS = (
    (re.compile(r"<pre[^>]*>\s*<code[^>]*>(.*?)</code>\s*</pre>", re.DOTALL), "\n```\n\\1\n```\n"),
    (re.compile(r"<code[^>]*>(.*?)</code>", re.DOTALL), "`\\1`"),
    (re.compile(r"<li[^>]*>"), "\n- "),
    (re.compile(r"<h[1-6][^>]*>"), "\n\n## "),
    (re.compile(r"</(?:p|div|h[1-6]|tr|table|ul|ol)>|<br\s*/?>"), "\n"),
    (re.compile(r"</t[dh]>"), " | "),
)


def readable(markup: str) -> str:
    """A fragment of the site's HTML as text a model reads: code kept as code."""
    text = markup
    for pattern, replacement in _BLOCKS:
        text = pattern.sub(replacement, text)
    text = html.unescape(_TAG.sub("", text))
    lines = [line.rstrip() for line in text.splitlines()]
    out: list[str] = []
    for line in lines:
        if line or (out and out[-1]):
            out.append(line)
    return "\n".join(out).strip()


def _stem(word: str) -> str:
    """A word without its plural ending, so ``tools`` finds ``tool``."""
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def terms(query: str) -> list[str]:
    """The words of a query that are worth matching, in order, once each."""
    found = [
        _stem(word)
        for word in _WORD.findall(query.lower())
        if (len(word) > 1 or word.isdigit()) and word not in _STOP
    ]
    return list(dict.fromkeys(found))


def window(
    lines: list[str], offset: Any, label: str, *, most: int = PAGE_LINES, chars: int = PAGE_CHARS
) -> str:
    """Up to ``most`` lines from ``offset``, ending with where the rest starts."""
    start = offset if isinstance(offset, int) and offset > 0 else 0
    part: list[str] = []
    size = 0
    for line in lines[start : start + most]:
        size += len(line) + 1
        if part and size > chars:
            break
        part.append(line)
    if not part:
        return f"[{label} has {len(lines)} lines; nothing at line {start}]"
    stop = start + len(part)
    if stop < len(lines):
        part.append(f"\n[lines {start}-{stop - 1} of {len(lines)}; continue with offset={stop}]")
    return "\n".join(part)


# ---------------------------------------------------------------- sections --


@dataclass(frozen=True)
class Section:
    """One searchable piece of documentation."""

    where: str
    title: str
    text: str
    #: Lower-cased title and text, kept so a search does not redo it.
    low_title: str
    low_text: str
    #: The title's words, and the last name in the address (``run_sync`` of
    #: ``api/agent/#locus.agent.agent.Agent.run_sync``).
    names: frozenset[str]


def _section(where: str, title: str, text: str) -> Section:
    low = title.lower()
    names = {_stem(word) for word in _WORD.findall(low)}
    tail = where.rpartition("#")[2].rpartition(".")[2].lower()
    if tail:
        names.add(_stem(tail))
    return Section(where, title, text, low, text.lower(), frozenset(names))


#: How a word's count in a section turns into a score: it levels off, and a
#: long section needs more of the word than a short one (the usual BM25 terms).
_LEVEL, _LENGTH = 1.4, 0.6
_NAMED, _IN_TITLE = 6.0, 1.5


def rank(sections: list[Section], query: str, limit: int) -> list[tuple[Section, str]]:
    """The sections that answer ``query`` best, each with an excerpt.

    Rare words count for more than common ones, and a section named after a
    word for more than one that mentions it. A section that holds only the
    common words of a question loses to one that holds the rare ones.
    """
    wanted = terms(query)
    if not wanted or not sections:
        return []
    weights: dict[str, float] = {}
    for word in wanted:
        held = sum(1 for s in sections if word in s.low_text or word in s.low_title)
        if held:
            weights[word] = math.log(1 + (len(sections) - held + 0.5) / (held + 0.5))
    total = sum(weights.values())
    if not total:
        return []
    typical = sum(len(s.low_text) for s in sections) / len(sections) or 1.0
    history = any(word in _HISTORY or "." in word for word in _WORD.findall(query.lower()))
    phrase = " ".join(wanted) if len(wanted) > 1 else ""
    # A dotted name in the question (``Agent.run_sync``) is an address.
    dotted = [name.lower() for name in _DOTTED.findall(query)]
    scored: list[tuple[float, int, Section]] = []
    for position, section in enumerate(sections):
        score = 0.0
        covered = 0.0
        size = 1 - _LENGTH + _LENGTH * len(section.low_text) / typical
        for word, weight in weights.items():
            count = section.low_text.count(word)
            named = word in section.names
            in_title = named or word in section.low_title
            if not count and not in_title:
                continue
            covered += weight
            mentions = count * (_LEVEL + 1) / (count + _LEVEL * size) if count else 0.0
            score += weight * (
                mentions + (_NAMED if named else 0.0) + (_IN_TITLE if in_title else 0.0)
            )
        if not covered:
            continue
        score *= (covered / total) ** 2
        if phrase and (phrase in section.low_text or phrase in section.low_title):
            score *= 1.5
        if dotted and section.where.lower().endswith(tuple(dotted)):
            score *= 3.0
        score *= _place_weight(section.where, history)
        scored.append((score, position, section))
    scored.sort(key=lambda item: (-item[0], item[1]))
    rarest = max(weights, key=lambda word: weights[word])
    return [(section, _excerpt(section, rarest, wanted)) for _, _, section in scored[:limit]]


def _place_weight(where: str, history: bool) -> float:
    """How much a section counts by the part of the site it is in.

    A guide explains, a reference states, a notebook shows one case, a release
    note is history: wanted when the question is about a release, not else.
    """
    if where.startswith("release-notes/"):
        return 2.0 if history else 0.4
    for prefix, factor in _WEIGHT:
        if where.startswith(prefix):
            return factor
    return 1.0


def _excerpt(section: Section, rarest: str, wanted: Iterable[str]) -> str:
    at = section.low_text.find(rarest)
    if at < 0:
        at = min((p for p in (section.low_text.find(w) for w in wanted) if p >= 0), default=0)
    start = max(0, at - EXCERPT_CHARS // 3)
    cut = section.text[start : start + EXCERPT_CHARS].strip()
    return ("…" if start else "") + cut + ("…" if start + EXCERPT_CHARS < len(section.text) else "")


def site_sections(raw: bytes, under: str = "") -> list[Section]:
    """The sections of a search index. Raises ``ValueError`` on anything else.

    ``under`` is the folder of the site the index describes: its locations are
    written from there, and a section is named from the top of the site.
    """
    data = json.loads(raw)
    entries = data.get("docs") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise ValueError("no list of sections")
    found: list[Section] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        where, title, text = entry.get("location"), entry.get("title"), entry.get("text")
        if not isinstance(where, str) or not isinstance(text, str):
            continue
        found.append(_section(under + where, plain(title if isinstance(title, str) else ""), text))
    if not found:
        raise ValueError("no sections")
    return found


def guide_sections(guide: Path) -> list[Section]:
    """The bundled guide, cut at its headings. ``where`` is ``file:line``."""
    found: list[Section] = []
    files = [guide / "SKILL.md", *sorted((guide / "references").glob("*.md"))]
    for path in files:
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        name = path.relative_to(guide).as_posix()
        title, start = name, 0
        body: list[str] = []
        fenced = False
        for number, line in enumerate(lines):
            if line.startswith("```"):
                fenced = not fenced
            if line.startswith("#") and not fenced:
                if any(part.strip() for part in body):
                    found.append(_section(f"{name}:{start}", title, "\n".join(body)))
                title, start, body = line.lstrip("# ").strip() or name, number, []
            else:
                body.append(line)
        if any(part.strip() for part in body):
            found.append(_section(f"{name}:{start}", title, "\n".join(body)))
    return found


# -------------------------------------------------------------------- docs --


class LocusDocs:
    """The Locus documentation: the site when it can be had, else the guide."""

    def __init__(
        self,
        *,
        base_url: str = DOCS_URL,
        online: bool = True,
        cache: Path | None = None,
        guide: Path | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/") + "/"
        self.online = online and self.base_url.startswith("https://")
        self.cache = cache or home() / "cache" / "docs"
        self.guide = guide
        self._site: list[Section] | None = None
        self._guide: list[Section] | None = None
        self._tried = 0.0
        self._lock = asyncio.Lock()

    # ----------------------------------------------------------- fetching --

    def _kept(self, name: str) -> Path:
        tag = hashlib.sha256(self.base_url.encode()).hexdigest()[:12]
        return self.cache / tag / name

    @staticmethod
    def _fresh(path: Path) -> bool:
        try:
            return time.time() - path.stat().st_mtime < FRESH_SECONDS
        except OSError:
            return False

    async def _fetch(self, url: str, most: int) -> bytes | None:
        """The body at ``url``, or ``None``: offline is a state, not an error."""
        if not self.online:
            return None
        try:
            import httpx

            headers = {"User-Agent": f"locus-code/{__version__}"}
            async with (
                httpx.AsyncClient(
                    timeout=FETCH_SECONDS, follow_redirects=True, headers=headers
                ) as client,
                client.stream("GET", url) as response,
            ):
                if response.status_code != 200 or response.url.scheme != "https":
                    return None
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > most:
                        return None
                return bytes(body)
        except Exception as exc:
            log.debug("documentation fetch failed for %s: %s", url, exc)
            return None

    async def _stored(self, name: str, url: str, most: int) -> bytes | None:
        """``url`` from disk while fresh, else fetched and kept; stale beats nothing."""
        path = self._kept(name)
        if self._fresh(path):
            try:
                return await asyncio.to_thread(path.read_bytes)
            except OSError:
                pass
        body = await self._fetch(url, most)
        if body is not None:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                scratch = path.with_suffix(path.suffix + ".part")
                await asyncio.to_thread(scratch.write_bytes, body)
                scratch.replace(path)
            except OSError as exc:
                log.debug("could not keep %s: %s", path, exc)
            return body
        try:
            return await asyncio.to_thread(path.read_bytes)
        except OSError:
            return None

    async def site(self) -> list[Section] | None:
        """The site's sections, or ``None`` when the site cannot be had."""
        async with self._lock:
            if self._site is not None:
                return self._site
            # One try a minute: a session without a network does not wait
            # the fetch out on every question.
            if time.monotonic() - self._tried < 60 and self._tried:
                return None
            self._tried = time.monotonic()
            raw = await self._stored(
                "search_index.json", self.base_url + INDEX_PATH, INDEX_MAX_BYTES
            )
            if raw is None:
                return None
            try:
                found = await asyncio.to_thread(site_sections, raw)
            except (ValueError, RecursionError) as exc:
                log.debug("the documentation index could not be read: %s", exc)
                return None
            for part in PARTS:
                found += await self._part(part)
            self._site = found
            return self._site

    async def _part(self, part: str) -> list[Section]:
        """The sections of a site published in the folder ``part``; none when it cannot be had.

        A mirror may carry the main site alone, so a part that is missing
        leaves the rest of the documentation as it is.
        """
        name = f"search_index-{part.strip('/').replace('/', '-')}.json"
        raw = await self._stored(name, self.base_url + part + INDEX_PATH, INDEX_MAX_BYTES)
        if raw is None:
            return []
        try:
            return await asyncio.to_thread(site_sections, raw, part)
        except (ValueError, RecursionError) as exc:
            log.debug("the documentation index of %s could not be read: %s", part, exc)
            return []

    def bundled(self) -> list[Section]:
        if self._guide is None:
            self._guide = guide_sections(self.guide) if self.guide is not None else []
        return self._guide

    # ------------------------------------------------------------ answers --

    def _address(self, where: str) -> str:
        return self.base_url + where

    def _location(self, page: str) -> str:
        """A hit's path, from a path or a full address on the site."""
        where = page.strip()
        if where.startswith(self.base_url):
            where = where[len(self.base_url) :]
        elif "://" in where:
            return ""
        where = where.lstrip("/")
        for ending in ("index.md", "index.html"):
            if where.endswith(ending):
                where = where[: -len(ending)]
        return where

    async def search(self, query: str, limit: int = HITS) -> str:
        """The best sections for ``query``, as text for the model."""
        count = limit if isinstance(limit, int) and 0 < limit <= MAX_HITS else HITS
        if not terms(query):
            return "Error: give the words to look for."
        site = await self.site()
        if site is not None:
            hits = await asyncio.to_thread(rank, site, query, count)
            if hits:
                head = (
                    f"Locus documentation ({self.base_url}): {len(hits)} sections for "
                    f"{query!r}. The site describes the latest release; the installed SDK is "
                    f"{sdk_version()}. Read a section or its whole page with "
                    'locus_docs(page="<path>").'
                )
                body = [
                    f"{n}. {s.title or s.where} — {s.where or '(home)'}\n   {plain(cut)}"
                    for n, (s, cut) in enumerate(hits, 1)
                ]
                return "\n".join([head, "", *body])
        local = await asyncio.to_thread(rank, self.bundled(), query, count)
        why = (
            "nothing on the documentation site matches"
            if site is not None
            else "the documentation site could not be reached"
        )
        if not local:
            return f"No section of the Locus documentation matches {query!r} ({why})."
        head = (
            f"Locus guide shipped with locus-sdk {sdk_version()} ({why}): {len(local)} "
            f'sections for {query!r}. Read one with skill_file(skill_name="locus", '
            'path="<file>", offset=<line>).'
        )
        body = []
        for n, (s, cut) in enumerate(local, 1):
            name, _, line = s.where.rpartition(":")
            body.append(f"{n}. {s.title} — {name}, line {line}\n   {_SPACE.sub(' ', cut)}")
        return "\n".join([head, "", *body])

    async def page(self, page: str, offset: Any = 0) -> str:
        """One section (a path with ``#anchor``) or one whole page of the site."""
        where = self._location(page)
        if not where and page.strip() not in ("", "/", self.base_url):
            return f"Error: {page!r} is not a page of {self.base_url}"
        site = await self.site()
        if site is None:
            return (
                "Error: the documentation site could not be reached. The guide shipped with "
                'the SDK is at hand: skills(skill_name="locus"), then skill_file.'
            )
        path, _, anchor = where.partition("#")
        if anchor:
            for section in site:
                if section.where == where:
                    text = f"# {section.title}\n{self._address(where)}\n\n{readable(section.text)}"
                    more = f'\n\n[the whole page: locus_docs(page="{path}")]'
                    return window(text.splitlines(), offset, where) + more
            return f"Error: no section {where!r}. Search for it: locus_docs(query=...)."
        name = "page-" + hashlib.sha256(path.encode()).hexdigest()[:16] + ".md"
        raw = await self._stored(name, self._address(path) + "index.md", PAGE_MAX_BYTES)
        if raw is not None:
            text = raw.decode("utf-8", errors="replace")
            if not text.lstrip().lower().startswith(("<!doctype", "<html")):
                return window(text.splitlines(), offset, path or "the home page")
        parts = [
            f"## {s.title}\n\n{readable(s.text)}" for s in site if s.where.partition("#")[0] == path
        ]
        if not parts:
            return f"Error: no page {path!r}. Search for it: locus_docs(query=...)."
        return window("\n\n".join(parts).splitlines(), offset, path or "the home page")
