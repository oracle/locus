# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Put the admission gate around a Locus tool.

Wrap one tool, and from then on the model's decision to call it goes through
:func:`~locus.control.admit` before anything happens. One line, no rebuild.

Without it, you hand-write the same thing around every tool::

    async def safe_refund(order_id: str, usd: float):
        try:
            return await admit(
                Action(name="refund", asset=order_id, ...),
                lambda: payments.refund(order_id, usd),
                policy=policy, trail=trail,
            )
        except AdmissionError as e:
            notify_oncall(e.decision)

That is correct, but every copy has to build the action the same way.
``gate_tool`` derives it once, through :mod:`locus.control.action`::

    from locus.control import ControlPolicy, gate_tool

    agent = Agent(
        model=model,
        tools=[
            lookup_order,  # read-only, ungated
            gate_tool(issue_refund, policy=ControlPolicy()),  # gated
        ],
    )

The returned tool keeps the original's name, description and parameter schema,
so the model sees no difference and nothing else in the agent changes.
"""

from __future__ import annotations

import inspect
import json
from collections.abc import Awaitable, Callable, Mapping
from typing import (
    TYPE_CHECKING,
    Any,
    Literal,
    Protocol,
    TypeAlias,
    TypeVar,
    cast,
    runtime_checkable,
)

from locus.control.action import ActionSpec, resolve_action
from locus.control.admission import AdmissionError, admit
from locus.control.approvals import ApprovalStore
from locus.control.approvals_spec import store_spec
from locus.control.holds import allow_pause, may_pause, pause_request, relayed
from locus.control.policy import ApprovalDecision, ApprovalOutcome, current_policy


if TYPE_CHECKING:
    from locus.control.audit import AuditTrail
    from locus.control.findings import Evidence
    from locus.control.judge import JudgeVerdict, ToolCallJudge
    from locus.control.policy import Action, ControlAdvisor, ControlPolicy, PolicySource
    from locus.control.spend import SpendLedger
    from locus.control.verification import VerificationResult
    from locus.tools.decorator import Tool


__all__ = ["ApprovalBridge", "PerCall", "gate_tool"]

_T = TypeVar("_T")

#: A value fixed when the tool is wrapped, or worked out for each call:
#: ``(tool_name, arguments) -> value``, sync or async. ``gate_tool`` takes its
#: ``verdict`` and ``finding`` this way, so a verification that depends on what
#: the call is about (a safety score of the text a tool would send, a grounding
#: check of the claim it would act on) is made for that call and no other.
PerCall: TypeAlias = _T | Callable[[str, dict[str, Any]], "_T | None | Awaitable[_T | None]"] | None


@runtime_checkable
class ApprovalBridge(Protocol):
    """Submit a held action for out-of-band approval, and check its state.

    A structural Protocol, deliberately: it has no import-time dependency on
    anything, so any approval queue with these two methods satisfies it.

    Without one, a held action tells the model it was held and stops there —
    true, and not actionable. With one, the refusal carries an id the agent
    can poll while a human decides on a channel the agent cannot reach.
    """

    def submit(self, principal: str, tool: str, args: Mapping[str, Any]) -> str:
        """Record a pending approval; return an id the agent can poll."""
        ...

    def state(self, approval_id: str) -> str | None:
        """Current state for an id — ``"pending"`` / ``"approved"`` / ``"denied"``."""
        ...


#: What the model is handed when the gate refuses. A public contract: callers
#: and tests read these keys, so keys are only ever added, never renamed.
_REFUSAL_KEYS = ("status", "outcome", "action", "asset", "reason")


def _reason_for(
    error: AdmissionError,
    reason: str | Callable[[ApprovalDecision], str] | None,
) -> str:
    """The refusal sentence: the caller's if they gave one, else the policy's.

    The policy's own reason is a join of the checks that fired -- "blast radius
    3 exceeds the maximum 1", "labels ['large_refund'] are denied by policy".
    That is the right level of detail for the audit trail and for a developer
    reading a log. It is control-plane vocabulary, and a model handed it will
    repeat it verbatim to whoever is on the other end. ``refusal_reason`` is
    how an integrator says what the *user* should hear instead; the policy
    detail is still written to the trail either way.
    """
    if reason is None:
        return error.decision.reason
    return reason(error.decision) if callable(reason) else reason


def _refusal(
    error: AdmissionError,
    *,
    approval: ApprovalBridge | None = None,
    principal: str = "agent",
    kwargs: Mapping[str, Any] | None = None,
    reason: str | Callable[[ApprovalDecision], str] | None = None,
) -> str:
    denied = error.decision.outcome == "deny"
    payload: dict[str, Any] = {
        "status": "denied" if denied else "held_for_approval",
        "outcome": error.decision.outcome,
        "action": error.decision.action.name,
        "asset": error.decision.action.asset,
        "reason": _reason_for(error, reason),
    }
    # A denial is final — there is nothing to poll, and offering an id would
    # invite the agent to wait for a decision that will never come.
    if denied or approval is None:
        return json.dumps(payload)

    payload["approval_id"] = approval.submit(
        principal, error.decision.action.name, dict(kwargs or {})
    )
    payload["next"] = "call approval_status(approval_id) once a human decides"
    return json.dumps(payload)


def _scope_for(
    spend_scope: str | Callable[[str, dict[str, Any]], str],
    tool_name: str,
    kwargs: Mapping[str, Any],
) -> str:
    """The spend scope for one call."""
    return spend_scope(tool_name, dict(kwargs)) if callable(spend_scope) else spend_scope


def _approval_context(
    policy: ControlPolicy,
    extra: Mapping[str, str] | Callable[[str, dict[str, Any]], Mapping[str, str]] | None,
    tool_name: str,
    kwargs: Mapping[str, Any],
) -> dict[str, str]:
    """The context an approval is bound to: the policy version plus the caller's."""
    context: dict[str, str] = {}
    if policy.version:
        context["policy_version"] = policy.version
    if extra is not None:
        values = extra(tool_name, dict(kwargs)) if callable(extra) else extra
        context.update({str(key): str(value) for key, value in values.items()})
    return context


async def _per_call(source: Any, tool_name: str, kwargs: Mapping[str, Any]) -> Any:
    """``source`` itself, or what it returns for this call when it is callable."""
    if source is None or not callable(source):
        return source
    value = source(tool_name, dict(kwargs))
    return await value if inspect.isawaitable(value) else value


def _unavailable(action: Action, what: str, error: Exception, trail: AuditTrail | None) -> Any:
    """The refusal for a call whose verdict or finding could not be worked out.

    A deny, not a missing value. Read as ``None``, a failed verification would
    let the call through under any policy that does not demand one
    (``require_verification_score=0``) -- the one outcome a failure must never
    have. So the call is refused, recorded like any other admission decision,
    and handed to the usual refusal path. A callable that *returns* ``None`` is
    different: that is an honest "no verification", and the policy weighs it.
    """
    from locus.control.admission import AdmissionError  # noqa: PLC0415

    reason = f"{what} unavailable ({type(error).__name__}); the call was not performed"
    decision = ApprovalDecision(
        outcome=ApprovalOutcome.DENY,
        reason=reason,
        action=action,
        checks=[reason],
        policy_outcome=ApprovalOutcome.DENY,
    )
    if trail is not None:
        trail.record(
            "action-admission",
            {
                "action": action.name,
                "asset": action.asset,
                "outcome": decision.outcome,
                "reason": decision.reason,
            },
        )
    return AdmissionError(decision)


async def _evidence_for(
    action: Action,
    finding: Any,
    verdict: Any,
    tool_name: str,
    kwargs: Mapping[str, Any],
    trail: AuditTrail | None,
) -> tuple[Evidence | None, VerificationResult | None]:
    """This call's finding and verdict; raises :class:`AdmissionError` if either fails."""
    try:
        call_finding = await _per_call(finding, tool_name, kwargs)
    except Exception as error:  # noqa: BLE001 - fail closed, see _unavailable
        raise _unavailable(action, "finding", error, trail) from error
    try:
        call_verdict = await _per_call(verdict, tool_name, kwargs)
    except Exception as error:  # noqa: BLE001 - fail closed, see _unavailable
        raise _unavailable(action, "verification", error, trail) from error
    return call_finding, call_verdict


async def _judgement_for(
    judge: ToolCallJudge | None, tool: Tool, kwargs: Mapping[str, Any]
) -> JudgeVerdict | None:
    """The judge's verdict on this call, or ``None`` when there is no judge.

    The judge fails closed on its own (a model error or a spent budget is a
    hold), so unlike ``_evidence_for`` nothing here needs catching.
    """
    if judge is None:
        return None
    return await judge.judge(tool.name, kwargs, tool=tool)


def gate_tool(
    tool: Tool,
    *,
    policy: ControlPolicy | PolicySource,
    action: ActionSpec | None = None,
    trail: AuditTrail | None = None,
    finding: PerCall[Evidence] = None,
    verdict: PerCall[VerificationResult] = None,
    advisor: ControlAdvisor | None = None,
    on_refusal: Literal["return", "raise", "interrupt"] = "return",
    approval: ApprovalBridge | None = None,
    principal: str = "agent",
    refusal_reason: str | Callable[[ApprovalDecision], str] | None = None,
    approval_context: (
        Mapping[str, str] | Callable[[str, dict[str, Any]], Mapping[str, str]] | None
    ) = None,
    ledger: SpendLedger | None = None,
    spend_scope: str | Callable[[str, dict[str, Any]], str] = "default",
    judge: ToolCallJudge | None = None,
) -> Tool:
    """Return a copy of ``tool`` whose call goes through :func:`admit` first.

    Args:
        tool: The tool to gate. Not modified — an ungated reference stays
            usable, which matters when the same function is called by trusted
            code elsewhere.
        policy: The :class:`ControlPolicy` to weigh the call against, or a
            :class:`~locus.control.policy.PolicySource` such as a
            :class:`~locus.control.policy_file.PolicyWatcher`, asked for the
            current policy once per call.
        action: How to turn a call into an :class:`Action`. A constant
            ``Action`` when risk does not vary, or ``(name, kwargs) -> Action``
            when it does — the usual case, since a $12 refund and a $4,000,000
            refund differ only in their arguments. ``None`` uses
            :func:`~locus.control.default_action`, which tags the action with
            the tool's own name so a policy can still gate it by name.
        trail: Records every decision, allowed or not. Omit and decisions are
            weighed but not written down.
        finding: Grounded evidence supporting the action, when the policy
            requires one. A fixed value, or ``(tool_name, arguments) -> Evidence
            | None`` (sync or async) worked out for each call.
        verdict: A verification result, when the policy sets
            ``require_verification_score``. A fixed value, or ``(tool_name,
            arguments) -> VerificationResult | None`` (sync or async) worked out
            for each call -- a safety score of the text this call would send,
            say, rather than one score fixed when the tool was wrapped. A
            callable that returns ``None`` means no verification, which the
            policy weighs as usual. One that raises refuses the call with a
            ``deny``: a verification that failed is never read as one that was
            not required. After an approver edits a held call's arguments, it is
            asked again about the edited call.
        advisor: A trained control model (any
            :class:`~locus.control.policy.ControlAdvisor`), consulted on every
            call through :func:`~locus.control.policy.approve`. It sees the
            call's :class:`Action` and can only make the decision stricter -- a
            ``deny`` or ``require_human`` it returns is a refusal or a hold like
            any other; one that fails or has no opinion changes nothing. An
            admit head served through ``locus.decision.DecisionAdvisor`` plugs
            in here, as does a ``VerificationResult`` from its
            ``verification_from_decision`` through a ``verdict`` callable.
        approval: Where to submit an action held for a human. Without one, a
            hold tells the model it was held and stops there — true, and not
            actionable. With one, the refusal carries an ``approval_id`` the
            agent can poll. A denial never gets an id: it is final, and
            offering one would invite the agent to wait for a decision that is
            not coming.
        principal: Who the held action is attributed to on the approval.
        approval_context: What an approval is bound to besides the call itself,
            as a mapping or ``(tool_name, arguments) -> mapping``: a thread, a
            tenant, a case id. It is part of the approval id, as is
            ``policy.version`` when set, so a decision made in one context or
            under one policy version is never redeemed in another.
        ledger: A spend ledger. The gate reads the scope's cumulative spend
            before each decision, for ``policy.spend_limit_usd``, and records
            ``action.cost_usd`` after the call runs.
        spend_scope: The scope spend counts against, as a string or
            ``(tool_name, arguments) -> str``: a customer, a tenant, a month.
        on_refusal: ``"return"`` hands the model a JSON refusal naming the
            outcome and the reason, so it can explain itself to the user and
            the run continues. ``"raise"`` re-raises
            :class:`AdmissionError` for a caller that would rather stop.
            ``"interrupt"`` pauses the run on a ``require_human`` hold: the call
            returns a typed pause request (:func:`~locus.control.pause_request`),
            the agent yields an
            ``InterruptEvent`` whose ``metadata`` carries the ``approval_id``, and
            ``agent.resume(..., perform_dangling=True)`` re-issues the call once a
            person has decided on ``approval`` (which must be an
            :class:`~locus.control.ApprovalStore`). Approved runs the call exactly
            once; denied returns a refusal. A policy ``deny`` never pauses.
            Only the gate's own hold pauses the run: text the wrapped tool
            returns is that tool's result, whatever it says.
        refusal_reason: What the model is told when an action is refused. By
            default it is the policy's own reason, which names the checks that
            fired — accurate, and written in control-plane vocabulary the model
            will repeat verbatim to the end user ("blast radius 3 exceeds the
            maximum 1"). Pass a string, or ``(decision) -> str`` to vary by
            outcome, to say what the user should hear instead. The full policy
            reason is recorded on the audit trail regardless.
        judge: A :class:`~locus.control.judge.ToolCallJudge`. Asked about
            every call -- the tool's name and the arguments as the model sent
            them -- and its verdict is handed to :func:`admit` as
            ``judgement``, where it can turn the policy's allow into a hold
            or a deny and never the reverse. A tool declared
            ``@tool(read_only=True)`` is not judged. The verdict is on the
            audit entry under ``judge``. After an approver edits a held
            call's arguments, the edited call is judged again.

    Returns:
        A new :class:`~locus.tools.decorator.Tool`. Name, description and
        parameter schema are the original's, so it is a drop-in wherever the
        original was passed — the model cannot tell the difference, which is
        the point: the gate is not something the model can be talked around.

    ``"return"`` is the default because a refusal is information the agent can
    act on. An exception ends the run, and "the refund was held for a human" is
    something the user should hear rather than a stack trace.
    """
    from locus.tools.decorator import Tool  # noqa: PLC0415 — avoids a cycle

    if on_refusal == "interrupt" and not isinstance(approval, ApprovalStore):
        raise TypeError(
            'on_refusal="interrupt" needs approval= an ApprovalStore (InMemoryApprovals, '
            "FileApprovals, or your own): a paused run has to find its decision somewhere"
        )

    inner = tool.fn
    # A sandboxed tool must keep running in its sandbox. `Tool.execute` returns
    # early for `sandbox is not None` and never reaches `fn`, so the two cannot
    # simply be stacked: carrying the sandbox onto the wrapper would skip the
    # gate, and dropping it -- as the first version of this did -- silently
    # moves the body back onto the host. Both fail quietly, which for a
    # security feature is the worst available outcome.
    #
    # They compose in one order only: gate first, then hand the admitted call
    # to the ORIGINAL tool, whose own `execute` still does the sandboxing.
    sandboxed = tool.sandbox is not None

    async def hold(
        error: AdmissionError,
        resolved: Any,
        kwargs: dict[str, Any],
        perform_with: Callable[[dict[str, Any]], Awaitable[Any]],
        call_finding: Evidence | None,
        call_verdict: VerificationResult | None,
        call_judgement: JudgeVerdict | None,
    ) -> Any:
        """A ``require_human`` hold in interrupt mode: pause, or act on a decision."""
        store = cast("ApprovalStore", approval)
        context = _approval_context(current_policy(policy), approval_context, tool.name, kwargs)
        approval_id = store.submit(
            principal,
            tool.name,
            kwargs,
            reason=error.decision.reason,
            labels=sorted(resolved.labels()),
            context=context,
        )
        record = store.get(approval_id)
        where = {"approval_id": approval_id, "action": resolved.name, "asset": resolved.asset}

        if record is not None and record.status in ("approved", "denied"):
            if trail is not None:
                trail.record(
                    "approval-decision",
                    {
                        **where,
                        "verdict": record.status,
                        "decided_by": record.decided_by,
                        "approvers": record.approvers,
                    },
                )
            if record.status == "approved":
                edited = record.approved_arguments
                run_kwargs = dict(edited) if edited is not None else kwargs
                run_action = (
                    resolve_action(action, tool.name, run_kwargs)
                    if edited is not None
                    else resolved
                )
                if edited is not None and trail is not None:
                    trail.record(
                        "approval-edited",
                        {
                            **where,
                            "requested_arguments": dict(kwargs),
                            "approved_arguments": edited,
                        },
                    )

                async def perform_once() -> Any:
                    # Consumed before the side effect: a crash mid-call leaves
                    # the approval spent, never a second execution on replay.
                    store.consume(approval_id)
                    return await perform_with(run_kwargs)

                try:
                    # An edited call is weighed again: an approver cannot edit
                    # an action into one the policy denies. Its finding and
                    # verdict are the edited call's, not the requested one's.
                    run_finding, run_verdict = (
                        await _evidence_for(
                            run_action, finding, verdict, tool.name, run_kwargs, trail
                        )
                        if edited is not None
                        else (call_finding, call_verdict)
                    )
                    run_judgement = (
                        await _judgement_for(judge, tool, run_kwargs)
                        if edited is not None
                        else call_judgement
                    )
                    return await admit(
                        run_action,
                        perform_once,
                        policy=policy,
                        finding=run_finding,
                        verdict=run_verdict,
                        trail=trail,
                        approved_by=record.decided_by,
                        ledger=ledger,
                        spend_scope=_scope_for(spend_scope, tool.name, run_kwargs),
                        advisor=advisor,
                        judgement=run_judgement,
                    )
                except AdmissionError as denial:
                    store.consume(approval_id)
                    return _refusal(denial, reason=refusal_reason)
            store.consume(approval_id)
            return json.dumps(
                {
                    "status": "denied",
                    "outcome": error.decision.outcome,
                    "action": resolved.name,
                    "asset": resolved.asset,
                    "reason": f"denied by {record.decided_by}",
                    "approval_id": approval_id,
                }
            )

        if trail is not None:
            trail.record("approval-requested", {**where, "principal": principal})
        # The typed request, built here: the run pauses because the gate asks,
        # never because of what a result's text says.
        return pause_request(
            f"Approve {resolved.name} on {resolved.asset}? " + _reason_for(error, refusal_reason),
            metadata={
                **where,
                "principal": principal,
                "reason": error.decision.reason,
                "arguments": dict(kwargs),
                "approvers": record.approvers if record is not None else [],
                "context": context,
                # Where the record is, so the hold the checkpoint carries
                # can be re-checked by a process that never saw this store.
                "store": store_spec(store),
            },
        )

    async def perform_with(call_kwargs: dict[str, Any]) -> Any:
        # What the wrapped tool returns is passed on as that tool's result.
        # ``relayed`` keeps a pause request the wrapped tool itself made and
        # drops data that only copies one.
        if sandboxed:
            return relayed(await tool.execute(**call_kwargs))
        result = inner(**call_kwargs)
        return relayed(await result if inspect.isawaitable(result) else result)

    async def gated(**kwargs: Any) -> Any:
        async def perform() -> Any:
            return await perform_with(kwargs)

        resolved = resolve_action(action, tool.name, kwargs)
        call_finding: Evidence | None = None
        call_verdict: VerificationResult | None = None
        call_judgement: JudgeVerdict | None = None
        try:
            call_finding, call_verdict = await _evidence_for(
                resolved, finding, verdict, tool.name, kwargs, trail
            )
            call_judgement = await _judgement_for(judge, tool, kwargs)
            return await admit(
                resolved,
                perform,
                policy=policy,
                finding=call_finding,
                verdict=call_verdict,
                trail=trail,
                ledger=ledger,
                spend_scope=_scope_for(spend_scope, tool.name, kwargs),
                advisor=advisor,
                judgement=call_judgement,
            )
        except AdmissionError as error:
            if on_refusal == "raise":
                raise
            if on_refusal == "interrupt" and error.decision.outcome != ApprovalOutcome.DENY:
                return await hold(
                    error,
                    resolved,
                    kwargs,
                    perform_with,
                    call_finding,
                    call_verdict,
                    call_judgement,
                )
            return _refusal(
                error,
                approval=approval,
                principal=principal,
                kwargs=kwargs,
                reason=refusal_reason,
            )

    # `sandbox` is deliberately not set on the wrapper: it would short-circuit
    # `execute` and skip the gate. The sandbox is not lost — `perform` above
    # delegates to the original tool, which still has it.
    wrapper = Tool(
        name=tool.name,
        description=tool.description,
        parameters=tool.parameters,
        fn=gated,
        idempotent=tool.idempotent,
        read_only=tool.read_only,
        labels=tool.labels,
    )
    # The wrapper passes on the wrapped tool's text, so it may pause the run
    # with the text marker exactly when the wrapped tool may. Its own holds
    # are typed requests and need no such right.
    if may_pause(tool):
        allow_pause(wrapper)
    return wrapper
