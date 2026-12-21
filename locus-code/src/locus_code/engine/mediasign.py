# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Who signs a media request: a session's sign-ins, as ``media.py`` needs them.

``media.py`` makes pictures, speech and video through a provider the person
is signed in to, and never reads a stored sign-in itself. It is handed a
function that answers, for one provider name, with a key and an address or
with what signs a request. This module is that function, over the same
sign-ins the session's models use: a stored one (``/login``), a key in the
provider's own environment variable, or an Oracle Cloud profile.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from typing import Any

from locus_code.engine import connections, media, models
from locus_code.engine.settings import Settings

log = logging.getLogger("locus_code.mediasign")


def _oci(
    name: str, settings: Settings, cache: dict[tuple[Any, ...], media.Signed]
) -> media.Signed | None:
    """What signs a request to OCI Generative AI, built once for each way of signing in."""
    try:
        from locus.models.providers.oci import openai_compat as oc

        given = models.provider_kwargs(f"{name}:media", settings)
        profile, auth_type = oc.resolve_profile_auth(given.get("profile"), given.get("auth_type"))
        if (profile is None) == (auth_type is None):
            return None
        config_file = str(given.get("config_file") or "~/.oci/config")
        region = str(given.get("region") or oc.DEFAULT_OCI_GENAI_REGION)
        base_url = str(given.get("base_url") or oc.build_oci_openai_base_url(region))
        compartment = oc.resolve_oci_compartment(
            given.get("compartment_id"), profile=profile, config_file=config_file
        )
        key = (profile, auth_type, compartment, config_file, base_url)
        if key not in cache:
            auth = oc.build_oci_request_auth(
                profile=profile,
                auth_type=auth_type,
                compartment_id=compartment,
                config_file=config_file,
            )
            cache[key] = media.Signed(base_url=base_url, auth=auth)
        return cache[key]
    except Exception as exc:
        # Not signed in, or signed in in a way this cannot follow: the media
        # tools are then not offered for OCI, which is the truth.
        log.debug("no OCI sign-in for media: %s", type(exc).__name__)
        return None


def key_for(settings: Callable[[], Settings]) -> media.KeyFor:
    """``key_for(name)`` over the sign-ins of the session whose settings these are."""
    cache: dict[tuple[Any, ...], media.Signed] = {}

    def answer(name: str) -> media.Signed | None:
        now = settings()
        offered = {row.name for row in connections.status(now)}
        if name not in offered:
            return None
        stored = connections.get(name)
        spec = connections.provider(stored.provider if stored is not None else name)
        api = stored.api if stored is not None else (spec.api if spec is not None else "")
        if api == connections.API_ANTHROPIC:
            return None  # Claude makes no pictures, speech or video
        if api == connections.API_OCI:
            return _oci(name, now, cache)
        usual = spec.base_url if spec is not None else ""
        if stored is None:
            # Signed in by the provider's own environment variable.
            variable = spec.key_env if spec is not None else ""
            key = os.environ.get(variable, "") if variable else ""
            return media.Signed(key) if key else None
        variable = connections.key_in_environment(stored)
        key = os.environ.get(variable, "") if variable else stored.api_key
        if not key and (spec is None or spec.needs_key) and stored.provider != "custom":
            return None
        # The provider's usual address is media.py's to know: its media
        # endpoints are not always under the address its chat models use.
        elsewhere = stored.base_url if stored.base_url and stored.base_url != usual else ""
        return media.Signed(key, elsewhere)

    def allowed(model: str) -> bool:
        return models.allowed(model, settings())

    # Read by media._route: the administrator's list of models holds for media too.
    answer.allowed = allowed  # type: ignore[attr-defined]
    return answer
