# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""External tool-result storage with reference-key substitution.

The agent's default behaviour for oversized tool output is head
truncation (``agent.py:643-659``). That's lossy — once the agent
decides the truncated head isn't what it needed, there's no way
back to the full result.

:class:`ToolResultStore` flips the trade: persist the full content
to a user-supplied backend (a :class:`~locus.memory.BaseCheckpointer`,
an S3 bucket, a local file, …) and substitute an inline reference
that preserves a prefix plus a recoverable key. The agent never
blows its context budget and the user keeps a way to fetch the real
payload later.

Example — wiring a store to the existing checkpointer::

    from locus.tools.result_storage import ToolResultStore


    def _save(key: str, content: str) -> None:
        agent.checkpointer.save_blob(key, content)


    def _load(key: str) -> str | None:
        return agent.checkpointer.load_blob(key)


    store = ToolResultStore(
        save=_save,
        load=_load,
        threshold_chars=32_000,
    )
    maybe_stored = store.maybe_offload(
        result=tool_result,
        run_id="run-42",
        iteration=7,
    )
    # `maybe_stored` is either the original `tool_result` (under threshold)
    # or a new ToolResult whose content is a summary + reference key.

The module is storage-agnostic — it does not depend on the Locus
checkpointer subsystem. Users who prefer a different backend wire
``save`` / ``load`` callables of their choice.

A key is text the model reads and later writes back, and the backend is
often shared with other data. So the store only ever asks its backend for a
key of the layout it writes itself (:func:`parse_result_key`), and
:meth:`ToolResultStore.load` can be told which run is asking.
"""

from __future__ import annotations

import re
import secrets
from collections.abc import Callable
from typing import TYPE_CHECKING, NamedTuple


if TYPE_CHECKING:
    from locus.core.messages import ToolResult


__all__ = [
    "RESULT_KEY_PREFIX",
    "ResultKey",
    "ToolResultStore",
    "extract_reference_key",
    "parse_result_key",
]


#: Marker used in substituted tool-result content. Consumers can
#: detect stored payloads by scanning for this prefix and then use
#: :func:`extract_reference_key` to recover the storage key.
REFERENCE_MARKER = "[TOOL RESULT STORED externally]"


#: Opens every key the store writes:
#: ``locus:result:{run}:{iteration}:{tool}[:{call}[:{random}]]``.
RESULT_KEY_PREFIX = "locus:result:"

# What a key segment keeps of a run id, a tool name or a tool-call id.
_NOT_KEPT_IN_A_SEGMENT = re.compile(r"[^A-Za-z0-9._-]")

# The iteration segment. The length bound keeps ``int()`` away from text
# built to be slow to convert.
_ITERATION = re.compile(r"-?[0-9]{1,18}")

# Never allowed inside a segment of a key that is read back.
_PATH_SEPARATORS = frozenset("/\\")

# Written in place of a run id, tool name or tool-call id that has nothing a
# segment keeps, so no segment is ever blank or a path step.
_RUN_STAND_IN = "run"
_TOOL_STAND_IN = "tool"
_CALL_STAND_IN = "call"

SaveFn = Callable[[str, str], None]
LoadFn = Callable[[str], str | None]


def _segment(value: str, stand_in: str) -> str:
    """``value`` as one key segment: ``[A-Za-z0-9._-]`` only, never blank or dots alone."""
    kept = _NOT_KEPT_IN_A_SEGMENT.sub("_", value)
    return kept if kept.strip(".") else stand_in


def _segment_of_earlier_releases(value: str) -> str:
    """``value`` as earlier releases wrote it into a key: ``:`` and ``/`` replaced."""
    return value.replace(":", "_").replace("/", "_")


def _is_plain_segment(segment: str) -> bool:
    """Whether ``segment`` is ordinary text: not blank, not a path step, no separator."""
    if not segment.strip("."):
        return False
    return not any(ch in _PATH_SEPARATORS or ch.isspace() or not ch.isprintable() for ch in segment)


class ResultKey(NamedTuple):
    """The parts of a result key, as :func:`parse_result_key` reads them.

    ``call`` is ``None`` for a key without a tool-call segment, and ``nonce``
    is ``None`` for a key without the random segment :meth:`ToolResultStore.put`
    adds.
    """

    run: str
    iteration: int
    tool: str
    call: str | None
    nonce: str | None

    def is_of_run(self, run_id: str) -> bool:
        """Whether this is a key the store writes for the run ``run_id``.

        The run segment is compared with the id as the store writes it, and
        as earlier releases wrote it, so their keys keep their run. An empty
        ``run_id`` names no run and matches nothing.
        """
        if not run_id:
            return False
        return self.run in (_segment(run_id, _RUN_STAND_IN), _segment_of_earlier_releases(run_id))

    def is_of_call(self, tool_call_id: str | None) -> bool:
        """Whether this key names the tool call ``tool_call_id``.

        A key without a call segment, and a missing or empty id, match nothing.
        """
        if not tool_call_id or self.call is None:
            return False
        return self.call in (
            _segment(tool_call_id, _CALL_STAND_IN),
            _segment_of_earlier_releases(tool_call_id),
        )


def parse_result_key(key: str) -> ResultKey | None:
    r"""Read ``key`` as a result key, or return ``None`` when it is not one.

    A result key is :data:`RESULT_KEY_PREFIX` followed by three to five
    segments joined by ``:`` — run, iteration, tool, then optionally the
    tool call and a random segment. The iteration is an integer. No other
    segment is blank or made of dots alone (``.``, ``..``), and none holds
    ``/``, ``\``, whitespace or a control character.

    Keys written by earlier releases have the same layout with three or four
    segments, and are accepted. Everything else is refused: a file name, a
    key of another namespace in the same backend, a key with a path-like
    segment. :meth:`ToolResultStore.load` looks up nothing this function
    refuses.
    """
    if not isinstance(key, str) or not key.startswith(RESULT_KEY_PREFIX):
        return None
    segments = key[len(RESULT_KEY_PREFIX) :].split(":")
    if not 3 <= len(segments) <= 5:
        return None
    run, iteration, tool, *rest = segments
    if not _ITERATION.fullmatch(iteration):
        return None
    if not all(_is_plain_segment(segment) for segment in (run, tool, *rest)):
        return None
    return ResultKey(
        run=run,
        iteration=int(iteration),
        tool=tool,
        call=rest[0] if rest else None,
        nonce=rest[1] if len(rest) > 1 else None,
    )


class ToolResultStore:
    """Offload oversized tool results to an external store.

    Args:
        save: Callable that persists a ``(key, content)`` pair.
        load: Callable that looks up content by key; returns
            ``None`` if the key is unknown.
        threshold_chars: Only offload when the tool result's content
            exceeds this many characters. Default 32000, matching
            ``AgentConfig.max_tool_result_length``'s default.
        preview_chars: Number of leading characters to preserve
            inline so the agent still sees the shape of the output.
            Must be ``<= threshold_chars``.
    """

    def __init__(
        self,
        *,
        save: SaveFn,
        load: LoadFn,
        threshold_chars: int = 32_000,
        preview_chars: int = 8_000,
    ) -> None:
        if threshold_chars < 1:
            raise ValueError("threshold_chars must be positive")
        if preview_chars < 0:
            raise ValueError("preview_chars must be non-negative")
        if preview_chars > threshold_chars:
            raise ValueError("preview_chars must not exceed threshold_chars")
        self._save = save
        self._load = load
        self.threshold_chars = threshold_chars
        self.preview_chars = preview_chars

    # ------------------------------------------------------------------

    def maybe_offload(
        self,
        result: ToolResult,
        *,
        run_id: str,
        iteration: int,
    ) -> ToolResult:
        """Return the original result or a reference-bearing replacement.

        When ``len(result.content) <= threshold_chars`` the input is
        returned unchanged. Otherwise the full content is persisted
        via ``save``, and a new :class:`ToolResult` is returned with
        content replaced by ``{marker} — {len} chars, key={key}`` and
        a preview of the first ``preview_chars``.
        """
        content = result.content or ""
        if len(content) <= self.threshold_chars:
            return result

        key = self._build_key(run_id=run_id, iteration=iteration, tool=result.name)
        self._save(key, content)

        preview = content[: self.preview_chars]
        replacement = (
            f"{REFERENCE_MARKER} — {len(content)} chars, key={key}\n"
            f"First {self.preview_chars} chars follow:\n{preview}"
        )
        return result.model_copy(update={"content": replacement})

    def load(self, key: str, *, run_id: str | None = None) -> str | None:
        """Recover the full content for a previously-offloaded result.

        ``key`` is looked up only when it is a result key
        (:func:`parse_result_key`). For any other text the answer is ``None``
        and the ``load`` callable is not called, so a key that came from a
        model cannot name other data in a shared backend.

        Pass ``run_id`` when the key came from a model and a run is asking:
        a key that names another run is answered ``None`` the same way,
        again without calling ``load``. Without ``run_id`` any result key is
        looked up, which is what a developer reading the store wants.
        """
        parsed = parse_result_key(key)
        if parsed is None:
            return None
        if run_id is not None and not parsed.is_of_run(run_id):
            return None
        return self._load(key)

    def put(
        self,
        content: str,
        *,
        run_id: str,
        iteration: int,
        tool: str,
        tool_call_id: str | None = None,
    ) -> str:
        """Persist ``content`` whatever its size and return its key.

        For callers that decide for themselves what to store
        (:class:`~locus.memory.offload.ToolResultOffload`, the harness shell
        tool) rather than through ``threshold_chars``. The key names the call
        when ``tool_call_id`` is given, and always ends with a random
        segment: some providers issue the same tool-call id in every run, so
        the call alone neither keeps two results apart nor keeps a key from
        being guessed.
        """
        named = self._build_key(
            run_id=run_id,
            iteration=iteration,
            tool=tool,
            tool_call_id=tool_call_id or _CALL_STAND_IN,
        )
        key = f"{named}:{secrets.token_hex(8)}"
        self._save(key, content)
        return key

    # ------------------------------------------------------------------

    @staticmethod
    def _build_key(
        *, run_id: str, iteration: int, tool: str, tool_call_id: str | None = None
    ) -> str:
        # Keys are human-readable for grep-ability, but the caller
        # shouldn't rely on the exact format — treat as opaque. Each id is
        # reduced to one plain segment, so a key never carries a separator,
        # whitespace or path-like text, whatever the ids contain.
        run = _segment(run_id, _RUN_STAND_IN)
        name = _segment(tool, _TOOL_STAND_IN)
        key = f"{RESULT_KEY_PREFIX}{run}:{int(iteration)}:{name}"
        if tool_call_id:
            key = f"{key}:{_segment(tool_call_id, _CALL_STAND_IN)}"
        return key


def extract_reference_key(content: str) -> str | None:
    """Return the storage key embedded in ``content`` or ``None``.

    Scans for the ``key=<value>`` fragment that
    :meth:`ToolResultStore.maybe_offload` inserts. Safe to call on
    any string — non-matching content returns ``None``.
    """
    if not content or REFERENCE_MARKER not in content:
        return None
    marker_idx = content.find("key=")
    if marker_idx < 0:
        return None
    tail = content[marker_idx + len("key=") :]
    # Key runs until whitespace or newline.
    end = len(tail)
    for i, ch in enumerate(tail):
        if ch in (" ", "\n", "\t"):
            end = i
            break
    return tail[:end].strip() or None
