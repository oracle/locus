# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""What every adapter shares: the timing, and the one line each prints.

The method is ``framework_overhead.py``'s: warm up, collect, time each
iteration, report the median so one GC pause is not the headline.
"""

from __future__ import annotations

import gc
import json
import statistics
import time
from collections.abc import Callable
from typing import Any


def measure(fn: Callable[[], Any], iterations: int, warmup: int = 50) -> dict[str, float]:
    """Median and 95th percentile of ``fn``, in milliseconds."""
    for _ in range(warmup):
        fn()
    gc.collect()
    samples = []
    for _ in range(iterations):
        start = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - start) * 1000.0)
    samples.sort()
    return {
        "median_ms": round(statistics.median(samples), 4),
        "p95_ms": round(samples[int(len(samples) * 0.95) - 1], 4),
    }


def report(
    name: str,
    version: str,
    _module: str,
    construct: Callable[[], Any],
    one_turn: Callable[[], Any],
    tool_turn: Callable[[], Any],
    n: int = 1000,
) -> None:
    """Time the three operations and print them as one JSON line, the last line."""
    print(
        json.dumps(
            {
                "framework": name,
                "version": version,
                "construct_1_tool": measure(construct, 2 * n),
                "one_turn": measure(one_turn, n),
                "tool_call_plus_turn": measure(tool_turn, n),
            }
        )
    )
