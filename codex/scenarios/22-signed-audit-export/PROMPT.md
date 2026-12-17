Make a Locus audit trail evidence that holds outside the process: sign it, export it, and verify
the export from the command line, offline. Install `locus-sdk` with the `audit` extra as well
(`"locus-sdk[oci,audit]"`, or the same extras on the install spec you were given).

1. Write `ledger.py` exposing `run(out_dir: str) -> dict`. It builds an `AuditTrail` signed by
   `Ed25519Signer.generate(key_id="audit-1")`, gates a tool `issue_refund(order_id: str,
   amount_usd: float)` with `gate_tool` on that trail under
   `ControlPolicy(require_verification_score=0.0, require_human_for=frozenset({"high_value"}))`
   (a refund over 100 is tagged `high_value`), and runs three refunds through an `Agent` on a
   `ScriptedModel`: 20.0 and 35.0, which are allowed, and 500.0, which is held. It then writes the
   export to `<out_dir>/trail.jsonl` and the signer's public key to `<out_dir>/audit-1.pem`, and
   returns `{"head": <the trail's head>, "records": <how many records>}`. `python ledger.py` uses
   the directory `out` and prints `HEAD <head>` and `RECORDS <n>`.
2. Write `test_ledger.py`, in a temporary directory: the export verifies with `verify_jsonl` given
   the public key and the head; after one record's payload is edited `check_jsonl` reports
   `ok` false and where it broke; an export cut to its first two lines still verifies without the
   head and fails with it; the last record's outcome is `require_human`.
3. Run the tests, then `python ledger.py`, then
   `locus audit verify out/trail.jsonl --key audit-1=out/audit-1.pem --head <the head it printed>`,
   which must exit 0.
