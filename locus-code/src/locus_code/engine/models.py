# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Which model a session runs on, and what is known about it.

A model is a Locus model string, ``provider:model``. Which one a session
starts on is the first of:

1. ``--model`` on the command line
2. ``LOCUS_CODE_MODEL`` in the environment
3. ``model`` in the settings files
4. the provider signed in to last with ``locus login`` or ``/login``
5. what the machine has credentials for: OCI, then OpenAI, then Anthropic

The prefix of a model string is a provider of the SDK (``anthropic``,
``openrouter``, ``oci``) or the name of a connection the person made to an
endpoint of their own (:mod:`locus_code.engine.connections`).

A model hosted on a Dedicated AI Cluster is ``oci-dedicated:<endpoint>``: the
name its endpoint was stored under at the sign-in, or the endpoint's OCID.
"""

from __future__ import annotations

import fnmatch
import os
import re
from dataclasses import dataclass
from typing import Any

from locus.models import get_model
from locus.models.metadata import metadata_for
from locus.models.profiles import profile_for
from locus.models.registry import list_providers, register_provider

from locus_code.engine import claude, connections, dedicated, pictures
from locus_code.engine import effort as effort_mod
from locus_code.engine.demo_model import demo_factory
from locus_code.engine.settings import Settings

DEMO_MODEL = "demo:coder"

#: What each provider starts on when nothing names a model.
PROVIDER_DEFAULTS: dict[str, str] = {
    "oci": "oci:openai.gpt-oss-120b",
    "openai": "openai:gpt-4.1",
    "anthropic": "anthropic:claude-opus-5-5",
}

#: Offered in the picker next to the configured models, per provider in use.
SUGGESTED: dict[str, tuple[str, ...]] = {
    "oci": (
        "oci:openai.gpt-oss-120b",
        "oci:google.gemini-2.5-pro",
        "oci:xai.grok-4.7",
        "oci:meta.llama-4-maverick-17b-128e-instruct-fp8",
    ),
    "openai": ("openai:gpt-4.1", "openai:gpt-5.5"),
    "anthropic": (
        "anthropic:claude-opus-5-5",
        "anthropic:claude-sonnet-5-5",
        "anthropic:claude-haiku-5-5",
        "anthropic:claude-fable-5-2",
    ),
}

#: The reply cap asked of a model when its own limit allows it. A provider
#: default of a few thousand tokens cuts a long file write in half.
MAX_REPLY_TOKENS = 16_384
#: The cap for a Claude model. Its thinking counts toward the cap, so a cap
#: sized for the reply alone cuts the reply off after a long thought.
MAX_THINKING_REPLY_TOKENS = 64_000

#: The Claude 5 family, whose limits are the same for every member: used for
#: an id the SDK's records do not have numbers for yet.
_CLAUDE_5 = re.compile(r"^claude-(?:fable|mythos|opus|sonnet|haiku)-5(?:-\d)?$")
_CLAUDE_5_WINDOW = 1_000_000
_CLAUDE_5_OUTPUT = 128_000


#: What a prompt read back from a provider's cache, and one written to it,
#: costs as a share of the input price, where a model's own figure is not known.
_CACHE_READ_SHARE = 0.1
_CACHE_WRITE_SHARE = 1.25

#: List prices in USD per million tokens the SDK's records lack or state less
#: exactly: input, output, and a prompt read back from the cache where that
#: figure is published (``None``: the usual share of the input price).
_LIST_PRICES: dict[str, tuple[float, float, float | None]] = {
    "claude-fable-5-2": (8.0, 40.0, 0.20),
    "claude-opus-5-5": (4.0, 20.0, 0.20),
    "claude-sonnet-5-5": (2.0, 10.0, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, None),
}
#: Models that cost more when the prompt is long: above this many tokens, the
#: input and output price of the whole call.
_LONG_PROMPT_PRICES: dict[str, tuple[int, float, float]] = {
    "claude-haiku-5-5": (100_000, 0.50, 2.50),
}


class ModelError(Exception):
    """A model could not be chosen or built. The message is for the person."""


@dataclass(frozen=True)
class Prices:
    """What a model's tokens cost, in USD per million."""

    input: float
    output: float
    #: A prompt read back from the provider's cache, and one written to it.
    cache_read: float
    cache_write: float
    #: Above this many prompt tokens a call is billed at ``long_input`` and
    #: ``long_output``; ``None`` for one price at any length.
    long_prompt: int | None = None
    long_input: float = 0.0
    long_output: float = 0.0


@dataclass(frozen=True)
class ModelInfo:
    """What the engine needs to know about a model string."""

    name: str
    provider: str
    context_window: int | None
    max_output_tokens: int | None
    #: ``apply_patch`` or ``str_replace``: which editing tools the model gets.
    edit_format: str
    vision: bool


def ensure_demo_provider() -> None:
    """Register the offline ``demo:`` provider (idempotent)."""
    # The SDK's own test model, which DemoModel extends, is not declared
    # against the provider protocol; it satisfies it.
    register_provider("demo", demo_factory)  # type: ignore[arg-type]


# Claude is built by the engine's own adapter, which is the SDK's with the
# model's reasoning shown and kept between the steps of a task.
register_provider("anthropic", claude.make)  # type: ignore[arg-type]


def provider_of(model: str) -> str:
    """The prefix of a model string: a provider, or the name of a connection."""
    return model.split(":", 1)[0] if ":" in model else ""


def kind_of(model: str) -> str:
    """The SDK provider that builds ``model``.

    The prefix itself, unless it names a connection to an endpoint the person
    described: that one is built by the provider whose API the endpoint speaks.
    """
    prefix = provider_of(model)
    connection = connections.get(prefix) if prefix else None
    return connection.kind if connection is not None else prefix


def endpoint_of(model: str) -> connections.Endpoint | None:
    """The Dedicated AI Cluster endpoint ``model`` is served on, or ``None``.

    A model of the Dedicated AI Cluster sign-in, written with the name its
    endpoint was stored under or with the endpoint's OCID; or an endpoint's
    OCID written after ``oci:``.
    """
    prefix, _, name = model.strip().partition(":")
    connection = connections.get(prefix) if prefix else None
    if connection is not None and connection.provider == connections.DEDICATED.id:
        held = connection.endpoints.get(name)
        if held is None and dedicated.is_endpoint(name):
            listed = [e for e in connection.endpoints.values() if e.id.lower() == name.lower()]
            # One that was not there at the sign-in: in the compartment of the one that was.
            near = connections.Endpoint(name, connection.options.get("compartment_id", ""))
            held = listed[0] if listed else near
        return held
    kind = connection.kind if connection is not None else prefix
    return connections.Endpoint(name) if kind == "oci" and dedicated.is_endpoint(name) else None


def sdk_name(model: str) -> str:
    """``model`` as the SDK's registry knows it."""
    prefix, _, name = model.partition(":")
    held = endpoint_of(model)
    if held is not None:
        return f"oci:{held.id}"
    kind = kind_of(model)
    return model if kind == prefix else f"{kind}:{name}"


def detect_default(settings: Settings | None = None) -> str | None:
    """A model for what this machine is signed in to, or ``None``.

    The sign-in made last, else a provider the settings describe or the
    environment signs in to. An Oracle Cloud configuration file alone is not
    a sign-in: nothing in it says which profile and which region to use.
    """
    signed = connections.newest()
    if signed is not None and signed.start_model():
        return signed.start_model()
    return PROVIDER_DEFAULTS.get(connections.unsigned_start(settings))


def choose_model(settings: Settings, requested: str | None = None) -> str:
    """The model string a new session starts on."""
    chosen = (
        requested
        or os.environ.get("LOCUS_CODE_MODEL")
        or settings.model
        or detect_default(settings)
    )
    if not chosen:
        raise ModelError(
            "No model is connected yet. Sign in to a provider with `locus login`, or name "
            "a model with --model, the LOCUS_CODE_MODEL environment variable, or "
            '"model" in ~/.locus/settings.json: for example oci:openai.gpt-oss-120b. '
            f"To try the interface without a model, use --model {DEMO_MODEL}."
        )
    name = validate(chosen)
    if not allowed(name, settings):
        raise ModelError(not_allowed(name, settings) + " Name one of them with --model.")
    return name


#: Of the models an endpoint listed when it was connected, how many the picker
#: offers. Any other is reached by typing its id after /model.
PICKER_MODELS = 8

#: Providers the SDK registers only when their own package is installed.
OPTIONAL_PROVIDERS = frozenset({"oci", "anthropic"})


def validate(model: str) -> str:
    """``model`` if it names a registered provider; :class:`ModelError` otherwise."""
    ensure_demo_provider()
    name = model.strip()
    provider = provider_of(name)
    if not provider or not name.split(":", 1)[1]:
        raise ModelError(
            f"{model!r} is not a model string. Write it as provider:model, "
            "for example oci:openai.gpt-oss-120b."
        )
    known = sorted(list_providers())
    if provider not in known and connections.get(provider) is None:
        hint = ""
        if provider in OPTIONAL_PROVIDERS:
            hint = (
                f' The {provider} provider needs its package: pip install "locus-sdk[{provider}]".'
            )
        named = sorted(set(connections.load()) - set(known))
        yours = f" Your connections: {', '.join(named)}." if named else ""
        raise ModelError(
            f"Unknown model provider {provider!r}.{hint} Available: {', '.join(known)}.{yours} "
            "A connection to an endpoint of your own is made with `locus login`."
        )
    signed = connections.get(provider)
    if (
        signed is not None
        and signed.provider == connections.DEDICATED.id
        and endpoint_of(name) is None
    ):
        held = ", ".join(signed.endpoints) or "none"
        raise ModelError(
            f"{name} is not an endpoint of the {signed.label} sign-in. Its endpoints: {held}. "
            f"Another is written by its OCID, or added with `locus login {signed.provider}`."
        )
    return name


#: Open-weight models of a family that writes patches. They are not trained on the
#: patch envelope: offered ``apply_patch``, they get its arguments or its prefixes
#: wrong before they get them right. They edit with the replace tools.
_NO_PATCH = re.compile(r"gpt-oss")


def info(model: str) -> ModelInfo:
    """Capabilities of ``model`` as the SDK's profiles describe them."""
    if provider_of(model) == "demo":
        return ModelInfo(model, "demo", 200_000, 8_192, "str_replace", False)
    kind = kind_of(model)
    held = endpoint_of(model)
    # An endpoint's id names no model: what is known is known of the model it serves.
    profile = _profile(f"oci:{held.model}" if held is not None and held.model else sdk_name(model))
    window, output = profile.context_window, profile.max_output_tokens
    if kind == "anthropic" and _CLAUDE_5.match(model.partition(":")[2]):
        window, output = window or _CLAUDE_5_WINDOW, output or _CLAUDE_5_OUTPUT
    edit_format = profile.edit_format or "str_replace"
    if _NO_PATCH.search((held.model if held is not None and held.model else model).lower()):
        edit_format = "str_replace"
    return ModelInfo(
        name=model,
        provider=kind,
        context_window=window,
        max_output_tokens=output,
        edit_format=edit_format,
        # The transport that reaches an endpoint sends a message's text and nothing else.
        vision=bool(profile.vision) and held is None,
    )


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float) or value < 0:
        return None
    return float(value)


def prices(model: str, settings: Settings | None = None) -> Prices | None:
    """What ``model`` is billed at: the settings' figures, else its list price.

    ``None`` when no price is known. A cloud that serves a vendor's model
    bills it at its own rates (OCI does), so such a model has no list price
    here: ``prices`` in the settings says what it costs.
    """
    bare = sdk_name(model).partition(":")[2] or model
    stated = settings.prices if settings is not None else {}
    own = stated.get(model) or stated.get(bare)
    if isinstance(own, dict):
        price_in, price_out = _number(own.get("input")), _number(own.get("output"))
        if price_in is not None and price_out is not None:
            read, written = _number(own.get("cacheRead")), _number(own.get("cacheWrite"))
            return Prices(
                input=price_in,
                output=price_out,
                cache_read=price_in * _CACHE_READ_SHARE if read is None else read,
                cache_write=price_in * _CACHE_WRITE_SHARE if written is None else written,
            )
    if provider_of(model) == "demo" or endpoint_of(model) is not None:
        # A cluster is paid for by the hour, whatever is sent to it.
        return None
    claude = kind_of(model) == "anthropic"
    listed = _LIST_PRICES.get(bare) if claude else None
    if listed is not None:
        list_in, list_out, cache_read = listed
    else:
        try:
            known = metadata_for(bare)
        except Exception:
            known = None
        if known is None or known.input_price_per_mtok is None:
            return None
        if known.output_price_per_mtok is None:
            return None
        list_in, list_out = float(known.input_price_per_mtok), float(known.output_price_per_mtok)
        # Only Claude's usage says what was read from the cache apart from the
        # prompt; elsewhere a cached prompt is counted at the full price,
        # which states a call's cost too high rather than too low.
        cache_read = None if claude else list_in
    long = _LONG_PROMPT_PRICES.get(bare) if claude else None
    return Prices(
        input=list_in,
        output=list_out,
        cache_read=list_in * _CACHE_READ_SHARE if cache_read is None else cache_read,
        cache_write=list_in * _CACHE_WRITE_SHARE,
        long_prompt=long[0] if long else None,
        long_input=long[1] if long else 0.0,
        long_output=long[2] if long else 0.0,
    )


def cost_of(price: Prices, usage: dict[str, int]) -> float:
    """What one model call cost in USD, from the token counts the provider reported.

    Claude reports what it read from and wrote to its cache next to
    ``prompt_tokens``; OpenAI-style usage has the cached part inside them.
    """

    def count(key: str) -> int:
        return max(0, int(usage.get(key, 0) or 0))

    read, written = count("cache_read_input_tokens"), count("cache_creation_input_tokens")
    inside = 0 if read or written else min(count("cached_tokens"), count("prompt_tokens"))
    fresh = count("prompt_tokens") - inside
    said = count("completion_tokens")
    price_in, price_out = price.input, price.output
    scale = 1.0
    if price.long_prompt is not None and fresh + read + written + inside > price.long_prompt:
        scale = price.long_input / price_in if price_in else 1.0
        price_in, price_out = price.long_input, price.long_output
    spent = (
        fresh * price_in
        + (read + inside) * price.cache_read * scale
        + written * price.cache_write * scale
        + said * price_out
    )
    return spent / 1_000_000


def estimate(price: Prices, tokens: dict[str, int]) -> float:
    """What a session's token totals cost, for a session saved before cost was kept.

    The totals do not say how much of the prompt was written to the cache, so
    this counts it as plain input: a little under what was billed.
    """
    sent, cached = int(tokens.get("input", 0) or 0), int(tokens.get("cached", 0) or 0)
    said = int(tokens.get("output", 0) or 0)
    fresh = max(0, sent - cached)
    return (fresh * price.input + cached * price.cache_read + said * price.output) / 1_000_000


def _profile(model: str) -> Any:
    """The SDK's profile for ``model``.

    A cloud id names its vendor first (``openai.gpt-6.3-astra``), and the SDK
    tells the family of such an id from its model records. An id newer than
    those records comes back as a model nothing is known about: no pictures,
    no patch format. The name after the vendor still says what it is.
    """
    profile = profile_for(model)
    if profile.family != "default":
        return profile
    name = model.partition(":")[2].partition(".")[2]
    if not name:
        return profile
    named = profile_for(name)
    return named if named.family != "default" else profile


#: OCI models an agent has to reach on the responses endpoint: the Codex family
#: and the ``-pro`` models (the chat endpoint answers 404), and the GPT-5.6 and
#: GPT-6 families (the chat endpoint refuses tools while they reason).
_RESPONSES_ONLY = re.compile(
    r"^openai\.(?:.*codex.*|.*-pro(?:-\d{4}-\d{2}-\d{2})?|gpt-5\.[6-9].*|gpt-[6-9].*)$"
)


def needs_responses(model: str) -> bool:
    """Whether ``model`` is an OCI model an agent reaches on the responses endpoint."""
    prefix, _, name = model.partition(":")
    return prefix == "oci" and bool(_RESPONSES_ONLY.match(name))


def effort_levels(model: str) -> tuple[str, ...]:
    """The effort levels ``model`` (``provider:model``) takes; empty when it has no such setting."""
    if endpoint_of(model) is not None:
        # What an endpoint does with a level is not known, so none is sent.
        return ()
    return effort_mod.levels(kind_of(model), model.partition(":")[2])


def effort_held(model: str, wanted: Any, taken: tuple[str, ...] | None = None) -> str | None:
    """The effort level sent to ``model`` for what a person ``wanted``; ``None`` when none is."""
    if endpoint_of(model) is not None:
        return None
    return effort_mod.held(kind_of(model), model.partition(":")[2], wanted, taken)


def provider_kwargs(
    model: str,
    settings: Settings,
    effort: str | None = None,
    taken: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Keyword arguments for the model's provider: the sign-in, then the settings.

    What a settings file says wins over the stored sign-in, so that a project
    can pin a region or a compartment of its own. ``effort`` is how hard the
    model is to think, for a caller that knows better than the settings; and
    ``taken`` the levels the model takes, where its provider said so.
    """
    prefix = provider_of(model)
    connection = connections.get(prefix)
    kwargs: dict[str, Any] = connection.kwargs() if connection is not None else {}
    served = endpoint_of(model)
    if served is not None and served.compartment:
        kwargs["compartment_id"] = served.compartment
    kwargs.update(settings.providers.get(prefix, {}))
    if served is not None and dedicated.region_of(served.id):
        # An endpoint is in the region its OCID names, and answers nowhere else.
        kwargs["region"] = dedicated.region_of(served.id)
    # The settings file speaks in the words people know from the OCI CLI.
    for alias, name in (("compartment", "compartment_id"), ("authType", "auth_type")):
        if alias in kwargs and name not in kwargs:
            kwargs[name] = kwargs.pop(alias)
    if needs_responses(model):
        kwargs.setdefault("transport", "responses")
        # The session keeps its own history and can be resumed in another
        # process: the conversation is sent whole, not kept by the service.
        kwargs.setdefault("store", False)
    if kind_of(model) == "anthropic":
        # A session sends its instructions, its tools and the conversation so
        # far with every step. Cached, each step pays in full only for what
        # it added; the rest is read back at a fraction of the price.
        kwargs.setdefault("prompt_cache", True)
        kwargs.setdefault("reasoning", dict(settings.reasoning))
        if isinstance(kwargs["reasoning"], dict):
            level = effort_held(model, _wanted(settings, effort), taken)
            kwargs["reasoning"] = {**kwargs["reasoning"], "effort": level or effort_mod.DEFAULT}
    elif kind_of(model) == "oci":
        # Every OCI transport takes the level when it is built.
        level = effort_held(model, _wanted(settings, effort), taken)
        if level is not None:
            kwargs["reasoning_effort"] = level
    return kwargs


def _oci_signed_in(kwargs: dict[str, Any]) -> bool:
    """Whether an Oracle Cloud model has a sign-in to be built with.

    A profile or a way to sign in, from the stored sign-in or the settings; or
    a profile named in the environment, which the SDK reads itself.
    """
    named = {"profile", "profile_name", "auth_type"} & kwargs.keys()
    return bool(named) or bool(connections.oci_profile_in_environment())


def _wanted(settings: Settings, effort: str | None) -> Any:
    return effort if effort is not None else settings.reasoning.get("effort")


def _send_effort(built: Any, level: str) -> None:
    """Make every request of an OpenAI-style model carry ``level``.

    The SDK's adapter sends what its ``extra_body`` holds with each request.
    The two OpenAI APIs name the setting differently, and the adapter knows
    which one it speaks to.
    """
    config = getattr(built, "config", None)
    if config is None or not hasattr(config, "extra_body"):
        return
    body = dict(config.extra_body or {})
    speaks_responses = getattr(built, "_use_responses_api", None)
    if callable(speaks_responses) and speaks_responses():
        given = body.get("reasoning")
        body["reasoning"] = {**(given if isinstance(given, dict) else {}), "effort": level}
    else:
        body["reasoning_effort"] = level
    config.extra_body = body


_REJECTED = re.compile(r"\b401\b|NotAuthenticated|INVALID_AUTHENTICATION|invalid x-api-key", re.I)


def sign_in_refused(error: str) -> bool:
    """Whether ``error`` is a provider saying that it does not accept the sign-in."""
    return bool(_REJECTED.search(error))


def sign_in_hint(model: str, error: str, settings: Settings) -> str:
    """What to do when ``error`` is the provider rejecting the sign-in, else ``""``."""
    if not sign_in_refused(error):
        return ""
    prefix = provider_of(model)
    connection = connections.get(prefix)
    if kind_of(model) == "oci":
        named = connection.provider if connection is not None else "oci"
        return (
            "OCI did not accept the sign-in: the session has expired, or the credentials are "
            f"wrong. Sign in again with /login {named}, then send the message again."
        )
    variable = connections.key_in_environment(connection) if connection is not None else ""
    if connection is None:
        spec = connections.provider(prefix)
        if spec is None or spec.id != prefix:
            return ""  # not a provider anybody signs in to
        variable = spec.key_env if spec.key_env and os.environ.get(spec.key_env) else ""
    if variable:
        return (
            f"The provider did not accept the API key in {variable}. Sign in with /login "
            f"{prefix}, and the key given there is used in its place, or correct the "
            "variable and start again. Then send the message again."
        )
    return (
        f"The provider did not accept the API key. Sign in again with /login {prefix}, "
        "then send the message again."
    )


def _teach_responses_pictures() -> bool:
    """Have the SDK's OCI responses transport send an embedded picture as a picture.

    That transport sends a message's text as it is, so a picture embedded in
    it reaches the model as a page of base64. Its request body is built by one
    function, and this wraps it with :func:`pictures.in_responses_body`. It
    goes away once the transport does this itself; a body it has already
    handled passes through unchanged. Returns whether the transport is now
    known to carry pictures: when its layout is not the expected one, nothing
    is changed and the session treats such a model as unable to see.
    """
    try:
        from locus.models.providers.oci import responses as transport
    except Exception:
        return False
    build = getattr(transport, "build_request_body", None)
    if not callable(build):
        return False
    if getattr(build, "sends_pictures", False):
        return True

    def build_with_pictures(*args: Any, **kwargs: Any) -> Any:
        body = build(*args, **kwargs)
        return pictures.in_responses_body(body) if isinstance(body, dict) else body

    build_with_pictures.sends_pictures = True  # type: ignore[attr-defined]
    transport.build_request_body = build_with_pictures  # type: ignore[attr-defined]
    return True


def carries_pictures(model: Any) -> bool:
    """Whether a picture embedded in a message reaches ``model`` as a picture."""
    if type(model).__name__ != "OCIResponsesModel":
        return True
    return _teach_responses_pictures()


def allowed(model: str, settings: Settings) -> bool:
    """Whether the administrator's settings let ``model`` be used.

    Each pattern is ``provider:model`` with ``*`` for any run of characters;
    a provider's name alone stands for all of its models.
    """
    patterns = settings.allowed_models
    if patterns is None:
        return True
    name = model.strip()
    return any(
        fnmatch.fnmatchcase(name, pattern if ":" in pattern else f"{pattern}:*")
        for pattern in patterns
    )


def not_allowed(model: str, settings: Settings) -> str:
    """What a person is told about a model the administrator does not allow."""
    listed = ", ".join(settings.allowed_models or []) or "none"
    return (
        f"{model} is not among the models your administrator allows on this machine "
        f"({settings.managed}). Allowed: {listed}."
    )


def build_model(
    model: str,
    settings: Settings,
    effort: str | None = None,
    taken: tuple[str, ...] | None = None,
) -> Any:
    """Construct the SDK model for ``model``.

    ``effort`` is how hard it is to think (a level, or ``default``); without
    it the settings say. ``taken`` is the levels the model takes, where its
    provider said so.
    """
    name = validate(model)
    if not allowed(name, settings):
        raise ModelError(not_allowed(name, settings))
    kwargs = provider_kwargs(name, settings, effort, taken)
    if kind_of(name) == "oci" and not _oci_signed_in(kwargs):
        # Said here in plain words: the SDK's own message is about arguments
        # a person never wrote.
        raise ModelError(
            f"{name} is an Oracle Cloud model, and no Oracle Cloud sign-in is set up yet. "
            "Sign in with:  locus login oci"
        )
    try:
        built = get_model(sdk_name(name), **kwargs)
        served = endpoint_of(name)
        if served is not None:
            from locus_code.engine import endpoint_model

            if isinstance(built, endpoint_model.OCIModel):
                return endpoint_model.EndpointModel(built, served.model)
        if kind_of(name) in effort_mod.OPENAI_KINDS - {"oci"}:
            level = effort_held(name, _wanted(settings, effort), taken)
            if level is not None:
                _send_effort(built, level)
        return built
    except ModelError:
        raise
    except Exception as exc:
        raise ModelError(f"Could not set up {name}: {exc}") from exc


#: The window the agent budgets against for a model the SDK has no profile
#: for. Small enough to be true of any current model: the cost of being wrong
#: is an early compaction, not an overflow.
ASSUMED_WINDOW = 128_000


def working_window(details: ModelInfo) -> int:
    """The context window the agent plans with: the model's own, or a safe guess."""
    return details.context_window or ASSUMED_WINDOW


def reply_cap(details: ModelInfo) -> int | None:
    """The ``max_tokens`` to ask for, or ``None`` to leave the provider's own."""
    if details.provider == "demo":
        return None
    most = MAX_THINKING_REPLY_TOKENS if details.provider == "anthropic" else MAX_REPLY_TOKENS
    if details.max_output_tokens is None:
        return MAX_REPLY_TOKENS
    return min(details.max_output_tokens, most)


def choices(current: str, settings: Settings) -> list[str]:
    """The models offered in the picker: the one in use first, no duplicates."""
    offered = [current]
    if settings.model:
        offered.append(settings.model)
    offered.extend(settings.models)
    offered.extend(SUGGESTED.get(provider_of(current), ()))
    # Every provider signed in to, so that /model moves between them.
    for connection in connections.load().values():
        if connection.start_model():
            offered.append(connection.start_model())
        offered.extend(SUGGESTED.get(connection.name, ()))
        if connection.name not in SUGGESTED:
            offered.extend(f"{connection.name}:{m}" for m in connection.models[:PICKER_MODELS])
    offered.append(DEMO_MODEL)
    seen: set[str] = set()
    return [
        m
        for m in offered
        # The one in use stays in the list; the rest are what may be chosen.
        if not (m in seen or seen.add(m))  # type: ignore[func-returns-value]
        and (m == current or allowed(m, settings))
    ]


def describe(model: str) -> str:
    """A one-line description for the picker."""
    if provider_of(model) == "demo":
        return "Offline demo: reacts to keywords, calls real tools, needs no credentials"
    try:
        details = info(model)
        held = endpoint_of(model)
    except Exception:
        return ""
    parts = []
    if held is not None:
        parts.append(f"Dedicated AI Cluster, {held.model or 'model not read'}")
    if details.context_window:
        window = details.context_window
        parts.append(
            f"{window / 1_000_000:.3g}M context"
            if window >= 1_000_000
            else f"{window // 1000}K context"
        )
    if details.vision:
        parts.append("vision")
    return " · ".join(parts)
