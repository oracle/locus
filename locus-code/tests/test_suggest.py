# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The guess at the person's next message, shown in the empty prompt."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from locus.testing import text, tool_call

from conftest import RecordingHost, say
from locus_code.engine import suggest
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.session import Session
from locus_code.engine.settings import Settings, load_settings, trust

GUESSER = "demo:guess"


class Small:
    """A model that guesses from a script and writes down what it was asked."""

    def __init__(self, *replies: Any) -> None:
        self.replies = list(replies)
        self.asked: list[tuple[str, str]] = []
        self.room: list[int] = []

    async def brief(self, system: str, user: str, max_tokens: int) -> tuple[str, dict[str, int]]:
        self.asked.append((system, user))
        self.room.append(max_tokens)
        reply = self.replies[min(len(self.asked), len(self.replies)) - 1]
        if callable(reply):
            reply = reply()
        if asyncio.iscoroutine(reply):
            reply = await reply
        if isinstance(reply, BaseException):
            raise reply
        return str(reply), {"prompt_tokens": 200, "completion_tokens": 5}


class Host(RecordingHost):
    """A host a person sits at, that keeps the guesses it is sent."""

    interactive = True

    def __init__(self) -> None:
        super().__init__()
        self.suggestions: list[str] = []

    async def suggest(self, text: str) -> None:
        self.suggestions.append(text)


def settings_with(**said: Any) -> Settings:
    made = Settings()
    made.prompt_suggestions.update(said)
    return made


def exchange(asked: str = "fix the parser", answer: str = "Fixed it.") -> suggest.Exchange:
    return suggest.Exchange(asked=asked, answer=answer, calls=("Edit src/parser.py",))


def suggester(small: Any, **said: Any) -> tuple[suggest.Suggester, list[Any]]:
    spent: list[Any] = []
    made = suggest.Suggester(
        settings_with(model=GUESSER, **said),
        "demo:coder",
        spent=lambda usage, model: spent.append((usage, model)),
        building=lambda name, settings: small,
    )
    return made, spent


# ------------------------------------------------------------- what is kept --


@pytest.mark.parametrize(
    ("reply", "kept"),
    [
        ("run the tests", "run the tests"),
        ('"commit this and push"', "commit this and push"),
        ("Next message: run the tests.", "run the tests"),
        ("> why did the build fail?", "why did the build fail?"),
        ("yes", "yes"),
        ("Continue", "Continue"),
        ("/commit", "/commit"),
        ("/review src/parser.py", "/review src/parser.py"),
        ("运行测试", "运行测试"),
        ("great, now do the client", "great, now do the client"),
        ("I'm still seeing the error", "I'm still seeing the error"),
    ],
)
def test_a_message_a_person_would_type_is_kept(reply: str, kept: str) -> None:
    assert suggest.clean(reply) == kept


@pytest.mark.parametrize(
    "reply",
    [
        "",
        "NONE",
        "Nothing to suggest",
        "Let me run the tests",
        "I'll commit this now",
        "Sure, running the tests",
        "Thanks!",
        "looks good",
        "Great work",
        "parser",
        "run the tests\ncommit",
        "Run the tests. Then commit the change.",
        "run `pytest -q`",
        "**run the tests**",
        "- run the tests",
        "please " + "really " * 12 + "run the tests",
        "x" * 101,
    ],
)
def test_a_reply_that_is_not_a_message_to_show_is_let_go(reply: str) -> None:
    assert suggest.clean(reply) is None


# ------------------------------------------------------------------ settings --


def test_the_settings_are_read_and_kept_inside_what_makes_sense() -> None:
    assert suggest.Config.of(Settings()) == suggest.Config()
    assert suggest.Config.of(settings_with(enabled=False)).enabled is False
    assert suggest.Config.of(settings_with(model=" oci:x ")).model == "oci:x"
    assert suggest.Config.of(settings_with(timeout=0.1)).timeout == 2.0
    assert suggest.Config.of(settings_with(timeout=True)).timeout == suggest.TIMEOUT
    assert suggest.Config.of(Settings()).max_tokens == suggest.MAX_TOKENS
    assert suggest.Config.of(settings_with(maxTokens=20_000)).max_tokens == 20_000
    assert suggest.Config.of(settings_with(maxTokens=1)).max_tokens == 5_000
    assert suggest.Config.of(settings_with(maxTokens=10**12)).max_tokens == 2_000_000
    assert suggest.Config.of(settings_with(maxTokens="lots")).max_tokens == suggest.MAX_TOKENS


def test_a_settings_file_names_the_model_or_turns_it_off_and_an_untrusted_one_cannot(
    project: Path,
) -> None:
    file = project / ".locus" / "settings.json"
    file.parent.mkdir()
    file.write_text(json.dumps({"promptSuggestions": {"model": "demo:other"}}))

    # Not trusted: a folder names no model to send the conversation to.
    held = load_settings(project)
    assert suggest.Config.of(held) == suggest.Config()
    assert any("the guess at your next message" in note for note in held.withheld)

    trust(project)
    named = suggest.Config.of(load_settings(project))
    assert named.enabled and named.model == "demo:other" and named.by == suggest.SETTINGS

    # A model chosen with /suggest does not hold where a settings file says false.
    suggest.save(GUESSER)
    file.write_text(json.dumps({"promptSuggestions": False}))
    off = suggest.Config.of(load_settings(project))
    assert not off.enabled and off.refused


@pytest.mark.parametrize(
    ("session_model", "small"),
    [
        ("oci:openai.gpt-5.5", "oci:meta.llama-3.3-70b-instruct"),
        ("anthropic:claude-opus-5-5", "anthropic:claude-haiku-5-5"),
    ],
)
def test_a_small_model_of_the_provider_guesses_until_the_person_chooses(
    session_model: str, small: str
) -> None:
    # Nobody chose: a small model of the session's provider guesses, never the session's own.
    unchosen = suggest.Config.of(Settings())
    assert unchosen.enabled and unchosen.model == "" and unchosen.by == suggest.NOBODY
    tried = suggest.candidates(session_model, Settings())
    assert tried[0] == small and session_model not in tried
    made = suggest.Suggester(Settings(), session_model)
    assert made.on and made.unchosen and made.guesser == small
    assert made.status() == f"on, by {small}, no guess made yet · up to 100,000 tokens"

    suggest.save(GUESSER)
    chosen = suggest.Config.of(Settings())
    assert chosen.enabled and chosen.model == GUESSER and chosen.by == suggest.CHOSEN
    assert suggest.candidates(session_model, Settings()) == [GUESSER]
    assert not suggest.Suggester(Settings(), session_model).unchosen

    # Off is a choice too, and it is kept: no small model guesses in its place.
    suggest.save(suggest.OFF)
    off = suggest.Config.of(Settings())
    assert not off.enabled and off.model == "" and off.by == suggest.CHOSEN
    assert suggest.candidates(session_model, Settings()) == []
    turned_off = suggest.Suggester(Settings(), session_model)
    assert not turned_off.on and turned_off.status() == "off: turned off with /suggest"

    suggest.save(None)
    assert suggest.Config.of(Settings()) == suggest.Config()


@pytest.mark.parametrize("session_model", ["groq:llama-3.3-70b", "demo:coder"])
def test_nothing_guesses_where_the_provider_has_no_small_model(session_model: str) -> None:
    assert suggest.candidates(session_model, Settings()) == []
    made = suggest.Suggester(Settings(), session_model)
    assert not made.on
    assert made.status() == "off: choose a model with /suggest"


def test_a_settings_file_that_says_false_holds_over_the_small_model() -> None:
    refused = settings_with(enabled=False)
    assert suggest.candidates("anthropic:claude-opus-5-5", refused) == []
    assert suggest.Suggester(refused, "anthropic:claude-opus-5-5").status() == (
        "off in the settings"
    )


def test_being_told_is_kept_beside_the_choice(home: Path) -> None:
    assert not suggest.told()
    suggest.keep_told()
    suggest.save(GUESSER)
    assert suggest.told() and suggest.saved() == GUESSER
    suggest.save(None)
    assert suggest.told() and suggest.saved() == ""


def test_the_disclaimer_says_who_bills_and_what_drives_the_cost() -> None:
    said = suggest.disclaimer(Settings())
    assert "the model you choose" in said and "billed" in said
    assert "provider account" in said and "that model's price" in said
    assert "at most 100,000 tokens" in said
    assert "at most 20,000 tokens" in suggest.disclaimer(settings_with(maxTokens=20_000))


def test_the_choice_is_kept_beside_the_other_preferences(home: Path) -> None:
    from locus_code.engine import effort

    effort.save("oci:openai.gpt-5.5", "high")
    path = suggest.save(GUESSER)

    kept = json.loads(path.read_text())
    assert kept == {
        "effort": {"oci:openai.gpt-5.5": "high"},
        "promptSuggestions": {"model": GUESSER},
    }
    suggest.save(None)
    assert json.loads(path.read_text()) == {"effort": {"oci:openai.gpt-5.5": "high"}}
    assert suggest.saved() == ""


# --------------------------------------------------------------- what it reads --


def test_what_one_guess_reads_is_bounded_however_long_the_conversation() -> None:
    huge = "x" * 50_000
    many_calls = tuple(f"bash: {'y' * 500}" for _ in range(100))
    exchanges = [suggest.Exchange(huge, huge, many_calls) for _ in range(10)]

    read = suggest.conversation(exchanges)

    # About 1,500 tokens at most, whatever came before, with the newest exchanges kept.
    assert len(read) <= suggest.CONVERSATION_CHARS + 100
    assert 1 <= read.count("person:") < 4
    assert read.count("bash: ") <= suggest.CALLS * read.count("person:")


def test_the_model_reads_the_last_exchanges_with_the_end_of_each_answer_kept() -> None:
    long = "Start of the answer. " + "filler " * 600 + "Want me to commit it?"
    exchanges = [exchange(f"step {n}") for n in range(6)] + [exchange("last", long)]

    read = suggest.conversation(exchanges)

    assert "step 0" not in read and "step 2" not in read
    assert "person: step 3" in read and "person: last" in read
    assert "agent's tool calls: Edit src/parser.py" in read
    assert "Start of the answer." in read and read.count("Want me to commit it?") == 1
    assert read.endswith("The person's next message:")


# -------------------------------------------------------------------- guessing --


async def test_a_guess_is_the_cleaned_reply_and_its_tokens_are_counted() -> None:
    small = Small('"run the tests"')
    made, spent = suggester(small)
    made.remember(exchange())

    assert await made.guess() == "run the tests"
    system, user = small.asked[0]
    assert system == suggest.SYSTEM and "person: fix the parser" in user
    assert spent == [({"prompt_tokens": 200, "completion_tokens": 5}, GUESSER)]
    assert made.model == GUESSER
    assert made.tokens == 205
    assert made.status() == f"on, {GUESSER} · 1 guessed, 1 shown, 0 used · 205 of 100,000 tokens"
    # It writes one short line, and has no room for more.
    assert small.room == [suggest.GUESS_TOKENS]


async def test_the_status_says_whether_it_guesses_and_why_not() -> None:
    made, _ = suggester(Small("Let me run the tests"))
    assert made.status() == "on, by demo:guess, no guess made yet · up to 100,000 tokens"
    made.remember(exchange())
    assert await made.guess() is None
    assert made.status() == f"on, {GUESSER} · 1 guessed, 0 shown, 0 used · 205 of 100,000 tokens"

    off, _ = suggester(Small("x"), enabled=False)
    assert off.status() == "off in the settings"


async def test_a_session_spends_no_more_than_its_tokens_on_guesses() -> None:
    small = Small("run the tests")
    made, spent = suggester(small, maxTokens=5_000)
    made.remember(exchange())

    guesses = 0
    while await made.guess() is not None:
        guesses += 1
        assert guesses < 100

    # 205 tokens a guess: the 25th reaches 5,000, and none is asked after it.
    assert guesses == 25 and len(small.asked) == 25
    assert made.tokens == 25 * 205 and not made.on
    assert made.status() == "off: this session spent its 5,000 tokens on guesses"
    assert await made.guess() is None and len(small.asked) == 25
    assert sum(usage["prompt_tokens"] + usage["completion_tokens"] for usage, _ in spent) == 5_125

    # Another model or new settings do not give the session its tokens back.
    made.configure(settings_with(model=GUESSER, maxTokens=5_000), "demo:other")
    assert not made.on


async def test_without_a_reported_usage_the_tokens_are_estimated() -> None:
    class Silent:
        async def brief(self, system: str, user: str, max_tokens: int) -> tuple[str, dict]:
            return "run the tests", {}

    made, _ = suggester(Silent())
    made.remember(exchange())
    assert await made.guess() == "run the tests"
    asked = suggest.conversation(made.exchanges)
    assert made.tokens == (len(suggest.SYSTEM) + len(asked) + len("run the tests")) // 4


async def test_a_guess_cut_off_is_counted_as_sent() -> None:
    made, _ = suggester(Small(lambda: asyncio.sleep(5, "run the tests")))
    made.config = suggest.Config(enabled=True, model=GUESSER, timeout=0.01)
    made.remember(exchange())

    assert await made.guess() is None
    asked = suggest.conversation(made.exchanges)
    assert made.tokens == (len(suggest.SYSTEM) + len(asked)) // 4


async def test_nothing_is_asked_before_a_turn_or_when_turned_off() -> None:
    small = Small("run the tests")
    made, _ = suggester(small)
    assert await made.guess() is None

    off, _ = suggester(small, enabled=False)
    off.remember(exchange())
    assert await off.guess() is None
    assert small.asked == []


async def test_a_guess_out_of_time_is_none_and_two_in_a_row_rest_guessing() -> None:
    small = Small(lambda: asyncio.sleep(5, "run the tests"))
    made, _ = suggester(small, timeout=2)
    made.config = suggest.Config(enabled=True, model=GUESSER, timeout=0.01)
    made.remember(exchange())

    assert await made.guess() is None
    assert await made.guess() is None
    assert made.resting
    assert await made.guess() is None
    assert len(small.asked) == 2


async def test_models_that_cannot_be_set_up_turn_guessing_off() -> None:
    def broken(name: str, settings: Settings) -> Any:
        raise RuntimeError("no such model")

    made = suggest.Suggester(settings_with(model=GUESSER), "demo:coder", building=broken)
    made.remember(exchange())

    assert await made.guess() is None
    assert not made.on and "no such model" in made.problem
    assert made.status().startswith("off: demo:guess: no such model")


# ------------------------------------------------------------- in a session --


def answering(monkeypatch: pytest.MonkeyPatch, *replies: Any) -> None:
    """Script the agent's turns, in order, the last one again and again."""
    count = [0]

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        count[0] += 1
        return replies[min(count[0], len(replies)) - 1]

    monkeypatch.setattr(DemoModel, "_script", script)


async def opened(
    project: Path, monkeypatch: pytest.MonkeyPatch, small: Any, **settings: Any
) -> tuple[Session, Host]:
    monkeypatch.setattr(suggest, "_build", lambda name, settings: small)
    host = Host()
    session = await Session.create(
        cwd=project,
        host=host,
        model="demo:coder",
        settings=Settings(prompt_suggestions={"model": GUESSER}),
        **settings,
    )
    return session, host


async def test_a_model_nobody_chose_is_asked_nothing_before_the_person_is_told(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answering(monkeypatch, text("The parser is fixed. Want me to run the tests?"))
    small = Small("yes, run them")
    monkeypatch.setattr(suggest, "_build", lambda name, settings: small)
    monkeypatch.setattr(suggest, "small_models", lambda model, settings: [GUESSER])
    host = Host()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    try:
        await session.prompt(say("fix the parser"))
        await session.suggestion()

        # The first turn says what will happen, and the model has been asked nothing.
        assert host.suggestions == [] and small.asked == []
        severity, title, detail = host.notices[-1]
        assert (severity, title) == ("info", "Suggestions are on")
        assert detail.startswith(f"From your next turn on, {GUESSER} guesses")
        assert "/suggest off" in detail and "when it does not answer" not in detail
        assert suggest.disclaimer(session.settings) in detail
        assert suggest.told()

        # Told once: the turns after get a guess each, without the notice.
        told = len(host.notices)
        await session.prompt(say("and the lexer"))
        await session.suggestion()
        assert host.suggestions == ["yes, run them"] and len(small.asked) == 1
        await session.prompt(say("and the printer"))
        await session.suggestion()
        assert len(host.suggestions) == 2 and len(host.notices) == told
    finally:
        await session.close()


async def test_the_notice_is_said_once_where_it_cannot_be_kept(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answering(monkeypatch, text("The parser is fixed. Want me to run the tests?"))
    small = Small("yes, run them")
    monkeypatch.setattr(suggest, "_build", lambda name, settings: small)
    monkeypatch.setattr(suggest, "small_models", lambda model, settings: [GUESSER])

    def read_only() -> Path:
        raise PermissionError("the preferences cannot be written")

    monkeypatch.setattr(suggest, "keep_told", read_only)
    host = Host()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    try:
        await session.prompt(say("fix the parser"))
        await session.suggestion()
        assert host.suggestions == [] and not suggest.told()
        await session.prompt(say("and the lexer"))
        await session.suggestion()
        # Nothing was kept, and the session still says it once and then guesses.
        assert host.suggestions == ["yes, run them"]
        assert [n[1] for n in host.notices].count("Suggestions are on") == 1
    finally:
        await session.close()


async def test_unchosen_guesses_hold_across_sessions_until_turned_off(
    project: Path, monkeypatch: pytest.MonkeyPatch, home: Path
) -> None:
    answering(monkeypatch, text("The parser is fixed. Want me to run the tests?"))
    small = Small("yes, run them")
    built: list[str] = []

    def build(name: str, settings: Settings) -> Small:
        built.append(name)
        return small

    monkeypatch.setattr(suggest, "_build", build)
    monkeypatch.setattr(suggest, "small_models", lambda model, settings: [GUESSER, "demo:next"])

    async def one_turn() -> Host:
        host = Host()
        session = await Session.create(cwd=project, host=host, model="demo:coder")
        try:
            await session.prompt(say("fix the parser"))
            await session.suggestion()
        finally:
            await session.close()
        return host

    # The first turn of all says that guesses will be made, and asks no model.
    first = await one_turn()
    assert first.suggestions == [] and built == [] and small.asked == []
    assert [n[1] for n in first.notices].count("Suggestions are on") == 1

    # A later session guesses, and does not say it again.
    second = await one_turn()
    assert second.suggestions == ["yes, run them"]
    assert "Suggestions are on" not in [n[1] for n in second.notices]
    # The first small model is the one asked, and never the session's own.
    assert built == [GUESSER]

    # Turned off, it stays off in the sessions after.
    host = Host()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    try:
        await session.prompt(say("/suggest off"))
        assert host.notices[-1][1] == "Suggestions off"
        assert session.suggestion_model() == suggest.OFF
    finally:
        await session.close()
    asked = len(small.asked)
    third = await one_turn()
    assert third.suggestions == [] and len(small.asked) == asked
    kept = json.loads((home / "preferences.json").read_text())["promptSuggestions"]
    assert kept == {"model": "off", "told": True}


async def test_unchosen_guesses_are_not_made_without_a_person_or_while_planning(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answering(monkeypatch, text("Done."))
    small = Small("run the tests")
    monkeypatch.setattr(suggest, "_build", lambda name, settings: small)
    monkeypatch.setattr(suggest, "small_models", lambda model, settings: [GUESSER])

    unattended = RecordingHost()
    session = await Session.create(cwd=project, host=unattended, model="demo:coder")
    try:
        await session.prompt(say("fix the parser"))
        await session.suggestion()
    finally:
        await session.close()

    host = Host()
    planning = await Session.create(cwd=project, host=host, model="demo:coder", mode="plan")
    try:
        await planning.prompt(say("fix the parser"))
        await planning.suggestion()
    finally:
        await planning.close()

    assert small.asked == [] and host.suggestions == [] and not suggest.told()


async def test_the_second_small_model_guesses_when_the_first_cannot_be_set_up(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answering(monkeypatch, text("Done."))
    small = Small("run the tests")

    def build(name: str, settings: Settings) -> Small:
        if name == GUESSER:
            raise RuntimeError("no such model for this account")
        return small

    monkeypatch.setattr(suggest, "_build", build)
    monkeypatch.setattr(suggest, "small_models", lambda model, settings: [GUESSER, "demo:next"])
    host = Host()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    try:
        await session.prompt(say("fix the parser"))
        await session.suggestion()
        # The notice names the models in the order they are tried.
        detail = host.notices[-1][2]
        assert f"{GUESSER} guesses" in detail
        assert "(demo:next when it does not answer)" in detail
        assert host.suggestions == []

        await session.prompt(say("and the lexer"))
        await session.suggestion()
        assert host.suggestions == ["run the tests"]
        assert session.suggestion_model() == "demo:next"
    finally:
        await session.close()


async def test_after_a_turn_the_host_is_sent_the_guess(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answering(monkeypatch, text("The parser is fixed. Want me to run the tests?"))
    small = Small("yes, run them")
    session, host = await opened(project, monkeypatch, small)
    try:
        result = await session.prompt(say("fix the parser"))
        await session.suggestion()

        assert result.stop_reason == "end_turn"
        assert host.suggestions == ["yes, run them"]
        assert session.status()["promptSuggestions"] == (
            f"on, {GUESSER} · 1 guessed, 1 shown, 0 used · 205 of 100,000 tokens"
        )
        # Its tokens are in the session's.
        assert session.tokens.as_dict()["input"] >= 200
        user = small.asked[0][1]
        assert "person: fix the parser" in user
        assert "agent: The parser is fixed. Want me to run the tests?" in user
    finally:
        await session.close()


async def test_the_guess_reads_the_turns_before_and_the_calls_made(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answering(
        monkeypatch,
        text("Hello."),
        tool_call("bash", call_id="c1", arguments={"command": "echo hi"}),
        text("It printed hi."),
    )
    small = Small("run the tests")
    session, host = await opened(project, monkeypatch, small, mode="bypass")
    try:
        await session.prompt(say("hi"))
        await session.suggestion()
        await session.prompt(say("run echo hi"))
        await session.suggestion()

        user = small.asked[-1][1]
        assert user.index("person: hi") < user.index("person: run echo hi")
        assert "agent's tool calls:" in user and "echo hi" in user
        assert host.suggestions == ["run the tests", "run the tests"]
    finally:
        await session.close()


async def test_no_guess_in_plan_mode_after_a_failed_turn_or_for_a_host_nobody_watches(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answering(monkeypatch, text("Here is the plan."))
    small = Small("go ahead")
    session, host = await opened(project, monkeypatch, small, mode="plan")
    try:
        await session.prompt(say("plan the change"))
        await session.suggestion()
        assert host.suggestions == [] and small.asked == []
    finally:
        await session.close()

    def failing(*args: Any) -> Any:
        raise RuntimeError("the provider is down")

    monkeypatch.setattr(DemoModel, "_script", failing)
    session, host = await opened(project, monkeypatch, small)
    try:
        result = await session.prompt(say("fix the parser"))
        await session.suggestion()
        assert result.error and host.suggestions == [] and small.asked == []
    finally:
        await session.close()

    answering(monkeypatch, text("Done."))
    host = Host()
    host.interactive = False  # type: ignore[misc]
    session = await Session.create(
        cwd=project,
        host=host,
        model="demo:coder",
        settings=Settings(prompt_suggestions={"model": GUESSER}),
    )
    try:
        await session.prompt(say("fix the parser"))
        await session.suggestion()
        assert host.suggestions == [] and small.asked == []
    finally:
        await session.close()


async def test_a_new_turn_takes_back_the_guess_at_work(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answering(monkeypatch, text("Done."))
    release = asyncio.Event()

    async def slow() -> str:
        await release.wait()
        return "run the tests"

    small = Small(slow, "commit this")
    session, host = await opened(project, monkeypatch, small)
    try:
        await session.prompt(say("fix the parser"))
        await asyncio.sleep(0.05)
        assert len(small.asked) == 1

        await session.prompt(say("and the lexer"))
        release.set()
        await session.suggestion()

        # The first guess was for a prompt that is gone; the second one is sent.
        assert host.suggestions == ["commit this"]
    finally:
        await session.close()


async def test_closing_the_session_ends_a_guess_at_work(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answering(monkeypatch, text("Done."))
    small = Small(lambda: asyncio.sleep(30, "run the tests"))
    session, host = await opened(project, monkeypatch, small)

    await session.prompt(say("fix the parser"))
    await asyncio.sleep(0.05)
    await asyncio.wait_for(session.close(), 20)

    await asyncio.wait_for(session.suggestion(), 5)
    assert len(small.asked) == 1 and host.suggestions == []


async def test_the_offline_model_guesses_nothing(project: Path) -> None:
    host = Host()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    try:
        await session.prompt(say("hello"))
        await session.suggestion()
        assert host.suggestions == []
    finally:
        await session.close()


# ------------------------------------------------------------------ /suggest --


async def test_suggest_chooses_the_model_and_later_sessions_keep_it(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answering(monkeypatch, text("Done. Want me to run the tests?"))
    small = Small("yes, run them")
    monkeypatch.setattr(suggest, "_build", lambda name, settings: small)
    host = Host()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    try:
        # Nothing guesses before a model is chosen, and nothing is asked.
        await session.prompt(say("fix the parser"))
        await session.suggestion()
        assert host.suggestions == [] and small.asked == []
        assert session.status()["promptSuggestions"] == "off: choose a model with /suggest"
        assert session.suggestion_model() == suggest.OFF

        await session.prompt(say("/suggest demo:guess"))
        assert host.notices[-1][1] == "Suggestions by demo:guess"
        # Choosing says what it costs.
        assert suggest.disclaimer(session.settings) in host.notices[-1][2]
        assert session.suggestion_model() == GUESSER

        await session.prompt(say("fix the lexer"))
        await session.suggestion()
        assert host.suggestions == ["yes, run them"]
    finally:
        await session.close()

    host = Host()
    later = await Session.create(cwd=project, host=host, model="demo:coder")
    try:
        assert later.suggestion_model() == GUESSER
        await later.prompt(say("/suggest off"))
        assert host.notices[-1][1] == "Suggestions off"
        await later.prompt(say("fix it again"))
        await later.suggestion()
        assert host.suggestions == [] and suggest.saved() == suggest.OFF
    finally:
        await later.close()


async def test_suggest_alone_says_what_holds_and_what_to_choose(project: Path) -> None:
    host = Host()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    try:
        await session.prompt(say("/suggest"))
        severity, title, detail = host.notices[-1]
        assert (severity, title) == ("info", "Suggestions")
        assert detail.startswith("Off: choose a model with /suggest.")
        assert "/suggest off turns them off" in detail
        assert detail.endswith(suggest.disclaimer(session.settings))
    finally:
        await session.close()


async def test_suggest_refuses_a_model_that_cannot_be_used_or_one_a_file_decides(
    project: Path, administrator: Any
) -> None:
    host = Host()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    try:
        await session.prompt(say("/suggest not-a-model"))
        assert host.notices[-1][1] == "Suggestions were not changed"
        assert suggest.saved() == ""
    finally:
        await session.close()

    (project / ".locus").mkdir()
    (project / ".locus" / "settings.json").write_text(
        json.dumps({"promptSuggestions": {"model": GUESSER}})
    )
    trust(project)
    host = Host()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    try:
        await session.prompt(say("/suggest off"))
        assert host.notices[-1][1] == "Suggestions were not changed"
        assert "settings file" in host.notices[-1][2]
        assert session.suggestion_model() == GUESSER
    finally:
        await session.close()

    administrator({"promptSuggestions": False})
    host = Host()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    try:
        await session.prompt(say("/suggest demo:guess"))
        assert "administrator" in host.notices[-1][2]
        assert session.suggestion_model() == suggest.OFF
    finally:
        await session.close()


async def test_the_picker_offers_off_then_the_models_recommending_none(project: Path) -> None:
    from locus_code.engine import acp_agent, models

    session = await Session.create(cwd=project, host=Host(), model="anthropic:claude-opus-5-5")
    try:
        listed = session.suggestion_choices()
        names = [name for name, _ in listed]
        # Off first, then what /model offers, then the provider's small models.
        offered = [m for m in models.choices(session.model, session.settings) if "demo" not in m]
        assert names[: len(offered) + 1] == [suggest.OFF, *offered]
        assert "anthropic:claude-haiku-5-5" in names
        assert not any("recommend" in about.lower() for _, about in listed)
        about = dict(listed)
        assert about["anthropic:claude-opus-5-5"].startswith("the model of this session")
        assert about["anthropic:claude-haiku-5-5"].startswith("small model")

        option = next(o for o in acp_agent.config_options(session) if o.id == "suggestions")
        # Nobody chose: the small model that guesses is the one marked.
        assert option.current_value == "anthropic:claude-haiku-5-5"
        assert [o.value for o in option.options] == names
        # What choosing costs goes with the list.
        assert option.description == suggest.disclaimer(session.settings)
    finally:
        await session.close()


async def test_on_oci_the_small_models_are_in_the_list_and_marked_small(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from locus_code.engine import models

    # A model is built when the session opens; this one makes no request.
    monkeypatch.setattr(models, "build_model", lambda *args, **kwargs: DemoModel())
    session = await Session.create(
        cwd=project,
        host=Host(),
        model="oci:openai.gpt-5.5",
        settings=Settings(providers={"oci": {"profile": "SAMPLE", "region": "us-chicago-1"}}),
    )
    try:
        small = suggest.small_models(session.model, session.settings)
        assert small, "the OCI provider has small models"
        about = dict(session.suggestion_choices())
        # Every one, the person chooses: none is left out or recommended.
        for name in small:
            assert about[name].startswith("small model")
    finally:
        await session.close()


async def test_a_model_chosen_outside_the_list_is_in_it(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    suggest.save("openrouter:some/model")
    session = await Session.create(cwd=project, host=Host(), model="demo:coder")
    try:
        names = [name for name, _ in session.suggestion_choices()]
        assert names[:2] == [suggest.OFF, "openrouter:some/model"]
        assert session.suggestion_model() == "openrouter:some/model"
    finally:
        await session.close()


# ------------------------------------------------------- examples from git --


def git(cwd: Path, *args: str) -> None:
    import subprocess

    subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@example.com", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


def test_the_examples_name_what_the_person_has_been_working_on(project: Path) -> None:
    assert suggest.examples(project) == []  # not a repository: the client's own

    # The history and the changes are read in a folder the person has trusted.
    trust(project)
    git(project, "init", "-q", "-b", "main")
    (project / "src" / "parser.py").write_text("def parse(): ...\n")
    (project / "src" / "lexer.py").write_text("def lex(): ...\n")
    (project / "package-lock.json").write_text("{}\n")
    git(project, "add", ".")
    git(project, "commit", "-q", "-m", "first")
    for n in range(3):
        (project / "src" / "parser.py").write_text(f"def parse(): return {n}\n")
        (project / "package-lock.json").write_text(f'{{"n": {n}}}\n')
        git(project, "commit", "-qam", f"parser {n}")
    # The file changed most often lately; not the lock file that changed with it.
    found = suggest.examples(project)
    assert found[0] == "explain how src/parser.py works"
    assert found[1].startswith("add tests for src/") and found[1] != "add tests for src/parser.py"

    (project / "src" / "lexer.py").write_text("def lex(): return 1\n")
    found = suggest.examples(project)
    assert found[0] == "review my changes to src/lexer.py"
    assert not any("package-lock" in e for e in found)

    (project / "src" / "calc.py").write_text("def add(a, b):\n    return b + a\n")
    git(project, "checkout", "-q", "-b", "fix-parser")
    found = suggest.examples(project)
    assert found[:2] == ["review my uncommitted changes", "summarize what this branch changes"]
    assert len(found) <= suggest.EXAMPLES


def test_the_examples_name_files_from_the_sessions_folder(project: Path) -> None:
    trust(project)
    git(project, "init", "-q", "-b", "main")
    git(project, "add", ".")
    git(project, "commit", "-q", "-m", "first")
    (project / "src" / "calc.py").write_text("def add(a, b):\n    return a + b + 0\n")

    assert suggest.examples(project / "src")[0] == "review my changes to calc.py"


async def test_the_status_carries_the_examples_once_read(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    read: list[Path] = []

    def examples(cwd: Path, *, trusted: bool | None = None) -> list[str]:
        read.append(cwd)
        return ["review my changes to src/calc.py"]

    monkeypatch.setattr(suggest, "examples", examples)
    session = await Session.create(cwd=project, host=Host(), model="demo:coder")
    try:
        assert session.status()["examples"] == ["review my changes to src/calc.py"]
        session.status()
        assert read == [project.resolve()]
    finally:
        await session.close()


# --------------------------------------------------------------- fewer guesses --


def test_a_guess_is_used_when_the_message_starts_with_it() -> None:
    made, _ = suggester(Small("x"))
    made.offered = "Run the tests"
    assert made.answered("run  the tests, and the linter") is False
    assert (made.used, made.unused) == (1, 0)
    made.offered = "run the tests"
    made.answered("commit this")
    assert (made.used, made.unused) == (1, 1)
    # A command counts neither way, and with no guess shown nothing is counted.
    made.offered = "run the tests"
    made.answered("/compact")
    made.answered("anything")
    assert (made.used, made.unused) == (1, 1)


def test_unused_guesses_make_them_fewer_until_one_is_used() -> None:
    made, _ = suggester(Small("x"))
    told = []
    for _ in range(suggest.FEWER_AFTER):
        assert made.wanted()
        made.offered = "run the tests"
        told.append(made.answered("something else"))
    # Told once, as it happens.
    assert told == [False] * (suggest.FEWER_AFTER - 1) + [True]
    assert made.fewer
    assert [made.wanted() for _ in range(6)] == [False, False, True, False, False, True]
    made.made = 1  # as if one had been made, for the status line
    assert "fewer: 5 unused in a row" in made.status()

    made.offered = "run the tests"
    made.answered("run the tests")
    assert not made.fewer and made.wanted() and made.used == 1


async def test_in_a_session_unused_guesses_make_them_fewer_and_the_person_is_told(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answering(monkeypatch, text("Done."))
    small = Small("run the tests")
    session, host = await opened(project, monkeypatch, small)
    try:
        for n in range(suggest.FEWER_AFTER):
            await session.prompt(say(f"something else {n}"))
            await session.suggestion()
        assert len(small.asked) == suggest.FEWER_AFTER
        await session.prompt(say("and another thing"))
        await session.suggestion()
        assert ("info", "Showing fewer suggestions") in [n[:2] for n in host.notices]
        # The turn after that gets none, nor the next; the third does.
        assert len(small.asked) == suggest.FEWER_AFTER
        await session.prompt(say("more"))
        await session.suggestion()
        assert len(small.asked) == suggest.FEWER_AFTER
        await session.prompt(say("more still"))
        await session.suggestion()
        assert len(small.asked) == suggest.FEWER_AFTER + 1
        assert "fewer: " in session.status()["promptSuggestions"]

        # Using it brings them back.
        await session.prompt(say("run the tests"))
        await session.suggestion()
        assert len(small.asked) == suggest.FEWER_AFTER + 2
        assert ", 1 used ·" in session.status()["promptSuggestions"]
    finally:
        await session.close()
