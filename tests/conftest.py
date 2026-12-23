"""Shared pytest fixtures providing isolated temp databases and clean singletons per test."""

from __future__ import annotations

from pathlib import Path

import pytest

from kitchen_concierge.config.secrets import get_secret_provider
from kitchen_concierge.config.settings import AppSettings, get_settings
from kitchen_concierge.memory.async_consolidator import (
    AsyncMemoryConsolidator,
    get_async_consolidator,
)
from kitchen_concierge.memory.pantry_store import PantryRepository, get_pantry_repository
from kitchen_concierge.memory.vector_memory import (
    CulinaryVectorMemoryService,
    get_culinary_memory_service,
)
from kitchen_concierge.observability.pii_redactor import get_pii_redactor
from kitchen_concierge.routing.model_router import get_model_router


@pytest.fixture(autouse=True)
def isolated_runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AppSettings:
    """Point every test at isolated temporary SQLite files and reset cached singletons."""
    pantry_db = tmp_path / "pantry.db"
    memory_db = tmp_path / "memory.db"
    session_db = tmp_path / "sessions.db"

    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setenv("SECRET_BACKEND", "env")
    monkeypatch.setenv("STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("MEMORY_BACKEND", "local_vector")
    monkeypatch.setenv("PII_REDACTION_BACKEND", "local")
    monkeypatch.setenv("OTEL_EXPORTER", "none")
    monkeypatch.setenv("PANTRY_DB_PATH", str(pantry_db))
    monkeypatch.setenv("MEMORY_DB_PATH", str(memory_db))
    monkeypatch.setenv("SESSION_DB_URL", f"sqlite+aiosqlite:///{session_db}")

    for cached in (
        get_settings,
        get_secret_provider,
        get_pantry_repository,
        get_culinary_memory_service,
        get_async_consolidator,
        get_pii_redactor,
        get_model_router,
    ):
        cached.cache_clear()

    yield get_settings()

    for cached in (
        get_settings,
        get_secret_provider,
        get_pantry_repository,
        get_culinary_memory_service,
        get_async_consolidator,
        get_pii_redactor,
        get_model_router,
    ):
        cached.cache_clear()


@pytest.fixture
def isolated_consolidator(isolated_runtime: AppSettings) -> AsyncMemoryConsolidator:
    """Return a fresh AsyncMemoryConsolidator backed by the test's isolated SQLite stores."""
    return AsyncMemoryConsolidator(
        memory_service=CulinaryVectorMemoryService(settings=isolated_runtime),
        pantry_repo=PantryRepository(settings=isolated_runtime),
        settings=isolated_runtime,
    )
