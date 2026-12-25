# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The hold a paused thread carries in its checkpoint.

When a gated tool holds a call in interrupt mode, the run pauses and the
checkpointer saves the conversation. Before this module, that checkpoint said
only that a tool call had no result yet; which approval it waited on, in which
store, was known to the process that paused and to nobody else. Now the runtime
writes the hold into the state it checkpoints, under
``state.metadata["_locus_pending_holds"]``, keyed by the held tool call's id:

.. code-block:: json

    {"appr-…": {"approval_id": "appr-…", "tool": "issue_refund", "action": "issue_refund",
                "asset": "o1", "principal": "svc-billing", "reason": "…",
                "arguments": {"order_id": "o1"}, "store": "file://approvals.json", …}}

So a process that finds the thread later -- the one that will call
``agent.resume(thread_id, perform_dangling=True)``, or an operator deciding what
to approve -- reads what the thread waits on from the checkpoint alone::

    for hold in await pending_holds(checkpointer, "t1"):
        print(hold.approval_id, hold.action, hold.asset, hold.state(store))

The hold is removed when the held call is answered: performed after a decision,
or folded with a text response. A checkpoint written before this existed has no
holds; ``resume`` then falls back, as before, to the dangling tool call in the
conversation, so nothing about old threads changes.

**Which results pause a run.** A tool result is text, and text can come from
anywhere: a file, a web page, an MCP server, another agent. The runtime
therefore never pauses because a result merely *reads* like a pause. It pauses
when the tool that produced the result is entitled to ask for one
(:func:`pause_of`):

* the tool returned :func:`pause_request`, a typed value only code running in
  this process can build; or
* the tool was declared with :func:`allow_pause`, and returned the interrupt
  marker as its whole result.

Anything else that contains the marker is an ordinary result the model reads::

    @tool
    def confirm_shipment(order_id: str) -> str:
        return pause_request(f"Ship order {order_id} today?", options=["yes", "no"])

The SDK's own pausing tools all return the typed request: the built-in
``ask_user``, a tool wrapped by ``gate_tool`` when it holds a call, the
runner's tools, and a tool imported from an MCP server when the server asks a
question through the protocol. A tool that passes on another tool's or a
server's text is trusted for its own request and for nothing in that text.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, TypeVar, cast


if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from locus.control.approvals import ApprovalRecord, ApprovalStore
    from locus.core.state import AgentState
    from locus.tools.output import ToolOutput


__all__ = [
    "HOLDS_KEY",
    "PAUSE_KEY",
    "HoldMismatchError",
    "PauseRequest",
    "PendingHold",
    "allow_pause",
    "arguments_digest",
    "hold_from_interrupt",
    "holds_of",
    "may_pause",
    "pause_of",
    "pause_request",
    "pending_holds",
    "relayed",
    "verify_hold_record",
    "with_hold",
    "without_hold",
]

#: Where the holds live in ``AgentState.metadata`` (and so in every checkpoint).
HOLDS_KEY = "_locus_pending_holds"

#: Where a tool result carries its typed pause request, in ``structured_content``.
PAUSE_KEY = "__locus_pause__"

#: The key that marks the text form of a pause: the text of a
#: :func:`pause_request`, and what a tool declared with :func:`allow_pause`
#: returns.
_MARKER_KEY = "__interrupt__"
_MARKER_TEXT = f'"{_MARKER_KEY}": true'

#: Set on a tool's function by :func:`allow_pause`.
_PAUSE_FLAG = "__locus_may_pause__"

#: The name the runtime reserves for the tool that asks the person a question.
#: An application may register its own tool under it in place of the built-in.
_ASK_USER = "ask_user"

#: The functions behind a tool imported from an MCP server.
_MCP_TOOL_FUNCTIONS: frozenset[tuple[str, str]] = frozenset(
    {
        ("locus.integrations.fastmcp", "mcp_tool_to_locus.<locals>._invoke"),
        ("locus.integrations.fastmcp", "mcp_tool_to_locus.<locals>.wrapper"),
    }
)

#: The function behind a tool wrapped by ``gate_tool``.
_GATED_FUNCTION = ("locus.control.gate", "gate_tool.<locals>.gated")

#: The SDK's tools that return text they did not write: a server's, or the
#: wrapped tool's. They are matched by the function that implements them. Such
#: a tool pauses the run with the typed request and never with the marker, so
#: the name ``ask_user`` gives it no right to pause. A gated tool has the
#: right its wrapped tool has, passed on when it is wrapped.
_RELAYING_FUNCTIONS: frozenset[tuple[str, str]] = _MCP_TOOL_FUNCTIONS | {
    _GATED_FUNCTION,
    ("locus.runner.build", "_hold_aware.<locals>.body"),
}

#: The SDK's tools whose recorded request still pauses when the tool-effect
#: ledger hands the record back in the tool's place (:func:`pause_of`). Each
#: one passes what it returns from elsewhere through :func:`relayed`, so a
#: value its record carries under :data:`PAUSE_KEY` was a typed request, built
#: by that tool or by the tool it wraps, when the record was written.
_RECORDS_ITS_REQUESTS: frozenset[tuple[str, str]] = _MCP_TOOL_FUNCTIONS | {_GATED_FUNCTION}

_T = TypeVar("_T")


def _now() -> str:
    return datetime.now(UTC).isoformat()


class PauseRequest(dict[str, Any]):
    """A tool's request to pause the run for a person: the typed form.

    Built by :func:`pause_request`. It is a ``dict`` (``question``,
    ``options``, ``fields``, ``metadata``) so it serialises like any other
    structured content, and a class of its own so the runtime can tell a
    request made by code in this process from a look-alike that arrived as
    data: JSON from a server or a file never deserialises to this type.
    """


def pause_request(
    question: str,
    *,
    options: Sequence[str] | None = None,
    fields: Sequence[Mapping[str, Any]] | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> ToolOutput:
    """The value a tool returns to pause the run and put ``question`` to a person.

    The run stops at this call, yields an ``InterruptEvent`` carrying the
    question, and continues when ``agent.resume(...)`` answers it. The value
    is a :class:`~locus.tools.output.ToolOutput`: its text is the interrupt
    marker older consumers read, and it carries a :class:`PauseRequest` the
    runtime recognises by type.

    Args:
        question: What to ask.
        options: Suggested answers, when the answer is one of a few.
        fields: The form fields an answer fills in, for a structured answer.
        metadata: Extra context for whatever presents the question. A gate
            puts the approval it waits on here (``approval_id`` and the rest).
    """
    from locus.tools.output import ToolOutput  # noqa: PLC0415

    asked = {
        "question": question,
        "options": list(options) if options is not None else None,
        "fields": [dict(item) for item in fields] if fields is not None else None,
        "metadata": dict(metadata) if metadata is not None else {},
    }
    text = json.dumps({_MARKER_KEY: True, **asked}, default=str)
    # The request holds what its text says. A value JSON cannot carry is text
    # in both, so the event, the hold and the checkpoint built from the
    # request hold the plain data they held when the text was all there was.
    request = PauseRequest(
        {key: value for key, value in json.loads(text).items() if key != _MARKER_KEY}
    )
    return ToolOutput(text, structured_content={PAUSE_KEY: request})


def allow_pause(tool: _T) -> _T:
    """Declare that ``tool`` may pause the run by returning the interrupt marker.

    For a tool that builds the marker itself and returns nothing it read from
    elsewhere. A tool that also passes on outside text (a wrapper around
    another tool, a client of a remote service) should return
    :func:`pause_request` instead, so the text it relays can never pause the
    run. Returns ``tool``, so it also works as a decorator above ``@tool``.

    Raises:
        TypeError: The tool's function cannot carry the declaration.
    """
    target = getattr(tool, "fn", tool)
    try:
        setattr(target, _PAUSE_FLAG, True)
    except AttributeError:
        # A bound method keeps its attributes on the function it wraps.
        inner = getattr(target, "__func__", None)
        if inner is None:
            raise TypeError(f"{target!r} cannot be declared as a tool that may pause") from None
        setattr(inner, _PAUSE_FLAG, True)
    return tool


def _origin(fn: Any) -> tuple[str, str]:
    return (str(getattr(fn, "__module__", "")), str(getattr(fn, "__qualname__", "")))


def may_pause(tool: Any) -> bool:
    """Whether ``tool`` may pause the run by returning the interrupt marker as text.

    True for a tool declared with :func:`allow_pause`, and for a tool the
    application registered under the name ``ask_user``, which replaces the
    built-in one. False for every other tool, and for ``None`` (a call to a
    tool the registry does not know).

    The name is not enough for a tool that passes on text it did not write: a
    tool imported from an MCP server, a tool wrapped by ``gate_tool``, a tool
    of the runner. Those ask for a pause with :func:`pause_request`. A gated
    tool has this right only when the tool it wraps has it.
    """
    fn = getattr(tool, "fn", None)
    if fn is None:
        return False
    if getattr(fn, _PAUSE_FLAG, False) is True:
        return True
    return getattr(tool, "name", None) == _ASK_USER and _origin(fn) not in _RELAYING_FUNCTIONS


def relayed(output: _T) -> _T:
    """``output`` as a tool passes it on from elsewhere: without an untyped pause request.

    A tool that returns another tool's result, or a server's, passes the
    value through this first. A typed request under :data:`PAUSE_KEY` was
    made by code in this process and is kept, so a wrapped tool can still ask
    for a pause. Anything else under that key arrived as data, and is
    dropped: the key is the runtime's, and what a record carries under it
    must be a request this process made. Every other value is returned as it
    is.
    """
    from locus.tools.output import ToolOutput  # noqa: PLC0415

    if not isinstance(output, ToolOutput):
        return output
    structured = output.structured_content
    if not isinstance(structured, dict) or PAUSE_KEY not in structured:
        return output
    if isinstance(structured[PAUSE_KEY], PauseRequest):
        return output
    kept = {key: value for key, value in structured.items() if key != PAUSE_KEY}
    return cast(
        "_T",
        ToolOutput(
            output.text,
            structured_content=kept or None,
            content_blocks=output.content_blocks,
            is_error=output.is_error,
        ),
    )


def _text_marker(content: Any) -> dict[str, Any] | None:
    """The interrupt marker ``content`` is, as a whole, or ``None``."""
    if not isinstance(content, str) or _MARKER_TEXT not in content:
        return None
    try:
        data = json.loads(content)
    except ValueError:
        return None
    if isinstance(data, dict) and data.get(_MARKER_KEY):
        return data
    return None


def _recorded_request(result: Any, tool: Any) -> dict[str, Any] | None:
    """The request a replayed record of ``tool`` carries, or ``None``.

    The tool-effect ledger stores a result as JSON and hands it back in the
    tool's place when a run continues a turn. A typed request is plain data
    by then, the same as data that only copies its shape. It is honoured for
    the SDK's tools that keep such data out of what they return
    (:data:`_RECORDS_ITS_REQUESTS`), and for no other tool.
    """
    if getattr(result, "replayed", False) is not True:
        return None
    structured = getattr(result, "structured_content", None)
    request = structured.get(PAUSE_KEY) if isinstance(structured, dict) else None
    if not isinstance(request, dict):
        return None
    if _origin(getattr(tool, "fn", None)) not in _RECORDS_ITS_REQUESTS:
        return None
    metadata = request.get("metadata")
    return {
        "question": str(request.get("question") or ""),
        "options": request.get("options"),
        "fields": request.get("fields"),
        "metadata": dict(metadata) if isinstance(metadata, dict) else {},
    }


def pause_of(result: Any, tool: Any) -> dict[str, Any] | None:
    """The pause ``result`` asks for, or ``None`` when it is an ordinary result.

    ``result`` is the :class:`~locus.core.messages.ToolResult` of a call, or
    the value the tool returned, and ``tool`` the registered tool that
    produced it (``None`` when unknown). The answer never depends on what the
    result's text says alone:

    * a typed :class:`PauseRequest` (from :func:`pause_request`) pauses;
    * a record of one, replayed by the tool-effect ledger, pauses when
      ``tool`` is one of the SDK's own that can vouch for it
      (:func:`_recorded_request`);
    * the text marker pauses when ``tool`` :func:`may_pause`;
    * anything else is a result for the model to read, whatever it contains.
    """
    structured = getattr(result, "structured_content", None)
    typed = structured.get(PAUSE_KEY) if isinstance(structured, dict) else None
    if isinstance(typed, PauseRequest):
        return dict(typed)
    if tool is None:
        return None
    recorded = _recorded_request(result, tool)
    if recorded is not None:
        return recorded
    content = result if isinstance(result, str) else getattr(result, "content", None)
    marker = _text_marker(content)
    if marker is not None and may_pause(tool):
        return marker
    return None


def arguments_digest(arguments: Mapping[str, Any]) -> str:
    """SHA-256 over the canonical JSON of one call's arguments (key order ignored)."""
    canonical = json.dumps(dict(arguments), sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class HoldMismatchError(ValueError):
    """An approval record is not the one the held call waits on."""


@dataclass(frozen=True)
class PendingHold:
    """One held tool call a thread waits on, as its checkpoint records it."""

    #: The id of the tool call the model made; what the fold answers.
    tool_call_id: str
    #: The record in the approval store.
    approval_id: str
    #: The tool that was called.
    tool: str
    #: The action the policy weighed, and what it acts on.
    action: str
    asset: str
    #: Who the held action is attributed to.
    principal: str
    #: The policy's reason for holding.
    reason: str
    arguments: dict[str, Any] = field(default_factory=dict)
    #: Approvers accepted so far (a quorum in progress).
    approvers: list[str] = field(default_factory=list)
    #: What the approval is bound to: a policy version, a thread.
    context: dict[str, str] = field(default_factory=dict)
    #: The store's spec (:func:`locus.control.approval_store` opens it), when known.
    store: str | None = None
    held_at: str = field(default_factory=_now)
    #: Digest of the arguments the runtime called the tool with
    #: (:func:`arguments_digest`). Written by the runtime, not read from the
    #: tool's result, so it says what the held call is whatever the result
    #: claims. ``None`` on a hold written before the field existed.
    called_with: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """The hold as the checkpoint stores it."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PendingHold:
        """The hold a checkpoint stored. Unknown keys are ignored, so a newer
        runtime's holds still load here."""
        names = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in data.items() if k in names})

    def state(self, store: ApprovalStore) -> str | None:
        """The approval's status in ``store`` now: re-checks the hold against the store."""
        return store.state(self.approval_id)


def hold_from_interrupt(
    tool_call_id: str,
    tool: str,
    payload: dict[str, Any],
    *,
    called_with: Mapping[str, Any] | None = None,
) -> PendingHold | None:
    """The hold a pause describes, or ``None`` for one that is not an approval.

    ``payload`` is what :func:`pause_of` returned. A gated tool's request
    carries the approval in ``metadata`` (``approval_id``, ``action``, ``asset``,
    ``principal``, ``reason``, ``arguments``, ``approvers``, ``context``,
    ``store``); ``ask_user``'s has no ``approval_id`` and is not a hold.
    ``called_with`` is the arguments the runtime passed to the tool; its digest
    is kept on the hold so the approval record can be checked against the call
    (:func:`verify_hold_record`).
    """
    metadata = payload.get("metadata")
    if not isinstance(metadata, dict) or not metadata.get("approval_id"):
        return None
    return PendingHold(
        tool_call_id=tool_call_id,
        approval_id=str(metadata["approval_id"]),
        tool=tool,
        action=str(metadata.get("action") or tool),
        asset=str(metadata.get("asset") or ""),
        principal=str(metadata.get("principal") or ""),
        reason=str(metadata.get("reason") or ""),
        arguments=dict(metadata.get("arguments") or {}),
        approvers=list(metadata.get("approvers") or []),
        context=dict(metadata.get("context") or {}),
        store=metadata.get("store"),
        called_with=arguments_digest(called_with) if called_with is not None else None,
    )


def verify_hold_record(
    hold: PendingHold, record: ApprovalRecord | None, *, pending: bool = True
) -> ApprovalRecord:
    """``record``, once it is shown to be the approval the held call waits on.

    Whoever records a verdict for a paused thread calls this first, with the
    hold from the thread's state and the record the store has under the
    hold's approval id. It passes when the record is still pending and names
    the same tool and the same arguments as the held call, so a verdict can
    only ever land on the call the thread is paused on.

    ``pending=False`` leaves the status out: it asks only whether the record
    is the held call's, for a caller that shows the hold and decides nothing.

    Raises:
        HoldMismatchError: There is no such record, it is no longer pending,
            or it was opened for another tool or other arguments.
    """
    if record is None:
        raise HoldMismatchError(f"approval {hold.approval_id} is not in the approval store")
    if record.approval_id != hold.approval_id:
        raise HoldMismatchError(
            f"approval {record.approval_id} is not the one the held call waits on"
        )
    if pending and record.status != "pending":
        raise HoldMismatchError(f"approval {record.approval_id} is already {record.status}")
    if record.tool != hold.tool:
        raise HoldMismatchError(
            f"approval {record.approval_id} was opened for {record.tool}, "
            f"not for the held call to {hold.tool}"
        )
    expected = hold.called_with or arguments_digest(hold.arguments)
    if arguments_digest(record.arguments) != expected:
        raise HoldMismatchError(
            f"approval {record.approval_id} was opened for other arguments than the held "
            f"call to {hold.tool}"
        )
    return record


def holds_of(state: AgentState) -> list[PendingHold]:
    """The holds ``state`` carries, oldest first; none for a checkpoint written before holds."""
    raw = state.metadata.get(HOLDS_KEY)
    if not isinstance(raw, dict):
        return []
    holds = [PendingHold.from_dict(v) for v in raw.values() if isinstance(v, dict)]
    return sorted(holds, key=lambda h: h.held_at)


def with_hold(state: AgentState, hold: PendingHold) -> AgentState:
    """``state`` carrying ``hold``, replacing any earlier hold on the same call."""
    current = state.metadata.get(HOLDS_KEY)
    holds = dict(current) if isinstance(current, dict) else {}
    holds[hold.tool_call_id] = hold.to_dict()
    return state.with_metadata(HOLDS_KEY, holds)


def without_hold(state: AgentState, tool_call_id: str) -> AgentState:
    """``state`` no longer waiting on ``tool_call_id``; unchanged when it never was."""
    current = state.metadata.get(HOLDS_KEY)
    if not isinstance(current, dict) or tool_call_id not in current:
        return state
    holds = {k: v for k, v in current.items() if k != tool_call_id}
    metadata = {k: v for k, v in state.metadata.items() if k != HOLDS_KEY}
    if holds:
        metadata[HOLDS_KEY] = holds
    return state.model_copy(update={"metadata": metadata})


async def pending_holds(checkpointer: Any, thread_id: str) -> list[PendingHold]:
    """The holds the thread's latest checkpoint carries; empty for no checkpoint."""
    state = await checkpointer.load(thread_id)
    return holds_of(state) if state is not None else []
