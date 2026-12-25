# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Connections: the model providers this machine is signed in to.

A connection is a name, the provider it reaches, and what that provider asks
for: an API key, an endpoint and a key, or an Oracle Cloud profile. ``locus
login`` and ``/login`` make them, and a model string names one by its prefix::

    anthropic:claude-opus-5-5         the Anthropic connection
    openrouter:<vendor>/<model>       the OpenRouter connection
    gateway:<model>                   a connection named "gateway", to any
                                      endpoint that speaks a known API

Several connections are kept side by side, so a session can move between
them with ``/model``.

They are stored in ``credentials.json`` in the Locus Code home folder, a file
only its owner can read. What is in it is used to build a model and for
nothing else: a key is not passed to the commands the agent runs, the agent's
file tools are refused on the file, and a key that turns up in what a tool
returns is taken out before the model or the transcript sees it. The same
holds for a key in the environment, whichever provider's it is
(:func:`key_variables`): the engine reads it, and the commands and language
servers it starts do not get the variable.

A key in the environment (``ANTHROPIC_API_KEY`` and the like) keeps working
and, where both are present, is the one used: it was set for this shell. The
one exception is a key in the environment that the provider refused when the
sign-in was made: the stored key is used for as long as the environment holds
that key.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from locus_code.engine import winacl
from locus_code.engine.settings import home

if TYPE_CHECKING:
    from locus_code.engine.settings import Settings

FILE = "credentials.json"
VERSION = 1

#: How a provider is connected.
HOW_KEY = "key"
HOW_ENDPOINT = "endpoint"
HOW_OCI = "oci"
HOW_DEDICATED = "dedicated"

#: The API an endpoint speaks.
API_OPENAI = "openai"
API_ANTHROPIC = "anthropic"
API_OCI = "oci"

NAME = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
#: Prefixes a connection may not take: they mean something else.
RESERVED = frozenset({"demo", "custom", "openai-compatible"})

WITHHELD = "[withheld: a model provider key]"
#: Shorter than this, a value is not looked for in tool output: it would be
#: found in ordinary text.
_SECRET_MIN = 12


@dataclass(frozen=True)
class Provider:
    """A provider that can be connected."""

    id: str
    label: str
    how: str
    about: str
    api: str = API_OPENAI
    base_url: str = ""
    #: The environment variable the provider's key is conventionally in.
    key_env: str = ""
    needs_key: bool = True
    #: Where a key is made.
    key_page: str = ""
    #: The model a new connection starts on, when the provider has an obvious one.
    default_model: str = ""


CUSTOM = Provider(
    id="custom",
    label="Another endpoint",
    how=HOW_ENDPOINT,
    about="A URL and a key: a gateway, a proxy or a local server",
    needs_key=False,
)

#: A model hosted on a Dedicated AI Cluster of OCI Generative AI. It is reached
#: through an endpoint of the person's own, with the Oracle Cloud sign-in.
DEDICATED = Provider(
    id="oci-dedicated",
    label="OCI Dedicated AI Cluster",
    how=HOW_DEDICATED,
    about="Your own endpoints, with the same sign-in",
    api=API_OCI,
)

_LEADING = (
    Provider(
        id="oci",
        label="OCI Generative AI",
        how=HOW_OCI,
        about="Models with an Oracle session or API key",
        api=API_OCI,
        default_model="openai.gpt-oss-120b",
    ),
    DEDICATED,
    Provider(
        id="anthropic",
        label="Anthropic",
        how=HOW_KEY,
        about="Claude models with an API key",
        api=API_ANTHROPIC,
        base_url="https://api.anthropic.com",
        key_env="ANTHROPIC_API_KEY",
        key_page="https://console.anthropic.com/settings/keys",
        default_model="claude-opus-5-5",
    ),
    Provider(
        id="openai",
        label="OpenAI",
        how=HOW_KEY,
        about="GPT and Codex models with an API key",
        base_url="https://api.openai.com/v1",
        key_env="OPENAI_API_KEY",
        key_page="https://platform.openai.com/api-keys",
        default_model="gpt-4.1",
    ),
)

#: What a person may type for a provider, besides its id and its label.
ALIASES = {
    "claude": "anthropic",
    "codex": "oci",
    "oracle": "oci",
    "genai": "oci",
    "dedicated": "oci-dedicated",
    "dac": "oci-dedicated",
    "cluster": "oci-dedicated",
    "gpt": "openai",
    "chatgpt": "openai",
    "grok": "xai",
    "url": "custom",
    "endpoint": "custom",
    "gateway": "custom",
    "other": "custom",
}

#: Shown first in a menu, in this order; the rest follow by name.
_FIRST = ("oci", "oci-dedicated", "anthropic", "openai", "openrouter", "custom")
#: How many providers a menu shows before it is asked for all of them.
USUAL = len(_FIRST)

_catalog: list[Provider] | None = None


def providers() -> list[Provider]:
    """Every provider that can be connected, the usual ones first."""
    global _catalog
    if _catalog is not None:
        return _catalog
    found = {spec.id: spec for spec in (*_LEADING, CUSTOM)}
    try:
        from locus.models.providers import COMPATIBLE_PROVIDERS
    except Exception:
        table: tuple[Any, ...] = ()
    else:
        table = COMPATIBLE_PROVIDERS
    for entry in table:
        if entry.prefix in found or entry.prefix in RESERVED:
            continue
        local = not entry.requires_key
        found[entry.prefix] = Provider(
            id=entry.prefix,
            label=entry.label,
            # Without an address of its own the person names the endpoint.
            how=HOW_KEY if entry.base_url else HOW_ENDPOINT,
            about="A server on this machine, no key" if local else "Models with an API key",
            base_url=(entry.base_url or "").rstrip("/"),
            key_env=entry.env_key,
            needs_key=bool(entry.requires_key),
        )
    rest = sorted((s for s in found.values() if s.id not in _FIRST), key=lambda s: s.label.lower())
    _catalog = [found[name] for name in _FIRST if name in found] + rest
    return _catalog


def provider(name: str) -> Provider | None:
    """The provider a person means by ``name``: an id, a label or a usual word for one."""
    wanted = name.strip().lower()
    if not wanted:
        return None
    wanted = ALIASES.get(wanted, wanted)
    for spec in providers():
        if wanted in (spec.id, spec.label.lower()):
            return spec
    return None


# ------------------------------------------------------------ connections --


@dataclass(frozen=True)
class Endpoint:
    """An endpoint of a Dedicated AI Cluster, as a connection keeps it."""

    #: Its OCID, which also says the region it is in.
    id: str
    #: The compartment it is in: requests to it name that compartment.
    compartment: str = ""
    #: The model it serves, as the service names it; empty when that could not be read.
    model: str = ""


@dataclass(frozen=True)
class Connection:
    """One provider this machine is signed in to."""

    #: The prefix of its model strings.
    name: str
    #: A provider id; ``custom`` for an endpoint the person described.
    provider: str
    api: str = API_OPENAI
    api_key: str = field(default="", repr=False)
    base_url: str = ""
    #: What else the provider's models are built with: for OCI, ``profile``,
    #: ``region``, ``compartment_id`` and ``auth_type``.
    options: dict[str, str] = field(default_factory=dict)
    #: Model ids the endpoint listed when it was connected.
    models: tuple[str, ...] = ()
    default_model: str = ""
    added: str = ""
    #: The endpoints of a Dedicated AI Cluster, by the name each model is written with.
    endpoints: dict[str, Endpoint] = field(default_factory=dict)
    #: The mark of a key in the environment that the provider refused when this
    #: sign-in was made: :func:`fingerprint`, never the key.
    refused_key: str = ""

    @property
    def kind(self) -> str:
        """The SDK provider that builds this connection's models."""
        if self.provider == DEDICATED.id:
            return "oci"
        if self.provider != CUSTOM.id:
            return self.provider
        return "anthropic" if self.api == API_ANTHROPIC else "openai-compatible"

    @property
    def own(self) -> bool:
        """Whether it reaches only what the person connected: an endpoint they described, or
        the endpoints of a Dedicated AI Cluster. A provider's other models are not there.
        """
        return self.provider in (CUSTOM.id, DEDICATED.id)

    @property
    def label(self) -> str:
        spec = provider(self.provider)
        if spec is None or spec.id == CUSTOM.id:
            return self.name
        return spec.label

    def kwargs(self) -> dict[str, Any]:
        """Keyword arguments for the SDK model, from what was stored."""
        found: dict[str, Any] = dict(self.options)
        spec = provider(self.provider)
        usual = spec.base_url if spec is not None else ""
        if self.base_url and self.base_url != usual:
            found["base_url"] = api_root(self.api, self.base_url)
        if self.api_key and not key_in_environment(self):
            found["api_key"] = self.api_key
        return found

    def start_model(self) -> str:
        """The model string a session on this connection starts on, or ``""``."""
        return f"{self.name}:{self.default_model}" if self.default_model else ""


def api_root(api: str, base_url: str) -> str:
    """The address requests of ``api`` are built on, from the one a person gave.

    An address is usually written with ``/v1`` at its end, and the Anthropic
    API's client adds that part itself: given it twice, every request goes to
    ``/v1/v1/messages`` and is refused.
    """
    url = base_url.rstrip("/")
    if api == API_ANTHROPIC and url.endswith("/v1"):
        return url[: -len("/v1")]
    return url


#: How much of a key's digest tells the same key again.
_FINGERPRINT_CHARS = 16


def fingerprint(key: str) -> str:
    """A mark that tells the same key again. The key cannot be read back from it."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:_FINGERPRINT_CHARS]


def _environment_key(connection: Connection) -> tuple[str, str]:
    """The provider's variable and the key it holds now, for a connection that answers to it.

    Only a connection under its provider's own name answers to that variable:
    one the person named points somewhere of its own.
    """
    spec = provider(connection.provider)
    if spec is None or connection.name != spec.id or not spec.key_env:
        return "", ""
    return spec.key_env, os.environ.get(spec.key_env, "")


def refused_in_environment(connection: Connection) -> str:
    """The environment variable that holds the key the provider refused at sign-in, or ``""``."""
    variable, key = _environment_key(connection)
    refused = bool(key) and bool(connection.refused_key)
    return variable if refused and fingerprint(key) == connection.refused_key else ""


def key_in_environment(connection: Connection) -> str:
    """The environment variable whose key ``connection`` is used with now, or ``""``.

    A key the provider refused when the sign-in was made is not used: the
    stored one is, until the variable holds another key or is unset.
    """
    variable, key = _environment_key(connection)
    return variable if key and not refused_in_environment(connection) else ""


def valid_name(name: str) -> str | None:
    """Why ``name`` cannot name a connection, or ``None`` when it can."""
    if not NAME.match(name):
        return (
            "A connection's name starts with a letter and has only lower-case letters, "
            "digits, - and _ (32 at most)."
        )
    if name in RESERVED:
        return f"{name!r} is taken by something else."
    return None


def path() -> Path:
    return home() / FILE


_cache: tuple[tuple[str, int, int], dict[str, Connection], list[str]] | None = None


def _stamp(file: Path) -> tuple[str, int, int] | None:
    try:
        found = file.stat()
    except OSError:
        return None
    return (str(file), found.st_mtime_ns, found.st_size)


def _strings(value: Any) -> dict[str, str]:
    if not isinstance(value, dict):
        return {}
    return {str(k): v for k, v in value.items() if isinstance(v, str) and v}


def _endpoints(value: Any) -> dict[str, Endpoint]:
    found: dict[str, Endpoint] = {}
    for name, entry in value.items() if isinstance(value, dict) else ():
        held = _strings(entry)
        if held.get("id"):
            found[str(name)] = Endpoint(
                held["id"], held.get("compartment", ""), held.get("model", "")
            )
    return found


def _parse(name: str, data: Any) -> Connection | None:
    if not isinstance(data, dict) or valid_name(name) is not None:
        return None
    kind = data.get("provider")
    if not isinstance(kind, str) or not kind:
        return None

    def text(key: str) -> str:
        value = data.get(key)
        return value if isinstance(value, str) else ""

    listed = data.get("models")
    return Connection(
        name=name,
        provider=kind,
        api=text("api") or API_OPENAI,
        api_key=text("apiKey"),
        base_url=text("baseUrl"),
        options=_strings(data.get("options")),
        models=tuple(m for m in listed if isinstance(m, str)) if isinstance(listed, list) else (),
        default_model=text("defaultModel"),
        added=text("added"),
        endpoints=_endpoints(data.get("endpoints")),
        refused_key=text("refusedEnvironmentKey"),
    )


def _read() -> tuple[dict[str, Connection], list[str]]:
    file = path()
    problems: list[str] = []
    try:
        raw = file.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}, problems
    except (OSError, UnicodeDecodeError) as exc:
        return {}, [f"{file}: {getattr(exc, 'strerror', None) or 'cannot be read'}"]
    if os.name == "posix":
        mode = file.stat().st_mode
        if mode & 0o077:
            # Readable by others: close it, and say so if that is not possible.
            try:
                os.chmod(file, 0o600)
            except OSError:
                problems.append(f"{file} can be read by other users: chmod 600 it")
    elif sys.platform == "win32" and not winacl.owner_only(file):
        # No mode there: the file is given an access list of its own.
        problems.append(
            f"{file} may be open to other users of this machine, and its permissions "
            "could not be changed: remove their access under Properties, Security"
        )
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        return {}, [f"{file}: not valid JSON, so no stored sign-in is used"]
    entries = data.get("connections") if isinstance(data, dict) else None
    if not isinstance(entries, dict):
        return {}, [f"{file}: no connections object, so no stored sign-in is used"]
    found: dict[str, Connection] = {}
    for name, entry in entries.items():
        parsed = _parse(str(name), entry)
        if parsed is None:
            problems.append(f"{file}: the entry {str(name)[:40]!r} cannot be read and is left out")
        else:
            found[parsed.name] = parsed
    return found, problems


def load() -> dict[str, Connection]:
    """The stored connections, by name. Never raises."""
    global _cache
    stamp = _stamp(path())
    if stamp is None:
        _cache = None
        return {}
    if _cache is not None and _cache[0] == stamp:
        return dict(_cache[1])
    found, problems = _read()
    # The file's mode may just have been tightened, which is not a change of
    # its contents: stamp what is there now.
    _cache = (_stamp(path()) or stamp, found, problems)
    return dict(found)


def problems() -> list[str]:
    """What is wrong with the stored sign-ins, for ``doctor``."""
    load()
    return list(_cache[2]) if _cache is not None else []


def get(name: str) -> Connection | None:
    return load().get(name)


def _write(entries: dict[str, Connection]) -> Path:
    file = path()
    file.parent.mkdir(parents=True, exist_ok=True)
    body = {
        "version": VERSION,
        "connections": {
            c.name: {
                "provider": c.provider,
                "api": c.api,
                **({"apiKey": c.api_key} if c.api_key else {}),
                **({"baseUrl": c.base_url} if c.base_url else {}),
                **({"options": c.options} if c.options else {}),
                **({"models": list(c.models)} if c.models else {}),
                **({"defaultModel": c.default_model} if c.default_model else {}),
                **(
                    {
                        "endpoints": {
                            name: {"id": e.id, "compartment": e.compartment, "model": e.model}
                            for name, e in c.endpoints.items()
                        }
                    }
                    if c.endpoints
                    else {}
                ),
                **({"refusedEnvironmentKey": c.refused_key} if c.refused_key else {}),
                "added": c.added,
            }
            for c in entries.values()
        },
    }
    # Written beside the file and moved into place, so that it is never half
    # there, and created closed: the key is not readable by others for a moment.
    handle, temporary = tempfile.mkstemp(prefix=".credentials-", dir=str(file.parent))
    try:
        if sys.platform == "win32":
            # Before a key is written into it: a new file there is as open as its folder.
            winacl.owner_only(temporary)
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump(body, out, indent=2)
            out.write("\n")
        if os.name == "posix":
            os.chmod(temporary, 0o600)
        os.replace(temporary, file)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise
    global _cache
    _cache = None
    return file


def save(connection: Connection) -> Path:
    """Store ``connection``, replacing one of the same name. Returns the file."""
    problem = valid_name(connection.name)
    if problem:
        raise ValueError(problem)
    entries = load()
    stamped = connection
    if not connection.added:
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        stamped = Connection(**{**connection.__dict__, "added": now})
    entries[connection.name] = stamped
    return _write(entries)


def remove(name: str) -> bool:
    """Forget the connection ``name``. Whether there was one."""
    entries = load()
    if name not in entries:
        return False
    del entries[name]
    _write(entries)
    return True


def newest() -> Connection | None:
    """The connection made last, or ``None``."""
    stored = list(load().values())
    return max(stored, key=lambda c: c.added) if stored else None


# ------------------------------------------------------------------ status --


@dataclass(frozen=True)
class Signed:
    """One way this machine can reach a provider, for a status list."""

    name: str
    label: str
    #: ``stored``, ``environment`` or ``settings``.
    source: str
    detail: str
    model: str = ""


def key_hint(key: str) -> str:
    """Enough of a key to tell two apart, and no more."""
    return f"key ending {key[-4:]}" if len(key) >= _SECRET_MIN else "key set"


def describe(connection: Connection) -> str:
    """What a stored connection holds, without its key."""
    parts: list[str] = []
    if connection.options.get("profile"):
        parts.append(f"profile {connection.options['profile']}")
    if connection.options.get("region"):
        parts.append(connection.options["region"])
    if connection.endpoints:
        many = len(connection.endpoints)
        parts.append(f"{many} endpoint{'' if many == 1 else 's'}")
    if connection.base_url:
        parts.append(connection.base_url)
    variable = key_in_environment(connection)
    if variable:
        parts.append(f"{variable} in the environment is used instead of the stored key")
    elif connection.api_key:
        parts.append(key_hint(connection.api_key))
        if refused := refused_in_environment(connection):
            parts.append(f"{refused} in the environment was not accepted and is not used")
    elif connection.api != API_OCI:
        parts.append("no key")
    return ", ".join(parts)


#: Variables that name the Oracle Cloud profile of this process, as the SDK
#: reads them. A configuration file alone names none: it can hold several
#: profiles, and none of them says which region serves the models.
OCI_PROFILE_VARIABLES = ("LOCUS_OCI_PROFILE", "OCI_PROFILE")


def oci_profile_in_environment() -> str:
    """The variable that names an Oracle Cloud profile for this process, or ``""``."""
    return next((name for name in OCI_PROFILE_VARIABLES if os.environ.get(name)), "")


def unsigned_start(settings: Settings | None = None) -> str:
    """The provider a session can start on with no stored sign-in, or ``""``.

    One that the settings describe or the environment signs in to. The order
    is the order a new session looks in.
    """
    if settings is not None and settings.providers.get("oci"):
        return "oci"
    if oci_profile_in_environment():
        return "oci"
    if os.environ.get("OPENAI_API_KEY"):
        return "openai"
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "anthropic"
    return ""


def can_start(settings: Settings | None = None) -> bool:
    """Whether a new session has a model to start on without being told one."""
    if settings is not None and settings.model:
        return True
    signed = newest()
    if signed is not None and signed.start_model():
        return True
    return bool(unsigned_start(settings))


def status(settings: Settings | None = None) -> list[Signed]:
    """Every provider this machine can reach, and how: stored sign-ins first."""
    rows: list[Signed] = []
    stored = load()
    for item in sorted(stored.values(), key=lambda c: c.added, reverse=True):
        rows.append(Signed(item.name, item.label, "stored", describe(item), item.start_model()))
    for spec in providers():
        if spec.id in stored or not spec.key_env or not os.environ.get(spec.key_env):
            continue
        if not spec.needs_key:
            continue
        rows.append(Signed(spec.id, spec.label, "environment", f"{spec.key_env} is set"))
    if "oci" not in stored:
        configured = settings.providers.get("oci", {}) if settings is not None else {}
        if configured:
            named = configured.get("profile") or configured.get("auth_type") or "configured"
            rows.append(Signed("oci", "OCI Generative AI", "settings", f"profile {named}"))
        elif variable := oci_profile_in_environment():
            rows.append(Signed("oci", "OCI Generative AI", "environment", f"{variable} is set"))
    return rows


# ----------------------------------------------------------------- secrets --


def key_variables() -> frozenset[str]:
    """Every environment variable a provider's key is read from.

    The key variable of each provider that can be connected, with the ones a
    local server takes when it is given a key, and the token Anthropic's own
    tools set. One list serves both promises made above: a command the agent
    runs is started without these variables, and their values are taken out
    of what a tool returns.
    """
    names = {spec.key_env for spec in providers() if spec.key_env}
    names.add("ANTHROPIC_AUTH_TOKEN")
    return frozenset(names)


def secrets() -> list[str]:
    """Every provider key this process knows, longest first."""
    found = {c.api_key for c in load().values() if len(c.api_key) >= _SECRET_MIN}
    for name in key_variables():
        value = os.environ.get(name, "")
        if len(value) >= _SECRET_MIN:
            found.add(value)
    return sorted(found, key=len, reverse=True)


def scrub(value: Any) -> Any:
    """``value`` with every provider key taken out of its text.

    What a tool returns is read by the model and kept in the transcript. A
    key has no business in either, however it got into the output.
    """
    known = secrets()
    if not known:
        return value
    return _scrub(value, known)


def _scrub(value: Any, known: list[str]) -> Any:
    if isinstance(value, str):
        for secret in known:
            if secret in value:
                value = value.replace(secret, WITHHELD)
        return value
    if isinstance(value, dict):
        return {key: _scrub(item, known) for key, item in value.items()}
    if isinstance(value, list):
        return [_scrub(item, known) for item in value]
    if isinstance(value, tuple):
        return tuple(_scrub(item, known) for item in value)
    return value


def is_store(target: Path) -> bool:
    """Whether ``target`` is the file the sign-ins are stored in."""
    try:
        return target.resolve() == path().resolve()
    except OSError:
        return False
