# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``use_oci`` — open-spec dispatch to any OCI Python SDK operation.

Instead of writing a separate ``@tool`` for every OCI resource (one
for compartments, one for ADBs, one for buckets, …), the agent loop
calls a single tool and the LLM picks the right
``oci.<service>.<Client>.<operation>(...)`` call from
natural-language intent.

Concretely the agent emits a structured tool call of the form::

    use_oci(
        service="identity",
        client="IdentityClient",
        operation="list_compartments",
        parameters={"compartment_id": "ocid1.tenancy.oc1..xxx"},
        region="us-ashburn-1",
        label="Find every compartment in the tenancy",
    )

and the tool resolves that into ``oci.identity.IdentityClient(config)
.list_compartments(**parameters)``, serializes the response, and
returns it as JSON. The OCI SDK has ~190 services, so a single
``use_oci`` covers essentially the whole control plane without any
per-service plumbing.

Safety: read-only, and the model cannot change that
---------------------------------------------------

The model chooses the service, the client, the operation, its parameters
and the region. It does not choose what signs the call or whether the tool
may write: those are bound by the developer when the tool is built
(:func:`create_use_oci_tool`), and are not in the schema the model sees.

What counts as a read is decided by the HTTP verb the SDK declares for the
operation, not by how its name starts:

- ``GET`` and ``HEAD`` operations are reads, except the ones that can
  return secret material (a secret's content, an initial password, a
  Terraform state) and the few that change state when read;
- a short explicit list of queries the services take as ``POST``
  (``search_resources``, ``summarize_metrics_data``, …) are reads;
- everything else is refused, and so is an operation whose verb cannot be
  established. The refusal happens before credentials are loaded.

A developer who needs more has three switches, none of them reachable from
a tool call: ``create_use_oci_tool(allow_operations=[...])`` admits the
operations it names and nothing else; ``allow_mutations=True`` admits every
operation; and the operator can set ``LOCUS_USE_OCI_ALLOW_MUTATIONS=1`` in
the process environment for the same effect. Enforced in code rather than
via an interactive prompt — locus tools must be non-interactive.

The in-process guard is one layer. Pair it with an IAM policy that grants
only ``inspect`` and ``read``, so the service refuses a write whatever
reaches it.
"""

from __future__ import annotations

import datetime as _dt
import importlib
import inspect
import json
import os
import re
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any, cast

from locus.tools.decorator import Tool, tool


# The HTTP verbs an SDK operation can declare. Every generated operation
# holds exactly one of them as a constant (``method = "GET"``).
_HTTP_VERBS: frozenset[str] = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"})

# Verbs that only read.
_READ_VERBS: frozenset[str] = frozenset({"GET", "HEAD"})

# Queries the services take as POST because the question is in the body.
# ``service.operation``; each was checked to change nothing. The list is
# explicit on purpose: a name that sounds like a read is not evidence.
_POST_READ_OPERATIONS: frozenset[str] = frozenset(
    {
        "resource_search.search_resources",
        "loggingsearch.search_logs",
        "monitoring.summarize_metrics_data",
        "monitoring.list_metrics",
        "usage_api.request_summarized_usages",
        "core.get_public_ip_by_ip_address",
        "core.get_public_ip_by_private_ip_id",
        "core.get_all_drg_attachments",
        "core.get_vcn_overlap",
        "core.list_ip_inventory",
    }
)

# GET operations that are not plain reads: reading changes what the next
# reader sees. ``service.operation``.
_STATEFUL_GET_OPERATIONS: frozenset[str] = frozenset({"queue.get_messages"})

# A GET whose name carries one of these can return secret material (or the
# metadata of credentials), so it is not in the read-only set. This screen
# only ever removes operations from the set; a developer admits one by name
# with ``allow_operations``.
_SECRET_WORDS: tuple[str, ...] = (
    "secret",
    "credential",
    "password",
    "token",
    "private_key",
    "tsig_key",
    "encryption_key",
    "install_key",
    "wallet",
    "kubeconfig",
    "tf_state",
    "certificate_bundle",
    "device_config",
)

_MUTATION_OPT_IN_ENV = "LOCUS_USE_OCI_ALLOW_MUTATIONS"

# Where the default tool takes its credentials from when the developer bound
# none: the variables every other OCI switch in the SDK reads.
_PROFILE_ENV = ("LOCUS_OCI_PROFILE", "OCI_PROFILE")
_AUTH_TYPE_ENV = "LOCUS_OCI_AUTH_TYPE"

# A service is one module directly under ``oci``.
_SERVICE_RE = re.compile(r"[a-z][a-z0-9_]*")

_OPERATION_KEY_RE = re.compile(r"[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*")


class _UseOCIError(RuntimeError):
    """Raised for any user-facing failure inside ``use_oci``.

    Surfaces as the tool's error string so the model gets a readable
    message instead of a traceback.
    """


def _http_verb(operation_fn: Any) -> str | None:
    """The HTTP verb an SDK operation declares, or ``None`` when it declares none.

    Read from the function's constants, so nothing is called and no source
    file is needed. More than one verb is as good as none: the operation is
    then not known to be a read.
    """
    code = getattr(operation_fn, "__code__", None)
    if code is None:
        return None
    verbs = {const for const in code.co_consts if isinstance(const, str)} & _HTTP_VERBS
    return next(iter(verbs)) if len(verbs) == 1 else None


def _can_return_secrets(operation: str) -> bool:
    return any(word in operation for word in _SECRET_WORDS)


def _read_refusal(service: str, operation: str, verb: str | None) -> str | None:
    """Why ``operation`` is not a read, in words for the model; ``None`` when it is one.

    The words say what the tool does. They do not say how a developer
    changes it: that is not the model's to ask for.
    """
    key = f"{service}.{operation}"
    if key in _POST_READ_OPERATIONS:
        return None
    if verb is None:
        return (
            f"Operation '{operation}' is refused: it cannot be established as a read, "
            "and this tool runs read operations only."
        )
    if verb not in _READ_VERBS or key in _STATEFUL_GET_OPERATIONS:
        return (
            f"Operation '{operation}' is refused: it is a mutating operation "
            f"(HTTP {verb}), and this tool runs read operations only."
        )
    if _can_return_secrets(operation):
        return (
            f"Operation '{operation}' is refused: it can return secret material, "
            "which this tool does not read."
        )
    return None


def _is_read_only(service: str, operation: str, operation_fn: Any) -> bool:
    """Whether the default, read-only tool runs this operation."""
    return _read_refusal(service, operation, _http_verb(operation_fn)) is None


def _mutations_enabled(explicit: bool) -> bool:
    if explicit:
        return True
    return os.environ.get(_MUTATION_OPT_IN_ENV, "").strip().lower() in {"1", "true", "yes"}


@dataclass(frozen=True)
class _Binding:
    """What the developer fixed when the tool was built. None of it is the model's."""

    profile: str | None = None
    auth_type: str | None = None
    allow_mutations: bool = False
    allow_operations: frozenset[str] = frozenset()

    def resolved_profile(self) -> str:
        """The bound profile, else the environment's, else ``DEFAULT``."""
        if self.profile:
            return self.profile
        for name in _PROFILE_ENV:
            if os.environ.get(name):
                return os.environ[name]
        return "DEFAULT"

    def resolved_auth_type(self) -> str:
        """The bound auth type, else the environment's, else ``api_key``."""
        return self.auth_type or os.environ.get(_AUTH_TYPE_ENV) or "api_key"

    def refusal(self, service: str, operation: str, operation_fn: Any) -> str | None:
        """Why this tool does not run ``operation``; ``None`` when it does."""
        if _mutations_enabled(self.allow_mutations):
            return None
        if f"{service}.{operation}" in self.allow_operations:
            return None
        return _read_refusal(service, operation, _http_verb(operation_fn))


def _load_oci() -> Any:
    try:
        return importlib.import_module("oci")
    except ImportError as exc:
        raise _UseOCIError(
            "The 'oci' SDK is not installed. Install with: "
            "pip install 'locus-sdk[oci]'  (or pip install oci)."
        ) from exc


def _resolve_client_class(oci_mod: Any, service: str, client: str) -> type:
    """The client class ``oci.<service>.<client>``.

    ``service`` is one module directly under ``oci`` and ``client`` one of its
    ``*Client`` classes: the tool reaches service clients, not whatever else
    the package can import.
    """
    try:
        if not _SERVICE_RE.fullmatch(service or ""):
            raise ImportError(f"not a service module name: {service!r}")
        service_mod = importlib.import_module(f"oci.{service}")
    except ImportError as exc:
        # Help the model self-correct: list a few service names so it
        # can re-emit the call with a valid one.
        import pkgutil  # noqa: PLC0415

        services = sorted(
            m.name for m in pkgutil.iter_modules(oci_mod.__path__) if not m.name.startswith("_")
        )
        raise _UseOCIError(
            f"Unknown OCI service '{service}'. The OCI Python SDK has "
            f"{len(services)} service modules under oci.* — examples: "
            f"{', '.join(services[:15])}, … "
            f"Pass the snake_case module name (e.g. 'identity', 'core', "
            f"'database', 'object_storage')."
        ) from exc

    client_cls = getattr(service_mod, client, None) if client.endswith("Client") else None
    if client_cls is None or not isinstance(client_cls, type):
        # List candidate clients in this service to nudge the model.
        candidates = sorted(
            name
            for name in dir(service_mod)
            if name.endswith("Client") and not name.startswith("_")
        )
        raise _UseOCIError(
            f"OCI service 'oci.{service}' has no client class '{client}'. "
            f"Available clients: {', '.join(candidates) or '(none)'}."
        )
    # mypy 3.12 needs the cast to narrow Any → type (no-any-return);
    # mypy 3.14 sees the cast as redundant after the isinstance check.
    # Suppressing both codes keeps both versions green.
    return cast("type", client_cls)  # type: ignore[unused-ignore, redundant-cast]


def _resolve_operation(client_cls: type, client: str, operation: str) -> Any:
    """The function behind ``client.operation``: a public method the class defines."""
    found = (
        None if operation.startswith("_") else inspect.getattr_static(client_cls, operation, None)
    )
    if not inspect.isfunction(found):
        available = _list_operations_on_client(client_cls)
        close = [a for a in available if operation.split("_", 1)[0] in a][:15]
        raise _UseOCIError(
            f"Client '{client}' has no operation '{operation}'. "
            f"Did you mean one of: {', '.join(close) or available[:15]}?"
        )
    return found


def _build_config_and_signer(
    oci_mod: Any,
    profile: str,
    auth_type: str,
    region: str | None,
) -> tuple[dict[str, Any], Any]:
    """Return ``(config, signer)`` suitable for an OCI client constructor.

    For ``api_key`` auth the SDK reads everything from the config dict;
    ``signer`` is ``None``. For ``security_token`` (delegation token
    from ``oci session authenticate``) we build a ``SecurityTokenSigner``
    over the private key referenced by ``key_file`` in the profile.
    """
    auth_type = (auth_type or "api_key").lower()

    if auth_type == "instance_principal":
        signer = oci_mod.auth.signers.InstancePrincipalsSecurityTokenSigner()
        config: dict[str, Any] = {"region": region or signer.region}
        return config, signer

    if auth_type in ("resource_principal", "oke_workload_identity"):
        from locus._oci_auth import resource_principal_signer

        signer = resource_principal_signer(auth_type, oci_module=oci_mod)
        config = {"region": region or signer.region}
        return config, signer

    # File-based profiles (api_key or security_token)
    try:
        config = oci_mod.config.from_file(profile_name=profile)
    except oci_mod.exceptions.ConfigFileNotFound as exc:
        raise _UseOCIError(
            f"OCI config file not found. Looked for profile '{profile}' in ~/.oci/config."
        ) from exc
    except oci_mod.exceptions.ProfileNotFound as exc:
        raise _UseOCIError(f"Profile '{profile}' is not present in ~/.oci/config.") from exc

    if region:
        config["region"] = region

    if auth_type == "security_token":
        token_file = config.get("security_token_file")
        if not token_file:
            raise _UseOCIError(
                f"Profile '{profile}' has no 'security_token_file' — "
                f"either run `oci session authenticate --profile-name "
                f"{profile}` first, or use auth_type='api_key'."
            )
        token = Path(token_file).expanduser().read_text(encoding="utf-8").strip()
        private_key = oci_mod.signer.load_private_key_from_file(config["key_file"])
        signer = oci_mod.auth.signers.SecurityTokenSigner(token, private_key)
        return config, signer

    if auth_type != "api_key":
        raise _UseOCIError(
            f"Unsupported auth_type '{auth_type}'. Use one of: "
            f"api_key, security_token, instance_principal, resource_principal, "
            f"oke_workload_identity."
        )
    return config, None


def _serialize(value: Any) -> Any:
    """Recursively turn an OCI SDK model object into JSON-safe data.

    OCI SDK response models expose an ``attribute_map`` (snake_case
    Python attr → camelCase wire name); we walk it to mirror the
    REST response shape.
    """
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (_dt.date, _dt.datetime)):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (list, tuple, set)):
        return [_serialize(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _serialize(v) for k, v in value.items()}
    attr_map = getattr(value, "attribute_map", None)
    if isinstance(attr_map, dict):
        return {
            wire_name: _serialize(getattr(value, py_attr, None))
            for py_attr, wire_name in attr_map.items()
        }
    return str(value)


def _call_oci(
    binding: _Binding,
    service: str,
    client: str,
    operation: str,
    parameters: dict[str, Any] | None,
    compartment_id: str | None,
    region: str | None,
    label: str,
) -> dict[str, Any]:
    """Run one ``use_oci`` call under a developer's binding.

    The order is the guard: the operation is resolved and weighed first, and
    credentials are loaded only for a call the binding admits.
    """
    parameters = dict(parameters or {})
    if compartment_id and "compartment_id" not in parameters:
        parameters["compartment_id"] = compartment_id

    try:
        oci_mod = _load_oci()
        client_cls = _resolve_client_class(oci_mod, service, client)
        operation_fn = _resolve_operation(client_cls, client, operation)

        refusal = binding.refusal(service, operation, operation_fn)
        if refusal is not None:
            return {
                "status": "error",
                "service": service,
                "client": client,
                "operation": operation,
                "error": refusal,
            }

        config, signer = _build_config_and_signer(
            oci_mod, binding.resolved_profile(), binding.resolved_auth_type(), region
        )

        client_kwargs: dict[str, Any] = {"config": config}
        if signer is not None:
            client_kwargs["signer"] = signer
        instance = client_cls(**client_kwargs)

        response = getattr(instance, operation)(**parameters)
        data = _serialize(getattr(response, "data", response))
        status_code = getattr(response, "status", None)
        request_id = (
            response.headers.get("opc-request-id")
            if hasattr(response, "headers") and response.headers
            else None
        )

        result: dict[str, Any] = {
            "status": "ok",
            "service": service,
            "client": client,
            "operation": operation,
            "region": config.get("region"),
            "data": data,
        }
        if status_code is not None:
            result["http_status"] = status_code
        if request_id:
            result["opc_request_id"] = request_id
        if label:
            result["label"] = label
        return result

    except _UseOCIError as exc:
        return {
            "status": "error",
            "service": service,
            "client": client,
            "operation": operation,
            "error": str(exc),
        }
    except Exception as exc:  # noqa: BLE001 — bubble OCI ServiceError text up
        # OCI's ServiceError prints a structured one-liner with the
        # REST status, opc-request-id, and message — better to surface
        # that verbatim than to swallow it.
        return {
            "status": "error",
            "service": service,
            "client": client,
            "operation": operation,
            "error": f"{type(exc).__name__}: {exc}",
            "parameters_sent": _serialize(parameters),
        }


# The default tool: read-only, signed with the profile and auth type the
# process environment names (else ``DEFAULT`` and ``api_key``).
_DEFAULT_BINDING = _Binding()


@tool(idempotent=True)
def use_oci(
    service: str,
    client: str,
    operation: str,
    parameters: dict[str, Any] | None = None,
    compartment_id: str | None = None,
    region: str | None = None,
    label: str = "",
) -> dict[str, Any]:
    """Call a read operation on any OCI service via the OCI Python SDK.

    This is a single open-specification tool that dispatches to the
    full OCI control plane. Pick the service module, the client class
    inside it, the operation (SDK method name), and the parameters —
    the tool builds the right client with auth, invokes the method,
    and returns the serialized response.

    Read-only. An operation that changes state, or that can return
    secret material, is refused with an error instead of executing.
    Credentials are configured outside this call.

    Args:
        service: OCI service module under ``oci.*`` in snake_case.
            Examples: ``"identity"``, ``"core"``, ``"database"``,
            ``"object_storage"``, ``"vault"``, ``"bastion"``,
            ``"generative_ai"``, ``"functions"``, ``"resource_search"``.
            The OCI Python SDK has ~190 such modules.
        client: Client class inside that module (CamelCase, ends in
            ``Client``). Most services have one — e.g.
            ``"IdentityClient"``, ``"DatabaseClient"``,
            ``"ObjectStorageClient"``. ``core`` has three:
            ``ComputeClient``, ``BlockstorageClient``,
            ``VirtualNetworkClient``.
        operation: SDK method name in snake_case — mirrors the REST
            operation id. Examples: ``"list_compartments"``,
            ``"get_autonomous_database"``, ``"list_buckets"``,
            ``"list_instances"``.
        parameters: Keyword arguments to pass to the operation. For
            list/get calls this is typically ``{"compartment_id": "..."}``
            plus optional filters like ``{"lifecycle_state": "AVAILABLE"}``.
            For most ``get_*`` calls it's the resource OCID, e.g.
            ``{"autonomous_database_id": "ocid1.autonomousdatabase..."}``.
        compartment_id: Convenience — if the operation accepts
            ``compartment_id`` and you didn't put it in ``parameters``,
            it's merged in automatically. Pass the tenancy OCID for
            tenancy-scoped listings, or a specific compartment OCID.
        region: OCI region (e.g. ``"us-ashburn-1"``, ``"us-chicago-1"``,
            ``"ca-toronto-1"``). Falls back to the configured home region.
        label: Free-text hint describing the user-facing intent of the
            call. Surfaces in logs and traces — not sent to OCI.

    Returns:
        A dict with ``status`` (``"ok"`` or ``"error"``), ``operation``,
        ``service``, ``client``, ``region``, and either ``data`` (the
        serialized response) or ``error`` (a human-readable message).

    Examples:
        List every compartment in a tenancy::

            use_oci(
                service="identity",
                client="IdentityClient",
                operation="list_compartments",
                parameters={
                    "compartment_id": "ocid1.tenancy.oc1..xxx",
                    "compartment_id_in_subtree": True,
                },
            )

        Get one Autonomous Database::

            use_oci(
                service="database",
                client="DatabaseClient",
                operation="get_autonomous_database",
                parameters={"autonomous_database_id": "ocid1.autonomousdatabase..."},
                region="ca-toronto-1",
            )

        Free-form search across all resources in a compartment::

            use_oci(
                service="resource_search",
                client="ResourceSearchClient",
                operation="search_resources",
                parameters={
                    "search_details": {
                        "type": "Structured",
                        "query": "query all resources where compartmentId = '...'",
                    }
                },
            )
    """
    return _call_oci(
        _DEFAULT_BINDING, service, client, operation, parameters, compartment_id, region, label
    )


def create_use_oci_tool(
    *,
    profile: str | None = None,
    auth_type: str | None = None,
    allow_mutations: bool = False,
    allow_operations: Iterable[str] = (),
) -> Tool:
    """Build a ``use_oci`` tool with its credentials and its guard fixed.

    The tool has the same name, description and schema as
    :data:`use_oci`. What differs is what the developer binds here, none of
    which a tool call can set or change:

    Args:
        profile: ``~/.oci/config`` profile that signs the calls. ``None``
            reads ``LOCUS_OCI_PROFILE``, then ``OCI_PROFILE``, then uses
            ``DEFAULT``.
        auth_type: One of ``api_key`` (a permanent key), ``security_token``
            (a session from ``oci session authenticate``),
            ``instance_principal``, ``resource_principal`` or
            ``oke_workload_identity``. ``None`` reads ``LOCUS_OCI_AUTH_TYPE``,
            then uses ``api_key``.
        allow_mutations: Admit every operation, writes and secret reads
            included. Off by default. Prefer ``allow_operations``.
        allow_operations: Operations to admit beyond the read-only set, as
            ``"service.operation"`` (``"secrets.get_secret_bundle"``,
            ``"core.instance_action"``). Everything else stays refused.

    Raises:
        ValueError: An ``allow_operations`` entry is not ``service.operation``.

    Example:
        from locus.tools.oci import create_use_oci_tool

        audit = create_use_oci_tool(profile="AUDIT", auth_type="security_token")
        agent = Agent(model=model, tools=[audit, describe_oci])
    """
    allowed = frozenset(allow_operations)
    malformed = sorted(name for name in allowed if not _OPERATION_KEY_RE.fullmatch(name))
    if malformed:
        raise ValueError(
            f"allow_operations entries must be 'service.operation' "
            f"(for example 'object_storage.delete_bucket'); got {malformed}"
        )
    binding = _Binding(
        profile=profile,
        auth_type=auth_type,
        allow_mutations=allow_mutations,
        allow_operations=allowed,
    )

    def use_oci_bound(
        service: str,
        client: str,
        operation: str,
        parameters: dict[str, Any] | None = None,
        compartment_id: str | None = None,
        region: str | None = None,
        label: str = "",
    ) -> dict[str, Any]:
        return _call_oci(
            binding, service, client, operation, parameters, compartment_id, region, label
        )

    # Same tool to the model, another binding behind it.
    return use_oci.model_copy(update={"fn": use_oci_bound})


def _json_str(obj: Any) -> str:
    """Test helper — invoke ``use_oci`` and return its result as JSON."""
    return json.dumps(obj, indent=2, default=str)


# ---------------------------------------------------------------------------
# describe_oci — runtime introspection of the OCI Python SDK
# ---------------------------------------------------------------------------

# OCI docstrings use Sphinx-style param lines:
#   :param str compartment_id: (required)
#       The OCID of the compartment...
#   :param int limit: (optional)
#       Maximum items...
# Type is between ``:param `` and the next space; the ``(required)`` or
# ``(optional)`` marker (when present) is at the start of the description.
_PARAM_RE = re.compile(
    r":param\s+([^\s:]+)\s+([A-Za-z_][A-Za-z0-9_]*):\s*(.*?)(?=\n:|\Z)", re.DOTALL
)


def _parse_operation_doc(doc: str) -> list[dict[str, Any]]:
    """Pull a structured parameter list out of an OCI SDK method docstring."""
    params: list[dict[str, Any]] = []
    for match in _PARAM_RE.finditer(doc or ""):
        type_str, name, description = match.group(1), match.group(2), match.group(3)
        description = inspect.cleandoc(description).strip()
        required = description.lower().startswith("(required)")
        # Strip the leading (required)/(optional) marker for cleanliness.
        description = re.sub(r"^\((required|optional)\)\s*", "", description, flags=re.IGNORECASE)
        params.append(
            {
                "name": name,
                "type": type_str,
                "required": required,
                "description": description[:400],  # truncate verbose descriptions
            }
        )
    return params


def _list_service_modules(oci_mod: Any) -> list[str]:
    import pkgutil  # noqa: PLC0415

    return sorted(
        m.name for m in pkgutil.iter_modules(oci_mod.__path__) if not m.name.startswith("_")
    )


def _list_clients_in_service(service_mod: Any) -> list[str]:
    return sorted(
        name
        for name in dir(service_mod)
        if name.endswith("Client")
        and not name.startswith("_")
        and inspect.isclass(getattr(service_mod, name, None))
    )


def _list_operations_on_client(client_cls: type) -> list[str]:
    return sorted(
        name
        for name, member in inspect.getmembers(client_cls, predicate=inspect.isfunction)
        if not name.startswith("_")
    )


@tool(idempotent=True)
def describe_oci(
    service: str | None = None,
    client: str | None = None,
    operation: str | None = None,
) -> dict[str, Any]:
    """Introspect the OCI Python SDK — discover services, clients, operations, params.

    Use this *before* ``use_oci`` whenever you're unsure what shape the
    call needs to take. It progressively zooms in:

    - No args: list every service module under ``oci.*`` (~190 of them).
    - ``service`` only: list every ``*Client`` class inside that service.
    - ``service`` + ``client``: list every operation (method) on that
      client, separated into the read-only ones ``use_oci`` runs and the
      rest (operations that change state or can return secret material).
    - ``service`` + ``client`` + ``operation``: return the operation's
      parameter schema — name, type, required/optional, description —
      parsed from the OCI SDK docstring, plus a snippet of the human
      description, its HTTP method and whether it is read-only.

    Args:
        service: Snake-case service module name (e.g. ``"identity"``,
            ``"core"``, ``"database"``, ``"object_storage"``).
        client: CamelCase client class name (e.g. ``"IdentityClient"``,
            ``"ComputeClient"``).
        operation: Snake-case operation name (e.g. ``"list_compartments"``).

    Returns:
        A dict whose shape depends on how deep you drilled. Always
        includes ``status``: ``"ok"`` or ``"error"``.

    Examples:
        Discover all services::

            describe_oci()
            # {"status": "ok", "level": "services", "services": ["access_governance_cp", ...]}

        Find clients in a service::

            describe_oci(service="core")
            # {"status": "ok", "level": "clients",
            #  "clients": ["BlockstorageClient", "ComputeClient", "VirtualNetworkClient"]}

        See operation parameter schema::

            describe_oci(
                service="identity",
                client="IdentityClient",
                operation="list_compartments",
            )
            # {"status": "ok", "level": "operation",
            #  "read_only": True,
            #  "parameters": [
            #      {"name": "compartment_id", "type": "str", "required": True, ...},
            #      {"name": "compartment_id_in_subtree", "type": "bool", ...},
            #      ...
            #  ]}
    """
    try:
        oci_mod = _load_oci()
    except _UseOCIError as exc:
        return {"status": "error", "error": str(exc)}

    if service is None:
        services = _list_service_modules(oci_mod)
        return {
            "status": "ok",
            "level": "services",
            "count": len(services),
            "services": services,
        }

    try:
        service_mod = importlib.import_module(f"oci.{service}")
    except ImportError:
        services = _list_service_modules(oci_mod)
        return {
            "status": "error",
            "error": f"No OCI service module named '{service}'.",
            "available_services_sample": services[:30],
            "total_services": len(services),
        }

    if client is None:
        clients = _list_clients_in_service(service_mod)
        return {
            "status": "ok",
            "level": "clients",
            "service": service,
            "clients": clients,
        }

    client_cls = getattr(service_mod, client, None)
    if client_cls is None or not inspect.isclass(client_cls):
        return {
            "status": "error",
            "error": f"OCI service 'oci.{service}' has no client class '{client}'.",
            "available_clients": _list_clients_in_service(service_mod),
        }

    if operation is None:
        ops = _list_operations_on_client(client_cls)
        read = [o for o in ops if _is_read_only(service, o, inspect.getattr_static(client_cls, o))]
        write = [o for o in ops if o not in set(read)]
        return {
            "status": "ok",
            "level": "operations",
            "service": service,
            "client": client,
            "count": len(ops),
            "read_only_operations": read,
            "mutating_operations": write,
        }

    method = getattr(client_cls, operation, None)
    if method is None or not callable(method):
        ops = _list_operations_on_client(client_cls)
        close = [o for o in ops if operation.split("_", 1)[0] in o][:20]
        return {
            "status": "error",
            "error": f"Client '{client}' has no operation '{operation}'.",
            "suggestions": close,
        }

    doc = inspect.getdoc(method) or ""
    summary = doc.split("\n\n", 1)[0].strip() if doc else ""
    parameters = _parse_operation_doc(doc)
    try:
        sig = str(inspect.signature(method))
    except (TypeError, ValueError):
        sig = ""

    return {
        "status": "ok",
        "level": "operation",
        "service": service,
        "client": client,
        "operation": operation,
        "signature": f"{operation}{sig}" if sig else operation,
        "http_method": _http_verb(method),
        "read_only": _is_read_only(service, operation, method),
        "summary": summary[:600],
        "parameters": parameters,
        "required_parameters": [p["name"] for p in parameters if p["required"]],
    }


__all__ = ["create_use_oci_tool", "describe_oci", "use_oci"]
