# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Dedicated AI Clusters of OCI Generative AI: their endpoints, read from Oracle Cloud.

A cluster hosts a model for one tenancy, and the model is reached through an
endpoint: an OCID that starts ``ocid1.generativeaiendpoint.`` and names the
region the endpoint is in. A request to it also names the compartment the
endpoint is in.

What is here only reads. The endpoints a sign-in can see are found with the
search service, across compartments, so nobody has to know which compartment
a cluster was made in; each one's model is then looked up. Nothing here makes,
changes or removes a cluster or an endpoint.

How an endpoint is asked is in :mod:`locus_code.engine.endpoint_model`.
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

#: How the OCID of an endpoint starts.
OCID = "ocid1.generativeaiendpoint."
#: The state of an endpoint that answers.
ACTIVE = "ACTIVE"

#: Endpoints a sign-in keeps, and looks up the model of. Any other is reached by its OCID.
KEPT = 12
#: Endpoints read from one search.
_PAGE = 100
#: Seconds to connect to Oracle Cloud, and to wait for an answer.
_TIMEOUT = (10.0, 15.0)
_LOOKUPS = 6

#: Regions whose OCIDs carry a short key where the others carry the region's name.
_REGION_KEYS = {
    "iad": "us-ashburn-1",
    "phx": "us-phoenix-1",
    "fra": "eu-frankfurt-1",
    "lhr": "uk-london-1",
}
_REGION = re.compile(r"^[a-z]{2,4}(?:-[a-z]+)+-\d+$")

_QUERY = "query GenerativeAiEndpoint resources"
_IMPORTED = "ocid1.generativeaiimportedmodel."
_NOT_NAME = re.compile(r"[^a-z0-9._-]+")
NAME_CHARS = 48


class ReadError(Exception):
    """Oracle Cloud could not be read. The message is for the person."""


@dataclass(frozen=True)
class Found:
    """An endpoint as Oracle Cloud describes it."""

    id: str
    #: The name it was given, which need not be unique or fit a model string.
    name: str = ""
    state: str = ""
    compartment: str = ""
    #: The model it serves, as the service names it; empty when that was not read.
    model: str = ""


def is_endpoint(text: str) -> bool:
    """Whether ``text`` is the OCID of a Dedicated AI Cluster endpoint."""
    return text.strip().lower().startswith(OCID)


def region_of(ocid: str) -> str:
    """The region an endpoint is in, read from its OCID; ``""`` when it does not say."""
    parts = ocid.strip().lower().split(".")
    if len(parts) < 5:
        return ""
    region = _REGION_KEYS.get(parts[3], parts[3])
    return region if _REGION.match(region) else ""


def named(found: list[Found]) -> dict[str, Found]:
    """A name for each endpoint to write its model with, in the order given.

    The name it has in Oracle Cloud, in lower case and without what a model
    string cannot hold. Two with the same name are told apart by the end of
    their OCIDs.
    """
    taken: dict[str, Found] = {}
    for item in found:
        base = _NOT_NAME.sub("-", item.name.strip().lower()).strip("-._")[:NAME_CHARS]
        base = base or "endpoint"
        name, tail = base, item.id.strip().lower()[-4:]
        if name in taken or is_endpoint(name) or not item.name.strip():
            name = f"{base}-{tail}"
        number = 2
        while name in taken:
            name, number = f"{base}-{tail}-{number}", number + 1
        taken[name] = item
    return taken


def _why(exc: BaseException) -> str:
    """What went wrong with a request to Oracle Cloud, without the request."""
    status = getattr(exc, "status", None)
    if status == 401:
        return "Oracle Cloud did not accept the sign-in: the session may have expired"
    if status == 404:
        return "it was not found, or this sign-in may not look at it"
    if isinstance(status, int) and status > 0:
        code = str(getattr(exc, "code", "") or "").strip()
        return f"Oracle Cloud answered {status}" + (f" ({code})" if code else "")
    said = str(exc).strip().splitlines()
    return (said[0][:200] if said else "") or type(exc).__name__


def _signed(config_file: Path, profile: str, region: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """The profile's configuration for ``region``, and what a client is made with."""
    import oci

    try:
        config = dict(oci.config.from_file(file_location=str(config_file), profile_name=profile))
        config["region"] = region
        made: dict[str, Any] = {
            "timeout": _TIMEOUT,
            "retry_strategy": oci.retry.NoneRetryStrategy(),
        }
        if config.get("security_token_file"):
            # A browser sign-in: requests are signed with the session's token.
            token = Path(config["security_token_file"]).expanduser().read_text(encoding="utf-8")
            key = oci.signer.load_private_key_from_file(
                str(Path(config["key_file"]).expanduser()), config.get("pass_phrase")
            )
            made["signer"] = oci.auth.signers.SecurityTokenSigner(token.strip(), key)
    except Exception as exc:
        raise ReadError(f"the profile {profile} cannot be used ({_why(exc)})") from exc
    return config, made


def _hosted(client: Any, model_id: str) -> str:
    """The name of the model an endpoint serves."""
    if model_id.lower().startswith(_IMPORTED):
        return str(client.get_imported_model(model_id).data.display_name or "")
    model = client.get_model(model_id).data
    if model.base_model_id:
        # A model tuned from another is asked the way that one is.
        base = client.get_model(model.base_model_id).data
        return str(base.display_name or model.display_name or "")
    return str(model.display_name or "")


def _looked_up(client: Any, found: Found) -> Found:
    """``found`` with what the endpoint itself says: its state, and the model it serves."""
    try:
        held = client.get_endpoint(found.id).data
        seen = replace(
            found,
            name=held.display_name or found.name,
            state=held.lifecycle_state or found.state,
            compartment=held.compartment_id or found.compartment,
        )
    except Exception:
        return found
    try:
        return replace(seen, model=_hosted(client, held.model_id or ""))
    except Exception:
        return seen


def search(config_file: Path, profile: str, region: str) -> list[Found]:
    """The endpoints the sign-in can see in ``region``: the active ones first, by name.

    Blocking. The first :data:`KEPT` active ones come with the model they
    serve. Raises :class:`ReadError` when Oracle Cloud cannot be asked.
    """
    import oci

    config, made = _signed(config_file, profile, region)
    try:
        items = (
            oci.resource_search.ResourceSearchClient(config, **made)
            .search_resources(
                oci.resource_search.models.StructuredSearchDetails(query=_QUERY, type="Structured"),
                limit=_PAGE,
            )
            .data.items
        )
        client = oci.generative_ai.GenerativeAiClient(config, **made)
    except Exception as exc:
        raise ReadError(_why(exc)) from exc
    found = [
        Found(
            id=item.identifier,
            name=item.display_name or "",
            state=item.lifecycle_state or "",
            compartment=item.compartment_id or "",
        )
        for item in items
        if is_endpoint(item.identifier or "")
    ]
    found.sort(key=lambda item: (item.state != ACTIVE, item.name.lower(), item.id))
    active = [item for item in found if item.state == ACTIVE][:KEPT]
    rest = [item for item in found if item not in active]
    with ThreadPoolExecutor(max_workers=_LOOKUPS) as pool:
        looked = list(pool.map(lambda item: _looked_up(client, item), active))
    return looked + rest


def fetch(config_file: Path, profile: str, ocid: str) -> Found:
    """The endpoint ``ocid`` as Oracle Cloud describes it. Blocking.

    Raises :class:`ReadError` when it cannot be looked at: it is not there, or
    the sign-in may use it and not read it.
    """
    import oci

    region = region_of(ocid)
    if not region:
        raise ReadError("its OCID does not name a region")
    config, made = _signed(config_file, profile, region)
    try:
        client = oci.generative_ai.GenerativeAiClient(config, **made)
        held = client.get_endpoint(ocid.strip()).data
    except Exception as exc:
        raise ReadError(_why(exc)) from exc
    found = Found(
        id=held.id or ocid.strip(),
        name=held.display_name or "",
        state=held.lifecycle_state or "",
        compartment=held.compartment_id or "",
    )
    try:
        return replace(found, model=_hosted(client, held.model_id or ""))
    except Exception:
        return found
