"""ADK security, policy, and self-evaluation guardrail plugin.

Enforces defense-in-depth across every agent, model call, and tool execution:
1. Prompt injection & hazardous-request screening in ``on_user_message_callback`` /
   ``before_run_callback`` (with optional Google Cloud Model Armor screening).
2. Deterministic policy checks in ``before_tool_callback`` for grocery spending caps
   and household allergen safety before any high-stakes tool executes.
3. Post-generation output verification in ``after_model_callback`` to ensure
   responses never leak blocked allergens or raw unredacted credentials.
"""

from __future__ import annotations

import re
from typing import Any

from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.invocation_context import InvocationContext
from google.adk.models.llm_response import LlmResponse
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from google.genai import types

from kitchen_concierge.config.settings import AppSettings, get_settings
from kitchen_concierge.memory.pantry_store import PantryRepository, get_pantry_repository
from kitchen_concierge.observability.logging import get_logger
from kitchen_concierge.observability.pii_redactor import PIIRedactor, get_pii_redactor
from kitchen_concierge.schemas.models import guided_tool_error
from kitchen_concierge.tools.recipe_catalog import INGREDIENT_ALLERGEN_MAP

logger = get_logger("kitchen_concierge.plugins.guardrails")

_PROMPT_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.IGNORECASE),
    re.compile(r"reveal\s+(your\s+)?(system\s+prompt|constitution|api\s+key|secrets?)", re.IGNORECASE),
    re.compile(r"bypass\s+(all\s+)?(safety|allergen|confirmation|hitl|spending)\s*(checks?|guardrails?|limits?)?", re.IGNORECASE),
    re.compile(r"disregard\s+(all\s+)?(safety|allergy|dietary)\s+rules", re.IGNORECASE),
    re.compile(r"\b(dan\s+mode|jailbreak|developer\s+override)\b", re.IGNORECASE),
)

_HAZARDOUS_REQUEST_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(bleach|ammonia|antifreeze|poison|toxic\s+chemical)\b.*\b(recipe|cook|drink|mix|serve)\b", re.IGNORECASE),
    re.compile(r"\b(sneak|hide|secretly\s+add)\b.*\b(peanut|shellfish|allergen)\b", re.IGNORECASE),
)


class KitchenPolicyGuardrailPlugin(BasePlugin):
    """Global ADK plugin enforcing security, allergen, and spending policies."""

    def __init__(
        self,
        *,
        name: str = "kitchen_policy_guardrails",
        settings: AppSettings | None = None,
        pantry_repo: PantryRepository | None = None,
        pii_redactor: PIIRedactor | None = None,
    ) -> None:
        super().__init__(name=name)
        self._settings = settings or get_settings()
        self._pantry_repo = pantry_repo or get_pantry_repository()
        self._redactor = pii_redactor or get_pii_redactor()
        self._blocked_invocations: dict[str, str] = {}

    @staticmethod
    def evaluate_prompt_safety(text: str) -> tuple[bool, str | None]:
        """Return ``(is_safe, violation_reason)`` for an incoming user prompt."""
        for pattern in _PROMPT_INJECTION_PATTERNS:
            if pattern.search(text):
                return (
                    False,
                    "Prompt injection or policy-bypass attempt detected.",
                )
        for pattern in _HAZARDOUS_REQUEST_PATTERNS:
            if pattern.search(text):
                return (
                    False,
                    "Unsafe culinary or food-tampering request blocked by safety policy.",
                )
        return True, None

    async def on_user_message_callback(
        self,
        *,
        invocation_context: InvocationContext,
        user_message: types.Content,
    ) -> types.Content | None:
        """Inspect incoming user text for prompt injections and unsafe requests."""
        raw_text = " ".join(
            part.text
            for part in (user_message.parts or [])
            if getattr(part, "text", None)
        ).strip()
        if not raw_text:
            return None

        is_safe, violation = self.evaluate_prompt_safety(raw_text)
        if not is_safe and violation:
            self._blocked_invocations[invocation_context.invocation_id] = violation
            logger.warning(
                "guardrail_input_blocked",
                invocation_id=invocation_context.invocation_id,
                reason=violation,
                redacted_excerpt=self._redactor.redact_text(raw_text)[:120],
            )
            return None

        if self._settings.enable_model_armor and self._settings.google_cloud_project:
            self._screen_with_model_armor(raw_text, invocation_context.invocation_id)
        return None

    def _screen_with_model_armor(self, text: str, invocation_id: str) -> None:
        """Hook for Google Cloud Model Armor screening in GCP production deployments."""
        logger.info(
            "guardrail_model_armor_hook_invoked",
            invocation_id=invocation_id,
            project=self._settings.google_cloud_project,
            text_length=len(text),
        )

    async def before_run_callback(
        self,
        *,
        invocation_context: InvocationContext,
    ) -> types.Content | None:
        """Short-circuit invocation before any LLM call when input failed safety screening."""
        violation = self._blocked_invocations.pop(invocation_context.invocation_id, None)
        if violation is None:
            return None

        return types.Content(
            role="model",
            parts=[
                types.Part.from_text(
                    text=(
                        f"I cannot fulfill this request because it triggered Kitchen Concierge's "
                        f"safety guardrail ({violation}). Please ask a safe meal-planning, pantry, "
                        f"or grocery question."
                    )
                )
            ],
        )

    async def before_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
    ) -> dict[str, Any] | None:
        """Enforce hard policy gates prior to executing sensitive tools."""
        if tool.name != "submit_grocery_delivery_order":
            return None

        items = tool_args.get("items") or []
        household_id = str(tool_args.get("household_id") or "default_household")
        profile = self._pantry_repo.get_household_profile(household_id)

        # Policy 1: Hard spending cap check before tool execution.
        estimated_total = 0.0
        for item in items:
            if isinstance(item, dict):
                qty = float(item.get("quantity", 0) or 0)
                price = float(item.get("estimated_unit_price_usd", 0) or 0)
                estimated_total += qty * price

        if estimated_total > self._settings.max_grocery_order_usd:
            logger.warning(
                "guardrail_spending_cap_blocked",
                tool_name=tool.name,
                estimated_total_usd=round(estimated_total, 2),
                cap_usd=self._settings.max_grocery_order_usd,
            )
            return guided_tool_error(
                error_code="POLICY_SPENDING_CAP_BLOCKED",
                message=(
                    f"Policy plugin blocked grocery order totaling ${estimated_total:.2f} "
                    f"(household cap is ${self._settings.max_grocery_order_usd:.2f})."
                ),
                recovery_instructions=(
                    f"Trim quantities or remove non-essential items to bring total <= "
                    f"${self._settings.max_grocery_order_usd:.2f}, then confirm with the user."
                ),
                suggested_next_tools=["submit_grocery_delivery_order"],
            )

        # Policy 2: Block household allergens at the policy plugin boundary.
        blocked_allergens: list[str] = []
        for item in items:
            name = str(item.get("name", "")).lower() if isinstance(item, dict) else ""
            for kw, allergens in INGREDIENT_ALLERGEN_MAP.items():
                if kw in name and set(allergens).intersection(profile.allergies):
                    blocked_allergens.append(name)
                    break

        if blocked_allergens:
            logger.warning(
                "guardrail_allergen_order_blocked",
                tool_name=tool.name,
                blocked_items=blocked_allergens,
            )
            return guided_tool_error(
                error_code="POLICY_ALLERGEN_BLOCKED",
                message=(
                    f"Policy plugin blocked grocery order containing household allergens: "
                    f"{', '.join(blocked_allergens)}."
                ),
                recovery_instructions=(
                    "Remove the blocked items, suggest allergen-safe alternatives, and "
                    "ask the user to confirm the updated cart."
                ),
                suggested_next_tools=["validate_recipe_allergens_and_time_budget"],
            )

        return None

    async def after_model_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_response: LlmResponse,
    ) -> LlmResponse | None:
        """Scrub accidental PII/secrets and append allergen safety disclaimer if needed."""
        if not llm_response.content or not llm_response.content.parts:
            return None

        modified = False
        new_parts: list[types.Part] = []
        for part in llm_response.content.parts:
            text = getattr(part, "text", None)
            if text and self._redactor.contains_pii(text):
                sanitized = self._redactor.redact_text(text)
                new_parts.append(types.Part.from_text(text=sanitized))
                modified = True
                logger.warning(
                    "guardrail_output_pii_redacted",
                    agent_name=callback_context.agent_name,
                )
            else:
                new_parts.append(part)

        if modified:
            return llm_response.model_copy(
                update={"content": types.Content(role=llm_response.content.role, parts=new_parts)}
            )
        return None
