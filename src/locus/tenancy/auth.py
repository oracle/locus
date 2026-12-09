# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""How a process authenticates to one OCI tenancy.

Four kinds, one per way OCI signs a request:

- :class:`ProfileAuth` — a section of an OCI config file: an API key, or the
  session token the section names. A laptop, a CI job.
- :class:`ApiKeyAuth` — an API key given directly: a harness that holds one
  key per tenancy, each read from a secret store or an environment variable.
- :class:`InstancePrincipalAuth` — the compute instance's own principal.
- :class:`ResourcePrincipalAuth` — a resource principal, or OKE workload
  identity; :mod:`locus._oci_auth` picks the right one for the platform.

A principal belongs to the tenancy the process runs in. It reaches another
tenancy only when that tenancy admits it by IAM policy, and then every call
must name a compartment of the target: a :class:`~locus.tenancy.Tenancy`
built on a principal therefore requires ``compartment_id``.

Nothing here reads a region, a compartment or a profile from the process
environment. Two tenancies in one process must not share a fallback.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

from locus.tenancy.errors import TenancyConfigError


if TYPE_CHECKING:
    from oci.signer import AbstractBaseSigner

__all__ = [
    "ApiKeyAuth",
    "InstancePrincipalAuth",
    "ProfileAuth",
    "ResourcePrincipalAuth",
    "TenancyAuth",
]

_DEFAULT_CONFIG_FILE = "~/.oci/config"


@dataclass(frozen=True)
class TenancyAuth:
    """The way to sign requests to one tenancy. Use one of the four subclasses."""

    #: Whether the signing identity belongs to the tenancy the process runs in,
    #: and not necessarily to the tenancy being called.
    is_principal: ClassVar[bool] = False

    def signer(self) -> AbstractBaseSigner:
        """The OCI request signer for this identity."""
        raise NotImplementedError

    def sdk_config(self, region: str | None = None) -> tuple[dict[str, Any], Any]:
        """``(config, signer)`` for an OCI SDK client constructor.

        ``signer`` is ``None`` when the config dict alone authenticates (an
        API key). ``region`` overrides the identity's own region.
        """
        raise NotImplementedError

    def sdk_arguments(self) -> dict[str, Any]:
        """The ``profile_name`` / ``auth_type`` arguments the SDK-client-based classes take."""
        raise TenancyConfigError(
            f"{type(self).__name__} cannot build this resource yet; use a profile or a principal"
        )

    def model_arguments(self) -> dict[str, Any]:
        """The authentication arguments an OCI model class takes for this identity."""
        raise TenancyConfigError(
            f"{type(self).__name__} cannot sign model calls yet; use a profile or a principal"
        )

    def tenancy_id(self) -> str | None:
        """The OCID of the tenancy this identity belongs to, when it is known without a call."""
        return None

    def region(self) -> str | None:
        """The region this identity is configured for, when it names one."""
        return None


@dataclass(frozen=True)
class ProfileAuth(TenancyAuth):
    """A section of an OCI config file.

    The section's shape picks the signer: a ``security_token_file`` signs with
    the session token (``oci session authenticate``), anything else with the
    section's API key.
    """

    profile: str
    config_file: str = _DEFAULT_CONFIG_FILE

    def __post_init__(self) -> None:
        if not self.profile or not isinstance(self.profile, str):
            raise TenancyConfigError("ProfileAuth needs the name of a config-file profile")

    def _section(self) -> dict[str, Any]:
        from locus.models.providers.oci.openai_compat import _load_profile_config

        try:
            return dict(_load_profile_config(self.profile, self.config_file))
        except Exception as exc:
            raise TenancyConfigError(
                f"cannot read profile {self.profile!r} from {self.config_file}: {exc}"
            ) from exc

    def signer(self) -> AbstractBaseSigner:
        from locus.models.providers.oci.openai_compat import build_oci_signer

        return build_oci_signer(profile=self.profile, auth_type=None, config_file=self.config_file)

    def sdk_config(self, region: str | None = None) -> tuple[dict[str, Any], Any]:
        config = self._section()
        if region:
            config["region"] = region
        signer = self.signer() if config.get("security_token_file") else None
        return config, signer

    def model_arguments(self) -> dict[str, Any]:
        return {"profile": self.profile, "config_file": self.config_file}

    def sdk_arguments(self) -> dict[str, Any]:
        session = bool(self._section().get("security_token_file"))
        return {
            "profile_name": self.profile,
            "config_file": self.config_file,
            "auth_type": "security_token" if session else "api_key",
        }

    def tenancy_id(self) -> str | None:
        value = self._section().get("tenancy")
        return str(value) if value else None

    def region(self) -> str | None:
        value = self._section().get("region")
        return str(value) if value else None


@dataclass(frozen=True)
class ApiKeyAuth(TenancyAuth):
    """An API key given directly, with no config file.

    Give the private key as ``key_file`` (a path) or ``key_content`` (the PEM
    text, for a key read from a secret store). The key never appears in
    ``repr()``.
    """

    tenancy: str
    user: str
    fingerprint: str
    key_file: str | None = None
    key_content: str | None = field(default=None, repr=False)
    pass_phrase: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        for name in ("tenancy", "user", "fingerprint"):
            if not getattr(self, name):
                raise TenancyConfigError(f"ApiKeyAuth needs {name}")
        if bool(self.key_file) == bool(self.key_content):
            raise TenancyConfigError("ApiKeyAuth needs exactly one of key_file, key_content")

    def signer(self) -> AbstractBaseSigner:
        from oci.signer import Signer

        return Signer(
            tenancy=self.tenancy,
            user=self.user,
            fingerprint=self.fingerprint,
            private_key_file_location=(
                str(Path(self.key_file).expanduser()) if self.key_file else None
            ),
            pass_phrase=self.pass_phrase,
            private_key_content=self.key_content,
        )

    def sdk_config(self, region: str | None = None) -> tuple[dict[str, Any], Any]:
        config: dict[str, Any] = {
            "tenancy": self.tenancy,
            "user": self.user,
            "fingerprint": self.fingerprint,
        }
        if region:
            config["region"] = region
        return config, self.signer()

    def tenancy_id(self) -> str | None:
        return self.tenancy


@dataclass(frozen=True)
class InstancePrincipalAuth(TenancyAuth):
    """The principal of the compute instance the process runs on."""

    is_principal: ClassVar[bool] = True

    def signer(self) -> AbstractBaseSigner:
        from locus.models.providers.oci.openai_compat import build_oci_signer

        return build_oci_signer(
            profile=None, auth_type="instance_principal", config_file=_DEFAULT_CONFIG_FILE
        )

    def sdk_config(self, region: str | None = None) -> tuple[dict[str, Any], Any]:
        signer = self.signer()
        return {"region": region or getattr(signer, "region", None)}, signer

    def model_arguments(self) -> dict[str, Any]:
        return {"auth_type": "instance_principal"}

    def sdk_arguments(self) -> dict[str, Any]:
        return {"auth_type": "instance_principal"}


@dataclass(frozen=True)
class ResourcePrincipalAuth(TenancyAuth):
    """A resource principal: Container Instances, Functions, or an OKE pod.

    ``oke_workload_identity=True`` selects the OKE workload-identity signer
    outright; otherwise the platform is detected, as everywhere in the SDK.
    """

    is_principal: ClassVar[bool] = True
    oke_workload_identity: bool = False

    def signer(self) -> AbstractBaseSigner:
        from locus.models.providers.oci.openai_compat import build_oci_signer

        return build_oci_signer(
            profile=None, auth_type=self._kind(), config_file=_DEFAULT_CONFIG_FILE
        )

    def _kind(self) -> str:
        return "oke_workload_identity" if self.oke_workload_identity else "resource_principal"

    def model_arguments(self) -> dict[str, Any]:
        return {"auth_type": self._kind()}

    def sdk_arguments(self) -> dict[str, Any]:
        return {"auth_type": self._kind()}

    def sdk_config(self, region: str | None = None) -> tuple[dict[str, Any], Any]:
        signer = self.signer()
        return {"region": region or getattr(signer, "region", None)}, signer
