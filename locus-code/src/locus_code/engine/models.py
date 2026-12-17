# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Which model a session runs on, and what is known about it.

A model is a Locus model string, ``provider:model``. Which one a session
starts on is the first of:

1. ``--model`` on the command line
2. ``LOCUS_CODE_MODEL`` in the environment
3. ``model`` in the settings files
4. what the machine has credentials for: OCI, then OpenAI, then Anthropic
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from locus.models import get_model
from locus.models.profiles import profile_for
from locus.models.registry import list_providers, register_provider

from locus_code.engine.demo_model import demo_factory
from locus_code.engine.settings import Settings

DEMO_MODEL = "demo:coder"

#: What each provider starts on when nothing names a model.
PROVIDER_DEFAULTS: dict[str, str] = {
    "oci": "oci:openai.gpt-4.1",
    "openai": "openai:gpt-4.1",
    "anthropic": "anthropic:claude-sonnet-5-5",
}

#: Offered in the picker next to the configured models, per provider in use.
SUGGESTED: dict[str, tuple[str, ...]] = {
    "oci": (
        "oci:openai.gpt-4.1",
        "oci:openai.gpt-5.5",
        "oci:google.gemini-2.5-pro",
        "oci:xai.grok-code-fast-1",
    ),
    "openai": ("openai:gpt-4.1", "openai:gpt-5.5"),
    "anthropic": ("anthropic:claude-sonnet-5-5", "anthropic:claude-opus-5-5"),
}

#: The reply cap asked of a model when its own limit allows it. A provider
#: default of a few thousand tokens cuts a long file write in half.
MAX_REPLY_TOKENS = 16_384


class ModelError(Exception):
    """A model could not be chosen or built. The message is for the person."""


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


def provider_of(model: str) -> str:
    return model.split(":", 1)[0] if ":" in model else ""


def detect_default() -> str | None:
    """A model for the credentials this machine has, or ``None``."""
    oci_config = Path(os.environ.get("OCI_CONFIG_FILE", "~/.oci/config")).expanduser()
    if oci_config.is_file() or os.environ.get("OCI_RESOURCE_PRINCIPAL_VERSION"):
        return PROVIDER_DEFAULTS["oci"]
    if os.environ.get("OPENAI_API_KEY"):
        return PROVIDER_DEFAULTS["openai"]
    if os.environ.get("ANTHROPIC_API_KEY"):
        return PROVIDER_DEFAULTS["anthropic"]
    return None


def choose_model(settings: Settings, requested: str | None = None) -> str:
    """The model string a new session starts on."""
    chosen = requested or os.environ.get("LOCUS_CODE_MODEL") or settings.model or detect_default()
    if not chosen:
        raise ModelError(
            "No model is configured. Set one with --model, the LOCUS_CODE_MODEL environment "
            'variable, or "model" in ~/.locus/settings.json: for example oci:openai.gpt-4.1. '
            f"To try the interface without a model, use --model {DEMO_MODEL}."
        )
    return validate(chosen)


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
            "for example oci:openai.gpt-4.1."
        )
    known = sorted(list_providers())
    if provider not in known:
        hint = ""
        if provider in OPTIONAL_PROVIDERS:
            hint = (
                f' The {provider} provider needs its package: pip install "locus-sdk[{provider}]".'
            )
        raise ModelError(
            f"Unknown model provider {provider!r}.{hint} Available: {', '.join(known)}."
        )
    return name


def info(model: str) -> ModelInfo:
    """Capabilities of ``model`` as the SDK's profiles describe them."""
    if provider_of(model) == "demo":
        return ModelInfo(model, "demo", 200_000, 8_192, "str_replace", False)
    profile = profile_for(model)
    return ModelInfo(
        name=model,
        provider=provider_of(model),
        context_window=profile.context_window,
        max_output_tokens=profile.max_output_tokens,
        edit_format=profile.edit_format or "str_replace",
        vision=bool(profile.vision),
    )


def provider_kwargs(model: str, settings: Settings) -> dict[str, Any]:
    """Keyword arguments for the model's provider, from the settings."""
    kwargs = dict(settings.providers.get(provider_of(model), {}))
    # The settings file speaks in the words people know from the OCI CLI.
    for alias, name in (("compartment", "compartment_id"), ("authType", "auth_type")):
        if alias in kwargs and name not in kwargs:
            kwargs[name] = kwargs.pop(alias)
    return kwargs


def build_model(model: str, settings: Settings) -> Any:
    """Construct the SDK model for ``model``."""
    name = validate(model)
    try:
        return get_model(name, **provider_kwargs(name, settings))
    except ModelError:
        raise
    except Exception as exc:
        raise ModelError(f"Could not set up {name}: {exc}") from exc


def reply_cap(details: ModelInfo) -> int | None:
    """The ``max_tokens`` to ask for, or ``None`` to leave the provider's own."""
    if details.provider == "demo":
        return None
    if details.max_output_tokens is None:
        return MAX_REPLY_TOKENS
    return min(details.max_output_tokens, MAX_REPLY_TOKENS)


def choices(current: str, settings: Settings) -> list[str]:
    """The models offered in the picker: the one in use first, no duplicates."""
    offered = [current]
    if settings.model:
        offered.append(settings.model)
    offered.extend(settings.models)
    offered.extend(SUGGESTED.get(provider_of(current), ()))
    offered.append(DEMO_MODEL)
    seen: set[str] = set()
    return [m for m in offered if not (m in seen or seen.add(m))]  # type: ignore[func-returns-value]


def describe(model: str) -> str:
    """A one-line description for the picker."""
    if provider_of(model) == "demo":
        return "Offline demo: reacts to keywords, calls real tools, needs no credentials"
    try:
        details = info(model)
    except Exception:
        return ""
    parts = []
    if details.context_window:
        window = details.context_window
        parts.append(
            f"{window / 1_000_000:g}M context"
            if window >= 1_000_000
            else f"{window // 1000}K context"
        )
    if details.vision:
        parts.append("vision")
    return " · ".join(parts)
