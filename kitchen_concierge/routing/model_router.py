"""Strategic Model Routing layer selecting optimal Gemini tiers per task.

Routes high-frequency, low-latency tasks (intent routing, pantry extraction,
safety self-evaluation, tool execution, and context compaction) to Gemini Flash,
while routing multi-constraint culinary planning, ingredient substitution logic,
and complex parallel prep scheduling to Gemini Pro.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache

from pydantic import BaseModel, ConfigDict, Field

from kitchen_concierge.config.settings import AppSettings, get_settings
from kitchen_concierge.observability.logging import get_logger

logger = get_logger("kitchen_concierge.routing.model_router")


class TaskTier(StrEnum):
    """Logical model capability and cost/latency tiers."""

    FAST = "fast"
    REASONING = "reasoning"
    CRITIC = "critic"
    SUMMARIZER = "summarizer"


class RoutingDecision(BaseModel):
    """Auditable record of a strategic model selection decision."""

    model_config = ConfigDict(extra="forbid")

    task_type: str
    selected_tier: TaskTier
    model_name: str
    reason: str
    escalated_to_pro: bool = False
    estimated_cost_tier: str = Field(default="low", description="low | medium | high")


class ModelRouter:
    """Routes ADK agent roles and dynamic workloads to appropriate Gemini models."""

    def __init__(self, settings: AppSettings | None = None) -> None:
        self._settings = settings or get_settings()
        self._tier_map: dict[TaskTier, str] = {
            TaskTier.FAST: self._settings.model_fast,
            TaskTier.REASONING: self._settings.model_reasoning,
            TaskTier.CRITIC: self._settings.model_critic,
            TaskTier.SUMMARIZER: self._settings.model_summarizer,
        }

    def get_model(self, tier: TaskTier) -> str:
        """Return the configured Gemini model identifier for a given tier."""
        return self._tier_map[tier]

    def select_model_for_task(
        self,
        task_type: str,
        *,
        constraint_count: int = 1,
        multi_allergen: bool = False,
        tight_time_budget: bool = False,
        estimated_input_tokens: int = 0,
    ) -> RoutingDecision:
        """Select and log the optimal Gemini model based on task class and complexity.

        Routing policy:
        - ``meal_planning`` / ``substitution_reasoning`` / ``weekly_prep`` -> Pro (`REASONING`).
        - ``safety_critic`` -> Flash (`CRITIC`) unless multi-allergen + >=4 constraints escalate.
        - ``compaction_summary`` -> Flash (`SUMMARIZER`).
        - ``coordinator_routing`` / ``pantry_lookup`` / ``fulfillment`` -> Flash (`FAST`),
          with dynamic escalation to Pro if a query combines multiple allergies, tight time
          pressure, and high constraint count (>= 5) or very large context (> 24k tokens).
        """
        normalized = task_type.strip().lower()
        escalated = False

        if normalized in {"meal_planning", "recipe_planning", "substitution_reasoning", "weekly_prep"}:
            tier = TaskTier.REASONING
            reason = "Multi-constraint culinary planning and prep-timeline optimization requires Pro reasoning."
            cost_tier = "high"
        elif normalized in {"compaction_summary", "history_compaction"}:
            tier = TaskTier.SUMMARIZER
            reason = "History compaction uses low-cost Flash summarizer to keep token overhead flat."
            cost_tier = "low"
        elif normalized in {"safety_critic", "self_eval"}:
            if multi_allergen and constraint_count >= 5:
                tier = TaskTier.REASONING
                escalated = True
                reason = "Escalated critic to Pro due to multi-allergen + high constraint complexity."
                cost_tier = "high"
            else:
                tier = TaskTier.CRITIC
                reason = "Deterministic tool-backed safety verification runs fast on Flash."
                cost_tier = "low"
        else:
            if (multi_allergen and tight_time_budget and constraint_count >= 4) or (
                estimated_input_tokens > 24_000
            ):
                tier = TaskTier.REASONING
                escalated = True
                reason = (
                    "Escalated to Pro due to high simultaneous constraint complexity or context size."
                )
                cost_tier = "high"
            else:
                tier = TaskTier.FAST
                reason = "Low-latency routing, pantry extraction, and tool execution run on Flash."
                cost_tier = "low"

        decision = RoutingDecision(
            task_type=normalized,
            selected_tier=tier,
            model_name=self.get_model(tier),
            reason=reason,
            escalated_to_pro=escalated,
            estimated_cost_tier=cost_tier,
        )
        logger.info(
            "model_routing_decision",
            task_type=decision.task_type,
            selected_tier=decision.selected_tier.value,
            model_name=decision.model_name,
            escalated_to_pro=decision.escalated_to_pro,
            reason=decision.reason,
        )
        return decision


@lru_cache(maxsize=1)
def get_model_router() -> ModelRouter:
    """Return the singleton strategic ModelRouter."""
    return ModelRouter(settings=get_settings())
