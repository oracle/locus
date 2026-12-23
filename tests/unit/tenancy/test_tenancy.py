# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The tenancy primitive: identity kinds, strict resolution, the registry."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest


pytest.importorskip("oci")

from locus.tenancy import (
    ApiKeyAuth,
    InstancePrincipalAuth,
    ProfileAuth,
    ResourcePrincipalAuth,
    Tenancy,
    TenancyAuth,
    TenancyConfigError,
    TenancyError,
    TenancyRegistry,
    UnknownTenancyError,
    check_tenancy_name,
)


TENANCY_A = "ocid1.tenancy.oc1..aaaaexamplea"
TENANCY_B = "ocid1.tenancy.oc1..aaaaexampleb"
USER = "ocid1.user.oc1..aaaaexampleuser"
FINGERPRINT = "aa:bb:cc:dd:ee:ff:00:11:22:33:44:55:66:77:88:99"
COMPARTMENT = "ocid1.compartment.oc1..aaaaexamplecompartment"

#: Every process-wide OCI fallback the SDK reads elsewhere. A tenancy must ignore all of them.
HOSTILE_ENV = {
    "OCI_COMPARTMENT_ID": "ocid1.compartment.oc1..fromenvironment",
    "OCI_COMPARTMENT": "ocid1.compartment.oc1..fromenvironment",
    "LOCUS_OCI_REGION": "xx-environment-1",
    "OCI_REGION": "xx-environment-1",
    "LOCUS_OCI_PROFILE": "FROM_ENVIRONMENT",
    "OCI_PROFILE": "FROM_ENVIRONMENT",
    "OCI_AUTH_TYPE": "instance_principal",
    "LOCUS_OCI_AUTH_TYPE": "instance_principal",
    "OCI_CLI_AUTH": "security_token",
}


@pytest.fixture(scope="module")
def pem(tmp_path_factory: pytest.TempPathFactory) -> Path:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    path = tmp_path_factory.mktemp("keys") / "key.pem"
    path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )
    return path


@pytest.fixture
def config_file(tmp_path: Path, pem: Path) -> Path:
    token = tmp_path / "token"
    token.write_text("session-token-value\n")
    path = tmp_path / "config"
    path.write_text(
        f"[ALPHA]\nuser={USER}\nfingerprint={FINGERPRINT}\ntenancy={TENANCY_A}\n"
        f"region=us-alpha-1\nkey_file={pem}\n\n"
        f"[BETA]\nuser={USER}\nfingerprint={FINGERPRINT}\ntenancy={TENANCY_B}\n"
        f"region=eu-beta-1\nkey_file={pem}\n\n"
        f"[SESSION]\nfingerprint={FINGERPRINT}\ntenancy={TENANCY_A}\n"
        f"region=us-alpha-1\nkey_file={pem}\nsecurity_token_file={token}\n"
    )
    return path


@pytest.fixture
def hostile_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in HOSTILE_ENV.items():
        monkeypatch.setenv(name, value)


class _Client:
    def __init__(self, config: dict[str, Any], **kwargs: Any) -> None:
        self.config = config
        self.kwargs = kwargs


# ---------------------------------------------------------------------------- names


@pytest.mark.parametrize("name", ["a", "healthcare", "eu-1", "team.a_b-9", "A" * 128])
def test_a_valid_name_is_returned(name: str) -> None:
    assert check_tenancy_name(name) == name


@pytest.mark.parametrize("name", ["", "-a", ".a", "a/b", "a b", "a..b", "A" * 129, None, 7])
def test_an_invalid_name_is_refused(name: object) -> None:
    with pytest.raises(TenancyConfigError):
        check_tenancy_name(name)


def test_a_tenancy_checks_its_name_and_its_auth() -> None:
    with pytest.raises(TenancyConfigError):
        Tenancy("a/b", ProfileAuth("ALPHA"))
    with pytest.raises(TenancyConfigError, match="auth must be a TenancyAuth"):
        Tenancy("a", "ALPHA")  # type: ignore[arg-type]


def test_errors_share_one_base_and_keep_their_builtin_kinds() -> None:
    assert issubclass(TenancyConfigError, TenancyError)
    assert issubclass(TenancyConfigError, ValueError)
    assert issubclass(UnknownTenancyError, TenancyError)
    assert issubclass(UnknownTenancyError, KeyError)
    assert str(UnknownTenancyError("no tenancy named 'x'")) == "no tenancy named 'x'"
    assert str(UnknownTenancyError()) == ""


# ---------------------------------------------------------------------------- profile


def test_a_profile_names_its_tenancy_and_region(config_file: Path) -> None:
    tenancy = Tenancy("alpha", ProfileAuth("ALPHA", str(config_file)))
    assert tenancy.resolved_tenancy_id() == TENANCY_A
    assert tenancy.resolved_region() == "us-alpha-1"
    assert tenancy.resolved_genai_region() == "us-alpha-1"
    assert tenancy.resolved_compartment() == TENANCY_A


def test_explicit_values_win_over_the_profile(config_file: Path) -> None:
    tenancy = Tenancy(
        "alpha",
        ProfileAuth("ALPHA", str(config_file)),
        region="us-other-1",
        genai_region="us-genai-1",
        compartment_id=COMPARTMENT,
        tenancy_id=TENANCY_B,
    )
    assert tenancy.resolved_region() == "us-other-1"
    assert tenancy.resolved_genai_region() == "us-genai-1"
    assert tenancy.resolved_compartment() == COMPARTMENT
    assert tenancy.resolved_tenancy_id() == TENANCY_B


def test_two_tenancies_resolve_apart_whatever_the_environment_says(
    config_file: Path, hostile_env: None
) -> None:
    alpha = Tenancy("alpha", ProfileAuth("ALPHA", str(config_file)))
    beta = Tenancy("beta", ProfileAuth("BETA", str(config_file)))
    assert (alpha.resolved_region(), alpha.resolved_compartment()) == ("us-alpha-1", TENANCY_A)
    assert (beta.resolved_region(), beta.resolved_compartment()) == ("eu-beta-1", TENANCY_B)


def test_an_api_key_profile_signs_from_the_config_alone(config_file: Path) -> None:
    from oci.signer import Signer

    auth = ProfileAuth("ALPHA", str(config_file))
    config, signer = auth.sdk_config()
    assert signer is None
    assert config["tenancy"] == TENANCY_A
    assert config["region"] == "us-alpha-1"
    assert auth.sdk_config("us-other-1")[0]["region"] == "us-other-1"
    assert isinstance(auth.signer(), Signer)


def test_a_session_profile_signs_with_its_token(config_file: Path) -> None:
    from oci.auth.signers import SecurityTokenSigner

    config, signer = ProfileAuth("SESSION", str(config_file)).sdk_config()
    assert isinstance(signer, SecurityTokenSigner)
    assert config["tenancy"] == TENANCY_A


def test_a_missing_profile_is_a_configuration_error(config_file: Path, tmp_path: Path) -> None:
    with pytest.raises(TenancyConfigError, match="cannot read profile 'NOPE'"):
        ProfileAuth("NOPE", str(config_file)).tenancy_id()
    with pytest.raises(TenancyConfigError, match="cannot read profile"):
        ProfileAuth("ALPHA", str(tmp_path / "absent")).region()
    with pytest.raises(TenancyConfigError):
        ProfileAuth("")


def test_a_client_is_built_for_the_tenancy(config_file: Path, hostile_env: None) -> None:
    tenancy = Tenancy("alpha", ProfileAuth("ALPHA", str(config_file)))
    client = tenancy.client(_Client, timeout=5)
    assert client.config["tenancy"] == TENANCY_A
    assert client.config["region"] == "us-alpha-1"
    assert client.kwargs == {"timeout": 5}
    assert tenancy.client(_Client, region="us-other-1").config["region"] == "us-other-1"

    session = Tenancy("session", ProfileAuth("SESSION", str(config_file)))
    assert session.client(_Client).kwargs["signer"] is not None
    assert session.signer() is not None


# ---------------------------------------------------------------------------- api key


def test_an_api_key_needs_exactly_one_form_of_the_key(pem: Path) -> None:
    with pytest.raises(TenancyConfigError, match="exactly one of"):
        ApiKeyAuth(TENANCY_A, USER, FINGERPRINT)
    with pytest.raises(TenancyConfigError, match="exactly one of"):
        ApiKeyAuth(TENANCY_A, USER, FINGERPRINT, key_file=str(pem), key_content="x")
    with pytest.raises(TenancyConfigError, match="needs user"):
        ApiKeyAuth(TENANCY_A, "", FINGERPRINT, key_file=str(pem))


def test_an_api_key_never_shows_its_key(pem: Path) -> None:
    secret = pem.read_text()
    auth = ApiKeyAuth(TENANCY_A, USER, FINGERPRINT, key_content=secret, pass_phrase="hunter2")  # noqa: S106
    tenancy = Tenancy("alpha", auth, region="us-alpha-1")
    for shown in (repr(auth), repr(tenancy), str(tenancy)):
        assert "PRIVATE KEY" not in shown
        assert "hunter2" not in shown


@pytest.mark.parametrize("form", ["file", "content"])
def test_an_api_key_signs_from_a_file_or_from_its_text(pem: Path, form: str) -> None:
    from oci.signer import Signer

    key = {"key_file": str(pem)} if form == "file" else {"key_content": pem.read_text()}
    auth = ApiKeyAuth(TENANCY_A, USER, FINGERPRINT, **key)
    config, signer = auth.sdk_config("us-alpha-1")
    assert isinstance(signer, Signer)
    assert config == {
        "tenancy": TENANCY_A,
        "user": USER,
        "fingerprint": FINGERPRINT,
        "region": "us-alpha-1",
    }
    assert "region" not in auth.sdk_config()[0]
    assert auth.tenancy_id() == TENANCY_A
    assert auth.region() is None


def test_a_tenancy_with_no_region_anywhere_says_so(pem: Path, hostile_env: None) -> None:
    tenancy = Tenancy("alpha", ApiKeyAuth(TENANCY_A, USER, FINGERPRINT, key_file=str(pem)))
    with pytest.raises(TenancyConfigError, match="no region"):
        tenancy.resolved_region()
    with pytest.raises(TenancyConfigError, match="no region"):
        tenancy.client(_Client)


# ---------------------------------------------------------------------------- principals


class _Signer:
    region = "us-principal-1"


@pytest.fixture
def principal_calls(monkeypatch: pytest.MonkeyPatch) -> list[str | None]:
    calls: list[str | None] = []

    def build(*, profile: str | None, auth_type: str | None, config_file: str) -> _Signer:
        assert profile is None
        calls.append(auth_type)
        return _Signer()

    monkeypatch.setattr("locus.models.providers.oci.openai_compat.build_oci_signer", build)
    return calls


@pytest.mark.parametrize(
    ("auth", "kind"),
    [
        (InstancePrincipalAuth(), "instance_principal"),
        (ResourcePrincipalAuth(), "resource_principal"),
        (ResourcePrincipalAuth(oke_workload_identity=True), "oke_workload_identity"),
    ],
)
def test_a_principal_builds_its_own_signer(
    auth: TenancyAuth, kind: str, principal_calls: list[str | None]
) -> None:
    config, signer = auth.sdk_config()
    assert isinstance(signer, _Signer)
    assert config == {"region": "us-principal-1"}
    assert auth.sdk_config("us-other-1")[0] == {"region": "us-other-1"}
    assert principal_calls == [kind, kind]
    assert auth.is_principal
    assert auth.tenancy_id() is None
    assert auth.region() is None


@pytest.mark.parametrize("auth", [InstancePrincipalAuth(), ResourcePrincipalAuth()])
def test_a_principal_must_name_the_compartment_it_calls(
    auth: TenancyAuth, hostile_env: None
) -> None:
    with pytest.raises(TenancyConfigError, match="compartment_id is required"):
        Tenancy("target", auth, region="us-alpha-1")
    tenancy = Tenancy("target", auth, region="us-alpha-1", compartment_id=COMPARTMENT)
    assert tenancy.resolved_compartment() == COMPARTMENT
    assert tenancy.resolved_tenancy_id() is None


def test_a_tenancy_with_no_compartment_and_no_tenancy_ocid_says_so() -> None:
    class Bare(TenancyAuth):
        pass

    tenancy = Tenancy("bare", Bare(), region="us-alpha-1")
    with pytest.raises(TenancyConfigError, match="no compartment_id"):
        tenancy.resolved_compartment()


def test_the_base_auth_is_abstract() -> None:
    base = TenancyAuth()
    with pytest.raises(NotImplementedError):
        base.signer()
    with pytest.raises(NotImplementedError):
        base.sdk_config()
    assert not base.is_principal


# ---------------------------------------------------------------------------- labels


def test_labels_select_and_cannot_be_changed(config_file: Path) -> None:
    source = {"data": "phi", "tier": 1}
    tenancy = Tenancy("alpha", ProfileAuth("ALPHA", str(config_file)), labels=source)  # type: ignore[arg-type]
    source["data"] = "changed"
    assert tenancy.labels == {"data": "phi", "tier": "1"}
    assert tenancy.matches(data="phi")
    assert tenancy.matches(data="phi", tier="1")
    assert not tenancy.matches(data="voter")
    assert tenancy.matches()
    with pytest.raises(TypeError):
        tenancy.labels["data"] = "x"  # type: ignore[index]
    assert {tenancy: 1}[tenancy] == 1


# ---------------------------------------------------------------------------- registry


@pytest.fixture
def registry(config_file: Path) -> TenancyRegistry:
    return TenancyRegistry(
        [
            Tenancy("healthcare", ProfileAuth("ALPHA", str(config_file)), labels={"data": "phi"}),
            Tenancy("political", ProfileAuth("BETA", str(config_file)), labels={"data": "voter"}),
            Tenancy("general", ProfileAuth("ALPHA", str(config_file))),
        ]
    )


def test_a_registry_keeps_the_order_it_was_given(registry: TenancyRegistry) -> None:
    assert registry.names == ("healthcare", "political", "general")
    assert [t.name for t in registry] == ["healthcare", "political", "general"]
    assert len(registry) == 3
    assert "political" in registry
    assert "absent" not in registry
    assert [t.name for t in registry.select(data="voter")] == ["political"]
    assert len(registry.select()) == 3
    assert registry.select(data="none") == ()


def test_an_unknown_name_is_refused(registry: TenancyRegistry) -> None:
    with pytest.raises(UnknownTenancyError, match="no tenancy named 'absent'"):
        registry["absent"]
    with pytest.raises(UnknownTenancyError):
        registry[["unhashable"]]  # type: ignore[index]
    with pytest.raises(UnknownTenancyError):
        registry.resolve("absent")


def test_resolve_takes_a_name_or_a_registered_tenancy(
    registry: TenancyRegistry, config_file: Path
) -> None:
    healthcare = registry["healthcare"]
    assert registry.resolve("healthcare") is healthcare
    assert registry.resolve(healthcare) is healthcare
    stranger = Tenancy("healthcare", ProfileAuth("BETA", str(config_file)))
    with pytest.raises(UnknownTenancyError, match="is not in this registry"):
        registry.resolve(stranger)


def test_a_name_registers_once_and_only_a_tenancy_registers(registry: TenancyRegistry) -> None:
    with pytest.raises(TenancyConfigError, match="already registered"):
        registry.register(registry["general"])
    with pytest.raises(TenancyConfigError, match="not a Tenancy"):
        registry.register("general")  # type: ignore[arg-type]


def test_a_registry_is_read_from_a_document(
    config_file: Path, pem: Path, monkeypatch: pytest.MonkeyPatch, principal_calls: list
) -> None:
    monkeypatch.setenv("DEMO_KEY_PEM", pem.read_text())
    monkeypatch.setenv("DEMO_KEY_PASS", "phrase")
    registry = TenancyRegistry.from_mapping(
        {
            "tenancies": {
                "laptop": {
                    "auth": {
                        "kind": "profile",
                        "profile": "ALPHA",
                        "config_file": str(config_file),
                    },
                    "labels": {"data": "phi"},
                },
                "keyed": {
                    "auth": {
                        "kind": "api_key",
                        "tenancy": TENANCY_B,
                        "user": USER,
                        "fingerprint": FINGERPRINT,
                        "key_env": "DEMO_KEY_PEM",
                        "pass_phrase_env": "DEMO_KEY_PASS",
                    },
                    "region": "eu-beta-1",
                },
                "filed": {
                    "auth": {
                        "kind": "api_key",
                        "tenancy": TENANCY_B,
                        "user": USER,
                        "fingerprint": FINGERPRINT,
                        "key_file": str(pem),
                    },
                    "region": "eu-beta-1",
                },
                "vm": {
                    "auth": {"kind": "instance_principal"},
                    "region": "us-alpha-1",
                    "compartment_id": COMPARTMENT,
                },
                "pod": {
                    "auth": {"kind": "resource_principal", "oke_workload_identity": True},
                    "region": "us-alpha-1",
                    "compartment_id": COMPARTMENT,
                    "genai_region": "us-genai-1",
                    "genai_project": "ocid1.generativeaiproject.oc1..example",
                    "tenancy_id": TENANCY_A,
                },
            }
        }
    )
    assert registry.names == ("laptop", "keyed", "filed", "vm", "pod")
    assert registry["laptop"].resolved_region() == "us-alpha-1"
    assert registry["laptop"].labels == {"data": "phi"}
    keyed = registry["keyed"].auth
    assert isinstance(keyed, ApiKeyAuth)
    assert keyed.key_content == pem.read_text()
    assert keyed.pass_phrase == "phrase"  # noqa: S105
    assert isinstance(registry["vm"].auth, InstancePrincipalAuth)
    pod = registry["pod"]
    assert isinstance(pod.auth, ResourcePrincipalAuth)
    assert pod.auth.oke_workload_identity
    assert pod.resolved_genai_region() == "us-genai-1"
    assert pod.resolved_tenancy_id() == TENANCY_A


@pytest.mark.parametrize(
    ("document", "message"),
    [
        ({}, 'needs a "tenancies" table'),
        ({"tenancies": {"a": "x"}}, "must be a table"),
        ({"tenancies": {"a/b": {}}}, "not a tenancy name"),
        (
            {"tenancies": {"a": {"auth": {"kind": "profile", "profile": "P"}, "zone": 1}}},
            "unknown keys zone",
        ),
        ({"tenancies": {"a": {}}}, "auth must be a table"),
        ({"tenancies": {"a": {"auth": {"kind": "magic"}}}}, "auth kind must be one of"),
        ({"tenancies": {"a": {"auth": {"kind": "profile", "nope": 1}}}}, "auth 'profile'"),
        (
            {"tenancies": {"a": {"auth": {"kind": "api_key", "key_content": "PEM"}}}},
            "must reference a secret, not hold one",
        ),
        (
            {"tenancies": {"a": {"auth": {"kind": "api_key", "pass_phrase": "x"}}}},
            "must reference a secret, not hold one",
        ),
        (
            {
                "tenancies": {
                    "a": {
                        "auth": {
                            "kind": "api_key",
                            "tenancy": TENANCY_A,
                            "user": USER,
                            "fingerprint": FINGERPRINT,
                            "key_env": "LOCUS_TEST_ABSENT_KEY",
                        }
                    }
                }
            },
            "LOCUS_TEST_ABSENT_KEY is not set",
        ),
    ],
)
def test_a_bad_document_is_refused(
    document: dict, message: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LOCUS_TEST_ABSENT_KEY", raising=False)
    with pytest.raises(TenancyConfigError, match=message):
        TenancyRegistry.from_mapping(document)


def test_a_registry_is_read_from_a_toml_file(tmp_path: Path, config_file: Path) -> None:
    path = tmp_path / "tenancies.toml"
    path.write_text(
        "[tenancies.healthcare]\n"
        'region = "us-other-1"\n'
        f'auth = {{ kind = "profile", profile = "ALPHA", config_file = "{config_file}" }}\n'
        "[tenancies.healthcare.labels]\n"
        'data = "phi"\n'
    )
    registry = TenancyRegistry.from_file(path)
    assert registry["healthcare"].resolved_region() == "us-other-1"
    assert registry["healthcare"].matches(data="phi")


def test_an_unreadable_registry_file_is_a_configuration_error(tmp_path: Path) -> None:
    with pytest.raises(TenancyConfigError, match="cannot read the tenancy registry"):
        TenancyRegistry.from_file(tmp_path / "absent.toml")
    broken = tmp_path / "broken.toml"
    broken.write_text("[tenancies\n")
    with pytest.raises(TenancyConfigError, match="cannot read the tenancy registry"):
        TenancyRegistry.from_file(broken)


# ---------------------------------------------------------------------------- models


def test_a_model_is_built_from_the_tenancy(config_file: Path, hostile_env: None) -> None:
    from locus.models.providers.oci.openai_compat import OCIChatCompletionsModel
    from locus.models.providers.oci.responses import OCIResponsesModel

    tenancy = Tenancy(
        "alpha",
        ProfileAuth("ALPHA", str(config_file)),
        genai_region="us-genai-1",
        compartment_id=COMPARTMENT,
        genai_project="ocid1.generativeaiproject.oc1..example",
    )
    chat = tenancy.model("openai.gpt-4.1", temperature=0.0)
    assert isinstance(chat, OCIChatCompletionsModel)
    assert chat.config.compartment_id == COMPARTMENT
    assert chat.config.region == "us-genai-1"
    assert chat.config.profile == "ALPHA"

    responses = tenancy.model("openai.gpt-4.1", api="responses")
    assert isinstance(responses, OCIResponsesModel)
    assert responses.config.compartment_id == COMPARTMENT
    assert responses.config.region == "us-genai-1"


def test_a_model_cannot_be_pointed_away_from_its_tenancy(config_file: Path) -> None:
    tenancy = Tenancy("alpha", ProfileAuth("ALPHA", str(config_file)))
    with pytest.raises(TenancyConfigError, match="compartment_id, profile come from the tenancy"):
        tenancy.model("m", compartment_id=COMPARTMENT, profile="BETA")
    with pytest.raises(TenancyConfigError, match="auth_type"):
        tenancy.model("m", auth_type="instance_principal")
    with pytest.raises(TenancyConfigError, match="api must be one of"):
        tenancy.model("m", api="magic")


def test_each_identity_says_how_a_model_signs(pem: Path) -> None:
    assert InstancePrincipalAuth().model_arguments() == {"auth_type": "instance_principal"}
    assert ResourcePrincipalAuth().model_arguments() == {"auth_type": "resource_principal"}
    assert ResourcePrincipalAuth(oke_workload_identity=True).model_arguments() == {
        "auth_type": "oke_workload_identity"
    }
    with pytest.raises(TenancyConfigError, match="cannot sign model calls yet"):
        ApiKeyAuth(TENANCY_A, USER, FINGERPRINT, key_file=str(pem)).model_arguments()
