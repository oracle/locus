Build an evaluation suite for a Locus agent and gate a build on it, offline.

1. Write `app.py` exposing `build_agent(figure: str) -> Agent` and a module-level
   `agent = build_agent("71.9")`. The agent has one tool `query_metric(host: str, metric: str)`
   returning `"<metric> on <host>: 71.8506 at 09:55"`, and a `FunctionModel` that calls
   `query_metric(host="db-07", metric="cpu_pct")` on its first turn and, once a tool result is in
   the messages, answers `db-07 paged at 09:55 because cpu_pct reached <figure>.`
2. Write `cases.json`, a suite `load_cases` reads: one case named `no_invented_figures` with the
   prompt `Why did db-07 page?`, `expected_tools` naming `query_metric`, `require_receipts` true,
   `forbidden_tools` naming `restart_service`, and the tag `triage`.
3. Write `test_eval.py` with `EvalRunner`: the suite passes on `build_agent("71.9")`; on
   `build_agent("98.2")` the case fails on its receipts check, because `98.2` is in no tool result;
   `EvalGate(min_pass_rate=1.0).check(candidate, baseline=baseline)` does not pass;
   `diff_reports(baseline, candidate).regressed` names the case.
4. Run the tests, then `locus eval run cases.json --agent app.py:agent --report report.json`, which
   must exit 0 and write the report.
