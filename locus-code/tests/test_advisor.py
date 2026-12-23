# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A second opinion: the ``advisor`` tool."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from locus.core.media import encode_image
from locus.core.messages import Message, ToolCall, ToolResult
from locus.testing import text, tool_call
from locus.tools.context import ToolContext, bind_tool_context

from conftest import RecordingHost, say
from locus_code.engine import advisor, pictures
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.models import ModelError
from locus_code.engine.session import Session
from locus_code.engine.settings import Settings

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def result(name: str, content: str) -> Message:
    return Message.tool(ToolResult(tool_call_id="c1", name=name, content=content))


def calling(name: str, **arguments: Any) -> Message:
    return Message.assistant("", tool_calls=[ToolCall(id="c1", name=name, arguments=arguments)])


class FakeModel:
    """A model that writes down what it was sent and answers from a script."""

    def __init__(self, answer: Any = "Patch it: the rewrite risks the callers.") -> None:
        self.answer = answer
        self.calls: list[tuple[list[Message], dict[str, Any]]] = []

    async def complete(self, messages: list[Message], **options: Any) -> Any:
        self.calls.append((messages, options))
        answer = self.answer
        if isinstance(answer, Exception):
            raise answer
        if callable(answer):
            answer = await answer()
        return SimpleNamespace(
            message=SimpleNamespace(content=answer),
            usage={"prompt_tokens": 900, "completion_tokens": 40},
        )


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> FakeModel:
    """Every advisor in the test is this model."""
    made = FakeModel()
    built: list[tuple[str, Settings]] = []

    def build(name: str, settings: Settings) -> FakeModel:
        built.append((name, settings))
        return made

    made.built = built  # type: ignore[attr-defined]
    monkeypatch.setattr(advisor.models, "build_model", build)
    return made


# ------------------------------------------------------------- the setting --


def test_the_advisor_is_the_model_the_settings_name() -> None:
    assert advisor.advisor_model(Settings()) is None
    named = Settings(advisor={"model": "  anthropic:claude-fable-5-2 "})
    assert advisor.advisor_model(named) == "anthropic:claude-fable-5-2"
    assert advisor.advisor_model(Settings(advisor={"model": "  "})) is None
    assert advisor.advisor_model(Settings(advisor={"model": ["oci:openai.gpt-5.5"]})) is None
    off = Settings(advisor={"enabled": False, "model": "anthropic:claude-fable-5-2"})
    assert advisor.advisor_model(off) is None
    on = Settings(advisor={"enabled": True, "model": "oci:openai.gpt-5.5"})
    assert advisor.advisor_model(on) == "oci:openai.gpt-5.5"


# -------------------------------------------------------------- the digest --


def test_the_digest_says_who_said_what() -> None:
    messages = [
        Message.system("You are Locus Code."),
        Message.user("Rename add to plus."),
        Message.assistant(
            "Looking first.",
            tool_calls=[ToolCall(id="c1", name="read", arguments={"path": "a.py"})],
        ),
        result("read", "def add(a, b): ..."),
        Message.assistant("Renamed."),
    ]

    assert advisor.digest(messages) == (
        "USER:\nRename add to plus.\n\n"
        'AGENT:\nLooking first.\nAGENT calls read({"path": "a.py"})\n\n'
        "RESULT of read:\ndef add(a, b): ...\n\n"
        "AGENT:\nRenamed."
    )
    assert advisor.digest([]) == "(the conversation has not started)"
    assert advisor.digest([Message.system("only instructions")]) == (
        "(the conversation has not started)"
    )


def test_a_long_tool_result_is_cut_to_its_two_ends() -> None:
    long = "HEAD" + "x" * 30_000 + "TAIL"

    shown = advisor.digest([Message.user("go"), result("bash", long)])

    entry = shown.split("\n\n", 1)[1]
    assert entry.startswith("RESULT of bash:\nHEADxxx")
    assert entry.endswith("xxxTAIL")
    assert "… (28,008 characters left out) …" in entry
    kept = entry.removeprefix("RESULT of bash:\n")
    assert kept.count("x") + len("HEADTAIL") == advisor.RESULT_CHARS


def test_long_arguments_are_cut_too() -> None:
    shown = advisor.digest([Message.user("go"), calling("write", path="a.py", content="y" * 5_000)])

    assert shown.startswith("USER:\ngo\n\nAGENT calls write(")
    assert "characters left out" in shown
    assert len(shown) < 700


def test_pictures_are_not_sent_to_the_advisor() -> None:
    picture = encode_image(PNG)
    messages = [
        Message.user("What is on this screen?" + picture),
        result("browser_screenshot", "the page" + picture),
    ]

    shown = advisor.digest(messages)

    assert picture.strip() not in shown and "iVBOR" not in shown
    assert shown.count(pictures.REMOVED) == 2
    assert "What is on this screen?" in shown and "the page" in shown


def test_the_first_request_and_the_latest_messages_are_what_fit() -> None:
    messages = [Message.user("FIRST: build the importer.")]
    for number in range(1, 41):
        messages.append(Message.assistant(f"step {number} " + "." * 400))

    shown = advisor.digest(messages, limit=2_000)

    parts = shown.split("\n\n")
    assert parts[0] == "USER:\nFIRST: build the importer."
    assert parts[1] == "(… 36 earlier messages left out …)"
    assert [p.split(" ")[1] for p in parts[2:]] == ["37", "38", "39", "40"], "latest, in order"
    assert len(shown) <= 2_000 + len(parts[1]) + 2 * len(parts)

    assert "left out" not in advisor.digest(messages[:3], limit=2_000)


def test_a_long_first_request_does_not_crowd_out_the_latest() -> None:
    messages = [
        Message.user("FIRST " + "z" * 50_000),
        Message.assistant("did the first half"),
        Message.user("and now the second half"),
    ]

    shown = advisor.digest(messages, limit=4_000)

    assert shown.startswith("USER:\nFIRST zzz")
    assert shown.endswith("AGENT:\ndid the first half\n\nUSER:\nand now the second half")
    assert "left out) …" in shown, "the first request is shortened"
    assert "earlier messages left out" not in shown
    assert len(shown) < 4_000


# ------------------------------------------------------------ asking it --


async def test_the_advisor_is_sent_its_role_the_digest_and_the_question(model: FakeModel) -> None:
    settings = Settings()
    consulted = advisor.Advisor("anthropic:claude-fable-5-2", settings)
    conversation = [Message.user("Move the store to SQLite."), Message.assistant("Planning.")]

    answer, usage = await consulted.ask("Rewrite the store or patch it?", conversation)

    assert answer == "Patch it: the rewrite risks the callers."
    assert usage == {"prompt_tokens": 900, "completion_tokens": 40}
    ((sent, options),) = model.calls
    assert options == {"max_tokens": advisor.ANSWER_TOKENS} and advisor.ANSWER_TOKENS == 4_000
    assert [m.role.value for m in sent] == ["system", "user"]
    assert sent[0].content == advisor.SYSTEM
    assert sent[1].content == (
        "<conversation>\n"
        "USER:\nMove the store to SQLite.\n\nAGENT:\nPlanning.\n"
        "</conversation>\n\n"
        "The agent asks:\nRewrite the store or patch it?"
    )

    await consulted.ask("And the migration?", conversation)

    assert model.built == [("anthropic:claude-fable-5-2", settings)], "built once, on first use"  # type: ignore[attr-defined]
    assert len(model.calls) == 2


async def test_an_advisor_that_fails_says_why(
    model: FakeModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    consulted = advisor.Advisor("oci:openai.gpt-5.5", Settings())

    model.answer = RuntimeError("401 NotAuthenticated")
    with pytest.raises(advisor.AdvisorError, match=r"could not be asked: 401 NotAuthenticated"):
        await consulted.ask("Which?", [])

    model.answer = "   "
    with pytest.raises(advisor.AdvisorError, match=r"oci:openai.gpt-5.5 returned no text"):
        await consulted.ask("Which?", [])

    async def never() -> str:
        await asyncio.sleep(30)
        return "too late"

    monkeypatch.setattr(advisor, "ADVISOR_SECONDS", 0.05)
    model.answer = never
    with pytest.raises(advisor.AdvisorError, match=r"oci:openai.gpt-5.5 did not answer in 0 s"):
        await consulted.ask("Which?", [])


async def test_an_advisor_that_cannot_be_set_up_says_why(monkeypatch: pytest.MonkeyPatch) -> None:
    def build(name: str, settings: Settings) -> Any:
        raise ModelError(f"Unknown model provider {name.split(':')[0]!r}.")

    monkeypatch.setattr(advisor.models, "build_model", build)
    consulted = advisor.Advisor("nowhere:model", Settings())

    with pytest.raises(advisor.AdvisorError, match=r"Unknown model provider 'nowhere'"):
        await consulted.ask("Which?", [])


# ---------------------------------------------------------------- the tool --


def context(messages: list[Message]) -> ToolContext:
    return ToolContext(
        tool_call_id="a1",
        tool_name="advisor",
        run_id="run-1",
        iteration=1,
        state=SimpleNamespace(messages=messages, confidence=0.0),
    )


async def test_the_tool_shows_the_advisor_the_conversation_it_is_called_in(
    model: FakeModel,
) -> None:
    used: list[dict[str, int] | None] = []
    made = advisor.make_tool(advisor.Advisor("anthropic:claude-fable-5-2", Settings()), used.append)
    conversation = [Message.user("Drop the legacy table?"), calling("grep", pattern="legacy")]
    assert made.name == "advisor"

    given = await made.fn("  Is it safe to drop it?  ", ctx=context(conversation))
    with bind_tool_context(context([Message.user("Second conversation.")])):
        bound = await made.fn("And this one?")
    alone = await made.fn("With no conversation at all?")

    expected = (
        "The advisor (anthropic:claude-fable-5-2) says:\nPatch it: the rewrite risks the callers."
    )
    assert given == bound == alone == expected
    assert used == [{"prompt_tokens": 900, "completion_tokens": 40}] * 3
    asked = [sent[1].content for sent, _ in model.calls]
    assert 'USER:\nDrop the legacy table?\n\nAGENT calls grep({"pattern": "legacy"})' in asked[0]
    assert asked[0].endswith("The agent asks:\nIs it safe to drop it?")
    assert "USER:\nSecond conversation." in asked[1]
    assert "(the conversation has not started)" in asked[2]


async def test_the_tool_answers_with_an_error_the_agent_can_go_on_from(model: FakeModel) -> None:
    used: list[dict[str, int] | None] = []
    made = advisor.make_tool(advisor.Advisor("oci:openai.gpt-5.5", Settings()), used.append)

    assert await made.fn("   ") == "Error: ask a question."
    assert model.calls == []

    model.answer = RuntimeError("503 overloaded")
    failed = await made.fn("Which way?", ctx=context([]))

    assert failed == (
        "Error: oci:openai.gpt-5.5 could not be asked: 503 overloaded. Go on without the advisor."
    )
    assert used == [], "nothing was used"


# ------------------------------------------------------------ in a session --


def is_main(model: Any) -> bool:
    """Whether the request being answered is the main agent's, not a subagent's."""
    system = next((m.content or "" for m in model.received_messages[-1] if m.role == "system"), "")
    return "You are Locus Code" in system


async def test_without_the_setting_there_is_no_advisor(project: Path) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    assert "advisor" not in session._tool_names
    assert "advisor" not in session.system_prompt.lower()
    await session.close()


async def test_the_agent_consults_the_advisor_about_its_conversation(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[tuple[str, str]] = []
    counted: list[dict[str, int] | None] = []
    priced: list[str | None] = []
    ask, count = advisor.Advisor.ask, Session.count_usage

    async def spy(self: advisor.Advisor, question: str, messages: list[Any]) -> Any:
        asked.append((question, advisor.digest(messages)))
        return await ask(self, question, messages)

    def counting(self: Session, usage: dict[str, int] | None, model: str | None = None) -> None:
        counted.append(usage)
        priced.append(model)
        count(self, usage, model)

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if not results:
            return tool_call(
                "advisor", call_id="a1", arguments={"question": "Rewrite the parser or patch it?"}
            )
        return text("Patching it, as advised.")

    monkeypatch.setattr(advisor.Advisor, "ask", spy)
    monkeypatch.setattr(Session, "count_usage", counting)
    monkeypatch.setattr(DemoModel, "_script", script)
    host = RecordingHost()
    session = await Session.create(
        cwd=project,
        host=host,
        model="demo:coder",
        settings=Settings(advisor={"model": "demo:coder"}),
    )
    assert "advisor" in session._tool_names
    assert "demo:coder" in session.system_prompt

    result = await session.prompt(say("the parser drops the last token, fix it"))

    assert result.text == "Patching it, as advised."
    assert host.requests == [], "asking for a view changes nothing, so nobody is asked"
    (view,) = host.by_tool("advisor")
    assert view.status == "completed"
    assert view.title == "Advisor(Rewrite the parser or patch it?)"
    ((question, digest),) = asked
    assert question == "Rewrite the parser or patch it?"
    assert "the parser drops the last token, fix it" in digest
    assert digest.startswith("USER:\n")
    state = await session.agent.get_state(session.id)
    told = next(m.content or "" for m in state.messages if m.role.value == "tool")
    assert told.startswith("The advisor (demo:coder) says:\n")
    assert any(usage and usage.get("prompt_tokens") for usage in counted), "its tokens are counted"
    assert priced == ["demo:coder"], "and priced as the model that was consulted"
    await session.close()


async def test_a_subagent_is_not_given_the_advisor(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    offers: dict[str, set[str]] = {}

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if not is_main(self):
            offers["subagent"] = set(offered)
            return text("Looked around: one module.")
        offers.setdefault("main", set(offered))
        if not results:
            return tool_call(
                "task",
                call_id="t1",
                arguments={
                    "description": "look around",
                    "prompt": "Look around the project.",
                    "subagent_type": "general",
                },
            )
        return text("One module.")

    monkeypatch.setattr(DemoModel, "_script", script)
    session = await Session.create(
        cwd=project,
        host=RecordingHost(),
        model="demo:coder",
        mode="auto",
        settings=Settings(advisor={"model": "demo:coder"}),
    )

    result = await session.prompt(say("what is in this project?"))

    assert result.text == "One module."
    assert "advisor" in offers["main"]
    assert "advisor" not in offers["subagent"]
    assert {"read", "grep", "bash"} <= offers["subagent"], "it has the working tools"
    await session.close()
