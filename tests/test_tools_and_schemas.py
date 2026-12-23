"""Unit tests for Tool & Interface Design: docstrings, schemas, naming, and guided errors."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from google.adk.tools import FunctionTool
from pydantic import ValidationError

from kitchen_concierge.agent import root_agent
from kitchen_concierge.schemas.models import GroceryOrderInput, LookupPantryInput
from kitchen_concierge.tools.pantry_tools import (
    add_or_restock_pantry_item,
    deduct_pantry_ingredients_after_cooking,
    lookup_pantry_inventory,
)
from kitchen_concierge.tools.recipe_tools import (
    approve_recipe_and_exit_critique_loop,
    calculate_recipe_nutrition_profile,
    search_recipes_by_time_and_pantry,
    validate_recipe_allergens_and_time_budget,
)


def _iter_all_agent_tools(agent) -> list[FunctionTool]:
    found: list[FunctionTool] = []
    for tool in getattr(agent, "tools", []) or []:
        ft = tool if isinstance(tool, FunctionTool) else FunctionTool(tool)
        found.append(ft)
    for sub in getattr(agent, "sub_agents", []) or []:
        found.extend(_iter_all_agent_tools(sub))
    return found


def test_all_registered_tools_have_comprehensive_docstrings_and_specific_names() -> None:
    tools = _iter_all_agent_tools(root_agent)
    assert len(tools) >= 10

    vague_names = {"update", "get_data", "run", "do_action", "process"}
    for ft in tools:
        assert ft.name not in vague_names
        assert "_" in ft.name, f"Tool '{ft.name}' should use descriptive snake_case verb-noun naming."
        doc = (ft.func.__doc__ or "").strip()
        assert len(doc) >= 120, f"Tool '{ft.name}' docstring is too short ({len(doc)} chars)."
        assert "Args:" in doc and "Returns:" in doc, f"Tool '{ft.name}' must document Args and Returns."


def test_strict_pydantic_schemas_forbid_extra_fields() -> None:
    with pytest.raises(ValidationError):
        LookupPantryInput(household_id="default_household", hallucinated_param=True)  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        GroceryOrderInput(
            vendor="invalid_vendor",  # type: ignore[arg-type]
            items=[{"name": "basil", "quantity": 1, "unit": "bunch", "estimated_unit_price_usd": 3.0}],
        )


def test_lookup_pantry_inventory_surfaces_expiring_items_and_guided_error() -> None:
    res = lookup_pantry_inventory()
    assert res["status"] == "success"
    assert res["total_items"] > 10
    assert "chicken breast" in res["expiring_soon_items"]
    assert "expired milk" not in [i["name"] for i in res["items"]]

    # Invalid category returns actionable guided error rather than crashing
    err = lookup_pantry_inventory(category_filter="garage")
    assert err["status"] == "error"
    assert err["error_code"] == "UNKNOWN_PANTRY_CATEGORY"
    assert "recovery_instructions" in err and "produce" in err["recovery_instructions"]
    assert "lookup_pantry_inventory" in err["suggested_next_tools"]


def test_search_recipes_honors_time_allergens_and_returns_guided_recovery_on_empty() -> None:
    pantry = lookup_pantry_inventory()
    available = [i["name"] for i in pantry["items"]]
    allergies = pantry["household_profile"]["allergies"]

    found = search_recipes_by_time_and_pantry(
        available_ingredients=available,
        max_total_minutes=20,
        excluded_allergens=allergies,
        prioritize_ingredients=pantry["expiring_soon_items"],
    )
    assert found["status"] == "success"
    assert found["total_candidates"] >= 1
    for candidate in found["candidates"]:
        assert candidate["total_minutes"] <= 20
        assert not set(candidate["allergens"]).intersection(allergies)

    # Impossible constraint returns guided error with recovery instructions
    empty = search_recipes_by_time_and_pantry(
        available_ingredients=["ice cubes"],
        max_total_minutes=5,
        max_missing_ingredients=0,
    )
    assert empty["status"] == "error"
    assert empty["error_code"] == "NO_RECIPES_MATCH_CONSTRAINTS"
    assert len(empty["recovery_instructions"]) > 20
    assert "search_recipes_by_time_and_pantry" in empty["suggested_next_tools"]


def test_validate_recipe_catches_allergens_and_time_overruns() -> None:
    rejected = validate_recipe_allergens_and_time_budget(
        recipe_title="Slow Peanut Shrimp Stir-Fry",
        ingredients=["shrimp", "peanut butter", "jasmine rice"],
        prep_minutes=15,
        cook_minutes=25,
        time_budget_minutes=20,
        household_allergies=["peanuts", "shellfish"],
    )
    assert rejected["status"] == "rejected"
    assert not rejected["within_time_budget"]
    assert len(rejected["allergen_violations"]) == 2
    assert "shrimp" in rejected["safe_substitutions"]
    assert "peanut butter" in rejected["safe_substitutions"]

    approved = validate_recipe_allergens_and_time_budget(
        recipe_title="20-Minute Lemon Garlic Chicken & Spinach Skillet",
        ingredients=["chicken breast", "baby spinach", "cherry tomatoes", "garlic", "lemon", "olive oil"],
        prep_minutes=6,
        cook_minutes=14,
        time_budget_minutes=20,
        household_allergies=["peanuts", "shellfish"],
        dietary_restrictions=["gluten_free", "dairy_free"],
    )
    assert approved["status"] == "approved"
    assert approved["within_time_budget"]
    assert not approved["allergen_violations"]


def test_nutrition_and_pantry_restock_deduct_lifecycle() -> None:
    nutrition = calculate_recipe_nutrition_profile(
        ingredients=["chicken breast", "baby spinach", "olive oil", "cherry tomatoes"],
        servings=2,
    )
    assert nutrition["status"] == "success"
    assert nutrition["calories_per_serving"] > 200
    assert nutrition["protein_grams"] > 25

    restock = add_or_restock_pantry_item(name="fresh basil", quantity=2, unit="bunches", category="produce")
    assert restock["status"] == "success"
    assert restock["action"] == "added"

    deduct = deduct_pantry_ingredients_after_cooking(
        recipe_title="Herb Pasta",
        ingredients_used=[{"name": "fresh basil", "quantity_used": 2}],
    )
    assert deduct["status"] == "success"
    assert "fresh basil" in deduct["depleted_items"]

    # Missing item deduction returns guided recovery instructions
    missing = deduct_pantry_ingredients_after_cooking(
        recipe_title="Mystery Dish",
        ingredients_used=[{"name": "saffron threads", "quantity_used": 1}],
    )
    assert missing["status"] == "error"
    assert missing["error_code"] == "PANTRY_ITEMS_NOT_FOUND"
    assert "lookup_pantry_inventory" in missing["suggested_next_tools"]


def test_approve_recipe_sets_loop_escalation_flag() -> None:
    fake_ctx = SimpleNamespace(actions=SimpleNamespace(escalate=False), state={})
    result = approve_recipe_and_exit_critique_loop("All checks passed.", tool_context=fake_ctx)  # type: ignore[arg-type]
    assert result["status"] == "approved_and_exited"
    assert fake_ctx.actions.escalate is True
    assert fake_ctx.state["recipe_critic_approved"] is True
