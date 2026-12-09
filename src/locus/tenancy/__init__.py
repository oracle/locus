# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""OCI tenancies as a first-class thing an agent run can target.

A :class:`Tenancy` names one OCI tenancy and how to authenticate to it. A
:class:`TenancyRegistry` holds the tenancies a process may work in. Region,
compartment and credentials resolve from the tenancy itself and never from
the process environment, so several tenancies can live in one process.

    from locus.tenancy import ProfileAuth, Tenancy, TenancyRegistry

    registry = TenancyRegistry(
        [
            Tenancy("healthcare", ProfileAuth("HEALTH"), labels={"data": "phi"}),
            Tenancy("general", ProfileAuth("GENERAL")),
        ]
    )
    tenancy = registry["healthcare"]
    object_storage = tenancy.client(oci.object_storage.ObjectStorageClient)

This is not the application-level *tenant* of ``PgCheckpointer(tenant=)``,
``PgMemory`` or ``TenantDecisionRouter``: a tenant is a customer inside one
database, a tenancy is the account the database lives in. A tenancy may hold
many tenants.
"""

from locus.tenancy.auth import (
    ApiKeyAuth,
    InstancePrincipalAuth,
    ProfileAuth,
    ResourcePrincipalAuth,
    TenancyAuth,
)
from locus.tenancy.context import current_tenancy, tenancy_of
from locus.tenancy.errors import (
    TenancyConfigError,
    TenancyError,
    TenancyMismatchError,
    UnknownTenancyError,
)
from locus.tenancy.execution import (
    TenancyResult,
    TenancyResults,
    TenancyRunError,
    across_tenancies,
)
from locus.tenancy.registry import TenancyRegistry
from locus.tenancy.tenancy import Tenancy, check_tenancy_name


__all__ = [
    "ApiKeyAuth",
    "InstancePrincipalAuth",
    "ProfileAuth",
    "ResourcePrincipalAuth",
    "Tenancy",
    "TenancyAuth",
    "TenancyConfigError",
    "TenancyError",
    "TenancyMismatchError",
    "TenancyResult",
    "TenancyResults",
    "TenancyRunError",
    "TenancyRegistry",
    "UnknownTenancyError",
    "across_tenancies",
    "check_tenancy_name",
    "current_tenancy",
    "tenancy_of",
]
