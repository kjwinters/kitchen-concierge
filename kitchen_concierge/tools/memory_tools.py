"""Persistent semantic memory search and non-blocking async consolidation tools."""

from __future__ import annotations

from typing import Any

from google.adk.tools import ToolContext
from pydantic import ValidationError

from kitchen_concierge.config.settings import get_settings
from kitchen_concierge.memory.async_consolidator import get_async_consolidator
from kitchen_concierge.memory.vector_memory import get_culinary_memory_service
from kitchen_concierge.schemas.models import (
    MemoryConsolidationInput,
    MemoryConsolidationOutput,
    MemorySearchInput,
    MemorySearchOutput,
    guided_tool_error,
)


async def retrieve_household_culinary_memory(
    query: str,
    top_k: int = 5,
    user_id: str = "default_user",
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Semantically search persistent long-term culinary memory for past preferences and notes.

    Call this tool to recall household likes, dislikes, allergies, favorite past
    recipes, or special weeknight cooking constraints captured across previous
    sessions.

    Args:
        query: Natural-language search query (e.g., ``"weeknight chicken favorites"``,
            ``"household allergies"``, ``"disliked herbs"``).
        top_k: Maximum number of matching memory records to return (1–20, defaults to 5).
        user_id: User scope identifier (defaults to the active session user or
            ``"default_user"``).
        tool_context: ADK runtime ``ToolContext`` injected automatically.

    Returns:
        A JSON dictionary matching :class:`MemorySearchOutput` containing ranked
        PII-redacted memory entries, or a :class:`ToolErrorResponse` on invalid input.
    """
    resolved_user_id = (
        tool_context.user_id
        if tool_context is not None and getattr(tool_context, "user_id", None)
        else user_id
    )
    try:
        validated = MemorySearchInput(
            user_id=resolved_user_id,
            query=query,
            top_k=top_k,
        )
    except ValidationError as exc:
        return guided_tool_error(
            error_code="INVALID_MEMORY_SEARCH_INPUT",
            message=f"Invalid culinary memory search input: {exc.errors()[0]['msg']}",
            recovery_instructions="Provide a descriptive query string (at least 2 chars) and top_k between 1 and 20.",
            suggested_next_tools=["retrieve_household_culinary_memory"],
        )

    memory_service = get_culinary_memory_service()
    response = await memory_service.search_memory(
        app_name=get_settings().app_name,
        user_id=validated.user_id,
        query=validated.query,
    )
    formatted: list[dict[str, object]] = []
    for entry in response.memories[: validated.top_k]:
        text = ""
        if entry.content and entry.content.parts:
            text = " ".join(p.text for p in entry.content.parts if getattr(p, "text", None))
        formatted.append(
            {
                "memory_id": entry.id,
                "author": entry.author,
                "timestamp": entry.timestamp,
                "text": text,
                "metadata": entry.custom_metadata or {},
            }
        )

    return MemorySearchOutput(
        query=validated.query,
        result_count=len(formatted),
        memories=formatted,
    ).model_dump(mode="json")


def schedule_async_preference_consolidation(
    fact_summary: str,
    category: str = "cooking_note",
    user_id: str = "default_user",
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Queue a household preference, allergy, or recipe rating for background memory storage.

    Returns immediately without blocking the conversation turn while the
    :class:`AsyncMemoryConsolidator` scrubs PII, updates the persistent household
    allergy profile when relevant, and upserts embeddings in the background.

    Args:
        fact_summary: Concise fact to persist (e.g., ``"Household loves spicy chickpea bowls"``,
            ``"New allergy: tree nuts"``). Any accidental PII (email/phone/address) is
            automatically redacted before storage.
        category: Memory classification — must be one of ``allergy``,
            ``dietary_preference``, ``liked_recipe``, ``disliked_ingredient``,
            or ``cooking_note``.
        user_id: Target user scope (defaults to active session user or ``"default_user"``).
        tool_context: ADK runtime ``ToolContext`` injected automatically.

    Returns:
        A JSON dictionary matching :class:`MemoryConsolidationOutput` with
        ``status="queued"``, ``job_id``, and a PII-redacted preview.
    """
    resolved_user_id = (
        tool_context.user_id
        if tool_context is not None and getattr(tool_context, "user_id", None)
        else user_id
    )
    try:
        validated = MemoryConsolidationInput(
            user_id=resolved_user_id,
            category=category,
            fact_summary=fact_summary,
        )
    except ValidationError as exc:
        return guided_tool_error(
            error_code="INVALID_MEMORY_CONSOLIDATION_INPUT",
            message=f"Could not queue memory consolidation: {exc.errors()[0]['msg']}",
            recovery_instructions=(
                "Provide fact_summary (3–500 chars) and category in "
                "{allergy, dietary_preference, liked_recipe, disliked_ingredient, cooking_note}."
            ),
            suggested_next_tools=["schedule_async_preference_consolidation"],
        )

    consolidator = get_async_consolidator()
    job_id, redacted_preview = consolidator.enqueue_consolidation(
        user_id=validated.user_id,
        raw_text=validated.fact_summary,
        category=validated.category,
    )
    return MemoryConsolidationOutput(
        job_id=job_id,
        category=validated.category,
        redacted_preview=redacted_preview,
        message=(
            f"Scheduled background memory consolidation job {job_id} ({validated.category}). "
            "UI response continues without blocking."
        ),
    ).model_dump(mode="json")
