# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Errors of the tenancy primitive."""

from __future__ import annotations


__all__ = ["TenancyConfigError", "TenancyError", "TenancyMismatchError", "UnknownTenancyError"]


class TenancyError(Exception):
    """Base class for every tenancy error."""


class TenancyConfigError(TenancyError, ValueError):
    """A tenancy, or the way to authenticate to it, is not fully or validly described."""


class UnknownTenancyError(TenancyError, KeyError):
    """No tenancy is registered under this name. Nothing stands in for it."""

    def __str__(self) -> str:
        return str(self.args[0]) if self.args else ""


class TenancyMismatchError(TenancyError):
    """A resource of one tenancy was used, or a tenancy entered, while another was active."""
