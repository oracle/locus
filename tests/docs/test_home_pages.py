# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""The home page of each site: ``docs/index.md`` and ``docs/code/index.md``.

Both are written in Markdown inside one ``.lh`` block and drawn by
``docs/stylesheets/home.css``. A home page is laid out by hand, so what holds
it together is not checked by a build: a tab set with one tab more than the
stylesheet lays out, a class with a typing error, a model name Oracle Cloud
does not offer, a picture without a description. Those are checked here, with
the footer a home page gets.
"""

from __future__ import annotations

import ast
import html
import importlib.util
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import jinja2
import material
import pytest
from hooks import sister_site


ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
SDK_HOME = DOCS / "index.md"
CODE_HOME = DOCS / "code" / "index.md"
HOME_CSS = DOCS / "stylesheets" / "home.css"
HOME_JS = DOCS / "javascripts" / "home.js"
#: The program the hero of the SDK home page shows, whole and runnable.
WAR_ROOM = ROOT / "examples" / "war_room.py"
FOOTER = ROOT / "overrides" / "partials" / "footer.html"
HOMES = pytest.mark.parametrize("home", [SDK_HOME, CODE_HOME], ids=["sdk", "code"])

#: The model the Oracle Cloud examples of both sites run on.
ORACLE_CLOUD_MODEL = "oci:openai.gpt-oss-120b"
#: The models the recorded sessions in the pictures ran on. The description of
#: a picture names the model the picture shows.
PICTURED_MODELS = {ORACLE_CLOUD_MODEL, "oci:google.gemini-2.5-pro", "oci:xai.grok-4.7"}

_OCI_MODEL = re.compile(r"oci:[a-z]+\.[\w.-]*\w")
_ALT = re.compile(r'alt="([^"]*)"')

_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_FENCE = re.compile(r"^[ \t]*```.*?^[ \t]*```[ \t]*$", re.MULTILINE | re.DOTALL)


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _prose(path: Path) -> str:
    """A page without its code blocks."""
    return _FENCE.sub("", _text(path))


def _classes(path: Path) -> set[str]:
    """The home-page classes a page, a template or a script names."""
    text = _text(path)
    found: set[str] = set()
    for value in re.findall(r'class="([^"]*)"', text):
        found.update(value.split())
    for block in re.findall(r"\{((?:\s*\.[\w-]+)+\s*)\}", text):
        found.update(re.findall(r"\.([\w-]+)", block))
    if path.suffix == ".js":  # a script names a class as a string or a selector
        found.update(re.findall(r"""["']\.?(lh-[\w-]+)["']""", text))
    return {name for name in found if name == "lh" or name.startswith("lh-")}


def _styled() -> set[str]:
    css = _COMMENT.sub("", _text(HOME_CSS))
    return set(re.findall(r"\.(lh(?:-[\w-]+)?)(?![\w-])", css))


def _tabs(text: str, container: str) -> list[str]:
    """The tab labels inside the block that carries the class ``container``."""
    start = text.index(f'class="{container}')
    end = text.index("</section>", start)
    return re.findall(r'^=== "([^"]+)"$', text[start:end], re.MULTILINE)


# ---------------------------------------------------------------- the pages


@HOMES
def test_a_home_page_is_one_block_of_the_home_stylesheet(home: Path) -> None:
    text = _text(home)
    assert len(re.findall(r'<div class="lh(?: lh--code)?" markdown>', text)) == 1
    assert text.rstrip().endswith("</div>")
    # The classes of the pages these replaced: their rules are gone.
    assert not re.search(r"locus-(hero|ways|pill|links)|tl-band|action-demo", text)


def test_the_sdk_home_page_keeps_its_headline_and_its_four_anchors() -> None:
    text = _text(SDK_HOME)
    assert '# Multi-agent workflows built for <span class="accent">production.</span>' in text
    start = text.index('class="lh-anchors"')
    anchors = text[start : text.index("</section>", start)]
    assert re.findall(r"^## (.+)$", anchors, re.MULTILINE) == [
        "The agentic harness",
        "The coding harness, sandboxed",
        "Eight multi-agent shapes",
        "Oracle Cloud, native",
    ]


def test_the_gate_is_one_part_of_the_sdk_home_page_and_not_its_subject() -> None:
    """The gate has an anchor and a workload. It has no band, and the hero leaves it out."""
    text = _text(SDK_HOME)
    hero = text[text.index('class="lh-hero"') : text.index("</section>")]
    assert not re.search(r"admit|\bgated?\b", hero)
    headings = re.findall(r"^\s*#{2,3} (.+)$", text, re.MULTILINE)
    assert [h for h in headings if re.search(r"admit|\bgated?\b", h)] == []
    # The workload that shows the gate is there, and it is not the open one.
    workloads = _tabs(text, "lh-wrap lh-work")
    assert "Support bot" in workloads[1:]
    start = text.index('=== "Support bot"')
    assert "gate_tool(" in text[start : text.index('<div class="lh-work__more"', start)]


@HOMES
def test_a_line_of_code_on_a_home_page_fits_its_window(home: Path) -> None:
    """A window shows a line whole: its type is sized for lines of up to 75 characters.

    The command boxes are left out: a long command wraps, or scrolls in its box.
    """
    long: list[str] = []
    for block in re.finditer(
        r"^([ \t]*)```python[^\n]*\n(.*?)^[ \t]*```[ \t]*$", _text(home), re.MULTILINE | re.DOTALL
    ):
        indent = len(block.group(1))
        long.extend(
            line[indent:] for line in block.group(2).splitlines() if len(line[indent:]) > 75
        )
    assert long == []


def test_the_locus_code_home_page_keeps_its_headline() -> None:
    assert '# Describe the workflow. <span class="accent">It builds the agents.</span>' in _text(
        CODE_HOME
    )


@HOMES
def test_a_home_page_names_the_product_in_full_for_a_phone(home: Path) -> None:
    # The header of a phone has no room for the product's full name, so the
    # page carries it over the headline (shown at that width only).
    assert (
        '<p class="lh-legal">Oracle Generative AI Multi-Agent Reasoning Orchestrator SDK</p>'
        in _text(home)
    )


@HOMES
def test_a_home_page_names_no_oracle_cloud_model_but_the_one_examples_run_on(home: Path) -> None:
    text = _text(home)
    # In the words and the examples: the one model the examples run on.
    assert set(_OCI_MODEL.findall(_ALT.sub("", text))) <= {ORACLE_CLOUD_MODEL}
    # In the description of a picture: the model that picture shows.
    for described in _ALT.findall(text):
        assert set(_OCI_MODEL.findall(described)) <= PICTURED_MODELS
    # Names Oracle's public list of models does not carry.
    assert not re.search(r"gpt-5\.5|gpt-4\.1", text)


def test_the_sdk_home_page_shows_oracle_cloud_in_its_first_example() -> None:
    hero = _text(SDK_HOME)
    hero = hero[: hero.index('class="lh-after"')]
    assert f'model = "{ORACLE_CLOUD_MODEL}"' in hero


# ------------------------------------------------------------ classes, tabs


def test_every_class_a_home_page_uses_is_styled_and_every_styled_class_is_used() -> None:
    used = set().union(*(_classes(path) for path in (SDK_HOME, CODE_HOME, HOME_JS, FOOTER)))
    styled = _styled()
    assert sorted(used - styled) == [], "named on a page, absent from home.css"
    assert sorted(styled - used) == [], "in home.css, named by no page"


@pytest.mark.parametrize(
    ("home", "container"),
    [(SDK_HOME, "lh-explorer"), (SDK_HOME, "lh-wrap lh-work"), (CODE_HOME, "lh-get")],
    ids=["shapes", "workloads", "install"],
)
def test_a_tab_set_of_a_home_page_has_no_more_tabs_than_the_stylesheet_lays_out(
    home: Path, container: str
) -> None:
    # Each tab set is laid out by rules that name the tabs one by one
    # (input:nth-child(N):checked): a tab beyond them would open unstyled.
    tabs = _tabs(_text(home), container)
    css = _COMMENT.sub("", _text(HOME_CSS))
    block = container.rsplit(maxsplit=1)[-1]
    laid_out = {
        int(n) for n in re.findall(rf"\.{block}\b[^{{}}]*?input:nth-child\((\d+)\):checked", css)
    }
    assert tabs
    assert laid_out == set(range(1, len(tabs) + 1))


def test_every_shape_of_the_explorer_has_a_drawing_a_link_and_its_code() -> None:
    text = _text(SDK_HOME)
    start = text.index('class="lh-explorer"')
    explorer = text[start : text.index("</section>", start)]
    shapes = re.split(r'^=== "[^"]+"$', explorer, flags=re.MULTILINE)[1:]
    assert len(shapes) == 9
    markers: list[str] = []
    for shape in shapes:
        # A drawing with its boxes named, not a glyph: one line, then its class.
        drawing = re.search(
            r'^    (<svg viewBox="0 0 330 \d+" role="img" [^\n]+</svg>)\n    \{ \.lh-figure \}$',
            shape,
            re.MULTILINE,
        )
        assert drawing is not None
        assert drawing.group(1).count("<text") >= 4
        markers.extend(re.findall(r'<marker id="([^"]+)"', drawing.group(1)))
        assert re.search(r"\]\([^)]+\.md(#[^)]*)?\)\{ \.lh-go \}", shape)
        code = re.search(
            r'^    ```python title="\w+\.py"\n(.*?)^    ```$', shape, re.MULTILINE | re.DOTALL
        )
        assert code is not None
        # Beside its drawing a shape's code has less room than a window on its own.
        assert max(len(line[4:]) for line in code.group(1).splitlines()) <= 66
    # A hidden tab's drawing cannot lend its arrowhead to another: each has its own.
    assert len(markers) == len(set(markers)) == 9


def test_the_install_lines_of_the_locus_code_home_page_are_those_of_the_install_page() -> None:
    lines = set(
        re.findall(
            r"^    ((?:curl|irm|npm install|pipx install) .+)$", _text(CODE_HOME), re.MULTILINE
        )
    )
    assert len(lines) == 4
    install = _text(DOCS / "code" / "install.md")
    assert sorted(line for line in lines if line not in install) == []


# ------------------------------------------------------------------ motion


def test_the_moving_strip_stands_still_where_reduced_motion_is_asked_for() -> None:
    css = _COMMENT.sub("", _text(HOME_CSS))
    start = css.index("@media (prefers-reduced-motion: no-preference)")
    depth, end = 0, start
    for end in range(css.index("{", start), len(css)):
        depth += {"{": 1, "}": -1}.get(css[end], 0)
        if depth == 0:
            break
    outside = css[:start] + css[end:]
    assert "animation:" in css[start:end]
    assert not re.search(r"(?<![\w-])animation(-name)?:", outside)
    # What the run fades in, and the marked lines of the code, change at once there.
    assert not re.search(r"(lh-run|__span)[^{}]*\{[^{}]*transition:", outside)
    # The script does not start the run there: it stands at its end until Play is pressed.
    script = _text(HOME_JS)
    assert 'window.matchMedia("(prefers-reduced-motion: reduce)")' in script
    assert "let paused = reduced.matches;" in script


def test_the_run_under_the_hero_plays_once_and_is_then_offered_again() -> None:
    """One run, then it stands at the answer and the button reads Play again.

    A run that starts over by itself takes the answer away from a reader in the middle of it.
    """
    script = _text(HOME_JS)
    play = script[script.index("function play()") : script.index("function go()")]

    # After the last beat nothing is scheduled: the run is held, at its end.
    assert re.search(
        r"if \(at === 0\) \{[^}]*paused = true;\s+ended = true;\s+label\(\);\s+return;\s+\}\s+"
        r"timer = window\.setTimeout\(play, beats\[at\]\.wait\);",
        play,
    )
    assert 'const words = ended ? "Play again" : paused ? "Play" : "Pause";' in script
    # In a tab behind another it is held: it would play to its end unseen.
    assert "if (timer || paused || !inView || document.hidden) return;" in script
    assert 'document.addEventListener("visibilitychange", shown);' in script
    # No wait is kept for a start that the page no longer makes by itself.
    table = script[
        script.index("const WAIT = {") : script.index("};", script.index("const WAIT = {"))
    ]
    assert "end:" not in table


def _specificity(selector: str) -> tuple[int, int, int]:
    """The weight of a selector: ids, then classes, attributes and pseudo-classes, then elements."""
    selector = re.sub(r"::[\w-]+", " pseudo-element", selector)
    ids = len(re.findall(r"#[\w-]+", selector))
    classes = len(re.findall(r"\.[\w-]+|\[[^\]]+\]|:[\w-]+(?:\([^)]*\))?", selector))
    elements = len(re.findall(r"(?:^|[\s>+~])[a-zA-Z][\w-]*", selector))
    return ids, classes, elements


def test_the_pause_rule_outweighs_the_rules_that_start_the_movement() -> None:
    """``animation`` is a shorthand that sets the play state to running.

    A pause rule that weighs less than the rule that starts a movement changes
    nothing, and the Pause button then only changes its own label.
    """
    css = _COMMENT.sub("", _text(HOME_CSS))
    rules = re.findall(r"([^{}]+)\{([^{}]*)\}", css)
    starts = [
        one.strip()
        for selectors, body in rules
        if re.search(r"(?<![\w-])animation:", body)
        for one in selectors.split(",")
    ]
    pauses = [
        one.strip()
        for selectors, body in rules
        if "animation-play-state: paused" in body
        for one in selectors.split(",")
    ]
    assert starts
    assert pauses
    assert min(map(_specificity, pauses)) > max(map(_specificity, starts))


def test_the_strip_says_the_tool_counts_a_narrow_phone_leaves_out() -> None:
    """Three agents and their counts are wider than a phone: the counts go, the labels keep them."""
    css = _COMMENT.sub("", _text(HOME_CSS))
    narrow = re.search(r"@media screen and \(max-width: 30em\) \{(.*?)\n\}", css, re.DOTALL)
    assert narrow is not None
    assert ".lh-node small { display: none; }" in narrow.group(1)
    assert ".lh-node small { display: none; }" not in css.replace(narrow.group(0), "")
    labels = re.findall(r'<button class="lh-node" [^>]*aria-label="([^"]+)"', _text(SDK_HOME))
    assert len(labels) == 3
    assert sum("2 tools" in label for label in labels) == 2
    assert _text(SDK_HOME).count("<small>2 tools</small>") == 2


# ----------------------------------------------------------- the hero's run


def _hero_code() -> list[str]:
    """The lines of the code in the hero's window."""
    text = _text(SDK_HOME)
    block = re.search(
        r'^```python title="war_room\.py"\n(.*?)^```$', text, re.MULTILINE | re.DOTALL
    )
    assert block is not None
    assert block.start() < text.index('class="lh-after"')
    return block.group(1).splitlines()


def _statements(source: str) -> set[str]:
    """Every statement of a program, without its layout and its comments."""
    flags = ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT
    tree = compile(source, "<code>", "exec", flags=flags)
    return {ast.dump(node) for node in ast.walk(tree) if isinstance(node, ast.stmt)}


def _run_steps() -> list[SimpleNamespace]:
    """The agents of the hero's run: name, marked lines, and what the page shows of each."""
    text = _text(SDK_HOME)
    nodes = re.findall(
        r'<button class="lh-node" type="button" aria-controls="([\w-]+)" aria-label="[^"]+" '
        r'data-lines="([\d-]+)"><i></i>(\w+)',
        text,
    )
    steps = []
    for panel, lines, name in nodes:
        body = re.search(
            rf'<div class="lh-run__step" id="{panel}">\n(.*?)\n</div>', text, re.DOTALL
        )
        assert body is not None
        first, _, last = lines.partition("-")
        steps.append(
            SimpleNamespace(
                name=name,
                lines=(int(first), int(last or first)),
                who=re.findall(r'<p class="lh-run__who">(.*?)</p>', body.group(1)),
                calls=re.findall(
                    r'<p class="lh-run__call">(.*?)</p>\n<p class="lh-run__out">(.*?)</p>',
                    body.group(1),
                ),
                says=re.findall(r'<p class="lh-run__say">(.*?)</p>', body.group(1)),
            )
        )
    return steps


def test_the_code_in_the_hero_is_the_code_of_the_example() -> None:
    """The window shows the pipeline; ``examples/war_room.py`` is the whole program.

    Statement for statement the window's code is in the example, so the run
    under it is a run of what the window shows.
    """
    shown = _statements("\n".join(_hero_code()))
    assert len(shown) == 9
    assert sorted(shown - _statements(_text(WAR_ROOM))) == []


def test_the_run_under_the_hero_has_the_three_agents_of_its_code() -> None:
    code = _hero_code()
    steps = _run_steps()
    assert [step.name for step in steps] == ["diagnose", "mitigate", "brief"]
    for step in steps:
        assert step.who == [step.name]
        # The lines marked while an agent works are the lines that define it.
        first, last = step.lines
        assert code[first - 1].startswith(f"{step.name} = Agent(")
        assert code[last - 1].endswith(")")
        assert "\n".join(code[first - 1 : last]).count("Agent(") == 1
        ast.parse("\n".join(code[first - 1 : last]))
    run = re.search(r'data-start-lines="(\d+)" data-end-lines="(\d+)"', _text(SDK_HOME))
    assert run is not None
    assert "war_room.run(" in code[int(run.group(1)) - 1]
    assert code[int(run.group(2)) - 1] == "print(result.final_output)"


def test_a_tool_the_run_shows_is_one_its_agent_has_and_returns_what_the_page_says() -> None:
    """A reading on the page is what the example's tool returns for that call."""
    spec = importlib.util.spec_from_file_location("war_room_example", WAR_ROOM)
    assert spec is not None
    assert spec.loader is not None
    example = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(example)
    code = "\n".join(_hero_code())
    shown = 0
    for step in _run_steps():
        given = re.search(
            rf"^{step.name} = Agent\(model=model, tools=\[([\w, ]+)\]", code, re.MULTILINE
        )
        tools = given.group(1).split(", ") if given else []
        for call, reading in step.calls:
            parsed = ast.parse(html.unescape(call), mode="eval").body
            assert isinstance(parsed, ast.Call)
            assert isinstance(parsed.func, ast.Name)
            assert parsed.func.id in tools
            arguments = [ast.literal_eval(argument) for argument in parsed.args]
            returned = getattr(example, parsed.func.id).fn(*arguments)
            assert html.unescape(reading.replace("<br>", "\n")) == returned
            shown += 1
        # An agent either calls tools or, as the last one, writes the answer.
        assert bool(step.calls) != bool(step.says)
    assert shown == 3


def test_the_run_is_whole_without_scripts_and_linked_to_its_program() -> None:
    css = _COMMENT.sub("", _text(HOME_CSS))
    # With scripts, one agent's part at a time; without, all three, each under its name.
    assert ".lh-run__step { grid-area: 1 / 1; min-width: 0; visibility: hidden; }" in css
    assert ".no-js .lh-run__step { grid-area: auto; visibility: visible; }" in css
    assert ".no-js .md-typeset .lh .lh-run__who { display: block;" in css
    note = re.search(r'<p class="lh-run__note">(.*?)</p>', _text(SDK_HOME))
    assert note is not None
    assert 'href="https://github.com/oracle/locus/blob/main/examples/war_room.py"' in note.group(1)
    assert WAR_ROOM.is_file()


@HOMES
def test_every_recording_of_a_home_page_has_a_still_for_reduced_motion(home: Path) -> None:
    for picture in re.findall(r"<picture>.*?</picture>", _text(home), re.DOTALL):
        sources = re.findall(r"<source [^>]*>", picture)
        assert 'media="(prefers-reduced-motion: reduce)"' in sources[0]
        assert sources[0].count(".png") == 1
        assert 'type="image/avif"' in sources[1]
        assert re.search(r'<img [^>]*src="[^"]+\.png"', picture)


@HOMES
def test_every_picture_of_a_home_page_is_described_and_sized(home: Path) -> None:
    for image in re.findall(r"<img [^>]*>", _text(home)):
        alt = re.search(r'alt="([^"]*)"', image)
        assert alt is not None
        assert len(alt.group(1)) > 40
        assert re.search(r'width="\d+" height="\d+"', image)
        source = re.search(r'src="([^"]+)"', image)
        assert source is not None
        assert (home.parent / source.group(1)).is_file()


def _png_size(path: Path) -> tuple[int, int]:
    """Width and height of a PNG file in pixels, read from its header."""
    header = path.read_bytes()[:24]
    assert header[:8] == b"\x89PNG\r\n\x1a\n", f"{path.name} is not a PNG file"
    return int.from_bytes(header[16:20], "big"), int.from_bytes(header[20:24], "big")


@HOMES
def test_a_still_picture_of_a_home_page_is_sized_in_the_proportions_of_its_file(
    home: Path,
) -> None:
    # A size that is not the file's reserves the wrong room for the picture
    # before it loads, and the page jumps when it arrives.
    for image in re.findall(r"<img [^>]*>", _text(home)):
        source = re.search(r'src="([^"]+\.png)"', image)
        size = re.search(r'width="(\d+)" height="(\d+)"', image)
        if source is None or size is None:
            continue
        width, height = _png_size(home.parent / source.group(1))
        asked = int(size.group(1)) / int(size.group(2))
        assert abs(asked - width / height) < 0.01, source.group(1)


@HOMES
def test_no_description_of_a_picture_on_a_home_page_holds_an_angle_bracket(home: Path) -> None:
    # A ">" in a description is read as the end of the tag by the checks of
    # this file, and by more than one Markdown tool.
    for described in _ALT.findall(_text(home)):
        assert "<" not in described
        assert ">" not in described


@HOMES
def test_every_drawing_of_a_home_page_is_described(home: Path) -> None:
    for svg in re.findall(r"<svg [^>]*>", _prose(home)):
        if 'aria-hidden="true"' in svg or 'viewBox="0 0 24 24"' in svg:
            continue  # a badge: decoration beside a heading that says the same
        assert re.search(r'role="img" aria-label="[^"]{20,}"', svg)


# ------------------------------------------------------------------ footer


def _footer(site: str, *, home: bool, other: str | None = None) -> str:
    env = jinja2.Environment(  # noqa: S701 - MkDocs renders its themes without autoescape
        loader=jinja2.FileSystemLoader(
            [str(ROOT / "overrides"), str(Path(material.__file__).parent / "templates")]
        )
    )
    env.filters["url"] = lambda value: value if value.startswith("http") else f"/here/{value}"
    extra: dict[str, Any] = {
        "site": site,
        "sites": {"sdk": "https://sdk.example/", "code": "https://sdk.example/code/"},
        "product_name": "The Product",
    }
    if other is not None:
        extra["other_site"] = other
    config = SimpleNamespace(
        extra=SimpleNamespace(**extra), site_name="locus", copyright="Copyright Oracle"
    )
    return env.get_template("partials/footer.html").render(
        config=config,
        page=SimpleNamespace(is_homepage=home),
        nav=SimpleNamespace(homepage=SimpleNamespace(url="")),
    )


def _columns(html: str) -> dict[str, list[tuple[str, str]]]:
    return {
        title: re.findall(r'<a href="([^"]+)">([^<]+)</a>', body)
        for title, body in re.findall(r"<h2>([^<]+)</h2>\s*<ul>(.*?)</ul>", html, re.DOTALL)
    }


def test_the_footer_of_the_sdk_home_page_leads_with_its_own_site() -> None:
    columns = _columns(_footer("sdk", home=True, other="http://127.0.0.1:9/code/"))
    assert list(columns) == ["Locus SDK", "Locus Code", "Project", "Oracle"]
    # Its own pages by their path, so the links hold wherever the site is
    # served; the other site's by the address this build has for it.
    assert columns["Locus SDK"][0] == ("/here/how-to/quickstart/", "Quickstart")
    assert all(href.startswith("/here/") for href, _ in columns["Locus SDK"])
    assert all(href.startswith("http://127.0.0.1:9/code/") for href, _ in columns["Locus Code"])
    assert ("/here/legal/", "Legal") in columns["Oracle"]
    assert ("/here/release-notes/", "Release notes") in columns["Project"]


def test_the_footer_of_the_locus_code_home_page_leads_with_its_own_site() -> None:
    columns = _columns(_footer("code", home=True, other="http://127.0.0.1:9/"))
    assert list(columns) == ["Locus Code", "Locus SDK", "Project", "Oracle"]
    assert all(href.startswith("/here/") for href, _ in columns["Locus Code"])
    assert all(href.startswith("http://127.0.0.1:9/") for href, _ in columns["Locus SDK"])
    assert ("http://127.0.0.1:9/legal/", "Legal") in columns["Oracle"]


def test_the_footer_links_the_other_site_as_the_config_names_it_without_a_preview() -> None:
    columns = _columns(_footer("sdk", home=True))
    assert columns["Locus Code"][0] == ("https://sdk.example/code/overview/", "Get started")


@pytest.mark.parametrize("site", ["sdk", "code"])
def test_the_pages_the_home_footer_links_exist(site: str) -> None:
    here = DOCS if site == "sdk" else DOCS / "code"
    there = DOCS / "code" if site == "sdk" else DOCS
    columns = _columns(_footer(site, home=True, other="other:"))
    for links in columns.values():
        for href, text in links:
            if href.startswith("https://"):
                continue
            folder, path = (
                (there, href[len("other:") :])
                if href.startswith("other:")
                else (
                    here,
                    href[len("/here/") :],
                )
            )
            stem = path.rstrip("/")
            assert (folder / f"{stem}.md").is_file() or (folder / stem / "index.md").is_file(), text


def test_a_page_of_the_documentation_keeps_the_one_row_footer() -> None:
    html = _footer("sdk", home=False)
    assert "locus-footer--home" not in html
    assert "locus-footer__oracle" in html


def test_the_build_tells_the_templates_where_the_other_site_is(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sites = {"sdk": "https://sdk.example/", "code": "https://sdk.example/code/"}
    monkeypatch.delenv("LOCUS_SDK_SITE", raising=False)
    monkeypatch.delenv("LOCUS_CODE_SITE", raising=False)
    config: dict[str, Any] = {"extra": {"site": "sdk", "sites": dict(sites)}}
    assert sister_site.on_config(config)["extra"]["other_site"] == sites["code"]

    # A preview serves the other site somewhere else.
    monkeypatch.setenv("LOCUS_SDK_SITE", "http://127.0.0.1:9/")
    config = {"extra": {"site": "code", "sites": dict(sites)}}
    assert sister_site.on_config(config)["extra"]["other_site"] == "http://127.0.0.1:9/"
