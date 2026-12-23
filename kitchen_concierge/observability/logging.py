"""Structured JSON logging powered by structlog with Cloud Logging compatibility.

Every log record automatically receives:
1. ISO-8601 UTC timestamp and GCP-compatible ``severity`` field.
2. Active OpenTelemetry ``trace_id`` and ``span_id`` correlation IDs.
3. Active PII scrubbing via :class:`kitchen_concierge.observability.pii_redactor.PIIRedactor`.
"""

from __future__ import annotations

import logging
import sys
from typing import Any

import structlog

from kitchen_concierge.config.settings import AppSettings, get_settings
from kitchen_concierge.observability.pii_redactor import get_pii_redactor
from kitchen_concierge.observability.tracing import get_current_trace_context

_LOGGING_CONFIGURED = False


def _inject_gcp_severity(
    _logger: Any,
    method_name: str,
    event_dict: dict[str, Any],
) -> dict[str, Any]:
    """Map structlog log level names to Google Cloud Logging severity values."""
    event_dict["severity"] = method_name.upper()
    return event_dict


def _inject_trace_context(
    _logger: Any,
    _method_name: str,
    event_dict: dict[str, Any],
) -> dict[str, Any]:
    """Attach active OpenTelemetry trace_id and span_id to every JSON log entry."""
    trace_ctx = get_current_trace_context()
    if trace_ctx:
        event_dict.setdefault("trace_id", trace_ctx["trace_id"])
        event_dict.setdefault("span_id", trace_ctx["span_id"])
    return event_dict


def _redact_pii_processor(
    _logger: Any,
    _method_name: str,
    event_dict: dict[str, Any],
) -> dict[str, Any]:
    """Scrub PII from all log event fields prior to JSON serialization."""
    redactor = get_pii_redactor()
    return redactor.redact_payload(event_dict)


def configure_logging(
    settings: AppSettings | None = None,
    *,
    force: bool = False,
) -> None:
    """Configure structlog to emit strict, PII-redacted JSON logs."""
    global _LOGGING_CONFIGURED
    if _LOGGING_CONFIGURED and not force:
        return

    cfg = settings or get_settings()
    level_value = getattr(logging, cfg.log_level.upper(), logging.INFO)

    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=level_value,
        force=True,
    )

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            _inject_gcp_severity,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _inject_trace_context,
            _redact_pii_processor,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level_value),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=False,
    )
    _LOGGING_CONFIGURED = True


def get_logger(name: str = "kitchen_concierge") -> structlog.stdlib.BoundLogger:
    """Return a structured JSON logger bound with component metadata."""
    if not _LOGGING_CONFIGURED:
        configure_logging()
    return structlog.get_logger(component=name)
