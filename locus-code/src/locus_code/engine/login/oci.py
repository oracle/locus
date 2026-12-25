# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Signing in to OCI Generative AI: the profiles of the OCI configuration and a session sign-in."""

from __future__ import annotations

import asyncio
import configparser
import os
from dataclasses import dataclass
from pathlib import Path

from locus_code.engine import connections, onpath
from locus_code.engine.connections import (
    API_OCI,
    Connection,
)
from locus_code.engine.login.base import (
    _NEW_SIGN_IN,
    CANCELLED,
    OCI_MODELS,
    OCI_REGIONS,
    SIGN_IN_SECONDS,
    Option,
    Outcome,
    Prompter,
)
from locus_code.engine.login.key import _pick_model


@dataclass(frozen=True)
class OciProfile:
    name: str
    region: str
    tenancy: str
    #: Signed in through the browser, with a session that expires.
    session: bool


def oci_config_path() -> Path:
    return Path(os.environ.get("OCI_CONFIG_FILE", "~/.oci/config")).expanduser()


def oci_profiles() -> list[OciProfile]:
    """The profiles in the OCI configuration file. Reads no key."""
    parser = configparser.RawConfigParser(default_section="\x00none")
    try:
        parser.read(oci_config_path(), encoding="utf-8")
    except (OSError, configparser.Error, UnicodeDecodeError):
        return []
    return [
        OciProfile(
            name=name,
            region=parser.get(name, "region", fallback=""),
            tenancy=parser.get(name, "tenancy", fallback=""),
            session=parser.has_option(name, "security_token_file"),
        )
        for name in parser.sections()
    ]


async def _run(command: list[str], seconds: float) -> tuple[int, str]:
    """Run a program apart from this terminal. ``(exit code, last line it wrote)``."""
    # Started by the path it was found at: Windows adds ``.exe`` to a bare name
    # and nothing else, so an ``oci.cmd`` is found and still not started. And
    # found outside the folder this was started in: a sign-in is not handed to
    # a program a project brought along.
    program = onpath.find(command[0])
    if program is None:
        return 127, onpath.missing(command[0])
    try:
        proc = await asyncio.create_subprocess_exec(
            program,
            *command[1:],
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
    except OSError as exc:
        return 127, exc.strerror or str(exc)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), seconds)
    except (TimeoutError, asyncio.CancelledError):
        proc.kill()
        await proc.wait()
        raise
    lines = [line.strip() for line in out.decode("utf-8", "replace").splitlines() if line.strip()]
    return proc.returncode or 0, lines[-1] if lines else ""


async def oci_session_valid(profile: str) -> bool:
    try:
        code, _ = await _run(
            ["oci", "session", "validate", "--profile", profile, "--auth", "security_token"], 30
        )
    except TimeoutError:
        return False
    return code == 0


async def oci_sign_in(profile: str, region: str) -> tuple[bool, str]:
    """Open the browser for the Oracle Cloud sign-in. ``(signed in, what went wrong)``."""
    command = ["oci", "session", "authenticate", "--profile-name", profile]
    if region:
        command += ["--region", region]
    try:
        code, last = await _run(command, SIGN_IN_SECONDS)
    except TimeoutError:
        return False, f"the sign-in was not finished in {SIGN_IN_SECONDS / 60:.0f} minutes"
    return code == 0, last


def _short(ocid: str) -> str:
    return f"{ocid[:24]}…{ocid[-6:]}" if len(ocid) > 36 else ocid


async def _profile(
    prompter: Prompter, profiles: list[OciProfile], has_cli: bool
) -> tuple[OciProfile, bool] | Outcome:
    """The profile the models use, and whether it is a new one to sign in to."""
    options = [
        Option(
            p.name,
            f"{'browser sign-in' if p.session else 'API key'}"
            + (f" · {p.region}" if p.region else ""),
        )
        for p in profiles[:5]
    ]
    if has_cli:
        options.append(Option("New browser sign-in", "Sign in to Oracle Cloud now", _NEW_SIGN_IN))
    picked = await prompter.choose(
        "Which Oracle Cloud profile should the models use?", options, header="OCI profile"
    )
    if picked is None:
        return CANCELLED
    chosen = next((p for p in profiles if p.name == picked), None)
    if picked == _NEW_SIGN_IN:
        named = await prompter.text(
            "A name for the new profile",
            header="Profile",
            options=[Option("locus-code", "The usual name")],
        )
        if named is None:
            return CANCELLED
        home_region = await prompter.choose(
            "Which region is your Oracle Cloud account in?",
            [Option(region) for region in OCI_REGIONS[:4]],
            header="Region",
        )
        if home_region is None:
            return CANCELLED
        chosen = OciProfile(named.strip(), home_region.strip(), "", True)
        fresh = True
    elif chosen is None:
        return Outcome(None, f"There is no profile named {picked} in {oci_config_path()}.")
    else:
        fresh = False
    return chosen, fresh


async def _signed_in(
    prompter: Prompter, chosen: OciProfile, *, fresh: bool, has_cli: bool
) -> OciProfile | Outcome:
    """``chosen`` with a session that is valid now, signed in through the browser if need be."""
    if not chosen.session:
        return chosen
    if not has_cli:
        return Outcome(
            None,
            f"The profile {chosen.name} signs in through the browser, which needs the OCI "
            "command line (the `oci` program). It was not found.",
        )
    if fresh or not await oci_session_valid(chosen.name):
        await prompter.say(
            "Opening the browser for the Oracle Cloud sign-in. Finish it there; this waits for you."
        )
        signed, problem = await oci_sign_in(chosen.name, chosen.region)
        if not signed:
            return Outcome(None, f"The Oracle Cloud sign-in did not finish: {problem}.")
        # The profile was written, or renewed, by the sign-in.
        chosen = next((p for p in oci_profiles() if p.name == chosen.name), chosen)
    return chosen


def _regions(chosen: OciProfile) -> list[str]:
    """The regions offered: where most models are, the profile's own, then the usual ones."""
    regions = list(dict.fromkeys((OCI_REGIONS[0], *([chosen.region] if chosen.region else []))))
    return regions + [r for r in OCI_REGIONS if r not in regions][: 4 - len(regions)]


async def _compartment(prompter: Prompter, chosen: OciProfile, question: str) -> str | Outcome:
    """A compartment's OCID: the one pasted, or the tenancy's."""
    wanted: list[Option] = []
    if chosen.tenancy:
        wanted.append(Option("The tenancy", f"Its root compartment, {_short(chosen.tenancy)}",
                             chosen.tenancy))  # fmt: skip
    compartment = await prompter.text(question, header="Compartment", options=wanted)
    if compartment is None:
        return CANCELLED
    compartment = compartment.strip()
    if not compartment.startswith("ocid1."):
        return Outcome(None, "A compartment is named by its OCID, which starts with ocid1.")
    return compartment


async def _region_and_compartment(
    prompter: Prompter, chosen: OciProfile
) -> tuple[str, str] | Outcome:
    """The region that serves the models, and the compartment they are used in."""
    region = await prompter.choose(
        "Which region serves the models?",
        [Option(r, "Where most Generative AI models are" if r == OCI_REGIONS[0] else "")
         for r in _regions(chosen)],
        header="Models region",
    )  # fmt: skip
    if region is None:
        return CANCELLED
    compartment = await _compartment(
        prompter,
        chosen,
        "Which compartment are the models used in? Paste its OCID, or take the tenancy.",
    )
    if isinstance(compartment, Outcome):
        return compartment
    return region.strip(), compartment


async def _signed_profile(prompter: Prompter) -> OciProfile | Outcome:
    """The Oracle Cloud profile the models use, with a session that is valid now."""
    has_cli = onpath.find("oci") is not None
    profiles = oci_profiles()
    if not profiles and not has_cli:
        return Outcome(
            None,
            "OCI needs the OCI command line (the `oci` program) for the browser sign-in, or a "
            f"profile in {oci_config_path()}. Neither was found.",
        )
    picked = await _profile(prompter, profiles, has_cli)
    if isinstance(picked, Outcome):
        return picked
    return await _signed_in(prompter, picked[0], fresh=picked[1], has_cli=has_cli)


async def _login_oci(prompter: Prompter, *, model: str) -> Outcome:
    signed = await _signed_profile(prompter)
    if isinstance(signed, Outcome):
        return signed
    chosen = signed
    place = await _region_and_compartment(prompter, chosen)
    if isinstance(place, Outcome):
        return place
    region, compartment = place

    start = model or await _pick_model(prompter, list(OCI_MODELS))
    if start is None:
        return CANCELLED
    made = Connection(
        name="oci",
        provider="oci",
        api=API_OCI,
        options={
            "profile": chosen.name,
            "region": region,
            "compartment_id": compartment,
            "auth_type": "security_token" if chosen.session else "api_key",
        },
        default_model=start,
    )
    connections.save(made)
    return Outcome(made, f"Connected OCI Generative AI with the profile {chosen.name}.")
