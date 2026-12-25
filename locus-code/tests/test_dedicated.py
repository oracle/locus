# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A model on a Dedicated AI Cluster: the sign-in, the model it names, and how it is asked."""

from __future__ import annotations

import json
import types
from pathlib import Path
from typing import Any

import pytest
from locus.core.messages import Message, Role
from locus.models.base import ModelResponse

from conftest import RecordingHost, say
from locus_code import cli
from locus_code.engine import (
    answercheck,
    autocheck,
    connections,
    dedicated,
    login,
    models,
    onpath,
    websearch,
)
from locus_code.engine.connections import Connection, Endpoint
from locus_code.engine.dedicated import Found, ReadError
from locus_code.engine.endpoint_model import Calls, EndpointModel, one_system
from locus_code.engine.session import Session
from locus_code.engine.settings import Settings
from locus_code.engine.views import Question
from test_login_terminal import DOWN, ENTER, ESC, Terminal, needs_a_terminal


# Made-up identifiers, put together from parts so that no line reads like a real one.
def ocid(kind: str, region: str, tail: str) -> str:
    return ".".join(("ocid1", kind, "oc1", region, "made" + "up" + tail))


CHICAGO = "us-chicago-1"
CODER = ocid("generativeaiendpoint", CHICAGO, "coder1")
TUNED = ocid("generativeaiendpoint", CHICAGO, "tuned2")
LONDON = ocid("generativeaiendpoint", "uk-london-1", "abroad3")
TEAM = ocid("compartment", "", "team")
OTHER_TEAM = ocid("compartment", "", "other")
TENANCY = ocid("tenancy", "", "root")
LLAMA = "meta.llama-3.3-70b-instruct"


@pytest.fixture(autouse=True)
def clean_machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An OCI configuration with one profile of each kind, and no sign-in in the environment."""
    for spec in connections.providers():
        if spec.key_env:
            monkeypatch.delenv(spec.key_env, raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    for name in connections.OCI_PROFILE_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    config = tmp_path / "oci-config"
    config.write_text(
        f"[WORK]\nregion=us-ashburn-1\ntenancy={TENANCY}\nsecurity_token_file=/tmp/token\n"
        f"[KEYED]\nregion=eu-frankfurt-1\ntenancy={TENANCY}\nkey_file=/tmp/key.pem\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("OCI_CONFIG_FILE", str(config))
    monkeypatch.setattr(onpath, "find", lambda name, **_: "/usr/bin/oci")

    async def valid(profile: str) -> bool:
        return True

    monkeypatch.setattr(login.oci, "oci_session_valid", valid)
    return config


class Scripted:
    """A prompter that answers from a list, and remembers what it was asked."""

    def __init__(self, *answers: str | None) -> None:
        self.answers = list(answers)
        self.asked: list[tuple[str, list[tuple[str, str]]]] = []
        self.said: list[str] = []

    def _next(self, question: str, options: list[login.Option]) -> str | None:
        self.asked.append((question, [(o.label, o.description) for o in options]))
        if not self.answers:
            raise AssertionError(f"asked more than the script answers: {question}")
        answer = self.answers.pop(0)
        for option in options:
            if answer == option.label:
                return option.value or option.label
        return answer

    async def choose(
        self, question: str, options: list[login.Option], *, header: str = ""
    ) -> str | None:
        return self._next(question, options)

    async def text(
        self,
        question: str,
        *,
        header: str = "",
        secret: bool = False,
        options: list[login.Option] | None = None,
    ) -> str | None:
        return self._next(question, options or [])

    async def say(self, text: str, *, problem: bool = False) -> None:
        self.said.append(text)


class Cloud:
    """Stands where Oracle Cloud is read: what a search finds, and what an OCID is."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *found: Found) -> None:
        self.found = list(found)
        self.searched: list[tuple[str, str]] = []
        self.fetched: list[str] = []
        self.refuses: str = ""
        monkeypatch.setattr(dedicated, "search", self.search)
        monkeypatch.setattr(dedicated, "fetch", self.fetch)

    def search(self, config_file: Path, profile: str, region: str) -> list[Found]:
        self.searched.append((profile, region))
        if self.refuses:
            raise ReadError(self.refuses)
        return [f for f in self.found if dedicated.region_of(f.id) == region]

    def fetch(self, config_file: Path, profile: str, ocid: str) -> Found:
        self.fetched.append(ocid)
        if self.refuses:
            raise ReadError(self.refuses)
        return next(f for f in self.found if f.id == ocid)


CODER_FOUND = Found(CODER, "Coder", "ACTIVE", TEAM, LLAMA)
TUNED_FOUND = Found(TUNED, "Tuned for Support", "ACTIVE", OTHER_TEAM, "cohere.command-r-08-2024")
LONDON_FOUND = Found(LONDON, "abroad", "ACTIVE", TEAM, "")


def signed_in(**changes: Any) -> Connection:
    """The stored sign-in of a cluster with two endpoints."""
    made = Connection(
        name="oci-dedicated",
        provider="oci-dedicated",
        api="oci",
        options={
            "profile": "WORK",
            "region": CHICAGO,
            "compartment_id": TEAM,
            "auth_type": "security_token",
        },
        models=("coder", "tuned-for-support"),
        default_model="coder",
        endpoints={
            "coder": Endpoint(CODER, TEAM, LLAMA),
            "tuned-for-support": Endpoint(TUNED, OTHER_TEAM, "cohere.command-r-08-2024"),
        },
    )
    made = Connection(**{**made.__dict__, **changes})
    connections.save(made)
    return made


# ---------------------------------------------------------------- the choice --


def test_the_cluster_is_offered_beside_oracle_cloud_and_neither_names_a_model_family() -> None:
    offered = login.entry.menu({})

    assert [o.value for o in offered[:2]] == ["oci", "oci-dedicated"]
    assert offered[1].label == "OCI Dedicated AI Cluster"
    assert offered[0].description == "Models with an Oracle session or API key"
    assert offered[1].description == "Your own endpoints, with the same sign-in"
    for option in offered[:2]:
        told = option.description.lower()
        for family in ("gpt", "codex", "gemini", "grok", "llama", "cohere", "claude"):
            assert family not in told, "what a tenancy has is not known before it is signed in to"
    for word in ("dedicated", "dac", "cluster", "OCI Dedicated AI Cluster", "oci-dedicated"):
        found = connections.provider(word)
        assert found is not None and found.id == "oci-dedicated"


def test_its_endpoints_are_stored_with_the_sign_in_and_read_back() -> None:
    signed_in()

    kept = json.loads(connections.path().read_text(encoding="utf-8"))
    entry = kept["connections"]["oci-dedicated"]
    assert entry["endpoints"]["coder"] == {"id": CODER, "compartment": TEAM, "model": LLAMA}
    loaded = connections.load()["oci-dedicated"]
    assert loaded.endpoints["tuned-for-support"] == Endpoint(
        TUNED, OTHER_TEAM, "cohere.command-r-08-2024"
    )
    assert loaded.kind == "oci" and loaded.own and loaded.start_model() == "oci-dedicated:coder"
    assert connections.describe(loaded) == f"profile WORK, {CHICAGO}, 2 endpoints"
    assert login.summary(connections.status()) == [
        f"OCI Dedicated AI Cluster (oci-dedicated): signed in, profile WORK, {CHICAGO}, 2 endpoints"
    ]


def test_an_entry_without_an_endpoint_id_is_left_out() -> None:
    connections.path().write_text(
        json.dumps(
            {
                "version": 1,
                "connections": {
                    "oci-dedicated": {
                        "provider": "oci-dedicated",
                        "api": "oci",
                        "endpoints": {"good": {"id": CODER}, "bad": {"model": LLAMA}, "worse": 3},
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    assert connections.load()["oci-dedicated"].endpoints == {"good": Endpoint(CODER)}


# -------------------------------------------------------------- the endpoints --


def test_an_endpoint_is_known_by_its_ocid_which_names_its_region() -> None:
    assert dedicated.is_endpoint(f"  {CODER.upper()} ")
    assert not dedicated.is_endpoint("meta.llama-3.3-70b-instruct")
    assert not dedicated.is_endpoint(TEAM)
    assert dedicated.region_of(CODER) == CHICAGO
    assert dedicated.region_of(LONDON) == "uk-london-1"
    assert dedicated.region_of(ocid("generativeaiendpoint", "iad", "old")) == "us-ashburn-1"
    assert dedicated.region_of(ocid("generativeaiendpoint", "", "nowhere")) == ""
    assert dedicated.region_of("ocid1.generativeaiendpoint") == ""


def test_endpoints_are_named_so_that_a_model_string_can_hold_the_name() -> None:
    twin = Found(TUNED, "Coder", "ACTIVE")
    nameless = Found(LONDON, "", "ACTIVE")
    spaced = Found(ocid("generativeaiendpoint", CHICAGO, "x9"), "  Llama 3.3: for Support! ")

    names = list(dedicated.named([CODER_FOUND, twin, nameless, spaced]))

    assert names == [
        "coder",
        f"coder-{TUNED[-4:]}",
        f"endpoint-{LONDON[-4:]}",
        "llama-3.3-for-support",
    ]
    assert all(models.provider_of(f"oci-dedicated:{name}") == "oci-dedicated" for name in names)


class FakeCloud:
    """The two Oracle Cloud clients the reading uses, answering from a table."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import oci

        self.made: list[dict[str, Any]] = []
        self.calls: list[str] = []
        self.items: list[Any] = []
        self.endpoints: dict[str, Any] = {}
        self.models: dict[str, Any] = {}
        self.error: Exception | None = None
        outer = self

        class Search:
            def __init__(self, config: dict[str, Any], **kwargs: Any) -> None:
                outer.made.append({"config": config, **kwargs})

            def search_resources(self, details: Any, **kwargs: Any) -> Any:
                outer.calls.append(f"search {details.query}")
                if outer.error is not None:
                    raise outer.error
                return types.SimpleNamespace(data=types.SimpleNamespace(items=outer.items))

        class GenerativeAi:
            def __init__(self, config: dict[str, Any], **kwargs: Any) -> None:
                outer.made.append({"config": config, **kwargs})

            def _get(self, table: dict[str, Any], what: str, key: str) -> Any:
                outer.calls.append(f"{what} {key}")
                if outer.error is not None:
                    raise outer.error
                if key not in table:
                    raise LookupError(key)
                return types.SimpleNamespace(data=table[key])

            def get_endpoint(self, key: str) -> Any:
                return self._get(outer.endpoints, "endpoint", key)

            def get_model(self, key: str) -> Any:
                return self._get(outer.models, "model", key)

            def get_imported_model(self, key: str) -> Any:
                return self._get(outer.models, "imported", key)

        monkeypatch.setattr(oci.resource_search, "ResourceSearchClient", Search)
        monkeypatch.setattr(oci.generative_ai, "GenerativeAiClient", GenerativeAi)
        monkeypatch.setattr(
            oci.config,
            "from_file",
            lambda file_location, profile_name: {"region": "us-ashburn-1", "user": profile_name},
        )

    def endpoint(self, found: Found, model_id: str) -> None:
        self.items.append(
            types.SimpleNamespace(
                identifier=found.id,
                display_name=found.name,
                lifecycle_state=found.state,
                compartment_id=found.compartment,
            )
        )
        self.endpoints[found.id] = types.SimpleNamespace(
            id=found.id,
            display_name=found.name,
            lifecycle_state=found.state,
            compartment_id=found.compartment,
            model_id=model_id,
        )


def test_a_search_finds_the_endpoints_of_every_compartment_and_the_model_each_serves(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cloud = FakeCloud(monkeypatch)
    base = ocid("generativeaimodel", CHICAGO, "base")
    tuned = ocid("generativeaimodel", CHICAGO, "tuned")
    imported = ocid("generativeaiimportedmodel", CHICAGO, "brought")
    cloud.models = {
        base: types.SimpleNamespace(display_name=LLAMA, base_model_id=None),
        tuned: types.SimpleNamespace(display_name="support-v3", base_model_id=base),
        imported: types.SimpleNamespace(display_name="brought-in"),
    }
    waiting = Found(ocid("generativeaiendpoint", CHICAGO, "wait"), "Alpha", "CREATING", TEAM)
    cloud.endpoint(waiting, base)
    cloud.endpoint(Found(TUNED, "Tuned", "ACTIVE", OTHER_TEAM), tuned)
    cloud.endpoint(Found(CODER, "Coder", "ACTIVE", TEAM), base)
    cloud.endpoint(Found(LONDON, "Brought", "ACTIVE", TEAM), imported)
    cloud.items.append(types.SimpleNamespace(identifier=TEAM, display_name="not an endpoint"))

    found = dedicated.search(tmp_path / "config", "KEYED", CHICAGO)

    assert found == [
        Found(LONDON, "Brought", "ACTIVE", TEAM, "brought-in"),
        Found(CODER, "Coder", "ACTIVE", TEAM, LLAMA),
        Found(TUNED, "Tuned", "ACTIVE", OTHER_TEAM, LLAMA),
        waiting,
    ], "the active ones by name, a tuned model by what it was tuned from, then the rest"
    assert cloud.calls[0] == "search query GenerativeAiEndpoint resources"
    assert f"endpoint {waiting.id}" not in cloud.calls, "one that does not answer is not looked up"
    assert f"imported {imported}" in cloud.calls and f"model {imported}" not in cloud.calls
    assert all(made["config"]["region"] == CHICAGO for made in cloud.made)
    assert all("signer" not in made for made in cloud.made), "an API key signs by itself"


def test_a_browser_session_signs_what_is_read_with_its_token(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import oci

    cloud = FakeCloud(monkeypatch)
    token = tmp_path / "token"
    token.write_text("the-session-token\n", encoding="utf-8")
    monkeypatch.setattr(
        oci.config,
        "from_file",
        lambda file_location, profile_name: {
            "security_token_file": str(token),
            "key_file": str(tmp_path / "key.pem"),
        },
    )
    monkeypatch.setattr(oci.signer, "load_private_key_from_file", lambda path, phrase: "the-key")
    monkeypatch.setattr(
        oci.auth.signers, "SecurityTokenSigner", lambda token, key: ("signed with", token, key)
    )

    assert dedicated.search(tmp_path / "config", "WORK", CHICAGO) == []
    assert cloud.made[0]["signer"] == ("signed with", "the-session-token", "the-key")


def test_what_cannot_be_read_is_said_in_plain_words(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cloud = FakeCloud(monkeypatch)
    cloud.endpoint(CODER_FOUND, ocid("generativeaimodel", CHICAGO, "gone"))

    seen = dedicated.fetch(tmp_path / "config", "KEYED", CODER)
    assert seen == Found(CODER, "Coder", "ACTIVE", TEAM, ""), "its model is left unknown"

    refused = types.SimpleNamespace(status=401, code="NotAuthenticated")
    cloud.error = type("ServiceError", (Exception,), {"status": 401, "code": refused.code})()
    with pytest.raises(ReadError, match="did not accept the sign-in"):
        dedicated.search(tmp_path / "config", "KEYED", CHICAGO)
    cloud.error = type("ServiceError", (Exception,), {"status": 404, "code": "NotFound"})()
    with pytest.raises(ReadError, match="not found, or this sign-in may not look at it"):
        dedicated.fetch(tmp_path / "config", "KEYED", CODER)
    with pytest.raises(ReadError, match="does not name a region"):
        dedicated.fetch(tmp_path / "config", "KEYED", ocid("generativeaiendpoint", "", "x"))


# ---------------------------------------------------------------- the sign-in --


async def test_the_sign_in_lists_the_endpoints_and_asks_for_nothing_it_can_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    waiting = Found(ocid("generativeaiendpoint", CHICAGO, "wait"), "Alpha", "CREATING", TEAM)
    cloud = Cloud(monkeypatch, CODER_FOUND, TUNED_FOUND, waiting, LONDON_FOUND)
    prompter = Scripted("WORK", CHICAGO, "tuned-for-support")

    outcome = await login.login(prompter, provider="dedicated")

    assert cloud.searched == [("WORK", CHICAGO)] and cloud.fetched == []
    assert [question for question, _ in prompter.asked] == [
        "Which Oracle Cloud profile should the models use?",
        "Which region is the Dedicated AI Cluster in?",
        "Which endpoint should sessions start on? The OCID of another can be pasted.",
    ], "no compartment and no OCID is asked for"
    assert prompter.asked[2][1] == [
        ("coder", LLAMA),
        ("tuned-for-support", "cohere.command-r-08-2024"),
    ]
    assert prompter.said == [
        f"Looking for endpoints in {CHICAGO}.",
        "Not offered, because not active: Alpha (creating).",
    ]
    made = outcome.connection
    assert made is not None and outcome.model == "oci-dedicated:tuned-for-support"
    assert outcome.message == (
        "Connected OCI Dedicated AI Cluster with the profile WORK: 2 endpoints."
    )
    assert made.options == {
        "profile": "WORK",
        "region": CHICAGO,
        "compartment_id": OTHER_TEAM,
        "auth_type": "security_token",
    }
    assert made.models == ("coder", "tuned-for-support")
    assert made.endpoints["coder"] == Endpoint(CODER, TEAM, LLAMA)
    assert connections.load()["oci-dedicated"].default_model == "tuned-for-support"


async def test_an_endpoint_that_was_not_found_is_named_by_its_ocid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cloud = Cloud(monkeypatch, CODER_FOUND, LONDON_FOUND)
    prompter = Scripted("KEYED", CHICAGO, "not an OCID", LONDON)

    outcome = await login.login(prompter, provider="oci-dedicated")

    assert cloud.fetched == [LONDON]
    assert any("starts with ocid1.generativeaiendpoint." in said for said in prompter.said)
    made = outcome.connection
    assert made is not None and outcome.model == "oci-dedicated:abroad"
    assert made.options["region"] == "uk-london-1", "the OCID says the region, not the question"
    assert made.options["auth_type"] == "api_key"
    assert list(made.endpoints) == ["abroad", "coder"], "the ones found are kept beside it"


async def test_an_endpoint_the_sign_in_may_not_read_is_kept_with_its_compartment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cloud = Cloud(monkeypatch)
    cloud.refuses = "it was not found, or this sign-in may not look at it"
    prompter = Scripted("KEYED", CHICAGO, CODER, OTHER_TEAM)

    outcome = await login.login(prompter, provider="dedicated")

    assert "could not be listed" in prompter.said[1]
    assert prompter.asked[2][0].startswith(f"No active endpoint was found in {CHICAGO}")
    assert "could not be looked at" in prompter.said[2]
    assert prompter.asked[3] == (
        "Which compartment is the endpoint in? Paste its OCID.",
        [("The tenancy", f"Its root compartment, {login.oci._short(TENANCY)}")],
    )
    made = outcome.connection
    name = f"endpoint-{CODER[-4:]}"
    assert made is not None and made.endpoints == {name: Endpoint(CODER, OTHER_TEAM, "")}
    assert outcome.model == f"oci-dedicated:{name}"


async def test_the_sign_in_stores_nothing_when_it_is_left_or_the_endpoint_does_not_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stopped = Found(TUNED, "Tuned", "INACTIVE", TEAM)
    Cloud(monkeypatch, CODER_FOUND, stopped)

    left = await login.login(Scripted("KEYED", CHICAGO, None), provider="dedicated")
    no_region = await login.login(Scripted("KEYED", None), provider="dedicated")
    inactive = await login.login(Scripted("KEYED", CHICAGO, TUNED), provider="dedicated")
    nonsense = await login.login(Scripted("KEYED", CHICAGO, "a", "b", "c"), provider="dedicated")

    assert left is login.CANCELLED and no_region is login.CANCELLED
    assert inactive.connection is None and "is inactive, not active" in inactive.message
    assert nonsense.connection is None and "No endpoint was chosen" in nonsense.message
    assert connections.load() == {}


async def test_the_endpoint_can_be_named_on_the_command_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cloud = Cloud(monkeypatch, CODER_FOUND, TUNED_FOUND)

    by_ocid = await login.login(Scripted("KEYED"), provider="dedicated", model=TUNED)
    assert cloud.searched == [], "an OCID says where it is: no region is asked for"
    assert by_ocid.model == "oci-dedicated:tuned-for-support"

    by_name = await login.login(Scripted("KEYED", CHICAGO), provider="dedicated", model="Coder")
    assert by_name.model == "oci-dedicated:coder"

    unknown = await login.login(Scripted("KEYED", CHICAGO), provider="dedicated", model="nobody")
    assert unknown.connection is None
    assert unknown.message == (
        f"There is no active endpoint called 'nobody' in {CHICAGO}. "
        "Found: coder, tuned-for-support."
    )


def test_logout_removes_it_by_any_of_its_names() -> None:
    signed_in()

    said = login.logout("dac")

    assert said == "Signed out of OCI Dedicated AI Cluster: its stored sign-in was removed."
    assert connections.load() == {}


class Asked:
    """Stands where the dialog is drawn: answers from a list, and keeps what was asked."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *answers: str | None) -> None:
        from locus_code.cli import dialog

        self.asks: list[Any] = []
        self.answers = list(answers)
        monkeypatch.setattr(dialog, "capable", lambda env=None: True)
        monkeypatch.setattr(dialog, "ask", self)
        monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
        monkeypatch.setattr("sys.stdout.isatty", lambda: True, raising=False)
        monkeypatch.setenv("NO_COLOR", "1")

    def __call__(self, asked: Any, **_: Any) -> str | None:
        self.asks.append(asked)
        return self.answers.pop(0)


def test_locus_login_asks_in_dialogs_and_says_what_sessions_start_on(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    Cloud(monkeypatch, CODER_FOUND, TUNED_FOUND)
    asked = Asked(monkeypatch, "KEYED", CHICAGO, "coder")

    assert cli.main(["login", "dedicated"]) == 0

    said = capsys.readouterr()
    assert [ask.title for ask in asked.asks] == ["OCI profile", "Cluster region", "Endpoint"]
    endpoint = asked.asks[2]
    assert [(c.label, c.description) for c in endpoint.choices] == [
        ("coder", LLAMA),
        ("tuned-for-support", "cohere.command-r-08-2024"),
    ]
    lines = said.out.splitlines()
    assert lines[:3] == ["", "  OCI profile     KEYED", "  Cluster region  us-chicago-1"]
    assert lines[3].endswith(" Looking for endpoints in us-chicago-1.")
    assert lines[4:6] == ["  Endpoint        coder", ""]
    ended = "  ✓ Connected OCI Dedicated AI Cluster with the profile KEYED: 2 endpoints."
    assert lines[6] == ended
    told = " ".join(said.out.split())
    assert "Sessions start on oci-dedicated:coder." in told
    assert all(len(line) <= 80 for line in lines[:7]), "nothing runs past a usual terminal"
    assert "ocid1." not in said.out + said.err, "an OCID is never written back"


def test_the_numbered_lines_offer_the_endpoints_too(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    Cloud(monkeypatch, CODER_FOUND, TUNED_FOUND)
    typed = iter(["2", "2", "1", "2"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(typed))
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True, raising=False)

    assert cli.main(["login"]) == 0

    out = capsys.readouterr().out
    assert "  2. OCI Dedicated AI Cluster  Your own endpoints, with the same sign-in" in out
    assert "  2. tuned-for-support  cohere.command-r-08-2024" in out
    assert connections.load()["oci-dedicated"].default_model == "tuned-for-support"


class AskingHost(RecordingHost):
    """A host that answers questions in order and can hide what is typed."""

    can_secret = True

    def __init__(self, *answers: str | None) -> None:
        super().__init__()
        self.script = list(answers)

    async def ask(self, tool_call_id: str, questions: list[Question]) -> list[str] | None:
        self.questions.append(questions)
        answer = self.script.pop(0)
        return None if answer is None else [answer]


async def test_login_inside_a_session_connects_the_cluster_and_lists_its_endpoints(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    Cloud(monkeypatch, CODER_FOUND, TUNED_FOUND)
    host = AskingHost("KEYED", CHICAGO, "coder", "No")
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    try:
        await session.prompt(say("/login dedicated"))
        signed = session.status()["signedIn"]
        offered = models.choices(session.model, session.settings)
        await session.prompt(say("/logout oci-dedicated"))
    finally:
        await session.close()

    assert [questions[0].header for questions in host.questions] == [
        "OCI profile",
        "Cluster region",
        "Endpoint",
        "Model",
    ]
    assert signed == [
        {
            "name": "oci-dedicated",
            "label": "OCI Dedicated AI Cluster",
            "source": "stored",
            "detail": f"profile KEYED, {CHICAGO}, 2 endpoints",
        }
    ]
    assert {"oci-dedicated:coder", "oci-dedicated:tuned-for-support"} <= set(offered)
    assert connections.load() == {}, "/logout removed it"


# ------------------------------------------------------------------ the model --


def test_a_model_is_written_with_the_name_of_its_endpoint_or_with_the_ocid() -> None:
    signed_in()

    assert models.validate("oci-dedicated:coder") == "oci-dedicated:coder"
    assert models.kind_of("oci-dedicated:coder") == "oci"
    assert models.sdk_name("oci-dedicated:coder") == f"oci:{CODER}"
    assert models.endpoint_of("oci-dedicated:tuned-for-support") == Endpoint(
        TUNED, OTHER_TEAM, "cohere.command-r-08-2024"
    )
    # One that was not there at the sign-in: in the compartment of the one that was.
    assert models.endpoint_of(f"oci-dedicated:{LONDON}") == Endpoint(LONDON, TEAM)
    assert models.sdk_name(f"oci-dedicated:{LONDON}") == f"oci:{LONDON}"
    # An OCID after ``oci:`` is an endpoint as well.
    assert models.endpoint_of(f"oci:{CODER}") == Endpoint(CODER)
    assert models.endpoint_of("oci:openai.gpt-4.1") is None
    assert models.endpoint_of("anthropic:claude-opus-5-5") is None

    with pytest.raises(models.ModelError) as refused:
        models.validate(f"oci-dedicated:{LLAMA}")
    said = str(refused.value)
    assert "is not an endpoint of the OCI Dedicated AI Cluster sign-in" in said
    assert "Its endpoints: coder, tuned-for-support." in said
    assert "`locus login oci-dedicated`" in said


def test_it_is_built_in_the_region_and_the_compartment_of_its_endpoint() -> None:
    signed_in()

    kwargs = models.provider_kwargs("oci-dedicated:tuned-for-support", Settings())
    assert kwargs == {
        "profile": "WORK",
        "region": CHICAGO,
        "compartment_id": OTHER_TEAM,
        "auth_type": "security_token",
    }
    abroad = models.provider_kwargs(f"oci-dedicated:{LONDON}", Settings())
    assert (abroad["region"], abroad["compartment_id"]) == ("uk-london-1", TEAM)

    pinned = Settings(
        providers={"oci-dedicated": {"compartment_id": TENANCY, "region": "us-ashburn-1"}}
    )
    kwargs = models.provider_kwargs("oci-dedicated:coder", pinned)
    assert kwargs["compartment_id"] == TENANCY, "a settings file can name the compartment"
    assert kwargs["region"] == CHICAGO, "and not the region: the endpoint is where its OCID says"


def test_what_is_known_of_it_is_what_is_known_of_the_model_it_serves() -> None:
    signed_in(
        endpoints={
            "coder": Endpoint(CODER, TEAM, LLAMA),
            "seeing": Endpoint(TUNED, TEAM, "openai.gpt-5.5"),
            "unknown": Endpoint(LONDON, TEAM, ""),
        }
    )

    coder, seeing, unknown = (
        models.info(f"oci-dedicated:{name}") for name in ("coder", "seeing", "unknown")
    )

    assert coder.provider == "oci"
    assert coder.context_window == models.info(f"oci:{LLAMA}").context_window
    assert models.info("oci:openai.gpt-5.5").vision, "the model itself sees pictures"
    assert not seeing.vision, "and through an endpoint it is sent text only"
    assert unknown.context_window is None
    assert models.working_window(unknown) == models.ASSUMED_WINDOW
    assert unknown.edit_format == "str_replace"
    for name in ("coder", "seeing", "unknown"):
        model = f"oci-dedicated:{name}"
        assert models.effort_levels(model) == (), "no level is sent to an endpoint"
        assert models.effort_held(model, "high") is None
        assert "reasoning_effort" not in models.provider_kwargs(model, Settings(), "high")
        assert models.prices(model, Settings()) is None, "a cluster is not paid for by the token"
    stated = Settings(prices={"oci-dedicated:coder": {"input": 1, "output": 2}})
    price = models.prices("oci-dedicated:coder", stated)
    assert price is not None and (price.input, price.output) == (1.0, 2.0)
    assert models.describe("oci-dedicated:unknown") == "Dedicated AI Cluster, model not read"
    assert models.describe("oci-dedicated:coder").startswith(f"Dedicated AI Cluster, {LLAMA}")


def test_the_picker_lists_its_endpoints_and_a_refused_sign_in_names_its_own_login() -> None:
    signed_in()

    offered = models.choices("demo:coder", Settings())
    assert offered[1:3] == ["oci-dedicated:coder", "oci-dedicated:tuned-for-support"]
    assert models.detect_default() == "oci-dedicated:coder"
    hint = models.sign_in_hint("oci-dedicated:coder", "401 NotAuthenticated", Settings())
    assert "/login oci-dedicated" in hint
    assert "/login oci," in models.sign_in_hint("oci:openai.gpt-4.1", "401", Settings())


def test_it_is_built_as_the_sdk_builds_an_endpoint_and_asked_as_its_model_is() -> None:
    signed_in()

    coder = models.build_model("oci-dedicated:coder", Settings())
    tuned = models.build_model("oci-dedicated:tuned-for-support", Settings())

    assert isinstance(coder, EndpointModel) and isinstance(tuned, EndpointModel)
    config = coder.config
    assert (config.model_id, config.compartment_id, config.profile_name) == (CODER, TEAM, "WORK")
    assert (
        config.service_endpoint == f"https://inference.generativeai.{CHICAGO}.oci.oraclecloud.com"
    )
    assert str(config.auth_type) == "security_token"
    assert type(coder.provider).__name__ == "GenericProvider"
    assert type(tuned.provider).__name__ == "CohereProvider", "by the model it serves"
    assert tuned.config.compartment_id == OTHER_TEAM


# ----------------------------------------------------- what else a session calls --


def test_the_checks_and_the_web_search_call_no_other_model_from_a_cluster() -> None:
    signed_in()
    session = "oci-dedicated:coder"

    looked = autocheck.candidates(session, Settings())
    assert [(c.model, c.how) for c in looked] == [(session, autocheck.LETTER)]
    assert answercheck.candidates(session, Settings()) == [session]
    assert websearch.search_model(Settings(), session) is None
    # An OCID written after ``oci:`` is an endpoint all the same.
    direct = f"oci:{CODER}"
    assert [(c.model, c.how) for c in autocheck.candidates(direct, Settings())] == [
        (direct, autocheck.LETTER)
    ]
    assert websearch.search_model(Settings(), direct) is None
    # The on-demand models keep their small models, and a named model is used.
    usual = autocheck.candidates("oci:openai.gpt-oss-120b", Settings())
    assert [c.model for c in usual] == [
        f"oci:{LLAMA}",
        "oci:meta.llama-4-maverick-17b-128e-instruct-fp8",
    ]
    named = Settings(
        auto_mode={"model": "oci-dedicated:tuned-for-support"},
        web_search={"model": "openai:gpt-5-search-api"},
    )
    assert [(c.model, c.how) for c in autocheck.candidates(session, named)] == [
        ("oci-dedicated:tuned-for-support", autocheck.LETTER)
    ]
    assert websearch.search_model(named, session) == "openai:gpt-5-search-api"


# -------------------------------------------------------- how an endpoint is asked --


def test_the_system_messages_are_sent_as_one_and_the_first() -> None:
    plain = [Message.system("Rules."), Message.user("hello")]
    assert one_system(plain) is plain, "nothing to join: the conversation is left as it is"

    shaped = one_system(
        [
            Message.system("Rules."),
            Message.system("Skills."),
            Message.user("hello"),
            Message.assistant("hi"),
            Message.system("A reminder."),
            Message.user("go on"),
        ]
    )

    assert [m.role for m in shaped] == [
        Role.SYSTEM,
        Role.USER,
        Role.ASSISTANT,
        Role.USER,
        Role.USER,
    ]
    assert shaped[0].content == "Rules.\n\nSkills."
    assert shaped[3].content == "<system-note>\nA reminder.\n</system-note>"


def test_a_tool_call_is_put_together_from_its_pieces() -> None:
    calls = Calls()
    for pieces in (
        [{"type": "FUNCTION", "id": "call-1", "name": "read"}],
        [{"type": "FUNCTION", "arguments": '{"path": "'}],
        [{"type": "FUNCTION", "arguments": 'calc.py"}'}],
        [{"type": "FUNCTION", "id": "call-2", "name": "list"}],
        [{"type": "FUNCTION", "arguments": "{not json"}],
        [{"type": "FUNCTION", "id": "call-3", "name": "whole", "arguments": {"a": 1}}],
        [{"type": "FUNCTION", "id": "call-4", "name": "bare"}],
        None,
        ["not a piece"],
    ):
        calls.add(pieces)

    made = calls.made()

    assert [(c.id, c.name, c.arguments, c.malformed_arguments) for c in made] == [
        ("call-1", "read", {"path": "calc.py"}, None),
        ("call-2", "list", {}, "{not json"),
        ("call-3", "whole", {"a": 1}, None),
        ("call-4", "bare", {}, None),
    ]
    orphan = Calls()
    orphan.add([{"arguments": '{"a": 1}'}])
    assert orphan.made() == [], "arguments without a name call nothing"


class FakeInference:
    """Stands where the service answers a chat request."""

    compartment_id = TEAM

    def __init__(self, *events: dict[str, Any] | str, refuses_streams: bool = False) -> None:
        self.events = list(events)
        self.refuses_streams = refuses_streams
        self.sent: list[Any] = []

    def get_serving_mode(self, model_id: str) -> str:
        return f"dedicated {model_id}"

    def chat(self, details: Any) -> Any:
        self.sent.append(details)
        if self.refuses_streams:
            raise RuntimeError("this endpoint does not stream")
        rows = [
            types.SimpleNamespace(data=e if isinstance(e, str) else json.dumps(e))
            for e in self.events
        ]
        return types.SimpleNamespace(data=types.SimpleNamespace(events=lambda: iter(rows)))


def endpoint_model(client: FakeInference) -> EndpointModel:
    signed_in()
    built = models.build_model("oci-dedicated:coder", Settings())
    assert isinstance(built, EndpointModel)
    built._client = client  # type: ignore[assignment]
    return built


async def test_a_stream_gives_the_text_as_it_comes_then_whole_tool_calls_and_the_counts() -> None:
    client = FakeInference(
        {"message": {"role": "ASSISTANT", "content": [{"type": "TEXT", "text": ""}]}},
        {"message": {"role": "ASSISTANT", "content": [{"type": "TEXT", "text": "Reading "}]}},
        {"message": {"role": "ASSISTANT", "content": [{"type": "TEXT", "text": "it."}]}},
        {"message": {"toolCalls": [{"type": "FUNCTION", "id": "call-1", "name": "read"}]}},
        {"message": {"toolCalls": [{"type": "FUNCTION", "arguments": '{"path": "calc'}]}},
        "not json at all",
        {"message": {"toolCalls": [{"type": "FUNCTION", "arguments": '.py"}'}]}},
        {"message": {"role": "ASSISTANT"}, "finishReason": "tool_calls"},
        {"usage": {"promptTokens": 326, "completionTokens": 17, "totalTokens": 343}},
    )
    model = endpoint_model(client)
    tool = {"type": "function", "function": {"name": "read", "parameters": {"type": "object"}}}

    events = [
        event
        async for event in model.stream(
            [Message.system("Rules."), Message.system("Skills."), Message.user("read calc.py")],
            tools=[tool],
        )
    ]

    assert [e.content for e in events[:2]] == ["Reading ", "it."]
    assert [(c.id, c.name, c.arguments) for c in events[2].tool_calls or []] == [
        ("call-1", "read", {"path": "calc.py"})
    ]
    last = events[-1]
    assert len(events) == 4 and last.done and last.stop_reason == "tool_calls"
    assert last.usage == {"prompt_tokens": 326, "completion_tokens": 17}
    sent = client.sent[0]
    request = sent.chat_request
    assert sent.compartment_id == TEAM and sent.serving_mode == f"dedicated {CODER}"
    assert request.is_stream is True and request.stream_options.is_include_usage is True
    assert [type(m).__name__ for m in request.messages] == ["SystemMessage", "UserMessage"]
    assert request.messages[0].content[0].text == "Rules.\n\nSkills."
    assert [t.name for t in request.tools] == ["read"]


async def test_an_endpoint_that_does_not_stream_is_asked_for_the_whole_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from locus.models.providers.oci import OCIModel

    asked: list[list[Message]] = []

    async def whole(self: Any, messages: list[Message], tools: Any = None, **kwargs: Any) -> Any:
        asked.append(messages)
        return ModelResponse(
            message=Message.assistant("All of it."),
            usage={"prompt_tokens": 9, "completion_tokens": 3},
            stop_reason="stop",
        )

    monkeypatch.setattr(OCIModel, "complete", whole)
    model = endpoint_model(FakeInference(refuses_streams=True))

    events = [
        event
        async for event in model.stream(
            [Message.system("Rules."), Message.system("Skills."), Message.user("hello")]
        )
    ]

    assert [e.content for e in events] == ["All of it.", None]
    assert events[-1].done and events[-1].usage == {"prompt_tokens": 9, "completion_tokens": 3}
    assert [m.role for m in asked[0]] == [Role.SYSTEM, Role.USER], "one system message there too"


# ------------------------------------------------------------ on a real terminal --


@needs_a_terminal
def test_on_a_real_terminal_the_cluster_is_a_row_of_the_menu_and_its_questions_are_dialogs(
    home: Path,
) -> None:
    config = home.parent / "no-oci-config"  # where the terminal's process looks for it
    config.write_text(
        f"[KEYED]\nregion=eu-frankfurt-1\ntenancy={TENANCY}\nkey_file=/tmp/key.pem\n",
        encoding="utf-8",
    )
    term = Terminal(["login"], home, columns=80)
    try:
        term.expect("╭─ Sign in ─")
        term.expect("❯ 1. OCI Generative AI")
        term.expect("2. OCI Dedicated AI Cluster")
        term.send(DOWN)
        term.expect("❯ 2. OCI Dedicated AI Cluster")
        menu = term.screen()
        term.send(ENTER)
        term.expect("  Sign in         OCI Dedicated AI Cluster")
        term.expect("╭─ OCI profile ─")
        term.expect("❯ 1. KEYED")
        term.send(ENTER)
        term.expect("  OCI profile     KEYED")
        term.expect("╭─ Cluster region ─")
        term.expect("Which region is the Dedicated AI Cluster in?")
        term.expect("❯ 1. us-chicago-1")
        term.send(ESC)
        code = term.wait()
    finally:
        term.close()

    assert code == 1 and "Sign-in cancelled. Nothing was stored." in term.text
    assert connections.load() == {}
    rows = [row.rstrip(" │") for row in menu if "OCI" in row]
    assert rows[0].endswith("1. OCI Generative AI         Models with an Oracle session or API key")
    assert rows[1].endswith(
        "2. OCI Dedicated AI Cluster  Your own endpoints, with the same sign-in"
    )
    assert all(len(row) <= 80 for row in menu), "the menu fits a usual terminal"
