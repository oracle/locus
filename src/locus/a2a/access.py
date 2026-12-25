# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Who is calling an :class:`~locus.a2a.A2AServer`, and what a caller may decide.

An A2A server knows its callers by the bearer key they present. Each key
belongs to a *principal*: a name the operator chose for one peer. A server
built with a single ``api_key`` has one principal (:data:`DEFAULT_PRINCIPAL`);
``api_keys`` gives every peer its own. A server with no key has the one
principal :data:`ANONYMOUS_PRINCIPAL`.

The principal decides three things:

- **Which tasks a caller sees.** A task belongs to the principal that created
  it. Reading, listing, cancelling, answering and push-notification calls
  reach only the caller's own tasks; another caller's task id is answered as
  an unknown one.
- **Who may decide an approval hold.** A reply never decides a hold by what
  it says about itself. The server hands an :class:`A2ADecision` to the
  integrator's ``decision_handler``; the decider in it is the authenticated
  principal, and it is never the principal that started the task.
- **What a decision is recorded as.** The handler records it, under an
  identity it derives from that principal.

The binding that received a request puts its principal in scope with
:func:`caller_scope`; the handlers read it with :func:`current_caller`. Code
that calls the server in process, outside any scope, is the application
itself and is not narrowed.
"""

from __future__ import annotations

import hmac
from collections.abc import Awaitable, Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any


#: The principal of every caller of a server that has no key.
ANONYMOUS_PRINCIPAL = "anon"

#: The principal of the holder of a server's single ``api_key``.
DEFAULT_PRINCIPAL = "default"

_CALLER: ContextVar[str | None] = ContextVar("locus_a2a_caller", default=None)


def current_caller() -> str | None:
    """The principal of the request being handled; ``None`` for an in-process call."""
    return _CALLER.get()


@contextmanager
def caller_scope(principal: str | None) -> Iterator[None]:
    """Handle the block as a request from ``principal``."""
    token = _CALLER.set(principal)
    try:
        yield
    finally:
        try:
            _CALLER.reset(token)
        except ValueError:
            # A stream the event loop closed from another context: that
            # context never held the value, so there is nothing to restore.
            pass


def key_table(api_key: str | None, api_keys: Mapping[str, str] | None) -> dict[str, str]:
    """The server's keys, each mapped to its principal.

    ``api_keys`` maps a key to the name of the principal that holds it;
    several keys may name one principal (a key being rotated). The single
    ``api_key`` belongs to :data:`DEFAULT_PRINCIPAL` unless ``api_keys`` names
    another principal for it.

    Raises:
        ValueError: A key or a principal name is empty or not a string.
    """
    table: dict[str, str] = {}
    for key, principal in (api_keys or {}).items():
        if not isinstance(key, str) or not key:
            raise ValueError("api_keys: every key must be a non-empty string")
        if not isinstance(principal, str) or not principal:
            raise ValueError("api_keys: every key must map to a non-empty principal name")
        table[key] = principal
    if api_key:
        table.setdefault(api_key, DEFAULT_PRINCIPAL)
    return table


def principal_for(keys: Mapping[str, str], token: str | None) -> str | None:
    """The principal ``token`` belongs to, or ``None`` when it matches no key.

    With no key configured every caller is :data:`ANONYMOUS_PRINCIPAL`. The
    token is compared with every key in constant time, so the time taken says
    nothing about which key, if any, it was close to.
    """
    if not keys:
        return ANONYMOUS_PRINCIPAL
    if not token:
        return None
    presented = token.encode("utf-8")
    found: str | None = None
    for key, principal in keys.items():
        if hmac.compare_digest(presented, key.encode("utf-8")):
            found = principal
    return found


def bearer_token(authorization: str | None) -> str | None:
    """The token of an ``Authorization: Bearer <token>`` header value, if it is one."""
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    return authorization.split(" ", 1)[1].strip() or None


@dataclass(frozen=True)
class A2ADecision:
    """A reply that asks to approve or deny a held call, as the handler receives it.

    The server builds it from what it knows itself: the caller's principal
    comes from the key the caller presented, and the approval, the tool and
    the arguments come from the hold the runtime recorded for the paused
    call, after the approval record was checked against that call. Only
    ``reason`` and ``note`` are the caller's own words.
    """

    #: The authenticated caller that sent the reply. Never the requester.
    principal: str
    #: ``"approved"`` or ``"denied"``, from the first word of the reply.
    verdict: str
    #: The record in the approval store the verdict is for.
    approval_id: str
    #: The task the hold paused, and its context.
    task_id: str
    context_id: str
    #: The held call.
    tool: str
    arguments: Mapping[str, Any] = field(default_factory=dict)
    #: The principal that started the task.
    requested_by: str | None = None
    #: The rest of the reply after its first word.
    reason: str = ""
    #: ``metadata.decidedBy`` of the reply: free text from the caller. It is
    #: not an identity and must not be recorded as the decider.
    note: str | None = None


#: ``decision_handler(decision)`` authorises ``decision.principal`` for the
#: approval and records the verdict (in the approval store, typically). It
#: raises to refuse; the task then stays waiting. May be ``async``.
A2ADecisionHandler = Callable[[A2ADecision], "Awaitable[None] | None"]


__all__ = [
    "ANONYMOUS_PRINCIPAL",
    "DEFAULT_PRINCIPAL",
    "A2ADecision",
    "A2ADecisionHandler",
    "bearer_token",
    "caller_scope",
    "current_caller",
    "key_table",
    "principal_for",
]
