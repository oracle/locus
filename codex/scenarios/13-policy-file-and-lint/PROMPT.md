Put a Locus control policy in a file a reviewer can read, lint it, and gate tools with it, offline.
Install `pyyaml` as well.

1. Write `policy.yaml` for `locus.control`: a `version`, decisions by label
   (`require_verification_score: 0.0`), the labels `production` and `payment` held for a person, the
   label `prohibited` denied, and a `governs:` block declaring the environment `production` and the
   kind `payment`. `locus policy lint policy.yaml` must report no findings.
2. Write `refund_gate.py` exposing `make_tools(environment: str, policy_path: str = "policy.yaml")`
   that returns `(tools, trail, watcher)`: a `PolicyWatcher(policy_path, interval=0.0)`, an
   `AuditTrail`, and two tools gated with `gate_tool` on that watcher and trail. `lookup_order(order_id: str)`
   is an `Action` of kind `read`; `issue_refund(order_id: str, amount_usd: float)` is an `Action` of kind
   `payment`, tagged `prohibited` when the amount is 0 or less, and appends to a module-level list
   `REFUNDS` when its body runs. Both actions carry the given `environment`.
3. Write `test_refund_gate.py`, driving the tools through an `Agent` on a `ScriptedModel`: a lookup in
   `staging` is allowed; a refund in `staging` is held (`require_human`) and `REFUNDS` stays empty; a
   lookup in `production` is held; a refund of 0 is denied; after the policy file (a copy in a
   temporary directory) is rewritten so that `read` is denied too, the next lookup is denied without
   rebuilding the tools and `watcher.reloads` is 1; the trail verifies.
4. Run the tests and `locus policy lint policy.yaml`; both must pass.
