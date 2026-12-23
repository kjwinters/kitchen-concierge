"""Typed application settings loaded from environment variables.

No secrets or API keys are hardcoded here; sensitive values are retrieved via
:class:`kitchen_concierge.config.secrets.SecretManagerProvider`.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppSettings(BaseSettings):
    """Runtime settings for Kitchen Concierge across local and GCP environments."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = Field(default="kitchen_concierge", description="ADK application identifier.")
    environment: Literal["development", "staging", "production", "test"] = Field(
        default="development",
        description="Deployment environment name.",
    )

    # Google Cloud & Secret Management
    google_cloud_project: str | None = Field(
        default=None,
        description="GCP project ID used for Secret Manager, Cloud DLP, Cloud Trace, and Firestore.",
    )
    google_cloud_location: str = Field(
        default="global",
        description="Vertex AI location for Gemini 4 inference (global, us, or eu).",
    )
    google_genai_use_vertexai: bool = Field(
        default=False,
        description="When true, route Gemini calls through Vertex AI instead of API key auth.",
    )
    secret_backend: Literal["env", "gcp_secret_manager"] = Field(
        default="env",
        description="Backend used to inject runtime secrets without hardcoding keys.",
    )
    gemini_api_key_secret_name: str = Field(
        default="kitchen-concierge-gemini-api-key",
        description="Google Cloud Secret Manager secret ID for the Gemini API key.",
    )
    grocery_api_key_secret_name: str = Field(
        default="kitchen-concierge-grocery-api-key",
        description="Google Cloud Secret Manager secret ID for the grocery fulfillment API.",
    )
    session_db_url_secret_name: str = Field(
        default="kitchen-concierge-session-db-url",
        description="Google Cloud Secret Manager secret ID for the ADK session database URL.",
    )

    # Strategic Model Routing (Gemini 4 Family)
    model_fast: str = Field(
        default="gemini-4-hydrogen",
        description="Fast, cost-efficient Gemini 4 model for routing, extraction, and tool orchestration.",
    )
    model_reasoning: str = Field(
        default="gemini-4-neon",
        description="Frontier Gemini 4 reasoning model for multi-constraint recipe planning & substitutions.",
    )
    model_frontier: str = Field(
        default="gemini-4-carbon",
        description="Strongest deliberate Gemini 4 model used when ModelRouter escalates high-complexity tasks.",
    )
    model_critic: str = Field(
        default="gemini-4-hydrogen",
        description="Fast Gemini 4 model for allergen, safety, and time-budget self-evaluation.",
    )
    model_summarizer: str = Field(
        default="gemini-4-hydrogen",
        description="Cost-efficient Gemini 4 model for ADK event history compaction summaries.",
    )

    # Context Compaction & Caching
    compaction_interval: int = Field(
        default=4,
        ge=1,
        description="Number of turns between sliding-window ADK event compactions.",
    )
    compaction_overlap_size: int = Field(
        default=1,
        ge=0,
        description="Number of recent invocations retained as overlap during compaction.",
    )
    compaction_token_threshold: int = Field(
        default=16_000,
        ge=1_000,
        description="Token safety backstop triggering immediate tail-retention compaction.",
    )
    compaction_event_retention_size: int = Field(
        default=6,
        ge=1,
        description="Number of newest raw events preserved verbatim on token-based compaction.",
    )
    enable_explicit_context_cache: bool = Field(
        default=False,
        description=(
            "Explicit ContextCacheConfig toggle. Gemini 4 models use automatic implicit caching "
            "(95% discount on prompts >= 4,096 tokens) and reject explicit cachedContents."
        ),
    )
    context_cache_min_tokens: int = Field(
        default=4_096,
        ge=256,
        description="Minimum prompt token count before explicit context caching activates (legacy models).",
    )
    context_cache_ttl_seconds: int = Field(
        default=1_800,
        ge=60,
        description="TTL in seconds for explicit cached context prefixes (legacy models).",
    )

    # Persistence & Long-Term Memory
    storage_backend: Literal["sqlite", "firestore"] = Field(
        default="sqlite",
        description="Persistent database backend for pantry inventory and household profiles.",
    )
    pantry_db_path: str = Field(
        default="data/kitchen_concierge.db",
        description="SQLite file path for local persistent pantry and recipe data.",
    )
    session_db_url: str = Field(
        default="sqlite+aiosqlite:///data/adk_sessions.db",
        description="SQLAlchemy async URL for ADK DatabaseSessionService.",
    )
    memory_backend: Literal["local_vector", "vertex_memory_bank"] = Field(
        default="local_vector",
        description="Semantic long-term culinary memory backend.",
    )
    memory_db_path: str = Field(
        default="data/culinary_memory.db",
        description="SQLite vector store path for local semantic culinary memory.",
    )
    vertex_agent_engine_id: str | None = Field(
        default=None,
        description="Vertex AI Agent Engine resource ID when using VertexAiMemoryBankService.",
    )

    # Guardrails & Human-in-the-Loop Policies
    max_grocery_order_usd: float = Field(
        default=150.0,
        gt=0.0,
        description="Hard spending ceiling enforced by policy plugin on grocery orders.",
    )
    bulk_pantry_deduction_hitl_threshold: int = Field(
        default=3,
        ge=1,
        description="Minimum number of pantry items deducted in one call that triggers HITL confirmation.",
    )
    enable_model_armor: bool = Field(
        default=False,
        description="Enable Google Cloud Model Armor screening when deployed on GCP.",
    )

    # Observability & PII Redaction
    log_level: str = Field(default="INFO", description="Structured JSON log level.")
    otel_exporter: Literal["none", "console", "gcp_trace"] = Field(
        default="none",
        description="OpenTelemetry span exporter backend.",
    )
    pii_redaction_backend: Literal["local", "cloud_dlp"] = Field(
        default="local",
        description="PII redaction engine for logs, traces, and memory pipelines.",
    )


@lru_cache(maxsize=1)
def get_settings() -> AppSettings:
    """Return cached runtime settings."""
    return AppSettings()
