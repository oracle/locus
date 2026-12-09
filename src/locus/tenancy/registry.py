# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A named set of tenancies. An unknown name is refused; nothing stands in."""

from __future__ import annotations

import os
import tomllib
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path
from typing import Any

from locus.tenancy.auth import (
    ApiKeyAuth,
    InstancePrincipalAuth,
    ProfileAuth,
    ResourcePrincipalAuth,
    TenancyAuth,
)
from locus.tenancy.errors import TenancyConfigError, UnknownTenancyError
from locus.tenancy.tenancy import Tenancy, check_tenancy_name


__all__ = ["TenancyRegistry"]

_TENANCY_KEYS = frozenset(
    {"auth", "region", "genai_region", "compartment_id", "tenancy_id", "genai_project", "labels"}
)
#: Keys an ``auth`` table may not carry: a registry document holds references
#: to secrets (a path, the name of an environment variable), never a secret.
_FORBIDDEN_AUTH_KEYS = frozenset({"key_content", "pass_phrase", "private_key", "password"})


def _auth_from(name: str, spec: object) -> TenancyAuth:
    if not isinstance(spec, Mapping):
        raise TenancyConfigError(f"tenancy {name!r}: auth must be a table")
    data = dict(spec)
    kind = data.pop("kind", None)
    leaked = _FORBIDDEN_AUTH_KEYS & data.keys()
    if leaked:
        raise TenancyConfigError(
            f"tenancy {name!r}: auth must reference a secret, not hold one "
            f"(remove {', '.join(sorted(leaked))}; use key_file or key_env)"
        )
    try:
        if kind == "profile":
            return ProfileAuth(**data)
        if kind == "api_key":
            key_env = data.pop("key_env", None)
            pass_phrase_env = data.pop("pass_phrase_env", None)
            if key_env:
                if key_env not in os.environ:
                    raise TenancyConfigError(
                        f"tenancy {name!r}: environment variable {key_env} is not set"
                    )
                data["key_content"] = os.environ[key_env]
            if pass_phrase_env:
                data["pass_phrase"] = os.environ.get(pass_phrase_env)
            return ApiKeyAuth(**data)
        if kind == "instance_principal":
            return InstancePrincipalAuth(**data)
        if kind == "resource_principal":
            return ResourcePrincipalAuth(**data)
    except TypeError as exc:
        raise TenancyConfigError(f"tenancy {name!r}: auth {kind!r}: {exc}") from exc
    raise TenancyConfigError(
        f"tenancy {name!r}: auth kind must be one of profile, api_key, "
        f"instance_principal, resource_principal (got {kind!r})"
    )


class TenancyRegistry:
    """The tenancies a process may work in, by name.

    Example:
        >>> registry = TenancyRegistry(
        ...     [
        ...         Tenancy("healthcare", ProfileAuth("HEALTH"), labels={"data": "phi"}),
        ...         Tenancy("general", ProfileAuth("GENERAL")),
        ...     ]
        ... )
        >>> registry["healthcare"].name
        'healthcare'
        >>> [t.name for t in registry.select(data="phi")]
        ['healthcare']

    Order is the order of registration and is kept by iteration and by
    :meth:`select`, so a sequence over a registry is deterministic.
    """

    def __init__(self, tenancies: Iterable[Tenancy] = ()) -> None:
        self._tenancies: dict[str, Tenancy] = {}
        for tenancy in tenancies:
            self.register(tenancy)

    def register(self, tenancy: Tenancy) -> Tenancy:
        """Add ``tenancy``. A name already registered is refused."""
        if not isinstance(tenancy, Tenancy):
            raise TenancyConfigError(f"not a Tenancy: {tenancy!r}")
        if tenancy.name in self._tenancies:
            raise TenancyConfigError(f"tenancy {tenancy.name!r} is already registered")
        self._tenancies[tenancy.name] = tenancy
        return tenancy

    def __getitem__(self, name: str) -> Tenancy:
        try:
            return self._tenancies[name]
        except (KeyError, TypeError):
            raise UnknownTenancyError(f"no tenancy named {name!r}") from None

    def resolve(self, tenancy: Tenancy | str) -> Tenancy:
        """A tenancy given as itself or by name, checked against this registry."""
        if isinstance(tenancy, Tenancy):
            if self._tenancies.get(tenancy.name) is not tenancy:
                raise UnknownTenancyError(f"tenancy {tenancy.name!r} is not in this registry")
            return tenancy
        return self[tenancy]

    def __contains__(self, name: object) -> bool:
        return name in self._tenancies

    def __iter__(self) -> Iterator[Tenancy]:
        return iter(tuple(self._tenancies.values()))

    def __len__(self) -> int:
        return len(self._tenancies)

    @property
    def names(self) -> tuple[str, ...]:
        """The registered names, in order of registration."""
        return tuple(self._tenancies)

    def select(self, **labels: str) -> tuple[Tenancy, ...]:
        """The tenancies carrying every given label, in order of registration."""
        return tuple(t for t in self._tenancies.values() if t.matches(**labels))

    @classmethod
    def from_mapping(cls, document: Mapping[str, Any]) -> TenancyRegistry:
        """Build a registry from ``{"tenancies": {name: {...}}}``.

        Each entry takes ``auth`` (a table with ``kind`` and that kind's
        fields) and the optional :class:`Tenancy` fields. An ``api_key``
        identity names its key by ``key_file`` or by ``key_env`` (the
        environment variable holding the PEM text); the document never
        holds the key.
        """
        entries = document.get("tenancies")
        if not isinstance(entries, Mapping):
            raise TenancyConfigError('a registry document needs a "tenancies" table')
        registry = cls()
        for name, spec in entries.items():
            check_tenancy_name(name)
            if not isinstance(spec, Mapping):
                raise TenancyConfigError(f"tenancy {name!r}: must be a table")
            unknown = spec.keys() - _TENANCY_KEYS
            if unknown:
                raise TenancyConfigError(
                    f"tenancy {name!r}: unknown keys {', '.join(sorted(unknown))}"
                )
            fields = {key: spec[key] for key in spec if key != "auth"}
            registry.register(Tenancy(name=name, auth=_auth_from(name, spec.get("auth")), **fields))
        return registry

    @classmethod
    def from_file(cls, path: str | Path) -> TenancyRegistry:
        """Build a registry from a TOML file shaped as :meth:`from_mapping` describes."""
        file = Path(path).expanduser()
        try:
            with file.open("rb") as handle:
                document = tomllib.load(handle)
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise TenancyConfigError(f"cannot read the tenancy registry {file}: {exc}") from exc
        return cls.from_mapping(document)
