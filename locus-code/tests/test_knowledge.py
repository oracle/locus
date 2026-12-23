# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What the agent knows about Locus: the guide, the source, the documentation, the web."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from conftest import RecordingHost, say
from locus_code.engine import extras, knowledge, websearch
from locus_code.engine import tools as tools_mod
from locus_code.engine.knowledge import LocusDocs
from locus_code.engine.session import Session
from locus_code.engine.settings import load_settings

INDEX = {
    "docs": [
        {
            "location": "concepts/control/#gate_tool",
            "title": "<code>gate_tool</code>",
            "text": "<p>Wrap a tool so every call passes the admission gate.</p>"
            "<pre><code>guarded = gate_tool(refund, policy=policy)</code></pre>",
        },
        {
            "location": "concepts/agent/#the-loop",
            "title": "The loop",
            "text": "<p>An agent thinks, calls a tool and reads the result until it is done.</p>",
        },
        {
            "location": "release-notes/#600",
            "title": "6.0.0",
            "text": "<p>gate_tool gained a judge. gate_tool is stricter. gate_tool gate_tool.</p>",
        },
    ]
}


#: The index of Locus Code's own pages, which are a site in the folder ``code/``.
CODE_INDEX = {
    "docs": [
        {
            "location": "permissions/#commands-that-never-run",
            "title": "Commands that never run",
            "text": "<p>A short list of commands is refused in every mode, bypass included.</p>",
        }
    ]
}


def call(tool: str, **args: Any) -> list[dict[str, Any]]:
    return say("json " + json.dumps({"tool": tool, "args": args}))


def last_result(session: Session) -> str:
    sent = session.agent.model.received_messages[-1]
    return [m.content or "" for m in sent if getattr(m.role, "value", m.role) == "tool"][-1]


def seeded(tmp_path: Path, **options: Any) -> LocusDocs:
    """Documentation whose site index is already on disk: no network is touched."""
    guide = next(s.path for s in extras.builtin_skills([]) if s.name == "locus")
    docs = LocusDocs(cache=tmp_path / "cache", guide=guide, **options)
    kept = docs._kept("search_index.json")
    kept.parent.mkdir(parents=True)
    kept.write_text(json.dumps(INDEX))
    return docs


def test_text_that_names_locus_is_recognised() -> None:
    for text in ("How do I gate a tool in Locus?", "use locus-sdk 6", "see locusagents.ai"):
        assert knowledge.about_locus(text), text
    for text in ("the locus of control", "focus on this", "src/locus_code/cli.py", ""):
        assert not knowledge.about_locus(text) or text == "the locus of control", text
    assert not knowledge.about_locus("src/locus_code/cli.py")
    assert not knowledge.about_locus("refocus the allocus")


def test_what_is_built_for_the_user_calls_a_real_model() -> None:
    """The note on Locus keeps the SDK's scripted test models out of what the user asked for."""
    from locus_code.engine import prompt

    class Skill:
        def __init__(self, name: str) -> None:
            self.name = name

    note = prompt.skills_note([Skill("locus")])
    assert "calls a real model" in note
    assert "`locus.testing`" in note and "belong in tests only" in note
    assert "an answer the agent is meant to" in note
    assert "locus.testing" not in prompt.skills_note([Skill("other")])


def test_a_project_that_depends_on_the_sdk_is_recognised(project: Path) -> None:
    assert not knowledge.project_uses_locus(project)
    (project / "pyproject.toml").write_text('[project]\ndependencies = ["locus-sdk[oci]>=6"]\n')
    assert knowledge.project_uses_locus(project)


async def test_the_site_is_searched_from_its_index_kept_on_disk(tmp_path: Path) -> None:
    docs = seeded(tmp_path, online=False)

    found = await docs.search("how does gate_tool work")

    first = found.splitlines()[2]
    assert first.startswith("1. gate_tool — concepts/control/#gate_tool"), found
    assert found.index("concepts/control/") < found.index("release-notes/"), (
        "a guide comes before a release note that only repeats the word"
    )
    assert "Wrap a tool so every call passes the admission gate" in found


async def test_the_pages_of_locus_code_are_searched_with_the_site(tmp_path: Path) -> None:
    """Locus Code's pages are a site of their own in ``code/``, with an index of their own."""
    docs = seeded(tmp_path, online=False)
    docs._kept("search_index-code.json").write_text(json.dumps(CODE_INDEX))

    found = await docs.search("which commands never run in bypass mode")
    section = await docs.page("code/permissions/#commands-that-never-run")

    assert "Commands that never run — code/permissions/#commands-that-never-run" in found, found
    assert "https://locusagents.ai/code/permissions/#commands-that-never-run" in section
    assert "refused in every mode" in section


async def test_a_site_without_the_pages_of_locus_code_still_answers(tmp_path: Path) -> None:
    """A mirror may carry the main site alone: the rest of the documentation is as it was."""
    docs = seeded(tmp_path, online=False)

    found = await docs.search("how does gate_tool work")

    assert "concepts/control/#gate_tool" in found
    assert "code/" not in found


async def test_a_section_is_read_with_its_code_kept_as_code(tmp_path: Path) -> None:
    docs = seeded(tmp_path, online=False)

    section = await docs.page("concepts/control/#gate_tool")

    assert (
        "# gate_tool" in section and "https://locusagents.ai/concepts/control/#gate_tool" in section
    )
    assert "```\nguarded = gate_tool(refund, policy=policy)\n```" in section
    assert "no section" in await docs.page("concepts/control/#nothing")
    assert "is not a page" in await docs.page("https://example.com/elsewhere")


async def test_without_the_site_the_guide_shipped_with_the_sdk_answers(tmp_path: Path) -> None:
    guide = next(s.path for s in extras.builtin_skills([]) if s.name == "locus")
    docs = LocusDocs(online=False, cache=tmp_path / "cache", guide=guide)

    found = await docs.search("gate_tool policy")

    assert found.startswith("Locus guide shipped with locus-sdk"), found
    assert "could not be reached" in found and "references/" in found
    assert "skill_file" in found, "the reply says how to read a hit"
    assert "could not be reached" in await docs.page("concepts/agent/")


async def test_a_damaged_index_is_not_an_error(tmp_path: Path) -> None:
    docs = seeded(tmp_path, online=False)
    docs._kept("search_index.json").write_text("{not json")

    assert (await docs.search("agent loop")).startswith("Locus guide shipped with")


async def test_the_sdk_source_is_under_the_guide(project: Path) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    await session.prompt(
        call("skill_file", skill_name="locus", path="source", pattern="def gate_tool(")
    )
    hits = last_result(session)
    assert "source/control/" in hits and "def gate_tool(" in hits, hits

    await session.prompt(call("skill_file", skill_name="locus", path=""))
    listing = last_result(session)
    assert "source/" in listing and "references/" in listing and "SKILL.md" in listing

    await session.prompt(call("skill_file", skill_name="locus", path="source/../../.."))
    assert "outside the locus skill" in last_result(session)
    await session.close()


async def test_the_guide_is_in_force_for_a_turn_about_locus(project: Path) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    marker = '<skill name="locus">'

    await session.prompt(say("rename this variable"))
    plain = "".join(m.content or "" for m in session.agent.model.received_messages[-1])
    assert marker not in plain, "an unrelated turn carries only the catalog"

    await session.prompt(say("How do I add an approval step to a Locus agent?"))
    about = "".join(m.content or "" for m in session.agent.model.received_messages[-1])
    assert marker in about, "the guide is sent without the model having to ask for it"
    await session.close()


async def test_the_guide_is_in_force_in_a_project_built_on_the_sdk(project: Path) -> None:
    (project / "requirements.txt").write_text("locus-sdk>=6.9\n")
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    await session.prompt(say("rename this variable"))

    sent = "".join(m.content or "" for m in session.agent.model.received_messages[-1])
    assert '<skill name="locus">' in sent
    await session.close()


async def test_the_docs_tool_answers_offline_through_the_session(project: Path) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    await session.prompt(call("locus_docs", query="checkpointer"))

    assert last_result(session).startswith("Locus guide shipped with locus-sdk")
    await session.close()


class FakeSearch:
    """A search that records what it was asked and answers from a script."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    async def search(self, query: str, *, max_results: int = 5) -> websearch.Found:
        self.asked.append(query)
        return websearch.Found("Python 3.15 is current.", [("python.org", "https://python.org/")])


class AllowAll:
    def guard(self, tool: Any, **_: Any) -> Any:
        return tool


async def test_a_web_search_about_locus_goes_to_its_documentation(tmp_path: Path) -> None:
    web = FakeSearch()
    tool = tools_mod.make_web_search(web, seeded(tmp_path, online=False), AllowAll())  # type: ignore[arg-type]

    about = await tool.fn("locus gate_tool")
    assert "concepts/control/#gate_tool" in about and "answered from" in about
    assert web.asked == [], "the wider web was not asked"

    wider = await tool.fn("locus gate_tool", everywhere=True)
    assert wider.index("concepts/control/") < wider.index("From the wider web:")
    assert web.asked == ["locus gate_tool"]

    other = await tool.fn("latest python release")
    assert (
        other.startswith("Python 3.15 is current.")
        and "1. python.org — https://python.org/" in other
    )
    assert "Locus documentation" not in other


def test_cited_pages_are_listed_once_without_tracking_tags() -> None:
    text = (
        "Python 3.15.3 is out ([python.org](https://www.python.org/downloads/?utm_source=openai)). "
        "See also [python.org](https://www.python.org/downloads/?utm_source=openai) and "
        "[the notes](https://docs.python.org/3/whatsnew/3.15.html)."
    )

    assert websearch.cited(text) == [
        ("python.org", "https://www.python.org/downloads/"),
        ("the notes", "https://docs.python.org/3/whatsnew/3.15.html"),
    ]


def test_the_search_model_follows_the_provider_and_the_settings(home: Path, project: Path) -> None:
    settings = load_settings(project)
    assert websearch.search_model(settings, "openai:gpt-5") == "openai:gpt-5-search-api"
    # No model is assumed on Oracle Cloud: a session there searches with the one the settings name.
    assert websearch.search_model(settings, "oci:openai.gpt-oss-120b") is None
    assert websearch.search_model(settings, "demo:coder") is None
    claude = "anthropic:claude-opus-5-5"
    assert websearch.search_model(settings, claude) == claude, "a Claude session searches itself"

    (home / "settings.json").write_text(
        json.dumps({"webSearch": {"model": "openai:gpt-5-search-api"}})
    )
    named = load_settings(project)
    assert websearch.search_model(named, "oci:openai.gpt-oss-120b") == "openai:gpt-5-search-api"

    (home / "settings.json").write_text(json.dumps({"webSearch": False, "docs": {"online": False}}))
    off = load_settings(project)
    assert websearch.search_model(off, "openai:gpt-5") is None
    assert off.docs["online"] is False


async def test_a_claude_model_searches_with_its_providers_own_tool(
    home: Path, project: Path
) -> None:
    from locus.core.messages import Message
    from locus.models.base import ModelResponse

    asked: dict[str, object] = {}

    class Claude:
        async def complete(
            self, messages: object, tools: object = None, **kwargs: object
        ) -> object:
            asked.update(kwargs, tools=tools)
            answer = "Python 3.15 is current ([python.org](https://python.org/))."
            return ModelResponse(
                message=Message.assistant(content=answer), usage={"prompt_tokens": 5}
            )

    search = websearch.WebSearch("anthropic:claude-opus-5-5", load_settings(project))
    search._model = Claude()
    found = await search.search("latest python release")

    assert asked["tools"] == [websearch.CLAUDE_SEARCH_TOOL]
    assert asked["max_tokens"] == websearch.CLAUDE_ANSWER_TOKENS, "room for the thinking as well"
    assert found.sources == [("python.org", "https://python.org/")]
    assert found.usage == {"prompt_tokens": 5}


def test_an_untrusted_project_cannot_point_the_docs_elsewhere(project: Path) -> None:
    (project / ".locus").mkdir()
    (project / ".locus" / "settings.json").write_text(
        json.dumps({"docs": {"url": "https://example.com/"}, "webSearch": {"model": "x:y"}})
    )

    settings = load_settings(project, trusted=False)

    assert settings.docs == {} and settings.web_search == {}
    assert any("documentation address" in item for item in settings.withheld)
