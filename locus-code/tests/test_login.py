# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Signing in to model providers: the store, the flow, ``/login`` and ``locus login``."""

from __future__ import annotations

import io
import json
import os
import shutil
import stat
import subprocess
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest

from conftest import RecordingHost, say
from locus_code import cli
from locus_code.engine import connections, login, models, onpath, winacl
from locus_code.engine.connections import Connection
from locus_code.engine.session import Session
from locus_code.engine.settings import Settings
from locus_code.engine.views import Question

# Made-up values, put together from parts so that no line of this file reads like a key.
KEY = "-".join(("sk", "test", "good", "key", "0123456789abcdef"))
OTHER_KEY = "-".join(("sk", "test", "other", "key", "fedcba9876543210"))


@pytest.fixture(autouse=True)
def clean_machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No provider key in the environment, and no OCI configuration of the developer's."""
    for spec in connections.providers():
        if spec.key_env:
            monkeypatch.delenv(spec.key_env, raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    for name in connections.OCI_PROFILE_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OCI_CONFIG_FILE", str(tmp_path / "no-oci-config"))


# ------------------------------------------------------------ a test endpoint --


class Endpoint:
    """An OpenAI-compatible endpoint on this machine that knows one key."""

    def __init__(self) -> None:
        self.seen: list[tuple[str, dict[str, str]]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def do_GET(self) -> None:
                outer.seen.append((self.path, dict(self.headers.items())))
                if self.path == "/redirect/models":
                    self.send_response(302)
                    self.send_header("Location", f"{outer.url}/v1/models")
                    self.end_headers()
                    return
                if self.path == "/nolist/models":
                    self.send_response(404)
                    self.end_headers()
                    return
                given = self.headers.get("Authorization") or self.headers.get("x-api-key") or ""
                if given not in (f"Bearer {KEY}", KEY):
                    self.send_response(401)
                    self.end_headers()
                    return
                body = json.dumps(
                    {"data": [{"id": "llama-test"}, {"id": "gpt-test"}, {"id": "claude-test"}]}
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

        self._server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture
def endpoint() -> Iterator[Endpoint]:
    made = Endpoint()
    try:
        yield made
    finally:
        made.close()


class Scripted:
    """A prompter that answers from a list, and remembers what it was asked."""

    def __init__(self, *answers: str | None) -> None:
        self.answers = list(answers)
        self.asked: list[tuple[str, bool, list[str]]] = []
        self.said: list[str] = []

    def _next(self, question: str, secret: bool, options: list[login.Option]) -> str | None:
        self.asked.append((question, secret, [o.label for o in options]))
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
        return self._next(question, False, options)

    async def text(
        self,
        question: str,
        *,
        header: str = "",
        secret: bool = False,
        options: list[login.Option] | None = None,
    ) -> str | None:
        return self._next(question, secret, options or [])

    async def say(self, text: str, *, problem: bool = False) -> None:
        self.said.append(text)


# ------------------------------------------------------------------ the store --


def closed(file: Path) -> bool:
    """Whether only its owner can open ``file``: by its mode, on Windows by its access list."""
    if sys.platform == "win32":
        return winacl.is_owner_only(file)
    return stat.S_IMODE(file.stat().st_mode) == 0o600


def open_to_others(file: Path) -> None:
    """Let everybody on the machine read ``file``."""
    if sys.platform == "win32":
        # S-1-1-0 is everybody, in any language the system speaks.
        subprocess.run(
            ["icacls", str(file), "/grant", "*S-1-1-0:R"], check=True, capture_output=True
        )
    else:
        os.chmod(file, 0o644)


def test_a_connection_is_stored_in_a_file_only_its_owner_can_read(home: Path) -> None:
    connections.save(Connection("anthropic", "anthropic", api="anthropic", api_key=KEY))

    file = home / "credentials.json"
    assert connections.path() == file
    assert closed(file)
    loaded = connections.load()["anthropic"]
    assert loaded.api_key == KEY and loaded.added
    assert KEY not in repr(loaded), "a key is never part of what gets printed of a connection"
    assert not list(home.glob(".credentials-*")), "nothing is left beside the file"


@pytest.mark.skipif(os.name != "posix", reason="a file has no mode to open or close on Windows")
def test_a_store_others_could_read_is_closed_when_it_is_loaded(home: Path) -> None:
    connections.save(Connection("anthropic", "anthropic", api_key=KEY))
    file = home / "credentials.json"
    open_to_others(file)
    assert not closed(file)

    assert "anthropic" in connections.load()
    assert closed(file)
    assert connections.problems() == []


def test_a_damaged_store_signs_nobody_in_and_says_so(home: Path) -> None:
    (home / "credentials.json").write_text("{not json", encoding="utf-8")

    assert connections.load() == {}
    assert "not valid JSON" in connections.problems()[0]

    (home / "credentials.json").write_text(
        json.dumps({"connections": {"ok": {"provider": "custom"}, "Bad Name": {"provider": "x"}}}),
        encoding="utf-8",
    )
    assert list(connections.load()) == ["ok"]
    assert "Bad Name" in connections.problems()[0]


def test_several_connections_are_kept_side_by_side_and_removed_one_at_a_time() -> None:
    connections.save(
        Connection("anthropic", "anthropic", api_key=KEY, added="2026-01-01T00:00:00Z")
    )
    connections.save(
        Connection("gateway", "custom", api_key=OTHER_KEY, base_url="https://gw.example.com/v1")
    )

    assert sorted(connections.load()) == ["anthropic", "gateway"]
    newest = connections.newest()
    assert newest is not None and newest.name == "gateway"
    assert connections.remove("anthropic") is True
    assert connections.remove("anthropic") is False
    assert list(connections.load()) == ["gateway"]


@pytest.mark.parametrize("name", ["Gateway", "1st", "has space", "", "demo", "custom", "a" * 33])
def test_a_name_that_cannot_be_a_model_prefix_is_refused(name: str) -> None:
    assert connections.valid_name(name) is not None
    with pytest.raises(ValueError):
        connections.save(Connection(name, "custom"))


def test_the_providers_offered_start_with_the_usual_ones_and_know_the_usual_words() -> None:
    catalog = connections.providers()

    assert [spec.id for spec in catalog[: connections.USUAL]] == [
        "oci",
        "oci-dedicated",
        "anthropic",
        "openai",
        "openrouter",
        "custom",
    ]
    assert {"groq", "together", "ollama", "gemini"} <= {spec.id for spec in catalog}
    openrouter = connections.provider("OpenRouter")
    assert openrouter is not None and openrouter.base_url == "https://openrouter.ai/api/v1"
    for word, meant in (
        ("codex", "oci"),
        ("dedicated", "oci-dedicated"),
        ("claude", "anthropic"),
        ("ANTHROPIC", "anthropic"),
    ):
        found = connections.provider(word)
        assert found is not None and found.id == meant
    assert connections.provider("nothing-like-this") is None


def test_a_key_in_the_environment_is_used_instead_of_the_stored_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stored = Connection("anthropic", "anthropic", api="anthropic", api_key=KEY)
    named = Connection("gateway", "custom", api_key=KEY, base_url="https://gw.example.com/v1")
    assert stored.kwargs() == {"api_key": KEY}

    monkeypatch.setenv("ANTHROPIC_API_KEY", OTHER_KEY)

    assert stored.kwargs() == {}, "the shell's key wins, as it was set for this shell"
    assert "ANTHROPIC_API_KEY" in connections.describe(stored)
    assert named.kwargs() == {"api_key": KEY, "base_url": "https://gw.example.com/v1"}


def test_a_key_in_the_environment_that_was_refused_at_sign_in_is_not_used(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    refused = connections.fingerprint(OTHER_KEY)
    stored = Connection("anthropic", "anthropic", api="anthropic", api_key=KEY, refused_key=refused)
    monkeypatch.setenv("ANTHROPIC_API_KEY", OTHER_KEY)

    assert stored.kwargs() == {"api_key": KEY}, "the stored key, not the one that was refused"
    assert connections.key_in_environment(stored) == ""
    assert connections.refused_in_environment(stored) == "ANTHROPIC_API_KEY"
    assert "ANTHROPIC_API_KEY in the environment was not accepted" in connections.describe(stored)
    assert OTHER_KEY not in refused and KEY not in refused, "a mark, never a key"

    connections.save(stored)
    assert connections.load()["anthropic"].refused_key == refused, "kept with the sign-in"

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-a-third-key-0000000000")
    assert stored.kwargs() == {}, "another key in the shell wins again"
    assert connections.refused_in_environment(stored) == ""


def test_a_key_is_taken_out_of_any_text_it_turns_up_in(monkeypatch: pytest.MonkeyPatch) -> None:
    connections.save(Connection("anthropic", "anthropic", api_key=KEY))
    monkeypatch.setenv("OPENAI_API_KEY", OTHER_KEY)

    cleaned = connections.scrub({"out": [f"key={KEY}", ("x", f"Bearer {OTHER_KEY}")], "n": 3})

    assert KEY not in str(cleaned) and OTHER_KEY not in str(cleaned)
    assert cleaned["out"][0] == f"key={connections.WITHHELD}"
    assert cleaned["n"] == 3
    assert connections.scrub("nothing secret here") == "nothing secret here"


def test_status_says_how_each_provider_is_reached_without_showing_a_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert login.summary(connections.status(Settings())) == ["Not signed in to any provider yet."]

    connections.save(Connection("anthropic", "anthropic", api_key=KEY, default_model="claude-x"))
    monkeypatch.setenv("OPENROUTER_API_KEY", OTHER_KEY)
    config = tmp_path / "oci-config"
    config.write_text("[SAMPLE]\nregion=us-ashburn-1\n", encoding="utf-8")
    monkeypatch.setenv("OCI_CONFIG_FILE", str(config))

    rows = connections.status(Settings())
    lines = login.summary(rows)

    # An Oracle Cloud configuration file alone is not a sign-in: it can hold
    # several profiles and says nothing of where the models are.
    assert [(row.name, row.source) for row in rows] == [
        ("anthropic", "stored"),
        ("openrouter", "environment"),
    ]
    assert "key ending cdef" in lines[0]
    assert KEY not in "\n".join(lines) and OTHER_KEY not in "\n".join(lines)

    # A profile named in the environment is one, and so is a provider block.
    monkeypatch.setenv("OCI_PROFILE", "SAMPLE")
    named = connections.status(Settings())[-1]
    assert (named.name, named.source, named.detail) == ("oci", "environment", "OCI_PROFILE is set")
    described = connections.status(Settings(providers={"oci": {"profile": "SAMPLE"}}))[-1]
    assert (described.name, described.source) == ("oci", "settings")


# ------------------------------------------------------------- trying a key --


def test_a_key_is_tried_against_the_endpoint(endpoint: Endpoint) -> None:
    good = login.check("openai", f"{endpoint.url}/v1", KEY)
    bad = login.check("openai", f"{endpoint.url}/v1", "sk-wrong-key-000000000000")
    no_list = login.check("openai", f"{endpoint.url}/nolist", KEY)
    claude = login.check("anthropic", f"{endpoint.url}/v1", KEY)

    assert good.ok is True and good.models == ("llama-test", "gpt-test", "claude-test")
    assert bad.ok is False and "sk-wrong" not in bad.detail
    assert no_list.ok is None and "404" in no_list.detail
    assert claude.ok is True
    path, headers = endpoint.seen[-1]
    sent = {name.lower(): value for name, value in headers.items()}
    assert path.startswith("/v1/models") and sent.get("x-api-key") == KEY
    assert sent.get("anthropic-version")


def test_a_key_is_not_sent_on_to_where_an_address_redirects(endpoint: Endpoint) -> None:
    found = login.check("openai", f"{endpoint.url}/redirect", KEY)

    assert found.ok is None and "redirects" in found.detail
    assert [path for path, _ in endpoint.seen] == ["/redirect/models"]


def test_an_endpoint_that_is_not_there_is_reported_without_the_key() -> None:
    found = login.check("openai", "http://127.0.0.1:9/v1", KEY)

    assert found.ok is None
    assert "could not be reached" in found.detail and KEY not in found.detail


def test_addresses_and_names() -> None:
    assert login.normal_url(" https://gw.example.com/v1/ ") == ("https://gw.example.com/v1", "")
    assert login.normal_url("gw.example.com")[1]
    assert login.normal_url("ftp://gw.example.com")[1]
    assert "Leave the key out" in login.normal_url("https://user:pass@gw.example.com")[1]
    assert login.suggested_name("https://api.acme-models.example.com/v1") == "acme-models"
    assert login.suggested_name("http://localhost:11434/v1") == "local"
    assert login.suggested_name("https://10.0.0.5/v1") == "gateway"
    # A provider's own word cannot name an endpoint, so it is not proposed as it is.
    assert login.suggested_name("https://api.anthropic.com/v1") == "my-anthropic"
    assert login.suggested_name("https://openrouter.ai/api/v1") == "my-openrouter"
    assert connections.api_root("anthropic", "https://proxy.example.com/v1/") == (
        "https://proxy.example.com"
    )
    assert connections.api_root("openai", "https://gw.example.com/v1") == (
        "https://gw.example.com/v1"
    )
    listed = ("text-embedding-9", "x-1", "gpt-9", "gpt-image-2", "x-2", "claude-9", "x-3", "x-4")
    assert login.offered_models(listed) == ["claude-9", "gpt-9", "x-1", "x-2"]


# ------------------------------------------------------------------ the flow --


def accepting(monkeypatch: pytest.MonkeyPatch, *good: str, models_: tuple[str, ...] = ()) -> list:
    """Have the provider accept only ``good`` keys. Returns the keys that were tried."""
    tried: list[tuple[str, str, str]] = []

    def check(api: str, base_url: str, key: str) -> login.Checked:
        tried.append((api, base_url, key))
        return login.Checked(True, "", models_) if key in good else login.Checked(False, "no")

    monkeypatch.setattr(login.key, "check", check)
    return tried


async def test_an_api_key_provider_is_connected_with_its_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tried = accepting(monkeypatch, KEY)
    prompter = Scripted("Anthropic", KEY)

    outcome = await login.login(prompter)

    assert outcome.message == "Connected Anthropic."
    assert outcome.model == "anthropic:claude-opus-5-5"
    assert tried == [("anthropic", "https://api.anthropic.com", KEY)]
    stored = connections.load()["anthropic"]
    assert stored.api_key == KEY and stored.base_url == ""
    question, secret, _ = prompter.asked[1]
    assert secret is True and "console.anthropic.com" in question
    assert prompter.asked[0][2] == [
        "OCI Generative AI",
        "OCI Dedicated AI Cluster",
        "Anthropic",
        "OpenAI",
        "OpenRouter",
        "Another endpoint",
    ]


async def test_a_sign_in_beside_a_key_the_provider_refuses_uses_the_key_that_was_accepted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The shell holds a key that no longer works. The sign-in is accepted, and
    # the first message after it must not go out with the shell's key.
    tried = accepting(monkeypatch, KEY)
    monkeypatch.setenv("ANTHROPIC_API_KEY", OTHER_KEY)

    outcome = await login.login(Scripted(KEY), provider="anthropic")

    made = outcome.connection
    assert made is not None and made.kwargs() == {"api_key": KEY}
    assert [key for _, _, key in tried] == [KEY, OTHER_KEY], "the shell's key is tried once"
    assert "which Anthropic did not accept: the stored key is used" in outcome.message
    assert "is used instead of the stored key" not in outcome.message
    assert connections.load()["anthropic"].kwargs() == {"api_key": KEY}, "and in a later session"


async def test_a_sign_in_beside_a_key_the_provider_accepts_leaves_the_shells_key_in_use(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tried = accepting(monkeypatch, KEY, OTHER_KEY)
    monkeypatch.setenv("ANTHROPIC_API_KEY", OTHER_KEY)

    outcome = await login.login(Scripted(KEY), provider="anthropic")

    made = outcome.connection
    assert made is not None and made.kwargs() == {} and made.refused_key == ""
    assert [key for _, _, key in tried] == [KEY, OTHER_KEY]
    assert "is used instead of the stored key until it is unset" in outcome.message


async def test_the_shells_key_is_not_tried_when_it_is_the_one_pasted_or_nothing_is_tried(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tried = accepting(monkeypatch, KEY)
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)

    same = await login.login(Scripted(KEY), provider="anthropic")
    assert same.connection is not None and [key for _, _, key in tried] == [KEY]

    monkeypatch.setenv("ANTHROPIC_API_KEY", OTHER_KEY)
    tried.clear()
    unchecked = await login.login(Scripted(), provider="anthropic", key=KEY, verify=False)
    assert unchecked.connection is not None and unchecked.connection.refused_key == ""
    assert tried == [], "a sign-in that tries nothing tries nothing"


async def test_a_rejected_key_is_asked_for_again_and_never_stored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    accepting(monkeypatch, KEY)

    retried = await login.login(Scripted("sk-wrong-key-000000000000", KEY), provider="anthropic")
    assert retried.connection is not None and retried.connection.api_key == KEY

    connections.remove("anthropic")
    prompter = Scripted("bad-key-0000001", "bad-key-0000002", "bad-key-0000003")
    refused = await login.login(prompter, provider="openai")

    assert refused.connection is None and "did not accept the key" in refused.message
    assert connections.load() == {}
    assert len(prompter.asked) == 3


async def test_leaving_any_question_stores_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    accepting(monkeypatch, KEY)

    for answers in ((None,), ("Anthropic", None), ("Another endpoint", None)):
        outcome = await login.login(Scripted(*answers))
        assert outcome.connection is None and "Nothing was stored" in outcome.message
    assert connections.load() == {}


async def test_a_provider_typed_by_name_is_found_and_an_unknown_one_is_asked_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    accepting(monkeypatch, KEY, models_=("vendor/gpt-9", "vendor/claude-9"))
    prompter = Scripted("no-such-provider", "groq", KEY, "vendor/claude-9")

    outcome = await login.login(prompter)

    assert outcome.model == "groq:vendor/claude-9"
    assert "no provider called 'no-such-provider'" in prompter.said[0]
    assert prompter.asked[-1][2] == ["vendor/claude-9", "vendor/gpt-9"], "models to start on"


async def test_an_endpoint_is_connected_with_a_url_and_a_key(endpoint: Endpoint) -> None:
    prompter = Scripted(
        "Another endpoint",
        "not a url",
        f"{endpoint.url}/v1/",
        "OpenAI-compatible",
        KEY,
        "my gateway",  # not a name: asked again
        "openai",  # a provider's name: asked again
        "gateway",
        "gpt-test",
    )

    outcome = await login.login(prompter)

    made = outcome.connection
    assert made is not None and outcome.model == "gateway:gpt-test"
    assert (made.provider, made.api, made.base_url) == ("custom", "openai", f"{endpoint.url}/v1")
    assert made.models == ("llama-test", "gpt-test", "claude-test")
    assert made.kind == "openai-compatible"
    assert "Write the address in full" in prompter.said[0]
    assert "starts with a letter" in prompter.said[1]
    assert "name of a provider" in prompter.said[-1]
    key_question = next(asked for asked in prompter.asked if asked[1])
    assert key_question[2] == ["No key"], "an endpoint of one's own may have no key"


async def test_an_endpoint_without_a_key_and_one_that_speaks_the_anthropic_api(
    endpoint: Endpoint, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(login.key, "check", lambda *args: login.Checked(True, "", ("m1",)))

    local = await login.login(
        Scripted("OpenAI-compatible", "No key", "local", "m1"), url="http://localhost:11434/v1"
    )
    claude = await login.login(
        Scripted("Anthropic", KEY, "proxy", "m1"), url="https://proxy.example.com"
    )

    assert local.connection is not None and local.connection.api_key == ""
    assert claude.connection is not None and claude.connection.kind == "anthropic"
    assert claude.connection.kwargs() == {"base_url": "https://proxy.example.com", "api_key": KEY}


async def test_an_anthropic_endpoint_written_with_v1_is_not_given_it_twice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The question's own example ends in /v1, and the Anthropic client adds that
    # part itself: passed on as written, every request went to /v1/v1/messages.
    tried = accepting(monkeypatch, KEY, models_=("m1",))

    made = await login.login(
        Scripted("Anthropic", KEY, "proxy", "m1"), url="https://proxy.example.com/v1"
    )

    assert made.connection is not None
    assert made.connection.base_url == "https://proxy.example.com/v1", "kept as it was written"
    assert made.connection.kwargs()["base_url"] == "https://proxy.example.com"
    assert tried == [("anthropic", "https://proxy.example.com/v1", KEY)]
    openai_like = Connection("gw", "custom", api_key=KEY, base_url="https://gw.example.com/v1")
    assert openai_like.kwargs()["base_url"] == "https://gw.example.com/v1"


async def test_the_name_proposed_for_an_endpoint_is_one_that_is_accepted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    accepting(monkeypatch, KEY, models_=("m1",))
    asker = Scripted("Anthropic", KEY, "my-anthropic", "m1")

    made = await login.login(asker, url="https://api.anthropic.com/v1")

    proposed = next(options for question, _, options in asker.asked if "short name" in question)
    assert proposed == ["my-anthropic"]
    assert made.connection is not None and made.connection.name == "my-anthropic"
    assert asker.said == [], "the proposed name was taken without a complaint"


async def test_a_key_is_not_sent_unprotected_without_being_asked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tried = accepting(monkeypatch, KEY)

    declined = await login.login(
        Scripted("OpenAI-compatible", KEY, "Cancel"), url="http://gw.example.com/v1"
    )

    assert declined.connection is None and tried == []


async def test_a_key_that_could_not_be_tried_is_stored_only_on_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(login.key, "check", lambda *args: login.Checked(None, "no network"))

    left = await login.login(Scripted(KEY, "Cancel"), provider="anthropic")
    kept_prompter = Scripted(KEY, "Store it")
    kept = await login.login(kept_prompter, provider="anthropic")

    assert left.connection is None
    assert kept.connection is not None and "without being tried" in kept.message
    assert "no network" in kept_prompter.asked[-1][0]


async def test_everything_given_up_front_asks_nothing(endpoint: Endpoint) -> None:
    outcome = await login.login(
        Scripted(),
        url=f"{endpoint.url}/v1",
        api="openai",
        name="gateway",
        model="gpt-test",
        key=KEY,
    )
    wrong = await login.login(
        Scripted(), url=f"{endpoint.url}/v1", api="openai", name="other", model="m", key="nope-000"
    )
    unknown = await login.login(Scripted(), provider="nothing-like-this")

    assert outcome.model == "gateway:gpt-test"
    assert wrong.connection is None and "did not accept the key" in wrong.message
    assert unknown.connection is None and "no provider called" in unknown.message
    assert list(connections.load()) == ["gateway"]


async def test_oracle_cloud_is_connected_with_a_profile_and_the_browser_sign_in(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    tenancy = "ocid1.tenancy.oc1..exampletenancy"
    config = tmp_path / "oci-config"
    config.write_text(
        f"[WORK]\nregion=us-ashburn-1\ntenancy={tenancy}\nsecurity_token_file=/tmp/token\n"
        f"[KEYED]\nregion=eu-frankfurt-1\ntenancy={tenancy}\nkey_file=/tmp/key.pem\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("OCI_CONFIG_FILE", str(config))
    monkeypatch.setattr(onpath, "find", lambda name, **_: "/usr/bin/oci")
    opened: list[tuple[str, str]] = []

    async def expired(profile: str) -> bool:
        return False

    async def sign_in(profile: str, region: str) -> tuple[bool, str]:
        opened.append((profile, region))
        return True, ""

    monkeypatch.setattr(login.oci, "oci_session_valid", expired)
    monkeypatch.setattr(login.oci, "oci_sign_in", sign_in)
    prompter = Scripted("WORK", "us-chicago-1", "The tenancy", "openai.gpt-4.1")

    outcome = await login.login(prompter, provider="codex")

    assert opened == [("WORK", "us-ashburn-1")], "an expired session opens the browser"
    assert "Opening the browser" in prompter.said[0]
    assert prompter.asked[0][2] == ["WORK", "KEYED", "New browser sign-in"]
    made = outcome.connection
    assert made is not None and outcome.model == "oci:openai.gpt-4.1"
    assert made.kwargs() == {
        "profile": "WORK",
        "region": "us-chicago-1",
        "compartment_id": tenancy,
        "auth_type": "security_token",
    }

    keyed = await login.login(
        Scripted("KEYED", "us-chicago-1", "ocid1.compartment.oc1..example", "openai.gpt-5.5"),
        provider="oci",
    )
    assert len(opened) == 1, "a profile with an API key needs no browser"
    assert keyed.connection is not None
    assert keyed.connection.options["auth_type"] == "api_key"
    assert keyed.connection.options["compartment_id"] == "ocid1.compartment.oc1..example"


async def test_oracle_cloud_says_what_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(onpath, "find", lambda name, **_: None)

    outcome = await login.login(Scripted(), provider="oci")

    assert outcome.connection is None and "Neither was found" in outcome.message


def test_signing_out_removes_the_stored_sign_in_and_says_what_still_works(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connections.save(Connection("anthropic", "anthropic", api_key=KEY))
    monkeypatch.setenv("ANTHROPIC_API_KEY", OTHER_KEY)

    said = login.logout("claude")

    assert "Signed out of Anthropic" in said and "ANTHROPIC_API_KEY is still set" in said
    assert "sessions go on using it" in said
    assert "works" not in said, "nothing tried the key, so nothing says that it works"
    assert connections.load() == {}
    assert "no stored sign-in called 'claude'" in login.logout("claude")


def test_signing_out_beside_a_key_that_was_refused_says_that_it_was(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    refused = connections.fingerprint(OTHER_KEY)
    connections.save(Connection("anthropic", "anthropic", api_key=KEY, refused_key=refused))
    monkeypatch.setenv("ANTHROPIC_API_KEY", OTHER_KEY)

    said = login.logout("anthropic")

    assert "Anthropic did not accept it at the last sign-in" in said
    assert "sessions go on using it" not in said


# ----------------------------------------------------------------- the models --


def test_a_model_string_may_name_a_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    connections.save(
        Connection(
            "gateway",
            "custom",
            api_key=KEY,
            base_url="https://gw.example.com/v1",
            models=tuple(f"m{n}" for n in range(12)),
            default_model="m0",
        )
    )
    connections.save(
        Connection("proxy", "custom", api="anthropic", api_key=KEY, base_url="https://p")
    )
    built: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(
        models, "get_model", lambda name, **kw: built.append((name, kw)) or object()
    )

    assert models.validate("gateway:anything") == "gateway:anything"
    assert models.kind_of("gateway:m0") == "openai-compatible"
    assert models.sdk_name("gateway:m0") == "openai-compatible:m0"
    assert models.sdk_name("anthropic:claude-opus-5-5") == "anthropic:claude-opus-5-5"
    assert models.info("proxy:claude-opus-5-5").provider == "anthropic"
    assert models.info("proxy:claude-opus-5-5").context_window == 1_000_000

    models.build_model("gateway:m3", Settings())
    models.build_model("proxy:claude-opus-5-5", Settings())

    assert built[0] == (
        "openai-compatible:m3",
        {"base_url": "https://gw.example.com/v1", "api_key": KEY},
    )
    assert built[1][0] == "anthropic:claude-opus-5-5"
    assert built[1][1] == {
        "base_url": "https://p",
        "api_key": KEY,
        "prompt_cache": True,
        # The level the model usually runs at is named, not left to the endpoint.
        "reasoning": {"effort": "medium"},
    }

    offered = models.choices("demo:coder", Settings())
    assert offered[0] == "demo:coder"
    assert "gateway:m0" in offered and "gateway:m7" in offered and "gateway:m8" not in offered

    with pytest.raises(models.ModelError) as unknown:
        models.validate("nowhere:m")
    assert "Your connections: gateway, proxy" in str(unknown.value)


def test_the_settings_file_wins_over_the_stored_sign_in(monkeypatch: pytest.MonkeyPatch) -> None:
    connections.save(
        Connection(
            "oci",
            "oci",
            api="oci",
            options={"profile": "WORK", "region": "us-chicago-1", "compartment_id": "ocid1.a"},
        )
    )
    settings = Settings(providers={"oci": {"region": "eu-frankfurt-1"}})

    assert models.provider_kwargs("oci:openai.gpt-4.1", settings) == {
        "profile": "WORK",
        "region": "eu-frankfurt-1",
        "compartment_id": "ocid1.a",
    }


def test_an_oracle_cloud_configuration_file_alone_starts_no_session(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # What most Oracle people have before they ever sign in here. Taking it for
    # a sign-in started a session on a model that then could not be set up.
    config = tmp_path / "oci-config"
    config.write_text("[DEFAULT]\nregion=us-ashburn-1\n", encoding="utf-8")
    monkeypatch.setenv("OCI_CONFIG_FILE", str(config))

    assert connections.unsigned_start(Settings()) == ""
    assert connections.can_start(Settings()) is False
    assert models.detect_default(Settings()) is None
    with pytest.raises(models.ModelError, match="No model is connected yet"):
        models.choose_model(Settings())


#: The chat models on the public list of OCI Generative AI's pretrained models.
ON_THE_SERVICES_LIST = frozenset(
    {
        "cohere.command-a-03-2025",
        "cohere.command-a-reasoning",
        "cohere.command-a-vision",
        "google.gemini-2.5-flash",
        "google.gemini-2.5-flash-lite",
        "google.gemini-2.5-pro",
        "meta.llama-3.3-70b-instruct",
        "meta.llama-4-maverick-17b-128e-instruct-fp8",
        "meta.llama-4-scout-17b-16e-instruct",
        "openai.gpt-oss-120b",
        "openai.gpt-oss-20b",
        "xai.grok-4.3",
        "xai.grok-4.6",
        "xai.grok-4.7",
    }
)


def test_every_oracle_cloud_model_the_product_names_is_on_the_services_list() -> None:
    from locus_code.engine import websearch
    from locus_code.engine.autocheck.base import _SMALL
    from locus_code.engine.login.base import OCI_MODELS

    oci = connections.provider("oci")
    assert oci is not None
    named = {
        *OCI_MODELS,
        *(name.removeprefix("oci:") for name in models.SUGGESTED["oci"]),
        models.PROVIDER_DEFAULTS["oci"].removeprefix("oci:"),
        oci.default_model,
        *(name for name, _ in _SMALL["oci"]),
    }
    assert named <= ON_THE_SERVICES_LIST, sorted(named - ON_THE_SERVICES_LIST)
    # A session starts on the model the sign-in offers first.
    assert models.PROVIDER_DEFAULTS["oci"] == f"oci:{OCI_MODELS[0]}" == f"oci:{oci.default_model}"
    # No model is assumed to search the web there: the settings name one.
    assert "oci" not in websearch.DEFAULT_MODELS


def test_what_the_settings_or_the_environment_sign_in_to_starts_a_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    described = Settings(providers={"oci": {"profile": "WORK", "region": "us-chicago-1"}})
    assert connections.can_start(described) is True
    assert models.choose_model(described) == models.PROVIDER_DEFAULTS["oci"]

    assert connections.can_start(Settings(model="anthropic:claude-haiku-5-5")) is True

    monkeypatch.setenv("LOCUS_OCI_PROFILE", "WORK")
    assert connections.oci_profile_in_environment() == "LOCUS_OCI_PROFILE"
    assert models.detect_default(Settings()) == models.PROVIDER_DEFAULTS["oci"]
    monkeypatch.delenv("LOCUS_OCI_PROFILE")

    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    assert connections.unsigned_start(Settings()) == "anthropic"
    assert models.detect_default(Settings()) == models.PROVIDER_DEFAULTS["anthropic"]
    monkeypatch.setenv("OPENAI_API_KEY", OTHER_KEY)
    assert connections.unsigned_start(Settings()) == "openai"


def test_a_new_session_starts_on_the_provider_signed_in_to_last() -> None:
    assert models.detect_default() is None
    assert connections.can_start(Settings()) is False

    connections.save(
        Connection("anthropic", "anthropic", api_key=KEY, default_model="claude-opus-5-5",
                   added="2026-01-01T00:00:00Z")
    )  # fmt: skip
    connections.save(
        Connection("gateway", "custom", base_url="https://g", default_model="m1",
                   added="2026-02-01T00:00:00Z")
    )  # fmt: skip

    assert models.detect_default() == "gateway:m1"
    assert connections.can_start(Settings()) is True
    assert models.choose_model(Settings(model="anthropic:claude-haiku-5-5")) == (
        "anthropic:claude-haiku-5-5"
    ), "a model named in the settings still comes first"


def test_a_rejected_sign_in_says_how_to_sign_in_again(monkeypatch: pytest.MonkeyPatch) -> None:
    error = "Error code: 401 - invalid x-api-key"
    assert "/login anthropic" in models.sign_in_hint("anthropic:claude-opus-5-5", error, Settings())
    assert "/login oci" in models.sign_in_hint("oci:openai.gpt-4.1", error, Settings())
    assert models.sign_in_hint("anthropic:claude-opus-5-5", "timeout", Settings()) == ""

    monkeypatch.setenv("ANTHROPIC_API_KEY", OTHER_KEY)
    hint = models.sign_in_hint("anthropic:claude-opus-5-5", error, Settings())
    assert "ANTHROPIC_API_KEY" in hint and OTHER_KEY not in hint
    assert "/login anthropic" in hint, "a sign-in is enough: a session cannot unset a variable"
    assert "unset" not in hint


def test_a_refused_key_the_provider_repeats_is_not_shown_or_kept() -> None:
    from locus_code.engine.session.common import _error_text

    connections.save(Connection("openai", "openai", api_key=KEY))
    masked = KEY[:8] + "*" * 20 + KEY[-4:]
    refused = RuntimeError(
        "Error code: 401 - {'error': {'message': 'Incorrect API key provided: "
        f"{masked}. You can find your API key at https://platform.openai.com/account/api-keys.'"
        f"}}}} (sent {KEY})"
    )

    said = _error_text(refused)

    assert KEY not in said and masked not in said and KEY[-4:] not in said
    assert "Incorrect API key provided." in said and connections.WITHHELD in said
    assert "/login openai" in models.sign_in_hint("openai:gpt-4.1", said, Settings())


# ----------------------------------------------------------- the agent's reach --


def kept_by(session: Session) -> str:
    """Everything the session wrote to its own folder."""
    return "\n".join(
        file.read_text(encoding="utf-8", errors="replace")
        for file in session.store.dir.rglob("*")
        if file.is_file()
    )


async def test_the_agent_cannot_read_the_store_and_never_sees_a_key(
    project: Path, home: Path
) -> None:
    connections.save(Connection("anthropic", "anthropic", api_key=KEY))
    store = home / "credentials.json"
    (project / "notes.txt").write_text(f"token: {KEY}\n", encoding="utf-8")
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="auto")
    try:
        asked = json.dumps({"tool": "read", "args": {"path": str(store)}})
        await session.prompt(say(f"json {asked}"))
        refused = host.by_tool("read")[-1]
        await session.prompt(say('json {"tool": "bash", "args": {"command": "cat notes.txt"}}'))
        ran = host.by_tool("bash")[-1]
        shell = await session.shell("cat notes.txt")
    finally:
        await session.close()

    assert refused.is_error and refused.summary == "Refused"
    assert connections.WITHHELD in (ran.text or "")
    assert connections.WITHHELD in shell["output"]
    assert KEY not in kept_by(session) and KEY not in str(host.tools) and KEY not in host.text


# ------------------------------------------------------------------- /login --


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


async def test_login_inside_a_session_connects_a_provider_and_moves_to_it(
    project: Path, endpoint: Endpoint
) -> None:
    host = AskingHost(
        "Another endpoint", f"{endpoint.url}/v1", "OpenAI-compatible", KEY, "gateway", "gpt-test",
        "Yes",
    )  # fmt: skip
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    try:
        assert {"login", "logout"} <= {c.name for c in session.command_infos()}
        await session.prompt(say("/login"))
        signed = session.status()["signedIn"]
    finally:
        await session.close()

    asked = [questions[0] for questions in host.questions]
    assert [q.secret for q in asked] == [False, False, False, True, False, False, False]
    assert asked[3].as_dict()["secret"] is True and "secret" not in asked[0].as_dict()
    assert session.model == "gateway:gpt-test"
    assert host.models[-1] == "gateway:gpt-test", "the model list is sent again"
    assert host.notices[0][:2] == ("info", "Connected gateway.")
    assert signed == [
        {
            "name": "gateway",
            "label": "gateway",
            "source": "stored",
            "detail": f"{endpoint.url}/v1, key ending cdef",
        }
    ]
    everything = json.dumps([host.notices, host.user, host.texts, signed])
    assert KEY not in everything and KEY not in kept_by(session)


async def test_login_can_be_left_and_can_stay_on_the_current_model(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    accepting(monkeypatch, KEY)
    host = AskingHost(None, KEY, "No")
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    try:
        await session.prompt(say("/login"))
        left = list(host.notices)
        await session.prompt(say("/login anthropic"))
        await session.prompt(say("/login status"))
    finally:
        await session.close()

    assert left[-1][1] == "Not signed in" and "Nothing was stored" in left[-1][2]
    assert session.model == "demo:coder"
    assert "anthropic" in connections.load()
    assert host.notices[-1][1] == "Signed in" and "Anthropic (anthropic)" in host.notices[-1][2]


async def test_login_is_sent_to_a_terminal_when_the_client_cannot_hide_a_key(
    project: Path,
) -> None:
    host = RecordingHost()  # asks, but would show what is typed
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    try:
        await session.prompt(say("/login anthropic"))
    finally:
        await session.close()

    assert host.questions == []
    assert host.notices[-1][1] == "Sign in from a terminal"
    assert "locus login" in host.notices[-1][2]


async def test_logout_inside_a_session(project: Path) -> None:
    connections.save(Connection("anthropic", "anthropic", api_key=KEY))
    connections.save(Connection("gateway", "custom", base_url="https://g", default_model="m"))
    host = AskingHost("gateway")
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    try:
        await session.prompt(say("/logout"))
        first = host.notices[-1]
        await session.prompt(say("/logout"))
        second = host.notices[-1]
        await session.prompt(say("/logout"))
    finally:
        await session.close()

    assert [o["label"] for o in host.questions[0][0].options] == ["anthropic", "gateway"]
    assert "Signed out of gateway" in first[1]
    assert "Signed out of Anthropic" in second[1], "the only one left needs no question"
    assert host.notices[-1][1] == "Nothing to sign out of"
    assert connections.load() == {}


# ----------------------------------------------------------- locus login --


def test_login_from_a_script_takes_the_key_on_standard_input(
    endpoint: Endpoint, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(KEY + "\n"))
    code = cli.main(
        ["login", "--url", f"{endpoint.url}/v1", "--name", "gateway", "--model", "gpt-test",
         "--key-stdin"]
    )  # fmt: skip
    first = capsys.readouterr()

    monkeypatch.setattr("sys.stdin", io.StringIO("sk-wrong-key-000000000000"))
    wrong = cli.main(
        ["login", "--url", f"{endpoint.url}/v1", "--name", "other", "--model", "m", "--key-stdin"]
    )
    second = capsys.readouterr()

    monkeypatch.setattr("sys.stdin", io.StringIO(KEY))
    unasked = cli.main(["login", "--url", f"{endpoint.url}/v1", "--name", "third", "--key-stdin"])
    third = capsys.readouterr()

    assert code == 0 and "Connected gateway." in first.out
    assert "Sessions start on gateway:gpt-test" in first.out
    assert wrong == 1 and "did not accept the key" in second.err
    assert unasked == 1 and "could not be asked without a terminal" in third.err
    assert list(connections.load()) == ["gateway"]
    assert KEY not in first.out + first.err + second.err + third.err


def test_login_needs_a_terminal_or_a_key_on_standard_input(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(""))

    assert cli.main(["login", "anthropic"]) == 2
    assert "--key-stdin" in capsys.readouterr().err
    assert cli.main(["login", "--key-stdin"]) == 2
    assert "needs the provider" in capsys.readouterr().err


def test_the_terminal_asks_with_numbers_and_hides_a_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    accepting(monkeypatch, KEY)
    typed = iter(["9", "3"])
    hidden: list[str] = []

    def secret(prompt: str = "") -> str:
        hidden.append(prompt)
        return KEY

    monkeypatch.setattr("builtins.input", lambda prompt="": next(typed))
    monkeypatch.setattr("getpass.getpass", secret)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True, raising=False)

    code = cli.main(["login"])
    out = capsys.readouterr().out

    assert code == 0 and "Connected Anthropic." in out
    assert "  3. Anthropic" in out and "Type a number from 1 to 6." in out
    assert hidden == ["> "], "the key is read without being echoed"
    assert KEY not in out


def at_a_terminal(
    monkeypatch: pytest.MonkeyPatch, typed: list[str], hidden: list[Any], *, columns: int = 100
) -> None:
    """A person at a terminal ``columns`` wide: what they type, and what they type unseen."""
    shown, unseen = iter(typed), iter(hidden)

    def secret(prompt: str = "") -> str:
        answer = next(unseen)
        if isinstance(answer, BaseException):
            raise answer
        return str(answer)

    monkeypatch.setattr("builtins.input", lambda prompt="": next(shown))
    monkeypatch.setattr("getpass.getpass", secret)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True, raising=False)
    monkeypatch.setattr(
        shutil, "get_terminal_size", lambda fallback=(80, 24): os.terminal_size((columns, 24))
    )


def test_the_terminal_folds_its_sentences_between_words(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    accepting(monkeypatch, KEY)
    at_a_terminal(monkeypatch, ["3"], [KEY], columns=60)

    assert cli.main(["login"]) == 0
    out = capsys.readouterr().out

    # A line runs past the edge only when it is one word: an address, or the store's path.
    assert all(len(line) < 60 or " " not in line.strip() for line in out.splitlines())
    assert "https://console.anthropic.com/settings/keys." in out, "an address is never cut"
    assert "  Leave empty to cancel." in out, "a question without choices says how to leave it"
    assert KEY not in out


def test_the_store_is_named_from_the_home_folder() -> None:
    from locus_code.cli.signin import _place

    # With the slash of the system: ~/.locus/credentials.json, ~\.locus\credentials.json.
    kept = Path(".locus") / "credentials.json"
    assert _place(Path.home() / kept) == f"~{os.sep}{kept}"
    elsewhere = Path("/somewhere/else/credentials.json")
    assert _place(elsewhere) == str(elsewhere)


def test_the_first_run_goes_back_to_the_providers_when_a_question_is_left_empty(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Anthropic is chosen, its key is left empty: the providers are offered
    # again, and OpenAI is connected, without starting the program again.
    accepting(monkeypatch, KEY)
    at_a_terminal(monkeypatch, ["3", "4"], ["", KEY])

    assert cli._first_run() == 0
    out = capsys.readouterr().out

    assert out.count("Which provider do you want to connect?") == 2
    assert "Leave empty to go back." in out
    assert "Choose another way to connect, or leave empty to stop." in out
    assert "Connected OpenAI." in out and KEY not in out
    assert set(connections.load()) == {"openai"}


def test_the_first_run_ends_at_the_list_of_providers_or_on_ctrl_c(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    at_a_terminal(monkeypatch, [""], [])
    assert cli._first_run() == 2
    left = capsys.readouterr().out
    assert left.count("Which provider do you want to connect?") == 1
    assert "No model is connected." in left and "locus --model demo:coder" in left

    # Ctrl+C at a later question ends it too: it does not go back to the list.
    at_a_terminal(monkeypatch, ["3"], [KeyboardInterrupt()])
    assert cli._first_run() == 2
    assert capsys.readouterr().out.count("Which provider do you want to connect?") == 1
    assert connections.load() == {}


def test_status_logout_and_doctor_on_the_command_line(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["login", "--status"]) == 0
    assert "Not signed in to any provider yet." in capsys.readouterr().out
    assert cli.main(["logout"]) == 0
    assert "No sign-in is stored" in capsys.readouterr().out

    connections.save(
        Connection("anthropic", "anthropic", api_key=KEY, default_model="claude-opus-5-5")
    )
    connections.save(Connection("gateway", "custom", base_url="https://g", default_model="m"))

    assert cli.main(["login", "--status"]) == 0
    status = capsys.readouterr().out
    assert "Anthropic (anthropic): signed in, key ending cdef" in status and KEY not in status
    cli.main(["doctor"])
    doctor = capsys.readouterr().out
    assert "signed in" in doctor and "gateway (gateway)" in doctor and KEY not in doctor
    assert cli.main(["logout"]) == 2, "several are stored: which one has to be said"
    assert "Say which" in capsys.readouterr().out
    assert cli.main(["logout", "nothing"]) == 1
    capsys.readouterr()
    assert cli.main(["logout", "--all"]) == 0
    assert connections.load() == {}


def test_login_takes_the_provider_as_a_word(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    tried = accepting(monkeypatch, KEY)
    monkeypatch.setattr("sys.stdin", io.StringIO(KEY))

    assert cli.main(["login", "claude", "--key-stdin"]) == 0, "a usual word for the provider"

    said = capsys.readouterr()
    assert "Connected Anthropic." in said.out and KEY not in said.out + said.err
    assert [(api, key) for api, _, key in tried] == [("anthropic", KEY)]
    assert list(connections.load()) == ["anthropic"]


def test_login_is_told_which_api_an_endpoint_speaks(
    endpoint: Endpoint, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(KEY))

    code = cli.main(
        ["login", "--url", f"{endpoint.url}/v1", "--api", "anthropic", "--name", "proxy",
         "--model", "claude-test", "--key-stdin"]
    )  # fmt: skip
    said = capsys.readouterr()

    assert code == 0 and "Sessions start on proxy:claude-test" in said.out
    made = connections.load()["proxy"]
    assert (made.api, made.kind) == ("anthropic", "anthropic")
    path, headers = endpoint.seen[-1]
    sent = {name.lower(): value for name, value in headers.items()}
    # Tried the way that API takes a key, not as a bearer token.
    assert path == "/v1/models?limit=1000"
    assert sent["x-api-key"] == KEY and "authorization" not in sent
    assert KEY not in said.out + said.err


def test_login_stores_a_key_untried_when_told_not_to_check(
    endpoint: Endpoint, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    wrong = "sk-wrong-key-000000000000"
    arguments = ["login", "--url", f"{endpoint.url}/v1", "--name", "later", "--model", "m"]

    monkeypatch.setattr("sys.stdin", io.StringIO(wrong))
    checked = cli.main([*arguments, "--key-stdin"])
    refused = capsys.readouterr()
    assert checked == 1 and "did not accept the key" in refused.err
    assert connections.load() == {} and len(endpoint.seen) == 1

    monkeypatch.setattr("sys.stdin", io.StringIO(wrong))
    unchecked = cli.main([*arguments, "--key-stdin", "--no-check"])
    kept = capsys.readouterr()
    assert unchecked == 0 and "Connected later. The key was stored without being tried." in kept.out
    assert connections.load()["later"].api_key == wrong
    assert len(endpoint.seen) == 1, "the endpoint was not asked a second time"


def test_login_offers_every_provider_when_asked_for_all_of_them(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    accepting(monkeypatch, KEY)
    catalog = connections.providers()
    groq = next(spec for spec in catalog if spec.id == "groq")
    number = catalog.index(groq) + 1
    assert number > connections.USUAL, "not one of the usual ones"
    monkeypatch.setattr("getpass.getpass", lambda prompt="": KEY)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True, raising=False)

    typed = iter([str(number), ""])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(typed))
    assert cli.main(["login", "--model", "llama-test"]) == 1, "left at the menu"
    usual = capsys.readouterr().out
    assert "Type a number from 1 to 6." in usual and f"  {number}. " not in usual

    typed = iter([str(number)])
    assert cli.main(["login", "--all", "--model", "llama-test"]) == 0
    every = capsys.readouterr().out
    assert f"  {number}. {groq.label}" in every and f"  {len(catalog)}. " in every
    assert f"Connected {groq.label}." in every
    assert list(connections.load()) == ["groq"]


def test_logout_removes_the_sign_in_that_is_named_and_no_other(
    capsys: pytest.CaptureFixture[str],
) -> None:
    connections.save(Connection("anthropic", "anthropic", api_key=KEY))
    connections.save(Connection("gateway", "custom", base_url="https://g", default_model="m"))

    assert cli.main(["logout", "gateway"]) == 0
    assert "Signed out of gateway" in capsys.readouterr().out
    assert list(connections.load()) == ["anthropic"]

    assert cli.main(["logout", "gateway"]) == 1
    assert "no stored sign-in called 'gateway'" in capsys.readouterr().out
    assert list(connections.load()) == ["anthropic"]


def test_a_first_run_with_nothing_connected_says_how_to_sign_in(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(project)
    monkeypatch.setattr("sys.stdin", io.StringIO(""))

    assert cli._nothing_connected(project) is True
    assert cli.main([]) == 2
    assert "locus login" in capsys.readouterr().err

    connections.save(Connection("gateway", "custom", base_url="https://g", default_model="m"))
    assert cli._nothing_connected(project) is False


def test_an_oracle_cloud_configuration_file_alone_is_a_first_run(
    project: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = tmp_path / "oci-config"
    config.write_text("[DEFAULT]\nregion=us-ashburn-1\n", encoding="utf-8")
    monkeypatch.setenv("OCI_CONFIG_FILE", str(config))

    assert cli._nothing_connected(project) is True

    monkeypatch.setenv("OCI_PROFILE", "DEFAULT")
    assert cli._nothing_connected(project) is False


def test_an_oracle_cloud_model_with_no_sign_in_says_how_to_sign_in() -> None:
    # Named with --model on a machine that never signed in: plain words, not
    # the SDK's message about arguments nobody wrote.
    with pytest.raises(models.ModelError) as refused:
        models.build_model("oci:openai.gpt-4.1", Settings())

    assert "no Oracle Cloud sign-in is set up yet" in str(refused.value)
    assert "locus login oci" in str(refused.value)
