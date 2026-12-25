Make a Locus agent pause for a person before a consequential tool runs, offline: the refund
happens only after an approval, and a refusal is never performed.

1. Write `approvals.py` exposing a module-level list `REFUNDS` and `build(model) -> Agent`. The
   tools are `lookup_order(order_id: str)`, which returns the order's amount, and
   `issue_refund(order_id: str, amount: float)`, which appends `(order_id, amount)` to
   `REFUNDS`. The agent's hooks are one `SteeringHook` whose judge is a `ScriptedModel` that
   always answers `PROCEED` and whose `interrupt_tools` is `{"issue_refund"}`.
2. Write `test_approvals.py` on `ScriptedModel`s: a run whose model calls `lookup_order` and
   then `issue_refund` returns from `run_sync` with `stop_reason == "interrupted"` and
   `REFUNDS` empty; resuming it with `approve` performs the refund once and the run completes;
   resuming another paused run with `deny` leaves `REFUNDS` empty and the model reads a tool
   result that starts with `NOT APPROVED`.
3. Run the tests; all must pass.
