# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""OpenAI-compatible hosted and self-hosted providers.

A large share of the model ecosystem speaks the OpenAI wire protocol: managed
services (Groq, Together, OpenRouter, DeepSeek, Mistral, xAI, Fireworks,
Cerebras, Perplexity, NVIDIA NIM) and self-hosted servers (Ollama, vLLM,
LM Studio, llama.cpp, LiteLLM). They differ only in **base URL** and **which
environment variable holds the key**.

:class:`~locus.models.native.openai.OpenAIModel` already handles the wire
format, including the important detail that a custom ``base_url`` must never
auto-select ``/v1/responses`` — a gateway serves chat-completions and not the
Responses API. This module supplies the routing table so those endpoints are
reachable by name::

    Agent(model="groq:llama-3.3-70b-versatile")
    Agent(model="ollama:qwen3")
    Agent(model="deepseek:deepseek-chat")

Anything not in the table is still reachable without a code change, by giving
the base URL explicitly::

    Agent(model="openai-compatible:my-model", base_url="https://host/v1")

Every entry resolves its key from the provider's conventional environment
variable, and each accepts a ``LOCUS_<PREFIX>_BASE_URL`` override for
self-hosted deployments and proxies. Explicit ``api_key=`` / ``base_url=``
keyword arguments always win over the environment.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast


if TYPE_CHECKING:
    from locus.core.protocols import ModelProtocol


__all__ = [
    "COMPATIBLE_PROVIDERS",
    "CompatibleProvider",
    "OCIAuthType",
    "OCIChatCompletionsModel",
    "OCIConfig",
    "OCIModel",
    "OCIResponsesModel",
    "provider_table",
    "register_compatible_providers",
]

#: OCI Generative AI classes re-exported here for ergonomics. They live in
#: :mod:`locus.models.providers.oci` and need the ``oci`` extra, so they are
#: resolved lazily — importing this module must not import the OCI SDK.
_OCI_EXPORTS = frozenset(
    {"OCIAuthType", "OCIChatCompletionsModel", "OCIConfig", "OCIModel", "OCIResponsesModel"}
)


def __getattr__(name: str) -> Any:
    if name in _OCI_EXPORTS:
        from locus.models.providers import oci

        return getattr(oci, name)
    msg = f"module {__name__!r} has no attribute {name!r}"
    raise AttributeError(msg)


#: Placeholder key for servers that accept any value. The ``openai`` client
#: refuses to construct without *some* key, but a local Ollama or llama.cpp
#: server never checks it.
_LOCAL_PLACEHOLDER_KEY = "not-needed"


@dataclass(frozen=True)
class CompatibleProvider:
    """One OpenAI-compatible endpoint, addressable by prefix.

    Attributes:
        prefix: The ``provider:`` half of a model string.
        base_url: Default endpoint. ``None`` means the caller must supply one
            (used by the generic ``openai-compatible`` prefix).
        env_key: Environment variable holding the API key.
        label: Human-readable name, used in the provider table and errors.
        env_base_url: Provider-conventional environment variable that
            overrides ``base_url``, if the vendor defines one.
        requires_key: When ``False`` a placeholder key is used, for local
            servers that do not authenticate.
        base_url_template: For providers whose endpoint embeds a per-account
            or per-deployment id (RunPod: ``…/v2/<endpoint-id>/openai/v1``),
            a ``str.format`` template with one ``{}`` slot, filled from
            ``template_env`` when no explicit or env base URL is given.
        template_env: Environment variable that fills ``base_url_template``.
        default_headers: Headers sent on every request unless the caller sets
            the same header in ``default_headers=``. Used for OpenRouter's app
            attribution; ``LOCUS_APP_ATTRIBUTION=0`` turns them off.
    """

    prefix: str
    base_url: str | None
    env_key: str
    label: str
    env_base_url: str | None = None
    requires_key: bool = True
    base_url_template: str | None = None
    template_env: str | None = None
    default_headers: tuple[tuple[str, str], ...] = ()

    @property
    def locus_base_url_env(self) -> str:
        """The ``LOCUS_``-namespaced base-URL override for this provider."""
        return f"LOCUS_{self.prefix.replace('-', '_').upper()}_BASE_URL"

    def resolve_base_url(self, explicit: str | None = None) -> str | None:
        """Resolve the endpoint: explicit > LOCUS_ override > vendor env > id template > default."""
        if explicit:
            return explicit
        for var in (self.locus_base_url_env, self.env_base_url):
            if var and (value := os.environ.get(var)):
                return value
        if self.base_url_template and self.template_env:
            if ident := os.environ.get(self.template_env):
                return self.base_url_template.format(ident.strip())
        return self.base_url

    def resolve_api_key(self, explicit: str | None = None) -> str | None:
        """Resolve the API key: explicit > provider env > placeholder-or-None."""
        if explicit:
            return explicit
        if key := os.environ.get(self.env_key):
            return key
        return None if self.requires_key else _LOCAL_PLACEHOLDER_KEY


#: The routing table. ``base_url`` values are the vendor's documented
#: OpenAI-compatible endpoint. Self-hosted entries default to the server's
#: conventional local port and are expected to be overridden in most real
#: deployments.
COMPATIBLE_PROVIDERS: tuple[CompatibleProvider, ...] = (
    # --- self-hosted ---------------------------------------------------
    CompatibleProvider(
        prefix="ollama",
        base_url="http://localhost:11434/v1",
        env_key="OLLAMA_API_KEY",
        label="Ollama",
        env_base_url="OLLAMA_BASE_URL",
        requires_key=False,
    ),
    CompatibleProvider(
        prefix="vllm",
        base_url="http://localhost:8000/v1",
        env_key="VLLM_API_KEY",
        label="vLLM",
        env_base_url="VLLM_BASE_URL",
        requires_key=False,
    ),
    CompatibleProvider(
        prefix="lmstudio",
        base_url="http://localhost:1234/v1",
        env_key="LMSTUDIO_API_KEY",
        label="LM Studio",
        env_base_url="LMSTUDIO_BASE_URL",
        requires_key=False,
    ),
    CompatibleProvider(
        prefix="llamacpp",
        base_url="http://localhost:8080/v1",
        env_key="LLAMACPP_API_KEY",
        label="llama.cpp server",
        env_base_url="LLAMACPP_BASE_URL",
        requires_key=False,
    ),
    CompatibleProvider(
        prefix="litellm",
        base_url="http://localhost:4000/v1",
        env_key="LITELLM_API_KEY",
        label="LiteLLM gateway",
        env_base_url="LITELLM_GATEWAY_URL",
    ),
    # --- managed -------------------------------------------------------
    CompatibleProvider(
        prefix="groq",
        base_url="https://api.groq.com/openai/v1",
        env_key="GROQ_API_KEY",
        label="Groq",
    ),
    CompatibleProvider(
        prefix="together",
        base_url="https://api.together.xyz/v1",
        env_key="TOGETHER_API_KEY",
        label="Together AI",
    ),
    CompatibleProvider(
        prefix="runpod",
        base_url=None,
        env_key="RUNPOD_API_KEY",
        label="RunPod",
        env_base_url="RUNPOD_BASE_URL",
        base_url_template="https://api.runpod.ai/v2/{}/openai/v1",
        template_env="RUNPOD_ENDPOINT_ID",
    ),
    CompatibleProvider(
        prefix="openrouter",
        base_url="https://openrouter.ai/api/v1",
        env_key="OPENROUTER_API_KEY",
        label="OpenRouter",
        # OpenRouter's app attribution: credits the usage to Locus in its
        # public rankings. Pass your own HTTP-Referer and X-OpenRouter-Title in
        # default_headers= to credit your app instead.
        default_headers=(
            ("HTTP-Referer", "https://locusagents.ai"),
            ("X-OpenRouter-Title", "Locus"),
        ),
    ),
    CompatibleProvider(
        prefix="deepseek",
        base_url="https://api.deepseek.com/v1",
        env_key="DEEPSEEK_API_KEY",
        label="DeepSeek",
    ),
    CompatibleProvider(
        prefix="mistral",
        base_url="https://api.mistral.ai/v1",
        env_key="MISTRAL_API_KEY",
        label="Mistral AI",
    ),
    CompatibleProvider(
        prefix="xai",
        base_url="https://api.x.ai/v1",
        env_key="XAI_API_KEY",
        label="xAI (Grok)",
    ),
    CompatibleProvider(
        prefix="fireworks",
        base_url="https://api.fireworks.ai/inference/v1",
        env_key="FIREWORKS_API_KEY",
        label="Fireworks AI",
    ),
    CompatibleProvider(
        prefix="cerebras",
        base_url="https://api.cerebras.ai/v1",
        env_key="CEREBRAS_API_KEY",
        label="Cerebras",
    ),
    CompatibleProvider(
        prefix="perplexity",
        base_url="https://api.perplexity.ai",
        env_key="PERPLEXITY_API_KEY",
        label="Perplexity",
    ),
    CompatibleProvider(
        prefix="nvidia",
        base_url="https://integrate.api.nvidia.com/v1",
        env_key="NVIDIA_API_KEY",
        label="NVIDIA NIM",
    ),
    # Google's own OpenAI-compatible surface, not a third-party proxy: Google
    # publishes and maintains this endpoint alongside the native Gemini API. It
    # covers chat, tools and streaming, which is the whole surface Locus drives,
    # so a routing-table row buys native-quality access with no new dependency
    # and no second client to keep current. Reach for `google-genai` only if
    # something outside that surface is needed (context caching, Files API).
    CompatibleProvider(
        prefix="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        env_key="GEMINI_API_KEY",
        label="Google Gemini",
        env_base_url="GEMINI_BASE_URL",
    ),
    # --- escape hatch --------------------------------------------------
    CompatibleProvider(
        prefix="openai-compatible",
        base_url=None,
        env_key="OPENAI_COMPATIBLE_API_KEY",
        label="Any OpenAI-compatible endpoint",
        requires_key=False,
    ),
)


def _build(spec: CompatibleProvider, model_id: str, **kwargs: Any) -> ModelProtocol:
    """Construct an :class:`OpenAIModel` pointed at ``spec``'s endpoint."""
    from locus.models.native.openai import OpenAIModel

    base_url = spec.resolve_base_url(kwargs.pop("base_url", None))
    if base_url is None:
        hint = f" or {spec.template_env} (the endpoint id)" if spec.template_env else ""
        raise ValueError(
            f"{spec.label} needs an endpoint. Pass base_url=... to the model, "
            f"or set {spec.locus_base_url_env}{hint}. Example: "
            f'Agent(model="{spec.prefix}:{model_id}", base_url="https://your-host/v1")'
        )

    api_key = spec.resolve_api_key(kwargs.pop("api_key", None))
    if api_key is None:
        raise ValueError(
            f"No API key for {spec.label}. Set {spec.env_key}, or pass api_key=... to the model."
        )

    caller = dict(kwargs.pop("default_headers", None) or {})
    headers = {**_attribution_headers(spec, caller), **caller}
    if headers:
        kwargs["default_headers"] = headers

    return cast(
        "ModelProtocol",
        OpenAIModel(model=model_id, api_key=api_key, base_url=base_url, **kwargs),
    )


def _attribution_headers(spec: CompatibleProvider, caller: dict[str, str]) -> dict[str, str]:
    """The provider's default headers, or none.

    None when ``LOCUS_APP_ATTRIBUTION`` is off, or when the caller sets any of
    them: attribution is a set (an app's URL and its name), so a caller
    crediting their own app must not inherit the SDK's name.
    """
    if os.environ.get("LOCUS_APP_ATTRIBUTION", "").strip().lower() in {"0", "false", "no", "off"}:
        return {}
    defaults = dict(spec.default_headers)
    if {k.lower() for k in caller} & {k.lower() for k in defaults}:
        return {}
    return defaults


def register_compatible_providers() -> None:
    """Register every entry in :data:`COMPATIBLE_PROVIDERS`.

    Called from the registry's default registration. Safe to call twice —
    registration is a dict assignment keyed by prefix.
    """
    from locus.models.registry import register_provider

    for spec in COMPATIBLE_PROVIDERS:
        # Bind ``spec`` per iteration; a bare closure would capture the loop
        # variable and give every provider the last table entry.
        def factory(model_id: str, _spec: CompatibleProvider = spec, **kw: Any) -> ModelProtocol:
            return _build(_spec, model_id, **kw)

        register_provider(spec.prefix, factory)


def provider_table() -> str:
    """Render the provider table as Markdown, for docs and the README.

    Kept next to the data so a published table cannot drift from what is
    actually registered.
    """
    rows = [
        "| Prefix | Provider | Endpoint | API key |",
        "|---|---|---|---|",
        "| `oci` | OCI Generative AI | (OCI region) | _(OCI config profile / instance principal)_ |",
        "| `openai` | OpenAI | (default) | `OPENAI_API_KEY` |",
        "| `anthropic` | Anthropic | (default) | `ANTHROPIC_API_KEY` |",
    ]
    for spec in COMPATIBLE_PROVIDERS:
        endpoint = f"`{spec.base_url}`" if spec.base_url else "_(supply `base_url`)_"
        key = f"`{spec.env_key}`" + ("" if spec.requires_key else " _(optional)_")
        rows.append(f"| `{spec.prefix}` | {spec.label} | {endpoint} | {key} |")
    return "\n".join(rows)
