"""Tests for Observability, Tracing, Intent-vs-Outcome Audit, PII Redaction, and Secret Management."""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from kitchen_concierge.config.secrets import SecretManagerProvider, SecretRetrievalError
from kitchen_concierge.config.settings import AppSettings
from kitchen_concierge.memory.pantry_store import PantryRepository
from kitchen_concierge.observability.logging import configure_logging, get_logger
from kitchen_concierge.observability.pii_redactor import PIIRedactor
from kitchen_concierge.observability.tracing import configure_tracing
from kitchen_concierge.plugins.observability import ObservabilityAndAuditPlugin


def test_pii_redactor_scrubs_local_and_cloud_dlp_payloads() -> None:
    local_redactor = PIIRedactor()
    sample = (
        "Deliver to 742 Evergreen Terrace Drive for alice@example.com, "
        "call (415) 555-0199, card 4111-1111-1111-1111, ssn 123-45-6789."
    )
    scrubbed = local_redactor.redact_text(sample)
    for raw in ("alice@example.com", "555-0199", "4111-1111-1111-1111", "123-45-6789", "742 Evergreen"):
        assert raw not in scrubbed
    assert "[REDACTED_EMAIL]" in scrubbed
    assert "[REDACTED_PHONE]" in scrubbed
    assert "[REDACTED_SSN]" in scrubbed

    # Verify nested dict field scrubbing
    nested = local_redactor.redact_payload(
        {"delivery_address": "123 Main St", "notes": "Ping bob@corp.io", "qty": 2}
    )
    assert nested["delivery_address"] == "[REDACTED_DELIVERY_ADDRESS]"
    assert "[REDACTED_EMAIL]" in nested["notes"]
    assert nested["qty"] == 2

    # Verify Google Cloud DLP integration path via mocked DlpServiceClient
    fake_dlp = MagicMock()
    fake_dlp.deidentify_content.return_value = SimpleNamespace(
        item=SimpleNamespace(value="Order for [PERSON_NAME] at [EMAIL_ADDRESS]")
    )
    dlp_settings = AppSettings(
        google_cloud_project="demo-project",
        pii_redaction_backend="cloud_dlp",
    )
    dlp_redactor = PIIRedactor(settings=dlp_settings, dlp_client=fake_dlp)
    dlp_out = dlp_redactor.redact_text("Order for Jane Doe at jane@example.com")
    assert "[PERSON_NAME]" in dlp_out
    assert fake_dlp.deidentify_content.called


@pytest.mark.asyncio
async def test_observability_plugin_links_otel_spans_and_captures_intent_vs_outcome(
    isolated_runtime: AppSettings,
    capsys: pytest.CaptureFixture[str],
) -> None:
    exporter = InMemorySpanExporter()
    configure_tracing(isolated_runtime, custom_exporter=exporter, force=True)
    configure_logging(isolated_runtime, force=True)

    repo = PantryRepository(settings=isolated_runtime)
    plugin = ObservabilityAndAuditPlugin(pantry_repo=repo)

    inv_ctx = SimpleNamespace(
        invocation_id="inv_trace_42",
        app_name="kitchen_concierge",
        session=SimpleNamespace(id="sess_42", user_id="user_42"),
    )
    agent = SimpleNamespace(name="pantry_and_constraint_analyst")
    cb_ctx = SimpleNamespace(invocation_id="inv_trace_42", agent_name="pantry_and_constraint_analyst")
    tool = SimpleNamespace(name="lookup_pantry_inventory")
    tool_ctx = SimpleNamespace(
        invocation_id="inv_trace_42",
        function_call_id="fc_99",
        agent_name="pantry_and_constraint_analyst",
    )

    await plugin.before_run_callback(invocation_context=inv_ctx)  # type: ignore[arg-type]
    await plugin.before_agent_callback(agent=agent, callback_context=cb_ctx)  # type: ignore[arg-type]
    await plugin.before_tool_callback(
        tool=tool,  # type: ignore[arg-type]
        tool_args={"household_id": "default_household", "email": "leak@example.com"},
        tool_context=tool_ctx,  # type: ignore[arg-type]
    )
    await plugin.after_tool_callback(
        tool=tool,  # type: ignore[arg-type]
        tool_args={"household_id": "default_household"},
        tool_context=tool_ctx,  # type: ignore[arg-type]
        result={"status": "success", "total_items": 18},
    )
    await plugin.after_agent_callback(agent=agent, callback_context=cb_ctx)  # type: ignore[arg-type]
    await plugin.after_run_callback(invocation_context=inv_ctx)  # type: ignore[arg-type]

    # 1. Verify OpenTelemetry distributed trace parent-child linkage
    spans = exporter.get_finished_spans()
    span_by_name = {s.name: s for s in spans}
    assert {"concierge.invocation", "agent.pantry_and_constraint_analyst", "tool.lookup_pantry_inventory"}.issubset(
        span_by_name.keys()
    )
    root_span = span_by_name["concierge.invocation"]
    agent_span = span_by_name["agent.pantry_and_constraint_analyst"]
    tool_span = span_by_name["tool.lookup_pantry_inventory"]

    assert agent_span.context.trace_id == root_span.context.trace_id
    assert tool_span.context.trace_id == root_span.context.trace_id
    assert agent_span.parent.span_id == root_span.context.span_id
    assert tool_span.parent.span_id == agent_span.context.span_id

    # 2. Verify structured JSON logging + PII redaction + trace_id correlation
    captured = capsys.readouterr().out.strip().splitlines()
    parsed_logs = [json.loads(line) for line in captured if line.startswith("{")]
    assert len(parsed_logs) >= 4
    tool_intent_log = next(log for log in parsed_logs if log["event"] == "tool_intent")
    tool_outcome_log = next(log for log in parsed_logs if log["event"] == "tool_outcome")
    assert tool_intent_log["severity"] == "INFO"
    assert "trace_id" in tool_intent_log
    assert tool_intent_log["intended_args"]["email"] == "[REDACTED_EMAIL]"
    assert tool_outcome_log["matched_intent"] is True
    assert tool_outcome_log["outcome_status"] == "success"

    # 3. Verify persistent Intent vs Outcome audit log rows
    audit_rows = repo.list_audit_events(limit=10)
    phases = {row["phase"] for row in audit_rows if row["function_call_id"] == "fc_99"}
    assert {"intent", "outcome"} == phases


@pytest.mark.asyncio
async def test_observability_plugin_turns_unexpected_tool_exception_into_guided_error(
    isolated_runtime: AppSettings,
) -> None:
    plugin = ObservabilityAndAuditPlugin(pantry_repo=PantryRepository(settings=isolated_runtime))
    tool = SimpleNamespace(name="search_recipes_by_time_and_pantry")
    tool_ctx = SimpleNamespace(
        invocation_id="inv_err_1",
        function_call_id="fc_err_1",
        agent_name="executive_chef_planner",
    )
    recovery = await plugin.on_tool_error_callback(
        tool=tool,  # type: ignore[arg-type]
        tool_args={"max_total_minutes": 15},
        tool_context=tool_ctx,  # type: ignore[arg-type]
        error=RuntimeError("Database timeout for user@example.com"),
    )
    assert recovery is not None
    assert recovery["status"] == "error"
    assert recovery["error_code"] == "UNEXPECTED_TOOL_EXECUTION_ERROR"
    assert "user@example.com" not in recovery["message"]
    assert len(recovery["recovery_instructions"]) > 20


def test_secret_manager_provider_supports_gcp_and_env_without_hardcoding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Mocked GCP Secret Manager path
    fake_client = MagicMock()
    fake_client.access_secret_version.return_value = SimpleNamespace(
        payload=SimpleNamespace(data=b"resolved-from-secret-manager")
    )
    gcp_settings = AppSettings(
        google_cloud_project="demo-gcp-proj",
        secret_backend="gcp_secret_manager",
    )
    provider = SecretManagerProvider(settings=gcp_settings, gcp_client=fake_client)
    val = provider.get_secret("kitchen-concierge-grocery-api-key", env_var="GROCERY_API_KEY", required=True)
    assert val == "resolved-from-secret-manager"
    fake_client.access_secret_version.assert_called_once()

    # Missing required secret raises cleanly
    local_provider = SecretManagerProvider(settings=AppSettings(secret_backend="env"))
    monkeypatch.delenv("MISSING_SECRET_XYZ", raising=False)
    with pytest.raises(SecretRetrievalError):
        local_provider.get_secret("missing", env_var="MISSING_SECRET_XYZ", required=True)


def test_repository_contains_no_hardcoded_secrets_or_bare_prints() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    pkg_dir = repo_root / "kitchen_concierge"
    secret_patterns = (
        re.compile(r"AIza[0-9A-Za-z\-_]{25,}"),
        re.compile(r"sk-[0-9A-Za-z]{20,}"),
        re.compile(r"ghp_[0-9A-Za-z]{25,}"),
    )
    bare_print_re = re.compile(r"(^|[^\w.])print\s*\(", re.MULTILINE)

    for py_file in pkg_dir.rglob("*.py"):
        source = py_file.read_text(encoding="utf-8")
        for pat in secret_patterns:
            assert not pat.search(source), f"Potential hardcoded secret found in {py_file}"
        assert not bare_print_re.search(source), f"Bare print() found in {py_file}; use structured logging."


def test_structured_logger_emits_valid_json(
    isolated_runtime: AppSettings,
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging(isolated_runtime, force=True)
    log = get_logger("test_json_logger")
    log.info("health_check", status="ok", email="hidden@example.com")

    raw_line = capsys.readouterr().out.strip().splitlines()[-1]
    data = json.loads(raw_line)
    assert data["event"] == "health_check"
    assert data["severity"] == "INFO"
    assert data["email"] == "[REDACTED_EMAIL]"
