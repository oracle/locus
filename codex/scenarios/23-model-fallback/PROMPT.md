Keep a Locus agent answering when its first model provider is unwell, offline.

1. Write `resilient.py` exposing:
   - `rate_limited()`, a `FunctionModel` whose handler raises an exception that carries
     `status_code = 429`, standing in for a provider that is rate limiting;
   - `build(primary, standby)` returning `(agent, chain, events)`: a `FallbackChain` of the two
     models named `primary` and `standby`, whose breaker opens after 2 health failures and stays
     open for 60 seconds, with every `FallbackEvent` it reports appended to the list `events`,
     and an `Agent` on that chain.
2. Write `test_resilient.py`. With `rate_limited()` first and
   `ScriptedModel(["Answered by the standby."], repeat_last=True)` second, three runs each answer
   `Answered by the standby.`; the first two calls fail over with the reason `rate_limit`; the
   third skips the primary, whose breaker is open; `chain.metrics` reports the primary `open`
   with 2 failures and the standby having served 3 calls. With a healthy `ScriptedModel` first,
   the standby's `call_count` stays 0.
3. Run the tests; all must pass.
