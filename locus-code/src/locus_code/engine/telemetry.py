# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Traces of a session, sent to a collector the person names.

Locus Code reports nothing about its use. This is not that: it is a person,
or their administrator, asking for OpenTelemetry traces of their own sessions
at a collector of their own::

    {"telemetry": {"otlpEndpoint": "http://localhost:4318"}}

Each turn is a trace, made by the SDK's
:class:`~locus.hooks.builtin.telemetry.TelemetryHook`: a span for the run,
one for each model call with its token counts, one for each tool call, a
subagent's under the call that started it.

What is sent, and what is not:

- With ``"content": false``, the default, spans carry names, timings, token
  counts and whether a call failed. No prompt, no answer, no tool argument,
  no tool result and no error text is on them: what a failed call said is
  taken off before a span leaves (:class:`Sending`).
- With ``"content": true`` the prompt, the answer and each tool's arguments
  and result are recorded too.
- The credentials of a collector are not settings. The exporter reads the
  standard ``OTEL_EXPORTER_OTLP_HEADERS`` itself, and OCI Application
  Performance Monitoring its own two variables. They are not read here, not
  shown, and not passed to the commands the agent runs.

Nothing waits for the collector. Spans leave in the background, a collector
that is down costs a turn nothing, and the person is told once.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from locus_code.engine.settings import Settings

#: What a collector's credentials are kept in. A command the agent runs does not get them.
CREDENTIALS = frozenset(
    {"OTEL_EXPORTER_OTLP_HEADERS", "OTEL_EXPORTER_OTLP_TRACES_HEADERS", "OCI_APM_PRIVATE_DATA_KEY"}
)

SERVICE = "locus-code"

#: How long one export may take, and the last one when the session closes, in seconds.
EXPORT_SECONDS = 2.0

#: The loggers of the exporter. What they would print about a collector that
#: is down is said once by the session instead, in its own words.
_LOGGERS = ("opentelemetry.exporter.otlp", "opentelemetry.sdk.trace.export")

INSTALL = "pip install 'locus-code[telemetry]'"


@dataclass(frozen=True)
class Config:
    """The ``telemetry`` settings, read."""

    #: The collector's OTLP/HTTP address; empty when traces go to OCI APM or nowhere.
    endpoint: str = ""
    #: Send to OCI Application Performance Monitoring, as its variables say where.
    oci_apm: bool = False
    service: str = SERVICE
    #: Record prompts, answers, tool arguments and tool results on the spans.
    content: bool = False

    @property
    def on(self) -> bool:
        return bool(self.endpoint) or self.oci_apm

    @property
    def where(self) -> str:
        """Where traces go, for a person. No credential is in it."""
        return "OCI Application Performance Monitoring" if self.oci_apm else self.endpoint


def read(settings: Settings, problems: list[str]) -> Config:
    """The telemetry the settings ask for; what is wrong with them is said in ``problems``."""
    said = settings.telemetry
    if not said or said.get("enabled") is False:
        return Config()
    endpoint = said.get("otlpEndpoint")
    endpoint = endpoint.strip().rstrip("/") if isinstance(endpoint, str) else ""
    if endpoint:
        try:
            parts = urlsplit(endpoint)
            reached = parts.scheme in ("http", "https") and bool(parts.hostname)
            signed = parts.username is not None or parts.password is not None
        except ValueError:
            reached, signed = False, False
        if signed:
            # Said without the address: it holds a credential.
            problems.append(
                "telemetry: the collector's address holds a sign-in, so nothing is sent. Put "
                "the credential in OTEL_EXPORTER_OTLP_HEADERS and leave it out of the address."
            )
            return Config()
        if not reached:
            problems.append(
                f"telemetry: otlpEndpoint is an http or https address, not {endpoint!r}, so "
                "nothing is sent"
            )
            return Config()
    service = said.get("serviceName")
    return Config(
        endpoint=endpoint,
        oci_apm=not endpoint and said.get("ociApm") is True,
        service=service.strip() if isinstance(service, str) and service.strip() else SERVICE,
        content=said.get("content") is True,
    )


class Sending:
    """An exporter that takes text off spans when content is not asked for, and says once
    when the collector does not take them.

    It is the SDK's ``SpanExporter`` in shape; the class is not imported here,
    so that this module loads without the OpenTelemetry packages.
    """

    def __init__(self, inner: Any, *, content: bool, failed: Callable[[], None]) -> None:
        self._inner = inner
        self._content = content
        self._failed = failed
        self._told = False

    def export(self, spans: Sequence[Any]) -> Any:
        from opentelemetry.sdk.trace.export import SpanExportResult

        try:
            sent = spans if self._content else [_without_text(span) for span in spans]
            result = self._inner.export(sent)
        except Exception:
            result = SpanExportResult.FAILURE
        if result is not SpanExportResult.SUCCESS and not self._told:
            self._told = True
            self._failed()
        return result

    def shutdown(self) -> None:
        self._inner.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return bool(self._inner.force_flush(timeout_millis))


def _without_text(span: Any) -> Any:
    """``span`` as it leaves with content off: no events, and no words on its status.

    A failed tool call's span says what the tool said, and an exception is
    recorded as an event with its message. Both can quote a file or a command.
    """
    from opentelemetry.sdk.trace import ReadableSpan
    from opentelemetry.trace.status import Status

    status = span.status
    if status is not None and status.description:
        status = Status(status.status_code)
    return ReadableSpan(
        name=span.name,
        context=span.context,
        parent=span.parent,
        resource=span.resource,
        attributes=span.attributes,
        events=(),
        links=span.links,
        kind=span.kind,
        status=status,
        start_time=span.start_time,
        end_time=span.end_time,
        instrumentation_scope=span.instrumentation_scope,
    )


def _exporter(config: Config) -> Any:
    """The exporter that reaches the collector ``config`` names."""
    if config.oci_apm:
        from locus.observability.exporters import oci_apm

        return oci_apm(timeout=EXPORT_SECONDS).span_exporter()
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

    return OTLPSpanExporter(endpoint=f"{config.endpoint}/v1/traces", timeout=EXPORT_SECONDS)


class Tracing:
    """The traces of one session: the hook that makes them and the provider that sends them.

    The provider is the session's own. The process-wide one is left alone: it
    belongs to whatever program the engine runs in.
    """

    def __init__(self, config: Config, model: Any, failed: Callable[[], None]) -> None:
        from locus.hooks.builtin.telemetry import TelemetryHook
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        self.config = config
        for name in _LOGGERS:
            logging.getLogger(name).setLevel(logging.CRITICAL)
        # The SDK's exporter in shape, as the class says; not in name.
        sending: Any = Sending(_exporter(config), content=config.content, failed=failed)
        self._provider = TracerProvider(resource=Resource.create({"service.name": config.service}))
        self._provider.add_span_processor(
            BatchSpanProcessor(sending, export_timeout_millis=int(EXPORT_SECONDS * 1000))
        )
        self.hook: Any = TelemetryHook(
            service_name=config.service,
            record_arguments=config.content,
            record_results=config.content,
            record_messages=config.content,
            model=model,
        )
        # The hook asks the process for its tracer; it is given the session's.
        self.hook._tracer = self._provider.get_tracer("locus_code")

    def close(self) -> None:
        """Send what is left and stop. Bounded: a collector that is down is not waited for."""
        try:
            self._provider.force_flush(int(EXPORT_SECONDS * 1000))
        finally:
            self._provider.shutdown()


def start(
    config: Config, model: Any, problems: list[str], failed: Callable[[], None]
) -> Tracing | None:
    """The tracing ``config`` asks for; ``None``, with the reason in ``problems``, when it
    cannot be had."""
    if not config.on:
        return None
    try:
        return Tracing(config, model, failed)
    except ImportError:
        problems.append(
            "telemetry: the OpenTelemetry packages are not installed, so no trace is sent. "
            f"Install them with:  {INSTALL}"
        )
    except Exception as exc:
        # The reason only: an exporter's own message may quote what it was given.
        problems.append(f"telemetry: no trace is sent ({type(exc).__name__})")
    return None
