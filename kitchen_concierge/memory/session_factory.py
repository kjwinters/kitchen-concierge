"""Factories for persistent ADK SessionService and MemoryService backends."""

from __future__ import annotations

from pathlib import Path

from google.adk.memory import BaseMemoryService, VertexAiMemoryBankService
from google.adk.sessions import BaseSessionService, DatabaseSessionService

from kitchen_concierge.config.secrets import SecretManagerProvider, get_secret_provider
from kitchen_concierge.config.settings import AppSettings, get_settings
from kitchen_concierge.memory.vector_memory import (
    CulinaryVectorMemoryService,
    get_culinary_memory_service,
)


def create_session_service(
    settings: AppSettings | None = None,
    secret_provider: SecretManagerProvider | None = None,
) -> BaseSessionService:
    """Create a persistent ADK ``DatabaseSessionService`` (SQLite locally, Cloud SQL in GCP).

    Ensures the local SQLite directory exists when using a ``sqlite+aiosqlite:///`` URL.
    """
    cfg = settings or get_settings()
    secrets = secret_provider or (
        SecretManagerProvider(settings=cfg) if settings is not None else get_secret_provider()
    )
    db_url = secrets.get_session_db_url()

    if db_url.startswith("sqlite+aiosqlite:///"):
        raw_path = db_url.removeprefix("sqlite+aiosqlite:///")
        if raw_path and raw_path != ":memory:":
            Path(raw_path).parent.mkdir(parents=True, exist_ok=True)

    return DatabaseSessionService(db_url=db_url)


def create_memory_service(settings: AppSettings | None = None) -> BaseMemoryService:
    """Create the configured long-term semantic memory service.

    Returns :class:`VertexAiMemoryBankService` when ``MEMORY_BACKEND=vertex_memory_bank``
    and ``GOOGLE_CLOUD_PROJECT`` + ``VERTEX_AGENT_ENGINE_ID`` are configured; otherwise
    returns the persistent local :class:`CulinaryVectorMemoryService`.
    """
    cfg = settings or get_settings()
    if (
        cfg.memory_backend == "vertex_memory_bank"
        and cfg.google_cloud_project
        and cfg.vertex_agent_engine_id
    ):
        return VertexAiMemoryBankService(
            project=cfg.google_cloud_project,
            location=cfg.google_cloud_location,
            agent_engine_id=cfg.vertex_agent_engine_id,
        )
    if settings is not None:
        return CulinaryVectorMemoryService(settings=cfg)
    return get_culinary_memory_service()
