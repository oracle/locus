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
becomes a line that names the call. The SDK clears what the model has read
first, and keeps whole the results it has not read while they fit. A step
that brings back more than fits (a dozen files read at once) still loses
results the model never saw, and "call the tool again" brings the same flood
back.

So every result is noted before a compaction (``on_before_compaction``), and
one that comes out of it cleared is kept whole under a key, like a dropped
one. The model is sent a note that names the key, says whether it had read
the result, and, where it had not, asks for fewer results in a step.

A result of the turn in progress is one the model was sent and has not
answered the user from yet. When a compaction clears such results, the notes
in their place are far up the conversation, and a model about to answer
answers from what is left: it gives the files it can no longer see the
content of the ones it can. So the model is told once more where it is
looking, after the newest result: which results of this turn went, each with
the call that reads it back, and to read back the ones its answer rests on.
A page that was read back is named for the result it is a page of. A result
that was a note already, one held back or dropped, is not among them.

A small model reads back one page of each and answers for the rest. So the
note for a result of the turn in progress ends with the lines of the result
nearest to the request (:mod:`~locus_code.engine.nearlines`): the lines that
hold words of the request few other lines of the result hold. A request that
names nothing the result holds leaves the note as it was.

A page read back names the key it was read by, not the file. So each goes to
the model with a line before it that says which call it is a page of.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable, Mapping, Sequence, Set
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from locus.agent.completion import AUTOMATED_NOTE_KEY
from locus.agent.verification import EPHEMERAL_MESSAGE_KEY
from locus.hooks.provider import HookPriority, HookProvider
from locus.memory.compaction import CLEARED_OUTPUT_KEY, SUMMARY_MESSAGE_KEY
from locus.memory.manager import MEMORY_BLOCK_METADATA_KEY
from locus.tools.decorator import Tool, tool

from locus_code.engine import nearlines

log = logging.getLogger("locus_code.dropped")

NAME = "drop_tool_result"
#: The tool that reads a kept result back.
FETCH = "fetch_tool_result"

#: A result shorter than this is not worth a note in its place.
MIN_CHARS = 1_500
#: How many results a listing names.
LISTED = 12
#: How many cleared results of the turn in progress the model is told of by name.
NAMED = 8
#: What a note carries of the result it stands for: its lines nearest to the
#: request, and how near a line has to be. At a half, a line needs a word of the
#: request that two lines of the result hold at most, or several that few do.
NEAR_CHARS = 600
NEAR_LEAST = 0.5
#: How a cleared result that is not kept here is read back: its own stub says
#: it, with the archive or the handle it names, or by calling the tool again.
IN_ITS_PLACE = "as the note in its place says"

#: What marks a message in the user's role that the user did not write: a note
#: of the loop's, a summary, the memory block. A turn does not begin at one.
_NOT_A_REQUEST = (
    AUTOMATED_NOTE_KEY,
    EPHEMERAL_MESSAGE_KEY,
    SUMMARY_MESSAGE_KEY,
    MEMORY_BLOCK_METADATA_KEY,
)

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
    #: What the call was made with.
    arguments: Any = field(default=None, compare=False, repr=False)

    @property
    def size(self) -> int:
        return len(self.content)

    @property
    def label(self) -> str:
        """The call in a few words: the tool, and what it was about."""
        return f"{self.tool} ({self.about})" if self.about else self.tool


def _role(message: Any) -> str:
    return str(getattr(getattr(message, "role", ""), "value", getattr(message, "role", "")))


def _metadata(message: Any) -> dict[str, Any]:
    found = getattr(message, "metadata", None)
    return found if isinstance(found, dict) else {}


def turn_start(messages: list[Any]) -> int:
    """Where the turn in progress begins: the user's latest message, or -1."""
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        if _role(message) == "user" and not any(_metadata(message).get(k) for k in _NOT_A_REQUEST):
            return index
    return -1


def asked(messages: list[Any], begins: int) -> frozenset[str]:
    """The words of the request the turn in progress answers: the message at ``begins``."""
    content = getattr(messages[begins], "content", None) if begins >= 0 else None
    return nearlines.words(content) if isinstance(content, str) else frozenset()


def near(content: str, said: Set[str]) -> str:
    """The end of a note that stands for ``content``: its lines nearest to the request.

    A model sent a note where a result was answers for the result all the
    same. With the lines the request was about in the note, what it says of
    them is what the result shows.
    """
    picked = nearlines.pick(content, said, NEAR_CHARS, least=NEAR_LEAST) if said else []
    if not picked:
        return ""
    return (
        " Of its lines, the nearest to the request:\n"
        + "\n".join(picked)
        + "\nThese are some of its lines, not the result: read it back for what they do not show."
    )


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


def cleared_note(seen: Seen, *, read: bool, said: Set[str] = frozenset()) -> str:
    """What the model is sent in place of a result that compaction cleared.

    With ``said``, the words of the request, it ends with the lines of the
    result nearest to them.
    """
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
        f'fetch_tool_result(key="{key_for(seen.call_id)}").{advice}'
        f"{near(seen.content, said)}]"
    )


def fetched(item: Seen) -> str:
    """The key ``item`` read a kept result back by; empty for any other call."""
    if item.tool != FETCH or not isinstance(item.arguments, dict):
        return ""
    key = item.arguments.get("key") or item.arguments.get("handle")
    return key if isinstance(key, str) else ""


def page_of(label: str) -> str:
    """What a page read back begins with on its way to the model: the call it is a page of.

    The page names the key it was read by, which is the id of a call. A model
    with several such pages before it gives one file the lines of another.
    """
    return f"[A page of the result of {label}:]"


def way_back(item: Seen, kept: bool, known: Mapping[str, str]) -> tuple[str, str]:
    """A cleared result in a few words, and the call that reads it back.

    A page that was read back is named for the result it is a page of, and is
    read from that result again: the model knows the file, not the page.
    ``known`` has the results of the conversation by the key each is kept under.
    """
    key = fetched(item)
    if key in known:
        offset = item.arguments.get("offset")
        start = offset if isinstance(offset, int) and offset > 0 else 0
        return (
            f"{known[key]}, from character {start:,}",
            f'{FETCH}(key="{key}", offset={start})',
        )
    if kept:
        return item.label, f'{FETCH}(key="{key_for(item.call_id)}")'
    return item.label, IN_ITS_PLACE


def gone_note(gone: Sequence[tuple[str, str]]) -> str:
    """What the model is sent, after the newest result, when a compaction cleared results of
    the turn in progress: each with the call that reads it back."""
    count = (
        "1 result of this turn is" if len(gone) == 1 else f"{len(gone)} results of this turn are"
    )
    more = len(gone) - NAMED
    lines = [f"- {label}: {call}" for label, call in gone[:NAMED]]
    if more > 0:
        lines.append(f"- and {more} more, each named by the note in its place")
    return (
        f"[Before you answer: the conversation was just compacted to make room, and {count} "
        "no longer in it. Each is read back with the call beside it:\n"
        + "\n".join(lines)
        + "\nThe note in the place of each has its lines nearest to the request, where it has "
        "such lines: what those lines show, you have seen. For anything else read the result "
        "back. A long result comes a page at a time: go on from the next_offset a page names "
        "until it says end. Read back one at a time, and write down what you need from each "
        "as you go: there is not room for all of them at once. Do not answer for a result you "
        "cannot see, and do not give it the content of another.]"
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
        #: The cleared results the model has been told of, and what it was told:
        #: the call id of the result each note follows, to the note.
        self._told: set[str] = set()
        self._after: dict[str, str] = {}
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
            found.append(
                (index, message, Seen(call_id, name, _about(arguments), content, arguments))
            )
        return found

    async def on_before_compaction(self, event: Any) -> None:
        """The conversation is about to be compacted: note every result as it is now."""
        self._before = {
            item.call_id: item
            for _, message, item in self._results(list(event.messages))
            if item.call_id not in self._notes and not _lossy_stub(message, item.content)
        }
        self._read = frozenset(self._seen)

    def _keep_cleared(self, call_id: str, said: Set[str]) -> str | None:
        """Keep whole a result compaction cleared; the note that goes in its place, if it was
        noted before the compaction. ``said`` has the words of the request the result was
        asked for, when the turn that asked is still at work."""
        item = self._before.pop(call_id, None)
        if item is None:
            return None
        self._save(key_for(call_id), item.content)
        self._notes[call_id] = cleared_note(item, read=call_id in self._read, said=said)
        return self._notes[call_id]

    async def on_before_model_call(self, event: Any) -> None:
        """Note what the model is about to be sent; put a note in place of what was dropped,
        and of what a compaction cleared; say after the newest result which results of the
        turn in progress a compaction took, and of a page read back what it is a page of."""
        messages = list(event.messages)
        results = self._results(messages)
        begins = turn_start(messages)
        said = asked(messages, begins)
        seen: dict[str, Seen] = {}
        gone: list[tuple[str, str]] = []
        known = {key_for(item.call_id): item.label for _, _, item in results if item.tool != FETCH}
        changed = kept = False
        for index, message, item in results:
            standing = self._notes.get(item.call_id)
            # What a compaction cleared, and not a result that was a note already:
            # one held back or dropped had nothing left to lose.
            cleared = standing is None and bool(_metadata(message).get(CLEARED_OUTPUT_KEY))
            if standing is None and _lossy_stub(message, item.content):
                standing = self._keep_cleared(item.call_id, said if index > begins else frozenset())
                kept = kept or standing is not None
            if cleared and index > begins and item.call_id not in self._told:
                self._told.add(item.call_id)
                gone.append(way_back(item, standing is not None, known))
            if standing is not None:
                if item.content != standing:
                    messages[index] = message.model_copy(update={"content": standing})
                    changed = True
                continue
            seen[item.call_id] = item
            source = known.get(fetched(item))
            if source and not cleared:
                # The same line every time: nothing the model was sent changes later.
                messages[index] = message.model_copy(
                    update={"content": f"{page_of(source)}\n{item.content}"}
                )
                changed = True
        if gone:
            # It stays where it was said: a note that moved with every step would
            # change an earlier message each time, and the provider's cache with it.
            self._after[results[-1][2].call_id] = gone_note(gone)
        for index, _, item in results:
            after = self._after.get(item.call_id)
            if after is not None:
                sent = messages[index]
                messages[index] = sent.model_copy(update={"content": f"{sent.content}\n\n{after}"})
                changed = True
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
