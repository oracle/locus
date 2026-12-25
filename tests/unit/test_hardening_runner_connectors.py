# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""An API connector call sends the request the gateway admitted, or none.

The gateway admits a connector call by computing the request it will make
(:func:`locus.runner.connectors.api_request`) and binding the decision token
to it. An HTTP client resolves the path segments ``.`` and ``..`` away before
it sends, so a path that holds one would reach the host as a different
request than the one admitted. Such a path is refused where it is computed,
and the runner checks once more before it sends.
"""

# Decision tokens here are test values.
# ruff: noqa: S106

from __future__ import annotations

import httpx
import pytest

from locus.runner import ApiConnector, ApiOperation, ConnectorError, api_request, call_api


CRM = ApiConnector(id="crm", base_url="https://crm.test/api/")


class _Recorder:
    """A transport that keeps every request and answers 200."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(200, json={"ok": True})

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


@pytest.mark.parametrize("value", [".", ".."])
def test_a_path_argument_that_is_a_relative_segment_is_refused(value: str) -> None:
    operation = ApiOperation(path="/v1/customers/{id}/notes")
    with pytest.raises(ConnectorError, match="'id'"):
        api_request(CRM, operation, {"id": value})


@pytest.mark.parametrize(
    "path",
    ["/v1/customers/../admin", "/v1/./customers", "/v1/customers/..", "/v1/customers/."],
)
def test_an_operation_path_with_a_relative_segment_is_refused(path: str) -> None:
    with pytest.raises(ConnectorError, match="relative"):
        api_request(CRM, ApiOperation(path=path), {})


def test_a_base_url_with_a_relative_segment_is_refused() -> None:
    connector = ApiConnector(id="crm", base_url="https://crm.test/api/../internal")
    with pytest.raises(ConnectorError, match="relative"):
        api_request(connector, ApiOperation(path="/v1/customers"), {})


@pytest.mark.parametrize("value", ["...", "..a", "a..", ".hidden", "a.b", "a/..", "%2e%2e"])
def test_dots_inside_a_value_are_ordinary_characters(value: str) -> None:
    operation = ApiOperation(path="/v1/customers/{id}/notes")
    request = api_request(CRM, operation, {"id": value})
    # One segment, written in full: nothing an HTTP client would resolve away.
    segments = request.path.split("/")
    assert len(segments) == 6
    assert "." not in segments
    assert ".." not in segments


async def test_no_request_leaves_for_a_refused_path() -> None:
    seen = _Recorder()
    operation = ApiOperation(path="/v1/customers/{id}/notes")
    with pytest.raises(ConnectorError):
        await call_api(
            CRM, operation, {"id": ".."}, decision_token="dt-1", transport=seen.transport
        )
    assert seen.requests == []


@pytest.mark.parametrize("value", ["c1", "a b", "a/b", "a.b", "...", "%2e%2e", "ünï"])
async def test_the_path_on_the_wire_is_the_path_admitted(value: str) -> None:
    seen = _Recorder()
    operation = ApiOperation(path="/v1/customers/{id}/notes", query=("full",))
    arguments = {"id": value, "full": True}
    admitted = api_request(CRM, operation, arguments)
    await call_api(CRM, operation, arguments, decision_token="dt-1", transport=seen.transport)
    [sent] = seen.requests
    assert sent.url.raw_path.partition(b"?")[0].decode("ascii") == admitted.path
    assert sent.url.host == admitted.host


async def test_a_request_the_client_would_rewrite_is_not_sent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The second check, at the point of sending, whatever computed the request."""
    from locus.runner import connectors

    def rewritten(connector: ApiConnector, operation: ApiOperation, arguments: object) -> object:
        return connectors.ApiRequest(
            method="GET",
            url="https://crm.test/api/v1/customers/../admin",
            host="crm.test",
            path="/api/v1/customers/../admin",
        )

    monkeypatch.setattr(connectors, "api_request", rewritten)
    seen = _Recorder()
    with pytest.raises(ConnectorError, match="not the request"):
        await call_api(
            CRM,
            ApiOperation(path="/v1/customers"),
            {},
            decision_token="dt-1",
            transport=seen.transport,
        )
    assert seen.requests == []
