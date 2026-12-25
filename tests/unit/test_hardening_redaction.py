# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Hardening: the redaction helper knows more key families and every URL scheme.

``redact_sensitive_text`` cleans a tool's error text before the model and the
logs see it. It recognised a handful of key prefixes, four connection-string
schemes and three schemes for URLs with a query string; a key or a password
written any other way went through as it was.

Every value here is made up and assembled at run time from a prefix and a
filler word, so no line of this file has the shape of a real key.
"""

from __future__ import annotations

import time

import pytest

from locus.tools.executor import _sanitize_error, redact_sensitive_text


_FILLER = "EXAMPLE0"
_PASSWORD = "made-up-pass-0000"  # noqa: S105 - a made-up value the tests look for
_HOST = "db.example.test"


def _fake_key(prefix: str, length: int = 40) -> str:
    """``prefix`` followed by the filler word repeated: plainly not a real key."""
    return prefix + (_FILLER * length)[:length]


class TestMoreKeyFamiliesAreMasked:
    @pytest.mark.parametrize(
        "prefix",
        [
            "sk-svcacct-",
            "sk-admin-",
            "sk-or-v1-",
            "gho_",
            "ghu_",
            "ghs_",
            "ghr_",
            "glpat-",
            "xoxb-",
            "xoxp-",
            "xapp-",
            "sk_live_",
            "sk_test_",
            "rk_live_",
            "hf_",
            "gsk_",
            "xai-",
            "npm_",
            "pypi-",
            "nvapi-",
        ],
    )
    def test_a_key_with_a_known_prefix_is_masked(self, prefix: str) -> None:
        key = _fake_key(prefix)

        out = redact_sensitive_text(f"request failed: key {key} was refused")

        assert key not in out
        assert _FILLER * 2 not in out, "the body of the key must not survive"
        assert out.startswith("request failed: key ")
        assert out.endswith(" was refused")

    def test_a_temporary_cloud_access_key_id_is_masked(self) -> None:
        key = "ASIA" + _FILLER * 2

        out = redact_sensitive_text(f"denied for {key}")

        assert key not in out

    def test_the_first_line_of_an_error_is_cleaned_the_same_way(self) -> None:
        key = _fake_key("ghs_")

        assert key not in _sanitize_error(f"clone failed with {key}\nsecond line")

    @pytest.mark.parametrize(
        "text",
        [
            "set npm_config_cache before the install",
            "hf_hub_download could not reach the hub",
            "the pypi-server mirror answered 503",
            "xai-grok is not a model this account has",
            "the task-queue is full, try again",
            "ghs_ is the prefix of an installation token",
            "sk_test_mode is off",
        ],
    )
    def test_ordinary_words_that_start_the_same_way_are_left_alone(self, text: str) -> None:
        assert redact_sensitive_text(text) == text


class TestMoreConnectionStringsAreHidden:
    @pytest.mark.parametrize(
        "scheme",
        [
            "postgres",
            "postgresql+psycopg2",
            "mysql+pymysql",
            "mariadb",
            "oracle+oracledb",
            "mssql+pyodbc",
            "mongodb+srv",
            "rediss",
            "amqp",
            "amqps",
            "clickhouse",
            "snowflake",
        ],
    )
    def test_a_connection_string_is_replaced_whole(self, scheme: str) -> None:
        text = f"cannot connect to {scheme}://svc:{_PASSWORD}@{_HOST}:5432/app (timeout)"

        out = redact_sensitive_text(text)

        assert _PASSWORD not in out
        assert _HOST not in out
        assert out == "cannot connect to [REDACTED] (timeout)"


class TestAPasswordInAnyUrlIsHidden:
    @pytest.mark.parametrize("scheme", ["https", "http", "ftp", "sftp", "smtp", "kafka", "ldaps"])
    def test_the_sign_in_part_of_a_url_is_redacted(self, scheme: str) -> None:
        text = f"fetch failed: {scheme}://deploy:{_PASSWORD}@files.example.test/build/42"

        out = redact_sensitive_text(text)

        assert _PASSWORD not in out
        assert out == f"fetch failed: {scheme}://[REDACTED]@files.example.test/build/42"

    def test_a_url_with_no_sign_in_part_is_left_alone(self) -> None:
        text = "see https://docs.example.test/guide:intro and mailto:pat@example.com"

        assert redact_sensitive_text(text) == text


class TestSecretsInAQueryStringOfAnyScheme:
    @pytest.mark.parametrize("scheme", ["ftps", "sftp", "grpc", "s3", "myapp", "app.example+sso"])
    def test_a_secret_parameter_is_redacted_whatever_the_scheme(self, scheme: str) -> None:
        text = f"redirected to {scheme}://callback.example.test/done?code={_PASSWORD}&state=7"

        out = redact_sensitive_text(text)

        assert _PASSWORD not in out
        assert out == f"redirected to {scheme}://callback.example.test/done?code=[REDACTED]&state=7"

    def test_the_schemes_that_already_worked_still_work(self) -> None:
        text = f"GET wss://stream.example.test/v1?session={_PASSWORD}&room=2"

        assert redact_sensitive_text(text) == (
            "GET wss://stream.example.test/v1?session=[REDACTED]&room=2"
        )


class TestItStaysFastOnLongText:
    @pytest.mark.parametrize(
        "text",
        [
            "a" * 2_000_000,
            "ab+c." * 400_000,
            "x:" * 1_000_000,
            ("word " * 20 + "\n") * 20_000,
        ],
    )
    def test_long_text_with_nothing_to_redact_comes_back_quickly(self, text: str) -> None:
        started = time.monotonic()

        out = redact_sensitive_text(text)

        assert out == text
        assert time.monotonic() - started < 10.0


class TestTextWithNothingToReadIsLeftAlone:
    def test_empty_text_comes_back_empty(self) -> None:
        assert redact_sensitive_text("") == ""

    def test_a_query_part_with_no_value_is_kept_as_written(self) -> None:
        text = f"GET https://api.example.test/v1?verbose&token={_PASSWORD}&page=2"

        out = redact_sensitive_text(text)

        assert _PASSWORD not in out
        assert "?verbose&" in out
        assert out.endswith("&page=2")
