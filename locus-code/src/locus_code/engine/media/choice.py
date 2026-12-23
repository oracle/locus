# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Which provider makes a kind of media: read from the settings, or the first one signed in to."""

from __future__ import annotations

import contextlib
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from locus_code.engine import media_wire as wire
from locus_code.engine.media.base import (
    _CALLED,
    _HOSTS,
    COMPATIBLE,
    KINDS,
    ORDER,
    PROVIDERS,
    SETTING,
    SPEECH,
    KeyFor,
    Settings,
    Signed,
)
from locus_code.engine.media_wire import MediaError, Route

if TYPE_CHECKING:
    pass


def _kin(name: str, base_url: str) -> str:
    """The provider in the table that ``name`` is, or ``""`` for another endpoint."""
    host = urlsplit(base_url).hostname or ""
    for ending, provider in _HOSTS:
        if host == ending or host.endswith("." + ending):
            return provider
    return name if name in PROVIDERS and not host else ""


def _way(kin: str, kind: str, model: str) -> str:
    if kin == "openai" and kind == SPEECH:
        # The audio chat models speak through a chat; the others have a path of their own.
        return wire.CHAT_AUDIO if model.startswith("gpt-audio") else wire.SPEECH
    if kin:
        offer = PROVIDERS[kin].offers.get(kind)
        return offer.way if offer else ""
    return COMPATIBLE.get(kind, "")


def _read(settings: Settings) -> Mapping[str, Any]:
    found = settings() if callable(settings) else settings
    return found if isinstance(found, Mapping) else {}


def _route(kind: str, name: str, model: str, key_for: KeyFor) -> Route | None:
    """The route for ``kind`` through ``name``, or ``None`` when it is not signed in."""
    found = key_for(name)
    if found is None:
        return None
    signed = found if isinstance(found, Signed) else Signed(*found)
    key, base_url = signed.key, signed.base_url
    kin = _kin(name, base_url)
    usual = PROVIDERS[kin] if kin else None
    offer = usual.offers.get(kind) if usual else None
    model = model or (offer.model if offer else "")
    way = _way(kin, kind, model)
    if not way:
        raise MediaError(f"{usual.label if usual else name} does not make {_CALLED[kind]} here")
    if not model:
        raise MediaError(
            f"the {SETTING}.{kind} setting names {name} and no model: write it as "
            f'"{name}:<model>", with a model of that endpoint that makes {_CALLED[kind]}'
        )
    address = base_url or (usual.base_url if usual else "")
    if not address:
        raise MediaError(f"{name} has no address to send a request to")
    # Whoever looks up the sign-ins also knows which models the machine's
    # administrator allows: a media model is a model.
    permitted = getattr(key_for, "allowed", None)
    if permitted is not None and not permitted(f"{name}:{model}"):
        raise MediaError(
            f"{name}:{model} is not among the models your administrator allows on this machine"
        )
    return Route(name, way, model, key, address, usual.label if usual else name, signed.auth)


def choices(kind: str, settings: Settings, key_for: KeyFor) -> list[Route]:
    """Everybody who may be asked for ``kind``, the first choice first.

    The one the setting names, and nobody else. With no setting, each provider
    signed in that makes it, in :data:`ORDER`: the next one is asked when the
    one before cannot serve the request. Raises when the setting names
    something that cannot be used, or when nobody signed in can be used and
    one of them says why.
    """
    wanted = _read(settings).get(kind)
    if isinstance(wanted, str) and wanted.strip():
        name, _, model = wanted.strip().partition(":")
        route = _route(kind, name.strip(), model.strip(), key_for)
        if route is None:
            raise MediaError(
                f"the {SETTING}.{kind} setting names {name.strip()}, which is not signed in: "
                f"sign in with /login, or change the setting"
            )
        return [route]
    found: list[Route] = []
    problems: list[MediaError] = []
    for name in ORDER:
        if kind not in PROVIDERS[name].offers:
            continue
        try:
            route = _route(kind, name, "", key_for)
        except MediaError as exc:
            problems.append(exc)
            continue
        if route is not None:
            found.append(route)
    if not found and problems:
        raise problems[0]
    return found


def choose(kind: str, settings: Settings, key_for: KeyFor) -> Route | None:
    """Who makes ``kind``: the setting, else the first provider signed in that can.

    ``None`` when nobody can. Raises when the setting names something that
    cannot be used.
    """
    found = choices(kind, settings, key_for)
    return found[0] if found else None


def missing(kind: str) -> str:
    """What to do when nobody signed in makes ``kind``."""
    who = [PROVIDERS[name].label for name in ORDER if kind in PROVIDERS[name].offers]
    return (
        f"Nobody signed in makes {_CALLED[kind]}. Sign in to {_any_of(who)} with /login, or "
        f"name an endpoint and a model in the {SETTING} setting "
        f'("{SETTING}": {{"{kind}": "name:model"}}).'
    )


def _any_of(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]


def routes(settings: Settings, key_for: KeyFor) -> dict[str, Route]:
    """The kinds that can be made now, and who makes each."""
    found: dict[str, Route] = {}
    for kind in KINDS:
        with contextlib.suppress(MediaError):
            route = choose(kind, settings, key_for)
            if route is not None:
                found[kind] = route
    return found


def available(settings: Settings, key_for: KeyFor) -> list[str]:
    """One line for each kind: who makes it, or what to sign in to."""
    lines: list[str] = []
    for kind in KINDS:
        try:
            route = choose(kind, settings, key_for)
        except MediaError as exc:
            lines.append(f"{_CALLED[kind].capitalize()}: not available: {exc}.")
            continue
        said = f"made by {route.label}" if route else "not available. " + missing(kind)
        lines.append(f"{_CALLED[kind].capitalize()}: {said}")
    return lines
