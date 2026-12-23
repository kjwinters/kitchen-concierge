"""ADK application entry point exporting ``root_agent`` and ``app``.

This module is discovered automatically by:
- ``adk web .``
- ``adk run kitchen_concierge``
- ``adk eval kitchen_concierge eval/kitchen_concierge.evalset.json``
- ``adk deploy cloud_run`` / ``adk deploy agent_engine``
"""

from __future__ import annotations

from google.adk.agents.context_cache_config import ContextCacheConfig
from google.adk.apps.app import App, EventsCompactionConfig, ResumabilityConfig
from google.adk.apps.llm_event_summarizer import LlmEventSummarizer
from google.adk.models import Gemini
from google.adk.runners import Runner

from kitchen_concierge.agents.sub_agents import build_kitchen_concierge_coordinator
from kitchen_concierge.config.secrets import get_secret_provider
from kitchen_concierge.config.settings import AppSettings, get_settings
from kitchen_concierge.memory.session_factory import create_memory_service, create_session_service
from kitchen_concierge.observability.logging import configure_logging
from kitchen_concierge.observability.tracing import configure_tracing
from kitchen_concierge.plugins.async_memory import AsyncMemoryConsolidationPlugin
from kitchen_concierge.plugins.guardrails import KitchenPolicyGuardrailPlugin
from kitchen_concierge.plugins.observability import ObservabilityAndAuditPlugin
from kitchen_concierge.prompts.constitution import COMPACTION_SUMMARIZER_PROMPT
from kitchen_concierge.routing.model_router import ModelRouter, TaskTier


def create_app(settings: AppSettings | None = None) -> App:
    """Construct the configured ADK ``App`` with compaction, caching, HITL resumability, and plugins."""
    cfg = settings or get_settings()
    configure_logging(cfg)
    configure_tracing(cfg)
    get_secret_provider().ensure_genai_credentials()

    router = ModelRouter(settings=cfg)
    coordinator = build_kitchen_concierge_coordinator(router=router)
    summarizer_model = router.get_model(TaskTier.SUMMARIZER)

    events_compaction_config = EventsCompactionConfig(
        compaction_interval=cfg.compaction_interval,
        overlap_size=cfg.compaction_overlap_size,
        token_threshold=cfg.compaction_token_threshold,
        event_retention_size=cfg.compaction_event_retention_size,
        summarizer=LlmEventSummarizer(
            llm=Gemini(model=summarizer_model),
            prompt_template=COMPACTION_SUMMARIZER_PROMPT,
        ),
    )

    uses_gemini_4 = cfg.model_fast.startswith("gemini-4") or cfg.model_reasoning.startswith(
        "gemini-4"
    )
    context_cache_config = (
        ContextCacheConfig(
            min_tokens=cfg.context_cache_min_tokens,
            ttl_seconds=cfg.context_cache_ttl_seconds,
            cache_intervals=10,
        )
        if cfg.enable_explicit_context_cache and not uses_gemini_4
        else None
    )

    return App(
        name=cfg.app_name,
        root_agent=coordinator,
        plugins=[
            KitchenPolicyGuardrailPlugin(settings=cfg),
            ObservabilityAndAuditPlugin(),
            AsyncMemoryConsolidationPlugin(),
        ],
        events_compaction_config=events_compaction_config,
        context_cache_config=context_cache_config,
        resumability_config=ResumabilityConfig(is_resumable=True),
    )


def build_runner(settings: AppSettings | None = None) -> Runner:
    """Create a production-wired ADK ``Runner`` with persistent DB sessions and vector memory."""
    cfg = settings or get_settings()
    adk_app = create_app(cfg)
    return Runner(
        app=adk_app,
        session_service=create_session_service(cfg),
        memory_service=create_memory_service(cfg),
        auto_create_session=True,
    )


# Standard ADK discovery exports for `adk web`, `adk run`, `adk eval`, and `adk deploy`.
app: App = create_app()
root_agent = app.root_agent
