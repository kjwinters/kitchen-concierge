"""Pantry inventory management tools with strict Pydantic schemas, HITL, and guided errors."""

from __future__ import annotations

from typing import Any

from google.adk.tools import FunctionTool, ToolContext
from pydantic import ValidationError

from kitchen_concierge.config.settings import get_settings
from kitchen_concierge.memory.pantry_store import get_pantry_repository
from kitchen_concierge.schemas.models import (
    AllergenType,
    DeductPantryInput,
    DeductPantryOutput,
    LookupPantryInput,
    LookupPantryOutput,
    PantryItem,
    RestockPantryInput,
    RestockPantryOutput,
    guided_tool_error,
)

_VALID_CATEGORIES = frozenset({"produce", "protein", "dairy", "grain", "spice", "pantry", "frozen"})


def lookup_pantry_inventory(
    household_id: str = "default_household",
    category_filter: str | None = None,
    expiring_within_days: int | None = None,
    include_expired: bool = False,
) -> dict[str, Any]:
    """Retrieve the household's live pantry inventory and dietary/allergy profile.

    Always call this tool BEFORE suggesting any recipe so recommendations are
    grounded in actual on-hand ingredients, prioritize items expiring within 3
    days, and strictly honor household food allergies.

    Args:
        household_id: Identifier of the household pantry to inspect (defaults to
            ``"default_household"``).
        category_filter: Optional storage zone filter. Must be one of
            ``produce``, ``protein``, ``dairy``, ``grain``, ``spice``,
            ``pantry``, or ``frozen`` when provided.
        expiring_within_days: Optional integer (0–365). When supplied, returns
            only non-expired items expiring within this many days.
        include_expired: If ``True``, also returns already-expired items
            (``expires_in_days < 0``) so they can be reviewed or cleared.

    Returns:
        A JSON dictionary matching :class:`LookupPantryOutput` containing
        ``items``, ``expiring_soon_items``, ``total_items``, and
        ``household_profile`` (allergies, dietary restrictions, dislikes). On
        invalid inputs, returns a structured :class:`ToolErrorResponse` with
        recovery instructions.
    """
    try:
        validated = LookupPantryInput(
            household_id=household_id,
            category_filter=category_filter,
            expiring_within_days=expiring_within_days,
            include_expired=include_expired,
        )
    except ValidationError as exc:
        return guided_tool_error(
            error_code="INVALID_PANTRY_LOOKUP_INPUT",
            message=f"Invalid pantry lookup arguments: {exc.errors()[0]['msg']}",
            recovery_instructions=(
                "Pass a non-empty household_id, expiring_within_days between 0 and 365 "
                "(or omit it), and category_filter in {produce, protein, dairy, grain, spice, pantry, frozen}."
            ),
            suggested_next_tools=["lookup_pantry_inventory"],
        )

    if validated.category_filter and validated.category_filter.lower() not in _VALID_CATEGORIES:
        return guided_tool_error(
            error_code="UNKNOWN_PANTRY_CATEGORY",
            message=f"Category '{validated.category_filter}' is not a valid pantry zone.",
            recovery_instructions=(
                f"Retry lookup_pantry_inventory with category_filter=None or one of: "
                f"{', '.join(sorted(_VALID_CATEGORIES))}."
            ),
            suggested_next_tools=["lookup_pantry_inventory"],
        )

    repo = get_pantry_repository()
    items = repo.list_pantry_items(
        household_id=validated.household_id,
        category_filter=validated.category_filter,
        expiring_within_days=validated.expiring_within_days,
        include_expired=validated.include_expired,
    )
    profile = repo.get_household_profile(validated.household_id)
    expiring_soon = [
        item.name
        for item in items
        if item.expires_in_days is not None and 0 <= item.expires_in_days <= 3
    ]

    return LookupPantryOutput(
        household_id=validated.household_id,
        total_items=len(items),
        expiring_soon_items=expiring_soon,
        items=items,
        household_profile=profile,
    ).model_dump(mode="json")


def add_or_restock_pantry_item(
    name: str,
    quantity: float,
    unit: str,
    category: str = "pantry",
    expires_in_days: int | None = 14,
    allergens: list[str] | None = None,
    household_id: str = "default_household",
) -> dict[str, Any]:
    """Add a newly purchased ingredient or increase quantity of an existing pantry item.

    Use this tool when the user tells you they just bought groceries or have an
    ingredient on hand that is not yet reflected in the persistent pantry store.

    Args:
        name: Ingredient name (e.g., ``"salmon fillet"``, ``"cherry tomatoes"``).
        quantity: Positive numeric quantity to add (must be > 0).
        unit: Measurement unit (e.g., ``"g"``, ``"ml"``, ``"count"``, ``"cups"``).
        category: Storage category (``produce``, ``protein``, ``dairy``,
            ``grain``, ``spice``, ``pantry``, or ``frozen``).
        expires_in_days: Estimated shelf life in days (0–3650). Defaults to 14.
        allergens: Optional list of FDA major allergen codes (e.g., ``["dairy"]``).
        household_id: Target household identifier (defaults to ``"default_household"``).

    Returns:
        A JSON dictionary matching :class:`RestockPantryOutput` with the merged
        pantry item, or a :class:`ToolErrorResponse` with recovery steps.
    """
    try:
        parsed_allergens = [AllergenType(a.strip().lower()) for a in (allergens or [])]
        validated = RestockPantryInput(
            household_id=household_id,
            name=name,
            quantity=quantity,
            unit=unit,
            category=category,
            expires_in_days=expires_in_days,
            allergens=parsed_allergens,
        )
    except (ValueError, ValidationError) as exc:
        valid_allergens = ", ".join(a.value for a in AllergenType)
        return guided_tool_error(
            error_code="INVALID_RESTOCK_INPUT",
            message=f"Could not validate pantry restock input: {exc}",
            recovery_instructions=(
                f"Ensure quantity > 0, unit is non-empty, and every allergen value is one of: "
                f"{valid_allergens}. Ask the user for clarification if quantity is unknown."
            ),
            suggested_next_tools=["add_or_restock_pantry_item"],
        )

    repo = get_pantry_repository()
    action, merged = repo.upsert_pantry_item(
        PantryItem(
            name=validated.name,
            quantity=validated.quantity,
            unit=validated.unit,
            category=validated.category.lower(),
            expires_in_days=validated.expires_in_days,
            allergens=validated.allergens,
        ),
        household_id=validated.household_id,
    )
    return RestockPantryOutput(action=action, item=merged).model_dump(mode="json")


def requires_pantry_deduction_confirmation(
    recipe_title: str,
    ingredients_used: list[dict[str, Any]],
    household_id: str = "default_household",
    tool_context: ToolContext | None = None,
) -> bool:
    """Dynamic ADK HITL policy predicate for bulk pantry deductions.

    Returns ``True`` when a single mutation modifies at least
    ``BULK_PANTRY_DEDUCTION_HITL_THRESHOLD`` items (default: 3), triggering
    ADK's native Human-in-the-Loop confirmation pause before mutating state.
    """
    _ = (recipe_title, household_id, tool_context)
    threshold = get_settings().bulk_pantry_deduction_hitl_threshold
    return len(ingredients_used) >= threshold


def deduct_pantry_ingredients_after_cooking(
    recipe_title: str,
    ingredients_used: list[dict[str, Any]],
    household_id: str = "default_household",
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Deduct consumed ingredients from the persistent pantry after cooking a meal.

    High-impact bulk deductions (3+ items) are protected by Human-in-the-Loop
    confirmation via ADK ``FunctionTool(require_confirmation=...)`` and explicit
    ``tool_context.request_confirmation`` hooks so the user confirms before
    inventory records are decremented or deleted.

    Args:
        recipe_title: Title of the cooked recipe (for audit logging and user confirmation).
        ingredients_used: Non-empty list of objects, each containing ``{"name": str,
            "quantity_used": float}`` (for example,
            ``[{"name": "chicken breast", "quantity_used": 250}]``).
        household_id: Household identifier (defaults to ``"default_household"``).
        tool_context: ADK runtime ``ToolContext`` injected automatically for HITL confirmation.

    Returns:
        A JSON dictionary matching :class:`DeductPantryOutput` detailing updated
        and depleted items, a confirmation request status if awaiting user approval,
        or a :class:`ToolErrorResponse` if any ingredient is not in the pantry.
    """
    try:
        validated = DeductPantryInput(
            household_id=household_id,
            recipe_title=recipe_title,
            ingredients_used=ingredients_used,
        )
    except ValidationError as exc:
        return guided_tool_error(
            error_code="INVALID_DEDUCTION_INPUT",
            message=f"Invalid deduction parameters: {exc.errors()[0]['msg']}",
            recovery_instructions=(
                "Provide recipe_title and ingredients_used as a list of "
                "{'name': '<ingredient>', 'quantity_used': <positive_number>}. "
                "Call lookup_pantry_inventory first to check exact names and units."
            ),
            suggested_next_tools=["lookup_pantry_inventory", "deduct_pantry_ingredients_after_cooking"],
        )

    # Explicit HITL hook when running with ToolContext and threshold is met.
    threshold = get_settings().bulk_pantry_deduction_hitl_threshold
    if tool_context is not None and len(validated.ingredients_used) >= threshold:
        confirmation = tool_context.tool_confirmation
        if confirmation is None:
            tool_context.request_confirmation(
                hint=(
                    f"Confirm deducting {len(validated.ingredients_used)} pantry ingredients "
                    f"for '{validated.recipe_title}'?"
                ),
                payload={
                    "recipe_title": validated.recipe_title,
                    "ingredients_used": [u.model_dump() for u in validated.ingredients_used],
                },
            )
            return DeductPantryOutput(
                status="confirmation_required",
                recipe_title=validated.recipe_title,
                message=(
                    f"Paused for human confirmation before deducting {len(validated.ingredients_used)} "
                    f"pantry items for '{validated.recipe_title}'."
                ),
            ).model_dump(mode="json")
        if not confirmation.confirmed:
            return DeductPantryOutput(
                status="cancelled",
                recipe_title=validated.recipe_title,
                message="Pantry deduction cancelled by user. No inventory items were changed.",
            ).model_dump(mode="json")

    repo = get_pantry_repository()
    missing_names = [
        usage.name
        for usage in validated.ingredients_used
        if repo.get_pantry_item(usage.name, household_id=validated.household_id) is None
    ]
    if missing_names:
        return guided_tool_error(
            error_code="PANTRY_ITEMS_NOT_FOUND",
            message=f"Ingredients not found in pantry: {', '.join(missing_names)}.",
            recovery_instructions=(
                "Call lookup_pantry_inventory to inspect exact canonical item names in stock, "
                "then retry deduct_pantry_ingredients_after_cooking with matching names."
            ),
            suggested_next_tools=["lookup_pantry_inventory"],
        )

    updated_items: list[dict[str, object]] = []
    depleted_items: list[str] = []
    for usage in validated.ingredients_used:
        result = repo.deduct_item(
            usage.name,
            usage.quantity_used,
            household_id=validated.household_id,
        )
        if result:
            updated_items.append(result)
            if result["depleted"]:
                depleted_items.append(str(result["name"]))

    return DeductPantryOutput(
        status="success",
        recipe_title=validated.recipe_title,
        updated_items=updated_items,
        depleted_items=depleted_items,
        message=(
            f"Deducted {len(updated_items)} ingredients for '{validated.recipe_title}'. "
            + (
                f"Depleted items to consider reordering: {', '.join(depleted_items)}."
                if depleted_items
                else "All remaining items still have stock on hand."
            )
        ),
    ).model_dump(mode="json")


deduct_pantry_ingredients_tool = FunctionTool(
    deduct_pantry_ingredients_after_cooking,
    require_confirmation=requires_pantry_deduction_confirmation,
)
