"""Tests for Context & Memory: constitution, compaction, persistent DB/vectors, and async consolidation."""

from __future__ import annotations

import pytest

from kitchen_concierge.agent import create_app
from kitchen_concierge.config.settings import AppSettings
from kitchen_concierge.memory.async_consolidator import AsyncMemoryConsolidator
from kitchen_concierge.memory.pantry_store import PantryRepository
from kitchen_concierge.memory.session_factory import create_session_service
from kitchen_concierge.memory.vector_memory import CulinaryVectorMemoryService
from kitchen_concierge.prompts.constitution import GLOBAL_KITCHEN_CONSTITUTION
from kitchen_concierge.schemas.models import AllergenType, PantryItem


def test_app_configures_compaction_context_cache_and_resumability(isolated_runtime: AppSettings) -> None:
    adk_app = create_app(isolated_runtime)

    assert adk_app.events_compaction_config is not None
    assert adk_app.events_compaction_config.compaction_interval == isolated_runtime.compaction_interval
    assert adk_app.events_compaction_config.token_threshold == isolated_runtime.compaction_token_threshold
    assert adk_app.events_compaction_config.summarizer is not None

    # Gemini 4 uses automatic implicit caching (95% discount) and does not allow explicit cachedContents
    assert adk_app.context_cache_config is None

    # Legacy models can still opt into explicit ContextCacheConfig
    legacy_settings = isolated_runtime.model_copy(
        update={
            "model_fast": "gemini-2.5-flash",
            "model_reasoning": "gemini-2.5-pro",
            "enable_explicit_context_cache": True,
        }
    )
    legacy_app = create_app(legacy_settings)
    assert legacy_app.context_cache_config is not None
    assert legacy_app.context_cache_config.min_tokens == legacy_settings.context_cache_min_tokens

    assert adk_app.resumability_config is not None
    assert adk_app.resumability_config.is_resumable is True

    assert "Zero-Tolerance Allergen Safety" in GLOBAL_KITCHEN_CONSTITUTION
    assert adk_app.root_agent.global_instruction == GLOBAL_KITCHEN_CONSTITUTION


def test_pantry_repository_persists_across_restarts(isolated_runtime: AppSettings) -> None:
    repo_first = PantryRepository(settings=isolated_runtime)
    action, item = repo_first.upsert_pantry_item(
        PantryItem(name="quinoa", quantity=350, unit="g", category="grain", expires_in_days=120)
    )
    assert action == "added"
    assert item.quantity == 350

    # Re-open fresh repository instance pointing at same SQLite file
    repo_second = PantryRepository(settings=isolated_runtime)
    loaded = repo_second.get_pantry_item("quinoa")
    assert loaded is not None
    assert loaded.quantity == 350


@pytest.mark.asyncio
async def test_database_session_service_persists_session_state(isolated_runtime: AppSettings) -> None:
    service = create_session_service(isolated_runtime)
    created = await service.create_session(
        app_name=isolated_runtime.app_name,
        user_id="cook_1",
        session_id="sess_persist_1",
        state={"time_budget_minutes": 20, "preferred_cuisine": "mediterranean"},
    )
    assert created.id == "sess_persist_1"

    fetched = await service.get_session(
        app_name=isolated_runtime.app_name,
        user_id="cook_1",
        session_id="sess_persist_1",
    )
    assert fetched is not None
    assert fetched.state["time_budget_minutes"] == 20


@pytest.mark.asyncio
async def test_vector_memory_persists_and_redacts_pii(isolated_runtime: AppSettings) -> None:
    memory = CulinaryVectorMemoryService(settings=isolated_runtime)
    memory.store_fact_sync(
        app_name=isolated_runtime.app_name,
        user_id="cook_2",
        text="Loved spicy black bean tacos! Contact me at cook2@example.com or 555-123-4567.",
        category="liked_recipe",
    )

    reloaded = CulinaryVectorMemoryService(settings=isolated_runtime)
    result = await reloaded.search_memory(
        app_name=isolated_runtime.app_name,
        user_id="cook_2",
        query="favorite black bean tacos",
    )
    assert len(result.memories) >= 1
    top_text = result.memories[0].content.parts[0].text
    assert "black bean tacos" in top_text.lower()
    assert "cook2@example.com" not in top_text
    assert "555-123-4567" not in top_text
    assert "[REDACTED_EMAIL]" in top_text


@pytest.mark.asyncio
async def test_async_memory_consolidator_runs_in_background_and_updates_allergies(
    isolated_consolidator: AsyncMemoryConsolidator,
    isolated_runtime: AppSettings,
) -> None:
    job_id, preview = isolated_consolidator.enqueue_consolidation(
        user_id="cook_3",
        raw_text="New household allergy: severe allergy to almonds and tree nuts. Email alert to parent@example.com.",
        category="allergy",
    )
    assert job_id.startswith("memjob_")
    assert "parent@example.com" not in preview

    await isolated_consolidator.flush(timeout_seconds=5.0)
    assert job_id in isolated_consolidator.completed_job_ids

    profile = PantryRepository(settings=isolated_runtime).get_household_profile()
    assert AllergenType.TREE_NUTS in profile.allergies
    await isolated_consolidator.shutdown()
