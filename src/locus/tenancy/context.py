# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The tenancy a unit of work is running in, and the guard that keeps resources in it.

One context variable. ``asyncio`` tasks and the SDK's executor threads copy
the context, so the active tenancy follows the work into tools, subagents
and fan-out without being passed along.
"""

from __future__ import annotations

import functools
import inspect
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any

from locus.tenancy.errors import TenancyMismatchError


if TYPE_CHECKING:
    from locus.tenancy.tenancy import Tenancy

__all__ = ["activate", "bind_to_tenancy", "check_active", "current_tenancy", "tenancy_of"]

_ACTIVE: ContextVar[Tenancy | None] = ContextVar("locus_tenancy", default=None)

#: The attribute a bound class carries: the name of the tenancy it was built for.
_STAMP = "__locus_tenancy__"


def current_tenancy() -> Tenancy | None:
    """The tenancy this unit of work is running in, or ``None`` outside any."""
    return _ACTIVE.get()


@contextmanager
def activate(tenancy: Tenancy) -> Iterator[Tenancy]:
    """Run the block in ``tenancy``.

    Entering a tenancy while a different one is active raises
    :class:`TenancyMismatchError`: work does not move between tenancies
    mid-run. Entering the one already active is allowed.
    """
    active = _ACTIVE.get()
    if active is not None and active.name != tenancy.name:
        raise TenancyMismatchError(
            f"tenancy {tenancy.name!r} cannot be entered while {active.name!r} is active"
        )
    token = _ACTIVE.set(tenancy)
    try:
        yield tenancy
    finally:
        _ACTIVE.reset(token)


def check_active(name: str, what: str = "resource") -> None:
    """Raise when a tenancy other than ``name`` is active.

    With no active tenancy the check passes: code that works in one tenancy
    and never activates it is unaffected.
    """
    active = _ACTIVE.get()
    if active is not None and active.name != name:
        raise TenancyMismatchError(
            f"this {what} belongs to tenancy {name!r} and cannot be used while "
            f"{active.name!r} is active"
        )


def tenancy_of(resource: object) -> str | None:
    """The name of the tenancy ``resource`` was built for, or ``None``."""
    value = getattr(type(resource), _STAMP, None)
    return value if isinstance(value, str) else None


@functools.cache
def bind_to_tenancy(cls: type, name: str, methods: tuple[str, ...]) -> type:
    """A subclass of ``cls`` whose ``methods`` first check the active tenancy.

    The subclass keeps the name of ``cls`` and is cached per ``(cls, name,
    methods)``, so two resources of one tenancy share a class. The check runs
    before the method does any work, so a mismatch never reaches the network.
    """
    what = cls.__name__
    namespace: dict[str, Any] = {_STAMP: name, "__module__": cls.__module__, "__qualname__": what}
    for method in methods:
        original = getattr(cls, method)

        if inspect.iscoroutinefunction(original):

            async def guarded(
                self: Any, *args: Any, __original: Any = original, **kwargs: Any
            ) -> Any:
                check_active(name, what)
                return await __original(self, *args, **kwargs)

        else:

            def guarded(  # type: ignore[misc]
                self: Any, *args: Any, __original: Any = original, **kwargs: Any
            ) -> Any:
                check_active(name, what)
                return __original(self, *args, **kwargs)

        namespace[method] = functools.wraps(original)(guarded)
    return type(what, (cls,), namespace)
