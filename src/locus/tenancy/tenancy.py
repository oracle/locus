# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""One OCI tenancy: what it is called, how to reach it, where its resources are."""

from __future__ import annotations

import re
from collections.abc import Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from locus.tenancy.auth import TenancyAuth
from locus.tenancy.context import activate, bind_to_tenancy
from locus.tenancy.errors import TenancyConfigError


__all__ = ["Tenancy", "check_tenancy_name"]

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def check_tenancy_name(name: object) -> str:
    """Return ``name`` when it is a valid tenancy name, else raise.

    A name is 1 to 128 characters of letters, digits, ``.``, ``_`` and ``-``,
    starting with a letter or a digit, and never containing ``..``. It is
    safe as a path segment, a metric label and an audit field.
    """
    if not isinstance(name, str) or not _NAME.match(name) or ".." in name:
        raise TenancyConfigError(f"not a tenancy name: {name!r}")
    return name


@dataclass(frozen=True)
class Tenancy:
    """An OCI tenancy a unit of agent work can run against.

    Args:
        name: The handle used in code, events and audit. See
            :func:`check_tenancy_name`.
        auth: How to sign requests to it.
        region: The region of its non-GenAI services. Falls back to the
            region the identity names (a profile's); never to the environment.
        genai_region: The region of its Generative AI endpoint, when it
            differs from ``region``.
        compartment_id: The default compartment for calls. Required when
            ``auth`` is a principal, because a principal's own tenancy is not
            the one being called.
        tenancy_id: The tenancy OCID, when the identity does not already
            name it.
        genai_project: An optional Generative AI project OCID.
        labels: Free-form facts to select on: residency, tier, data class.

    Resolution is strict: a value comes from this object or from its
    identity, and a missing value raises :class:`TenancyConfigError`. Two
    tenancies in one process never share an environment fallback.
    """

    name: str
    auth: TenancyAuth
    region: str | None = None
    genai_region: str | None = None
    compartment_id: str | None = None
    tenancy_id: str | None = None
    genai_project: str | None = None
    labels: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        check_tenancy_name(self.name)
        if not isinstance(self.auth, TenancyAuth):
            raise TenancyConfigError(f"tenancy {self.name!r}: auth must be a TenancyAuth")
        if self.auth.is_principal and not self.compartment_id:
            raise TenancyConfigError(
                f"tenancy {self.name!r}: compartment_id is required with a principal, "
                "whose own tenancy is not necessarily the one being called"
            )
        labels = {str(k): str(v) for k, v in dict(self.labels).items()}
        object.__setattr__(self, "labels", MappingProxyType(labels))

    def __hash__(self) -> int:
        return hash(self.name)

    def resolved_tenancy_id(self) -> str | None:
        """The tenancy OCID: the one given, else the one the identity names."""
        return self.tenancy_id or self.auth.tenancy_id()

    def resolved_compartment(self) -> str:
        """The compartment calls default to: the one given, else the tenancy root."""
        value = self.compartment_id or self.resolved_tenancy_id()
        if not value:
            raise TenancyConfigError(
                f"tenancy {self.name!r}: no compartment_id and no tenancy OCID to fall back to"
            )
        return value

    def resolved_region(self) -> str:
        """The region of non-GenAI services: the one given, else the identity's."""
        value = self.region or self.auth.region()
        if not value:
            raise TenancyConfigError(f"tenancy {self.name!r}: no region")
        return value

    def resolved_genai_region(self) -> str:
        """The region of the Generative AI endpoint; ``region`` when not set apart."""
        return self.genai_region or self.resolved_region()

    def signer(self) -> Any:
        """The OCI request signer for this tenancy."""
        return self.auth.signer()

    def client(self, client_class: type, *, region: str | None = None, **kwargs: Any) -> Any:
        """An OCI SDK client of ``client_class`` signed for this tenancy.

        For a service the SDK does not wrap. ``region`` overrides
        :meth:`resolved_region`; ``kwargs`` go to the client constructor.
        """
        config, signer = self.auth.sdk_config(region or self.resolved_region())
        if signer is not None:
            kwargs.setdefault("signer", signer)
        return client_class(config, **kwargs)

    def model(self, model: str, *, api: str = "chat", **kwargs: Any) -> Any:
        """A Generative AI model of this tenancy.

        ``api="chat"`` returns an
        :class:`~locus.models.providers.oci.OCIChatCompletionsModel`,
        ``api="responses"`` an
        :class:`~locus.models.providers.oci.OCIResponsesModel`. The identity,
        the compartment and the GenAI region are this tenancy's; ``kwargs``
        go to the model class and may not override them.
        """
        from locus.models.providers.oci.openai_compat import OCIChatCompletionsModel
        from locus.models.providers.oci.responses import OCIResponsesModel

        classes: dict[str, type] = {"chat": OCIChatCompletionsModel, "responses": OCIResponsesModel}
        if api not in classes:
            raise TenancyConfigError(f"api must be one of chat, responses (got {api!r})")
        bound = {
            **self.auth.model_arguments(),
            "compartment_id": self.resolved_compartment(),
            "region": self.resolved_genai_region(),
        }
        clash = sorted({"profile", "auth_type", "config_file", *bound} & kwargs.keys())
        if clash:
            raise TenancyConfigError(
                f"tenancy {self.name!r}: {', '.join(clash)} come from the tenancy, not from arguments"
            )
        if self.genai_project and api == "responses":
            kwargs.setdefault("project_ocid", self.genai_project)
        cls = bind_to_tenancy(classes[api], self.name, ("complete", "stream"))
        return cls(model, **bound, **kwargs)

    def embedder(self, model: str = "cohere.embed-v4.0", **kwargs: Any) -> Any:
        """An :class:`~locus.rag.embeddings.oci.OCIEmbeddings` of this tenancy."""
        from locus.rag.embeddings.oci import OCIEmbeddings

        bound = {
            **self.auth.sdk_arguments(),
            "compartment_id": self.resolved_compartment(),
            "service_endpoint": (
                f"https://inference.generativeai.{self.resolved_genai_region()}.oci.oraclecloud.com"
            ),
        }
        clash = sorted(bound.keys() & kwargs.keys())
        if clash:
            raise TenancyConfigError(
                f"tenancy {self.name!r}: {', '.join(clash)} come from the tenancy, not from arguments"
            )
        cls = bind_to_tenancy(
            OCIEmbeddings, self.name, ("embed", "embed_batch", "embed_query", "embed_documents")
        )
        return cls(model_id=model, **bound, **kwargs)

    def active(self) -> AbstractContextManager[Tenancy]:
        """Run a block in this tenancy: ``with tenancy.active(): ...``."""
        return activate(self)

    def matches(self, **labels: str) -> bool:
        """Whether every given label has the given value on this tenancy."""
        return all(self.labels.get(key) == value for key, value in labels.items())
