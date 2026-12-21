# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Signing in with a key, or to an endpoint the person describes."""

from __future__ import annotations

import asyncio
from urllib.parse import urlparse

from locus_code.engine import connections
from locus_code.engine.connections import (
    API_ANTHROPIC,
    API_OPENAI,
    CUSTOM,
    HOW_ENDPOINT,
    Connection,
    Provider,
)
from locus_code.engine.login.base import (
    _NO_KEY,
    CANCELLED,
    KEY_TRIES,
    OFFERED_MODELS,
    Checked,
    Option,
    Outcome,
    Prompter,
)
from locus_code.engine.login.checking import (
    check,
    is_local,
    normal_url,
    offered_models,
    suggested_name,
)


async def _pick_model(prompter: Prompter, listed: list[str]) -> str | None:
    """The model a connection starts on: one of ``listed``, or an id the person types."""
    if listed:
        picked = await prompter.choose(
            "Which model should sessions on it start with? Any other id can be typed.",
            [Option(name) for name in listed[:OFFERED_MODELS]],
            header="Model",
        )
    else:
        picked = await prompter.text(
            "Which model should sessions on it start with?", header="Model"
        )
    return picked.strip() if picked is not None else None


async def _ask_key(prompter: Prompter, spec: Provider, label: str) -> str | None:
    where = f" Keys are made at {spec.key_page}." if spec.key_page else ""
    optional = [Option("No key", "It does not ask for one", _NO_KEY)] if not spec.needs_key else []
    typed = await prompter.text(
        f"Paste the API key for {label}. It is not shown and is stored on this machine only."
        f"{where}",
        header="API key",
        secret=True,
        options=optional,
    )
    if typed is None:
        return None
    return "" if typed == _NO_KEY else typed.strip()


async def _login_key(
    prompter: Prompter,
    spec: Provider,
    *,
    name: str,
    url: str,
    api: str,
    model: str,
    key: str | None,
    verify: bool,
) -> Outcome:
    custom = spec.id == CUSTOM.id
    base = spec.base_url
    if url or spec.how == HOW_ENDPOINT:
        typed: str | None = url
        while True:
            if not typed:
                typed = await prompter.text(
                    "The endpoint's address, for example https://gateway.example.com/v1",
                    header="URL",
                )
                if typed is None:
                    return CANCELLED
            base, problem = normal_url(typed)
            if not problem:
                break
            if url:
                return Outcome(None, problem)
            await prompter.say(problem, problem=True)
            typed = None
    speaks = spec.api
    if custom:
        speaks = api
        if not speaks:
            picked = await prompter.choose(
                "Which API does it speak?",
                [
                    Option("OpenAI-compatible", "Most gateways and local servers", API_OPENAI),
                    Option("Anthropic", "The Anthropic Messages API", API_ANTHROPIC),
                ],
                header="API",
            )
            if picked is None:
                return CANCELLED
            speaks = picked if picked in (API_OPENAI, API_ANTHROPIC) else API_OPENAI
    label = urlparse(base).netloc if custom else spec.label

    checked = Checked(None, "it was not tried")
    given = key
    for attempt in range(KEY_TRIES):
        secret = given if given is not None else await _ask_key(prompter, spec, label)
        if secret is None:
            return CANCELLED
        if not secret and spec.needs_key:
            if given is not None:
                return Outcome(None, f"{spec.label} needs an API key, and none was given.")
            await prompter.say("An API key is needed here.", problem=True)
            continue
        if secret and base.startswith("http://") and not is_local(base):
            go_on = await prompter.choose(
                f"{base} is not HTTPS: the key would travel unprotected. Use it anyway?",
                [Option("Cancel", "Store nothing", "no"), Option("Use it anyway", "", "yes")],
                header="Not HTTPS",
            )
            if go_on != "yes":
                return CANCELLED
        if not verify:
            break
        checked = await asyncio.to_thread(check, speaks, base, secret)
        if checked.ok is not False:
            break
        if given is not None or attempt + 1 == KEY_TRIES:
            return Outcome(None, f"{label} did not accept the key. Nothing was stored.")
        await prompter.say(f"{label} did not accept that key. Try again.", problem=True)
    else:
        return Outcome(None, "No key was given. Nothing was stored.")

    if verify and checked.ok is None:
        keep = await prompter.choose(
            f"The key could not be tried: {checked.detail}. Store it anyway?",
            [Option("Store it", "Use it as it is", "yes"), Option("Cancel", "Store nothing", "no")],
            header="Not checked",
        )
        if keep != "yes":
            return CANCELLED

    called = name or spec.id
    if custom:
        while True:
            if not name:
                proposed = suggested_name(base)
                picked = await prompter.text(
                    "A short name for this connection. Its models are written name:model.",
                    header="Name",
                    options=[Option(proposed, f"Models are written {proposed}:model")],
                )
                if picked is None:
                    return CANCELLED
                called = picked.strip().lower()
            wrong = connections.valid_name(called)
            if not wrong and connections.provider(called) not in (None, CUSTOM):
                wrong = f"{called} is the name of a provider. Choose another."
            if not wrong:
                break
            if name:
                return Outcome(None, wrong)
            await prompter.say(wrong, problem=True)

    start: str | None = model or spec.default_model
    if not start:
        start = await _pick_model(prompter, offered_models(checked.models))
        if start is None:
            return CANCELLED
    made = Connection(
        name=called,
        provider=spec.id,
        api=speaks,
        api_key=secret,
        base_url=base if (custom or base != spec.base_url) else "",
        models=checked.models,
        default_model=start,
    )
    connections.save(made)
    tried = "" if checked.ok else " The key was stored without being tried."
    variable = connections.key_in_environment(made)
    shadowed = (
        f" {variable} is set in this shell and is used instead of the stored key until it is unset."
        if variable
        else ""
    )
    return Outcome(made, f"Connected {made.label}.{tried}{shadowed}")
