# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The media tools in a session: who signs a request, and what the gate makes of a call."""

from __future__ import annotations

import base64
import json
import struct
from pathlib import Path
from typing import Any

import httpx
import pytest

from conftest import RecordingHost, say
from locus_code.engine import connections, media, mediasign
from locus_code.engine.session import Session
from locus_code.engine.settings import Settings, load_settings, trust

KEY = "-".join(("fixture", "key", "two", "0123456789"))
ROUTER = "https://openrouter.ai/api/v1"


def png(width: int = 2, height: int = 3) -> bytes:
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + header + bytes(4) + bytes(40)


def call(tool: str, **args: Any) -> list[dict[str, Any]]:
    return say("json " + json.dumps({"tool": tool, "args": args}))


class Net:
    def __init__(self) -> None:
        self.seen: list[httpx.Request] = []

    async def _handle(self, request: httpx.Request) -> httpx.Response:
        await request.aread()
        self.seen.append(request)
        if request.method == "POST" and str(request.url) == f"{ROUTER}/images":
            picture = base64.b64encode(png()).decode("ascii")
            return httpx.Response(200, json={"data": [{"b64_json": picture}]})
        return httpx.Response(599, json={"error": {"message": "no answer in this test"}})

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)


@pytest.fixture(autouse=True)
def no_keys(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for spec in connections.providers():
        if spec.key_env:
            monkeypatch.delenv(spec.key_env, raising=False)
    # No Oracle Cloud profile either: the test machine's own is not this test's.
    monkeypatch.setenv("OCI_CONFIG_FILE", str(tmp_path / "no-oci-config"))


# ------------------------------------------------------------- who signs --


def test_nobody_signed_in_signs_nothing() -> None:
    answer = mediasign.key_for(Settings)
    assert [answer(name) for name in media.ORDER] == [None, None, None, None]
    assert answer("anthropic") is None and answer("no-such") is None


def test_a_key_in_the_providers_own_variable_signs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    answer = mediasign.key_for(Settings)
    signed = answer("openrouter")
    assert signed is not None and signed.key == KEY
    assert signed.base_url == "", "the usual address is the media module's to know"
    assert KEY not in repr(signed)
    assert answer("anthropic") is None, "Claude makes no media"
    assert answer("openai") is None


def test_a_stored_sign_in_signs_with_its_key_and_its_own_address() -> None:
    connections.save(connections.Connection(name="openai", provider="openai", api_key=KEY))
    gateway = connections.Connection(
        name="studio", provider="custom", api_key=KEY, base_url="http://localhost:9000/v1"
    )
    connections.save(gateway)
    answer = mediasign.key_for(Settings)
    usual = answer("openai")
    assert usual is not None and (usual.key, usual.base_url) == (KEY, "")
    own = answer("studio")
    assert own is not None and (own.key, own.base_url) == (KEY, "http://localhost:9000/v1")


def test_oracle_cloud_requests_are_signed_not_keyed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from locus.models.providers.oci import openai_compat as oc

    built: list[dict[str, Any]] = []

    def auth(**given: Any) -> Any:
        built.append(given)
        return httpx.BasicAuth("signer", "stand-in")

    monkeypatch.setattr(oc, "build_oci_request_auth", auth)
    monkeypatch.setattr(oc, "resolve_oci_compartment", lambda given, **_: given or "tenancy")
    settings = Settings()
    settings.providers["oci"] = {"profile": "SAMPLE", "region": "eu-frankfurt-1"}
    answer = mediasign.key_for(lambda: settings)

    first, second = answer("oci"), answer("oci")
    assert first is not None and first is second, "the signer is built once"
    assert first.key == "" and first.auth is not None
    assert "eu-frankfurt-1" in first.base_url and first.base_url.endswith("/openai/v1")
    assert built == [
        {
            "profile": "SAMPLE",
            "auth_type": None,
            "compartment_id": "tenancy",
            "config_file": "~/.oci/config",
        }
    ]

    monkeypatch.setattr(oc, "build_oci_request_auth", lambda **_: 1 / 0)
    settings.providers["oci"] = {"profile": "OTHER"}
    assert answer("oci") is None, "a sign-in that cannot be built is no sign-in"


def test_a_project_that_is_not_trusted_cannot_choose_the_media_model(project: Path) -> None:
    directory = project / ".locus"
    directory.mkdir()
    (directory / "settings.json").write_text(json.dumps({"media": {"video": "openrouter:x/y"}}))
    loaded = load_settings(project)
    assert loaded.media == {}
    assert any("pictures, speech and video" in held for held in loaded.withheld)
    trust(project)
    assert load_settings(project).media == {"video": "openrouter:x/y"}


# ------------------------------------------------------------ in a session --


async def making(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode: str = "default",
    answer: str = "allow_once",
) -> tuple[Session, RecordingHost, Net]:
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    host = RecordingHost(answer=answer)
    net = Net()
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode=mode)
    session._media_transport = net.transport
    session._build()
    return session, host, net


async def test_no_media_tools_without_a_provider_that_makes_media(project: Path) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    assert not set(media.TOOLS) & set(session.status()["tools"])
    await session.close()


async def test_the_setting_turns_the_tools_off(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", KEY)
    (home / "settings.json").write_text(json.dumps({"media": False}))
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    assert not set(media.TOOLS) & set(session.status()["tools"])
    await session.close()


async def test_a_picture_is_asked_about_made_saved_and_recorded(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, host, net = await making(project, monkeypatch)
    assert set(media.TOOLS) <= set(session.status()["tools"])

    await session.prompt(call("generate_image", prompt="a red circle\non white"))

    (asked,) = host.requests
    assert asked.reason == "a media model makes it, billed to your account"
    assert asked.view.title == "Image(a red circle on white)"
    assert asked.rule == "generate_image"
    (made,) = host.by_tool("generate_image")
    assert made.status == "completed" and not made.is_error
    saved = project / "generated" / "a-red-circle-on-white.png"
    assert saved.read_bytes() == png()
    assert (made.summary or "").startswith("generated/a-red-circle-on-white.png: a PNG picture")
    (request,) = net.seen
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert KEY not in json.dumps([made.summary, made.text, made.raw_input])

    (artifact,) = session.ledger.produced.artifacts
    assert artifact.path == "generated/a-red-circle-on-white.png"
    assert artifact.title == "Image: a red circle on white"
    await session.close()


async def test_a_declined_picture_costs_nothing(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, host, net = await making(project, monkeypatch, answer="reject_once")
    await session.prompt(call("generate_image", prompt="a red circle"))
    assert len(host.requests) == 1 and net.seen == []
    assert not (project / "generated").exists()
    assert session.ledger.produced.artifacts == []
    await session.close()


async def test_plan_mode_makes_nothing_and_auto_mode_does_not_ask(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, host, net = await making(project, monkeypatch, mode="plan")
    await session.prompt(call("generate_image", prompt="a red circle"))
    assert host.requests == [] and net.seen == []
    (refused,) = host.by_tool("generate_image")
    assert refused.status == "failed"

    await session.set_mode("auto")
    await session.prompt(call("generate_image", prompt="a blue square"))
    assert host.requests == [] and len(net.seen) == 1
    assert (project / "generated" / "a-blue-square.png").exists()
    await session.close()


async def test_a_failure_is_shown_as_one_and_records_nothing(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, host, _ = await making(project, monkeypatch, mode="auto")
    await session.prompt(call("generate_speech", text="Hello from the test."))
    (failed,) = host.by_tool("generate_speech")
    assert failed.title == "Speech(Hello from the test.)"
    assert failed.is_error and (failed.summary or "").startswith("Error:")
    assert session.ledger.produced.artifacts == []
    await session.close()
