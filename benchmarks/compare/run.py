#!/usr/bin/env python3
# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The overhead of eight agent frameworks, with the model held still.

The same three operations in each framework - build an agent with one tool,
run one model turn, run a tool call and the turn after it - with the model
replaced by a scripted double that answers at once, so what is timed is the
framework. Each adapter also asserts the run did what it should: the final
text is the scripted one and the tool ran exactly once.

Every framework runs in its own environment, made by ``uv``, at the newest
release it resolves, so no framework's dependencies meet another's. Locus is
this checkout.

    python benchmarks/compare/run.py                    # all eight, three repeats
    python benchmarks/compare/run.py --only locus --only langgraph
    python benchmarks/compare/run.py --json

A figure is the median of the repeats' medians. Cold import is measured in
fresh processes and covers what a minimal tool-using agent needs from that
framework, since some frameworks import lazily and their top-level module
alone says little.

The Claude Agent SDK runs its loop in a process of its own, which ``query()``
starts for each run, so its double is a scripted Messages API on localhost
and its turns are timed over 30 iterations where the others have 1000. The
same turns in a session kept open are reported beside the table.

This file is maintained by the Locus project, which has a stake in the
outcome. The adapters are short on purpose: read them, and if one does a
framework a disservice, a pull request that fixes it is welcome.
"""

from __future__ import annotations

import argparse
import json
import platform
import shutil
import statistics
import subprocess
import sys
from pathlib import Path
from typing import Any


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

#: name -> (label, packages for uv, the imports a minimal tool-using agent needs)
FRAMEWORKS: dict[str, tuple[str, list[str], str]] = {
    "locus": ("Locus", [str(ROOT)], "from locus import Agent, tool"),
    "langgraph": (
        "LangGraph",
        ["langgraph", "langchain"],
        "from langchain.agents import create_agent; from langchain_core.tools import tool",
    ),
    "openai_agents": (
        "OpenAI Agents SDK",
        ["openai-agents"],
        "from agents import Agent, Runner, function_tool",
    ),
    "pydantic_ai": ("PydanticAI", ["pydantic-ai-slim"], "from pydantic_ai import Agent"),
    "google_adk": (
        "Google ADK",
        ["google-adk"],
        "from google.adk.agents import LlmAgent; from google.adk.runners import InMemoryRunner; "
        "from google.genai import types",
    ),
    "crewai": ("CrewAI", ["crewai"], "from crewai import Agent; from crewai.tools import tool"),
    "anthropic_sdk": (
        "Anthropic SDK tool runner",
        ["anthropic"],
        "from anthropic import Anthropic, beta_tool",
    ),
    "claude_agent_sdk": (
        "Claude Agent SDK",
        ["claude-agent-sdk"],
        "from claude_agent_sdk import ClaudeAgentOptions, create_sdk_mcp_server, query, tool",
    ),
}
TURNS = ("one_turn", "tool_call_plus_turn")
ENV = {
    "PYDANTIC_AI_NO_BANNER": "1",
    "CREWAI_DISABLE_TELEMETRY": "true",
    "OTEL_SDK_DISABLED": "true",
}


def _uv(packages: list[str], *command: str) -> str:
    import os

    with_args = [arg for package in packages for arg in ("--with", package)]
    out = subprocess.run(
        [
            "uv",
            "run",
            "-q",
            "--isolated",
            "--no-project",
            "--python",
            platform.python_version(),
            *with_args,
            *command,
        ],
        capture_output=True,
        text=True,
        check=True,
        cwd=HERE,
        env={**os.environ, **ENV},
    )
    return out.stdout


def _import_ms(packages: list[str], imports: str) -> float:
    # One environment, seven fresh interpreters inside it: the first compiles
    # the bytecode, and the median is of processes that found it compiled.
    child = f"import time; t=time.perf_counter(); {imports}; print((time.perf_counter()-t)*1000)"
    driver = (
        "import statistics, subprocess, sys\n"
        f"child = {child!r}\n"
        "run = lambda: float(subprocess.run([sys.executable, '-c', child], capture_output=True, "
        "text=True, check=True).stdout.strip().splitlines()[-1])\n"
        "run()\n"
        "print(statistics.median(run() for _ in range(7)))\n"
    )
    return round(float(_uv(packages, "python", "-c", driver).strip().splitlines()[-1]), 1)


def _result(output: str) -> dict[str, Any]:
    # A framework may print around the adapter's line (CrewAI draws panels).
    lines = [line for line in output.splitlines() if line.startswith('{"framework"')]
    if not lines:
        raise RuntimeError(f"the adapter printed no result:\n{output[-2000:]}")
    found: dict[str, Any] = json.loads(lines[-1])
    return found


def run(name: str, repeats: int) -> dict[str, object]:
    _label, packages, imports = FRAMEWORKS[name]
    runs = [_result(_uv(packages, "python", f"adapter_{name}.py")) for _ in range(repeats)]
    result: dict[str, object] = {
        "version": runs[0]["version"],
        "import_ms": _import_ms(packages, imports),
    }
    for key in ("construct_1_tool", *TURNS):
        result[key] = round(statistics.median(r[key]["median_ms"] for r in runs), 3)
    if "session_kept_open" in runs[0]:
        result["session_kept_open"] = {
            key: round(statistics.median(r["session_kept_open"][key]["median_ms"] for r in runs), 3)
            for key in TURNS
        }
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n", 1)[0])
    ap.add_argument(
        "--only", action="append", choices=sorted(FRAMEWORKS), help="only this framework"
    )
    ap.add_argument("--repeats", type=int, default=3, help="runs of each adapter (default 3)")
    ap.add_argument("--json", action="store_true", help="emit JSON instead of a table")
    args = ap.parse_args()
    if shutil.which("uv") is None:
        print(
            "this needs uv (https://docs.astral.sh/uv/) to give each framework its own environment"
        )
        return 2

    results = {name: run(name, args.repeats) for name in args.only or list(FRAMEWORKS)}
    if args.json:
        about = {
            "python": platform.python_version(),
            "machine": f"{platform.system()} {platform.machine()}",
        }
        print(json.dumps({**about, "repeats": args.repeats, "frameworks": results}, indent=2))
        return 0
    print(
        f"\npython {platform.python_version()} · {platform.system()} {platform.machine()} · "
        f"median of {args.repeats} runs · model replaced by a scripted double\n"
    )
    print(
        "| framework | version | cold import | build agent, 1 tool | one model turn | tool call + turn |"
    )
    print("| --- | --- | ---: | ---: | ---: | ---: |")
    for name, r in sorted(results.items(), key=lambda row: float(str(row[1]["one_turn"]))):
        print(
            f"| {FRAMEWORKS[name][0]} | {r['version']} | {r['import_ms']} ms | {r['construct_1_tool']} ms "
            f"| {r['one_turn']} ms | {r['tool_call_plus_turn']} ms |"
        )
    for name, r in results.items():
        if isinstance(kept := r.get("session_kept_open"), dict):
            print(
                f"\n{FRAMEWORKS[name][0]} with one session kept open: one model turn "
                f"{kept['one_turn']} ms, tool call + turn {kept['tool_call_plus_turn']} ms."
            )
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
