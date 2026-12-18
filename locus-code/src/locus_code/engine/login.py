# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Signing in to a model provider: ``locus-code login`` and ``/login``.

The person picks a provider and connects it the way that provider works:

- an API key (Anthropic, OpenAI, OpenRouter and the other hosted providers);
- a URL and a key, for any endpoint that speaks the OpenAI or the Anthropic
  API: a gateway, a proxy, a local server;
- the Oracle Cloud sign-in in the browser, for OCI Generative AI.

The same steps run in a terminal and inside a session: this module asks its
questions through a :class:`Prompter`, and each of the two has one. A key is
asked for with ``secret=True``, which a prompter must not echo or keep.

Before a key is stored it is tried against the provider. A key the provider
rejects is not stored; one that could not be tried (no network, an endpoint
without a model list) is stored only if the person says so.
"""

from __future__ import annotations

import asyncio
import configparser
import json
import os
import re
import shutil
import urllib.error
import urllib.request
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlparse

from locus_code import __version__
from locus_code.engine import connections
from locus_code.engine.connections import (
    API_ANTHROPIC,
    API_OCI,
    API_OPENAI,
    CUSTOM,
    HOW_ENDPOINT,
    HOW_OCI,
    Connection,
    Provider,
)

CHECK_SECONDS = 15.0
#: The browser sign-in waits this long for the person.
SIGN_IN_SECONDS = 300.0
KEY_TRIES = 3
#: Model ids kept from what an endpoint lists.
MAX_MODELS = 200
#: Offered when a model is picked; any other id can be typed.
OFFERED_MODELS = 4

OCI_REGIONS = ("us-chicago-1", "us-ashburn-1", "us-phoenix-1", "eu-frankfurt-1", "uk-london-1")
OCI_MODELS = ("openai.gpt-4.1", "openai.gpt-5.5", "google.gemini-2.5-pro", "xai.grok-code-fast-1")
_NEW_SIGN_IN = "\x00new"
_NO_KEY = "\x00none"

#: A well-known family first, so the handful offered is not five of one vendor.
_FAMILIES = ("claude", "gpt", "gemini", "codex", "llama", "grok")
#: Models that are listed beside the chat models and cannot hold a session.
_NOT_CHAT = (
    "embed", "moderation", "whisper", "tts", "image", "dall-e", "audio", "realtime",
    "transcribe", "rerank", "guard", "banana", "sora", "video", "speech",
)  # fmt: skip


@dataclass(frozen=True)
class Option:
    label: str
    description: str = ""
    #: What choosing it returns; the label when empty.
    value: str = ""


class Prompter(Protocol):
    """How the sign-in asks the person. ``None`` from a question means they left."""

    async def choose(self, question: str, options: list[Option], *, header: str = "") -> str | None:
        """One of ``options`` (its value), or what the person typed instead."""

    async def text(
        self,
        question: str,
        *,
        header: str = "",
        secret: bool = False,
        options: list[Option] | None = None,
    ) -> str | None:
        """What the person typed. With ``secret`` it is not echoed and not kept."""

    async def say(self, text: str, *, problem: bool = False) -> None: ...


@dataclass(frozen=True)
class Outcome:
    """How a sign-in ended."""

    connection: Connection | None
    message: str

    @property
    def model(self) -> str:
        return self.connection.start_model() if self.connection is not None else ""


@dataclass(frozen=True)
class Checked:
    """What trying a key against its provider showed."""

    #: ``True`` accepted, ``False`` rejected, ``None`` could not be tried.
    ok: bool | None
    detail: str = ""
    models: tuple[str, ...] = ()


CANCELLED = Outcome(None, "Sign-in cancelled. Nothing was stored.")


# ------------------------------------------------------------ checking a key --


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A key is sent to the address the person gave, and to no other."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def _fetch(url: str, headers: dict[str, str]) -> tuple[int, Any]:
    opener = urllib.request.build_opener(_NoRedirect)
    # The scheme is http or https: normal_url refuses any other.
    request = urllib.request.Request(
        url, headers={"User-Agent": f"locus-code/{__version__}", **headers}
    )
    try:
        with opener.open(request, timeout=CHECK_SECONDS) as response:
            status = int(response.status)
            body = response.read(4_000_000)
    except urllib.error.HTTPError as exc:
        return int(exc.code), None
    try:
        return status, json.loads(body)
    except (ValueError, RecursionError):
        return status, None


def _model_ids(body: Any) -> tuple[str, ...]:
    """The model ids in a model list, whichever of the usual shapes it has."""
    entries = body
    if isinstance(body, dict):
        entries = body.get("data") if isinstance(body.get("data"), list) else body.get("models")
    if not isinstance(entries, list):
        return ()
    found: list[str] = []
    for entry in entries:
        name = entry.get("id") or entry.get("name") if isinstance(entry, dict) else entry
        if isinstance(name, str) and name and name not in found:
            found.append(name)
    return tuple(found[:MAX_MODELS])


def _unreachable(exc: Exception, url: str) -> str:
    host = urlparse(url).netloc or url
    reason = getattr(exc, "reason", None) or exc
    return f"{host} could not be reached ({str(reason).strip() or type(exc).__name__})"


def check(api: str, base_url: str, key: str) -> Checked:
    """Try ``key`` against the endpoint. Blocking; never raises, never names the key."""
    base = base_url.rstrip("/")
    if api == API_ANTHROPIC:
        root = base[:-3] if base.endswith("/v1") else base
        url = f"{root}/v1/models?limit=1000"
        headers = {"anthropic-version": "2023-06-01"}
        if key:
            headers["x-api-key"] = key
    else:
        url = f"{base}/models"
        headers = {"Authorization": f"Bearer {key}"} if key else {}
    try:
        if urlparse(base).hostname == "openrouter.ai":
            # Its model list is public: the key is what this address answers for.
            status, _ = _fetch(f"{base}/key", headers)
            if status in (401, 403):
                return Checked(False, "the provider did not accept the key")
        status, body = _fetch(url, headers)
    except (OSError, ValueError) as exc:
        return Checked(None, _unreachable(exc, url))
    if status in (401, 403):
        return Checked(False, "the provider did not accept the key")
    if 200 <= status < 300:
        return Checked(True, "", _model_ids(body))
    if 300 <= status < 400:
        return Checked(None, "the address redirects elsewhere, and the key was not sent on")
    return Checked(None, f"the endpoint answered {status} to a request for its model list")


def normal_url(text: str) -> tuple[str, str]:
    """``(url, problem)``: the address as it is stored, or why it cannot be used."""
    url = text.strip().rstrip("/")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return "", "Write the address in full, for example https://gateway.example.com/v1."
    if parsed.username or parsed.password:
        return "", "Leave the key out of the address: it is asked for next."
    return url, ""


def is_local(url: str) -> bool:
    host = urlparse(url).hostname or ""
    return host in ("localhost", "127.0.0.1", "::1") or host.endswith(".localhost")


def suggested_name(url: str) -> str:
    """A name for a connection to ``url``, from its host."""
    host = (urlparse(url).hostname or "").lower()
    if is_local(url):
        return "local"
    labels = [part for part in host.split(".") if part not in ("api", "www", "gateway")]
    first = re.sub(r"[^a-z0-9_-]", "", labels[0] if labels else "")
    first = first.lstrip("0123456789-_")[:32]
    return first if first and connections.valid_name(first) is None else "gateway"


def offered_models(listed: tuple[str, ...]) -> list[str]:
    """A handful of ``listed`` to offer: one of each well-known family, then the first."""
    usable = [m for m in listed if not any(word in m.lower() for word in _NOT_CHAT)]
    chosen: list[str] = []
    for family in _FAMILIES:
        match = next((m for m in usable if family in m.lower() and m not in chosen), None)
        if match:
            chosen.append(match)
    chosen.extend(m for m in usable if m not in chosen)
    return chosen[:OFFERED_MODELS]


# ----------------------------------------------------------------- OCI --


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
    try:
        proc = await asyncio.create_subprocess_exec(
            *command,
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


async def _login_oci(prompter: Prompter, *, model: str) -> Outcome:
    has_cli = shutil.which("oci") is not None
    profiles = oci_profiles()
    if not profiles and not has_cli:
        return Outcome(
            None,
            "OCI needs the OCI command line (the `oci` program) for the browser sign-in, or a "
            f"profile in {oci_config_path()}. Neither was found.",
        )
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

    if chosen.session:
        if not has_cli:
            return Outcome(
                None,
                f"The profile {chosen.name} signs in through the browser, which needs the OCI "
                "command line (the `oci` program). It was not found.",
            )
        if fresh or not await oci_session_valid(chosen.name):
            await prompter.say(
                "Opening the browser for the Oracle Cloud sign-in. Finish it there; "
                "this waits for you."
            )
            signed, problem = await oci_sign_in(chosen.name, chosen.region)
            if not signed:
                return Outcome(None, f"The Oracle Cloud sign-in did not finish: {problem}.")
            # The profile was written, or renewed, by the sign-in.
            chosen = next((p for p in oci_profiles() if p.name == chosen.name), chosen)

    regions = list(dict.fromkeys((OCI_REGIONS[0], *([chosen.region] if chosen.region else []))))
    regions += [r for r in OCI_REGIONS if r not in regions][: 4 - len(regions)]
    region = await prompter.choose(
        "Which region serves the models?",
        [Option(r, "Where most Generative AI models are" if r == OCI_REGIONS[0] else "")
         for r in regions],
        header="Models region",
    )  # fmt: skip
    if region is None:
        return CANCELLED
    wanted: list[Option] = []
    if chosen.tenancy:
        wanted.append(Option("The tenancy", f"Its root compartment, {_short(chosen.tenancy)}",
                             chosen.tenancy))  # fmt: skip
    compartment = await prompter.text(
        "Which compartment are the models used in? Paste its OCID, or take the tenancy.",
        header="Compartment",
        options=wanted,
    )
    if compartment is None:
        return CANCELLED
    compartment = compartment.strip()
    if not compartment.startswith("ocid1."):
        return Outcome(None, "A compartment is named by its OCID, which starts with ocid1.")

    start = model or await _pick_model(prompter, list(OCI_MODELS))
    if start is None:
        return CANCELLED
    made = Connection(
        name="oci",
        provider="oci",
        api=API_OCI,
        options={
            "profile": chosen.name,
            "region": region.strip(),
            "compartment_id": compartment,
            "auth_type": "security_token" if chosen.session else "api_key",
        },
        default_model=start,
    )
    connections.save(made)
    return Outcome(made, f"Connected OCI Generative AI with the profile {chosen.name}.")


# ------------------------------------------------------- key and endpoint --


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


# ------------------------------------------------------------------ entry --


def menu(stored: dict[str, Connection] | None = None, *, every: bool = False) -> list[Option]:
    """The providers offered: the usual ones, or with ``every`` all of them."""
    held = connections.load() if stored is None else stored
    catalog = connections.providers()
    shown = catalog if every else catalog[:5]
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
    variable = connections.key_in_environment(replace(target, api_key="x"))
    still = f" {variable} is still set in this shell, and still works." if variable else ""
    return f"Signed out of {target.label}: its stored sign-in was removed.{still}"


def summary(rows: list[connections.Signed]) -> list[str]:
    """The status list as lines for a terminal or a notice."""
    if not rows:
        return ["Not signed in to any provider yet."]
    how = {
        "stored": "signed in",
        "environment": "from the environment",
        "settings": "from the settings file",
        "oci config": "from the OCI configuration file",
    }
    return [
        f"{row.label} ({row.name}): {how.get(row.source, row.source)}"
        + (f", {row.detail}" if row.detail else "")
        for row in rows
    ]
