# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Offload large tool results to storage and keep a handle in the conversation.

A coding or research run reads files, runs test suites and fetches pages, and
each of those outputs lands in the conversation whole. Most of it is read
once. :class:`ToolResultOffload` moves any tool result over a size threshold
into a :class:`~locus.tools.result_storage.ToolResultStore` the moment it is
produced; the message the model sees keeps a *handle* and a short preview,
and the ``fetch_tool_result`` tool (:meth:`ToolResultOffload.as_tool`) reads
the stored text back a page at a time when the model needs it again.

The handle is written into the message text, so it survives everything a
message survives: a checkpoint round trip, a copy of the thread, and every
compaction tier (a cleared stub names the handle rather than dropping it).
:func:`offload_handle` reads it back from a message or its content.

Example::

    from locus.agent import Agent
    from locus.memory import ToolResultOffload

    agent = Agent(
        model="oci:openai.gpt-4.1",
        tools=[read_file, run_tests],
        tool_result_offload=ToolResultOffload(threshold_chars=16_000),
    )

With no ``store`` the results live in process memory for the life of the
offload object; pass a :class:`~locus.tools.result_storage.ToolResultStore`
over a checkpointer, a bucket or a database for anything that must outlive
the process.

The handle the model passes to ``fetch_tool_result`` is text the model wrote,
and the store may hold the results of many runs. The tool therefore reads a
handle only for the run that stored it, or for a later turn of a conversation
that still holds the result's placeholder (:meth:`ToolResultOffload.serves`).
Any other handle is answered exactly like one that names nothing.
"""

from __future__ import annotations

import re
import threading
from collections import OrderedDict
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from locus.core.messages import Role
from locus.tools.context import ToolContext
from locus.tools.result_storage import ToolResultStore, parse_result_key


if TYPE_CHECKING:
    from locus.core.messages import Message, ToolResult
    from locus.tools.decorator import Tool


__all__ = [
    "FETCH_TOOL_NAME",
    "MAX_ISSUED_HANDLES",
    "OFFLOAD_MARKER",
    "ToolResultOffload",
    "conversation_holds_handle",
    "offload_handle",
    "page_of",
]

#: Opens the content of every offloaded tool result.
OFFLOAD_MARKER = "[tool result offloaded:"

#: Most characters one ``fetch_tool_result`` call returns, header included.
DEFAULT_PAGE_CHARS = 16_000

#: The tool that reads offloaded results back. Its own output is never
#: offloaded, whatever its size: a page the model asked for must arrive.
FETCH_TOOL_NAME = "fetch_tool_result"

#: How many issued handles one offload object remembers. Past this the
#: oldest are forgotten; a run still reads its own by the run they name.
MAX_ISSUED_HANDLES = 50_000

_PAGE_HEADER = f"[{FETCH_TOOL_NAME} "

_HANDLE = re.compile(r"handle=(\S+?)[\]\s,;]")

# How a tool result names the handle (or key) its full text is stored under,
# and what ends the name. The offload placeholder, a cleared stub and the
# stored-output notes all have this form.
_NAMED_AS = ("handle=", "key=")
_ENDS_A_HANDLE = frozenset("],;")


class ToolResultOffload:
    """Move tool results over ``threshold_chars`` to storage, by handle.

    Args:
        store: Where the full text goes. ``None`` keeps it in process memory
            for the life of this object.
        threshold_chars: A result longer than this is offloaded.
        preview_chars: How much of the start of the result stays inline,
            so the model sees the shape of the output and can decide
            whether to fetch the rest. Capped at ``threshold_chars``.
        page_chars: Most characters one ``fetch_tool_result`` call returns.
    """

    def __init__(
        self,
        store: ToolResultStore | None = None,
        *,
        threshold_chars: int = 16_000,
        preview_chars: int = 2_000,
        page_chars: int = DEFAULT_PAGE_CHARS,
    ) -> None:
        if threshold_chars < 1:
            raise ValueError("threshold_chars must be positive")
        if preview_chars < 0:
            raise ValueError("preview_chars must be non-negative")
        if page_chars < 100:
            raise ValueError("page_chars must be at least 100")
        if store is None:
            memory: dict[str, str] = {}
            # Only ``put`` and ``load`` are used, so the store's own cap and
            # preview do not matter; a tiny threshold must not trip them.
            store = ToolResultStore(
                save=memory.__setitem__,
                load=memory.get,
                threshold_chars=threshold_chars,
                preview_chars=0,
            )
        self.store = store
        self.threshold_chars = threshold_chars
        # A preview longer than the threshold would be the whole result.
        self.preview_chars = min(preview_chars, threshold_chars)
        self.page_chars = page_chars
        # Handle -> the run it was issued for, oldest first. Offloads of
        # several runs may share this object across threads.
        self._issued: OrderedDict[str, str] = OrderedDict()
        self._issued_lock = threading.Lock()

    # ------------------------------------------------------------------
    # Offloading
    # ------------------------------------------------------------------

    def should_offload(self, content: str | None) -> bool:
        """Whether a result with ``content`` goes to storage."""
        return bool(content) and len(content or "") > self.threshold_chars

    def offload(self, result: ToolResult, *, run_id: str, iteration: int) -> ToolResult:
        """``result`` with its content stored and replaced by a handle and a preview.

        A result under the threshold, one already offloaded, and a page
        ``fetch_tool_result`` itself returned are returned unchanged.
        """
        content = result.content or ""
        if (
            not self.should_offload(content)
            or content.startswith((OFFLOAD_MARKER, _PAGE_HEADER))
            or result.name == FETCH_TOOL_NAME
        ):
            return result
        handle = self.store.put(
            content,
            run_id=run_id,
            iteration=iteration,
            tool=result.name,
            tool_call_id=result.tool_call_id,
        )
        self._remember(handle, run_id)
        return result.model_copy(update={"content": self.render(handle, content)})

    def render(self, handle: str, content: str) -> str:
        """The message text standing in for ``content``: handle, how to fetch, preview."""
        preview = content[: self.preview_chars]
        lines = [
            f"{OFFLOAD_MARKER} {len(content):,} characters; handle={handle}] "
            f'The full output is stored. Call fetch_tool_result(handle="{handle}", '
            f"offset=0) to read it in pages of up to {self.page_chars:,} characters, "
            "continuing from the next_offset each page reports.",
        ]
        if preview:
            lines.append(f"The first {len(preview):,} characters follow:\n{preview}")
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Fetching back
    # ------------------------------------------------------------------

    def serves(self, handle: str, ctx: ToolContext | None = None) -> bool:
        """Whether ``fetch_tool_result`` reads ``handle`` for the call ``ctx`` describes.

        A handle that is not a result key is never read. Otherwise:

        * In a run (``ctx`` given), the handle is read when it was issued for
          that run, or when the run's conversation still holds it
          (:func:`conversation_holds_handle`). A new turn on a thread is a new
          run, and the second rule is what keeps an earlier turn's results
          readable.
        * Outside a run (``ctx`` is ``None``, a direct call of the tool), the
          handle is read only when this object issued it in this process.

        A ``ctx`` that is not a :class:`~locus.tools.context.ToolContext` is
        not the executor's, and nothing is read for it.

        :meth:`load` and :meth:`fetch` do not apply this rule. They are for
        the developer's own code, which decides for itself what to read.
        """
        key = parse_result_key(handle)
        if key is None:
            return False
        if ctx is not None and not isinstance(ctx, ToolContext):
            return False
        with self._issued_lock:
            issued_for = self._issued.get(handle)
        if ctx is None:
            return issued_for is not None
        if issued_for is not None:
            # This object stored it, so its run is known exactly.
            same_run = bool(ctx.run_id) and issued_for == ctx.run_id
        else:
            # Another process stored it over the same store: go by the run
            # the handle names.
            same_run = key.is_of_run(ctx.run_id)
        return same_run or conversation_holds_handle(_messages_of(ctx), handle)

    def load(self, handle: str) -> str | None:
        """The whole stored text under ``handle``, or ``None`` when unknown.

        A ``handle`` that is not a result key is unknown: the store is not
        asked for it.
        """
        return self.store.load(handle)

    def fetch(self, handle: str, *, offset: int = 0, limit: int | None = None) -> str:
        """One page of the stored text, with a header saying where the next starts.

        Raises:
            KeyError: ``handle`` names nothing in the store.
        """
        content = self.load(handle)
        if content is None:
            raise KeyError(handle)
        return page_of(content, handle, offset=offset, limit=limit or self.page_chars)

    def as_tool(self) -> Tool:
        """``fetch_tool_result``: read an offloaded result back, a page at a time."""
        from locus.tools.decorator import tool as tool_decorator  # noqa: PLC0415

        page_chars = self.page_chars
        offload = self

        @tool_decorator(
            name=FETCH_TOOL_NAME,
            description=(
                "Read back the full text of an earlier tool result that was offloaded to "
                "save context. Pass the handle from its placeholder and a character "
                f"offset (0 to start, then the returned next_offset). Returns up to "
                f"{page_chars:,} characters per call."
            ),
            idempotent=True,
        )
        def fetch_tool_result(
            handle: str,
            offset: int = 0,
            limit: int | None = None,
            ctx: ToolContext | None = None,
        ) -> str:
            """Read a page of an offloaded tool result.

            Args:
                handle: The handle from the result's placeholder.
                offset: Character offset to start at; use the previous page's next_offset.
                limit: Characters to return, at most the page size.
            """
            # ``ctx`` is the executor's, never the model's. A handle this call
            # may not read gets the answer an unknown one gets, and the store
            # is not asked for it, so the answer says nothing about what the
            # store holds.
            if offload.serves(handle, ctx):
                try:
                    return offload.fetch(handle, offset=offset, limit=limit)
                except KeyError:
                    pass
            return (
                f"No stored result under handle {handle!r}. It may belong to another "
                "run or have expired; call the original tool again if you need it."
            )

        return fetch_tool_result

    def _remember(self, handle: str, run_id: str) -> None:
        """Record that this object issued ``handle`` for the run ``run_id``."""
        with self._issued_lock:
            self._issued[handle] = run_id
            self._issued.move_to_end(handle)
            while len(self._issued) > MAX_ISSUED_HANDLES:
                self._issued.popitem(last=False)

    def __repr__(self) -> str:
        return (
            f"ToolResultOffload(threshold_chars={self.threshold_chars}, "
            f"preview_chars={self.preview_chars}, page_chars={self.page_chars})"
        )


def offload_handle(message_or_content: Message | str | None) -> str | None:
    """The storage handle an offloaded tool result names, or ``None``.

    Reads a :class:`~locus.core.messages.Message`, a
    :class:`~locus.core.messages.ToolResult` or a plain string: anything whose
    text starts with :data:`OFFLOAD_MARKER`.
    """
    content: Any = message_or_content
    if content is not None and not isinstance(content, str):
        content = getattr(content, "content", None)
    if not isinstance(content, str) or not content.startswith(OFFLOAD_MARKER):
        return None
    match = _HANDLE.search(content)
    return match.group(1) if match else None


def conversation_holds_handle(messages: Iterable[Any], handle: str) -> bool:
    """Whether a tool result in ``messages`` still names ``handle`` as its own.

    True when a tool-role message answers the tool call the handle names
    (its ``tool_call_id`` is the handle's call segment) and its text names
    exactly this handle: ``handle=<handle>`` or ``key=<handle>``, followed by
    whitespace or one of ``] , ;``. The offload placeholder and the stub
    compaction leaves in its place both have that form.

    The call id is what makes this safe to rely on. The text of a tool result
    is whatever the tool returned, so a result that merely prints a
    placeholder could name any handle; the id of the call it answers is set
    by the run, not by the tool. A handle without a call segment, and a
    message without a call id, never match.
    """
    key = parse_result_key(handle)
    if key is None or key.call is None:
        return False
    for message in messages:
        if getattr(message, "role", None) != Role.TOOL:
            continue
        if not key.is_of_call(getattr(message, "tool_call_id", None)):
            continue
        content = getattr(message, "content", None)
        if isinstance(content, str) and _names_handle(content, handle):
            return True
    return False


def _names_handle(text: str, handle: str) -> bool:
    """Whether ``text`` names exactly ``handle``, not a longer one that starts with it."""
    for named_as in _NAMED_AS:
        needle = f"{named_as}{handle}"
        start = text.find(needle)
        while start >= 0:
            after = text[start + len(needle) : start + len(needle) + 1]
            if after and (after in _ENDS_A_HANDLE or after.isspace()):
                return True
            start = text.find(needle, start + 1)
    return False


def _messages_of(ctx: ToolContext) -> Iterable[Any]:
    """The conversation of the run ``ctx`` belongs to; empty when it carries none."""
    messages = getattr(ctx.state, "messages", None)
    return messages if messages is not None else ()


def page_of(content: str, handle: str, *, offset: int = 0, limit: int) -> str:
    """``content[offset:offset + limit]`` under a header that says what is left.

    The header carries the handle, the offsets and the total, so the model
    can page without counting characters itself; ``next_offset=end`` means
    the page reached the end.
    """
    total = len(content)
    start = max(0, min(offset, total))
    limit = max(1, limit)
    end = min(total, start + limit)
    where = "end" if end >= total else str(end)
    header = (
        f"[fetch_tool_result handle={handle} offset={start} next_offset={where} "
        f"of {total:,} characters]"
    )
    return f"{header}\n{content[start:end]}"
