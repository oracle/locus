# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""How hard a model thinks: the levels, ``/effort``, and where the choice is kept."""

from __future__ import annotations

import io
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import acp
import pytest

from conftest import RecordingHost, say
from locus_code import cli
from locus_code.engine import acp_agent, effort, headless, models
from locus_code.engine import settings as settings_mod
from locus_code.engine import tools as tools_mod
from locus_code.engine.session import Session
from locus_code.engine.settings import Settings, trust
from locus_code.engine.store import SessionStore
from locus_code.engine.views import TurnResult

KEY = "-".join(["made", "up", "key"])
OPUS = "anthropic:claude-opus-5-5"
ALL = ("low", "medium", "high", "xhigh", "max")

# What the service answered when it was sent a level it does not take.
REFUSED_CHAT = (
    "Error code: 400 - {'code': '400', 'message': '{\\n \"error\": {\\n \"message\": "
    "\"Unsupported value: \\'reasoning_effort\\' does not support \\'max\\' with this model. "
    "Supported values are: \\'none\\', \\'low\\', \\'medium\\', \\'high\\', and \\'xhigh\\'.\""
)
REFUSED_RESPONSES = (
    "OCI Responses returned 400: Unsupported value: 'minimal' is not supported with the "
    "'gpt-6-sol' model. Supported values are: 'none', 'low', 'medium', 'high', 'xhigh', and 'max'."
)
REFUSED_OPEN = (
    "1 validation error: {'type': 'literal_error', 'loc': 'body.reasoning_effort', 'msg': "
    "\"Input should be 'none', 'minimal', 'low', 'medium' or 'high'\"}"
)


# ------------------------------------------------------------- the tables --


@pytest.mark.parametrize(
    ("kind", "model", "takes"),
    [
        ("anthropic", "claude-opus-5-5", ALL),
        ("anthropic", "claude-haiku-5-5", ALL),
        ("anthropic", "claude-fable-5-2", ALL),
        ("anthropic", "claude-opus-4-7", ALL),
        ("anthropic", "claude-sonnet-4-6", ("low", "medium", "high", "max")),
        ("anthropic", "claude-haiku-4-5", ()),
        ("anthropic", "claude-3-7-sonnet-latest", ()),
        # As the OCI service answered, model by model.
        ("oci", "openai.gpt-6.3-astra", ALL),
        ("oci", "openai.gpt-6-sol", ALL),
        ("oci", "openai.gpt-5.6-luna", ALL),
        ("oci", "openai.gpt-5.3-codex", ALL),
        ("oci", "openai.gpt-5.5-pro", ALL),
        ("oci", "openai.gpt-5.5", ALL[:4]),
        ("oci", "openai.gpt-5.4", ALL[:4]),
        ("oci", "openai.gpt-5.2", ALL[:4]),
        ("oci", "openai.gpt-5.1", ALL[:3]),
        ("oci", "openai.gpt-5-mini", ALL[:3]),
        ("oci", "openai.gpt-4.1", ()),
        ("oci", "openai.gpt-oss-120b", ()),
        ("oci", "google.gemini-2.5-flash", ()),
        ("oci", "meta.llama-3.3-70b-instruct", ()),
        ("oci", "cohere.command-a-03-2025", ()),
        # The same models reached another way.
        ("openai", "gpt-6-sol", ALL),
        ("openai", "gpt-5.2", ALL[:4]),
        ("openai", "o3", ALL[:3]),
        ("openai", "gpt-4o", ()),
        ("openrouter", "openai/gpt-5.2", ALL[:4]),
        ("openrouter", "anthropic/claude-opus-5-5", ()),
        ("openai-compatible", "gpt-5.4", ALL[:4]),
        ("openai-compatible", "a-model-of-our-own", ()),
        ("demo", "coder", ()),
    ],
)
def test_the_levels_a_model_takes(kind: str, model: str, takes: tuple[str, ...]) -> None:
    assert effort.levels(kind, model) == takes


@pytest.mark.parametrize(
    ("kind", "model", "level"),
    [
        ("anthropic", "claude-opus-5-5", "medium"),
        ("anthropic", "claude-sonnet-5-5", "medium"),
        ("anthropic", "claude-haiku-5-5", "medium"),
        ("anthropic", "claude-opus-4-7", "xhigh"),
        ("anthropic", "claude-fable-5-2", "high"),
        ("anthropic", "claude-opus-5", "high"),
        ("anthropic", "claude-sonnet-4-6", "high"),
        ("anthropic", "claude-haiku-4-5", None),
        # Nothing is sent, and the provider's own default applies.
        ("oci", "openai.gpt-6-sol", None),
        ("openai", "gpt-5.2", None),
    ],
)
def test_the_level_a_model_runs_at_when_nobody_chose(
    kind: str, model: str, level: str | None
) -> None:
    assert effort.usual(kind, model) == level
    assert effort.held(kind, model, None) == level
    assert effort.held(kind, model, "default") == level


@pytest.mark.parametrize(
    ("kind", "model", "wanted", "sent"),
    [
        ("anthropic", "claude-opus-5-5", "max", "max"),
        ("anthropic", "claude-opus-5-5", "XHigh ", "xhigh"),
        ("anthropic", "claude-sonnet-4-6", "xhigh", "high"),
        ("anthropic", "claude-haiku-4-5", "high", None),
        ("oci", "openai.gpt-5.2", "max", "xhigh"),
        ("oci", "openai.gpt-5.1", "max", "high"),
        ("oci", "openai.gpt-5.1", "xhigh", "high"),
        ("oci", "openai.gpt-5.1", "low", "low"),
        ("oci", "openai.gpt-6-sol", "max", "max"),
        ("oci", "openai.gpt-4.1", "high", None),
        # A word that is not a level is no choice at all.
        ("oci", "openai.gpt-6-sol", "loud", None),
        ("anthropic", "claude-opus-5-5", "loud", "medium"),
    ],
)
def test_a_level_the_model_does_not_take_runs_as_the_highest_below_it(
    kind: str, model: str, wanted: str, sent: str | None
) -> None:
    assert effort.held(kind, model, wanted) == sent


def test_what_the_provider_said_it_takes_overrides_the_table() -> None:
    assert effort.held("oci", "openai.gpt-9", "max") == "max"
    assert effort.held("oci", "openai.gpt-9", "max", taken=("low", "medium")) == "medium"
    assert effort.held("oci", "openai.gpt-9", "low", taken=("medium", "high")) == "medium"
    assert effort.held("oci", "openai.gpt-9", "high", taken=()) is None


@pytest.mark.parametrize(
    ("error", "takes"),
    [
        (REFUSED_CHAT, ALL[:4]),
        (REFUSED_RESPONSES, ALL),
        (REFUSED_OPEN, ALL[:3]),
        ("Error code: 401 - invalid x-api-key", None),
        ("Supported values are: 'json_object' and 'text'.", None),
        ("reasoning_effort is not allowed here", None),
    ],
)
def test_the_levels_are_read_from_a_refusal(error: str, takes: tuple[str, ...] | None) -> None:
    assert effort.refused(error) == takes


@pytest.mark.parametrize(
    ("said", "level"),
    [
        ("high", "high"),
        (" MAX ", "max"),
        ("default", "default"),
        ("auto", "default"),
        ("", None),
        ("minimal", None),
        (None, None),
    ],
)
def test_the_words_for_a_level(said: Any, level: str | None) -> None:
    assert effort.word(said) == level


# ------------------------------------------------- kept between sessions --


def test_a_choice_is_kept_by_model_and_forgotten(home: Path) -> None:
    assert effort.saved(OPUS) is None

    path = effort.save(OPUS, "high")
    effort.save("oci:openai.gpt-6-sol", "max")

    assert path == home / "preferences.json"
    assert effort.saved(OPUS) == "high" and effort.saved("oci:openai.gpt-6-sol") == "max"
    assert effort.saved("anthropic:claude-haiku-5-5") is None

    effort.save(OPUS, None)
    assert effort.saved(OPUS) is None
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "effort": {"oci:openai.gpt-6-sol": "max"}
    }


def test_a_file_that_cannot_be_read_keeps_nothing_and_is_written_over(home: Path) -> None:
    (home / "preferences.json").write_text("{not json", encoding="utf-8")
    assert effort.saved(OPUS) is None

    effort.save(OPUS, "low")

    assert effort.saved(OPUS) == "low"


def test_what_else_the_file_holds_is_left_alone(home: Path) -> None:
    (home / "preferences.json").write_text(
        json.dumps({"other": 1, "effort": {OPUS: "loud"}}), encoding="utf-8"
    )
    assert effort.saved(OPUS) is None, "a word that is not a level is no choice"

    effort.save("openai:gpt-5.2", "xhigh")

    kept = json.loads((home / "preferences.json").read_text(encoding="utf-8"))
    assert kept["other"] == 1 and kept["effort"]["openai:gpt-5.2"] == "xhigh"


# -------------------------------------------------- what the model is sent --


def signed_in(**providers: dict[str, Any]) -> Settings:
    return Settings(providers=providers)


def test_claude_is_built_with_the_level() -> None:
    settings = signed_in(anthropic={"api_key": KEY})

    assert models.build_model(OPUS, settings).effort == "medium"
    assert models.build_model(OPUS, settings, effort="max").effort == "max"
    settings.reasoning["effort"] = "low"
    assert models.build_model(OPUS, settings).effort == "low"
    assert models.build_model(OPUS, settings, effort="default").effort == "medium"
    assert models.build_model(OPUS, settings, effort="xhigh").effort == "xhigh"


def test_an_oci_model_is_built_with_the_level() -> None:
    settings = Settings()

    assert "reasoning_effort" not in models.provider_kwargs("oci:openai.gpt-6-sol", settings)
    sent = models.provider_kwargs("oci:openai.gpt-6-sol", settings, effort="max")
    assert sent["reasoning_effort"] == "max" and sent["transport"] == "responses"
    assert models.provider_kwargs("oci:openai.gpt-5.2", settings, "max")["reasoning_effort"] == (
        "xhigh"
    )
    taken = ("low", "medium")
    assert models.provider_kwargs("oci:openai.gpt-5.2", settings, "max", taken)[
        "reasoning_effort"
    ] == ("medium")
    # A model without the setting is sent none, whatever was asked for.
    assert "reasoning_effort" not in models.provider_kwargs("oci:openai.gpt-4.1", settings, "high")
    assert "reasoning_effort" not in models.provider_kwargs(
        "oci:google.gemini-2.5-flash", settings, "high"
    )
    settings.reasoning["effort"] = "low"
    assert models.provider_kwargs("oci:openai.gpt-6-sol", settings)["reasoning_effort"] == "low"


def test_an_openai_model_carries_the_level_in_each_request() -> None:
    settings = signed_in(openai={"api_key": KEY})

    assert not models.build_model("openai:gpt-5.2", settings).config.extra_body
    chat = models.build_model("openai:gpt-5.2", settings, effort="max")
    assert chat.config.extra_body == {"reasoning_effort": "xhigh"}
    # The newest families are reached on the other API, which names it differently.
    responses = models.build_model("openai:gpt-6-sol", settings, effort="high")
    assert responses.config.extra_body == {"reasoning": {"effort": "high"}}
    assert not models.build_model("openai:gpt-4o", settings, effort="high").config.extra_body


def test_what_the_settings_already_send_is_kept() -> None:
    settings = signed_in(openai={"api_key": KEY, "extra_body": {"service_tier": "flex"}})

    built = models.build_model("openai:gpt-5.2", settings, effort="low")

    assert built.config.extra_body == {"service_tier": "flex", "reasoning_effort": "low"}


# ------------------------------------------------------------ in a session --


@pytest.fixture
def claude_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)


async def on_opus(project: Path, host: RecordingHost, **more: Any) -> Session:
    return await Session.create(cwd=project, host=host, model=OPUS, **more)


def user_settings(home: Path, **data: Any) -> None:
    (home / "settings.json").write_text(json.dumps(data), encoding="utf-8")


async def test_without_a_choice_the_model_runs_at_its_usual_level(
    project: Path, host: RecordingHost, claude_key: None
) -> None:
    session = await on_opus(project, host)

    assert session.effort_wanted() == ("default", "default")
    assert session.effort_held() == "medium" and session.status()["effort"] == "medium"
    await session.prompt(say("/effort"))
    title, said = host.notices[-1][1:]
    assert title == "Effort"
    assert said.startswith(f"Effort is medium: what {OPUS} usually runs at.")
    assert f"{OPUS} takes low, medium, high, xhigh, max." in said
    assert "Change it with /effort <level>, or /effort default." in said
    await session.close()


async def test_a_choice_holds_and_is_kept_for_the_next_session(
    home: Path, project: Path, host: RecordingHost, claude_key: None
) -> None:
    session = await on_opus(project, host)

    await session.prompt(say("/effort high"))

    assert host.notices[-1][1:] == (
        "Effort is now high",
        f"It is kept for later sessions on {OPUS}.",
    )
    assert session.effort_held() == "high" and session.meta.effort == "high"
    assert session.agent.config.model.effort == "high", "the model was built again with it"
    assert host.models[-1] == OPUS, "the interface is told its choices changed"
    await session.close()

    later = await on_opus(project, RecordingHost())
    assert later.effort_wanted() == ("high", "saved") and later.effort_held() == "high"
    assert later.meta.effort == "", "it was not chosen in this one"
    await later.prompt(say("/effort status"))
    assert f"your last choice for {OPUS}" in later.host.notices[-1][2]  # type: ignore[attr-defined]
    # Another model has a choice of its own, or none.
    await later.set_model("anthropic:claude-haiku-5-5")
    assert later.effort_wanted() == ("default", "default") and later.effort_held() == "medium"
    await later.close()


async def test_the_costliest_level_holds_for_one_session(
    project: Path, host: RecordingHost, claude_key: None
) -> None:
    session = await on_opus(project, host)

    await session.prompt(say("/effort max"))

    assert host.notices[-1][1:] == (
        "Effort is now max",
        "max holds for this session only: it is not kept for later ones.",
    )
    assert session.effort_held() == "max" and effort.saved(OPUS) is None
    await session.close()
    later = await on_opus(project, RecordingHost())
    assert later.effort_held() == "medium"
    await later.close()


async def test_default_forgets_the_choice(
    home: Path, project: Path, host: RecordingHost, claude_key: None
) -> None:
    user_settings(home, reasoning={"effort": "low"})
    session = await on_opus(project, host)
    assert session.effort_wanted() == ("low", "settings")
    await session.prompt(say("/effort xhigh"))
    assert session.effort_wanted() == ("xhigh", "session") and effort.saved(OPUS) == "xhigh"

    await session.prompt(say("/effort default"))

    assert effort.saved(OPUS) is None and session.meta.effort == ""
    assert session.effort_wanted() == ("low", "settings"), "what the settings say is left"
    assert host.notices[-1][1:] == ("Effort is low", "Effort is low: from the settings.")
    await session.close()


async def test_a_word_that_is_not_a_level_changes_nothing(
    project: Path, host: RecordingHost, claude_key: None
) -> None:
    session = await on_opus(project, host)

    await session.prompt(say("/effort loud"))

    severity, title, said = host.notices[-1]
    assert (severity, title) == ("warning", "Effort was not changed")
    assert said == (
        "loud is not an effort level. Choose one of low, medium, high, xhigh, max, or default."
    )
    assert session.effort_held() == "medium" and effort.saved(OPUS) is None
    await session.close()


async def test_a_level_above_what_the_model_takes_says_what_it_runs_at(
    project: Path, host: RecordingHost, claude_key: None
) -> None:
    session = await Session.create(cwd=project, host=host, model="anthropic:claude-sonnet-4-6")

    await session.prompt(say("/effort xhigh"))

    title, said = host.notices[-1][1:]
    assert title == "Effort is now high"
    assert said.startswith(
        "xhigh is more than anthropic:claude-sonnet-4-6 takes, so it runs at high."
    )
    await session.prompt(say("/effort"))
    assert "xhigh was asked for, and high is the nearest" in host.notices[-1][2]
    await session.close()


async def test_on_a_model_without_the_setting_the_choice_waits(
    project: Path, host: RecordingHost, claude_key: None
) -> None:
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    await session.prompt(say("/effort high"))

    title, said = host.notices[-1][1:]
    assert title == "demo:coder has no effort setting"
    assert "high holds for this session, on a model that has the setting." in said
    assert session.status()["effort"] is None
    assert effort.saved("demo:coder") is None, "nothing is kept for a model without it"
    await session.set_model(OPUS)
    assert session.effort_held() == "high", "it holds on the next model of the session"
    await session.close()


async def test_a_run_can_be_started_at_a_level(
    project: Path, host: RecordingHost, claude_key: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    effort.save(OPUS, "low")
    session = await on_opus(project, host, effort="xhigh")
    assert session.effort_wanted() == ("xhigh", "session")
    assert effort.saved(OPUS) == "low", "a flag is for the run, and keeps nothing"
    await session.close()

    monkeypatch.setenv("LOCUS_CODE_EFFORT", "high")
    by_environment = await on_opus(project, RecordingHost())
    assert by_environment.effort_wanted() == ("high", "session")
    flag_first = await on_opus(project, RecordingHost(), effort="max")
    assert flag_first.effort_wanted() == ("max", "session")
    await by_environment.close()
    await flag_first.close()
    monkeypatch.setenv("LOCUS_CODE_EFFORT", "loud")
    ignored = await on_opus(project, RecordingHost())
    assert ignored.effort_wanted() == ("low", "saved")
    await ignored.close()


async def test_a_session_opened_again_is_at_the_level_it_was_left_at(
    project: Path, host: RecordingHost, claude_key: None
) -> None:
    session = await on_opus(project, host)
    await session.prompt(say("/effort max"))
    session_id = session.id
    await session.close()

    store = SessionStore(project.resolve(), session_id)
    again = await Session.open(store=store, host=RecordingHost())
    assert again.effort_wanted() == ("max", "session")
    await again.close()
    other = await Session.open(store=store, host=RecordingHost(), effort="low")
    assert other.effort_wanted() == ("low", "session"), "unless the run names another"
    await other.close()


async def test_the_administrators_level_cannot_be_changed(
    project: Path,
    host: RecordingHost,
    claude_key: None,
    administrator: Callable[[Any], Path],
) -> None:
    path = administrator({"reasoning": {"effort": "low"}})
    effort.save(OPUS, "max")
    session = await on_opus(project, host, effort="xhigh")
    assert session.effort_wanted() == ("low", "administrator") and session.effort_held() == "low"

    await session.prompt(say("/effort high"))

    severity, title, said = host.notices[-1]
    assert (severity, title) == ("warning", "Effort was not changed")
    assert said == (
        f"The effort level is set by your administrator ({path}) and cannot be changed here."
    )
    assert session.effort_held() == "low"
    await session.prompt(say("/effort"))
    shown = host.notices[-1][2]
    assert f"set by your administrator ({path})" in shown and "Change it with" not in shown
    await session.close()


async def test_an_administrator_who_says_nothing_about_it_leaves_the_choice(
    project: Path,
    host: RecordingHost,
    claude_key: None,
    administrator: Callable[[Any], Path],
) -> None:
    administrator({"reasoning": {"show": True}, "sandbox": False})
    session = await on_opus(project, host)

    await session.prompt(say("/effort high"))

    assert session.effort_held() == "high"
    await session.close()


async def test_a_refused_level_is_brought_down_to_one_the_model_takes(
    project: Path, host: RecordingHost, claude_key: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = await on_opus(project, host, effort="max")
    # A model newer than the tables, on a provider that says what it takes.
    built: list[tuple[Any, ...]] = []
    monkeypatch.setattr(session.meta, "model", "oci:openai.gpt-9-nova")
    monkeypatch.setattr(session, "_build", lambda: built.append(("built",)))
    assert session.effort_held() == "max"

    said = await session._effort_refused(REFUSED_CHAT)

    assert said == (
        "oci:openai.gpt-9-nova does not take effort max: it takes low, medium, high, xhigh. "
        "Effort is now xhigh. Send your message again."
    )
    assert session.effort_held() == "xhigh" and session.effort_levels() == ALL[:4]
    assert built == [("built",)] and host.models[-1] == "oci:openai.gpt-9-nova"
    # Told once: the level it is at now is one the provider takes.
    assert await session._effort_refused(REFUSED_CHAT) == ""
    assert await session._effort_refused("Error code: 401 - invalid x-api-key") == ""
    monkeypatch.undo()
    await session.close()


async def test_a_turn_the_provider_refused_for_its_level_says_what_to_do(
    project: Path, host: RecordingHost, claude_key: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = await on_opus(project, host, effort="max")

    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError(REFUSED_OPEN)

    monkeypatch.setattr(type(session.agent), "run", refuse)

    result = await session.prompt(say("hello"))

    assert result.error is not None
    assert result.error.startswith(
        f"{OPUS} does not take effort max: it takes low, medium, high. Effort is now high. "
        "Send your message again."
    )
    assert session.effort_held() == "high"
    await session.close()


# ------------------------------------------------------------ on the wire --


async def test_the_interface_is_offered_the_levels_of_the_model(
    project: Path, host: RecordingHost, claude_key: None
) -> None:
    session = await on_opus(project, host)

    offered = {option.id: option for option in acp_agent.config_options(session)}

    assert list(offered) == ["model", "effort", "suggestions"]
    shown = offered["effort"]
    assert (shown.category, shown.current_value) == ("thought_level", "medium")
    assert [choice.value for choice in shown.options] == [*ALL, "default"]
    assert all(choice.description for choice in shown.options)
    await session.set_model("demo:coder")
    assert [o.id for o in acp_agent.config_options(session)] == ["model", "suggestions"]
    await session.close()


async def test_the_interface_changes_the_level(
    project: Path, host: RecordingHost, claude_key: None
) -> None:
    session = await on_opus(project, host)
    agent = acp_agent.LocusCodeAgent()
    agent.sessions[session.id] = session

    answer = await agent.set_config_option("effort", session.id, "xhigh")

    chosen = {option.id: option.current_value for option in answer.config_options}
    assert chosen == {"model": OPUS, "effort": "xhigh", "suggestions": "anthropic:claude-haiku-5-5"}
    assert session.effort_held() == "xhigh" and effort.saved(OPUS) == "xhigh"
    # A level picked from a list is answered as one typed after /effort is.
    assert host.notices[-1][1:] == (
        "Effort is now xhigh",
        f"It is kept for later sessions on {OPUS}.",
    )
    with pytest.raises(acp.RequestError) as refused:
        await agent.set_config_option("effort", session.id, "loud")
    assert "loud is not an effort level" in str(refused.value.data)
    assert session.effort_held() == "xhigh"
    await session.close()


async def test_sessions_of_a_run_start_at_the_level_of_its_command_line(
    project: Path, claude_key: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    made: list[dict[str, Any]] = []

    async def create(**kwargs: Any) -> Any:
        made.append(kwargs)
        raise models.ModelError("stop here")

    monkeypatch.setattr(Session, "create", create)
    agent = acp_agent.LocusCodeAgent(model=OPUS, effort="high")

    with pytest.raises(acp.RequestError) as stopped:
        await agent.new_session(str(project))
    assert "stop here" in str(stopped.value.data)

    assert made[0]["effort"] == "high" and made[0]["model"] == OPUS


def test_the_engine_for_an_editor_is_started_at_the_level_of_its_command_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started: list[dict[str, Any]] = []

    async def serve(**given: Any) -> int:
        started.append(given)
        return 0

    monkeypatch.setattr(acp_agent, "serve", serve)

    assert cli.main(["acp", "--model", OPUS, "--mode", "plan", "--effort", "high"]) == 0
    assert cli.main(["acp"]) == 0
    assert started == [
        {"model": OPUS, "mode": "plan", "effort": "high"},
        {"model": None, "mode": None, "effort": None},
    ]


def test_the_command_line_takes_the_level() -> None:
    args = cli.build_parser().parse_args(["--effort", "xhigh", "-p", "hello"])
    assert args.effort == "xhigh"
    assert cli.engine_command("demo:coder", None, "max")[-2:] == ["--effort", "max"]
    assert "--effort" not in cli.engine_command("demo:coder", None)
    assert cli.EFFORT_LEVELS == effort.LEVELS
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["--effort", "loud"])


def test_the_level_of_the_command_line_reaches_the_session_of_one_prompt(
    project: Path,
    claude_key: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    made: list[dict[str, Any]] = []

    async def create(**kwargs: Any) -> Any:
        made.append(kwargs)
        raise models.ModelError("stop here")

    monkeypatch.setattr(Session, "create", create)
    monkeypatch.chdir(project)
    monkeypatch.setattr("sys.stdin", io.StringIO(""))

    assert cli.main(["-p", "hello", "-m", OPUS, "--effort", "high"]) == 2
    assert capsys.readouterr().err == "locus: stop here\n"
    assert (made[0]["model"], made[0]["effort"]) == (OPUS, "high")

    assert cli.main(["-p", "hello", "-m", OPUS]) == 2
    assert made[1]["effort"] is None, "left out, the settings and the model decide"


async def test_a_run_without_the_interface_reports_the_level_it_ran_at(
    project: Path, host: RecordingHost, claude_key: None
) -> None:
    done = TurnResult(stop_reason="end_turn")
    session = await on_opus(project, host, effort="max")
    assert headless.result_object(session, done)["effort"] == "max"
    await session.set_model("demo:coder")
    assert "effort" not in headless.result_object(session, done), "this model has no setting"
    await session.close()


# ---------------------------------------------------------------- subagents --

HAIKU = "anthropic:claude-haiku-5-5"


def agent_file(project: Path, name: str, **keys: str) -> Path:
    """An agent file in the project: ``keys`` are the lines of its front matter."""
    folder = project / ".locus" / "agents"
    folder.mkdir(parents=True, exist_ok=True)
    lines = [
        f"name: {name}",
        "description: Checks a change.",
        *(f"{k}: {v}" for k, v in keys.items()),
    ]
    path = folder / f"{name}.md"
    path.write_text("---\n" + "\n".join(lines) + "\n---\nYou check code.\n", encoding="utf-8")
    return path


def spec_named(session: Session, name: str) -> Any:
    """The subagent type ``name`` as the session's task tools were given it."""
    specs = tools_mod.subagent_specs(session.cwd, [], trusted=session.settings.trusted)
    return session._wired(next(spec for spec in specs if spec.name == name))


async def test_a_subagent_on_another_model_runs_at_the_sessions_level(
    project: Path, host: RecordingHost, claude_key: None
) -> None:
    session = await on_opus(project, host)

    assert session._child_model(HAIKU).effort == "medium", "what Haiku 5.5 usually runs at"
    await session.set_effort("low")
    assert session._child_model(HAIKU).effort == "low"
    # A level its model does not take comes down to the nearest one, as for the session.
    await session.set_effort("xhigh")
    assert session._child_model("anthropic:claude-sonnet-4-6").effort == "high"
    await session.close()


async def test_a_subagent_on_another_model_runs_at_the_level_last_chosen_for_it(
    project: Path, host: RecordingHost, claude_key: None
) -> None:
    effort.save(HAIKU, "high")
    session = await on_opus(project, host)

    assert session.effort_held() == "medium" and session._child_model(HAIKU).effort == "high"
    await session.close()


async def test_an_agent_file_names_the_level_of_its_subagent(
    project: Path, host: RecordingHost, claude_key: None
) -> None:
    agent_file(project, "checker", effort="high")
    agent_file(project, "scout", effort="low", model=HAIKU)
    trust(project)
    session = await on_opus(project, host, effort="max")

    checker, scout = spec_named(session, "checker"), spec_named(session, "scout")
    # Without a model of its own it runs on the session's, at its own level.
    built = session._child_model(checker.model)
    assert (built.config.model, built.effort) == ("claude-opus-5-5", "high")
    built = session._child_model(scout.model)
    assert (built.config.model, built.effort) == ("claude-haiku-5-5", "low")
    assert session.effort_held() == "max", "the session keeps its own level"
    listing = next(t for t in session.agent.config.tools if t.name == "list_agents")
    listed = await listing.execute()
    assert "  effort: high" in str(listed) and "\x00" not in str(listed)
    await session.close()


async def test_the_level_of_an_agent_file_reaches_the_subagent_that_runs(
    project: Path, host: RecordingHost, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent_file(project, "checker", effort="xhigh")
    trust(project)
    built: list[tuple[str, str | None]] = []
    real = models.build_model

    def build(name: str, settings: Settings, effort: str | None = None, **more: Any) -> Any:
        built.append((name, effort))
        return real(name, settings, effort=effort, **more)

    monkeypatch.setattr(models, "build_model", build)
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    built.clear()

    await session.prompt(
        say(
            "json "
            + json.dumps(
                {
                    "tool": "task",
                    "args": {
                        "description": "Check",
                        "prompt": "read README.md",
                        "subagent_type": "checker",
                    },
                }
            )
        )
    )

    assert built == [("demo:coder", "xhigh")]
    assert host.by_tool("task")[0].status == "completed"
    await session.close()


async def test_the_administrators_level_holds_for_subagents_too(
    project: Path,
    host: RecordingHost,
    claude_key: None,
    administrator: Callable[[Any], Path],
) -> None:
    administrator({"reasoning": {"effort": "low"}})
    agent_file(project, "checker", effort="max")
    trust(project)
    session = await on_opus(project, host)

    assert session._child_model(spec_named(session, "checker").model).effort == "low"
    await session.close()


async def test_an_untrusted_folder_cannot_choose_a_subagents_level(
    project: Path, host: RecordingHost, claude_key: None
) -> None:
    agent_file(project, "checker", effort="max")
    session = await on_opus(project, host)

    assert ".locus/agents: the effort level of 1 subagent(s)" in session.settings.withheld
    assert spec_named(session, "checker").model is None, "it runs as the session does"
    await session.close()


async def test_a_level_that_is_not_one_is_said_and_left_out(
    project: Path, host: RecordingHost, claude_key: None
) -> None:
    path = agent_file(project, "checker", effort="loud")
    trust(project)
    session = await on_opus(project, host)

    assert any(
        f"{path}: effort 'loud' is not one of low, medium, high, xhigh, max" in problem
        for problem in session.problems
    )
    assert spec_named(session, "checker").model is None
    await session.close()


def test_the_settings_module_is_where_the_file_lives(home: Path) -> None:
    assert settings_mod.home() == home
    assert effort.save(OPUS, "low").parent == home
