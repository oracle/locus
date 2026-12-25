# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``/login`` and ``/logout``: the menu, the sign-in chosen from it, and what is signed in."""

from __future__ import annotations

from dataclasses import replace

from locus_code.engine import connections
from locus_code.engine.connections import (
    API_ANTHROPIC,
    API_OPENAI,
    CUSTOM,
    HOW_DEDICATED,
    HOW_OCI,
    Connection,
)
from locus_code.engine.login.base import CANCELLED, KEY_TRIES, Option, Outcome, Prompter
from locus_code.engine.login.dedicated import _login_dedicated
from locus_code.engine.login.key import _login_key
from locus_code.engine.login.oci import _login_oci


def menu(stored: dict[str, Connection] | None = None, *, every: bool = False) -> list[Option]:
    """The providers offered: the usual ones, or with ``every`` all of them."""
    held = connections.load() if stored is None else stored
    catalog = connections.providers()
    shown = catalog if every else catalog[: connections.USUAL]
    return [
        Option(
            spec.label,
            spec.about + (" · connected" if spec.id in held else ""),
            spec.id,
        )
        for spec in shown
    ]


async def login(
    prompter: Prompter,
    *,
    provider: str = "",
    name: str = "",
    url: str = "",
    api: str = "",
    model: str = "",
    key: str | None = None,
    verify: bool = True,
    every: bool = False,
) -> Outcome:
    """Connect a provider, asking for whatever was not given. Never raises."""
    spec = connections.provider(provider) if provider else None
    if provider and spec is None:
        known = ", ".join(s.id for s in connections.providers())
        return Outcome(None, f"There is no provider called {provider!r}. Known: {known}.")
    if spec is None and url:
        spec = CUSTOM
    for _ in range(KEY_TRIES):
        if spec is not None:
            break
        picked = await prompter.choose(
            "Which provider do you want to connect? Others can be typed by name.",
            menu(every=every),
            header="Sign in",
        )
        if picked is None:
            return CANCELLED
        spec = connections.provider(picked)
        if spec is None:
            await prompter.say(
                f"There is no provider called {picked!r}. Type one of: "
                + ", ".join(s.id for s in connections.providers())
                + ".",
                problem=True,
            )
    if spec is None:
        return CANCELLED
    if api and api not in (API_OPENAI, API_ANTHROPIC):
        return Outcome(None, f"--api is {API_OPENAI} or {API_ANTHROPIC}, not {api!r}.")
    try:
        if spec.how == HOW_OCI:
            return await _login_oci(prompter, model=model)
        if spec.how == HOW_DEDICATED:
            return await _login_dedicated(prompter, model=model)
        return await _login_key(
            prompter, spec, name=name, url=url, api=api, model=model, key=key, verify=verify
        )
    except (OSError, ValueError) as exc:
        return Outcome(None, f"The sign-in could not be stored: {exc}")


def logout(name: str) -> str:
    """Forget a stored connection. The sentence that says what happened."""
    target = connections.get(name)
    if target is None:
        spec = connections.provider(name)
        target = connections.get(spec.id) if spec is not None else None
    if target is None:
        stored = ", ".join(sorted(connections.load())) or "none"
        return f"There is no stored sign-in called {name!r}. Stored: {stored}."
    connections.remove(target.name)
    return f"Signed out of {target.label}: its stored sign-in was removed.{_still_set(target)}"


def _still_set(target: connections.Connection) -> str:
    """What a sign-out says about a key for the provider that the environment still holds.

    Nothing here tries the key, so nothing here says that it works.
    """
    if variable := connections.refused_in_environment(target):
        return (
            f" {variable} is still set in this shell, and {target.label} did not accept it at "
            "the last sign-in: correct it, or sign in again."
        )
    if variable := connections.key_in_environment(replace(target, api_key="x")):
        return f" {variable} is still set in this shell, and sessions go on using it."
    return ""


def summary(rows: list[connections.Signed]) -> list[str]:
    """The status list as lines for a terminal or a notice."""
    if not rows:
        return ["Not signed in to any provider yet."]
    how = {
        "stored": "signed in",
        "environment": "from the environment",
        "settings": "from the settings file",
    }
    return [
        f"{row.label} ({row.name}): {how.get(row.source, row.source)}"
        + (f", {row.detail}" if row.detail else "")
        for row in rows
    ]
