"""OpenTelemetry traces and metrics (docs/TRD.md section 7, D-027).

Spans and metrics hold sizes, counts, names and outcomes only, never prompt or response text
(rule 2). Exceptions are not recorded on spans, because their messages could hold text. With no
OTLP endpoint, spans and metrics are made but not sent, and /api/status reports tracing "off".
"""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import MetricReader, PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter
from opentelemetry.trace import Span

from citegate import __version__

EXPORT_INTERVAL_MS = 10_000
EXPORT_TIMEOUT_S = 5  # also bounds the flush at shutdown when the collector is down


def parse_headers(text: str | None) -> dict[str, str]:
    """`key=value,key2=value2`, the OTEL_EXPORTER_OTLP_HEADERS format."""
    pairs = (item.split("=", 1) for item in (text or "").split(",") if "=" in item)
    return {k.strip(): v.strip() for k, v in pairs}


class Telemetry:
    def __init__(
        self,
        endpoint: str | None = None,
        headers: dict[str, str] | None = None,
        span_processor: SpanProcessor | None = None,
        metric_reader: MetricReader | None = None,
    ) -> None:
        """Tests pass an in-memory span processor and metric reader instead of an endpoint."""
        resource = Resource.create({"service.name": "citegate", "service.version": __version__})
        self.enabled = bool(endpoint) or span_processor is not None
        self.tracer_provider = TracerProvider(resource=resource)
        readers: list[MetricReader] = []
        if endpoint:
            base = endpoint.rstrip("/")
            exporter: SpanExporter = OTLPSpanExporter(
                f"{base}/v1/traces", headers=headers, timeout=EXPORT_TIMEOUT_S
            )
            self.tracer_provider.add_span_processor(BatchSpanProcessor(exporter))
            readers.append(
                PeriodicExportingMetricReader(
                    OTLPMetricExporter(
                        f"{base}/v1/metrics", headers=headers, timeout=EXPORT_TIMEOUT_S
                    ),
                    export_interval_millis=EXPORT_INTERVAL_MS,
                )
            )
        if span_processor is not None:
            self.tracer_provider.add_span_processor(span_processor)
        if metric_reader is not None:
            readers.append(metric_reader)
        self.meter_provider = MeterProvider(resource=resource, metric_readers=readers)
        self.tracer = self.tracer_provider.get_tracer("citegate")
        meter = self.meter_provider.get_meter("citegate")
        self.requests = meter.create_counter("citegate.requests", description="Requests")
        self.errors = meter.create_counter("citegate.errors", description="Answers of 400 and up")
        self.latency = meter.create_histogram("citegate.latency", unit="ms")
        self.cost = meter.create_counter("citegate.cost_microusd", unit="microusd")
        self.cache_hits = meter.create_counter("citegate.cache_hits")
        self.fallbacks = meter.create_counter(
            "citegate.fallbacks", description="Answers after a failed step"
        )

    @contextmanager
    def span(self, name: str, **attributes: Any) -> Iterator[Span]:
        with self.tracer.start_as_current_span(
            name,
            attributes={k: v for k, v in attributes.items() if v is not None},
            record_exception=False,  # exception messages could hold request text
            set_status_on_exception=False,
        ) as span:
            yield span

    def shutdown(self) -> None:
        self.tracer_provider.shutdown()
        self.meter_provider.shutdown()
