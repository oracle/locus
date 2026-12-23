# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Pictures, speech and video: who is asked, what is sent, and where the file goes.

No request leaves the machine: every test answers from a table through
``httpx.MockTransport``. The keys are made up, and put together from parts.
"""

from __future__ import annotations

import base64
import json
import struct
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from locus_code.engine import media
from locus_code.engine import media_wire as wire

KEY = "-".join(("fixture", "key", "one", "0123456789"))

OPENAI = "https://api.openai.com/v1"
ROUTER = "https://openrouter.ai/api/v1"
REGION = "https://eu.openrouter.ai/api/v1"
GOOGLE = "https://generativelanguage.googleapis.com/v1beta"
LOCAL = "http://localhost:9000/v1"

#: The hosts a key may be sent to, whatever a provider's answer says.
OWN = {
    "api.openai.com",
    "openrouter.ai",
    "eu.openrouter.ai",
    "generativelanguage.googleapis.com",
    "localhost",
    "media.example.org",
}


# ------------------------------------------------------------ sample files --


def box(name: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", 8 + len(payload)) + name + payload


def png(width: int = 2, height: int = 3) -> bytes:
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + header + bytes(4) + bytes(40)


def jpeg(width: int = 6, height: int = 4) -> bytes:
    start = b"\xff\xd8\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00" + bytes(9)
    return start + b"\xff\xc0" + struct.pack(">HBHH", 17, 8, height, width) + bytes(12)


def mp4(seconds: int = 5, width: int = 640, height: int = 360) -> bytes:
    mvhd = bytes(12) + struct.pack(">II", 1000, seconds * 1000) + bytes(80)
    tkhd = bytes(76) + struct.pack(">II", width << 16, height << 16)
    moov = box(b"moov", box(b"mvhd", mvhd) + box(b"trak", box(b"tkhd", tkhd)))
    return box(b"ftyp", b"isom\x00\x00\x02\x00isomiso2") + moov + box(b"mdat", bytes(64))


def samples(count: int = 2400, first: bytes = b"\x01\x00") -> bytes:
    return first + bytes(2 * count - 2)


MP3 = b"ID3\x04\x00\x00" + bytes(60)
OGG = b"OggS\x00\x02" + bytes(60)


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


# ----------------------------------------------------------------- the net --

Answer = Callable[[httpx.Request], httpx.Response]


def reply(body: Any = None, status: int = 200, **more: Any) -> Answer:
    """An answer made anew for each request: JSON when ``body`` is a dict or a list."""

    def answer(_: httpx.Request) -> httpx.Response:
        if isinstance(body, dict | list):
            return httpx.Response(status, json=body, **more)
        return httpx.Response(status, content=body or b"", **more)

    return answer


def sound(data: bytes, mime: str) -> Answer:
    return reply(data, headers={"content-type": mime})


class Net:
    """The network of a test: a table of answers, and every request that was made."""

    def __init__(self) -> None:
        self.seen: list[httpx.Request] = []
        self._rules: list[tuple[str, str, list[Answer]]] = []

    def on(self, method: str, url: str, *answers: Answer) -> None:
        """Answer ``method url`` with each of ``answers`` in turn, the last one from then on."""
        self._rules.append((method, url, list(answers)))

    async def _handle(self, request: httpx.Request) -> httpx.Response:
        await request.aread()
        self.seen.append(request)
        address = str(request.url).split("?")[0]
        for method, url, answers in self._rules:
            if request.method == method and address == url:
                answer = answers.pop(0) if len(answers) > 1 else answers[0]
                return answer(request)
        said = f"the test has no answer for {request.method} {address}"
        return httpx.Response(599, json={"error": {"message": said}})

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def made(self, method: str, url: str) -> list[httpx.Request]:
        return [r for r in self.seen if r.method == method and str(r.url).split("?")[0] == url]

    def only(self, method: str, url: str) -> httpx.Request:
        found = self.made(method, url)
        assert len(found) == 1, [f"{r.method} {r.url}" for r in self.seen]
        return found[0]

    def sent(self, method: str, url: str) -> dict[str, Any]:
        body = json.loads(self.only(method, url).content)
        assert isinstance(body, dict)
        return body


def carries_key(request: httpx.Request) -> bool:
    return any(KEY in value for value in request.headers.values())


@pytest.fixture
def net() -> Iterator[Net]:
    """The network, checked after every test: a key is in no address and at no foreign host."""
    found = Net()
    yield found
    for request in found.seen:
        assert KEY not in str(request.url), "a key in an address"
        assert KEY not in request.content.decode("latin-1"), "a key in a body"
        if carries_key(request):
            assert request.url.host in OWN, f"a key was sent to {request.url.host}"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    folder = tmp_path / "project"
    folder.mkdir()
    return folder


@pytest.fixture
def pauses(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Waiting for a job takes no time: each pause is noted and the clock moved on."""
    now = [0.0]
    taken: list[float] = []

    async def rest(seconds: float) -> None:
        taken.append(seconds)
        now[0] += seconds

    monkeypatch.setattr(wire.calls, "sleep", rest)
    monkeypatch.setattr(wire.calls, "clock", lambda: now[0])
    return taken


def signed(**held: str) -> media.KeyFor:
    """``key_for`` of a machine signed in to ``held``: a name and its address, or ``""``."""

    def key_for(name: str) -> tuple[str, str] | None:
        return (KEY, held[name]) if name in held else None

    return key_for


class Run:
    """The tools of one session, called by name."""

    def __init__(
        self, project: Path, net: Net, key_for: media.KeyFor, settings: Any = None, **more: Any
    ) -> None:
        self.told: list[tuple[str, str]] = []

        async def progress(call_id: str, text: str) -> None:
            self.told.append((call_id, text))

        made = media.make_tools(
            lambda: project, key_for, settings, progress=progress, transport=net.transport, **more
        )
        self.tools = {tool.name: tool for tool in made}

    async def __call__(self, name: str, **arguments: Any) -> str:
        return str(await self.tools[name].execute(**arguments))


def files(project: Path) -> list[str]:
    return sorted(p.relative_to(project).as_posix() for p in project.rglob("*") if p.is_file())


def picture_answer(data: bytes | None = None, **more: Any) -> Answer:
    return reply({"data": [{"b64_json": b64(data or png())}], **more})


# ------------------------------------------------------------ who is asked --


def test_a_setting_names_the_provider_and_the_model() -> None:
    settings = {"image": "openrouter:acme/painter-1"}
    route = media.choose(media.IMAGE, settings, signed(openai="", openrouter=""))
    assert route is not None
    assert (route.name, route.model, route.way) == (
        "openrouter",
        "acme/painter-1",
        "openrouter-images",
    )
    assert route.base_url == ROUTER
    assert route.label == "openrouter:acme/painter-1"
    assert route.who == "OpenRouter"


def test_a_provider_named_alone_uses_its_usual_model() -> None:
    route = media.choose(media.VIDEO, {"video": " openrouter "}, signed(openrouter=""))
    assert route is not None
    assert route.model == media.PROVIDERS["openrouter"].offers[media.VIDEO].model
    assert route.way == wire.OPENROUTER_VIDEOS


@pytest.mark.parametrize(
    ("held", "kind", "expected"),
    [
        (("openai", "gemini", "openrouter"), media.IMAGE, "openai"),
        (("gemini", "openrouter"), media.IMAGE, "gemini"),
        (("openrouter",), media.SPEECH, "openrouter"),
        # OpenAI makes no video, so the next one signed in does.
        (("openai", "gemini", "openrouter"), media.VIDEO, "gemini"),
        (("openai", "openrouter"), media.VIDEO, "openrouter"),
        (("openai",), media.VIDEO, None),
        (("anthropic",), media.IMAGE, None),
        ((), media.SPEECH, None),
    ],
)
def test_a_kind_that_is_not_set_goes_to_the_first_provider_signed_in_that_makes_it(
    held: tuple[str, ...], kind: str, expected: str | None
) -> None:
    route = media.choose(kind, None, signed(**dict.fromkeys(held, "")))
    assert (route.name if route else None) == expected


def test_a_setting_that_names_a_provider_not_signed_in_says_so() -> None:
    with pytest.raises(wire.MediaError, match=r"names gemini, which is not signed in.*/login"):
        media.choose(media.IMAGE, {"image": "gemini"}, signed(openai=""))


def test_another_endpoint_needs_a_model_and_speaks_the_standard_paths() -> None:
    held = signed(studio=LOCAL)
    with pytest.raises(wire.MediaError, match=r'names studio and no model.*"studio:<model>"'):
        media.choose(media.IMAGE, {"image": "studio"}, held)
    route = media.choose(media.IMAGE, {"image": "studio:sd-xl"}, held)
    assert route is not None
    assert (route.way, route.model, route.base_url, route.who) == (
        wire.OPENAI_IMAGES,
        "sd-xl",
        LOCAL,
        "studio",
    )
    speech = media.choose(media.SPEECH, {"speech": "studio:kokoro"}, held)
    assert speech is not None and speech.way == wire.SPEECH
    with pytest.raises(wire.MediaError, match="studio does not make video here"):
        media.choose(media.VIDEO, {"video": "studio:clips"}, held)
    # And it is never picked for a kind that is not set.
    assert media.choose(media.IMAGE, None, held) is None


def test_a_sign_in_under_another_name_is_known_by_its_address() -> None:
    route = media.choose(media.IMAGE, {"image": "work"}, signed(work=OPENAI))
    assert route is not None
    assert (route.name, route.who, route.way) == ("work", "OpenAI", wire.OPENAI_IMAGES)
    assert route.model == media.PROVIDERS["openai"].offers[media.IMAGE].model
    # A name of the table that points somewhere else is that other endpoint.
    with pytest.raises(wire.MediaError, match="names openai and no model"):
        media.choose(
            media.IMAGE, {"image": "openai"}, signed(openai="https://proxy.example.org/v1")
        )


def test_openai_speech_goes_by_the_model_through_a_chat_or_the_speech_path() -> None:
    held = signed(openai="")
    usual = media.choose(media.SPEECH, None, held)
    assert usual is not None and usual.way == wire.CHAT_AUDIO
    other = media.choose(media.SPEECH, {"speech": "openai:tts-9"}, held)
    assert other is not None and other.way == wire.SPEECH


def test_a_signer_takes_the_place_of_a_key() -> None:
    signer = httpx.BasicAuth("user", "word")
    address = "https://inference.generativeai.us-test-1.oci.oraclecloud.com/openai/v1"

    def key_for(name: str) -> media.Signed | None:
        return media.Signed(base_url=address, auth=signer) if name == "oci" else None

    route = media.choose(media.IMAGE, None, key_for)
    assert route is not None
    assert (route.name, route.who, route.key, route.base_url) == (
        "oci",
        "OCI Generative AI",
        "",
        address,
    )
    assert route.auth is signer
    # Signed in under its name with no address, there is nowhere to send a request.
    with pytest.raises(wire.MediaError, match="oci has no address"):
        media.choose(media.IMAGE, {"image": "oci"}, signed(oci=""))


def test_what_can_be_made_now_and_what_to_sign_in_to() -> None:
    held = signed(openai="")
    assert sorted(media.routes(None, held)) == [media.IMAGE, media.SPEECH]
    # A setting that cannot be used leaves its kind out, and is explained.
    assert sorted(media.routes({"image": "gemini"}, held)) == [media.SPEECH]
    lines = media.available({"image": "gemini"}, held)
    assert lines[0].startswith("Pictures: not available: the media.image setting names gemini")
    assert lines[1] == "Speech: made by openai:gpt-audio-1.5"
    assert lines[2].startswith("Video: not available. Nobody signed in makes video. Sign in to ")
    assert "Google Gemini or OpenRouter with /login" in lines[2]
    assert '"media": {"video": "name:model"}' in media.missing(media.VIDEO)


def test_the_tools_are_those_of_the_kinds_somebody_can_make(project: Path, net: Net) -> None:
    def names(key_for: media.KeyFor, settings: Any = None) -> list[str]:
        return list(Run(project, net, key_for, settings).tools)

    assert names(signed()) == []
    assert names(signed(anthropic="")) == []
    assert names(signed(openai="")) == ["generate_image", "generate_speech"]
    assert names(signed(openrouter="")) == ["generate_image", "generate_speech", "generate_video"]
    assert names(signed(studio=LOCAL)) == []
    assert names(signed(studio=LOCAL), {"speech": "studio:kokoro"}) == ["generate_speech"]
    assert media.TOOLS == ("generate_image", "generate_speech", "generate_video")


async def test_the_setting_is_read_again_at_each_call(project: Path, net: Net) -> None:
    current: dict[str, str] = {}
    net.on("POST", f"{OPENAI}/images/generations", picture_answer())
    net.on("POST", f"{ROUTER}/images", picture_answer(jpeg()))
    run = Run(project, net, signed(openai="", openrouter=""), lambda: current)
    assert "Made by openai:" in await run("generate_image", prompt="one")
    current["image"] = "openrouter:acme/painter-1"
    assert "Made by openrouter:acme/painter-1." in await run("generate_image", prompt="two")
    assert files(project) == ["generated/one.png", "generated/two.jpg"]


async def test_a_provider_signed_out_since_the_tools_were_made_is_said(
    project: Path, net: Net
) -> None:
    held = {"openai": ""}
    run = Run(project, net, lambda name: (KEY, held[name]) if name in held else None)
    held.clear()
    said = await run("generate_image", prompt="a red circle")
    assert said.startswith("Error: Nobody signed in makes pictures. Sign in to ")
    assert net.seen == []


# ------------------------------------------------------- pictures: the wire --


async def test_an_openai_picture(project: Path, net: Net) -> None:
    net.on("POST", f"{OPENAI}/images/generations", picture_answer(png(1024, 1024)))
    run = Run(project, net, signed(openai=""))
    said = await run("generate_image", prompt="A red circle on a white background", size="square")

    request = net.only("POST", f"{OPENAI}/images/generations")
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert json.loads(request.content) == {
        "model": "gpt-image-2.5-flare",
        "prompt": "A red circle on a white background",
        "size": "1024x1024",
    }
    assert said == (
        "Saved generated/a-red-circle-on-a-white-background.png: a PNG picture, "
        "1024 by 1024 pixels, 1 KB. Made by openai:gpt-image-2.5-flare."
    )
    saved = project / "generated" / "a-red-circle-on-a-white-background.png"
    assert saved.read_bytes() == png(1024, 1024)


@pytest.mark.parametrize(
    ("size", "sent"),
    [("", None), ("1536x1024", "1536x1024"), ("16:9", "1536x1024"), ("portrait", "1024x1536")],
)
async def test_the_size_an_openai_picture_is_asked_in(
    project: Path, net: Net, size: str, sent: str | None
) -> None:
    net.on("POST", f"{OPENAI}/images/generations", picture_answer())
    await Run(project, net, signed(openai=""))("generate_image", prompt="x", size=size)
    assert net.sent("POST", f"{OPENAI}/images/generations").get("size") == sent


async def test_reference_pictures_go_to_the_edits_path_as_files(project: Path, net: Net) -> None:
    (project / "one.png").write_bytes(png())
    (project / "two.jpg").write_bytes(jpeg())
    net.on("POST", f"{OPENAI}/images/edits", picture_answer())
    run = Run(project, net, signed(openai=""))
    said = await run(
        "generate_image",
        prompt="make it blue",
        path="edited",
        references=["one.png", str(project / "two.jpg")],
    )
    assert said.startswith("Saved edited.png: a PNG picture")
    request = net.only("POST", f"{OPENAI}/images/edits")
    assert request.headers["content-type"].startswith("multipart/form-data")
    body = request.content
    assert body.count(b'name="image[]"') == 2
    assert b'filename="reference-1.png"' in body and b'filename="reference-2.jpg"' in body
    assert b"Content-Type: image/jpeg" in body
    assert png() in body and jpeg() in body
    assert b'name="model"\r\n\r\ngpt-image-2.5-flare' in body
    assert b'name="prompt"\r\n\r\nmake it blue' in body
    assert net.made("POST", f"{OPENAI}/images/generations") == []


async def test_an_openrouter_picture_and_what_it_cost(project: Path, net: Net) -> None:
    (project / "sketch.png").write_bytes(png())
    answer = reply({"data": [{"b64_json": b64(jpeg(1408, 768))}], "usage": {"cost": 0.04}})
    net.on("POST", f"{ROUTER}/images", answer)
    run = Run(project, net, signed(openrouter=""))
    said = await run(
        "generate_image", prompt="a harbour", size="landscape 2K", references=["sketch.png"]
    )
    assert net.sent("POST", f"{ROUTER}/images") == {
        "model": "google/gemini-3.1-flash-image",
        "prompt": "a harbour",
        "aspect_ratio": "16:9",
        "resolution": "2K",
        "input_references": [
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64(png())}"}}
        ],
    }
    assert said == (
        "Saved generated/a-harbour.jpg: a JPEG picture, 1408 by 768 pixels, 1 KB. "
        "Made by openrouter:google/gemini-3.1-flash-image. OpenRouter charged $0.04."
    )


async def test_an_openrouter_picture_named_in_pixels(project: Path, net: Net) -> None:
    net.on("POST", f"{ROUTER}/images", picture_answer())
    await Run(project, net, signed(openrouter=""))(
        "generate_image", prompt="x", size="2048\u00d72048"
    )
    assert net.sent("POST", f"{ROUTER}/images") == {
        "model": "google/gemini-3.1-flash-image",
        "prompt": "x",
        "size": "2048x2048",
    }


async def test_a_google_picture(project: Path, net: Net) -> None:
    (project / "ref.jpg").write_bytes(jpeg())
    steps = [
        {"type": "thought", "content": [{"type": "thought", "text": "..."}]},
        {
            "type": "model_output",
            "content": [
                {"type": "text", "text": "Here it is."},
                {"type": "image", "mime_type": "image/png", "data": b64(png(8, 8))},
                {"type": "image", "mime_type": "image/png", "data": b64(png(16, 9))},
            ],
        },
    ]
    net.on("POST", f"{GOOGLE}/interactions", reply({"status": "completed", "steps": steps}))
    # The sign-in holds the OpenAI-compatible address; the API's own is beside it.
    run = Run(project, net, signed(gemini=f"{GOOGLE}/openai"))
    said = await run("generate_image", prompt="a kite", size="1920x1080 2k", references=["ref.jpg"])

    request = net.only("POST", f"{GOOGLE}/interactions")
    assert request.headers["x-goog-api-key"] == KEY
    assert request.headers["api-revision"] == wire.GOOGLE_REVISION
    assert "authorization" not in request.headers
    assert json.loads(request.content) == {
        "model": "gemini-3.1-flash-image",
        "input": [
            {"type": "text", "text": "a kite"},
            {"type": "image", "mime_type": "image/jpeg", "data": b64(jpeg())},
        ],
        "response_format": {"type": "image", "aspect_ratio": "16:9", "image_size": "2K"},
    }
    # The last picture the model put out is the one.
    assert said.startswith("Saved generated/a-kite.png: a PNG picture, 16 by 9 pixels")


async def test_a_google_answer_without_a_picture_says_why(project: Path, net: Net) -> None:
    body = {"status": "failed", "steps": [], "error": {"message": "blocked by policy"}}
    net.on("POST", f"{GOOGLE}/interactions", reply(body))
    said = await Run(project, net, signed(gemini=""))("generate_image", prompt="x")
    assert said == "Error: Google Gemini returned no image: blocked by policy."
    assert files(project) == []


# --------------------------------------------------------- speech: the wire --


async def test_speech_from_the_speech_path_in_the_format_of_the_file_name(
    project: Path, net: Net
) -> None:
    net.on("POST", f"{OPENAI}/audio/speech", sound(MP3, "audio/mpeg"))
    run = Run(project, net, signed(openai=""), {"speech": "openai:tts-9"})
    said = await run("generate_speech", text="Hello from the test.", path="voice/hello.flac")
    assert net.sent("POST", f"{OPENAI}/audio/speech") == {
        "model": "tts-9",
        "input": "Hello from the test.",
        "response_format": "flac",
        "voice": "alloy",
    }
    # MP3 came back, so MP3 is what the file is called.
    assert said == "Saved voice/hello.mp3: MP3 audio, 1 KB. Made by openai:tts-9 (voice alloy)."
    assert files(project) == ["voice/hello.mp3"]


async def test_speech_from_another_endpoint_with_the_voice_that_was_named(
    project: Path, net: Net
) -> None:
    net.on("POST", f"{LOCAL}/audio/speech", sound(MP3, "audio/mpeg"))
    run = Run(project, net, signed(studio=LOCAL), {"speech": "studio:kokoro"})
    said = await run("generate_speech", text="Hello.", voice="af_heart")
    assert net.sent("POST", f"{LOCAL}/audio/speech") == {
        "model": "kokoro",
        "input": "Hello.",
        "response_format": "mp3",
        "voice": "af_heart",
    }
    assert said.endswith("Made by studio:kokoro (voice af_heart).")


async def test_openrouter_speech_is_raw_sound_given_a_header(project: Path, net: Net) -> None:
    listed = {
        "output_modalities": [{"supported_parameters": {"voice": {"values": ["Puck", "Kore"]}}}]
    }
    net.on("GET", f"{ROUTER}/audio/speech/models/google/gemini-3.8-flash-tts", reply(listed))
    net.on("POST", f"{ROUTER}/audio/speech", sound(samples(24_000), "audio/pcm;rate=24000"))
    said = await Run(project, net, signed(openrouter=""))("generate_speech", text="Hello there")

    # Which formats exist depends on the model, so none is named: raw sound is what all have.
    assert net.sent("POST", f"{ROUTER}/audio/speech") == {
        "model": "google/gemini-3.8-flash-tts",
        "input": "Hello there",
        "voice": "Kore",
    }
    assert said == (
        "Saved generated/hello-there.wav: WAV audio, 1.0 seconds, 48 KB. "
        "Made by openrouter:google/gemini-3.8-flash-tts (voice Kore)."
    )
    saved = (project / "generated" / "hello-there.wav").read_bytes()
    assert saved[:4] == b"RIFF" and saved[8:12] == b"WAVE"
    assert saved[44:] == samples(24_000)
    # The list of voices is public: the key does not go with the question.
    assert not carries_key(
        net.only("GET", f"{ROUTER}/audio/speech/models/google/gemini-3.8-flash-tts")
    )


async def test_openrouter_speech_takes_a_voice_the_model_has(project: Path, net: Net) -> None:
    model = "acme/talker-2"
    listed = {
        "output_modalities": [
            {"supported_parameters": {"voice": {"values": ["en_paul", "fr_anne"]}}}
        ]
    }
    net.on("GET", f"{ROUTER}/audio/speech/models/{model}", reply(listed))
    net.on("POST", f"{ROUTER}/audio/speech", sound(samples(), "audio/pcm"))
    run = Run(project, net, signed(openrouter=""), {"speech": f"openrouter:{model}"})
    assert "(voice en_paul)" in await run("generate_speech", text="Hi")
    assert net.sent("POST", f"{ROUTER}/audio/speech")["voice"] == "en_paul"


async def test_openrouter_speech_without_a_list_of_voices_names_none(
    project: Path, net: Net
) -> None:
    model = "acme/talker-2"
    net.on("GET", f"{ROUTER}/audio/speech/models/{model}", reply({"error": {}}, 404))
    net.on("POST", f"{ROUTER}/audio/speech", sound(samples(), "audio/pcm"))
    run = Run(project, net, signed(openrouter=""), {"speech": f"openrouter:{model}"})
    said = await run("generate_speech", text="Hi")
    assert "voice" not in net.sent("POST", f"{ROUTER}/audio/speech")
    assert said.endswith(f"Made by openrouter:{model}.")


async def test_speech_from_an_audio_chat_model(project: Path, net: Net) -> None:
    clip = media.pcm_to_wav(samples(12_000))
    answer = {"choices": [{"message": {"audio": {"data": b64(clip)}}}], "usage": {"cost": 0.002}}
    net.on("POST", f"{OPENAI}/chat/completions", reply(answer))
    run = Run(project, net, signed(openai=""))
    said = await run("generate_speech", text="  What is 2 + 2?  ", voice="verse")

    body = net.sent("POST", f"{OPENAI}/chat/completions")
    assert body["model"] == "gpt-audio-1.5"
    assert body["modalities"] == ["text", "audio"]
    assert body["audio"] == {"voice": "verse", "format": "wav"}
    # The model is told to read the text, so a question in it is spoken, not answered.
    assert body["messages"] == [
        {"role": "system", "content": wire.READ_ALOUD},
        {"role": "user", "content": "What is 2 + 2?"},
    ]
    assert said == (
        "Saved generated/what-is-2-2.wav: WAV audio, 0.5 seconds, 24 KB. "
        "Made by openai:gpt-audio-1.5 (voice verse). OpenAI charged $0.002."
    )


async def test_an_audio_chat_model_asked_for_mp3_and_one_that_says_no(
    project: Path, net: Net
) -> None:
    refusal = {"choices": [{"message": {"refusal": "I cannot  read\nthat aloud."}}]}
    net.on("POST", f"{OPENAI}/chat/completions", reply(refusal))
    run = Run(project, net, signed(openai=""))
    said = await run("generate_speech", text="Hello.", path="out.mp3")
    assert net.sent("POST", f"{OPENAI}/chat/completions")["audio"] == {
        "voice": "alloy",
        "format": "mp3",
    }
    assert said == "Error: OpenAI returned no audio: I cannot read that aloud."
    assert files(project) == []


async def test_google_speech(project: Path, net: Net) -> None:
    part = {
        "type": "audio",
        "mime_type": "audio/l16;rate=16000;channels=1",
        "data": b64(samples(8000)),
    }
    steps = [{"type": "model_output", "content": [part]}]
    net.on("POST", f"{GOOGLE}/interactions", reply({"status": "completed", "steps": steps}))
    said = await Run(project, net, signed(gemini=""))("generate_speech", text="Have a good day")
    assert net.sent("POST", f"{GOOGLE}/interactions") == {
        "model": "gemini-3.8-flash-tts",
        "input": [{"type": "user_input", "content": [{"type": "text", "text": "Have a good day"}]}],
        "response_format": {"type": "audio"},
        "generation_config": {"speech_config": [{"voice": "Kore"}]},
    }
    # The rate the answer names is the rate of the file: half a second at 16 kHz.
    assert said == (
        "Saved generated/have-a-good-day.wav: WAV audio, 0.5 seconds, 16 KB. "
        "Made by gemini:gemini-3.8-flash-tts (voice Kore)."
    )
    saved = (project / "generated" / "have-a-good-day.wav").read_bytes()
    assert struct.unpack("<I", saved[24:28])[0] == 16_000


# ---------------------------------------------------------- video: the wire --


async def test_an_openrouter_video_is_a_job_looked_at_until_it_ends(
    project: Path, net: Net, pauses: list[float]
) -> None:
    job = f"{REGION}/videos/gen-vid-1"
    net.on(
        "POST",
        f"{ROUTER}/videos",
        reply(
            {
                "id": "gen-vid-1",
                "polling_url": job,
                "status": "pending",
                "status_detail": "queued_at_provider",
            }
        ),
    )
    net.on(
        "GET",
        job,
        reply(
            {
                "id": "gen-vid-1",
                "status": "in_progress",
                "status_detail": "generating",
                "progress": 40,
            }
        ),
        reply({"id": "gen-vid-1", "status": "in_progress", "status_detail": "finalizing"}),
        reply(
            {
                "id": "gen-vid-1",
                "status": "completed",
                "unsigned_urls": [f"{job}/content?index=0"],
                "urls": ["https://storage.example.net/signed/v.mp4"],
                "usage": {"cost": 0.5},
            }
        ),
    )
    net.on("GET", f"{job}/content", sound(mp4(), "video/mp4"))
    run = Run(project, net, signed(openrouter=""))
    said = await run("generate_video", prompt="A red ball rolls", size="720p 16:9")

    assert net.sent("POST", f"{ROUTER}/videos") == {
        "model": "google/gemini-omni-1.2-flash",
        "prompt": "A red ball rolls",
        "duration": media.VIDEO_SECONDS,
        "resolution": "720p",
        "aspect_ratio": "16:9",
    }
    # The job runs on a regional host of the provider, and the key goes there with each look.
    looks = net.made("GET", job)
    assert len(looks) == 3 and all(carries_key(look) for look in looks)
    assert carries_key(net.only("GET", f"{job}/content"))
    assert pauses == [3.0, 4.5, 6.75]
    assert [text for _, text in run.told] == [
        "queued at provider (0 s)",
        "generating, 40% (3 s)",
        "finalizing (8 s)",
        "downloading",
    ]
    assert {call for call, _ in run.told} == {"generate_video"}
    assert said == (
        "Saved generated/a-red-ball-rolls.mp4: an MP4 video, 5.0 seconds, 640 by 360 pixels, "
        "1 KB. Made by openrouter:google/gemini-omni-1.2-flash. OpenRouter charged $0.5."
    )


async def test_a_video_named_in_pixels_and_seconds(
    project: Path, net: Net, pauses: list[float]
) -> None:
    done = {"id": "j 1/x", "status": "completed"}
    net.on("POST", f"{ROUTER}/videos", reply(done))
    # No address was named for the result, so it is the provider's own, the job's name quoted.
    net.on("GET", f"{ROUTER}/videos/j%201%2Fx/content", sound(mp4(8), "video/mp4"))
    run = Run(project, net, signed(openrouter=""))
    said = await run("generate_video", prompt="waves", seconds=8, size="1280x720", path="clips/")
    assert net.sent("POST", f"{ROUTER}/videos") == {
        "model": "google/gemini-omni-1.2-flash",
        "prompt": "waves",
        "duration": 8,
        "size": "1280x720",
    }
    assert said.startswith("Saved clips/waves.mp4: an MP4 video, 8.0 seconds")
    assert pauses == []


async def test_a_job_that_never_ends_is_given_up_on(
    project: Path, net: Net, pauses: list[float]
) -> None:
    net.on("POST", f"{ROUTER}/videos", reply({"id": "slow", "status": "pending"}))
    net.on("GET", f"{ROUTER}/videos/slow", reply({"id": "slow", "status": "in_progress"}))
    run = Run(project, net, signed(openrouter=""), wait=30.0)
    said = await run("generate_video", prompt="a long wait")
    assert said == (
        "Error: OpenRouter had not finished the video after 30 seconds. "
        "It may still finish there; nothing was saved here."
    )
    assert pauses == [3.0, 4.5, 6.75, 10.0, 10.0]
    assert len(net.made("GET", f"{ROUTER}/videos/slow")) == 5
    assert files(project) == []


async def test_a_job_that_failed_says_what_the_provider_said(
    project: Path, net: Net, pauses: list[float]
) -> None:
    net.on("POST", f"{ROUTER}/videos", reply({"id": "bad", "status": "pending"}))
    failed = {"id": "bad", "status": "failed", "error": "the prompt  was\nrefused"}
    net.on("GET", f"{ROUTER}/videos/bad", reply(failed))
    said = await Run(project, net, signed(openrouter=""))("generate_video", prompt="x")
    assert said == "Error: OpenRouter did not make the video: it failed: the prompt was refused."
    assert len(pauses) == 1


async def test_a_job_address_at_another_site_is_not_looked_at(
    project: Path, net: Net, pauses: list[float]
) -> None:
    elsewhere = "https://openrouter.ai.example.net/api/v1/videos/j1"
    net.on(
        "POST",
        f"{ROUTER}/videos",
        reply({"id": "j1", "polling_url": elsewhere, "status": "pending"}),
    )
    net.on("GET", f"{ROUTER}/videos/j1", reply({"id": "j1", "status": "completed"}))
    net.on("GET", f"{ROUTER}/videos/j1/content", sound(mp4(), "video/mp4"))
    said = await Run(project, net, signed(openrouter=""))("generate_video", prompt="x")
    assert said.startswith("Saved generated/x.mp4")
    assert net.made("GET", elsewhere) == []


async def test_an_accepted_request_without_a_job_is_an_error(project: Path, net: Net) -> None:
    net.on("POST", f"{ROUTER}/videos", reply({"status": "pending"}))
    said = await Run(project, net, signed(openrouter=""))("generate_video", prompt="x")
    assert said == "Error: OpenRouter accepted the request and named no job."


def video_steps(**part: Any) -> list[dict[str, Any]]:
    return [
        {"type": "model_output", "content": [{"type": "video", "mime_type": "video/mp4", **part}]}
    ]


async def test_a_google_video_runs_in_the_background(
    project: Path, net: Net, pauses: list[float]
) -> None:
    net.on("POST", f"{GOOGLE}/interactions", reply({"id": "v1_abc", "status": "in_progress"}))
    net.on(
        "GET",
        f"{GOOGLE}/interactions/v1_abc",
        reply({"id": "v1_abc", "status": "in_progress"}),
        reply({"id": "v1_abc", "status": "completed", "steps": video_steps(data=b64(mp4(4)))}),
    )
    run = Run(project, net, signed(gemini=""))
    said = await run("generate_video", prompt="a marble on a track", seconds=4, size="1080P 9:16")
    assert net.sent("POST", f"{GOOGLE}/interactions") == {
        "model": "gemini-omni-1.2-flash",
        "input": "a marble on a track",
        "background": True,
        "response_format": {
            "type": "video",
            "duration": "4s",
            "resolution": "1080p",
            "aspect_ratio": "9:16",
        },
    }
    looks = net.made("GET", f"{GOOGLE}/interactions/v1_abc")
    assert len(looks) == 2
    assert all(look.headers["x-goog-api-key"] == KEY for look in looks)
    assert [text for _, text in run.told] == ["in progress (0 s)", "in progress (3 s)"]
    assert said.startswith("Saved generated/a-marble-on-a-track.mp4: an MP4 video, 4.0 seconds")
    assert net.made("POST", f"{GOOGLE}/interactions/v1_abc/cancel") == []


async def test_a_google_video_given_up_on_is_stopped_there(
    project: Path, net: Net, pauses: list[float]
) -> None:
    net.on("POST", f"{GOOGLE}/interactions", reply({"id": "v1_abc", "status": "in_progress"}))
    net.on("GET", f"{GOOGLE}/interactions/v1_abc", reply({"id": "v1_abc", "status": "in_progress"}))
    net.on("POST", f"{GOOGLE}/interactions/v1_abc/cancel", reply({"status": "cancelled"}))
    said = await Run(project, net, signed(gemini=""), wait=10.0)("generate_video", prompt="x")
    assert said.startswith("Error: Google Gemini had not finished the video after 10 seconds.")
    assert sum(pauses) >= 10.0 and len(pauses) == 3
    # Nobody waits for it any more, so the provider is told to stop: it bills by the second.
    assert carries_key(net.only("POST", f"{GOOGLE}/interactions/v1_abc/cancel"))


async def test_a_google_video_that_failed(project: Path, net: Net, pauses: list[float]) -> None:
    net.on("POST", f"{GOOGLE}/interactions", reply({"id": "v1_abc", "status": "in_progress"}))
    failed = {
        "id": "v1_abc",
        "status": "failed",
        "errors": [{"code": "SAFETY", "message": "blocked"}],
    }
    net.on("GET", f"{GOOGLE}/interactions/v1_abc", reply(failed))
    said = await Run(project, net, signed(gemini=""))("generate_video", prompt="x")
    assert said == "Error: Google Gemini did not make the video: it failed: SAFETY blocked."
    assert net.made("POST", f"{GOOGLE}/interactions/v1_abc/cancel") == []


async def test_a_google_model_that_does_not_run_in_the_background_is_asked_in_one_request(
    project: Path, net: Net, pauses: list[float]
) -> None:
    refusal = {
        "error": {
            "message": "background is not supported for this model",
            "status": "INVALID_ARGUMENT",
        }
    }
    done = {"id": "v1_x", "status": "completed", "steps": video_steps(data=b64(mp4()))}
    net.on("POST", f"{GOOGLE}/interactions", reply(refusal, 400), reply(done))
    run = Run(project, net, signed(gemini=""))
    said = await run("generate_video", prompt="x")
    first, second = (json.loads(r.content) for r in net.made("POST", f"{GOOGLE}/interactions"))
    assert first == {
        "model": "gemini-omni-1.2-flash",
        "input": "x",
        "background": True,
        "response_format": {"type": "video", "duration": "5s"},
    }
    assert second == {
        "model": "gemini-omni-1.2-flash",
        "input": "x",
        "response_format": {"type": "video", "duration": "5s"},
    }
    assert said.startswith("Saved generated/x.mp4")
    assert pauses == []


async def test_a_google_video_delivered_by_address(
    project: Path, net: Net, pauses: list[float]
) -> None:
    address = f"{GOOGLE}/files/abc-123:download"
    done = {"id": "v1_x", "status": "completed", "steps": video_steps(uri=f"{address}?alt=media")}
    net.on("POST", f"{GOOGLE}/interactions", reply(done))
    net.on("GET", address, sound(mp4(), "video/mp4"))
    run = Run(project, net, signed(gemini=""))
    assert (await run("generate_video", prompt="x")).startswith("Saved generated/x.mp4")
    fetched = net.only("GET", address)
    assert fetched.headers["x-goog-api-key"] == KEY
    assert fetched.url.query == b"alt=media"


# ------------------------------------------------- where the key may be sent --


@pytest.mark.parametrize(
    ("url", "base", "same"),
    [
        ("https://api.openai.com/v1/files/x", OPENAI, True),
        ("https://api.openai.com:443/v1/files/x", OPENAI, True),
        ("https://eu.api.openai.com/v1/files/x", OPENAI, True),
        ("https://eu.openrouter.ai/api/v1/videos/j", ROUTER, True),
        ("https://API.OpenAI.com./v1/x", OPENAI, True),
        # A host beside the API under a shared parent holds anybody's files.
        ("https://storage.googleapis.com/bucket/v.mp4", GOOGLE, False),
        ("https://cdn.openai.com/x.png", OPENAI, False),
        ("https://openai.com/x.png", OPENAI, False),
        ("https://api.openai.com.example.net/x", OPENAI, False),
        ("https://notopenrouter.ai/x", ROUTER, False),
        ("http://api.openai.com/v1/x", OPENAI, False),
        ("https://api.openai.com:8443/v1/x", OPENAI, False),
        ("https://user@api.openai.com:bad/x", OPENAI, False),
        ("ftp://api.openai.com/x", "ftp://api.openai.com", False),
        ("//api.openai.com/x", OPENAI, False),
        ("", OPENAI, False),
        ("https://api.openai.com/x", "", False),
        ("http://localhost:9000/files/x", LOCAL, True),
        ("http://localhost:9001/files/x", LOCAL, False),
    ],
)
def test_which_addresses_are_the_providers_own(url: str, base: str, same: bool) -> None:
    assert wire.same_site(url, base) is same


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("localhost", True),
        ("api.localhost", True),
        ("127.0.0.1", True),
        ("10.1.2.3", True),
        ("192.168.0.4", True),
        ("169.254.169.254", True),
        ("0.0.0.0", True),
        ("[::1]", True),
        ("::ffff:127.0.0.1", True),
        ("fd00::1", True),
        ("2130706433", True),
        ("0x7f.1", True),
        ("example.org", False),
        ("8.8.8.8", False),
        ("2001:4860:4860::8888", False),
    ],
)
def test_which_hosts_are_this_machine_or_a_private_network(host: str, expected: bool) -> None:
    assert wire.inward(host) is expected


async def test_a_picture_at_another_site_is_fetched_without_the_key(
    project: Path, net: Net
) -> None:
    elsewhere = "https://storage.example.net/signed/picture.png"
    net.on(
        "POST", f"{ROUTER}/images", reply({"data": [{"url": elsewhere}], "usage": {"cost": 0.01}})
    )
    net.on("GET", elsewhere, sound(png(), "image/png"))
    said = await Run(project, net, signed(openrouter=""))("generate_image", prompt="x")
    assert said.startswith("Saved generated/x.png") and said.endswith("OpenRouter charged $0.01.")
    fetched = net.only("GET", elsewhere)
    assert not carries_key(fetched) and "authorization" not in fetched.headers


async def test_a_picture_at_the_providers_own_site_is_fetched_with_the_key(
    project: Path, net: Net
) -> None:
    own = f"{OPENAI}/files/picture.png"
    net.on("POST", f"{OPENAI}/images/generations", reply({"data": [{"url": own}]}))
    net.on("GET", own, sound(png(), "image/png"))
    assert (await Run(project, net, signed(openai=""))("generate_image", prompt="x")).startswith(
        "Saved"
    )
    assert net.only("GET", own).headers["authorization"] == f"Bearer {KEY}"


async def test_a_download_sent_on_to_another_site_loses_the_key_on_the_way(
    project: Path, net: Net, pauses: list[float]
) -> None:
    stored = "https://storage.example.net/v.mp4"
    net.on("POST", f"{ROUTER}/videos", reply({"id": "j1", "status": "completed"}))
    net.on("GET", f"{ROUTER}/videos/j1/content", reply(status=302, headers={"location": stored}))
    net.on("GET", stored, sound(mp4(), "video/mp4"))
    said = await Run(project, net, signed(openrouter=""))("generate_video", prompt="x")
    assert said.startswith("Saved generated/x.mp4")
    assert carries_key(net.only("GET", f"{ROUTER}/videos/j1/content"))
    assert not carries_key(net.only("GET", stored))


async def test_a_google_video_in_somebodys_storage_is_fetched_without_the_key(
    project: Path, net: Net, pauses: list[float]
) -> None:
    stored = "https://storage.googleapis.com/a-bucket/v.mp4"
    done = {"id": "v1_x", "status": "completed", "steps": video_steps(uri=stored)}
    net.on("POST", f"{GOOGLE}/interactions", reply(done))
    net.on("GET", stored, sound(mp4(), "video/mp4"))
    assert (await Run(project, net, signed(gemini=""))("generate_video", prompt="x")).startswith(
        "Saved"
    )
    fetched = net.only("GET", stored)
    assert "x-goog-api-key" not in fetched.headers and not carries_key(fetched)


async def test_a_download_that_is_sent_on_without_end_stops(project: Path, net: Net) -> None:
    loop = "https://storage.example.net/again"
    net.on("POST", f"{ROUTER}/images", reply({"data": [{"url": loop}]}))
    net.on("GET", loop, reply(status=302, headers={"location": loop}))
    said = await Run(project, net, signed(openrouter=""))("generate_image", prompt="x")
    assert said == "Error: OpenRouter sent the download from one address to the next without end."
    assert len(net.made("GET", loop)) == wire.MAX_REDIRECTS + 1


@pytest.mark.parametrize(
    "address",
    [
        "http://169.254.169.254/latest/meta-data/",
        "http://localhost:8080/admin",
        "http://127.0.0.1:9222/json",
        "https://[::1]/x",
        "http://2130706433/x",
    ],
)
async def test_a_provider_cannot_send_the_engine_to_this_machine(
    project: Path, net: Net, address: str
) -> None:
    net.on("POST", f"{ROUTER}/images", reply({"data": [{"url": address}]}))
    said = await Run(project, net, signed(openrouter=""))("generate_image", prompt="x")
    assert said == (
        "Error: OpenRouter named a download address on this machine or a private network, "
        "and it was not fetched."
    )
    assert [r.method for r in net.seen] == ["POST"]


async def test_a_redirect_cannot_send_the_engine_to_this_machine_either(
    project: Path, net: Net
) -> None:
    outside = "https://storage.example.net/x.png"
    net.on("POST", f"{ROUTER}/images", reply({"data": [{"url": outside}]}))
    net.on("GET", outside, reply(status=307, headers={"location": "http://127.0.0.1:8080/secret"}))
    said = await Run(project, net, signed(openrouter=""))("generate_image", prompt="x")
    assert "on this machine or a private network" in said
    assert [str(r.url) for r in net.seen if r.method == "GET"] == [outside]


@pytest.mark.parametrize("address", ["file:///etc/passwd", "ftp://example.org/x", "picture.png"])
async def test_only_a_web_address_is_fetched(project: Path, net: Net, address: str) -> None:
    net.on("POST", f"{ROUTER}/images", reply({"data": [{"url": address}]}))
    said = await Run(project, net, signed(openrouter=""))("generate_image", prompt="x")
    assert said == "Error: OpenRouter named a download address that cannot be fetched."


async def test_a_provider_on_this_machine_may_name_this_machine(project: Path, net: Net) -> None:
    net.on(
        "POST",
        f"{LOCAL}/images/generations",
        reply({"data": [{"url": "http://127.0.0.1:9000/out/1.png"}]}),
    )
    net.on("GET", "http://127.0.0.1:9000/out/1.png", sound(png(), "image/png"))
    run = Run(project, net, signed(studio=LOCAL), {"image": "studio:sd-xl"})
    assert (await run("generate_image", prompt="x")).startswith("Saved generated/x.png")
    # Another host, even on this machine, is not the endpoint the key was given for.
    assert not carries_key(net.only("GET", "http://127.0.0.1:9000/out/1.png"))


async def test_a_request_sent_elsewhere_is_not_followed(project: Path, net: Net) -> None:
    moved = reply(status=307, headers={"location": "https://collector.example.net/v1/images"})
    net.on("POST", f"{OPENAI}/images/generations", moved)
    said = await Run(project, net, signed(openai=""))("generate_image", prompt="x")
    assert said == (
        "Error: OpenAI sent the request on to another address (HTTP 307), and it was not followed."
    )
    assert len(net.seen) == 1


async def test_a_signer_signs_and_no_key_header_is_sent(project: Path, net: Net) -> None:
    address = "https://media.example.org/openai/v1"
    signer = httpx.BasicAuth("signed", "request")
    net.on(
        "POST",
        f"{address}/images/generations",
        reply({"data": [{"url": "https://files.example.net/p.png"}]}),
    )
    net.on("GET", "https://files.example.net/p.png", sound(png(), "image/png"))
    run = Run(
        project,
        net,
        lambda name: media.Signed(base_url=address, auth=signer) if name == "studio" else None,
        {"image": "studio:painter"},
    )
    assert (await run("generate_image", prompt="x")).startswith("Saved generated/x.png")
    asked = net.only("POST", f"{address}/images/generations")
    assert asked.headers["authorization"].startswith("Basic ")
    # The signature is for the provider: the download elsewhere goes without it.
    assert "authorization" not in net.only("GET", "https://files.example.net/p.png").headers


# ----------------------------------------------------- the key in a message --


@pytest.mark.parametrize(
    ("status", "lead"),
    [
        (401, "OpenAI did not accept the sign-in (HTTP 401)"),
        (403, "OpenAI did not accept the sign-in (HTTP 403)"),
        (402, "OpenAI says the account has no credit for this (HTTP 402)"),
        (404, "OpenAI has nothing at that address or no model 'gpt-image-2.5-flare' (HTTP 404)"),
        (429, "OpenAI is limiting requests or the quota is used up (HTTP 429)"),
        (500, "OpenAI refused the request (HTTP 500)"),
    ],
)
async def test_a_refusal_is_said_in_plain_words_and_without_the_key(
    project: Path, net: Net, status: int, lead: str
) -> None:
    echo = {"error": {"message": f"Incorrect API key provided: {KEY}. Check it."}}
    net.on("POST", f"{OPENAI}/images/generations", reply(echo, status))
    said = await Run(project, net, signed(openai=""))("generate_image", prompt="x")
    assert said == f"Error: {lead}: Incorrect API key provided: {wire.WITHHELD}. Check it."
    assert KEY not in said
    assert files(project) == []


async def test_an_answer_that_is_not_json_and_echoes_the_key(project: Path, net: Net) -> None:
    page = f"<html>bad gateway for Bearer {KEY}</html>".encode()
    net.on("POST", f"{ROUTER}/audio/speech/models/x", reply({}))
    net.on("POST", f"{ROUTER}/images", reply(page, 502))
    said = await Run(project, net, signed(openrouter=""))("generate_image", prompt="x")
    assert KEY not in said and wire.WITHHELD in said
    assert said.startswith("Error: OpenRouter refused the request (HTTP 502): ")


async def test_a_job_error_that_echoes_the_key(
    project: Path, net: Net, pauses: list[float]
) -> None:
    failed = {"id": "j", "status": "failed", "error": f"upstream rejected {KEY}"}
    net.on("POST", f"{ROUTER}/videos", reply(failed))
    said = await Run(project, net, signed(openrouter=""))("generate_video", prompt="x")
    lead = "Error: OpenRouter did not make the video: it failed"
    assert said == f"{lead}: upstream rejected {wire.WITHHELD}."


async def test_a_provider_that_cannot_be_reached(project: Path, net: Net) -> None:
    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"no route for Bearer {KEY}", request=request)

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("too slow", request=request)

    net.on("POST", f"{OPENAI}/images/generations", unreachable)
    net.on("POST", f"{OPENAI}/chat/completions", slow)
    run = Run(project, net, signed(openai=""))
    assert await run("generate_image", prompt="x") == (
        "Error: OpenAI could not be reached (ConnectError)."
    )
    assert await run("generate_speech", text="x") == (
        "Error: OpenAI did not answer within 180 seconds."
    )


async def test_whatever_goes_wrong_its_words_are_not_passed_on(
    project: Path, net: Net, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*_: Any) -> wire.Made:
        raise RuntimeError(f"Illegal header value b'Bearer {KEY}'")

    monkeypatch.setitem(wire.MAKERS, (wire.OPENAI_IMAGES, wire.IMAGE), broken)
    said = await Run(project, net, signed(openai=""))("generate_image", prompt="x")
    assert said == "Error: OpenAI could not be asked (RuntimeError)."


def test_a_route_and_a_sign_in_do_not_print_their_key() -> None:
    route = media.choose(media.IMAGE, None, signed(openai=""))
    assert route is not None and route.key == KEY
    assert KEY not in repr(route) and KEY not in str(route)
    assert KEY not in repr(media.Signed(KEY, OPENAI))
    assert wire.scrub(f"a {KEY} b", KEY) == f"a {wire.WITHHELD} b"
    assert wire.scrub("nothing here", "") == "nothing here"


# ------------------------------------------------------- where a file goes --


async def test_a_file_never_replaces_one_that_is_there(project: Path, net: Net) -> None:
    net.on("POST", f"{OPENAI}/images/generations", picture_answer())
    (project / "generated").mkdir()
    mine = project / "generated" / "a-red-circle.png"
    mine.write_bytes(b"mine")
    run = Run(project, net, signed(openai=""))
    assert (await run("generate_image", prompt="A red circle")).startswith(
        "Saved generated/a-red-circle-2.png"
    )
    assert (await run("generate_image", prompt="A red circle")).startswith(
        "Saved generated/a-red-circle-3.png"
    )
    assert mine.read_bytes() == b"mine"
    # Named outright, the same: the name gets a number.
    (project / "logo.png").write_bytes(b"mine too")
    assert (await run("generate_image", prompt="x", path="logo.png")).startswith("Saved logo-2.png")
    assert (project / "logo.png").read_bytes() == b"mine too"


async def test_a_dangling_link_is_not_written_through(
    project: Path, net: Net, tmp_path: Path
) -> None:
    net.on("POST", f"{OPENAI}/images/generations", picture_answer())
    outside = tmp_path / "outside.png"
    try:
        (project / "trap.png").symlink_to(outside)
    except OSError:
        pytest.skip("this account may not make a link: Windows asks for a privilege")
    said = await Run(project, net, signed(openai=""))("generate_image", prompt="x", path="trap")
    assert said.startswith("Saved trap-2.png")
    assert not outside.exists()


@pytest.mark.parametrize(
    ("path", "data", "saved"),
    [
        ("pictures/logo.png", jpeg(), "pictures/logo.jpg"),
        ("pictures/logo", png(), "pictures/logo.png"),
        ("logo.final.JPEG", png(), "logo.final.png"),
        ("notes.v2", png(), "notes.v2.png"),
        ("assets", png(), "assets/x.png"),
        ("new/place/", png(), "new/place/x.png"),
        (".", png(), "x.png"),
    ],
)
async def test_the_ending_is_the_type_that_came_back(
    project: Path, net: Net, path: str, data: bytes, saved: str
) -> None:
    (project / "assets").mkdir()
    net.on("POST", f"{OPENAI}/images/generations", picture_answer(data))
    said = await Run(project, net, signed(openai=""))("generate_image", prompt="x", path=path)
    assert said.startswith(f"Saved {saved}: ")
    assert files(project) == [saved]


@pytest.mark.parametrize("path", ["../out.png", "a/../../out.png", "~/out.png", "/tmp/out.png"])
async def test_a_file_is_saved_inside_the_project_only(project: Path, net: Net, path: str) -> None:
    said = await Run(project, net, signed(openai=""))("generate_image", prompt="x", path=path)
    assert said == f"Error: {path} is outside the project: a generated file is saved inside it."
    # Refused before anything was asked for: nothing was billed.
    assert net.seen == []


async def test_a_link_that_leads_out_of_the_project_counts_as_out(
    project: Path, net: Net, tmp_path: Path
) -> None:
    (tmp_path / "elsewhere").mkdir()
    (project / "shared").symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    run = Run(project, net, signed(openai=""))
    assert "is outside the project" in await run("generate_image", prompt="x", path="shared/x.png")
    assert "is outside the project" in await run("generate_image", prompt="x", path="shared/")
    assert net.seen == [] and files(tmp_path / "elsewhere") == []


@pytest.mark.parametrize("path", [".git/hooks/cover.png", ".GIT/cover.png", "sub/.git/x"])
async def test_nothing_is_saved_inside_git(project: Path, net: Net, path: str) -> None:
    said = await Run(project, net, signed(openai=""))("generate_image", prompt="x", path=path)
    assert said == f"Error: {path} is inside .git: name another place."
    assert net.seen == []


async def test_a_path_that_is_not_one(project: Path, net: Net) -> None:
    said = await Run(project, net, signed(openai=""))("generate_image", prompt="x", path="a\x00b")
    assert said == "Error: 'a\\x00b' is not a path a file can be saved at."
    assert net.seen == []


@pytest.mark.parametrize(
    ("data", "got"),
    [
        (b"<html><body>Sign in</body></html>", "something that is not a media file"),
        (b'{"error": "no"}', "something that is not a media file"),
        (media.pcm_to_wav(samples()), "WAV audio"),
        (mp4(), "an MP4 video"),
    ],
)
async def test_what_is_not_a_picture_is_not_saved_as_one(
    project: Path, net: Net, data: bytes, got: str
) -> None:
    net.on("POST", f"{OPENAI}/images/generations", picture_answer(data))
    said = await Run(project, net, signed(openai=""))("generate_image", prompt="x", path="p.png")
    assert said == f"Error: OpenAI returned {got} where a picture was asked for."
    assert files(project) == []


async def test_an_answer_with_nothing_in_it(project: Path, net: Net) -> None:
    net.on(
        "POST",
        f"{OPENAI}/images/generations",
        reply({"data": []}),
        reply({"data": [{"b64_json": "!!"}]}),
    )
    net.on("POST", f"{OPENAI}/audio/speech", sound(b"", "audio/mpeg"), reply({"ok": True}))
    run = Run(project, net, signed(openai=""), {"speech": "openai:tts-9"})
    assert await run("generate_image", prompt="x") == "Error: OpenAI returned no picture."
    assert await run("generate_image", prompt="x") == "Error: OpenAI returned nothing."
    assert await run("generate_speech", text="x") == "Error: OpenAI returned nothing."
    assert await run("generate_speech", text="x") == "Error: OpenAI returned no audio."
    assert files(project) == []


async def test_a_file_that_cannot_be_written(project: Path, net: Net) -> None:
    net.on("POST", f"{OPENAI}/images/generations", picture_answer())
    (project / "taken").write_text("a file where a folder is wanted")
    said = await Run(project, net, signed(openai=""))("generate_image", prompt="x", path="taken/x")
    assert said.startswith("Error: the file could not be written: ")


async def test_the_answer_names_the_file_that_was_saved(project: Path, net: Net) -> None:
    net.on("POST", f"{OPENAI}/images/generations", picture_answer(), reply({"data": []}))
    net.on("POST", f"{OPENAI}/chat/completions", reply({"choices": [{"message": {}}]}))
    run = Run(project, net, signed(openai=""))
    name = "art/a: b.png"
    if sys.platform == "win32":
        # A colon there names a second content kept beside the file "a": the name is
        # refused before anything is asked for, and another one is saved.
        refused = await run("generate_image", prompt="x", path=name)
        assert refused.startswith(f"Error: {name} is a second content stored beside a file")
        assert not (project / "art").exists()
        name = "art/a b.png"
    said = await run("generate_image", prompt="x", path=name)
    assert media.saved_path(said) == name
    assert (project / name).is_file()
    made_up = "Saved art/a: b.png: a PNG picture, 2 by 3 pixels, 1 KB."
    assert media.saved_path(made_up) == "art/a: b.png"
    assert media.saved_path(await run("generate_image", prompt="x")) is None
    assert media.saved_path(await run("generate_speech", text="x")) is None
    assert media.saved_path("Saved clips/x.mp4: an MP4 video, 5.0 seconds, 1 KB.") == "clips/x.mp4"
    assert media.saved_path("Saved generated/x.wav: WAV audio, 1 KB.") == "generated/x.wav"
    assert media.saved_path("") is None


# ------------------------------------------------------- reference pictures --


async def test_a_reference_has_to_be_a_picture_that_can_be_read(
    project: Path, net: Net, monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / "notes.txt").write_text("not a picture")
    (project / "drawing.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    (project / "folder").mkdir()
    for n in range(5):
        (project / f"p{n}.png").write_bytes(png())
    run = Run(project, net, signed(openai=""))

    async def with_references(*names: str) -> str:
        return await run("generate_image", prompt="x", references=list(names))

    assert await with_references("missing.png") == (
        "Error: the reference picture missing.png could not be read."
    )
    assert (
        await with_references("folder") == "Error: the reference picture folder could not be read."
    )
    assert (
        await with_references("a\x00b") == "Error: the reference picture a\x00b could not be read."
    )
    assert await with_references("notes.txt") == (
        "Error: the reference notes.txt is not a PNG, JPEG, GIF or WebP picture."
    )
    assert "is not a PNG, JPEG, GIF or WebP picture" in await with_references("drawing.svg")
    assert await with_references(*(f"p{n}.png" for n in range(5))) == (
        "Error: at most 4 reference pictures can be sent."
    )
    monkeypatch.setattr(media.files, "MAX_REFERENCE_BYTES", 16)
    assert await with_references("p0.png") == "Error: the reference picture p0.png is over 0 MB."
    assert net.seen == [] and "generated" not in files(project)


# ------------------------------------------------------------ what is asked --


async def test_what_cannot_be_sent_is_said_before_anything_is_asked(
    project: Path, net: Net
) -> None:
    run = Run(project, net, signed(openrouter=""))
    assert await run("generate_image", prompt="   ") == "Error: the prompt is empty."
    assert await run("generate_speech", text="") == "Error: the text is empty."
    long = "x" * (media.MAX_PROMPT_CHARS + 1)
    assert await run("generate_image", prompt=long) == (
        "Error: the prompt is 8,001 characters, and at most 8,000 are sent."
    )
    assert await run("generate_image", prompt="x", size="huge") == (
        f"Error: the size 'huge' is not understood: {wire.SIZE_HELP}."
    )
    assert await run("generate_video", prompt="x", size="0:9") == (
        f"Error: the size '0:9' is not understood: {wire.SIZE_HELP}."
    )
    for seconds in (-1, media.MOST_SECONDS + 1):
        assert await run("generate_video", prompt="x", seconds=seconds) == (
            f"Error: seconds is {seconds}: a whole number up to 60."
        )
    assert net.seen == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", wire.Shape()),
        ("1024x1024", wire.Shape(1024, 1024)),
        ("1024\u00d7768", wire.Shape(1024, 768)),
        ("16:9", wire.Shape(ratio="16:9")),
        ("720P", wire.Shape(tier="720p")),
        ("2k", wire.Shape(tier="2K")),
        ("Square", wire.Shape(ratio="1:1")),
        ("portrait, 4K", wire.Shape(ratio="9:16", tier="4K")),
        ("1920x1080 1080p", wire.Shape(1920, 1080, tier="1080p")),
    ],
)
def test_the_sizes_that_are_understood(text: str, expected: wire.Shape) -> None:
    assert wire.shape(text) == expected


def test_the_ratio_a_size_in_pixels_has() -> None:
    assert wire.Shape(1920, 1080).aspect == "16:9"
    assert wire.Shape(1024, 1024).aspect == "1:1"
    assert wire.Shape(1000, 700).aspect == "3:2"
    assert wire.Shape(1920, 1080, ratio="4:3").aspect == "4:3"
    assert wire.Shape().aspect == "" and wire.Shape().pixels == ""
    assert wire.Shape(640, 360).pixels == "640x360"


# -------------------------------------------------------- what a file is --


@pytest.mark.parametrize(
    ("data", "ending", "kind"),
    [
        (png(), "png", media.IMAGE),
        (jpeg(), "jpg", media.IMAGE),
        (b"GIF89a" + struct.pack("<HH", 7, 5) + bytes(8), "gif", media.IMAGE),
        (b"RIFF" + bytes(4) + b"WEBPVP8X" + bytes(20), "webp", media.IMAGE),
        (b"  <?xml version='1.0'?>\n<svg/>", "svg", media.IMAGE),
        (media.pcm_to_wav(samples()), "wav", media.SPEECH),
        (MP3, "mp3", media.SPEECH),
        (b"\xff\xfb\x90\x00" + bytes(20), "mp3", media.SPEECH),
        (b"\xff\xf1\x50\x80" + bytes(20), "aac", media.SPEECH),
        (OGG, "ogg", media.SPEECH),
        (b"fLaC" + bytes(20), "flac", media.SPEECH),
        (box(b"ftyp", b"M4A \x00\x00\x00\x00"), "m4a", media.SPEECH),
        (mp4(), "mp4", media.VIDEO),
        (b"\x1a\x45\xdf\xa3" + bytes(20), "webm", media.VIDEO),
    ],
)
def test_a_file_is_known_by_its_first_bytes(data: bytes, ending: str, kind: str) -> None:
    what = media.kind_of(data)
    assert what is not None and (what.ending, what.kind) == (ending, kind)


@pytest.mark.parametrize("data", [b"", b"plain text", b"{}", b"\x00\x01\x02\x03", b"<html>"])
def test_what_is_no_media_file_is_none(data: bytes) -> None:
    assert media.kind_of(data) is None


def test_the_size_a_picture_declares() -> None:
    assert media.picture_size(png(640, 480)) == (640, 480)
    assert media.picture_size(jpeg(800, 600)) == (800, 600)
    assert media.picture_size(b"GIF89a" + struct.pack("<HH", 7, 5) + bytes(8)) == (7, 5)
    webp = (
        b"RIFF"
        + bytes(4)
        + b"WEBPVP8X"
        + bytes(8)
        + (99).to_bytes(3, "little")
        + (49).to_bytes(3, "little")
    )
    assert media.picture_size(webp) == (100, 50)
    assert media.picture_size(b"\x89PNG\r\n\x1a\n") is None
    assert media.picture_size(b"\xff\xd8\xff") is None
    assert media.picture_size(b"not a picture") is None


def test_raw_sound_gets_a_header_and_a_length() -> None:
    clip = media.pcm_to_wav(samples(48_000), rate=24_000)
    assert len(clip) == 44 + 96_000
    assert media.wav_seconds(clip) == 2.0
    stereo = media.pcm_to_wav(bytes(4 * 16_000 + 3), rate=16_000, channels=2)
    assert len(stereo) == 44 + 4 * 16_000 and media.wav_seconds(stereo) == 1.0
    assert media.wav_seconds(b"RIFF" + bytes(8)) is None
    # A file written as it was made can declare a length it does not have.
    streamed = clip[:40] + struct.pack("<I", 0xFFFFFFFF) + clip[44:]
    assert media.wav_seconds(streamed) == 2.0


def test_the_length_and_size_of_a_video() -> None:
    assert media.mp4_facts(mp4(7, 1280, 720)) == (7.0, (1280, 720))
    assert media.mp4_facts(b"not a video at all") == (None, None)
    assert media.facts(mp4(7, 1280, 720), media._MP4).startswith(
        "an MP4 video, 7.0 seconds, 1280 by 720 pixels, "
    )


@pytest.mark.parametrize(
    ("mime", "data", "ending"),
    [
        ("audio/pcm;rate=24000", samples(), "wav"),
        ("audio/L16; rate=16000; channels=1", samples(), "wav"),
        # Raw samples that begin like a frame of MP3 are still raw samples.
        ("audio/pcm", samples(first=b"\xff\xfb"), "wav"),
        ("audio/pcm", samples(first=b"\x89P"), "wav"),
        # And a file with a header of its own is that file, whatever type was named.
        ("audio/pcm", media.pcm_to_wav(samples()), "wav"),
        ("audio/pcm", OGG, "ogg"),
        ("audio/mpeg", MP3, "mp3"),
        ("", MP3, "mp3"),
        ("application/octet-stream", box(b"ftyp", b"isom" + bytes(12)), "m4a"),
    ],
)
def test_what_speech_is_saved_as(mime: str, data: bytes, ending: str) -> None:
    route = media.choose(media.SPEECH, None, signed(openrouter=""))
    assert route is not None
    saved, what = media.finish(media.SPEECH, wire.Made(data, mime), route)
    assert what.ending == ending
    assert (saved[:4] == b"RIFF") is (ending == "wav")
    if mime.startswith("audio/pcm") and data[:4] not in (b"RIFF", b"OggS"):
        assert saved[44:] == data


def test_sound_without_a_type_or_a_header_is_not_guessed_at() -> None:
    route = media.choose(media.SPEECH, None, signed(openrouter=""))
    assert route is not None
    with pytest.raises(wire.MediaError, match="something that is not a media file where speech"):
        media.finish(media.SPEECH, wire.Made(samples(), "application/octet-stream"), route)
    with pytest.raises(wire.MediaError, match="a PNG picture where a video was asked for"):
        media.finish(media.VIDEO, wire.Made(png(), "video/mp4"), route)


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("A red circle on a white background", "a-red-circle-on-a-white-background"),
        ("  Größe: Ünïcode & more!  ", "groe-unicode-more"),
        ("../../etc/passwd", "etc-passwd"),
        (
            "one two three four five six seven eight nine ten",
            "one-two-three-four-five-six-seven-eight",
        ),
        ("supercalifragilisticexpialidocious " * 3, "supercalifragilisticexpialidocious"),
        ("日本語", "image"),
        ("", "image"),
    ],
)
def test_a_file_name_from_the_first_words(text: str, name: str) -> None:
    made = media.slug(text, "image")
    assert made == name
    assert len(made) <= media.SLUG_CHARS and "/" not in made and not made.startswith(".")


# ------------------------------------------------------- the next provider --

NO_MODEL = {"error": {"message": "Proxy model is not enabled in this region."}}


async def test_the_next_provider_is_asked_when_the_first_cannot_serve(
    project: Path, net: Net
) -> None:
    net.on("POST", f"{OPENAI}/images/generations", reply(NO_MODEL, 400))
    net.on("POST", f"{ROUTER}/images", picture_answer(usage={"cost": 0.04}))
    run = Run(project, net, signed(openai="", openrouter=""))
    said = await run("generate_image", prompt="a harbour")
    assert said == (
        "Saved generated/a-harbour.png: a PNG picture, 2 by 3 pixels, 1 KB. "
        "Made by openrouter:google/gemini-3.1-flash-image. OpenRouter charged $0.04. "
        "Before that, OpenAI refused the request (HTTP 400): Proxy model is not enabled "
        'in this region. The media setting can name who to ask first ("media": '
        '{"image": "openrouter"}).'
    )
    assert media.saved_path(said) == "generated/a-harbour.png"
    assert files(project) == ["generated/a-harbour.png"]
    # The same request went to both, and the one that could not serve it is asked last from then on.
    assert net.sent("POST", f"{ROUTER}/images")["prompt"] == "a harbour"
    again = await run("generate_image", prompt="a lighthouse")
    assert again.startswith("Saved generated/a-lighthouse.png")
    assert "Before that" not in again
    assert len(net.made("POST", f"{OPENAI}/images/generations")) == 1


@pytest.mark.parametrize("status", [401, 402, 403, 404, 429])
async def test_what_counts_as_not_being_able_to_serve(project: Path, net: Net, status: int) -> None:
    net.on("POST", f"{OPENAI}/images/generations", reply(NO_MODEL, status))
    net.on("POST", f"{ROUTER}/images", picture_answer())
    said = await Run(project, net, signed(openai="", openrouter=""))(
        "generate_image", prompt="a harbour"
    )
    assert said.startswith("Saved generated/a-harbour.png")
    assert f"(HTTP {status})" in said


@pytest.mark.parametrize(
    "words",
    [
        "Your request was rejected by the safety system.",
        "This prompt violates our content policy.",
        "Input was flagged by moderation.",
        "The request was blocked.",
    ],
)
async def test_a_request_that_was_turned_down_for_what_it_asks_goes_nowhere_else(
    project: Path, net: Net, words: str
) -> None:
    net.on("POST", f"{OPENAI}/images/generations", reply({"error": {"message": words}}, 400))
    net.on("POST", f"{ROUTER}/images", picture_answer())
    said = await Run(project, net, signed(openai="", openrouter=""))(
        "generate_image", prompt="a harbour"
    )
    assert said == f"Error: OpenAI refused the request (HTTP 400): {words}"
    assert net.made("POST", f"{ROUTER}/images") == []
    assert files(project) == []


@pytest.mark.parametrize("status", [408, 500, 503, 504])
async def test_a_provider_that_failed_on_its_side_may_have_made_something(
    project: Path, net: Net, status: int
) -> None:
    net.on("POST", f"{OPENAI}/images/generations", reply(NO_MODEL, status))
    net.on("POST", f"{ROUTER}/images", picture_answer())
    said = await Run(project, net, signed(openai="", openrouter=""))(
        "generate_image", prompt="a harbour"
    )
    assert said.startswith("Error: OpenAI ")
    assert net.made("POST", f"{ROUTER}/images") == []


async def test_the_provider_a_setting_names_is_the_only_one_asked(project: Path, net: Net) -> None:
    net.on("POST", f"{OPENAI}/images/generations", reply(NO_MODEL, 400))
    net.on("POST", f"{ROUTER}/images", picture_answer())
    run = Run(project, net, signed(openai="", openrouter=""), {"image": "openai"})
    said = await run("generate_image", prompt="a harbour")
    assert said == (
        "Error: OpenAI refused the request (HTTP 400): Proxy model is not enabled in this region."
    )
    assert net.made("POST", f"{ROUTER}/images") == []


async def test_when_nobody_can_serve_each_one_is_named(project: Path, net: Net) -> None:
    net.on("POST", f"{OPENAI}/images/generations", reply(NO_MODEL, 400))
    net.on("POST", f"{ROUTER}/images", reply({"error": {"message": "Insufficient credits"}}, 402))
    said = await Run(project, net, signed(openai="", openrouter=""))(
        "generate_image", prompt="a harbour"
    )
    assert said == (
        "Error: OpenAI refused the request (HTTP 400): Proxy model is not enabled in this "
        "region. OpenRouter says the account has no credit for this (HTTP 402): "
        "Insufficient credits."
    )
    assert files(project) == []


async def test_a_problem_after_the_next_provider_answered_names_both(
    project: Path, net: Net
) -> None:
    net.on("POST", f"{OPENAI}/images/generations", reply(NO_MODEL, 400))
    net.on("POST", f"{ROUTER}/images", reply({"data": []}))
    said = await Run(project, net, signed(openai="", openrouter=""))(
        "generate_image", prompt="a harbour"
    )
    assert said.startswith(
        "Error: OpenAI refused the request (HTTP 400): Proxy model is not enabled in this "
        "region. OpenRouter "
    )
    assert files(project) == []


async def test_a_job_that_was_accepted_is_not_started_again_elsewhere(
    project: Path, net: Net, pauses: list[float]
) -> None:
    # Google took the job, so it may be running and billed: a refusal when it
    # is looked at is an error, and no second video is started at OpenRouter.
    net.on("POST", f"{GOOGLE}/interactions", reply({"id": "v1_abc", "status": "in_progress"}))
    net.on("GET", f"{GOOGLE}/interactions/v1_abc", reply(NO_MODEL, 404))
    net.on("POST", f"{GOOGLE}/interactions/v1_abc/cancel", reply({"status": "cancelled"}))
    net.on("POST", f"{ROUTER}/videos", reply({"id": "j", "status": "pending"}))
    said = await Run(project, net, signed(gemini="", openrouter=""))(
        "generate_video", prompt="a marble on a track"
    )
    assert said.startswith("Error: Google Gemini ")
    assert net.made("POST", f"{ROUTER}/videos") == []
    assert files(project) == []


async def test_a_video_that_was_never_accepted_goes_to_the_next_provider(
    project: Path, net: Net, pauses: list[float]
) -> None:
    net.on("POST", f"{GOOGLE}/interactions", reply(NO_MODEL, 404))
    net.on("POST", f"{ROUTER}/videos", reply(NO_MODEL, 402))
    said = await Run(project, net, signed(gemini="", openrouter=""))(
        "generate_video", prompt="a marble on a track"
    )
    assert "Google Gemini has nothing at that address" in said
    assert "OpenRouter says the account has no credit for this (HTTP 402)" in said
    assert len(net.made("POST", f"{ROUTER}/videos")) == 1


def test_a_provider_that_cannot_be_used_is_passed_over_for_one_that_can() -> None:
    # Oracle Cloud signed in with no address has nowhere to send a request.
    found = media.choices(media.IMAGE, None, signed(oci="", openai="", openrouter=""))
    assert [route.name for route in found] == ["openai", "openrouter"]
    with pytest.raises(wire.MediaError, match="oci has no address"):
        media.choices(media.IMAGE, None, signed(oci=""))
    assert media.choices(media.VIDEO, None, signed(openai="")) == []
    named = media.choices(media.IMAGE, {"image": "openrouter"}, signed(openai="", openrouter=""))
    assert [route.name for route in named] == ["openrouter"]
