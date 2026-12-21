# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The tools the agent makes pictures, speech and video with."""

from __future__ import annotations

import contextlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
from locus.tools import tool
from locus.tools.context import current_tool_context, report_progress

from locus_code.engine import media_wire as wire
from locus_code.engine.media.base import (
    IMAGE,
    KINDS,
    MAX_PROMPT_CHARS,
    MAX_SPEECH_CHARS,
    MOST_SECONDS,
    NAMES,
    SETTING,
    SPEECH,
    VIDEO,
    VIDEO_SECONDS,
    VIDEO_WAIT,
    KeyFor,
    Progress,
    Settings,
)
from locus_code.engine.media.choice import choices, missing, routes
from locus_code.engine.media.files import _references, _shown, facts, finish, save, settle
from locus_code.engine.media_wire import Ask, Made, MediaError, Route

if TYPE_CHECKING:
    from locus.tools.decorator import Tool


@dataclass
class _Maker:
    """What the three tools make media with; the arguments of :func:`make_tools`."""

    cwd: Callable[[], Path]
    key_for: KeyFor
    settings: Settings
    transport: httpx.AsyncBaseTransport | None
    #: For each kind, who could not serve a request in this session: asked last
    #: from then on, so that each piece does not start with the same refusal.
    later: dict[str, set[str]] = field(default_factory=dict)

    async def asked(
        self, route: Route, kind: str, ask: Ask
    ) -> tuple[Made | None, MediaError | None]:
        """What ``route`` made; or ``None`` and why somebody else may be asked.

        Somebody else may be asked only when its first answer was a refusal to
        serve: after any other answer, a job may be running on its side.
        """
        answers: list[int] = []

        async def heard(response: httpx.Response) -> None:
            answers.append(response.status_code)

        try:
            async with httpx.AsyncClient(
                transport=self.transport, event_hooks={"response": [heard]}
            ) as client:
                return await wire.make(client, route, kind, ask), None
        except wire.Refused as exc:
            if len(answers) == 1 and exc.elsewhere:
                return None, exc
            raise

    async def generate(
        self, kind: str, text: str, path: str, ask: Ask, references: list[str] | None = None
    ) -> str:
        folder = Path(self.cwd())
        key = ""
        #: What each provider said that could not serve the request.
        turned: list[str] = []
        try:
            found = choices(kind, self.settings, self.key_for)
            if not found:
                return "Error: " + missing(kind)
            found.sort(key=lambda route: route.name in self.later.get(kind, ()))
            key = found[0].key
            stem = settle(path, folder, text, kind)
            ask.references = _references(list(references or []), folder)
            route, made, refusal = found[0], None, None
            for route in found:
                key = route.key
                made, refusal = await self.asked(route, kind, ask)
                if made is not None or route is found[-1]:
                    break
                turned.append(wire.scrub(str(refusal), key).rstrip("."))
                self.later.setdefault(kind, set()).add(route.name)
            if made is None:
                raise refusal or MediaError(f"{route.who} returned nothing")
            data, what = finish(kind, made, route)
            saved = save(stem, what.ending, data)
        except MediaError as exc:
            said = [*turned, wire.scrub(str(exc), key).rstrip(".")]
            return "Error: " + " ".join(f"{one}." for one in said)
        line = f"Saved {_shown(saved, folder)}: {facts(data, what)}. Made by {route.label}"
        if made.voice:
            line += f" (voice {made.voice})"
        if made.cost is not None:
            line += f". {route.who} charged ${made.cost:.4f}".rstrip("0").rstrip(".")
        line += "."
        if turned:
            line += (
                f" Before that, {'. '.join(turned)}. The {SETTING} setting can name who to "
                f'ask first ("{SETTING}": {{"{kind}": "{route.name}"}}).'
            )
        return line


def _unsendable(text: str, most: int, what: str) -> str | None:
    """Why ``text`` cannot be sent, or ``None``."""
    if not str(text or "").strip():
        return f"Error: {what} is empty."
    if len(text) > most:
        return f"Error: {what} is {len(text):,} characters, and at most {most:,} are sent."
    return None


def _whole_seconds(seconds: Any) -> int | None:
    """``seconds`` as the length of a video, or ``None`` when it is not one."""
    length: Any = seconds
    if isinstance(length, float) and length.is_integer():
        # A model writes 5.0 as readily as 5.
        length = int(length)
    if isinstance(length, bool) or not isinstance(length, int) or not 0 <= length <= MOST_SECONDS:
        return None
    return length


def make_tools(
    cwd: Callable[[], Path],
    key_for: KeyFor,
    settings: Settings = None,
    *,
    progress: Progress | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    wait: float = VIDEO_WAIT,
) -> list[Tool]:
    """The tools of the kinds somebody signed in can make now.

    ``cwd`` is called for the project folder: a session can move. ``settings``
    is the ``media`` setting, or a function that returns it. ``progress`` is
    told what a video job is doing. ``transport`` replaces the network, for
    tests.
    """
    maker = _Maker(cwd, key_for, settings, transport)

    async def generate_image(
        prompt: str,
        path: str = "",
        size: str = "",
        references: list[str] = [],  # noqa: B006 - read, never changed
    ) -> str:
        """Make a picture from a description and save it as a file in the project.

        A media model of a provider the user is signed in to makes it, and the
        user's account is billed for it. Describe what the picture shows, its
        style and any text in it. To change or combine existing pictures, name
        them as references and say what to do with them. Look at the result
        with the read tool when you need to check it.

        Args:
            prompt: What the picture shows.
            path: Where to save it, inside the project. Left out, a name is
                made from the prompt under generated/. An existing file is
                never replaced.
            size: 1024x1024, an aspect ratio like 16:9, or square, landscape,
                portrait. Left out, the provider decides.
            references: Up to four picture files to edit or to draw on.
        """
        if problem := _unsendable(prompt, MAX_PROMPT_CHARS, "the prompt"):
            return problem
        try:
            wanted = wire.shape(size)
        except MediaError as exc:
            return f"Error: {exc}."
        return await maker.generate(IMAGE, prompt, path, Ask(prompt.strip(), wanted), references)

    async def generate_speech(text: str, path: str = "", voice: str = "") -> str:
        """Have a text spoken aloud and save the audio as a file in the project.

        A speech model of a provider the user is signed in to speaks it, and
        the user's account is billed for it. The text is spoken as written.

        Args:
            text: The words to speak.
            path: Where to save it, inside the project. Left out, a name is
                made from the text under generated/. An existing file is never
                replaced, and the file's ending is the format that came back.
            voice: A voice of the provider. Left out, its usual one.
        """
        if problem := _unsendable(text, MAX_SPEECH_CHARS, "the text"):
            return problem
        wanted = Path(str(path or "")).suffix.lower().lstrip(".")
        ask = Ask(text.strip(), voice=str(voice or "").strip(), format=wanted)
        return await maker.generate(SPEECH, text, path, ask)

    async def generate_video(prompt: str, path: str = "", seconds: int = 0, size: str = "") -> str:
        """Make a short video from a description and save it as a file in the project.

        A video model of a provider the user is signed in to makes it. It takes
        minutes and costs far more than a picture, by the second: keep it
        short, and make one only when the user wants a video.

        Args:
            prompt: What happens in the video: the subject, the motion, the
                camera, the sound.
            path: Where to save it, inside the project. Left out, a name is
                made from the prompt under generated/. An existing file is
                never replaced.
            seconds: Its length. Left out, 5 seconds. Each model has lengths it
                accepts, and says so when another is asked for.
            size: A resolution like 720p, an aspect ratio like 16:9, or
                1280x720. Left out, the provider decides.
        """
        if problem := _unsendable(prompt, MAX_PROMPT_CHARS, "the prompt"):
            return problem
        length = _whole_seconds(seconds)
        if length is None:
            return f"Error: seconds is {seconds!r}: a whole number up to {MOST_SECONDS}."
        try:
            wanted = wire.shape(size)
        except MediaError as exc:
            return f"Error: {exc}."
        context = current_tool_context()
        call_id = getattr(context, "tool_call_id", None) or NAMES[VIDEO]
        ticks = 0

        async def tell(text: str) -> None:
            nonlocal ticks
            ticks += 1
            with contextlib.suppress(Exception):
                report_progress(float(ticks), None, text)
            if progress is not None:
                await progress(call_id, text)

        ask = Ask(prompt.strip(), wanted, length or VIDEO_SECONDS, progress=tell, wait=wait)
        return await maker.generate(VIDEO, prompt, path, ask)

    made_by: dict[str, Callable[..., Awaitable[str]]] = {
        IMAGE: generate_image,
        SPEECH: generate_speech,
        VIDEO: generate_video,
    }
    can = routes(settings, key_for)
    return [
        tool(name=NAMES[kind], emits_progress=kind == VIDEO)(made_by[kind])
        for kind in KINDS
        if kind in can
    ]
