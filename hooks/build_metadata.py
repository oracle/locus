# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""Build documentation facts from the SDK used for this exact build.

The deploy workflow installs a tagged SDK checkout before MkDocs runs. Reading
the imported SDK and provider registry here means an older docs build
cannot accidentally display a newer PyPI release, and provider tables cannot
drift from the routes the SDK actually registers.
"""

from __future__ import annotations

import ast
import logging
import os
import re
import subprocess
import textwrap
from functools import lru_cache
from importlib import import_module
from pathlib import Path
from typing import Any


#: Under ``mkdocs``, so that a warning here stops a ``--strict`` build.
_log = logging.getLogger("mkdocs.hooks.build_metadata")

SDK_VERSION_TOKEN = "{{ locus_sdk_version }}"  # noqa: S105 — template placeholder, not a secret
PROVIDER_TABLE_TOKEN = "{{ locus_provider_table }}"  # noqa: S105 — template placeholder, not a secret
EXAMPLE_MODEL_TOKEN = "{{ locus_example_model }}"  # noqa: S105 — template placeholder, not a secret
EVENT_COUNT_TOKEN = "{{ locus_event_count }}"  # noqa: S105 — template placeholder, not a secret
EVENT_PREFIXES_TOKEN = "{{ locus_event_prefixes }}"  # noqa: S105 — template placeholder, not a secret
MODEL_TABS_TOKEN = "{{ locus_model_tabs }}"  # noqa: S105 — template placeholder, not a secret
MODEL_TOKEN = "{{ locus_model }}"  # noqa: S105 — template placeholder, not a secret
CLI_REFERENCE_TOKEN = "{{ locus_cli_reference }}"  # noqa: S105 — template placeholder, not a secret
CODEX_SCENARIOS_TOKEN = "{{ locus_codex_scenarios }}"  # noqa: S105 — template placeholder, not a secret
CODEX_REFERENCES_TOKEN = "{{ locus_codex_references }}"  # noqa: S105 — template placeholder, not a secret

_SDK_REPO = "https://github.com/oracle/locus/"
#: A link into the SDK repo on its moving ``main`` branch.
_SDK_MAIN_LINK = re.compile(r"https://github\.com/oracle/locus/(blob|tree)/main/([^)\s\"'#>]+)")
#: Only a plain release has a tag to pin to; a dev or local build does not.
_RELEASE = re.compile(r"^\d+\.\d+\.\d+$")
#: Locus Code is released on tags of its own (``locus-code-v<version>``), so an
#: SDK tag is not its release: links into its folder stay on main.
_OWN_RELEASES = ("locus-code",)

#: ``{{ locus_diagram agent-loop }}`` inlines docs/diagrams/agent-loop.svg.
_DIAGRAM_TOKEN = re.compile(r"\{\{\s*locus_diagram\s+([a-z0-9][a-z0-9-]*)\s*\}\}")
#: ``{{ locus_glyph pipelines }}`` inlines docs/diagrams/cards/pipelines.svg, a
#: card illustration drawn in the diagram vocabulary.
_GLYPH_TOKEN = re.compile(r"\{\{\s*locus_glyph\s+([a-z0-9][a-z0-9-]*)\s*\}\}")
_XML_PROLOG = re.compile(r"<\?xml[^>]*\?>\s*")
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_ID_ATTR = re.compile(r'\bid="([^"]+)"')
#: ``{{ locus_source examples/x.py::build_graph }}`` quotes one function or class
#: from an example file, found by name, so the excerpt follows the code when
#: lines move. A dotted name (``Class.method``) reaches into a class.
_SOURCE_TOKEN = re.compile(
    r"^\{\{\s*locus_source\s+(?P<path>[^\s:]+)::(?P<symbol>[A-Za-z_][\w.]*)\s*\}\}[ \t]*$",
    re.MULTILINE,
)
#: ``{{ locus_model_tabs }}`` directly above a fenced block that contains
#: ``{{ locus_model }}`` renders the block once per provider as a tab set.
_MODEL_TABS = re.compile(
    r"^\{\{\s*locus_model_tabs\s*\}\}[ \t]*\n\n?(```[A-Za-z0-9_-]*\n.*?\n```)[ \t]*$",
    re.MULTILINE | re.DOTALL,
)


def _sdk_version() -> str:
    try:
        sdk = import_module("locus")
    except ModuleNotFoundError as exc:  # pragma: no cover - build misconfiguration
        raise RuntimeError(
            "Install the Locus SDK used for this documentation build before running MkDocs"
        ) from exc
    return str(sdk.__version__)


def _project_version(pyproject: Path) -> str | None:
    """The version a ``pyproject.toml`` names, when the file is there and names one."""
    if not pyproject.is_file():
        return None
    match = re.search(
        r'^version\s*=\s*"([^"]+)"', pyproject.read_text(encoding="utf-8"), re.MULTILINE
    )
    return match.group(1) if match else None


def _code_version() -> str:
    """The version of Locus Code in this checkout, for the header of its site."""
    pyproject = Path(__file__).resolve().parents[1] / "locus-code" / "pyproject.toml"
    version = _project_version(pyproject)
    if version is None:  # pragma: no cover - build misconfiguration
        raise RuntimeError(f"No version in {pyproject}")
    return version


def _provider_table() -> str:
    providers = import_module("locus.models.providers")
    return str(providers.provider_table())


def _events() -> list[str]:
    """Every canonical event name the SDK declares, from its ``EV_*`` constants."""
    emit = import_module("locus.observability.emit")
    return sorted(
        value
        for name, value in vars(emit).items()
        if name.startswith("EV_") and isinstance(value, str)
    )


def _event_count(events: list[str]) -> str:
    """Rounded down to the ten, so "60+" stays true as events are added."""
    return f"{len(events) // 10 * 10}+"


def _event_prefixes(events: list[str]) -> str:
    return ", ".join(f"`{prefix}.*`" for prefix in sorted({e.split(".")[0] for e in events}))


def _sdk_checkout(config: Any) -> Path | None:
    """The SDK repository this build installed, when one is on disk.

    The docs live in the SDK repository, so the checkout is the repository
    root (``mkdocs.yml``'s directory). ``LOCUS_SDK_DIR`` still overrides it,
    and a ``.sdk`` sub-checkout is honoured for builds against a pinned tag.
    """
    candidates = []
    if os.environ.get("LOCUS_SDK_DIR"):
        candidates.append(Path(os.environ["LOCUS_SDK_DIR"]))
    if config.get("config_file_path"):
        root = Path(config["config_file_path"]).parent
        candidates.append(root / ".sdk")
        if (root / "pyproject.toml").is_file():
            candidates.append(root)
    return next((c for c in candidates if c.is_dir()), None)


@lru_cache(maxsize=8)
def _paths_at_release(checkout: Path, version: str) -> frozenset[str] | None:
    """Every file and folder the repository holds at the release's tag.

    ``None`` when that cannot be told: the checkout is not a git repository, or
    it does not have the tag (a shallow clone, an unpacked archive).
    """
    try:
        listed = subprocess.run(  # noqa: S603 — fixed argv, no shell
            ["git", "-C", str(checkout), "ls-tree", "-r", "--name-only", "-z", f"v{version}"],  # noqa: S607
            capture_output=True,
            check=True,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    paths: set[str] = set()
    for name in listed.stdout.decode("utf-8", "replace").split("\0"):
        if not name:
            continue
        paths.add(name)
        paths.update(parent.as_posix() for parent in Path(name).parents)
    paths.discard(".")
    return frozenset(paths)


def pin_sdk_links(markdown: str, version: str, checkout: Path | None) -> str:
    """Point SDK source links at the release this site documents.

    A ``blob/main`` link shows whatever the SDK's main branch holds today, which
    drifts from the documented release, and its ``#L`` line anchors break the
    first time the file changes. A tag never moves. A path that does not exist
    at the release (added to main after it) is left on main rather than turned
    into a 404.

    The site is built from main, so the files on disk are main's, not the
    release's: the tag's own tree is asked, through git. Where git cannot say
    (no repository, no tag), the files on disk are the next best answer.
    """
    if not _RELEASE.match(version):
        return markdown
    at_release = _paths_at_release(checkout, version) if checkout is not None else None

    def pin(match: re.Match[str]) -> str:
        kind, path = match.group(1), match.group(2)
        plain = path.rstrip("/")
        if plain.split("/", 1)[0] in _OWN_RELEASES:
            return match.group(0)
        if at_release is not None:
            if plain not in at_release:
                return match.group(0)
        elif checkout is not None and not (checkout / path).exists():
            return match.group(0)
        return f"{_SDK_REPO}{kind}/v{version}/{path}"

    return _SDK_MAIN_LINK.sub(pin, markdown)


def render_diagram(name: str, docs_dir: Path) -> str:
    """Inline one diagram so it themes with the page.

    Diagrams live as SVG under docs/diagrams and style themselves with the
    ``.tl-dia`` classes in locus.css, which read the --tl-* tokens. Inlined,
    they follow the light/dark toggle; as an <img> they could not see it.
    Every id is prefixed with the diagram name so two diagrams on one page
    cannot collide on a marker or a <title>.
    """
    path = docs_dir / "diagrams" / f"{name}.svg"
    if not path.is_file():
        raise RuntimeError(f"{{{{ locus_diagram {name} }}}} names {path}, which does not exist")
    svg = _namespace_ids(_COMMENT.sub("", _XML_PROLOG.sub("", path.read_text())), name)
    # Blank lines would end the raw-HTML block early and hand the rest to Markdown.
    body = "\n".join(line for line in svg.strip().splitlines() if line.strip())
    return f'\n<figure class="tl-dia">\n{body}\n</figure>\n'


def _namespace_ids(svg: str, prefix: str) -> str:
    """Prefix every id in an inlined SVG, and every reference to it."""
    ids = set(_ID_ATTR.findall(svg))
    for old in sorted(ids, key=len, reverse=True):
        new = f"{prefix}--{old}"
        svg = re.sub(rf'\bid="{re.escape(old)}"', f'id="{new}"', svg)
        svg = svg.replace(f"url(#{old})", f"url(#{new})").replace(
            f'href="#{old}"', f'href="#{new}"'
        )
        svg = re.sub(
            r'(aria-(?:labelledby|describedby)="[^"]*)\b' + re.escape(old) + r"\b",
            lambda m: m.group(1) + new,
            svg,
        )
    return svg


def render_glyph(name: str, docs_dir: Path) -> str:
    """Inline one card illustration as a single line of markup.

    Card glyphs live under docs/diagrams/cards and use the diagram classes,
    scoped by ``.tl-glyph`` in locus.css, so they theme with the page like the
    diagrams do. They are decorative: the card title beside them carries the
    meaning, so the span is hidden from assistive technology. The markup is
    one line because the span sits inside a list item's paragraph, where a
    line break would start a new block.
    """
    path = docs_dir / "diagrams" / "cards" / f"{name}.svg"
    if not path.is_file():
        raise RuntimeError(f"{{{{ locus_glyph {name} }}}} names {path}, which does not exist")
    svg = _namespace_ids(_COMMENT.sub("", _XML_PROLOG.sub("", path.read_text())), f"card-{name}")
    one_line = " ".join(part.strip() for part in svg.strip().splitlines() if part.strip())
    return f'<span class="tl-glyph" aria-hidden="true">{one_line}</span>'


def _find_symbol(tree: ast.Module, dotted: str) -> ast.AST | None:
    node: ast.AST = tree
    for name in dotted.split("."):
        body = getattr(node, "body", None)
        if body is None:
            return None
        for child in body:
            if (
                isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                and child.name == name
            ):
                node = child
                break
        else:
            return None
    return node


def render_source(path: str, symbol: str, roots: list[Path]) -> str:
    """One function or class from a source file, as a fenced Python block.

    The symbol is looked up by name in the parsed module, so a page keeps
    quoting the right code when the file is edited above it; a symbol that no
    longer exists fails the strict build instead of silently quoting the
    wrong lines. Decorators are included, common indentation is removed.
    """
    file = next((r / path for r in roots if (r / path).is_file()), None)
    if file is None:
        raise RuntimeError(
            f"{{{{ locus_source {path}::{symbol} }}}} names {path}, which does not exist"
        )
    text = file.read_text()
    node = _find_symbol(ast.parse(text), symbol)
    if node is None or not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        raise RuntimeError(
            f"{{{{ locus_source {path}::{symbol} }}}}: no function or class named {symbol} in {path}"
        )
    first = min([node.lineno, *[d.lineno for d in node.decorator_list]])
    lines = text.splitlines()[first - 1 : node.end_lineno]
    body = textwrap.dedent("\n".join(lines)).rstrip()
    return f"```python\n{body}\n```"


def render_model_tabs(block: str, tabs: list[dict[str, str]]) -> str:
    """One code block, shown once per provider as a linked tab set.

    The page author writes the example a single time with ``{{ locus_model }}``
    where the model string goes; ``extra.model_tabs`` in mkdocs.yml says which
    providers to show and the one example id each. Material's
    ``content.tabs.link`` keeps the chosen provider in sync across the site, so
    a reader who picks OCI once reads every page with OCI model ids.
    """
    if MODEL_TOKEN not in block:
        raise RuntimeError(
            "A {{ locus_model_tabs }} block must contain {{ locus_model }} where the model string goes"
        )
    parts = []
    for tab in tabs:
        body = block.replace(MODEL_TOKEN, tab["model"])
        indented = "\n".join(f"    {line}" if line else "" for line in body.splitlines())
        parts.append(f'=== "{tab["label"]}"\n\n{indented}\n')
    return "\n".join(parts)


def on_config(config: Any) -> Any:
    extra = dict(config.get("extra", {}))
    extra["sdk_version"] = _sdk_version()
    extra["code_version"] = _code_version()
    checkout = _sdk_checkout(config)
    extra["sdk_checkout"] = str(checkout) if checkout else None
    # The header, the install lines and the release links name the installed
    # SDK. An environment that still holds an older install would publish that
    # number without a word, so say it: a warning stops a strict build.
    named = _project_version(checkout / "pyproject.toml") if checkout else None
    if named is not None and named != extra["sdk_version"]:
        _log.warning(
            "The installed Locus SDK is %s, and the checkout at %s is %s. "
            "The pages would name %s. Install the checkout before building.",
            extra["sdk_version"],
            checkout,
            named,
            extra["sdk_version"],
        )
    config["extra"] = extra
    return config


def _cli_reference() -> str:
    """The ``locus`` command's subcommands and actions, as a table, from the parser itself.

    Read from :func:`locus.cli.build_parser` at build time, so the page
    follows the command: a subcommand or action added to the parser appears
    here on the next build, with the help line the parser prints.
    """
    import argparse  # noqa: PLC0415

    cli = import_module("locus.cli")
    parser = cli.build_parser()

    # argparse exposes subparsers and their help only through private attributes.
    def subparsers(p: argparse.ArgumentParser) -> argparse._SubParsersAction | None:  # noqa: SLF001
        actions = p._actions  # noqa: SLF001
        return next((a for a in actions if isinstance(a, argparse._SubParsersAction)), None)  # noqa: SLF001

    def help_of(action: argparse._SubParsersAction, name: str) -> str:  # noqa: SLF001
        text = next((c.help for c in action._choices_actions if c.dest == name), "") or ""  # noqa: SLF001
        return " ".join(text.split())

    commands = subparsers(parser)
    if commands is None:
        raise RuntimeError("locus.cli.build_parser() has no subcommands")
    rows = ["| Command | What it does | Actions |", "|---|---|---|"]
    for name, sub in commands.choices.items():
        nested = subparsers(sub)
        actions = (
            "; ".join(f"`{a}`: {help_of(nested, a)}" for a in nested.choices)
            if nested is not None
            else "—"
        )
        rows.append(f"| `locus {name}` | {help_of(commands, name)} | {actions} |")
    return "\n".join(rows)


def first_table(path: Path, *, after: str = "") -> str:
    """The first Markdown table in ``path`` at or below the line ``after``.

    The Codex page shows two tables that already exist in the repository: the
    scenario series in ``codex/scenarios/README.md`` and the reference files in
    the skill's ``SKILL.md``. Quoting them at build time keeps the page and the
    files a builder reads in step; a missing file, heading or table fails the
    build instead of publishing an empty section.
    """
    if not path.is_file():
        raise RuntimeError(f"{path} does not exist, so its table cannot be quoted")
    lines = path.read_text(encoding="utf-8").splitlines()
    start = 0
    if after:
        if after not in lines:
            raise RuntimeError(f"{path} has no line {after!r} to quote a table from")
        start = lines.index(after) + 1
    table: list[str] = []
    for line in lines[start:]:
        if line.startswith("|"):
            table.append(line)
        elif table:
            break
    if len(table) < 3:
        raise RuntimeError(f"{path} has no table below {after or 'its first line'!r}")
    return "\n".join(table)


def on_page_markdown(markdown: str, *, config: Any, **_: Any) -> str:
    """Expand build facts only where their explicit tokens appear."""
    extra = config["extra"]
    sdk_version = extra["sdk_version"]
    rendered = markdown
    if "locus_source" in rendered:
        root = Path(config["config_file_path"]).parent
        roots = [root]
        rendered = _SOURCE_TOKEN.sub(
            lambda m: render_source(m.group("path"), m.group("symbol"), roots), rendered
        )
    if "locus_model_tabs" in rendered:
        tabs = extra.get("model_tabs")
        if not tabs:
            raise RuntimeError(
                "A page uses {{ locus_model_tabs }} but mkdocs.yml sets no extra.model_tabs"
            )
        rendered = _MODEL_TABS.sub(lambda m: render_model_tabs(m.group(1), tabs), rendered)
    rendered = rendered.replace(SDK_VERSION_TOKEN, sdk_version)
    if PROVIDER_TABLE_TOKEN in rendered:
        rendered = rendered.replace(PROVIDER_TABLE_TOKEN, _provider_table())
    if CLI_REFERENCE_TOKEN in rendered:
        rendered = rendered.replace(CLI_REFERENCE_TOKEN, _cli_reference())
    if CODEX_SCENARIOS_TOKEN in rendered or CODEX_REFERENCES_TOKEN in rendered:
        root = Path(config["config_file_path"]).parent
        if CODEX_SCENARIOS_TOKEN in rendered:
            scenarios = first_table(root / "codex" / "scenarios" / "README.md")
            rendered = rendered.replace(CODEX_SCENARIOS_TOKEN, scenarios)
        if CODEX_REFERENCES_TOKEN in rendered:
            references = first_table(
                root / ".agents" / "skills" / "locus" / "SKILL.md", after="## Reference"
            )
            rendered = rendered.replace(CODEX_REFERENCES_TOKEN, references)
    if EXAMPLE_MODEL_TOKEN in rendered:
        if not extra.get("example_model"):
            raise RuntimeError(
                "A page uses {{ locus_example_model }} but mkdocs.yml sets no extra.example_model"
            )
        rendered = rendered.replace(EXAMPLE_MODEL_TOKEN, extra["example_model"])
    if EVENT_COUNT_TOKEN in rendered or EVENT_PREFIXES_TOKEN in rendered:
        events = _events()
        rendered = rendered.replace(EVENT_COUNT_TOKEN, _event_count(events))
        rendered = rendered.replace(EVENT_PREFIXES_TOKEN, _event_prefixes(events))
    if "locus_diagram" in rendered:
        docs_dir = Path(config["docs_dir"])
        rendered = _DIAGRAM_TOKEN.sub(lambda m: render_diagram(m.group(1), docs_dir), rendered)
    if "locus_glyph" in rendered:
        docs_dir = Path(config["docs_dir"])
        rendered = _GLYPH_TOKEN.sub(lambda m: render_glyph(m.group(1), docs_dir), rendered)
    checkout = extra.get("sdk_checkout")
    return pin_sdk_links(rendered, sdk_version, Path(checkout) if checkout else None)
