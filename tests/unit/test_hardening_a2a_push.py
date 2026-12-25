# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A2A push notifications: where the server is willing to post, and with what.

The address rule is checked when a webhook is registered and again when each
notification is sent, and the post goes to the address that was checked. Only
globally routable addresses pass. A task takes a bounded number of webhooks,
a webhook may ask for a known authentication scheme only, and the receiver
compares its token in constant time.

Nothing here touches the network: name lookups are stubbed and the posting
client is an in-memory transport.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from locus.a2a import push
from locus.a2a.push import (
    PushNotificationDispatcher,
    PushNotificationError,
    PushNotificationReceiver,
    PushNotificationSettings,
    PushNotificationStore,
    PushVerificationError,
    validate_push_url,
)
from locus.a2a.spec_v1 import A2AV1AuthenticationInfo, A2AV1TaskPushNotificationConfig


PUBLIC = "93.184.215.14"
UPDATE = {
    "statusUpdate": {"taskId": "t1", "contextId": "c", "status": {"state": "TASK_STATE_WORKING"}}
}


class _Resolver:
    """A name lookup that answers from a list, one answer per call."""

    def __init__(self, *answers: list[str]) -> None:
        self._answers = list(answers)
        self.asked: list[str] = []

    def __call__(self, host: str, *args: Any, **kwargs: Any) -> list[Any]:
        self.asked.append(host)
        addresses = self._answers.pop(0) if len(self._answers) > 1 else self._answers[0]
        return [(2, 1, 6, "", (address, 0)) for address in addresses]


def _dispatcher(
    seen: list[httpx.Request], **settings: Any
) -> tuple[PushNotificationDispatcher, PushNotificationStore]:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(202)

    store = PushNotificationStore()
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    options = PushNotificationSettings(http_client=client, max_attempts=1, backoff=0.0, **settings)
    return PushNotificationDispatcher(store, options), store


def _config(url: str = "https://hooks.example.com/a2a", **fields: Any) -> Any:
    return A2AV1TaskPushNotificationConfig(url=url, **fields)


class TestWhichAddressesPass:
    @pytest.mark.parametrize(
        "address",
        [
            "100.64.0.1",  # shared address space
            "100.127.255.254",
            "10.1.2.3",
            "172.16.0.9",
            "192.168.1.20",
            "127.0.0.1",
            "169.254.169.254",
            "0.0.0.0",  # noqa: S104 - an address the guard must refuse
            "198.18.0.1",
            "224.0.0.1",
            "240.0.0.1",
            "::1",
            "fe80::1",
            "fc00::1",
            "::ffff:10.0.0.1",
            "::ffff:127.0.0.1",
            "64:ff9b::a00:1",
            "2002:a00:1::1",
        ],
    )
    def test_an_address_that_is_not_globally_routable_is_refused(self, address: str) -> None:
        host = f"[{address}]" if ":" in address else address
        with pytest.raises(PushNotificationError, match="not a public address"):
            validate_push_url(f"http://{host}/hook")

    @pytest.mark.parametrize("address", ["8.8.8.8", PUBLIC, "2606:4700:4700::1111"])
    def test_a_public_address_passes(self, address: str) -> None:
        host = f"[{address}]" if ":" in address else address
        validate_push_url(f"https://{host}/hook")

    def test_a_name_passes_only_when_every_address_it_has_is_public(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(push.socket, "getaddrinfo", _Resolver([PUBLIC, "100.64.7.7"]))
        with pytest.raises(PushNotificationError, match="not a public address"):
            validate_push_url("https://hooks.example.com/a2a")
        monkeypatch.setattr(push.socket, "getaddrinfo", _Resolver([PUBLIC]))
        validate_push_url("https://hooks.example.com/a2a")


class TestDeliveryChecksAgain:
    async def test_a_name_that_moved_to_a_private_address_is_not_posted_to(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        resolver = _Resolver([PUBLIC], ["10.0.0.5"])
        monkeypatch.setattr(push.socket, "getaddrinfo", resolver)
        seen: list[httpx.Request] = []
        dispatcher, _ = _dispatcher(seen)
        dispatcher.register(
            "t1",
            _config(
                token="webhook-token",  # noqa: S106 - a made-up value
                authentication=A2AV1AuthenticationInfo(scheme="Bearer", credentials="cred"),
            ),
        )
        with caplog.at_level("WARNING", logger="locus.a2a.push"):
            dispatcher.notify("t1", UPDATE)
            await dispatcher.drain()
        assert seen == [], (
            "a notification, with its credentials, was posted after the name "
            "moved to a private address"
        )
        assert len(resolver.asked) >= 2
        assert "not a public address" in caplog.text
        assert "cred" not in caplog.text

    async def test_the_post_goes_to_the_address_that_was_checked(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(push.socket, "getaddrinfo", _Resolver([PUBLIC]))
        seen: list[httpx.Request] = []
        dispatcher, _ = _dispatcher(seen)
        dispatcher.register("t1", _config("https://hooks.example.com:8443/a2a?x=1"))
        dispatcher.notify("t1", UPDATE)
        await dispatcher.drain()
        (request,) = seen
        assert request.url.host == PUBLIC, "the client was left to look the name up again"
        assert request.url.port == 8443
        assert request.url.path == "/a2a"
        assert request.url.query == b"x=1"
        assert request.headers["host"] == "hooks.example.com:8443"
        # The TLS handshake still names, and verifies, the host that was asked for.
        assert request.extensions["sni_hostname"] == "hooks.example.com"

    async def test_an_ipv6_address_is_written_as_a_url_host(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(push.socket, "getaddrinfo", _Resolver(["2606:4700:4700::1111"]))
        seen: list[httpx.Request] = []
        dispatcher, _ = _dispatcher(seen)
        dispatcher.register("t1", _config("https://hooks.example.com/a2a"))
        dispatcher.notify("t1", UPDATE)
        await dispatcher.drain()
        (request,) = seen
        assert request.url.host == "2606:4700:4700::1111"
        assert request.headers["host"] == "hooks.example.com"

    async def test_a_redirect_is_not_followed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(push.socket, "getaddrinfo", _Resolver([PUBLIC]))
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(307, headers={"Location": "http://169.254.169.254/latest"})

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True)
        settings = PushNotificationSettings(http_client=client, max_attempts=1, backoff=0.0)
        dispatcher = PushNotificationDispatcher(PushNotificationStore(), settings)
        dispatcher.register(
            "t1",
            _config(authentication=A2AV1AuthenticationInfo(scheme="Bearer", credentials="cred")),
        )
        dispatcher.notify("t1", UPDATE)
        await dispatcher.drain()
        assert [request.url.host for request in seen] == [PUBLIC], (
            "the credentials followed a redirect to an address that was never checked"
        )

    async def test_private_delivery_is_still_possible_when_asked_for(self) -> None:
        seen: list[httpx.Request] = []
        dispatcher, _ = _dispatcher(seen, allow_private_urls=True)
        dispatcher.register("t1", _config("http://127.0.0.1:9/hook"))
        dispatcher.notify("t1", UPDATE)
        await dispatcher.drain()
        (request,) = seen
        assert str(request.url) == "http://127.0.0.1:9/hook"


class TestWhatAConfigMayAskFor:
    def test_webhooks_cannot_be_added_to_a_task_without_limit(self) -> None:
        dispatcher, store = _dispatcher([])
        for index in range(500):
            try:
                dispatcher.register("t1", _config(f"https://8.8.8.8/{index}"))
            except PushNotificationError:
                break
        assert len(store.list("t1")) < 500, "a task took webhooks without limit"

    def test_a_task_takes_a_bounded_number_of_webhooks(self) -> None:
        dispatcher, store = _dispatcher([])
        limit = dispatcher.settings.max_configs_per_task
        assert limit == push.DEFAULT_MAX_CONFIGS_PER_TASK
        for index in range(limit):
            dispatcher.register("t1", _config(f"https://8.8.8.8/{index}", id=f"c{index}"))
        with pytest.raises(PushNotificationError, match="max_configs_per_task"):
            dispatcher.register("t1", _config("https://8.8.8.8/more", id="one-more"))
        assert len(store.list("t1")) == limit, "a task took webhooks without limit"
        # Replacing a config that is already there is not a new one.
        dispatcher.register("t1", _config("https://8.8.8.8/replaced", id="c0"))
        # Another task has its own allowance.
        dispatcher.register("t2", _config("https://8.8.8.8/other"))

    def test_the_ceiling_can_be_raised(self) -> None:
        dispatcher, store = _dispatcher([], max_configs_per_task=2)
        dispatcher.register("t1", _config("https://8.8.8.8/0"))
        dispatcher.register("t1", _config("https://8.8.8.8/1"))
        with pytest.raises(PushNotificationError):
            dispatcher.register("t1", _config("https://8.8.8.8/2"))
        assert len(store.list("t1")) == 2

    @pytest.mark.parametrize("scheme", ["Negotiate", "Digest", "Bearer Oracle", "x\r\nX-Other: 1"])
    def test_an_unknown_authentication_scheme_is_refused(self, scheme: str) -> None:
        dispatcher, store = _dispatcher([])
        config = _config(
            "https://8.8.8.8/hook",
            authentication=A2AV1AuthenticationInfo(scheme=scheme, credentials="cred"),
        )
        with pytest.raises(PushNotificationError, match="authentication scheme"):
            dispatcher.register("t1", config)
        assert store.list("t1") == []

    @pytest.mark.parametrize("scheme", ["Bearer", "bearer", "Basic"])
    def test_the_usual_schemes_are_sent_as_asked(self, scheme: str) -> None:
        dispatcher, _ = _dispatcher([])
        config = dispatcher.register(
            "t1",
            _config(
                "https://8.8.8.8/hook",
                authentication=A2AV1AuthenticationInfo(scheme=scheme, credentials="cred"),
            ),
        )
        headers = dispatcher._headers("t1", config, b"{}")
        assert headers["Authorization"] == f"{scheme} cred"

    def test_more_schemes_can_be_allowed(self) -> None:
        dispatcher, _ = _dispatcher([], auth_schemes=("Bearer", "Token"))
        dispatcher.register(
            "t1",
            _config(
                "https://8.8.8.8/hook",
                authentication=A2AV1AuthenticationInfo(scheme="token", credentials="cred"),
            ),
        )

    @pytest.mark.parametrize("field", ["token", "credentials"])
    def test_a_value_that_would_break_out_of_its_header_is_refused(self, field: str) -> None:
        dispatcher, _ = _dispatcher([])
        value = "abc\r\nX-Other: 1"
        if field == "token":
            config = _config("https://8.8.8.8/hook", token=value)
        else:
            config = _config(
                "https://8.8.8.8/hook",
                authentication=A2AV1AuthenticationInfo(scheme="Bearer", credentials=value),
            )
        with pytest.raises(PushNotificationError, match="control character"):
            dispatcher.register("t1", config)


class TestTheReceiverToken:
    BODY = b'{"statusUpdate": {"taskId": "t1", "status": {"state": "TASK_STATE_WORKING"}}}'

    async def test_the_token_is_compared_in_constant_time(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        compared: list[tuple[bytes, bytes]] = []

        def compare(left: bytes, right: bytes) -> bool:
            compared.append((left, right))
            return left == right

        monkeypatch.setattr("locus.a2a.push.hmac.compare_digest", compare)
        receiver = PushNotificationReceiver(token="expected-token")  # noqa: S106 - made up
        await receiver.verify({"X-A2A-Notification-Token": "expected-token"}, self.BODY)
        assert compared == [(b"expected-token", b"expected-token")]

    @pytest.mark.parametrize("presented", [None, "", "wrong", "expected-toke", "expected-tokén"])
    async def test_a_wrong_or_missing_token_is_refused(self, presented: str | None) -> None:
        receiver = PushNotificationReceiver(token="expected-token")  # noqa: S106 - made up
        headers = {} if presented is None else {"X-A2A-Notification-Token": presented}
        with pytest.raises(PushVerificationError, match="token"):
            await receiver.verify(headers, self.BODY)
