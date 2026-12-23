"""ADK plugin dispatching non-blocking background memory consolidation after turns."""

from __future__ import annotations

import re

from google.adk.agents.invocation_context import InvocationContext
from google.adk.plugins.base_plugin import BasePlugin
from google.genai import types

from kitchen_concierge.memory.async_consolidator import (
    AsyncMemoryConsolidator,
    get_async_consolidator,
)
from kitchen_concierge.observability.logging import get_logger

logger = get_logger("kitchen_concierge.plugins.async_memory")

_MEMORY_SIGNAL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("allergy", re.compile(r"\b(allergic|allergy|allergies|intolerant)\b", re.IGNORECASE)),
    ("liked_recipe", re.compile(r"\b(loved|favorite|favourite|delicious|make\s+again)\b", re.IGNORECASE)),
    ("disliked_ingredient", re.compile(r"\b(hate|dislike|can't\s+stand|avoid)\b", re.IGNORECASE)),
    ("dietary_preference", re.compile(r"\b(vegetarian|vegan|gluten[\s-]free|dairy[\s-]free|low[\s-]carb|keto|halal|kosher)\b", re.IGNORECASE)),
)


class AsyncMemoryConsolidationPlugin(BasePlugin):
    """Automatically schedules non-blocking memory consolidation after each run."""

    def __init__(
        self,
        *,
        name: str = "kitchen_async_memory",
        consolidator: AsyncMemoryConsolidator | None = None,
    ) -> None:
        super().__init__(name=name)
        self._consolidator = consolidator or get_async_consolidator()
        self._pending_user_texts: dict[str, tuple[str, str]] = {}

    async def on_user_message_callback(
        self,
        *,
        invocation_context: InvocationContext,
        user_message: types.Content,
    ) -> types.Content | None:
        """Capture latest user text for post-turn background distillation."""
        text = " ".join(
            part.text
            for part in (user_message.parts or [])
            if getattr(part, "text", None)
        ).strip()
        if text:
            user_id = (
                invocation_context.session.user_id
                if invocation_context.session
                else "default_user"
            )
            self._pending_user_texts[invocation_context.invocation_id] = (user_id, text)
        return None

    async def after_run_callback(
        self,
        *,
        invocation_context: InvocationContext,
    ) -> None:
        """Dispatch background consolidation task without blocking the response."""
        captured = self._pending_user_texts.pop(invocation_context.invocation_id, None)
        if not captured:
            return
        user_id, text = captured
        category = self._classify_memory_signal(text)
        if category is None:
            return

        job_id, _ = self._consolidator.enqueue_consolidation(
            user_id=user_id,
            raw_text=text,
            category=category,
            metadata={"invocation_id": invocation_context.invocation_id, "source": "after_run_hook"},
        )
        logger.info(
            "after_run_async_memory_dispatched",
            invocation_id=invocation_context.invocation_id,
            job_id=job_id,
            category=category,
        )

    @staticmethod
    def _classify_memory_signal(text: str) -> str | None:
        """Return memory category if user turn carries durable preference/allergy signal."""
        for category, pattern in _MEMORY_SIGNAL_PATTERNS:
            if pattern.search(text):
                return category
        return None
