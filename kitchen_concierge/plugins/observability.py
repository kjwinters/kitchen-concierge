"""ADK Observability & Intent-vs-Outcome Audit Plugin with OpenTelemetry tracing.

Links distributed OpenTelemetry spans from user query through every agent, model,
and tool execution while recording explicit PII-redacted BEFORE (intent) and
AFTER (outcome) structured JSON logs and persistent audit records.
"""

from __future__ import annotations

import time
from typing import Any

import structlog
from google.adk.agents.base_agent import BaseAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.invocation_context import InvocationContext
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from google.genai import types
from opentelemetry import trace
from opentelemetry.trace import Span, Status, StatusCode

from kitchen_concierge.memory.pantry_store import PantryRepository, get_pantry_repository
from kitchen_concierge.observability.logging import get_logger
from kitchen_concierge.observability.pii_redactor import PIIRedactor, get_pii_redactor
from kitchen_concierge.observability.tracing import get_tracer
from kitchen_concierge.schemas.models import guided_tool_error

logger = get_logger("kitchen_concierge.plugins.observability")


class ObservabilityAndAuditPlugin(BasePlugin):
    """Captures distributed OTel spans, structured JSON logs, and intent-vs-outcome records."""

    def __init__(
        self,
        *,
        name: str = "kitchen_observability_audit",
        pantry_repo: PantryRepository | None = None,
        pii_redactor: PIIRedactor | None = None,
    ) -> None:
        super().__init__(name=name)
        self._pantry_repo = pantry_repo or get_pantry_repository()
        self._redactor = pii_redactor or get_pii_redactor()
        self._run_spans: dict[str, tuple[Span, Any, float]] = {}
        self._agent_spans: dict[str, tuple[Span, Any, float]] = {}
        self._tool_intents: dict[str, dict[str, Any]] = {}
        self._tool_spans: dict[str, tuple[Span, Any]] = {}

    async def before_run_callback(
        self,
        *,
        invocation_context: InvocationContext,
    ) -> types.Content | None:
        """Start root distributed trace span and bind session contextvars."""
        inv_id = invocation_context.invocation_id
        session_id = invocation_context.session.id if invocation_context.session else "unknown"
        user_id = invocation_context.session.user_id if invocation_context.session else "unknown"

        structlog.contextvars.bind_contextvars(
            invocation_id=inv_id,
            session_id=session_id,
            user_id=user_id,
        )
        tracer = get_tracer("kitchen_concierge.runner")
        span = tracer.start_span(
            "concierge.invocation",
            attributes={
                "adk.invocation_id": inv_id,
                "adk.session_id": session_id,
                "adk.app_name": invocation_context.app_name,
            },
        )
        token = trace.context_api.attach(trace.set_span_in_context(span))
        self._run_spans[inv_id] = (span, token, time.perf_counter())

        logger.info("invocation_started", app_name=invocation_context.app_name)
        return None

    async def after_run_callback(
        self,
        *,
        invocation_context: InvocationContext,
    ) -> None:
        """Close root trace span and emit total invocation latency."""
        inv_id = invocation_context.invocation_id
        entry = self._run_spans.pop(inv_id, None)
        if entry is not None:
            span, token, started = entry
            elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
            span.set_attribute("adk.latency_ms", elapsed_ms)
            span.set_status(Status(StatusCode.OK))
            logger.info("invocation_completed", latency_ms=elapsed_ms)
            span.end()
            trace.context_api.detach(token)
        structlog.contextvars.clear_contextvars()

    async def before_agent_callback(
        self,
        *,
        agent: BaseAgent,
        callback_context: CallbackContext,
    ) -> types.Content | None:
        """Open child agent span and log agent intent."""
        key = f"{callback_context.invocation_id}:{agent.name}"
        tracer = get_tracer("kitchen_concierge.agent")
        span = tracer.start_span(
            f"agent.{agent.name}",
            attributes={
                "adk.agent_name": agent.name,
                "adk.agent_type": type(agent).__name__,
            },
        )
        token = trace.context_api.attach(trace.set_span_in_context(span))
        self._agent_spans[key] = (span, token, time.perf_counter())

        logger.info(
            "agent_intent",
            agent_name=agent.name,
            agent_type=type(agent).__name__,
            phase="intent",
        )
        return None

    async def after_agent_callback(
        self,
        *,
        agent: BaseAgent,
        callback_context: CallbackContext,
    ) -> types.Content | None:
        """Close child agent span and log agent outcome."""
        key = f"{callback_context.invocation_id}:{agent.name}"
        entry = self._agent_spans.pop(key, None)
        elapsed_ms = 0.0
        if entry is not None:
            span, token, started = entry
            elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
            span.set_attribute("adk.latency_ms", elapsed_ms)
            span.set_status(Status(StatusCode.OK))
            logger.info(
                "agent_outcome",
                agent_name=agent.name,
                phase="outcome",
                outcome_status="completed",
                latency_ms=elapsed_ms,
            )
            span.end()
            trace.context_api.detach(token)
        return None

    async def before_model_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_request: LlmRequest,
    ) -> LlmResponse | None:
        """Log structured model routing metadata prior to LLM call."""
        logger.info(
            "model_request_started",
            agent_name=callback_context.agent_name,
            model=getattr(llm_request, "model", "unknown"),
            message_count=len(getattr(llm_request, "contents", []) or []),
        )
        return None

    async def after_model_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_response: LlmResponse,
    ) -> LlmResponse | None:
        """Log model token utilization and response metadata."""
        usage = getattr(llm_response, "usage_metadata", None)
        logger.info(
            "model_response_completed",
            agent_name=callback_context.agent_name,
            prompt_tokens=getattr(usage, "prompt_token_count", None),
            candidates_tokens=getattr(usage, "candidates_token_count", None),
            total_tokens=getattr(usage, "total_token_count", None),
        )
        return None

    async def before_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
    ) -> dict[str, Any] | None:
        """Capture INTENDED tool action before execution and start linked tool span."""
        call_id = tool_context.function_call_id or f"{tool_context.invocation_id}:{tool.name}"
        redacted_args = self._redactor.redact_payload(tool_args)

        tracer = get_tracer("kitchen_concierge.tools")
        span = tracer.start_span(
            f"tool.{tool.name}",
            attributes={
                "adk.tool_name": tool.name,
                "adk.agent_name": tool_context.agent_name,
                "adk.function_call_id": call_id,
            },
        )
        token = trace.context_api.attach(trace.set_span_in_context(span))
        self._tool_spans[call_id] = (span, token)

        intent_record = {
            "started_perf": time.perf_counter(),
            "tool_name": tool.name,
            "agent_name": tool_context.agent_name,
            "intended_args": redacted_args,
        }
        self._tool_intents[call_id] = intent_record

        self._pantry_repo.record_audit_event(
            invocation_id=tool_context.invocation_id,
            function_call_id=call_id,
            agent_name=tool_context.agent_name,
            tool_name=tool.name,
            phase="intent",
            payload={"intended_args": redacted_args},
        )
        logger.info(
            "tool_intent",
            phase="intent",
            agent_name=tool_context.agent_name,
            tool_name=tool.name,
            function_call_id=call_id,
            intended_args=redacted_args,
        )
        return None

    async def after_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        result: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Capture ACTUAL tool outcome after execution and correlate with recorded intent."""
        _ = tool_args
        call_id = tool_context.function_call_id or f"{tool_context.invocation_id}:{tool.name}"
        intent = self._tool_intents.pop(call_id, None)
        latency_ms = (
            round((time.perf_counter() - intent["started_perf"]) * 1000.0, 2)
            if intent is not None
            else 0.0
        )

        redacted_result = self._redactor.redact_payload(result)
        outcome_status = (
            str(redacted_result.get("status", "success"))
            if isinstance(redacted_result, dict)
            else "success"
        )
        error_code = (
            redacted_result.get("error_code") if isinstance(redacted_result, dict) else None
        )

        self._pantry_repo.record_audit_event(
            invocation_id=tool_context.invocation_id,
            function_call_id=call_id,
            agent_name=tool_context.agent_name,
            tool_name=tool.name,
            phase="outcome",
            payload={
                "outcome_status": outcome_status,
                "error_code": error_code,
                "latency_ms": latency_ms,
                "intended_args": intent["intended_args"] if intent else {},
            },
        )
        logger.info(
            "tool_outcome",
            phase="outcome",
            agent_name=tool_context.agent_name,
            tool_name=tool.name,
            function_call_id=call_id,
            outcome_status=outcome_status,
            error_code=error_code,
            latency_ms=latency_ms,
            matched_intent=intent is not None,
        )

        span_entry = self._tool_spans.pop(call_id, None)
        if span_entry is not None:
            span, token = span_entry
            span.set_attribute("adk.tool.outcome_status", outcome_status)
            span.set_attribute("adk.tool.latency_ms", latency_ms)
            span.set_status(
                Status(StatusCode.ERROR if outcome_status == "error" else StatusCode.OK)
            )
            span.end()
            trace.context_api.detach(token)
        return None

    async def on_tool_error_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        error: Exception,
    ) -> dict[str, Any] | None:
        """Convert unexpected tool exceptions into audited guided error recovery responses."""
        call_id = tool_context.function_call_id or f"{tool_context.invocation_id}:{tool.name}"
        intent = self._tool_intents.pop(call_id, None)
        latency_ms = (
            round((time.perf_counter() - intent["started_perf"]) * 1000.0, 2)
            if intent is not None
            else 0.0
        )
        redacted_error = self._redactor.redact_text(str(error))

        self._pantry_repo.record_audit_event(
            invocation_id=tool_context.invocation_id,
            function_call_id=call_id,
            agent_name=tool_context.agent_name,
            tool_name=tool.name,
            phase="outcome_exception",
            payload={
                "error_type": type(error).__name__,
                "error_message": redacted_error,
                "latency_ms": latency_ms,
                "intended_args": self._redactor.redact_payload(tool_args),
            },
        )
        logger.error(
            "tool_outcome_exception",
            phase="outcome",
            agent_name=tool_context.agent_name,
            tool_name=tool.name,
            function_call_id=call_id,
            error_type=type(error).__name__,
            error_message=redacted_error,
            latency_ms=latency_ms,
        )

        span_entry = self._tool_spans.pop(call_id, None)
        if span_entry is not None:
            span, token = span_entry
            span.record_exception(error)
            span.set_status(Status(StatusCode.ERROR, redacted_error))
            span.end()
            trace.context_api.detach(token)

        return guided_tool_error(
            error_code="UNEXPECTED_TOOL_EXECUTION_ERROR",
            message=f"Tool '{tool.name}' encountered an unexpected runtime error: {redacted_error}",
            recovery_instructions=(
                f"Verify arguments for '{tool.name}' against its schema, inspect current pantry "
                f"state with lookup_pantry_inventory if needed, or explain the temporary issue "
                f"transparently to the user."
            ),
            suggested_next_tools=["lookup_pantry_inventory"],
            retryable=True,
        )
