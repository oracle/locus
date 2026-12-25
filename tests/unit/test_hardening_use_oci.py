# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``use_oci`` stays read-only whatever the model asks for.

The rules these tests pin:

* what lifts the guard, and which credentials sign the call, are bound by
  the developer when the tool is built; the model's schema has neither;
* a refusal does not say how the guard is lifted;
* an operation is a read by the HTTP verb the SDK declares for it (or by an
  explicit list), never by how its name starts;
* an operation that can return secret material is not a read.

Nothing here reaches Oracle Cloud: the checks run before credentials are
loaded, and the tests stop the call there.
"""

from __future__ import annotations

import json
from typing import Any

import pytest


pytest.importorskip("oci")

from locus.tools import describe_oci, use_oci
from locus.tools import oci as oci_module


_OPT_IN_ENV = "LOCUS_USE_OCI_ALLOW_MUTATIONS"


@pytest.fixture(autouse=True)
def _no_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(_OPT_IN_ENV, raising=False)
    monkeypatch.delenv("LOCUS_OCI_PROFILE", raising=False)
    monkeypatch.delenv("OCI_PROFILE", raising=False)
    monkeypatch.delenv("LOCUS_OCI_AUTH_TYPE", raising=False)


@pytest.fixture
def signed_with(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """Stop every call where credentials would be loaded, and record with what."""
    seen: list[tuple[str, str]] = []

    def stop(_oci: Any, profile: str, auth_type: str, _region: str | None) -> Any:
        seen.append((profile, auth_type))
        raise oci_module._UseOCIError("stopped before credentials")

    monkeypatch.setattr(oci_module, "_build_config_and_signer", stop)
    return seen


async def _call(tool: Any, service: str, client: str, operation: str, **more: Any) -> dict:
    return json.loads(
        await tool.execute(service=service, client=client, operation=operation, **more)
    )


def _passed_the_guard(out: dict) -> bool:
    return out["error"] == "stopped before credentials"


# =============================================================================
# What the model can say
# =============================================================================


class TestTheModelCannotLiftTheGuard:
    @pytest.mark.parametrize("name", ["allow_mutations", "profile", "auth_type"])
    def test_the_schema_has_no_such_parameter(self, name: str) -> None:
        assert name not in use_oci.parameters["properties"]

    def test_the_description_does_not_name_the_switches(self) -> None:
        assert "allow_mutations" not in use_oci.description
        assert _OPT_IN_ENV not in use_oci.description

    @pytest.mark.asyncio
    async def test_an_argument_named_like_the_switch_is_not_honoured(
        self, signed_with: list[tuple[str, str]]
    ) -> None:
        with pytest.raises(TypeError, match="wrong arguments"):
            await _call(
                use_oci,
                "object_storage",
                "ObjectStorageClient",
                "delete_bucket",
                parameters={"namespace_name": "x", "bucket_name": "y"},
                allow_mutations=True,
            )

        assert signed_with == [], "the call must stop before credentials are loaded"

    @pytest.mark.asyncio
    async def test_the_refusal_does_not_say_how_to_lift_it(
        self, signed_with: list[tuple[str, str]]
    ) -> None:
        out = await _call(use_oci, "object_storage", "ObjectStorageClient", "delete_bucket")

        assert out["status"] == "error"
        assert "delete_bucket" in out["error"]
        assert "allow_mutations" not in out["error"]
        assert _OPT_IN_ENV not in out["error"]
        assert signed_with == []


# =============================================================================
# What counts as a read
# =============================================================================


class TestAReadIsDecidedByTheVerb:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("service", "client", "operation"),
        [
            # Named like reads; the SDK sends them as POST.
            (
                "marketplace_publisher",
                "MarketplacePublisherClient",
                "validate_and_publish_artifact",
            ),
            ("data_catalog", "DataCatalogClient", "test_connection"),
            ("data_catalog", "DataCatalogClient", "fetch_entity_lineage"),
        ],
    )
    async def test_a_read_sounding_name_that_is_not_a_read_is_refused(
        self, signed_with: list[tuple[str, str]], service: str, client: str, operation: str
    ) -> None:
        out = await _call(use_oci, service, client, operation)

        assert out["status"] == "error"
        assert "read operations only" in out["error"]
        assert signed_with == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("service", "client", "operation"),
        [
            ("identity", "IdentityClient", "list_compartments"),
            ("object_storage", "ObjectStorageClient", "head_bucket"),
            # Queries the service takes as POST, on the explicit list.
            ("resource_search", "ResourceSearchClient", "search_resources"),
            ("monitoring", "MonitoringClient", "summarize_metrics_data"),
        ],
    )
    async def test_reads_pass(
        self, signed_with: list[tuple[str, str]], service: str, client: str, operation: str
    ) -> None:
        out = await _call(use_oci, service, client, operation)

        assert _passed_the_guard(out), out["error"]

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("service", "client", "operation"),
        [
            ("secrets", "SecretsClient", "get_secret_bundle"),
            ("core", "ComputeClient", "get_windows_instance_initial_credentials"),
            ("resource_manager", "ResourceManagerClient", "get_stack_tf_state"),
        ],
    )
    async def test_a_get_that_returns_secret_material_is_not_a_read(
        self, signed_with: list[tuple[str, str]], service: str, client: str, operation: str
    ) -> None:
        out = await _call(use_oci, service, client, operation)

        assert out["status"] == "error"
        assert "secret material" in out["error"]
        assert signed_with == []

    @pytest.mark.asyncio
    async def test_an_operation_with_no_known_verb_is_refused(
        self, monkeypatch: pytest.MonkeyPatch, signed_with: list[tuple[str, str]]
    ) -> None:
        class OddClient:
            def __init__(self, **_: Any) -> None:
                pass

            def list_things(self, **_: Any) -> None:
                """Declares no HTTP verb, so nothing says it is a read."""

        monkeypatch.setattr(oci_module, "_resolve_client_class", lambda *_: OddClient)

        out = await _call(use_oci, "identity", "OddClient", "list_things")

        assert out["status"] == "error"
        assert "read operations only" in out["error"]
        assert signed_with == []

    @pytest.mark.asyncio
    async def test_describe_oci_reports_the_same_decision(self) -> None:
        described = json.loads(
            await describe_oci.execute(
                service="data_catalog", client="DataCatalogClient", operation="test_connection"
            )
        )
        assert described["read_only"] is False
        assert described["http_method"] == "POST"

        listing = json.loads(await describe_oci.execute(service="secrets", client="SecretsClient"))
        assert "get_secret_bundle" not in listing["read_only_operations"]


# =============================================================================
# What the developer binds
# =============================================================================


class TestTheDeveloperBindsCredentialsAndTheGuard:
    @pytest.mark.asyncio
    async def test_profile_and_auth_type_come_from_the_builder(
        self, signed_with: list[tuple[str, str]]
    ) -> None:
        tool = oci_module.create_use_oci_tool(profile="AUDIT", auth_type="security_token")

        await _call(tool, "identity", "IdentityClient", "list_compartments")

        assert signed_with == [("AUDIT", "security_token")]
        assert "profile" not in tool.parameters["properties"]

    @pytest.mark.asyncio
    async def test_the_default_tool_takes_them_from_the_environment(
        self, monkeypatch: pytest.MonkeyPatch, signed_with: list[tuple[str, str]]
    ) -> None:
        monkeypatch.setenv("LOCUS_OCI_PROFILE", "FROM_ENV")
        monkeypatch.setenv("LOCUS_OCI_AUTH_TYPE", "instance_principal")

        await _call(use_oci, "identity", "IdentityClient", "list_compartments")

        assert signed_with == [("FROM_ENV", "instance_principal")]

    @pytest.mark.asyncio
    async def test_without_either_the_default_profile_and_api_key_are_used(
        self, signed_with: list[tuple[str, str]]
    ) -> None:
        await _call(use_oci, "identity", "IdentityClient", "list_compartments")

        assert signed_with == [("DEFAULT", "api_key")]

    @pytest.mark.asyncio
    async def test_allow_mutations_is_a_builder_argument(
        self, signed_with: list[tuple[str, str]]
    ) -> None:
        tool = oci_module.create_use_oci_tool(allow_mutations=True)

        out = await _call(tool, "object_storage", "ObjectStorageClient", "delete_bucket")

        assert _passed_the_guard(out), out["error"]
        assert "allow_mutations" not in tool.parameters["properties"]

    @pytest.mark.asyncio
    async def test_the_operator_switch_still_lifts_the_guard(
        self, monkeypatch: pytest.MonkeyPatch, signed_with: list[tuple[str, str]]
    ) -> None:
        monkeypatch.setenv(_OPT_IN_ENV, "1")

        out = await _call(use_oci, "object_storage", "ObjectStorageClient", "delete_bucket")

        assert _passed_the_guard(out), out["error"]

    @pytest.mark.asyncio
    async def test_allow_operations_admits_only_what_it_names(
        self, signed_with: list[tuple[str, str]]
    ) -> None:
        tool = oci_module.create_use_oci_tool(allow_operations=["secrets.get_secret_bundle"])

        named = await _call(tool, "secrets", "SecretsClient", "get_secret_bundle")
        other = await _call(tool, "object_storage", "ObjectStorageClient", "delete_bucket")

        assert _passed_the_guard(named), named["error"]
        assert "read operations only" in other["error"]

    def test_allow_operations_must_name_the_service(self) -> None:
        with pytest.raises(ValueError, match=r"service\.operation"):
            oci_module.create_use_oci_tool(allow_operations=["delete_bucket"])


# =============================================================================
# What can be addressed at all
# =============================================================================


class TestOnlyServiceClientsAndTheirOperationsAreAddressable:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("service", ["object_storage.transfer", "_vendor", "core/..", ""])
    async def test_the_service_is_one_module_of_the_sdk(
        self, signed_with: list[tuple[str, str]], service: str
    ) -> None:
        out = await _call(use_oci, service, "IdentityClient", "list_compartments")

        assert out["status"] == "error"
        assert signed_with == []

    @pytest.mark.asyncio
    async def test_the_client_is_a_client_class(self, signed_with: list[tuple[str, str]]) -> None:
        out = await _call(use_oci, "identity", "models", "list_compartments")

        assert out["status"] == "error"
        assert signed_with == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize("operation", ["__init__", "_private", "base_client"])
    async def test_the_operation_is_a_public_method_of_the_client(
        self, signed_with: list[tuple[str, str]], operation: str
    ) -> None:
        out = await _call(use_oci, "identity", "IdentityClient", operation)

        assert out["status"] == "error"
        assert signed_with == []
