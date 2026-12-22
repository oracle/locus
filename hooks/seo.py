# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""mkdocs hook: the page facts search engines read.

Three facts, each derived from something the site already has:

* **A description for every page.** A page without ``description:`` in its
  front matter used to fall back to ``site_description``, so most pages shared
  one ``<meta name="description">`` and search engines wrote their own
  snippets. Such a page now takes its first prose paragraph, cut to a
  snippet's length. Front matter still wins where it is set.
* **When a page last changed.** ``sitemap.xml`` gave every page the build
  date, which tells a crawler nothing. Each page now carries the date of the
  last commit that touched its source file (the docs workflow checks out the
  full history). A file with no commit yet keeps the build date.
* **A searchable title.** The sidebar label is short because the section
  around it gives it context; a search result has no section. So the tab
  title and link preview take the page's own ``title:`` where it has one, an
  example page drops its sidebar number and leads with the topic, and an API
  reference page says that it is one, which keeps "Tools" the guide and
  "Tools" the reference apart. A page of the Locus Code tab names the
  product, which keeps its "Hooks" and "Permissions" apart from the SDK's.
  ``search_title:`` in the front matter overrides all of it.
* **Structured data.** Every page gets a JSON-LD block (rendered by
  overrides/main.html): the home page describes the SDK as
  ``SoftwareSourceCode`` and the Locus Code landing page describes the
  program as a ``SoftwareApplication``; other pages are a ``TechArticle``.
  All but the home page carry a ``BreadcrumbList`` from the nav.
"""

from __future__ import annotations

import html
import json
import re
import subprocess
from pathlib import Path
from typing import Any


#: Search engines show about this many characters of a description.
MAX_DESCRIPTION = 155
#: A hand-written description may run this long before a result cuts it.
MAX_SNIPPET = 160
#: Shorter paragraphs are labels or captions, not a summary of the page.
MIN_PARAGRAPH = 60
#: A cut at a sentence end is kept when it is at least this long.
MIN_SENTENCES = 90

#: A top-level paragraph: classed paragraphs are admonition titles and the like.
_PARAGRAPH = re.compile(r"<p>(.*?)</p>", re.DOTALL)
#: Blocks whose paragraphs are asides, not the page's opening.
_ASIDES = re.compile(
    r"<(div|details|dl|table|figure|nav|aside)\b[^>]*>.*?</\1>",
    re.DOTALL,
)
_TAG = re.compile(r"<[^>]+>")
#: An example's nav title: "21 · Supervisor and critic loop", maybe with " — start here".
_EXAMPLE_TITLE = re.compile(r"^\d+ · (?P<topic>.+?)(?: — start here)?$")
_SPACE = re.compile(r"\s+")

#: The terminal coding agent has a site of its own (mkdocs.code.yml, where
#: ``extra.site`` is ``code``): every page of that build is one of its pages.
CODE_SITE = "code"
CODE_NAME = "Locus Code"

#: Which of the two sites this build is; set from the config.
_site = "sdk"

#: src_uri → ISO date of the last commit touching docs/<src_uri>.
_dates: dict[str, str] = {}


def describe(page_html: str) -> str:
    """Return a snippet-length description from the page's first prose paragraph."""
    body = _ASIDES.sub("", page_html)
    for match in _PARAGRAPH.finditer(body):
        text = _SPACE.sub(" ", html.unescape(_TAG.sub("", match.group(1)))).strip()
        if len(text) < MIN_PARAGRAPH:
            continue
        # The theme writes descriptions into a double-quoted attribute unescaped.
        text = text.replace('"', "'")
        # A paragraph that introduces a list ends in a colon; as a snippet it is a sentence.
        if text.endswith(":"):
            text = text[:-1] + "."
        if len(text) <= MAX_DESCRIPTION:
            return text
        # Prefer whole sentences when they fill most of the snippet.
        sentence_end = text.rfind(". ", 0, MAX_DESCRIPTION)
        if sentence_end + 1 >= MIN_SENTENCES:
            return text[: sentence_end + 1]
        cut = text[: MAX_DESCRIPTION - 1].rsplit(" ", 1)[0].rstrip(" ,;:—–-.")
        return cut + "…"
    return ""


def git_dates(repo: Path, docs_dir: str) -> dict[str, str]:
    """Map each file under ``docs_dir`` (relative to it) to its last commit date."""
    try:
        log = subprocess.run(  # noqa: S603 — fixed argv, no shell
            ["git", "log", "--format=@%cs", "--name-only", "--", docs_dir],  # noqa: S607
            cwd=repo,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return {}
    prefix = docs_dir.rstrip("/") + "/"
    dates: dict[str, str] = {}
    date = ""
    for line in log.splitlines():
        if line.startswith("@"):
            date = line[1:]
        elif line.startswith(prefix):
            # Newest commit first, so the first date seen for a file is its last change.
            dates.setdefault(line[len(prefix) :], date)
    return dates


def search_title(title: str) -> str:
    """The title for the browser tab and link previews, topic first.

    An example's number orders the sidebar but is not something anyone
    searches for, so the tab reads "Supervisor and critic loop · Python
    example" rather than "21 · Supervisor and critic loop".
    """
    match = _EXAMPLE_TITLE.match(title)
    return f"{match.group('topic')} · Python example" if match else title


def page_search_title(page: Any) -> str:
    """The search title of a page: front matter first, then what its place implies."""
    meta = page.meta or {}
    if meta.get("search_title"):
        return str(meta["search_title"])
    derived = search_title(page.title)
    if derived != page.title:
        return derived
    # The nav label wins over ``title:`` in the sidebar; out of the sidebar the
    # page's own, fuller title is the one that says what it is about.
    title = str(meta.get("title") or page.title)
    src_uri = page.file.src_uri
    if src_uri.startswith("api/") and src_uri != "api/index.md":
        return f"{title} · API reference"
    if _site == CODE_SITE and CODE_NAME not in title:
        return f"{title} · {CODE_NAME}"
    return title


def _json_ld(data: dict[str, Any]) -> str:
    # Escaped so the JSON cannot close the <script> element it sits in.
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def _url(site_url: str, page: Any) -> str:
    return page.canonical_url or f"{site_url}/{page.url}"


def _breadcrumbs(site_url: str, page: Any) -> list[dict[str, Any]]:
    """Home, each enclosing section that has its own page, then the page."""
    crumbs = [("Home", f"{site_url}/")]
    for section in reversed(page.ancestors):
        first = next(iter(section.children or []), None)
        if first is not None and getattr(first, "is_index", False) and first is not page:
            crumbs.append((section.title, _url(site_url, first)))
    crumbs.append((page.title, _url(site_url, page)))
    return [
        {"@type": "ListItem", "position": i, "name": name, "item": url}
        for i, (name, url) in enumerate(crumbs, start=1)
    ]


def structured_data(page: Any, config: Any) -> dict[str, Any]:
    site_url = (config.get("site_url") or "").rstrip("/")
    description = (page.meta or {}).get("description") or config.get("site_description", "")
    if page.is_homepage and _site == CODE_SITE:
        return {"@context": "https://schema.org", "@graph": [_application(page, config)]}
    if page.is_homepage:
        data: dict[str, Any] = {
            "@context": "https://schema.org",
            "@type": "SoftwareSourceCode",
            "name": "Oracle Generative AI – Multi-Agent Locus SDK",
            "alternateName": ["locus-sdk", "Locus"],
            "description": description,
            "url": f"{site_url}/",
            "codeRepository": config.get("repo_url"),
            "programmingLanguage": "Python",
            "runtimePlatform": "Python 3.11+",
            "license": "https://oss.oracle.com/licenses/upl/",
            "author": {"@type": "Organization", "name": "Oracle", "url": "https://www.oracle.com/"},
        }
        version = (config.get("extra") or {}).get("sdk_version")
        if version:
            data["version"] = version
        return data
    crumbs = {"@type": "BreadcrumbList", "itemListElement": _breadcrumbs(site_url, page)}
    article: dict[str, Any] = {
        "@type": "TechArticle",
        "headline": page_search_title(page),
        "description": description,
        "url": _url(site_url, page),
        "isPartOf": {"@type": "WebSite", "name": config.get("site_name"), "url": f"{site_url}/"},
        "publisher": {"@type": "Organization", "name": "Oracle"},
    }
    modified = _dates.get(page.file.src_uri)
    if modified:
        article["dateModified"] = modified
    return {"@context": "https://schema.org", "@graph": [article, crumbs]}


def _application(page: Any, config: Any) -> dict[str, Any]:
    """Locus Code as a program a person installs: what it is, where it runs, what it costs."""
    site_url = (config.get("site_url") or "").rstrip("/")
    repo_url = (config.get("repo_url") or "").rstrip("/")
    data: dict[str, Any] = {
        "@type": "SoftwareApplication",
        "name": CODE_NAME,
        "description": (page.meta or {}).get("description") or config.get("site_description", ""),
        "url": _url(site_url, page),
        "applicationCategory": "DeveloperApplication",
        "operatingSystem": "macOS, Linux",
        "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
        "license": "https://oss.oracle.com/licenses/upl/",
        "author": {"@type": "Organization", "name": "Oracle", "url": "https://www.oracle.com/"},
        "isPartOf": {"@type": "WebSite", "name": config.get("site_name"), "url": f"{site_url}/"},
    }
    if repo_url:
        data["sameAs"] = f"{repo_url}/tree/main/locus-code"
    modified = _dates.get(page.file.src_uri)
    if modified:
        data["dateModified"] = modified
    return data


def on_config(config: Any) -> Any:
    global _site  # noqa: PLW0603 - one build per process, and the page hooks get no config
    _site = str((config.get("extra") or {}).get("site") or "sdk")
    config_dir = Path(config["config_file_path"]).resolve().parent
    docs_dir = Path(config["docs_dir"]).resolve()
    _dates.clear()
    try:
        _dates.update(git_dates(config_dir, str(docs_dir.relative_to(config_dir))))
    except ValueError:
        pass
    return config


def on_page_markdown(markdown: str, *, page: Any, **_: Any) -> str:
    date = _dates.get(page.file.src_uri)
    if date:
        page.update_date = date
    return markdown


def on_page_content(html_out: str, *, page: Any, **_: Any) -> str:
    if page.meta is not None and not page.meta.get("description"):
        derived = describe(html_out)
        if derived:
            page.meta["description"] = derived
    return html_out


def on_page_context(context: Any, *, page: Any, config: Any, **_: Any) -> Any:
    if page.title:
        page.meta["search_title"] = page_search_title(page)
    page.meta["jsonld"] = _json_ld(structured_data(page, config))
    return context
