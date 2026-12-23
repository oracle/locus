# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Signing in to a Dedicated AI Cluster of OCI Generative AI.

The Oracle Cloud sign-in is the one OCI Generative AI uses: a profile, and a
browser session where the profile has one. What a cluster adds is its
endpoint. The endpoints the sign-in can see are read and offered by name, so
that an OCID is pasted only for one that was not found; its region is read
from the OCID, and its compartment from the endpoint.
"""

from __future__ import annotations

import asyncio

from locus_code.engine import connections, dedicated
from locus_code.engine.connections import API_OCI, DEDICATED, Connection, Endpoint
from locus_code.engine.dedicated import ACTIVE, Found, ReadError
from locus_code.engine.login.base import CANCELLED, KEY_TRIES, Option, Outcome, Prompter
from locus_code.engine.login.oci import (
    OciProfile,
    _compartment,
    _regions,
    _signed_profile,
    oci_config_path,
)

#: Endpoints that are not offered, named when the choice is put.
_NAMED_APART = 3


async def _pasted(prompter: Prompter, chosen: OciProfile, ocid: str) -> Found | Outcome:
    """The endpoint a person named by its OCID, looked at where the sign-in may look."""
    ocid = ocid.strip()
    if not dedicated.region_of(ocid):
        return Outcome(None, "That OCID does not name the region the endpoint is in.")
    try:
        found = await asyncio.to_thread(dedicated.fetch, oci_config_path(), chosen.name, ocid)
    except ReadError as exc:
        # A sign-in may be allowed to use an endpoint and not to read it.
        await prompter.say(f"The endpoint could not be looked at: {exc}. It is kept as pasted.")
        compartment = await _compartment(
            prompter, chosen, "Which compartment is the endpoint in? Paste its OCID."
        )
        if isinstance(compartment, Outcome):
            return compartment
        return Found(id=ocid, compartment=compartment)
    if found.state and found.state != ACTIVE:
        return Outcome(
            None,
            f"The endpoint {found.name or 'pasted'} is {found.state.lower()}, not active. "
            "Nothing was stored.",
        )
    return found


def _described(item: Found) -> str:
    return item.model or "its model could not be read"


async def _listed(
    prompter: Prompter, chosen: OciProfile, region: str
) -> tuple[dict[str, Found], list[Found]]:
    """The active endpoints of ``region`` by the name each is offered under, and the others."""
    await prompter.say(f"Looking for endpoints in {region}.")
    try:
        found = await asyncio.to_thread(dedicated.search, oci_config_path(), chosen.name, region)
    except ReadError as exc:
        await prompter.say(f"The endpoints in {region} could not be listed: {exc}.", problem=True)
        return {}, []
    active = [item for item in found if item.state == ACTIVE][: dedicated.KEPT]
    return dedicated.named(active), [item for item in found if item.state != ACTIVE]


async def _asked(
    prompter: Prompter, chosen: OciProfile, region: str, offered: dict[str, Found]
) -> tuple[str, Found] | Outcome:
    """The endpoint sessions start on: one of ``offered``, or one named by its OCID."""
    for _ in range(KEY_TRIES):
        if offered:
            answer = await prompter.choose(
                "Which endpoint should sessions start on? The OCID of another can be pasted.",
                [Option(name, _described(item)) for name, item in offered.items()],
                header="Endpoint",
            )
        else:
            answer = await prompter.text(
                f"No active endpoint was found in {region} with this sign-in. Paste the OCID "
                f"of one: it starts with {dedicated.OCID}",
                header="Endpoint",
            )
        if answer is None:
            return CANCELLED
        answer = answer.strip()
        if answer in offered:
            return answer, offered[answer]
        if dedicated.is_endpoint(answer):
            pasted = await _pasted(prompter, chosen, answer)
            return pasted if isinstance(pasted, Outcome) else ("", pasted)
        await prompter.say(
            f"An endpoint is named by its OCID, which starts with {dedicated.OCID}",
            problem=True,
        )
    return Outcome(None, "No endpoint was chosen. Nothing was stored.")


async def _endpoint(
    prompter: Prompter, chosen: OciProfile, wanted: str
) -> tuple[str, Found, dict[str, Found], str] | Outcome:
    """The endpoint to start on and the name it is written with (empty for one named by its
    OCID), every one found beside it, and the region that was looked in.
    """
    if dedicated.is_endpoint(wanted):
        pasted = await _pasted(prompter, chosen, wanted)
        return pasted if isinstance(pasted, Outcome) else ("", pasted, {}, "")
    region = await prompter.choose(
        "Which region is the Dedicated AI Cluster in?",
        [Option(r) for r in _regions(chosen)],
        header="Cluster region",
    )
    if region is None:
        return CANCELLED
    region = region.strip()
    offered, others = await _listed(prompter, chosen, region)
    if wanted:
        name = next(
            (n for n, item in offered.items() if wanted.lower() in (n, item.name.lower())), ""
        )
        if not name:
            known = ", ".join(offered) or "none"
            return Outcome(
                None, f"There is no active endpoint called {wanted!r} in {region}. Found: {known}."
            )
        return name, offered[name], offered, region
    if others:
        apart = ", ".join(
            f"{item.name or 'one without a name'} ({item.state.lower() or 'state unknown'})"
            for item in others[:_NAMED_APART]
        )
        more = f", and {len(others) - _NAMED_APART} more" if len(others) > _NAMED_APART else ""
        await prompter.say(f"Not offered, because not active: {apart}{more}.")
    picked = await _asked(prompter, chosen, region, offered)
    if isinstance(picked, Outcome):
        return picked
    return picked[0], picked[1], offered, region


async def _login_dedicated(prompter: Prompter, *, model: str) -> Outcome:
    signed = await _signed_profile(prompter)
    if isinstance(signed, Outcome):
        return signed
    chosen = signed
    picked = await _endpoint(prompter, chosen, model.strip())
    if isinstance(picked, Outcome):
        return picked
    start, endpoint, offered, looked_in = picked
    if not start:
        # Named by its OCID: it is written with the name Oracle Cloud has for it.
        beside = [item for item in offered.values() if item.id != endpoint.id]
        offered = dedicated.named([endpoint, *beside][: dedicated.KEPT])
        start = next(iter(offered))
    made = Connection(
        name=DEDICATED.id,
        provider=DEDICATED.id,
        api=API_OCI,
        options={
            "profile": chosen.name,
            "region": dedicated.region_of(endpoint.id) or looked_in,
            "compartment_id": endpoint.compartment,
            "auth_type": "security_token" if chosen.session else "api_key",
        },
        models=tuple(offered),
        default_model=start,
        endpoints={
            name: Endpoint(item.id, item.compartment, item.model) for name, item in offered.items()
        },
    )
    connections.save(made)
    many = len(offered)
    return Outcome(
        made,
        f"Connected {DEDICATED.label} with the profile {chosen.name}: "
        f"{many} endpoint{'' if many == 1 else 's'}.",
    )
