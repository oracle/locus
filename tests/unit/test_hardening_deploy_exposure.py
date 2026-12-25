# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``locus deploy`` serves plain HTTP to the internet only when told to.

The agent server speaks plain HTTP and callers send it a bearer key. A
deployment whose port is reachable from outside its network would carry that
key, and every prompt, unencrypted. So the defaults keep the port inside the
network (a Container Instance admits its VCN only, an OKE load balancer is
internal), and the other shape is one explicit value: ``allow_public_http``
in the Terraform roots, ``service.allowPublicHttp`` in the Helm chart,
``--allow-public-http`` at ``locus deploy init``.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from locus import deploy
from locus.cli import main
from locus.deploy import DeployError, DeployValues


yaml = pytest.importorskip("yaml")

COMPARTMENT = "ocid1.compartment.oc1..aaaaaaaaexample"
REGION = "eu-frankfurt-1"
SERVER_KEY_SECRET = "ocid1.vaultsecret.oc1..serverkey"  # noqa: S105 — a secret OCID placeholder
SUBNET = "ocid1.subnet.oc1..example"

TEMPLATES = deploy.templates_root()
CONTAINER_INSTANCES = TEMPLATES / "terraform" / "container-instances"
OKE = TEMPLATES / "terraform" / "oke"
CHART = TEMPLATES / "helm" / "locus-agent"

OPT_IN = r"variables\.allow_public_http: true"


def _values(target: str = "container-instances", **variables: Any) -> DeployValues:
    return DeployValues(
        target=target, compartment_id=COMPARTMENT, region=REGION, variables=variables
    )


def _variable(text: str, name: str) -> str:
    """The ``variable "<name>" { ... }`` block of a ``variables.tf``."""
    match = re.search(rf'^variable "{name}" \{{\n(.*?)^\}}', text, flags=re.MULTILINE | re.DOTALL)
    assert match is not None, f"variable {name!r} is not declared"
    return match.group(1)


# ── the values file and the checks `plan` and `apply` run first ──────────────


def test_a_new_container_instance_is_not_reachable_from_outside_its_network() -> None:
    seeded = deploy._DEFAULT_VARIABLES["container-instances"]
    assert seeded["allow_public_http"] is False
    assert seeded["ingress_cidr"] is None
    # What reaches Terraform: the opt-in as false, and no ingress range of its own.
    tfvars = _values(**seeded).tfvars("example.ocir.io/ns/agent:1")
    assert tfvars["allow_public_http"] is False
    assert "ingress_cidr" not in tfvars
    assert "assign_public_ip" not in tfvars


def test_a_new_oke_release_is_not_reachable_from_outside_its_network() -> None:
    assert deploy._DEFAULT_VARIABLES["oke"]["allow_public_http"] is False


def test_the_default_container_instance_passes_without_any_opt_in() -> None:
    _values().check_required_variables()
    _values(create_network=True).check_required_variables()
    _values(create_network=False, subnet_id=SUBNET).check_required_variables()
    _values(
        create_network=False, subnet_id=SUBNET, assign_public_ip=False
    ).check_required_variables()


@pytest.mark.parametrize("cidr", ["0.0.0.0/0", "203.0.113.0/24", "10.0.0.0/8"])
def test_an_ingress_range_of_its_own_needs_the_opt_in(cidr: str) -> None:
    """The network the root creates has no route but the internet's: a range is a public one."""
    with pytest.raises(DeployError, match=OPT_IN):
        _values(ingress_cidr=cidr).check_required_variables()
    _values(
        ingress_cidr=cidr, allow_public_http=True, server_api_key_secret_id=SERVER_KEY_SECRET
    ).check_required_variables()


def test_a_public_ip_on_an_existing_subnet_needs_the_opt_in() -> None:
    with pytest.raises(DeployError, match=OPT_IN):
        _values(
            create_network=False, subnet_id=SUBNET, assign_public_ip=True
        ).check_required_variables()
    _values(
        create_network=False,
        subnet_id=SUBNET,
        assign_public_ip=True,
        allow_public_http=True,
        server_api_key_secret_id=SERVER_KEY_SECRET,
    ).check_required_variables()


@pytest.mark.parametrize("value", [False, None, "true", "yes", 1])
def test_only_the_boolean_true_opts_in(value: object) -> None:
    with pytest.raises(DeployError, match=OPT_IN):
        _values(allow_public_http=value, ingress_cidr="0.0.0.0/0").check_required_variables()


def test_public_plain_http_still_needs_a_bearer_key() -> None:
    message = r"variables\.server_api_key_secret_id .* or variables\.allow_unauthenticated: true"
    with pytest.raises(DeployError, match=message):
        _values(allow_public_http=True).check_required_variables()
    _values(
        allow_public_http=True, server_api_key_secret_id=SERVER_KEY_SECRET
    ).check_required_variables()
    _values(allow_public_http=True, allow_unauthenticated=True).check_required_variables()


def test_the_refusal_says_what_crosses_the_network_unencrypted() -> None:
    with pytest.raises(DeployError) as refused:
        _values(ingress_cidr="0.0.0.0/0").check_required_variables()
    message = str(refused.value)
    assert "plain HTTP" in message
    assert "bearer key" in message


# ── `locus deploy init` ──────────────────────────────────────────────────────


def _init(tmp_path: Path, *args: str) -> int:
    return main(
        [
            "deploy",
            "init",
            str(tmp_path / "deploy"),
            "--compartment-id",
            COMPARTMENT,
            "--region",
            REGION,
            "--server-api-key-secret-id",
            SERVER_KEY_SECRET,
            *args,
        ]
    )


def _written(tmp_path: Path) -> DeployValues:
    return deploy.load_values(tmp_path / "deploy" / deploy.VALUES_FILE)


@pytest.mark.parametrize("target", ["container-instances", "oke"])
def test_init_writes_the_opt_in_as_false(tmp_path: Path, target: str) -> None:
    assert _init(tmp_path, "--target", target) == 0
    assert _written(tmp_path).variables["allow_public_http"] is False


@pytest.mark.parametrize("target", ["container-instances", "oke"])
def test_init_writes_the_opt_in_only_when_asked(tmp_path: Path, target: str) -> None:
    assert _init(tmp_path, "--target", target, "--allow-public-http") == 0
    assert _written(tmp_path).variables["allow_public_http"] is True


def test_init_refuses_the_opt_in_for_a_target_with_no_address_of_its_own(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _init(tmp_path, "--target", "functions", "--allow-public-http") == 2
    assert "--allow-public-http" in capsys.readouterr().err
    assert not (tmp_path / "deploy" / deploy.VALUES_FILE).exists()


def test_a_dry_run_of_the_defaults_hands_terraform_no_public_shape(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _init(tmp_path) == 0
    assert main(["deploy", "plan", str(tmp_path / "deploy"), "--dry-run"]) == 0
    capsys.readouterr()
    tfvars = json.loads(
        (
            tmp_path / "deploy" / "terraform" / "container-instances" / "locus.auto.tfvars.json"
        ).read_text()
    )
    assert tfvars["allow_public_http"] is False
    assert "ingress_cidr" not in tfvars


# ── a deployment directory written before the opt-in existed ────────────────


def _forget_the_opt_in(path: Path) -> None:
    """Make ``path`` read like the copy an earlier ``init`` wrote: no opt-in in it."""
    text = path.read_text()
    assert "allow_public_http" in text or "allowPublicHttp" in text
    path.write_text(
        text.replace("allow_public_http", "another_name").replace("allowPublicHttp", "anotherName")
    )


@pytest.mark.parametrize(
    ("target", "stale"),
    [
        ("container-instances", "terraform/container-instances/variables.tf"),
        ("oke", "terraform/oke/variables.tf"),
        ("oke", "helm/locus-agent/templates/service.yaml"),
    ],
)
@pytest.mark.parametrize("action", ["plan", "apply"])
def test_a_directory_whose_roots_predate_the_opt_in_is_refreshed_first(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], target: str, stale: str, action: str
) -> None:
    """``plan`` and ``apply`` run the directory's copy of the roots: an old copy is public."""
    assert _init(tmp_path, "--target", target) == 0
    dest = tmp_path / "deploy"
    values = dest / deploy.VALUES_FILE
    values.write_text(values.read_text().replace("cluster_id: null", "cluster_id: ocid1.cluster"))
    _forget_the_opt_in(dest / stale)
    capsys.readouterr()

    assert main(["deploy", action, str(dest), "--dry-run"]) == 2

    printed = capsys.readouterr()
    assert "locus deploy init" in printed.err
    assert stale in printed.err
    assert "terraform" not in printed.out, "no command was printed, so none would have run"
    assert not (dest / "terraform" / target / "locus.auto.tfvars.json").exists()


def test_a_directory_whose_roots_predate_the_opt_in_can_still_be_destroyed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _init(tmp_path) == 0
    dest = tmp_path / "deploy"
    _forget_the_opt_in(dest / "terraform" / "container-instances" / "variables.tf")
    assert main(["deploy", "destroy", str(dest), "--dry-run"]) == 0
    assert "destroy" in capsys.readouterr().out


def test_a_refreshed_directory_plans_again(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Running ``init`` again brings the roots back and keeps the values file."""
    assert _init(tmp_path) == 0
    dest = tmp_path / "deploy"
    values = dest / deploy.VALUES_FILE
    values.write_text(values.read_text().replace("memory_gbs: 4", "memory_gbs: 8"))
    _forget_the_opt_in(dest / "terraform" / "container-instances" / "variables.tf")
    assert main(["deploy", "plan", str(dest), "--dry-run"]) == 2

    assert _init(tmp_path) == 0
    capsys.readouterr()

    assert main(["deploy", "plan", str(dest), "--dry-run"]) == 0
    assert "memory_gbs: 8" in values.read_text()


# ── the Container Instances root ─────────────────────────────────────────────


def test_the_container_instances_root_declares_the_opt_in_off() -> None:
    variables = (CONTAINER_INSTANCES / "variables.tf").read_text()
    opt_in = _variable(variables, "allow_public_http")
    assert re.search(r"default\s+= false", opt_in)
    assert re.search(r"nullable\s+= false", opt_in)
    assert "plain HTTP" in opt_in
    # Neither knob opens the port by default any more.
    assert re.search(r"default\s+= null", _variable(variables, "ingress_cidr"))
    assert re.search(r"default\s+= null", _variable(variables, "assign_public_ip"))
    assert '"0.0.0.0/0"' not in _variable(variables, "ingress_cidr").split("validation")[0]


def test_each_public_knob_of_the_root_is_refused_without_the_opt_in() -> None:
    variables = (CONTAINER_INSTANCES / "variables.tf").read_text()
    ingress = _variable(variables, "ingress_cidr")
    assert "var.allow_public_http || var.ingress_cidr == null" in ingress
    public_ip = _variable(variables, "assign_public_ip")
    assert (
        "var.allow_public_http || var.create_network || var.assign_public_ip != true" in public_ip
    )
    for block in (ingress, public_ip):
        assert "allow_public_http = true" in block  # the error message names the way out


def test_the_root_admits_the_vcn_only_unless_opted_in() -> None:
    main_tf = (CONTAINER_INSTANCES / "main.tf").read_text()
    assert re.search(
        r"ingress_cidr\s+= var\.allow_public_http "
        r'\? coalesce\(var\.ingress_cidr, "0\.0\.0\.0/0"\) : var\.vcn_cidr\n',
        main_tf,
    )
    assert re.search(r"source\s+= local\.ingress_cidr\n", main_tf)
    assert not re.search(r"source\s+= var\.ingress_cidr", main_tf)
    assert re.search(r"is_public_ip_assigned\s+= local\.assign_public_ip\n", main_tf)
    assert not re.search(r"is_public_ip_assigned\s+= var\.assign_public_ip", main_tf)


def test_the_url_the_root_prints_is_the_private_one_unless_opted_in() -> None:
    main_tf = (CONTAINER_INSTANCES / "main.tf").read_text()
    url = main_tf[main_tf.index('output "url"') :]
    url = url[: url.index("\n}\n")]
    assert "local.public_http ?" in url
    assert "data.oci_core_vnic.primary.private_ip_address}:${var.port}" in url


# ── the OKE root and the Helm chart ──────────────────────────────────────────


def test_the_oke_root_passes_its_opt_in_to_the_chart() -> None:
    variables = (OKE / "variables.tf").read_text()
    opt_in = _variable(variables, "allow_public_http")
    assert re.search(r"default\s+= false", opt_in)
    assert "plain HTTP" in opt_in
    main_tf = (OKE / "main.tf").read_text()
    assert re.search(r"allowPublicHttp\s+= var\.allow_public_http", main_tf)


def test_the_chart_s_opt_in_is_off() -> None:
    values = yaml.safe_load((CHART / "values.yaml").read_text())
    assert values["service"]["allowPublicHttp"] is False


INTERNAL = {
    "service.beta.kubernetes.io/oci-load-balancer-internal": "true",
    "oci-network-load-balancer.oraclecloud.com/internal": "true",
}

_SETS = [
    "--set",
    "image.repository=example.ocir.io/ns/locus-agent",
    "--set",
    "image.tag=0.1.0",
    "--set",
    "oci.region=eu-frankfurt-1",
]


def _service(*sets: str) -> dict[str, Any]:
    """The Service the chart renders with ``sets`` (``helm template``, nothing installed)."""
    rendered = subprocess.run(  # noqa: S603 — helm with fixed arguments on the bundled chart
        ["helm", "template", "agent", str(CHART), *_SETS, *sets],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert rendered.returncode == 0, rendered.stderr
    documents = [doc for doc in yaml.safe_load_all(rendered.stdout) if doc]
    [service] = [doc for doc in documents if doc["kind"] == "Service"]
    return dict(service)


needs_helm = pytest.mark.skipif(shutil.which("helm") is None, reason="helm is not installed")


@needs_helm
def test_the_chart_s_load_balancer_is_internal_by_default() -> None:
    service = _service()
    assert service["spec"]["type"] == "LoadBalancer"
    assert service["metadata"]["annotations"] == INTERNAL


@needs_helm
def test_the_chart_keeps_the_load_balancer_internal_whatever_the_annotations_say() -> None:
    service = _service(
        "--set-string",
        r"service.annotations.service\.beta\.kubernetes\.io/oci-load-balancer-internal=false",
        "--set-string",
        r"service.annotations.oci\.oraclecloud\.com/load-balancer-type=lb",
    )
    annotations = service["metadata"]["annotations"]
    assert annotations["service.beta.kubernetes.io/oci-load-balancer-internal"] == "true"
    assert annotations["oci-network-load-balancer.oraclecloud.com/internal"] == "true"
    assert annotations["oci.oraclecloud.com/load-balancer-type"] == "lb"


@needs_helm
def test_the_chart_s_load_balancer_is_public_only_with_the_opt_in() -> None:
    service = _service("--set", "service.allowPublicHttp=true")
    assert service["spec"]["type"] == "LoadBalancer"
    assert "annotations" not in service["metadata"]


@needs_helm
@pytest.mark.parametrize(
    "sets",
    [
        ("--set-string", "service.allowPublicHttp=false"),
        ("--set-string", "service.allowPublicHttp=yes"),
        ("--set", "service.allowPublicHttp=null"),
        ("--set", "service.allowPublicHttp=1"),
    ],
)
def test_the_chart_takes_nothing_but_true_for_the_opt_in(sets: tuple[str, str]) -> None:
    assert _service(*sets)["metadata"]["annotations"] == INTERNAL


@needs_helm
def test_a_cluster_ip_service_gets_no_load_balancer_annotations() -> None:
    service = _service("--set", "service.type=ClusterIP")
    assert service["spec"]["type"] == "ClusterIP"
    assert "annotations" not in service["metadata"]
