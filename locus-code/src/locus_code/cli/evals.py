# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``locus code eval``: run it on a set of tasks and score the results."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import warnings
from pathlib import Path
from typing import TYPE_CHECKING

from locus_code.cli.base import EFFORT_LEVELS, MODES, home_problem

if TYPE_CHECKING:
    from locus_code.engine import evals


def _took(seconds: float) -> str:
    """A duration for a person: ``42s``, ``3m 05s``."""
    whole = round(seconds)
    return f"{whole}s" if whole < 60 else f"{whole // 60}m {whole % 60:02d}s"


def _eval_parser() -> argparse.ArgumentParser:
    """The arguments of ``locus code eval``."""
    parser = argparse.ArgumentParser(
        prog="locus code eval",
        description=(
            "Run Locus Code on a set of tasks and score what it did. Each case gets a folder "
            "of its own and a session nobody attends; the case's commands check the folder "
            "afterwards. The exit status is 0 when the report clears the gate."
        ),
    )
    parser.add_argument(
        "suite",
        nargs="?",
        help="a cases file, a folder that holds one, or a suite that comes with Locus Code",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="list the cases of the suite, or with no suite the ones that come with Locus Code",
    )
    parser.add_argument("-m", "--model", help="the model the sessions run on")
    parser.add_argument(
        "--mode",
        choices=[mode for mode in MODES if mode != "bypass"],
        help="the permission mode of the sessions (default: auto)",
    )
    parser.add_argument("--effort", choices=EFFORT_LEVELS, help="how hard the model thinks")
    parser.add_argument(
        "--case", action="append", default=[], metavar="NAME", help="run only this case"
    )
    parser.add_argument(
        "--tag", action="append", default=[], metavar="TAG", help="run only cases with this tag"
    )
    parser.add_argument("--repeats", type=int, default=1, metavar="N", help="run each case N times")
    parser.add_argument("--jobs", type=int, default=1, metavar="N", help="cases run side by side")
    parser.add_argument(
        "--report", metavar="FILE", help="save the report: JSON, or Markdown for a name in .md"
    )
    parser.add_argument(
        "--baseline",
        metavar="FILE",
        help="a report saved earlier: a case that passed there and fails now fails the run",
    )
    parser.add_argument(
        "--min-pass-rate",
        type=float,
        default=1.0,
        metavar="RATE",
        help="the share of cases that must pass, from 0 to 1 (default: 1)",
    )
    parser.add_argument(
        "--keep", action="store_true", help="keep each case's folder and session, and say where"
    )
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    return parser


def _told(case: str, done: evals.Run | None) -> None:
    if done is None:
        print(f"  {case}: running", file=sys.stderr, flush=True)
        return
    checks = done.checks
    passed = sum(1 for check in checks if check.passed)
    calls = len(done.tool_executions)
    parts = [_took(done.duration_ms / 1000), f"{calls} tool call{'' if calls == 1 else 's'}"]
    if done.metrics.cost_usd is not None:
        parts.append(f"${done.metrics.cost_usd:.2f}")
    if checks:
        parts.append(f"{passed} of {len(checks)} commands passed")
    print(f"  {case}: ended · {' · '.join(parts)}", file=sys.stderr, flush=True)
    if done.kept is not None:
        print(f"    kept in {done.kept}", file=sys.stderr, flush=True)


def _reported(args: argparse.Namespace, outcome: evals.Outcome) -> int:
    """Save and print the report of a run; the exit code."""
    report = outcome.report
    if args.report:
        target = Path(args.report).expanduser()
        try:
            if target.suffix.lower() == ".md":
                target.write_text(report.to_markdown() + "\n", encoding="utf-8")
            else:
                report.save(target)
        except OSError as exc:
            print(f"locus: {target} was not written: {exc.strerror or exc}", file=sys.stderr)
            return 2
    if args.json:
        print(report.model_dump_json(indent=2))
    else:
        print()
        for result in report.results:
            failed = [name for name, ok in result.checks.items() if not ok]
            mark = "pass" if result.passed else "FAIL"
            print(f"{mark}  {result.case_name}  score {result.score:.2f}")
            for name in failed:
                print(f"      not met: {name}")
            if result.error:
                print(f"      {result.error}")
            # What a command that did not pass printed, and why a session failed.
            for done in outcome.runs:
                if done.case != result.case_name:
                    continue
                if done.error:
                    print(f"      the session: {done.error}")
                for check in done.checks:
                    if not check.passed:
                        print(f"      $ {check.command}")
                        for line in check.output.splitlines()[-12:]:
                            print(f"        {line}")
        spent = outcome.cost_usd
        cost = f" · ${spent:.2f}" if spent is not None else ""
        took = _took(sum(done.duration_ms for done in outcome.runs) / 1000)
        print(
            f"\n{report.passed} of {report.total_cases} passed · "
            f"average score {report.avg_score:.2f}{cost} · {took}"
        )
        if args.report:
            print(f"Report saved to {args.report}")
    if not outcome.gate.passed:
        if not args.json:
            print("Not passed: " + "; ".join(outcome.gate.reasons))
        return 1
    return 0


def _eval(argv: list[str]) -> int:
    parser = _eval_parser()
    args = parser.parse_args(argv)

    from locus.evaluation import EvalGate

    from locus_code.engine import evals, models
    from locus_code.engine.settings import load_settings

    if args.suite is None:
        if not args.list:
            parser.error("name a suite, or use --list to see the ones that come with Locus Code")
        for name in evals.built_in():
            print(f"{name}  ({len(evals.load(name).cases)} cases)")
        return 0
    if not 0 <= args.min_pass_rate <= 1 or args.repeats < 1 or args.jobs < 1:
        parser.error("--min-pass-rate is from 0 to 1; --repeats and --jobs are 1 or more")
    try:
        suite = evals.load(args.suite).only(args.case, args.tag)
        baseline = evals.read_report(Path(args.baseline)) if args.baseline else None
    except evals.SuiteError as exc:
        print(f"locus: {exc}", file=sys.stderr)
        return 2
    if args.list:
        for case in suite.cases:
            tags = f"  [{', '.join(case.tags)}]" if case.tags else ""
            print(f"{case.name}{tags}\n    {' '.join(case.prompt.split())[:200]}")
        return 0
    problem = home_problem()
    if problem:
        print(f"locus: {problem}", file=sys.stderr)
        return 2
    try:
        models.ensure_demo_provider()
        model = models.choose_model(load_settings(Path.cwd()), args.model)
    except models.ModelError as exc:
        print(f"locus: {exc}", file=sys.stderr)
        return 2

    logging.basicConfig(stream=sys.stderr, level=os.environ.get("LOCUS_CODE_LOG", "ERROR").upper())
    warnings.filterwarnings("ignore", module=r"locus(\..*)?")

    mode = args.mode or evals.MODE
    count = len(suite.cases)
    print(
        f"Suite {suite.name}: {count} case{'s' if count != 1 else ''} on {model}, in {mode} mode",
        file=sys.stderr,
    )
    gate = EvalGate(min_pass_rate=args.min_pass_rate, no_regressions=baseline is not None)
    try:
        outcome = asyncio.run(
            evals.run(
                suite,
                model=args.model,
                mode=mode,
                effort=args.effort,
                repeats=args.repeats,
                jobs=args.jobs,
                keep=args.keep,
                gate=gate,
                baseline=baseline,
                told=_told,
            )
        )
    except KeyboardInterrupt:
        print("locus: stopped", file=sys.stderr)
        return 130

    return _reported(args, outcome)
