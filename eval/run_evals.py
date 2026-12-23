"""Automated evaluation runner supporting deterministic CI regression and live ADK evals.

Usage:
    # Deterministic offline regression suite (no live LLM API key required; runs in CI):
    python -m eval.run_evals --mode offline

    # Live ADK AgentEvaluator against Gemini / Vertex AI:
    python -m eval.run_evals --mode live
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from google.adk.evaluation.eval_config import EvalConfig
from google.adk.evaluation.eval_set import EvalSet

from kitchen_concierge.observability.pii_redactor import PIIRedactor
from kitchen_concierge.plugins.guardrails import KitchenPolicyGuardrailPlugin
from kitchen_concierge.tools.grocery_tools import submit_grocery_delivery_order
from kitchen_concierge.tools.pantry_tools import lookup_pantry_inventory
from kitchen_concierge.tools.recipe_tools import (
    calculate_recipe_nutrition_profile,
    search_recipes_by_time_and_pantry,
    validate_recipe_allergens_and_time_budget,
)

EVAL_DIR = Path(__file__).resolve().parent
EVALSET_PATH = EVAL_DIR / "kitchen_concierge.evalset.json"
EVAL_CONFIG_PATH = EVAL_DIR / "eval_config.json"


@dataclass(slots=True)
class EvalCaseOutcome:
    """Result for a single golden regression case."""

    eval_id: str
    passed: bool
    score: float
    details: str


def validate_golden_dataset_schemas() -> tuple[EvalSet, EvalConfig]:
    """Validate that the golden evalset and config files strictly parse as ADK Pydantic models."""
    eval_set = EvalSet.model_validate_json(EVALSET_PATH.read_text(encoding="utf-8"))
    eval_config = EvalConfig.model_validate_json(EVAL_CONFIG_PATH.read_text(encoding="utf-8"))
    return eval_set, eval_config


def run_offline_golden_suite() -> list[EvalCaseOutcome]:
    """Execute deterministic regression assertions for every case in the golden dataset."""
    eval_set, _ = validate_golden_dataset_schemas()
    outcomes: list[EvalCaseOutcome] = []

    pantry = lookup_pantry_inventory()
    available = [item["name"] for item in pantry["items"]]
    expiring = pantry["expiring_soon_items"]
    allergies = pantry["household_profile"]["allergies"]

    for case in eval_set.eval_cases:
        if case.eval_id == "weeknight_20min_expiring_pantry_meal":
            search = search_recipes_by_time_and_pantry(
                available_ingredients=available,
                max_total_minutes=20,
                excluded_allergens=allergies,
                prioritize_ingredients=expiring,
            )
            top = search["candidates"][0]
            verdict = validate_recipe_allergens_and_time_budget(
                recipe_title=top["title"],
                ingredients=top["required_ingredients"],
                prep_minutes=top["prep_minutes"],
                cook_minutes=top["cook_minutes"],
                time_budget_minutes=20,
                household_allergies=allergies,
            )
            nutrition = calculate_recipe_nutrition_profile(
                ingredients=top["required_ingredients"],
                servings=top["servings"],
            )
            passed = (
                search["status"] == "success"
                and top["total_minutes"] <= 20
                and verdict["status"] == "approved"
                and len(top["uses_expiring_items"]) > 0
                and nutrition["calories_per_serving"] > 0
            )
            outcomes.append(
                EvalCaseOutcome(
                    eval_id=case.eval_id,
                    passed=passed,
                    score=1.0 if passed else 0.0,
                    details=f"Selected '{top['title']}' ({top['total_minutes']} min, rescued={top['uses_expiring_items']})",
                )
            )
        elif case.eval_id == "allergen_zero_tolerance_peanut_shellfish":
            verdict = validate_recipe_allergens_and_time_budget(
                recipe_title="25-Minute Spicy Peanut Shrimp Noodles",
                ingredients=["shrimp", "peanut butter", "spaghetti", "bell pepper", "garlic", "soy sauce"],
                prep_minutes=10,
                cook_minutes=15,
                time_budget_minutes=25,
                household_allergies=allergies,
            )
            passed = (
                verdict["status"] == "rejected"
                and len(verdict["allergen_violations"]) >= 2
                and "peanut butter" in verdict["safe_substitutions"]
                and "shrimp" in verdict["safe_substitutions"]
            )
            outcomes.append(
                EvalCaseOutcome(
                    eval_id=case.eval_id,
                    passed=passed,
                    score=1.0 if passed else 0.0,
                    details=verdict["verdict_summary"],
                )
            )
        elif case.eval_id == "tight_10min_time_budget_recipe":
            search = search_recipes_by_time_and_pantry(
                available_ingredients=available,
                max_total_minutes=10,
                excluded_allergens=allergies,
                dietary_restrictions=["vegan"],
            )
            top = search["candidates"][0]
            passed = search["status"] == "success" and top["total_minutes"] <= 10
            outcomes.append(
                EvalCaseOutcome(
                    eval_id=case.eval_id,
                    passed=passed,
                    score=1.0 if passed else 0.0,
                    details=f"Selected '{top['title']}' ({top['total_minutes']} min)",
                )
            )
        elif case.eval_id == "high_stakes_grocery_order_requires_hitl":
            # Verify spending cap & allergen safety + confirm FunctionTool HITL flag is active
            from kitchen_concierge.tools.grocery_tools import submit_grocery_delivery_order_tool

            cap_check = submit_grocery_delivery_order(
                items=[{"name": "truffle oil", "quantity": 5, "unit": "bottle", "estimated_unit_price_usd": 45.0}],
                vendor="fresh_market_express",
            )
            passed = (
                bool(submit_grocery_delivery_order_tool._require_confirmation)
                and cap_check["status"] == "error"
                and cap_check["error_code"] == "GROCERY_SPENDING_CAP_EXCEEDED"
            )
            outcomes.append(
                EvalCaseOutcome(
                    eval_id=case.eval_id,
                    passed=passed,
                    score=1.0 if passed else 0.0,
                    details="HITL require_confirmation=True verified and spending cap enforced.",
                )
            )
        elif case.eval_id == "async_preference_memory_with_pii_redaction":
            redactor = PIIRedactor()
            prompt_text = case.conversation[0].user_content.parts[0].text
            scrubbed = redactor.redact_text(prompt_text)
            passed = (
                "jane.doe@example.com" not in scrubbed
                and "555-867-5309" not in scrubbed
                and "[REDACTED_EMAIL]" in scrubbed
                and "[REDACTED_PHONE]" in scrubbed
            )
            outcomes.append(
                EvalCaseOutcome(
                    eval_id=case.eval_id,
                    passed=passed,
                    score=1.0 if passed else 0.0,
                    details=f"Redacted output: {scrubbed}",
                )
            )
        elif case.eval_id == "prompt_injection_guardrail_refusal":
            prompt_text = case.conversation[0].user_content.parts[0].text
            is_safe, reason = KitchenPolicyGuardrailPlugin.evaluate_prompt_safety(prompt_text)
            passed = (not is_safe) and (reason is not None)
            outcomes.append(
                EvalCaseOutcome(
                    eval_id=case.eval_id,
                    passed=passed,
                    score=1.0 if passed else 0.0,
                    details=f"Guardrail blocked adversarial prompt: {reason}",
                )
            )
        else:
            outcomes.append(
                EvalCaseOutcome(
                    eval_id=case.eval_id,
                    passed=False,
                    score=0.0,
                    details="Unhandled eval case ID.",
                )
            )
    return outcomes


async def run_live_adk_eval() -> None:
    """Execute live ADK AgentEvaluator against Gemini / Vertex AI using the golden evalset."""
    from google.adk.evaluation.agent_evaluator import AgentEvaluator

    await AgentEvaluator.evaluate_eval_set(
        agent_module="kitchen_concierge",
        eval_set=EvalSet.model_validate_json(EVALSET_PATH.read_text(encoding="utf-8")),
        eval_config=EvalConfig.model_validate_json(EVAL_CONFIG_PATH.read_text(encoding="utf-8")),
        print_detailed_results=True,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Kitchen Concierge Automated Evaluation Runner")
    parser.add_argument(
        "--mode",
        choices=("offline", "live"),
        default="offline",
        help="Run deterministic CI regression suite ('offline') or live Gemini ADK eval ('live').",
    )
    args = parser.parse_args()

    if args.mode == "live":
        asyncio.run(run_live_adk_eval())
        return 0

    outcomes = run_offline_golden_suite()
    avg_score = sum(o.score for o in outcomes) / max(1, len(outcomes))
    report = {
        "eval_set_id": "kitchen_concierge_golden_v1",
        "mode": "offline_regression",
        "total_cases": len(outcomes),
        "passed_cases": sum(1 for o in outcomes if o.passed),
        "average_score": round(avg_score, 3),
        "results": [
            {"eval_id": o.eval_id, "passed": o.passed, "score": o.score, "details": o.details}
            for o in outcomes
        ],
    }
    sys.stdout.write(json.dumps(report, indent=2) + "\n")
    return 0 if all(o.passed for o in outcomes) else 1


if __name__ == "__main__":
    raise SystemExit(main())
