"""OpenTelemetry distributed tracing setup with Cloud Trace and local exporters."""

from __future__ import annotations

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
    SpanExporter,
)

from kitchen_concierge.config.settings import AppSettings, get_settings

_TRACING_CONFIGURED = False


def configure_tracing(
    settings: AppSettings | None = None,
    *,
    custom_exporter: SpanExporter | None = None,
    force: bool = False,
) -> TracerProvider:
    """Initialize OpenTelemetry tracing for Kitchen Concierge.

    Supports:
    - ``gcp_trace``: Exports spans to Google Cloud Trace via ``CloudTraceSpanExporter``.
    - ``console``: Prints spans locally for interactive debugging.
    - ``none``: Creates spans in-process (injecting trace/span IDs into structured logs)
      without external network exports.
    - ``custom_exporter``: Used by automated tests (e.g., ``InMemorySpanExporter``) to
      assert end-to-end distributed span linkage from query to answer.
    """
    global _TRACING_CONFIGURED
    cfg = settings or get_settings()

    existing = trace.get_tracer_provider()
    if isinstance(existing, TracerProvider):
        if custom_exporter is not None:
            existing.add_span_processor(SimpleSpanProcessor(custom_exporter))
        _TRACING_CONFIGURED = True
        return existing

    if _TRACING_CONFIGURED and not force and custom_exporter is None:
        return TracerProvider()

    resource = Resource.create(
        {
            "service.name": cfg.app_name,
            "service.version": "1.0.0",
            "deployment.environment": cfg.environment,
        }
    )
    provider = TracerProvider(resource=resource)

    if custom_exporter is not None:
        provider.add_span_processor(SimpleSpanProcessor(custom_exporter))
    elif cfg.otel_exporter == "gcp_trace":
        from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter

        gcp_exporter = CloudTraceSpanExporter(project_id=cfg.google_cloud_project)
        provider.add_span_processor(BatchSpanProcessor(gcp_exporter))
    elif cfg.otel_exporter == "console":
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))

    trace.set_tracer_provider(provider)
    _TRACING_CONFIGURED = True
    return provider


def get_tracer(name: str = "kitchen_concierge") -> trace.Tracer:
    """Return an OpenTelemetry tracer, ensuring a provider is initialized."""
    if not _TRACING_CONFIGURED:
        configure_tracing()
    return trace.get_tracer(name)


def get_current_trace_context() -> dict[str, str]:
    """Return active OpenTelemetry ``trace_id`` and ``span_id`` hex strings if present."""
    span = trace.get_current_span()
    ctx = span.get_span_context() if span is not None else None
    if ctx is None or not ctx.is_valid:
        return {}
    return {
        "trace_id": format(ctx.trace_id, "032x"),
        "span_id": format(ctx.span_id, "016x"),
    }
