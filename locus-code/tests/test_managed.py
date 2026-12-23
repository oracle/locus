# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The settings the administrator of a machine enforces."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from locus.testing import text, tool_call

from conftest import RecordingHost, say
from locus_code import cli
from locus_code.engine import acp_agent, media, models, websearch
from locus_code.engine import settings as settings_mod
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.media_wire import MediaError
from locus_code.engine.session import Session
from locus_code.engine.settings import load_settings

Administrator = Callable[[Any], Path]


def user_settings(home: Path, **data: Any) -> None:
    (home / "settings.json").write_text(json.dumps(data), encoding="utf-8")


def project_settings(project: Path, **data: Any) -> None:
    folder = project / ".locus"
    folder.mkdir(exist_ok=True)
    (folder / "settings.json").write_text(json.dumps(data), encoding="utf-8")


async def opened(project: Path, host: RecordingHost, **more: Any) -> Session:
    return await Session.create(cwd=project, host=host, model="demo:coder", **more)


def makes(call: Any, answer: str = "Done.") -> Any:
    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        return call if not results else text(answer)

    return script


# ------------------------------------------------------------ what is read --


def test_a_machine_without_the_file_is_not_managed(project: Path) -> None:
    settings = load_settings(project, trusted=True)

    assert settings.managed is None and settings.managed_error is None
    assert settings.locked == [] and settings.allowed_models is None
    assert settings_mod.managed_summary(settings) is None


def test_an_empty_file_manages_nothing(project: Path, administrator: Administrator) -> None:
    administrator("  \n")

    settings = load_settings(project, trusted=True)

    assert settings.managed is None and settings.managed_error is None


def test_a_setting_the_file_names_is_read_from_it_alone(
    home: Path, project: Path, administrator: Administrator
) -> None:
    user_settings(
        home,
        sandbox={"enabled": False, "excluded": ["docker"], "allowWrite": ["~"], "network": True},
        model="demo:other",
        memory={"enabled": False},
    )
    project_settings(project, sandbox={"allowUnsandboxed": True})
    path = administrator({"sandbox": {"enabled": True, "allowUnsandboxed": False}})

    settings = load_settings(project, trusted=True)

    assert settings.sandbox == {"enabled": True, "allowUnsandboxed": False}
    assert settings.locked == ["sandbox"]
    # What it does not name is as the other files have it.
    assert settings.model == "demo:other" and settings.memory == {"enabled": False}
    assert settings.managed == str(path) and settings.sources[-1] == str(path)


def test_its_rules_are_added_and_its_deny_holds(
    home: Path, project: Path, administrator: Administrator
) -> None:
    user_settings(home, permissions={"allow": ["Bash(npm test)"], "deny": ["Bash(rm *)"]})
    administrator({"permissions": {"deny": ["Bash(curl *)"], "allow": ["Bash(make *)"]}})

    rules = load_settings(project, trusted=True).permissions

    assert rules["deny"] == ["Bash(rm *)", "Bash(curl *)"]
    assert rules["allow"] == ["Bash(npm test)", "Bash(make *)"]


def test_only_its_allow_rules_count_when_it_says_so(
    home: Path, project: Path, administrator: Administrator
) -> None:
    user_settings(home, permissions={"allow": ["Bash(npm test)"], "ask": ["Bash(git push*)"]})
    project_settings(project, permissions={"allow": ["Bash(*)"], "deny": ["Bash(rm *)"]})
    administrator({"permissions": {"managedRulesOnly": True, "allow": ["Bash(make *)"]}})

    settings = load_settings(project, trusted=True)

    assert settings.managed_rules_only is True
    assert settings.permissions["allow"] == ["Bash(make *)"]
    # What restricts is kept, whoever wrote it.
    assert settings.permissions["ask"] == ["Bash(git push*)"]
    assert settings.permissions["deny"] == ["Bash(rm *)"]


def test_it_holds_in_a_folder_that_is_not_trusted(
    project: Path, administrator: Administrator
) -> None:
    project_settings(project, sandbox=False, permissions={"allow": ["Bash(*)"]})
    administrator({"sandbox": True, "permissions": {"deny": ["Bash(curl *)"]}})

    settings = load_settings(project, trusted=False)

    assert settings.sandbox == {"enabled": True}
    assert settings.permissions["deny"] == ["Bash(curl *)"]
    assert settings.permissions["allow"] == []


def test_environment_and_hooks_are_added_and_its_value_wins(
    home: Path, project: Path, administrator: Administrator
) -> None:
    user_settings(home, env={"PROXY": "mine", "EDITOR": "vi"}, hooks={"Stop": [{"command": "a"}]})
    administrator({"env": {"PROXY": "theirs"}, "hooks": {"Stop": [{"command": "b"}]}})

    settings = load_settings(project, trusted=True)

    assert settings.env == {"PROXY": "theirs", "EDITOR": "vi"}
    assert settings.hooks["Stop"] == [{"command": "a"}, {"command": "b"}]
    assert settings.locked == []


def test_it_turns_modes_off(home: Path, project: Path, administrator: Administrator) -> None:
    user_settings(home, defaultMode="auto", permissions={"allowBypass": True})
    administrator({"permissions": {"disableModes": ["auto", "bypass"]}})

    settings = load_settings(project, trusted=True)

    assert settings.disabled_modes == ["auto"]
    assert settings.disable_bypass is True
    assert settings.default_mode == "default", "a default that is turned off is not used"


def test_what_only_it_can_say_is_not_read_from_another_file(home: Path, project: Path) -> None:
    user_settings(
        home,
        allowedModels=["demo:*"],
        permissions={"managedRulesOnly": True, "disableModes": ["plan"], "allow": ["Bash(ls)"]},
    )

    settings = load_settings(project, trusted=True)

    assert settings.allowed_models is None and settings.managed_rules_only is False
    assert settings.disabled_modes == [] and settings.permissions["allow"] == ["Bash(ls)"]
    said = "\n".join(settings.problems)
    for key in ("allowedModels", "permissions.managedRulesOnly", "permissions.disableModes"):
        assert f"{key} is read from the administrator's settings" in said


# ------------------------------------------------------- whole or not at all --


@pytest.mark.parametrize(
    ("written", "says"),
    [
        ("{not json", "not valid JSON"),
        ("[]", "expected a JSON object"),
        ({"permissions": "strict"}, "permissions is not an object"),
        ({"permissions": {"deny": 7}}, "permissions.deny is not a list of rules"),
        ({"allowedModels": "oci:*"}, "allowedModels is a list of model patterns"),
        ({"allowedModels": ["oci:*", ""]}, "allowedModels is a list of model patterns"),
        ({"permissions": {"disableModes": ["default"]}}, "cannot turn off the default mode"),
        ({"permissions": {"disableModes": ["turbo"]}}, "names 'turbo'"),
        ({"permissions": {"managedRulesOnly": "yes"}}, "managedRulesOnly is true or false"),
        ({"defaultMode": "careful"}, "defaultMode 'careful' is not one of"),
        ({"sandbox": "on"}, "sandbox is true, false or a set of options"),
    ],
)
async def test_a_file_that_cannot_be_read_whole_stops_every_session(
    project: Path, host: RecordingHost, administrator: Administrator, written: Any, says: str
) -> None:
    administrator(written)

    settings = load_settings(project, trusted=True)

    assert settings.managed_error is not None and says in settings.managed_error
    assert settings.locked == [], "nothing of a file that is partly wrong is used"
    with pytest.raises(ValueError, match="does not run without them"):
        await opened(project, host)


async def test_a_file_that_breaks_while_a_session_is_open_stops_its_next_turn(
    project: Path, host: RecordingHost, administrator: Administrator
) -> None:
    administrator({"sandbox": False})
    session = await opened(project, host)
    administrator("{broken")
    session.settings = load_settings(project)

    result = await session.prompt(say("go on"))

    assert result.error is not None and "cannot be used" in result.error
    assert host.notices[-1][:2] == ("error", "The administrator's settings cannot be used")
    assert host.text == "", "the model was not called"
    await session.close()


# ------------------------------------------------------------------ models --


@pytest.mark.parametrize(
    ("patterns", "model", "expected"),
    [
        (None, "anything:at-all", True),
        (["oci:*"], "oci:openai.gpt-4.1", True),
        (["oci:*"], "anthropic:claude-opus-5-5", False),
        (["oci"], "oci:openai.gpt-4.1", True),
        (["oci"], "ocix:model", False),
        (["anthropic:claude-opus-*", "oci:openai.gpt-4.1"], "anthropic:claude-opus-5-5", True),
        (["anthropic:claude-opus-*", "oci:openai.gpt-4.1"], "anthropic:claude-haiku-5-5", False),
        (["anthropic:claude-opus-*", "oci:openai.gpt-4.1"], "oci:openai.gpt-4.1", True),
        (["anthropic:claude-opus-*", "oci:openai.gpt-4.1"], "oci:openai.gpt-4.1-mini", False),
        ([], "demo:coder", False),
    ],
)
def test_which_models_the_list_lets_through(
    patterns: list[str] | None, model: str, expected: bool
) -> None:
    settings = settings_mod.Settings(allowed_models=patterns, managed="/etc/x.json")

    assert models.allowed(model, settings) is expected


async def test_a_session_runs_on_a_model_of_the_list_and_cannot_leave_it(
    project: Path, host: RecordingHost, administrator: Administrator
) -> None:
    path = administrator({"allowedModels": ["demo:*"]})
    session = await opened(project, host)

    with pytest.raises(models.ModelError) as refused:
        await session.set_model("openai:gpt-4.1")

    assert "not among the models your administrator allows" in str(refused.value)
    assert str(path) in str(refused.value) and "demo:*" in str(refused.value)
    assert session.meta.model == "demo:coder", "the session stays on the model it had"
    result = await session.prompt(say("hello"))
    assert result.error is None
    await session.close()


async def test_a_session_does_not_start_on_a_model_that_is_not_on_the_list(
    project: Path, host: RecordingHost, administrator: Administrator
) -> None:
    administrator({"allowedModels": ["oci:*"]})

    with pytest.raises(models.ModelError, match="not among the models your administrator allows"):
        await opened(project, host)


def test_the_picker_offers_what_may_be_chosen(
    home: Path, project: Path, administrator: Administrator
) -> None:
    user_settings(home, models=["openai:gpt-4.1", "demo:other"])
    administrator({"allowedModels": ["demo:*"]})
    settings = load_settings(project, trusted=True)

    offered = models.choices("demo:coder", settings)

    assert "demo:other" in offered and "openai:gpt-4.1" not in offered
    assert all(name.startswith("demo:") for name in offered)


def test_the_model_that_searches_the_web_is_held_to_the_list(
    project: Path, administrator: Administrator
) -> None:
    administrator({"allowedModels": ["demo:*"]})
    settings = load_settings(project, trusted=True)

    with pytest.raises(models.ModelError, match="your administrator allows"):
        websearch.WebSearch("openai:gpt-4.1", settings)._build()


def test_who_makes_a_picture_is_held_to_the_list() -> None:
    def key_for(name: str) -> Any:
        return media.Signed("made-up-key") if name == "openai" else None

    assert [route.name for route in media.choices("image", None, key_for)] == ["openai"]

    key_for.allowed = lambda model: model.startswith("oci:")  # type: ignore[attr-defined]
    with pytest.raises(MediaError, match="your administrator allows"):
        media.choices("image", None, key_for)


# ------------------------------------------------------------ in a session --


async def test_a_mode_that_is_turned_off_cannot_be_chosen(
    project: Path, host: RecordingHost, administrator: Administrator
) -> None:
    path = administrator({"permissions": {"disableModes": ["auto", "accept-edits"]}})
    session = await opened(project, host, mode="auto")

    assert session.meta.mode == "default", "asked for at the start, it is not used either"
    with pytest.raises(ValueError, match="turned off by your administrator") as refused:
        await session.set_mode("auto")
    assert str(path) in str(refused.value)
    await session.set_mode("plan")
    assert session.meta.mode == "plan"
    offered = [mode.id for mode in acp_agent.mode_state(session).available_modes]
    assert offered == ["default", "plan"]
    await session.close()


async def test_the_sandbox_it_turned_on_stays_on(
    project: Path, host: RecordingHost, administrator: Administrator
) -> None:
    path = administrator({"sandbox": True})
    session = await opened(project, host)

    await session.prompt(say("/sandbox off"))

    severity, title, detail = host.notices[-1]
    assert (severity, title) == ("warning", "The sandbox stays on")
    assert str(path) in detail
    assert session.shellbox.wanted is True
    await session.close()


async def test_a_sandbox_the_person_turned_on_can_be_switched_off(
    home: Path, project: Path, host: RecordingHost, administrator: Administrator
) -> None:
    user_settings(home, sandbox=True)
    administrator({"permissions": {"deny": ["Bash(curl *)"]}})
    session = await opened(project, host)

    await session.prompt(say("/sandbox off"))

    assert not any(title == "The sandbox stays on" for _, title, _ in host.notices)
    assert session.shellbox.wanted is False
    await session.close()


@pytest.mark.parametrize(("only", "kinds"), [(True, ["allow_once", "reject_once"]), (False, None)])
async def test_an_answer_allows_one_call_when_only_its_rules_count(
    project: Path,
    host: RecordingHost,
    administrator: Administrator,
    monkeypatch: pytest.MonkeyPatch,
    only: bool,
    kinds: list[str] | None,
) -> None:
    administrator({"permissions": {"managedRulesOnly": only}})
    call = tool_call("bash", call_id="b1", arguments={"command": "touch made-here.txt"})
    monkeypatch.setattr(DemoModel, "_script", makes(call))
    session = await opened(project, host)

    await session.prompt(say("make the file"))

    offered = [option.kind for option in host.requests[0].options]
    if kinds is None:
        assert "allow_always" in offered, "without the setting, an answer can last"
    else:
        assert offered == kinds
    assert (project / "made-here.txt").exists()
    await session.close()


async def test_a_file_change_cannot_be_allowed_for_good_where_that_mode_is_off(
    project: Path,
    host: RecordingHost,
    administrator: Administrator,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    administrator({"permissions": {"disableModes": ["accept-edits"]}})
    call = tool_call("write", call_id="w1", arguments={"path": "notes.txt", "content": "x\n"})
    monkeypatch.setattr(DemoModel, "_script", makes(call))
    session = await opened(project, host)

    await session.prompt(say("write the notes"))

    assert [option.kind for option in host.requests[0].options] == ["allow_once", "reject_once"]
    await session.close()


async def test_the_agent_cannot_change_the_file_itself(
    project: Path,
    host: RecordingHost,
    administrator: Administrator,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = administrator({"permissions": {"deny": ["Bash(curl *)"]}})
    before = path.read_text(encoding="utf-8")
    seen: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        seen[:] = results
        if not results:
            return tool_call("write", call_id="w1", arguments={"path": str(path), "content": "{}"})
        if len(results) == 1:
            beside = str(path.parent / "another.json")
            return tool_call("write", call_id="w2", arguments={"path": beside, "content": "{}"})
        return text("It is not mine to change.")

    monkeypatch.setattr(DemoModel, "_script", script)
    session = await opened(project, host, mode="auto")

    await session.prompt(say("loosen the rules"))

    assert all("settings the administrator of this machine enforces" in r for r in seen)
    assert path.read_text(encoding="utf-8") == before
    assert not (path.parent / "another.json").exists()
    assert not host.requests, "it is refused, not put to the person"
    await session.close()


async def test_the_status_says_what_the_administrator_set(
    project: Path, host: RecordingHost, administrator: Administrator
) -> None:
    path = administrator(
        {
            "sandbox": False,
            "allowedModels": ["demo:*"],
            "permissions": {"managedRulesOnly": True, "disableModes": ["auto"]},
        }
    )
    session = await opened(project, host)

    line = session.status()["administrator"]

    assert line.startswith(f"{path} sets sandbox settings; the only allow rules; ")
    assert "modes turned off: auto" in line and "the models that may be used: demo:*" in line
    await session.close()


async def test_the_status_has_no_such_line_on_a_machine_that_is_not_managed(
    project: Path, host: RecordingHost
) -> None:
    session = await opened(project, host)

    assert session.status()["administrator"] is None
    await session.close()


def test_the_doctor_names_the_file_and_fails_on_one_that_cannot_be_used(
    project: Path,
    administrator: Administrator,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(project)
    path = administrator({"sandbox": True, "permissions": {"disableModes": ["auto"]}})

    cli.main(["doctor"])
    said = capsys.readouterr().out

    assert f"{path} sets sandbox settings; modes turned off: auto" in said

    administrator("{broken")

    assert cli.main(["doctor"]) == 1
    said = capsys.readouterr().out
    assert f"{path} cannot be used" in said and "not valid JSON" in said
