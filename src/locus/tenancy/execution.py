# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Run the same work in several tenancies: at once, or one after another."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import Any, Literal

from locus.tenancy.context import activate, current_tenancy
from locus.tenancy.errors import TenancyError, TenancyMismatchError
from locus.tenancy.tenancy import Tenancy


__all__ = ["TenancyResult", "TenancyResults", "TenancyRunError", "across_tenancies"]


class TenancyRunError(TenancyError):
    """One or more tenancies failed. ``results`` holds every outcome."""

    def __init__(self, results: TenancyResults) -> None:
        self.results = results
        names = ", ".join(r.tenancy.name for r in results.failed)
        super().__init__(f"work failed in: {names}")


@dataclass(frozen=True)
class TenancyResult:
    """What the work did in one tenancy.

    ``status`` is ``"ok"`` (``value`` holds what the work returned),
    ``"failed"`` (``error`` holds what it raised) or ``"skipped"`` (it was
    not run, or was cancelled, because an earlier tenancy failed).
    """

    tenancy: Tenancy
    status: Literal["ok", "failed", "skipped"]
    value: Any = None
    error: BaseException | None = None
    seconds: float = 0.0

    @property
    def ok(self) -> bool:
        return self.status == "ok"


class TenancyResults:
    """One :class:`TenancyResult` per tenancy, in the order the tenancies were given."""

    def __init__(self, results: Iterable[TenancyResult]) -> None:
        self._results = tuple(results)

    def __iter__(self) -> Iterator[TenancyResult]:
        return iter(self._results)

    def __len__(self) -> int:
        return len(self._results)

    def __getitem__(self, tenancy: str | Tenancy) -> TenancyResult:
        name = tenancy.name if isinstance(tenancy, Tenancy) else tenancy
        for result in self._results:
            if result.tenancy.name == name:
                return result
        raise KeyError(name)

    @property
    def ok(self) -> tuple[TenancyResult, ...]:
        return tuple(r for r in self._results if r.status == "ok")

    @property
    def failed(self) -> tuple[TenancyResult, ...]:
        return tuple(r for r in self._results if r.status == "failed")

    @property
    def skipped(self) -> tuple[TenancyResult, ...]:
        return tuple(r for r in self._results if r.status == "skipped")

    def values(self) -> dict[str, Any]:
        """``{tenancy name: value}`` for the tenancies that succeeded."""
        return {r.tenancy.name: r.value for r in self.ok}

    def raise_for_failures(self) -> TenancyResults:
        """Raise :class:`TenancyRunError` when any tenancy failed; else return ``self``."""
        if self.failed:
            raise TenancyRunError(self)
        return self


async def _run_one(work: Callable[[Tenancy], Awaitable[Any]], tenancy: Tenancy) -> TenancyResult:
    started = time.perf_counter()
    try:
        with activate(tenancy):
            value = await work(tenancy)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 — the outcome of one tenancy is data for the caller
        return TenancyResult(tenancy, "failed", error=exc, seconds=time.perf_counter() - started)
    return TenancyResult(tenancy, "ok", value=value, seconds=time.perf_counter() - started)


async def across_tenancies(
    work: Callable[[Tenancy], Awaitable[Any]],
    tenancies: Iterable[Tenancy],
    *,
    mode: Literal["parallel", "sequential"] = "parallel",
    max_concurrency: int | None = None,
    on_error: Literal["collect", "stop"] = "collect",
) -> TenancyResults:
    """Run ``work(tenancy)`` once per tenancy, each call inside its own tenancy.

    Args:
        work: An async callable taking the tenancy. Inside it,
            :func:`~locus.tenancy.current_tenancy` is that tenancy, and a
            resource built for another tenancy refuses to be used.
        tenancies: The tenancies, in the order results are returned (and, in
            ``sequential`` mode, the order they run).
        mode: ``parallel`` runs them at once; ``sequential`` one after another.
        max_concurrency: The most tenancies at once in ``parallel`` mode.
        on_error: ``collect`` runs every tenancy and records failures.
            ``stop`` ends at the first failure: the tenancies not yet run (or
            still running, in ``parallel`` mode) are recorded as skipped.

    A failure in one tenancy never raises here; it is that tenancy's
    :class:`TenancyResult`. Only what ``work`` returns crosses back to the
    caller. Calling this while a tenancy is active raises
    :class:`TenancyMismatchError`: the caller that works across tenancies
    stands outside all of them.
    """
    targets = list(tenancies)
    names = [t.name for t in targets]
    if len(set(names)) != len(names):
        raise ValueError("a tenancy may be given once")
    if mode not in ("parallel", "sequential"):
        raise ValueError(f"mode must be parallel or sequential (got {mode!r})")
    if on_error not in ("collect", "stop"):
        raise ValueError(f"on_error must be collect or stop (got {on_error!r})")
    if max_concurrency is not None and max_concurrency < 1:
        raise ValueError("max_concurrency must be at least 1")
    active = current_tenancy()
    if active is not None:
        raise TenancyMismatchError(
            f"work across tenancies cannot start inside tenancy {active.name!r}"
        )

    if mode == "sequential":
        results: list[TenancyResult] = []
        stopped = False
        for tenancy in targets:
            if stopped:
                results.append(TenancyResult(tenancy, "skipped"))
                continue
            result = await _run_one(work, tenancy)
            results.append(result)
            stopped = on_error == "stop" and not result.ok
        return TenancyResults(results)

    gate = asyncio.Semaphore(max_concurrency) if max_concurrency else None

    async def gated(tenancy: Tenancy) -> TenancyResult:
        if gate is None:
            return await _run_one(work, tenancy)
        async with gate:
            return await _run_one(work, tenancy)

    tasks = [asyncio.ensure_future(gated(t)) for t in targets]
    try:
        if on_error == "stop":
            pending = set(tasks)
            while pending:
                done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                if any(not t.cancelled() and not t.result().ok for t in done):
                    for task in pending:
                        task.cancel()
                    await asyncio.gather(*pending, return_exceptions=True)
                    break
        else:
            await asyncio.gather(*tasks)
    except asyncio.CancelledError:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise
    return TenancyResults(
        TenancyResult(tenancy, "skipped") if task.cancelled() else task.result()
        for tenancy, task in zip(targets, tasks, strict=True)
    )
