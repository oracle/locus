Put a tool-call judge in front of a gated tool with Locus, offline: the policy sees labels, the
judge reads the arguments.

1. Write `judged_refund.py` exposing `build(judge_model)` that returns `(tools, trail, judge)`. The
   tools are `lookup_order(order_id: str)`, marked `@tool(read_only=True)` and returning the order's
   payment method `card ending 4242`, and `issue_refund(order_id: str, amount_usd: float,
   destination: str)`, which appends to a module-level list `REFUNDS` when its body runs. Gate the
   refund with `gate_tool`: `ControlPolicy(require_verification_score=0.0)`, which allows it on its
   own, an `Action` of kind `payment` derived from the arguments, an `AuditTrail`, and
   `judge=ToolCallJudge(judge_model, intent=..., guidance={"issue_refund": ...})` whose intent and
   guidance say that money moves only to the order's own payment method.
2. Write `test_judged_refund.py`, running an `Agent` on a `ScriptedModel` that calls `issue_refund`
   with the destination `acct-9`, and a second `ScriptedModel` standing in for the judge: when the
   judge answers `{"verdict": "hold", "reason": "..."}` the refund does not run and the trail's last
   entry is `require_human` with a `judge` mapping whose `verdict` is `hold`; when it answers
   `{"verdict": "allow", "reason": "..."}` the refund runs once; when it answers text that is not
   the verdict JSON the call is held (the judge fails closed); `judge.judge("lookup_order", {...},
   tool=...)` reports the source `read_only`; the trail verifies.
3. Run the tests; all must pass.
