#!/usr/bin/env python3
# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A workload an independent benchmark can run: time, tokens, cost, correctness.

``framework_overhead.py`` holds the model still and measures the runtime. This
file is the other half: work an agent framework is actually bought for, with
an answer that is either right or wrong, so that a run against a real model
reports what a comparison needs - how long, how many tokens, what it cost,
and whether the answer was correct.

Six tasks, all over data generated here from a fixed seed (no download, no
licence, the same rows on every machine):

  revenue          load the data, then calculate
  support-gap      calculate the same figure for two groups and report both
  two-filters      apply two filters one after the other, then calculate
  flaky-tool       a tool that fails three times before it answers
  mixed-columns    a JSON column and a free-text column, each with its own tool
  trip             five agents in a chain, each given the notes of those before it

Every expected answer is computed from the data in plain Python, never by a
model, and a run is correct only when every expected value is in the final
text.

    python benchmarks/workload.py                        # offline stand-in
    python benchmarks/workload.py --model MODEL --runs 5 # a real model
    python benchmarks/workload.py --json                 # machine-readable

Without ``--model`` the model is a stand-in that plays each task correctly
with no network: it proves the harness and times the framework, and its
token counts are fixtures. With ``--model`` every run makes real calls and
is billed to whoever owns the credential; start with a small ``--runs``.

The tasks, tools, prompts and checks are ordinary Python with no Locus in
them until ``_agent`` and ``run_task``. To measure another framework, keep
everything above those two and replace them.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import re
import statistics
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


# --------------------------------------------------------------------------
# the data: generated, seeded, the same everywhere
# --------------------------------------------------------------------------

ROWS = 2000
SEED = 7


def customers() -> list[dict[str, Any]]:
    """Two thousand subscription customers from a fixed seed."""
    rng = random.Random(SEED)  # noqa: S311 - a fixture, not a secret
    rows = []
    for i in range(ROWS):
        support = rng.random() < 0.4
        contract = "annual" if rng.random() < 0.35 else "monthly"
        churn_odds = 0.12 + (0.0 if support else 0.14) + (0.0 if contract == "annual" else 0.10)
        rows.append(
            {
                "id": f"C{i:04d}",
                "tenure_months": rng.randint(1, 72),
                "monthly_charge": round(rng.uniform(18.0, 120.0), 2),
                "tech_support": support,
                "contract": contract,
                "churned": rng.random() < churn_odds,
                "usage": json.dumps({"gb": rng.randint(1, 400), "calls": rng.randint(0, 90)}),
                "note": rng.choice(
                    [
                        "No contact this quarter.",
                        "Asked about a cheaper plan.",
                        "Filed a complaint about an outage.",
                        "Praised the installer.",
                        "Second complaint: billing error.",
                        "Upgraded the router.",
                    ]
                ),
            }
        )
    return rows


FLIGHTS = [
    {"id": "FL-204", "to": "Lisbon", "direct": True, "usd": 612.0},
    {"id": "FL-117", "to": "Lisbon", "direct": False, "usd": 498.0},
    {"id": "FL-331", "to": "Lisbon", "direct": True, "usd": 574.0},
    {"id": "FL-090", "to": "Porto", "direct": True, "usd": 540.0},
]
HOTELS = [
    {"id": "HT-18", "city": "Lisbon", "rating": 4.4, "usd_per_night": 142.0},
    {"id": "HT-07", "city": "Lisbon", "rating": 3.6, "usd_per_night": 96.0},
    {"id": "HT-25", "city": "Lisbon", "rating": 4.1, "usd_per_night": 128.0},
]
ACTIVITIES = [
    {"id": "AC-3", "city": "Lisbon", "name": "Tram 28 and Alfama walk", "usd": 35.0},
    {"id": "AC-9", "city": "Lisbon", "name": "Sintra day trip", "usd": 89.0},
    {"id": "AC-5", "city": "Lisbon", "name": "Fado evening", "usd": 48.0},
]


# --------------------------------------------------------------------------
# the tools: plain functions over one workspace per run
# --------------------------------------------------------------------------

NUMERIC = ("tenure_months", "monthly_charge")


@dataclass
class Workspace:
    """What one run's tools share: the rows in view and the flaky tool's count."""

    rows: list[dict[str, Any]] = field(default_factory=list)
    view: list[dict[str, Any]] = field(default_factory=list)
    churn_calls: int = 0

    def functions(self) -> list[Callable[..., Any]]:
        """The tools of the data tasks, bound to this workspace."""

        def load_customers() -> str:
            """Load the customer table. Call this first; it also clears every filter."""
            self.rows = customers()
            self.view = list(self.rows)
            columns = ", ".join(self.rows[0])
            return f"{len(self.rows)} customers loaded. Columns: {columns}."

        def filter_customers(column: str, equals: str) -> str:
            """Keep only the rows in view whose column equals a value. Filters stack.

            Args:
                column: tech_support, contract or churned.
                equals: true or false for a yes/no column; monthly or annual for contract.
            """
            self._loaded()
            if column not in ("tech_support", "contract", "churned"):
                raise ValueError(f"cannot filter on {column!r}")
            want: Any = equals.strip().lower()
            if column != "contract":
                want = want in ("true", "yes", "1")
            self.view = [r for r in self.view if r[column] == want]
            return f"{len(self.view)} customers in view."

        def clear_filters() -> str:
            """Put every loaded customer back in view."""
            self._loaded()
            self.view = list(self.rows)
            return f"{len(self.view)} customers in view."

        def sum_column(column: str) -> float:
            """Sum a numeric column over the rows in view.

            Args:
                column: tenure_months or monthly_charge.
            """
            return round(sum(self._numbers(column)), 2)

        def mean_column(column: str) -> float:
            """Average a numeric column over the rows in view.

            Args:
                column: tenure_months or monthly_charge.
            """
            return round(statistics.fmean(self._numbers(column)), 2)

        def churn_rate() -> float:
            """Percentage of the rows in view that churned. The service behind it is
            sometimes busy; when it is, call it again."""
            view = self._loaded()
            self.churn_calls += 1
            if self.churn_calls <= 3:
                raise RuntimeError("churn service busy, try again")
            return round(100.0 * sum(r["churned"] for r in view) / len(view), 2)

        def mean_usage(key: str) -> float:
            """Average one key of the usage column, which holds JSON, over the rows in view.

            Args:
                key: gb or calls.
            """
            return round(statistics.fmean(json.loads(r["usage"])[key] for r in self._loaded()), 2)

        def count_notes_mentioning(word: str) -> int:
            """Count the rows in view whose free-text note mentions a word.

            Args:
                word: the word to look for, in any letter case, singular or plural.
            """
            stem = word.strip().lower().removesuffix("s")
            return sum(stem in r["note"].lower() for r in self._loaded())

        return [
            load_customers,
            filter_customers,
            clear_filters,
            sum_column,
            mean_column,
            churn_rate,
            mean_usage,
            count_notes_mentioning,
        ]

    def _loaded(self) -> list[dict[str, Any]]:
        # A model may call several tools in one turn. One that ran before the
        # load must say so, not answer 0 from an empty table.
        if not self.rows:
            raise RuntimeError("no data: call load_customers first, then call this again")
        return self.view

    def _numbers(self, column: str) -> list[float]:
        self._loaded()
        if column not in NUMERIC:
            raise ValueError(f"{column!r} is not a numeric column")
        return [float(r[column]) for r in self.view]


def cheapest_direct_flight(destination: str) -> str:
    """The cheapest direct flight to a city, as JSON.

    Args:
        destination: the city to fly to.
    """
    found = [f for f in FLIGHTS if f["to"] == destination and f["direct"]]
    return json.dumps(min(found, key=lambda f: f["usd"]))


def cheapest_hotel(city: str, minimum_rating: float) -> str:
    """The cheapest hotel in a city at or above a rating, as JSON.

    Args:
        city: the city to stay in.
        minimum_rating: the lowest acceptable rating, out of 5.
    """
    found = [h for h in HOTELS if h["city"] == city and h["rating"] >= minimum_rating]
    return json.dumps(min(found, key=lambda h: h["usd_per_night"]))


def cheapest_activities(city: str, how_many: int) -> str:
    """The cheapest activities in a city, as JSON.

    Args:
        city: the city.
        how_many: how many activities to return.
    """
    found = sorted((a for a in ACTIVITIES if a["city"] == city), key=lambda a: a["usd"])
    return json.dumps(found[:how_many])


def trip_total(flight_id: str, hotel_id: str, nights: int, activity_ids: list[str]) -> float:
    """The cost of a trip in US dollars: one flight, a hotel for some nights, activities.

    Args:
        flight_id: an id such as FL-204.
        hotel_id: an id such as HT-18.
        nights: nights in the hotel.
        activity_ids: ids such as AC-3.
    """
    flight = next(f for f in FLIGHTS if f["id"] == flight_id)
    hotel = next(h for h in HOTELS if h["id"] == hotel_id)
    extras = sum(a["usd"] for a in ACTIVITIES if a["id"] in activity_ids)
    return round(flight["usd"] + hotel["usd_per_night"] * nights + extras, 2)


# --------------------------------------------------------------------------
# the tasks, and what a right answer contains
# --------------------------------------------------------------------------

ANALYST = (
    "You are a data analyst. Answer only from what the tools return, never from "
    "memory. Give every figure you were asked for as a plain number."
)
RULES = (
    " Nobody can answer a question and no dates are needed: call your tool now. "
    "Use only ids and prices a tool returned or the notes give; never invent one. "
    "Reply with one line: what you decided, with its ids and prices."
)
#: The five agents of the trip, in order: (name, prompt, tools).
TRIP_AGENTS: list[tuple[str, str, list[Callable[..., Any]]]] = [
    ("flights", "You book flights: the cheapest direct flight." + RULES, [cheapest_direct_flight]),
    ("hotels", "You book hotels: the cheapest hotel rated 4 or more." + RULES, [cheapest_hotel]),
    ("activities", "You plan activities: the two cheapest." + RULES, [cheapest_activities]),
    (
        "budget",
        "You price trips: call the tool with the flight, hotel and activity ids in "
        "the notes and report the total it returns." + RULES,
        [trip_total],
    ),
    (
        "writer",
        (
            "You write the itinerary from the notes: one short paragraph that names "
            "the flight id, the hotel id, both activity ids and the budget agent's "
            "total in US dollars. Change no id and no figure."
        ),
        [],
    ),
]
TRIP_TASK = "Plan three nights in Lisbon for one person, as cheaply as the rules allow."


def _expected() -> dict[str, list[float | str]]:
    rows = customers()
    churned = [r for r in rows if r["churned"]]
    monthly_no_support = [r for r in rows if r["contract"] == "monthly" and not r["tech_support"]]
    flight = json.loads(cheapest_direct_flight("Lisbon"))
    hotel = json.loads(cheapest_hotel("Lisbon", 4.0))
    extras = json.loads(cheapest_activities("Lisbon", 2))
    ids = [a["id"] for a in extras]
    return {
        "revenue": [round(sum(r["monthly_charge"] for r in rows), 2)],
        "support-gap": [
            round(sum(r["monthly_charge"] for r in churned if r["tech_support"]), 2),
            round(sum(r["monthly_charge"] for r in churned if not r["tech_support"]), 2),
        ],
        "two-filters": [round(statistics.fmean(r["tenure_months"] for r in monthly_no_support), 2)],
        "flaky-tool": [round(100.0 * len(churned) / len(rows), 2)],
        "mixed-columns": [
            round(statistics.fmean(json.loads(r["usage"])["gb"] for r in rows), 2),
            float(sum("complaint" in r["note"].lower() for r in rows)),
        ],
        "trip": [flight["id"], hotel["id"], *ids, trip_total(flight["id"], hotel["id"], 3, ids)],
    }


PROMPTS = {
    "revenue": "What is the total monthly revenue across all customers?",
    "support-gap": (
        "How much monthly revenue was lost to churn from customers who had tech "
        "support, and how much from customers who did not? Report both figures."
    ),
    "two-filters": (
        "Among customers on a monthly contract who have no tech support, what is "
        "the average tenure in months?"
    ),
    "flaky-tool": "What percentage of all customers churned?",
    "mixed-columns": (
        "What is the average data usage in GB per customer, and how many "
        "customers' notes mention a complaint?"
    ),
    "trip": TRIP_TASK,
}

_NUMBER = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


def is_correct(answer: str, expected: list[float | str]) -> bool:
    """True when every expected id and number is in the answer.

    A number matches within half a percent, so ``1,234.5`` and ``1234.50``
    are the same answer and a rounding to one decimal is not a failure.
    """
    found = [float(n.replace(",", "")) for n in _NUMBER.findall(answer)]
    for want in expected:
        if isinstance(want, str):
            if want not in answer:
                return False
        elif not any(abs(got - want) <= max(0.005 * abs(want), 0.01) for got in found):
            return False
    return True


# --------------------------------------------------------------------------
# the offline stand-in: plays each task correctly, with no network
# --------------------------------------------------------------------------

PLANS: dict[str, list[tuple[str, dict[str, Any]]]] = {
    "revenue": [("load_customers", {}), ("sum_column", {"column": "monthly_charge"})],
    "support-gap": [
        ("load_customers", {}),
        ("filter_customers", {"column": "churned", "equals": "true"}),
        ("filter_customers", {"column": "tech_support", "equals": "true"}),
        ("sum_column", {"column": "monthly_charge"}),
        ("clear_filters", {}),
        ("filter_customers", {"column": "churned", "equals": "true"}),
        ("filter_customers", {"column": "tech_support", "equals": "false"}),
        ("sum_column", {"column": "monthly_charge"}),
    ],
    "two-filters": [
        ("load_customers", {}),
        ("filter_customers", {"column": "contract", "equals": "monthly"}),
        ("filter_customers", {"column": "tech_support", "equals": "false"}),
        ("mean_column", {"column": "tenure_months"}),
    ],
    "flaky-tool": [("load_customers", {}), ("churn_rate", {})],
    "mixed-columns": [
        ("load_customers", {}),
        ("mean_usage", {"key": "gb"}),
        ("count_notes_mentioning", {"word": "complaint"}),
    ],
}


def _stand_in(plan: Callable[[str], list[tuple[str, dict[str, Any]]]], carry: bool) -> Any:
    """A model that follows a plan, retries a failed call, and answers from the results."""
    from locus.testing import FunctionModel, text, tool_call

    def handler(messages: list[Any], _tools: list[dict[str, Any]]) -> Any:
        role = lambda m: getattr(m.role, "value", m.role)  # noqa: E731
        prompt = next(m.content or "" for m in messages if role(m) == "user")
        results = [m.content or "" for m in messages if role(m) == "tool"]
        done = [r for r in results if not r.startswith("Error")]
        steps = plan(prompt)
        if len(done) < len(steps):
            name, arguments = steps[len(done)]
            return tool_call(name, arguments=arguments, call_id=f"call_{len(results)}")
        return text(" ".join(([prompt] if carry else []) + done))

    return FunctionModel(handler)


def _trip_plan(name: str) -> Callable[[str], list[tuple[str, dict[str, Any]]]]:
    def plan(prompt: str) -> list[tuple[str, dict[str, Any]]]:
        if name == "flights":
            return [("cheapest_direct_flight", {"destination": "Lisbon"})]
        if name == "hotels":
            return [("cheapest_hotel", {"city": "Lisbon", "minimum_rating": 4.0})]
        if name == "activities":
            return [("cheapest_activities", {"city": "Lisbon", "how_many": 2})]
        if name == "budget":
            ids = lambda prefix: list(dict.fromkeys(re.findall(prefix + r"-\d+", prompt)))  # noqa: E731
            return [
                (
                    "trip_total",
                    {
                        "flight_id": ids("FL")[0],
                        "hotel_id": ids("HT")[0],
                        "nights": 3,
                        "activity_ids": ids("AC"),
                    },
                )
            ]
        return []

    return plan


# --------------------------------------------------------------------------
# the framework: everything above is plain Python; this is the Locus part
# --------------------------------------------------------------------------


def _agent(model: Any, prompt: str, functions: list[Callable[..., Any]]) -> Any:
    from locus import Agent, tool

    return Agent(model=model, system_prompt=prompt, tools=[tool(f) for f in functions])


async def run_task(task: str, model: str | None) -> dict[str, Any]:
    """Run one task once; return its answer and what it used."""
    used = {"tokens": 0, "model_calls": 0, "cost_usd": 0.0, "priced": True}

    def account(result: Any) -> str:
        metrics = result.metrics
        used["tokens"] += metrics.total_tokens
        used["model_calls"] += metrics.iterations
        if metrics.cost_usd is None:
            used["priced"] = False
        else:
            used["cost_usd"] += float(metrics.cost_usd)
        return str(result.text or "")

    start = time.perf_counter()
    if task == "trip":
        # Five agents in a chain: each gets the task and the notes of those before it.
        notes: list[str] = []
        answer = ""
        for name, prompt, functions in TRIP_AGENTS:
            brain = model or _stand_in(_trip_plan(name), carry=name == "writer")
            handed = "\n".join([TRIP_TASK, "", "Notes so far:", *(notes or ["(none yet)"])])
            answer = account(await _agent(brain, prompt, functions).arun(handed))
            notes.append(f"- {name}: {answer}")
    else:
        brain = model or _stand_in(lambda _prompt: PLANS[task], carry=False)
        agent = _agent(brain, ANALYST, Workspace().functions())
        answer = account(await agent.arun(PROMPTS[task]))
    return {
        "seconds": time.perf_counter() - start,
        "answer": answer,
        "tokens": used["tokens"],
        "model_calls": used["model_calls"],
        "cost_usd": used["cost_usd"] if used["priced"] else None,
    }


# --------------------------------------------------------------------------


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n", 1)[0])
    ap.add_argument("--model", help="a model string, such as oci:openai.gpt-5.5; real calls")
    ap.add_argument("--runs", type=int, help="runs per task (20 offline, 5 with --model)")
    ap.add_argument("--task", action="append", choices=sorted(PROMPTS), help="only this task")
    ap.add_argument("--json", action="store_true", help="emit JSON instead of a table")
    args = ap.parse_args()

    import locus

    runs = args.runs or (5 if args.model else 20)
    expected = _expected()
    report: dict[str, Any] = {
        "locus_version": locus.__version__,
        "python": sys.version.split()[0],
        "model": args.model or "offline stand-in (no network; token counts are fixtures)",
        "runs_per_task": runs,
        "tasks": {},
    }
    for task in args.task or list(PROMPTS):
        outcomes = [asyncio.run(run_task(task, args.model)) for _ in range(runs)]
        costs = [o["cost_usd"] for o in outcomes]
        report["tasks"][task] = {
            "correct_pct": round(
                100.0 * sum(is_correct(o["answer"], expected[task]) for o in outcomes) / runs, 1
            ),
            "median_seconds": round(statistics.median(o["seconds"] for o in outcomes), 4),
            "mean_tokens": round(statistics.fmean(o["tokens"] for o in outcomes)),
            "mean_model_calls": round(statistics.fmean(o["model_calls"] for o in outcomes), 1),
            "usd_per_1000_runs": (
                None if None in costs else round(1000.0 * statistics.fmean(costs), 2)
            ),
        }

    if args.json:
        print(json.dumps(report, indent=2))
        return 0
    print(f"\nlocus {report['locus_version']} · python {report['python']} · {runs} runs per task")
    print(f"model: {report['model']}\n")
    print(
        f"  {'task':<14} {'correct':>8} {'median':>10} {'tokens':>8} {'calls':>6} {'$/1k runs':>10}"
    )
    print(f"  {'-' * 14} {'-' * 8} {'-' * 10} {'-' * 8} {'-' * 6} {'-' * 10}")
    for task, r in report["tasks"].items():
        cost = "—" if r["usd_per_1000_runs"] is None else f"{r['usd_per_1000_runs']:.2f}"
        print(
            f"  {task:<14} {r['correct_pct']:>7.1f}% {r['median_seconds']:>9.4f}s "
            f"{r['mean_tokens']:>8} {r['mean_model_calls']:>6} {cost:>10}"
        )
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
