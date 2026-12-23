# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The active tenancy, the guard on bound resources, and work across tenancies."""

from __future__ import annotations

import asyncio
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
    TenancyConfigError,
    TenancyMismatchError,
    TenancyResult,
    TenancyRunError,
    across_tenancies,
    current_tenancy,
    tenancy_of,
)
from locus.tenancy.context import activate, bind_to_tenancy, check_active


COMPARTMENT = "ocid1.compartment.oc1..aaaaexamplecompartment"


def make(name: str, **labels: str) -> Tenancy:
    return Tenancy(name, InstancePrincipalAuth(), compartment_id=COMPARTMENT, labels=labels)


A, B, C = make("a"), make("b"), make("c")


# ------------------------------------------------------------------ active tenancy


def test_no_tenancy_is_active_by_default() -> None:
    assert current_tenancy() is None


def test_a_block_runs_in_its_tenancy_and_leaves_it() -> None:
    with A.active() as entered:
        assert entered is A
        assert current_tenancy() is A
        with activate(A):
            assert current_tenancy() is A
        assert current_tenancy() is A
    assert current_tenancy() is None


def test_another_tenancy_cannot_be_entered_while_one_is_active() -> None:
    with A.active():
        with (
            pytest.raises(TenancyMismatchError, match="'b' cannot be entered while 'a'"),
            B.active(),
        ):
            pass  # pragma: no cover
        assert current_tenancy() is A


def test_the_tenancy_is_left_when_the_block_raises() -> None:
    with pytest.raises(RuntimeError), A.active():
        raise RuntimeError("boom")
    assert current_tenancy() is None


async def test_the_active_tenancy_follows_tasks_and_threads() -> None:
    async def read() -> Tenancy | None:
        return current_tenancy()

    with A.active():
        assert await asyncio.create_task(read()) is A
        assert await asyncio.to_thread(current_tenancy) is A


# --------------------------------------------------------------------------- guard


class _Resource:
    def __init__(self, value: int = 0) -> None:
        self.value = value

    def read(self, extra: int = 0) -> int:
        """Read the value."""
        return self.value + extra

    async def fetch(self, extra: int = 0) -> int:
        return self.value + extra

    def unguarded(self) -> str:
        return "free"


def bound(name: str) -> type:
    return bind_to_tenancy(_Resource, name, ("read", "fetch"))


async def test_a_bound_resource_works_in_its_tenancy_and_outside_any() -> None:
    resource = bound("a")(5)
    assert resource.read(1) == 6
    assert await resource.fetch(2) == 7
    with A.active():
        assert resource.read() == 5
        assert await resource.fetch() == 5


async def test_a_bound_resource_refuses_another_tenancy() -> None:
    resource = bound("a")(5)
    with B.active():
        with pytest.raises(TenancyMismatchError, match="_Resource belongs to tenancy 'a'"):
            resource.read()
        with pytest.raises(TenancyMismatchError):
            await resource.fetch()
        assert resource.unguarded() == "free"


def test_a_bound_class_keeps_its_identity_and_is_shared() -> None:
    cls = bound("a")
    assert cls is bound("a")
    assert cls is not bound("b")
    assert cls.__name__ == "_Resource"
    assert issubclass(cls, _Resource)
    assert cls.read.__doc__ == "Read the value."
    assert tenancy_of(cls()) == "a"
    assert tenancy_of(_Resource()) is None


def test_check_active_names_the_resource() -> None:
    check_active("a")
    with B.active(), pytest.raises(TenancyMismatchError, match="this checkpointer belongs"):
        check_active("a", "checkpointer")


# ------------------------------------------------------------------ across tenancies


async def name_of(tenancy: Tenancy) -> str:
    active = current_tenancy()
    assert active is tenancy
    return tenancy.name.upper()


async def test_parallel_runs_each_tenancy_inside_itself() -> None:
    results = await across_tenancies(name_of, [A, B, C])
    assert [r.tenancy.name for r in results] == ["a", "b", "c"]
    assert results.values() == {"a": "A", "b": "B", "c": "C"}
    assert len(results) == 3
    assert all(r.ok and r.seconds >= 0 for r in results)
    assert results["b"].value == "B"
    assert results[C].value == "C"
    assert results.raise_for_failures() is results
    assert current_tenancy() is None
    with pytest.raises(KeyError):
        results["missing"]


async def test_parallel_overlaps_and_sequential_does_not() -> None:
    running = 0
    peak = 0

    async def work(_: Tenancy) -> None:
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.01)
        running -= 1

    await across_tenancies(work, [A, B, C])
    assert peak == 3
    peak = 0
    await across_tenancies(work, [A, B, C], max_concurrency=2)
    assert peak == 2
    peak = 0
    await across_tenancies(work, [A, B, C], mode="sequential")
    assert peak == 1


async def test_sequential_runs_in_the_order_given() -> None:
    order: list[str] = []

    async def work(tenancy: Tenancy) -> None:
        order.append(tenancy.name)

    await across_tenancies(work, [C, A, B], mode="sequential")
    assert order == ["c", "a", "b"]


async def fail_in_b(tenancy: Tenancy) -> str:
    if tenancy.name == "b":
        raise RuntimeError("b is down")
    await asyncio.sleep(0.05)
    return tenancy.name


@pytest.mark.parametrize("mode", ["parallel", "sequential"])
async def test_a_failure_is_recorded_and_the_others_finish(mode: Any) -> None:
    results = await across_tenancies(fail_in_b, [A, B, C], mode=mode)
    assert [r.status for r in results] == ["ok", "failed", "ok"]
    assert isinstance(results["b"].error, RuntimeError)
    assert results.values() == {"a": "a", "c": "c"}
    assert [r.tenancy.name for r in results.failed] == ["b"]
    assert results.skipped == ()
    with pytest.raises(TenancyRunError, match="work failed in: b") as raised:
        results.raise_for_failures()
    assert raised.value.results is results


async def test_sequential_stop_skips_what_has_not_run() -> None:
    results = await across_tenancies(fail_in_b, [A, B, C], mode="sequential", on_error="stop")
    assert [r.status for r in results] == ["ok", "failed", "skipped"]
    assert [r.tenancy.name for r in results.skipped] == ["c"]


async def test_parallel_stop_cancels_what_is_still_running() -> None:
    results = await across_tenancies(fail_in_b, [A, B, C], on_error="stop")
    assert [r.status for r in results] == ["skipped", "failed", "skipped"]


async def test_parallel_stop_without_a_failure_runs_everything() -> None:
    results = await across_tenancies(name_of, [A, B], on_error="stop")
    assert [r.status for r in results] == ["ok", "ok"]


async def test_cancelling_the_caller_cancels_every_tenancy() -> None:
    started = asyncio.Event()
    cancelled: list[str] = []

    async def work(tenancy: Tenancy) -> None:
        started.set()
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.append(tenancy.name)
            raise

    task = asyncio.create_task(across_tenancies(work, [A, B]))
    await started.wait()
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert sorted(cancelled) == ["a", "b"]


async def test_work_across_tenancies_cannot_start_inside_one() -> None:
    with A.active(), pytest.raises(TenancyMismatchError, match="cannot start inside tenancy 'a'"):
        await across_tenancies(name_of, [A, B])


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"mode": "random"}, "mode must be"),
        ({"on_error": "ignore"}, "on_error must be"),
        ({"max_concurrency": 0}, "at least 1"),
    ],
)
async def test_bad_arguments_are_refused(kwargs: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        await across_tenancies(name_of, [A, B], **kwargs)


async def test_a_tenancy_may_be_given_once() -> None:
    with pytest.raises(ValueError, match="given once"):
        await across_tenancies(name_of, [A, make("a")])


async def test_no_tenancies_is_no_results() -> None:
    assert len(await across_tenancies(name_of, [])) == 0


def test_a_result_reports_whether_it_succeeded() -> None:
    assert TenancyResult(A, "ok").ok
    assert not TenancyResult(A, "skipped").ok


# ---------------------------------------------------------------- bound resources


@pytest.fixture
def config_file(tmp_path: Path) -> Path:
    token = tmp_path / "token"
    token.write_text("session-token-value\n")
    path = tmp_path / "config"
    path.write_text(
        "[KEY]\ntenancy=ocid1.tenancy.oc1..aaaaexamplea\nregion=us-alpha-1\n\n"
        f"[SESSION]\ntenancy=ocid1.tenancy.oc1..aaaaexampleb\nregion=eu-beta-1\n"
        f"security_token_file={token}\n"
    )
    return path


def test_sdk_arguments_name_the_identity(config_file: Path) -> None:
    assert ProfileAuth("KEY", str(config_file)).sdk_arguments() == {
        "profile_name": "KEY",
        "config_file": str(config_file),
        "auth_type": "api_key",
    }
    assert ProfileAuth("SESSION", str(config_file)).sdk_arguments()["auth_type"] == (
        "security_token"
    )
    assert InstancePrincipalAuth().sdk_arguments() == {"auth_type": "instance_principal"}
    assert ResourcePrincipalAuth().sdk_arguments() == {"auth_type": "resource_principal"}
    assert ResourcePrincipalAuth(oke_workload_identity=True).sdk_arguments() == {
        "auth_type": "oke_workload_identity"
    }
    direct = ApiKeyAuth(
        tenancy="ocid1.tenancy.oc1..aaaaexamplea",
        user="ocid1.user.oc1..aaaaexampleuser",
        fingerprint="aa:bb",
        key_file="/nonexistent.pem",
    )
    with pytest.raises(TenancyConfigError, match="cannot build this resource yet"):
        direct.sdk_arguments()


async def test_the_embedder_is_of_the_tenancy_and_guarded(
    config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OCI_COMPARTMENT_ID", "ocid1.compartment.oc1..fromenvironment")
    monkeypatch.setenv("OCI_REGION", "xx-environment-1")
    eu = Tenancy("eu", ProfileAuth("SESSION", str(config_file)), genai_region="eu-gen-1")
    embedder = eu.embedder(truncate="END")
    assert tenancy_of(embedder) == "eu"
    assert type(embedder).__name__ == "OCIEmbeddings"
    config = embedder.oci_config
    assert config.model_id == "cohere.embed-v4.0"
    assert config.compartment_id == "ocid1.tenancy.oc1..aaaaexampleb"
    assert config.profile_name == "SESSION"
    assert config.config_file == str(config_file)
    assert config.auth_type == "security_token"
    assert config.truncate == "END"
    assert config.service_endpoint == (
        "https://inference.generativeai.eu-gen-1.oci.oraclecloud.com"
    )
    with A.active(), pytest.raises(TenancyMismatchError, match="belongs to tenancy 'eu'"):
        await embedder.embed_query("text")
    with pytest.raises(TenancyConfigError, match="compartment_id come from the tenancy"):
        eu.embedder(compartment_id="other")


def test_the_model_is_guarded(config_file: Path) -> None:
    us = Tenancy("us", ProfileAuth("KEY", str(config_file)))
    model = us.model("openai.gpt-4.1")
    assert tenancy_of(model) == "us"
    assert type(model).__name__ == "OCIChatCompletionsModel"
