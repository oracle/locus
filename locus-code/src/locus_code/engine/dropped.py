# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Results the agent takes out of the conversation: ``drop_tool_result``.

Every request to a model carries the whole conversation, the output of every
tool call included. A long file that was read once, or the log of a build
that has since been fixed, is paid for again on every step that follows and
crowds out what matters now. Compaction answers that for the conversation as
a whole. This is the small version: the agent names one result it has
finished with, and from the next step on the model is sent a short note in
its place.

Nothing is lost. The result is kept whole in the session's result store and
``fetch_tool_result`` pages it back under the key the note names. The saved
conversation is not changed either: the note stands in for the result on the
way to the model (a ``before model call`` hook), so a session that is resumed
drops the same results, and one that is exported still has them.

What compaction clears is kept the same way
--------------------------------------------

When the conversation nears the model's context window, the agent compacts
it by itself, and the first thing that does is clear old tool results: each
becomes a line that names the call. The SDK keeps the newest result and as
many before it as fit, whether the model has read them or not. A step that
brings back more than fits (a dozen files read at once) therefore loses
results the model never saw, and "call the tool again" brings the same flood
back.

So every result is noted before a compaction (``on_before_compaction``), and
one that comes out of it cleared is kept whole under a key, like a dropped
one. The model is sent a note that names the key, says whether it had read
the result, and, where it had not, asks for fewer results in a step.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from locus.hooks.provider import HookPriority, HookProvider
from locus.memory.compaction import CLEARED_OUTPUT_KEY
from locus.tools.decorator import Tool, tool

log = logging.getLogger("locus_code.dropped")

NAME = "drop_tool_result"

#: A result shorter than this is not worth a note in its place.
MIN_CHARS = 1_500
#: How many results a listing names.
LISTED = 12

_UNSAFE = re.compile(r"[^A-Za-z0-9_.-]+")


#: What every key of a dropped result starts with. It has the layout of a
#: result key (run, step, tool, then the call), which is the only layout the
#: result store looks up.
KEY_PREFIX = "locus:result:dropped:0:drop_tool_result:"

#: The last part of the key of a call whose id leaves nothing to name it by.
_NAMELESS = "call"


def key_for(call_id: str) -> str:
    """The key a dropped result is kept under, for ``fetch_tool_result``."""
    safe = _UNSAFE.sub("-", call_id)[:120]
    # A part made of dots alone is not one the result store reads as a name.
    return KEY_PREFIX + (safe if safe.strip(".") else _NAMELESS)


@dataclass(frozen=True)
class Seen:
    """A tool result the model has been sent."""

    call_id: str
    tool: str
    about: str
    content: str

    @property
    def size(self) -> int:
        return len(self.content)


def _role(message: Any) -> str:
    return str(getattr(getattr(message, "role", ""), "value", getattr(message, "role", "")))


def _about(arguments: Any) -> str:
    """What a call was about, in a few words: its first short argument."""
    if not isinstance(arguments, dict):
        return ""
    for name in ("path", "command", "pattern", "url", "query", "uri", "description"):
        value = arguments.get(name)
        if isinstance(value, str) and value.strip():
            return " ".join(value.split())[:70]
    for value in arguments.values():
        if isinstance(value, str) and value.strip():
            return " ".join(value.split())[:70]
    return ""


def cleared_note(seen: Seen, *, read: bool) -> str:
    """What the model is sent in place of a result that compaction cleared."""
    what = f"{seen.size:,} characters from {seen.tool}" + (f" ({seen.about})" if seen.about else "")
    if read:
        how = "This result was cleared when the conversation was compacted to make room"
        advice = ""
    else:
        how = (
            "This result was cleared before you could read it: more came back in one step "
            "than the context window holds"
        )
        advice = (
            " Read such results one at a time, each in a step of its own: several at once "
            "are cleared again before you see them."
        )
    return (
        f"[{how}: {what}. It is kept whole: read it, a page at a time, with "
        f'fetch_tool_result(key="{key_for(seen.call_id)}").{advice}]'
    )


def _lossy_stub(message: Any, content: str) -> bool:
    """Whether ``message`` is a result compaction cleared with nothing to read it back by."""
    metadata = getattr(message, "metadata", None) or {}
    return (
        bool(metadata.get(CLEARED_OUTPUT_KEY))
        and content.startswith("[output cleared to free context:")
        and "fetch_tool_result(" not in content
    )


def note(seen: Seen, reason: str) -> str:
    """What the model is sent in place of a dropped result."""
    why = f" Reason: {' '.join(reason.split())[:200]}." if reason.strip() else ""
    return (
        f"[This result was taken out of the conversation with {NAME} to make room: "
        f"{seen.size:,} characters from {seen.tool}"
        + (f" ({seen.about})" if seen.about else "")
        + f".{why} It is kept whole: read it again with "
        f'fetch_tool_result(key="{key_for(seen.call_id)}") if you need it.]'
    )


class Dropped(HookProvider):
    """The results left out of what the model is sent, and what stands in for each."""

    def __init__(self, path: Path, save: Callable[[str, str], None]) -> None:
        self._path = path
        self._save = save
        #: Call id to the note sent in its place.
        self._notes: dict[str, str] = {}
        #: The results in the conversation as of the latest model call.
        self._seen: dict[str, Seen] = {}
        #: The results as they were when the latest compaction began, and which
        #: of them the model had been sent by then.
        self._before: dict[str, Seen] = {}
        self._read: frozenset[str] = frozenset()
        self._load()

    @property
    def priority(self) -> int:
        return HookPriority.DEFAULT

    # ----------------------------------------------------------- the file --

    def _load(self) -> None:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(data, dict):
            self._notes = {str(k): str(v) for k, v in data.items() if isinstance(v, str)}

    def _store(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(self._notes, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            # The drop still holds for this run; a resumed session sends the result again.
            log.warning("the dropped results could not be saved: %s", exc)

    # ------------------------------------------------------------ the hook --

    @staticmethod
    def _results(messages: list[Any]) -> list[tuple[int, Any, Seen]]:
        """The tool results among ``messages``: where each is, the message, and what it holds."""
        calls: dict[str, tuple[str, Any]] = {}
        found = []
        for index, message in enumerate(messages):
            role = _role(message)
            if role == "assistant":
                for call in getattr(message, "tool_calls", None) or []:
                    calls[str(call.id)] = (str(call.name), getattr(call, "arguments", None))
                continue
            call_id = str(getattr(message, "tool_call_id", "") or "")
            content = getattr(message, "content", None)
            if role != "tool" or not call_id or not isinstance(content, str):
                continue
            name, arguments = calls.get(call_id, ("a tool", None))
            found.append((index, message, Seen(call_id, name, _about(arguments), content)))
        return found

    async def on_before_compaction(self, event: Any) -> None:
        """The conversation is about to be compacted: note every result as it is now."""
        self._before = {
            item.call_id: item
            for _, message, item in self._results(list(event.messages))
            if item.call_id not in self._notes and not _lossy_stub(message, item.content)
        }
        self._read = frozenset(self._seen)

    def _keep_cleared(self, call_id: str) -> str | None:
        """Keep whole a result compaction cleared; the note that goes in its place, if it was
        noted before the compaction."""
        item = self._before.pop(call_id, None)
        if item is None:
            return None
        self._save(key_for(call_id), item.content)
        self._notes[call_id] = cleared_note(item, read=call_id in self._read)
        return self._notes[call_id]

    async def on_before_model_call(self, event: Any) -> None:
        """Note what the model is about to be sent; put a note in place of what was dropped,
        and of what a compaction cleared."""
        messages = list(event.messages)
        seen: dict[str, Seen] = {}
        changed = kept = False
        for index, message, item in self._results(messages):
            standing = self._notes.get(item.call_id)
            if standing is None and _lossy_stub(message, item.content):
                standing = self._keep_cleared(item.call_id)
                kept = kept or standing is not None
            if standing is not None:
                if item.content != standing:
                    messages[index] = message.model_copy(update={"content": standing})
                    changed = True
                continue
            seen[item.call_id] = item
        self._seen = seen
        self._before = {}
        if kept:
            self._store()
        if changed:
            event.messages = messages

    # ------------------------------------------------------------ the tool --

    def listing(self) -> str:
        """The longest results still in the conversation, for choosing one to drop."""
        worth = sorted(
            (item for item in self._seen.values() if item.size >= MIN_CHARS and item.tool != NAME),
            key=lambda item: item.size,
            reverse=True,
        )
        if not worth:
            return (
                f"No result in the conversation is longer than {MIN_CHARS:,} characters, so "
                "there is nothing worth dropping."
            )
        lines = [
            f"- call_id {item.call_id}: {item.size:,} characters from {item.tool}"
            + (f" ({item.about})" if item.about else "")
            for item in worth[:LISTED]
        ]
        more = len(worth) - LISTED
        tail = f"\n… and {more} more." if more > 0 else ""
        return (
            "The longest results in the conversation. Drop one you have finished with by "
            "calling this tool again with its call_id:\n" + "\n".join(lines) + tail
        )

    def drop(self, call_id: str, reason: str = "") -> str:
        """Leave one result out from the next step on. Returns what to tell the model."""
        call_id = call_id.strip()
        if call_id in self._notes:
            return f"Error: the result of {call_id} was dropped already."
        item = self._seen.get(call_id)
        if item is None:
            return (
                f"Error: no result with call_id {call_id} is in the conversation. A result of "
                "this step cannot be dropped yet. Call this tool without a call_id to list "
                "the ones that can."
            )
        if item.tool == NAME:
            return "Error: that is the answer of this tool, not a result worth dropping."
        if item.size < MIN_CHARS:
            return (
                f"Error: that result is {item.size:,} characters, too short to be worth a note "
                f"in its place (the least is {MIN_CHARS:,})."
            )
        key = key_for(call_id)
        self._save(key, item.content)
        self._notes[call_id] = note(item, reason)
        self._seen.pop(call_id, None)
        self._store()
        return (
            f"Dropped {item.size:,} characters from {item.tool}"
            + (f" ({item.about})" if item.about else "")
            + f". From the next step on a short note stands in its place. It is kept whole "
            f'under the key "{key}" for fetch_tool_result.'
        )

    def stand(self, call_id: str, note: str, *, content: str | None = None) -> None:
        """Let ``note`` stand for the result of ``call_id`` from now on.

        For a result that never reaches the model as it was: one held back
        because its step had brought back all that fits
        (:mod:`~locus_code.engine.fitting`). With ``content`` the result is
        kept whole under its key first.
        """
        if content is not None:
            self._save(key_for(call_id), content)
        self._notes[call_id] = note
        self._store()

    @property
    def count(self) -> int:
        return len(self._notes)


def make_tool(dropped: Dropped) -> Tool:
    """The ``drop_tool_result`` tool over one session's dropped results."""

    async def drop_tool_result(call_id: str = "", reason: str = "") -> str:
        """Take the result of one earlier tool call out of the conversation, to make room.

        Every step carries every earlier result again. When a long one is of
        no more use (a file you have finished reading, the output of a command
        you have acted on), drop it: a short note takes its place and the
        conversation gets that much lighter. Nothing is lost: the note names a
        key, and fetch_tool_result reads the result back under it.

        Do not drop what you still work from, and do not drop a result only to
        read it again. Results under 1,500 characters are not worth it.

        Args:
            call_id: The id of the tool call whose result to drop. Leave it
                empty to list the longest results with their ids.
            reason: A few words on why it is no longer needed, kept in the note.
        """
        if not call_id.strip():
            return dropped.listing()
        return dropped.drop(call_id, reason)

    made: Tool = tool(name=NAME)(drop_tool_result)
    return made


def summary(result: str) -> str:
    """The result line of a call."""
    first = " ".join(result.strip().splitlines()[0].split()) if result.strip() else ""
    if first.startswith("Dropped "):
        return first.split(". From the next step")[0][:80]
    if first.startswith("The longest results"):
        return f"{result.count('- call_id ')} listed"
    return first.rstrip(".")[:80]
