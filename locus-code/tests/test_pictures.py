# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Pictures: pasted into a message, mentioned as a file, read by a tool."""

from __future__ import annotations

import base64
from dataclasses import replace
from pathlib import Path
from typing import Any

import acp.schema as s
import pytest
from locus.core import media
from locus.core.messages import Message

from conftest import RecordingHost, say
from locus_code.engine import acp_agent, models, pictures
from locus_code.engine.session import Session
from locus_code.engine.store import SessionStore

PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(64))
JPEG = b"\xff\xd8\xff\xe0" + bytes(40)
PACKED = base64.b64encode(PNG).decode()
BLIND = "demo:blind"


def image(data: bytes = PNG) -> dict[str, Any]:
    return {"type": "image", "data": base64.b64encode(data).decode()}


@pytest.fixture
def seeing(monkeypatch: pytest.MonkeyPatch) -> None:
    """The demo model can see pictures, except the one named ``demo:blind``."""
    real = models.info
    monkeypatch.setattr(models, "info", lambda name: replace(real(name), vision=name != BLIND))


async def start(project: Path, model: str = "demo:coder") -> tuple[Session, RecordingHost]:
    host = RecordingHost()
    return await Session.create(cwd=project, host=host, model=model), host


async def prompts(session: Session) -> list[str]:
    state = await session.agent.get_state(session.id)
    return [m.content for m in state.messages if m.role.value == "user"]


# ------------------------------------------------------------ the checks --


def test_the_bytes_say_what_a_picture_is() -> None:
    assert pictures.kind_of(PNG) == "image/png"
    assert pictures.kind_of(JPEG) == "image/jpeg"
    assert pictures.kind_of(b"GIF89a" + bytes(10)) == "image/gif"
    assert pictures.kind_of(b"RIFF\x10\x00\x00\x00WEBPVP8 ") == "image/webp"
    assert pictures.kind_of(b"<svg></svg>") is None
    assert pictures.kind_of(b"") is None


def test_a_picture_is_taken_from_base64_whatever_type_its_sender_named() -> None:
    picture = pictures.decoded(PACKED[:20] + "\n" + PACKED[20:])

    assert picture.media_type == "image/png" and picture.data == PNG


@pytest.mark.parametrize(
    ("data", "why"),
    [
        ("not base64 !!", "not valid base64"),
        (base64.b64encode(b"plain words").decode(), "not a PNG, JPEG, GIF or WebP"),
        ("", "empty"),
    ],
)
def test_what_is_not_a_picture_is_refused_with_the_reason(data: str, why: str) -> None:
    with pytest.raises(pictures.NotAPicture, match=why):
        pictures.decoded(data)


def test_a_picture_over_the_limit_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pictures, "MAX_BYTES", 32)

    with pytest.raises(pictures.NotAPicture, match="limit"):
        pictures.decoded(PACKED)
    with pytest.raises(pictures.NotAPicture, match="limit"):
        pictures.checked(PNG)


def test_a_person_is_shown_that_there_was_a_picture_never_its_bytes() -> None:
    result = "shot.png (image/png, 72 bytes)" + media.encode_image(PNG)

    assert PACKED not in pictures.shown(result)
    assert pictures.PLACEHOLDER in pictures.shown(result)
    assert pictures.summary(result) == f"Picture · PNG · {len(PNG)} bytes"
    assert pictures.summary("three lines\nof plain\ntext") is None


def test_a_picture_is_counted_as_a_picture_not_as_its_characters() -> None:
    big = b"\x89PNG\r\n\x1a\n" + bytes(3_000_000)
    text = "what is this?" + media.encode_image(big)

    assert pictures.tokens(text) < 2_000


# ------------------------------------------ the cloud responses endpoint --


def test_a_responses_body_sends_a_pasted_picture_as_an_image_part() -> None:
    body = {
        "model": "m",
        "input": [
            {
                "type": "message",
                "role": "user",
                "content": [
                    {"type": "input_text", "text": "before" + media.encode_image(PNG) + "after"}
                ],
            }
        ],
    }

    (item,) = pictures.in_responses_body(body)["input"]

    assert [part["type"] for part in item["content"]] == ["input_text", "input_image", "input_text"]
    assert item["content"][1]["image_url"] == f"data:image/png;base64,{PACKED}"
    assert item["content"][0]["text"] == "before" and item["content"][2]["text"] == "after"


def test_a_responses_body_sends_the_latest_tool_pictures_and_drops_older_ones() -> None:
    shots = [
        {
            "type": "function_call_output",
            "call_id": f"c{n}",
            "output": f"shot {n}" + media.encode_image(PNG),
        }
        for n in range(5)
    ]
    plain = {"type": "function_call_output", "call_id": "p", "output": "no picture"}

    items = pictures.in_responses_body({"input": [*shots, plain]})["input"]

    for old in items[:2]:
        assert isinstance(old["output"], str) and PACKED not in old["output"]
        assert media.EARLIER_IMAGE_OMITTED in old["output"]
    for recent in items[2:5]:
        assert [part["type"] for part in recent["output"]] == ["input_text", "input_image"]
    assert items[5]["output"] == "no picture"


def test_a_responses_body_without_pictures_is_left_alone() -> None:
    body = {
        "model": "m",
        "input": [
            {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "hi"}]},
            {"type": "function_call_output", "call_id": "c", "output": "done"},
            {"type": "function_call", "call_id": "c", "name": "t", "arguments": "{}"},
        ],
    }
    before = repr(body)

    assert repr(pictures.in_responses_body(body)) == before
    assert pictures.in_responses_body({"input": "text"}) == {"input": "text"}


def test_the_sdks_responses_transport_carries_pictures_once_taught() -> None:
    """The guard on the SDK's layout: the body its transport builds holds the image."""
    from locus.models.providers.oci import responses as transport

    assert models._teach_responses_pictures() is True
    assert models._teach_responses_pictures() is True, "teaching it twice wraps it once"

    body = transport.build_request_body(
        [
            Message.system("be brief"),
            Message.user("what is in [Image #1]?\n\n[Image #1]" + media.encode_image(PNG)),
        ],
        model="openai.gpt-5.3-codex",
    )

    (item,) = [i for i in body["input"] if i.get("role") == "user"]
    kinds = [part["type"] for part in item["content"]]
    assert kinds == ["input_text", "input_image"]
    assert PACKED not in item["content"][0]["text"]


def test_a_cloud_model_newer_than_the_sdks_records_is_still_known_by_its_name() -> None:
    newer = models.info("oci:openai.gpt-9.9-nova")
    known = models.info("oci:openai.gpt-4.1")

    assert newer.vision is True and newer.edit_format == known.edit_format
    assert models.info("oci:meta.llama-3.3-70b-instruct").vision is False
    assert models.info("oci:unheard.of-model").vision is False


# ------------------------------------------------------------ in a turn --


async def test_a_pasted_picture_reaches_the_model_under_its_label(
    project: Path, seeing: None
) -> None:
    session, host = await start(project)
    assert session.status()["vision"] is True

    await session.prompt([*say("echo what is wrong in [Image #1]"), image()])

    (prompt,) = await prompts(session)
    assert prompt.startswith("echo what is wrong in [Image #1]")
    assert prompt.count("[Image #1]") == 2, "once where it was placed, once on the picture"
    (sent,) = media.images(prompt)
    assert sent.media_type == "image/png" and base64.b64decode(sent.data) == PNG
    assert host.notices == []

    # What is kept for the person, and replayed, names the picture and holds no bytes.
    kept = [r for r in session.store.transcript() if r.get("kind") == "user"]
    assert [r["text"] for r in kept] == ["echo what is wrong in [Image #1]"]
    assert PACKED not in session.store.transcript_path.read_text(encoding="utf-8")
    assert session.meta.title == "echo what is wrong in [Image #1]"
    await session.close()


async def test_a_picture_with_no_label_in_the_text_gets_one(project: Path, seeing: None) -> None:
    session, _ = await start(project)

    await session.prompt([image(), image(JPEG), *say("echo compare them")])

    (prompt,) = await prompts(session)
    assert prompt.startswith("echo compare them [Image #1] [Image #2]")
    assert [p.media_type for p in media.images(prompt)] == ["image/png", "image/jpeg"]
    await session.close()


async def test_a_picture_alone_is_a_message(project: Path, seeing: None) -> None:
    session, _ = await start(project)

    result = await session.prompt([image()])

    assert result.stop_reason == "end_turn" and session.meta.turns == 1
    (prompt,) = await prompts(session)
    assert pictures.count(prompt) == 1
    await session.close()


async def test_a_model_that_cannot_see_is_not_sent_the_picture_and_everyone_is_told(
    project: Path, seeing: None
) -> None:
    session, host = await start(project, BLIND)
    assert session.status()["vision"] is False

    await session.prompt([*say("echo what is in [Image #1]"), image()])

    (prompt,) = await prompts(session)
    assert pictures.count(prompt) == 0 and PACKED not in prompt
    assert "This model cannot see pictures" in prompt
    ((severity, title, detail),) = host.notices
    assert severity == "warning" and title == f"{BLIND} cannot see pictures"
    assert "a picture, not sent" in detail
    await session.close()


async def test_nothing_but_a_picture_the_model_cannot_see_is_not_a_turn(
    project: Path, seeing: None
) -> None:
    session, host = await start(project, BLIND)

    result = await session.prompt([image()])

    assert result.stop_reason == "end_turn" and session.meta.turns == 0
    assert [title for _, title, _ in host.notices] == [f"{BLIND} cannot see pictures"]
    await session.close()


async def test_a_picture_that_cannot_be_sent_keeps_its_number(project: Path, seeing: None) -> None:
    session, host = await start(project)

    await session.prompt(
        [
            *say("echo compare [Image #1] and [Image #2]"),
            {"type": "image", "data": base64.b64encode(b"plain words").decode()},
            image(),
        ]
    )

    (prompt,) = await prompts(session)
    assert pictures.count(prompt) == 1
    assert "[Image #2]\n[locus-image" in prompt, "the good one is still the second"
    assert "[Image #1] could not be attached" in prompt
    ((severity, title, detail),) = host.notices
    assert (severity, title) == ("warning", "A picture was not sent")
    assert detail.startswith("[Image #1]: it is not a PNG")
    await session.close()


async def test_a_message_carries_only_so_many_pictures(
    project: Path, seeing: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pictures, "MAX_PER_MESSAGE", 2)
    session, host = await start(project)

    await session.prompt([*say("echo all of these"), image(), image(), image()])

    (prompt,) = await prompts(session)
    assert pictures.count(prompt) == 2
    ((_, title, detail),) = host.notices
    assert title == "A picture was not sent" and detail.startswith("[Image #3]: a message carries")
    await session.close()


async def test_a_mentioned_picture_file_is_attached_as_a_picture(
    project: Path, seeing: None
) -> None:
    (project / "shot.png").write_bytes(PNG)
    session, host = await start(project)

    await session.prompt(
        [*say("echo look at"), {"type": "file", "path": str(project / "shot.png"), "name": "x"}]
    )

    (prompt,) = await prompts(session)
    assert prompt.startswith("echo look at @shot.png")
    assert '<attached-file path="shot.png">' in prompt
    (sent,) = media.images(prompt)
    assert base64.b64decode(sent.data) == PNG, "attached whole, not cut at the text limit"
    assert host.notices == []
    await session.close()


async def test_a_mentioned_picture_file_is_explained_to_a_model_that_cannot_see(
    project: Path, seeing: None
) -> None:
    (project / "shot.png").write_bytes(PNG)
    session, host = await start(project, BLIND)

    await session.prompt(
        [*say("echo look at"), {"type": "file", "path": str(project / "shot.png"), "name": "x"}]
    )

    (prompt,) = await prompts(session)
    assert pictures.count(prompt) == 0
    assert "this model cannot see images" in prompt
    assert [title for _, title, _ in host.notices] == [f"{BLIND} cannot see pictures"]
    await session.close()


async def test_a_picture_read_by_a_tool_is_shown_as_one_line(project: Path, seeing: None) -> None:
    (project / "shot.png").write_bytes(PNG)
    session, host = await start(project)

    await session.prompt(say("read shot.png"))

    (view,) = host.by_tool("read")
    assert view.status == "completed" and view.is_error is False
    assert view.summary == f"Picture · PNG · {len(PNG)} bytes"
    assert view.text is None
    assert PACKED not in host.text
    assert PACKED not in session.store.transcript_path.read_text(encoding="utf-8")
    # The model was given the picture itself.
    state = await session.agent.get_state(session.id)
    (result,) = [m.content for m in state.messages if m.role.value == "tool"]
    assert pictures.count(result) == 1
    await session.close()


async def test_a_tool_keeps_a_picture_from_a_model_that_cannot_see(
    project: Path, seeing: None
) -> None:
    (project / "shot.png").write_bytes(PNG)
    session, _ = await start(project, BLIND)

    await session.prompt(say("read shot.png"))

    state = await session.agent.get_state(session.id)
    (result,) = [m.content for m in state.messages if m.role.value == "tool"]
    assert pictures.count(result) == 0 and "cannot see images" in result
    await session.close()


async def test_switching_to_a_model_that_cannot_see_takes_the_pictures_out(
    project: Path, seeing: None
) -> None:
    session, host = await start(project)
    await session.prompt([*say("echo first [Image #1]"), image()])
    await session.prompt(say("echo second"))

    await session.set_model(BLIND)

    first, second = await prompts(session)
    assert pictures.count(first) == 0 and PACKED not in first
    assert pictures.REMOVED in first and first.startswith("echo first [Image #1]")
    assert second == "echo second"
    ((severity, title, detail),) = host.notices
    assert (severity, title) == ("warning", f"{BLIND} cannot see pictures")
    assert "taken out" in detail

    # The conversation goes on, and a saved copy opens the same way.
    await session.prompt(say("echo third"))
    assert len(await prompts(session)) == 3
    session_id = session.id
    await session.close()
    reopened = await Session.open(
        store=SessionStore(project.resolve(), session_id), host=RecordingHost()
    )
    assert pictures.count((await prompts(reopened))[0]) == 0
    await reopened.close()


async def test_switching_between_models_that_see_keeps_the_pictures(
    project: Path, seeing: None
) -> None:
    session, host = await start(project)
    await session.prompt([*say("echo first"), image()])

    await session.set_model("demo:other")

    assert pictures.count((await prompts(session))[0]) == 1
    assert host.notices == []
    await session.close()


# ------------------------------------------------------------ on the wire --


def test_an_image_block_becomes_a_picture_whatever_type_it_names() -> None:
    block = s.ImageContentBlock(type="image", data=PACKED, mime_type="image/jpeg")

    assert acp_agent._block(block) == {"type": "image", "data": PACKED}


def test_an_embedded_picture_resource_becomes_a_picture() -> None:
    picture = s.EmbeddedResourceContentBlock(
        type="resource",
        resource=s.BlobResourceContents(blob=PACKED, mime_type="image/png", uri="file:///x.png"),
    )
    other = s.EmbeddedResourceContentBlock(
        type="resource",
        resource=s.BlobResourceContents(blob="AAAA", mime_type="application/pdf", uri="file:///x"),
    )

    assert acp_agent._block(picture) == {"type": "image", "data": PACKED}
    assert acp_agent._block(other) is None
