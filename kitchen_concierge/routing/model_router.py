"""Strategic Model Routing layer selecting optimal Gemini 4 tiers and thinking levels.

Routes across the Gemini 4 family based on task class and constraint complexity:
- ``gemini-4-hydrogen`` (``LOW`` thinking): Fast, cost-efficient routing, pantry
  extraction, safety verification, fulfillment tool calls, and history compaction.
- ``gemini-4-neon`` (``MEDIUM`` thinking): Frontier reasoning with fast end-to-end
  completion for multi-constraint recipe planning, substitutions, and prep scheduling.
- ``gemini-4-carbon`` (``HIGH`` thinking): Deepest deliberate Gemini 4 frontier tier
  used when dynamic routing escalates complex multi-allergen or large-context tasks.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache

from google.genai import types
from pydantic import BaseModel, ConfigDict, Field

from kitchen_concierge.config.settings import AppSettings, get_settings
from kitchen_concierge.observability.logging import get_logger

logger = get_logger("kitchen_concierge.routing.model_router")


class TaskTier(StrEnum):
    """Logical Gemini 4 capability and cost/latency tiers."""

    FAST = "fast"
    REASONING = "reasoning"
    FRONTIER = "frontier"
    CRITIC = "critic"
    SUMMARIZER = "summarizer"


class RoutingDecision(BaseModel):
    """Auditable record of a strategic Gemini 4 model and thinking-level selection."""

    model_config = ConfigDict(extra="forbid")

    task_type: str
    selected_tier: TaskTier
    model_name: str
    thinking_level: str = Field(
        default="LOW",
        description="Gemini 4 thinking_level policy (LOW, MEDIUM, HIGH).",
    )
    reason: str
    escalated: bool = False
    estimated_cost_tier: str = Field(default="low", description="low | medium | high")


class ModelRouter:
    """Routes ADK agent roles and dynamic workloads across the Gemini 4 family."""

    def __init__(self, settings: AppSettings | None = None) -> None:
        self._settings = settings or get_settings()
        self._tier_map: dict[TaskTier, str] = {
            TaskTier.FAST: self._settings.model_fast,
            TaskTier.REASONING: self._settings.model_reasoning,
            TaskTier.FRONTIER: self._settings.model_frontier,
            TaskTier.CRITIC: self._settings.model_critic,
            TaskTier.SUMMARIZER: self._settings.model_summarizer,
        }
        self._thinking_map: dict[TaskTier, types.ThinkingLevel] = {
            TaskTier.FAST: types.ThinkingLevel.LOW,
            TaskTier.CRITIC: types.ThinkingLevel.LOW,
            TaskTier.SUMMARIZER: types.ThinkingLevel.LOW,
            TaskTier.REASONING: types.ThinkingLevel.MEDIUM,
            TaskTier.FRONTIER: types.ThinkingLevel.HIGH,
        }

    def get_model(self, tier: TaskTier) -> str:
        """Return the configured Gemini 4 model identifier for a given tier."""
        return self._tier_map[tier]

    def get_thinking_level(self, tier: TaskTier) -> types.ThinkingLevel:
        """Return the Gemini 4 ThinkingLevel paired with a given tier."""
        return self._thinking_map[tier]

    def build_generate_content_config(self, tier: TaskTier) -> types.GenerateContentConfig:
        """Build a Gemini 4-compliant GenerateContentConfig using thinking_level (no temperature)."""
        return types.GenerateContentConfig(
            thinking_config=types.ThinkingConfig(
                thinking_level=self.get_thinking_level(tier),
            )
        )

    def select_model_for_task(
        self,
        task_type: str,
        *,
        constraint_count: int = 1,
        multi_allergen: bool = False,
        tight_time_budget: bool = False,
        estimated_input_tokens: int = 0,
    ) -> RoutingDecision:
        """Select and log the optimal Gemini 4 model and thinking level for a task.

        Routing policy:
        - ``meal_planning`` / ``substitution_reasoning`` / ``weekly_prep`` ->
          ``gemini-4-neon`` (``REASONING``, ``MEDIUM`` thinking), escalating to
          ``gemini-4-carbon`` (``FRONTIER``, ``HIGH`` thinking) when combining multiple
          allergies, tight time pressure, and >=5 constraints or >24k input tokens.
        - ``safety_critic`` -> ``gemini-4-hydrogen`` (``CRITIC``, ``LOW`` thinking),
          escalating to ``gemini-4-neon`` when multi-allergen + >=5 constraints apply.
        - ``compaction_summary`` -> ``gemini-4-hydrogen`` (``SUMMARIZER``, ``LOW`` thinking).
        - ``coordinator_routing`` / ``pantry_lookup`` / ``fulfillment`` ->
          ``gemini-4-hydrogen`` (``FAST``, ``LOW`` thinking), escalating to
          ``gemini-4-neon`` for high simultaneous constraint complexity or >24k tokens.
        """
        normalized = task_type.strip().lower()
        escalated = False

        if normalized in {"meal_planning", "recipe_planning", "substitution_reasoning", "weekly_prep"}:
            if (multi_allergen and tight_time_budget and constraint_count >= 5) or (
                estimated_input_tokens > 24_000
            ):
                tier = TaskTier.FRONTIER
                escalated = True
                reason = (
                    "Escalated complex multi-allergen meal planning to Gemini 4 Carbon (HIGH thinking)."
                )
                cost_tier = "high"
            else:
                tier = TaskTier.REASONING
                reason = (
                    "Multi-constraint culinary planning and prep scheduling routes to Gemini 4 Neon."
                )
                cost_tier = "medium"
        elif normalized in {"compaction_summary", "history_compaction"}:
            tier = TaskTier.SUMMARIZER
            reason = "History compaction uses low-latency Gemini 4 Hydrogen (LOW thinking)."
            cost_tier = "low"
        elif normalized in {"safety_critic", "self_eval"}:
            if multi_allergen and constraint_count >= 5:
                tier = TaskTier.REASONING
                escalated = True
                reason = "Escalated critic to Gemini 4 Neon due to multi-allergen + high complexity."
                cost_tier = "medium"
            else:
                tier = TaskTier.CRITIC
                reason = "Deterministic tool-backed safety verification runs fast on Gemini 4 Hydrogen."
                cost_tier = "low"
        else:
            if (multi_allergen and tight_time_budget and constraint_count >= 4) or (
                estimated_input_tokens > 24_000
            ):
                tier = TaskTier.REASONING
                escalated = True
                reason = (
                    "Escalated to Gemini 4 Neon due to high simultaneous constraint complexity or context size."
                )
                cost_tier = "medium"
            else:
                tier = TaskTier.FAST
                reason = "Low-latency routing, pantry extraction, and fulfillment run on Gemini 4 Hydrogen."
                cost_tier = "low"

        decision = RoutingDecision(
            task_type=normalized,
            selected_tier=tier,
            model_name=self.get_model(tier),
            thinking_level=self.get_thinking_level(tier).name,
            reason=reason,
            escalated=escalated,
            estimated_cost_tier=cost_tier,
        )
        logger.info(
            "model_routing_decision",
            task_type=decision.task_type,
            selected_tier=decision.selected_tier.value,
            model_name=decision.model_name,
            thinking_level=decision.thinking_level,
            escalated=decision.escalated,
            reason=decision.reason,
        )
        return decision


@lru_cache(maxsize=1)
def get_model_router() -> ModelRouter:
    """Return the singleton strategic Gemini 4 ModelRouter."""
    return ModelRouter(settings=get_settings())
