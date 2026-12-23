"""High-stakes grocery fulfillment and pantry cleanup tools protected by HITL confirmation."""

from __future__ import annotations

from typing import Any

from google.adk.tools import FunctionTool, ToolContext
from pydantic import ValidationError

from kitchen_concierge.config.secrets import get_secret_provider
from kitchen_concierge.config.settings import get_settings
from kitchen_concierge.memory.pantry_store import get_pantry_repository
from kitchen_concierge.observability.pii_redactor import get_pii_redactor
from kitchen_concierge.schemas.models import (
    GroceryOrderInput,
    GroceryOrderOutput,
    guided_tool_error,
)
from kitchen_concierge.tools.recipe_catalog import INGREDIENT_ALLERGEN_MAP


def submit_grocery_delivery_order(
    items: list[dict[str, Any]],
    vendor: str = "fresh_market_express",
    delivery_window: str = "Today 5:00 PM - 7:00 PM",
    delivery_notes: str = "",
    household_id: str = "default_household",
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Place a paid grocery delivery order for missing ingredients (HIGH-STAKES / HITL).

    Because submitting an external grocery order spends real household money, this
    tool enforces three safety layers:
    1. Strict Pydantic validation of vendor, quantities, and unit prices.
    2. Allergen and spending-cap checks against household allergies and
       ``MAX_GROCERY_ORDER_USD`` (default $150.00).
    3. Mandatory Human-in-the-Loop (HITL) approval via ADK
       ``FunctionTool(require_confirmation=True)`` and ``tool_context.request_confirmation``.

    Args:
        items: Non-empty list of line items, each with keys ``name`` (str),
            ``quantity`` (float > 0), ``unit`` (str), and
            ``estimated_unit_price_usd`` (float > 0).
        vendor: Approved delivery vendor (``fresh_market_express``,
            ``local_grocer_direct``, or ``pantry_club``).
        delivery_window: Requested delivery window string (e.g., ``"Today 5:00 PM - 7:00 PM"``).
        delivery_notes: Optional drop-off instructions (automatically PII-redacted before storage).
        household_id: Target household identifier (defaults to ``"default_household"``).
        tool_context: ADK runtime ``ToolContext`` injected automatically for HITL approval.

    Returns:
        A JSON dictionary matching :class:`GroceryOrderOutput` with ``status``
        in ``{"submitted", "confirmation_required", "cancelled"}``, or a
        :class:`ToolErrorResponse` if spending cap, vendor, or allergen policy fails.
    """
    try:
        validated = GroceryOrderInput(
            household_id=household_id,
            vendor=vendor,
            items=items,
            delivery_window=delivery_window,
            delivery_notes=delivery_notes,
        )
    except ValidationError as exc:
        return guided_tool_error(
            error_code="INVALID_GROCERY_ORDER_INPUT",
            message=f"Invalid grocery order payload: {exc.errors()[0]['msg']}",
            recovery_instructions=(
                "Supply vendor in {fresh_market_express, local_grocer_direct, pantry_club} "
                "and a non-empty items list with {name, quantity, unit, estimated_unit_price_usd}."
            ),
            suggested_next_tools=["submit_grocery_delivery_order"],
        )

    settings = get_settings()
    repo = get_pantry_repository()
    profile = repo.get_household_profile(validated.household_id)

    # Check household allergens before placing any order.
    blocked_items: list[str] = []
    for item in validated.items:
        lower_name = item.name.lower()
        for kw, allergens in INGREDIENT_ALLERGEN_MAP.items():
            if kw in lower_name and set(allergens).intersection(profile.allergies):
                blocked_items.append(item.name)
                break
    if blocked_items:
        return guided_tool_error(
            error_code="ALLERGEN_BLOCKED_IN_GROCERY_ORDER",
            message=(
                f"Order blocked because these items conflict with household allergies "
                f"({', '.join(a.value for a in profile.allergies)}): {', '.join(blocked_items)}."
            ),
            recovery_instructions=(
                "Remove the allergenic items from the cart, propose allergen-safe substitutes, "
                "and ask the user before resubmitting submit_grocery_delivery_order."
            ),
            suggested_next_tools=["validate_recipe_allergens_and_time_budget", "submit_grocery_delivery_order"],
        )

    estimated_total = round(
        sum(item.quantity * item.estimated_unit_price_usd for item in validated.items),
        2,
    )
    if estimated_total > settings.max_grocery_order_usd:
        return guided_tool_error(
            error_code="GROCERY_SPENDING_CAP_EXCEEDED",
            message=(
                f"Estimated total ${estimated_total:.2f} exceeds household spending cap "
                f"of ${settings.max_grocery_order_usd:.2f}."
            ),
            recovery_instructions=(
                f"Reduce item quantities or split the cart so the total is <= "
                f"${settings.max_grocery_order_usd:.2f}, then confirm the revised list with the user."
            ),
            suggested_next_tools=["submit_grocery_delivery_order"],
        )

    # Explicit Human-in-the-Loop confirmation gate before committing spend.
    if tool_context is not None:
        confirmation = tool_context.tool_confirmation
        if confirmation is None:
            item_summary = ", ".join(f"{i.quantity:g} {i.unit} {i.name}" for i in validated.items)
            tool_context.request_confirmation(
                hint=(
                    f"Approve grocery order via {validated.vendor} for ${estimated_total:.2f} "
                    f"({item_summary}) delivering {validated.delivery_window}?"
                ),
                payload={
                    "vendor": validated.vendor,
                    "estimated_total_usd": estimated_total,
                    "delivery_window": validated.delivery_window,
                    "items": [i.model_dump() for i in validated.items],
                },
            )
            return GroceryOrderOutput(
                status="confirmation_required",
                vendor=validated.vendor,
                item_count=len(validated.items),
                estimated_total_usd=estimated_total,
                delivery_window=validated.delivery_window,
                message=(
                    f"Awaiting explicit human approval before submitting ${estimated_total:.2f} "
                    f"order to {validated.vendor}."
                ),
            ).model_dump(mode="json")
        if not confirmation.confirmed:
            return GroceryOrderOutput(
                status="cancelled",
                vendor=validated.vendor,
                item_count=len(validated.items),
                estimated_total_usd=estimated_total,
                delivery_window=validated.delivery_window,
                message="Grocery order cancelled by user. No charge was placed.",
            ).model_dump(mode="json")

    # Fetch external vendor API credential securely (never hardcoded); mock fulfillment if unset.
    _ = get_secret_provider().get_grocery_api_key()
    redacted_notes = get_pii_redactor().redact_text(validated.delivery_notes)

    order_id = repo.record_grocery_order(
        household_id=validated.household_id,
        vendor=validated.vendor,
        items=[i.model_dump() for i in validated.items],
        estimated_total_usd=estimated_total,
        delivery_window=validated.delivery_window,
        delivery_notes=redacted_notes,
    )
    return GroceryOrderOutput(
        status="submitted",
        order_id=order_id,
        vendor=validated.vendor,
        item_count=len(validated.items),
        estimated_total_usd=estimated_total,
        delivery_window=validated.delivery_window,
        message=(
            f"Order {order_id} submitted to {validated.vendor} for ${estimated_total:.2f} "
            f"(window: {validated.delivery_window})."
        ),
    ).model_dump(mode="json")


def clear_expired_pantry_items(
    household_id: str = "default_household",
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Permanently delete all expired items from the household pantry (HITL-protected).

    Because deleting pantry items is destructive, this tool pauses for human
    confirmation via ADK's confirmation hook before removing records.

    Args:
        household_id: Household identifier whose expired items should be removed.
        tool_context: ADK runtime ``ToolContext`` injected automatically.

    Returns:
        A JSON dictionary listing removed items, awaiting confirmation status,
        or a guided error if no expired items exist.
    """
    repo = get_pantry_repository()
    expired = [
        item.name
        for item in repo.list_pantry_items(household_id, include_expired=True)
        if item.expires_in_days is not None and item.expires_in_days < 0
    ]
    if not expired:
        return guided_tool_error(
            error_code="NO_EXPIRED_ITEMS",
            message="There are currently no expired items in the pantry.",
            recovery_instructions=(
                "Inform the user that their pantry has no expired items right now, "
                "or call lookup_pantry_inventory(expiring_within_days=3) to surface items expiring soon."
            ),
            suggested_next_tools=["lookup_pantry_inventory"],
            retryable=False,
        )

    if tool_context is not None:
        confirmation = tool_context.tool_confirmation
        if confirmation is None:
            tool_context.request_confirmation(
                hint=f"Confirm permanently removing expired pantry items: {', '.join(expired)}?",
                payload={"expired_items": expired, "household_id": household_id},
            )
            return {
                "status": "confirmation_required",
                "expired_items": expired,
                "message": f"Awaiting confirmation before removing expired items: {', '.join(expired)}.",
            }
        if not confirmation.confirmed:
            return {
                "status": "cancelled",
                "expired_items": expired,
                "message": "Expired item cleanup cancelled by user.",
            }

    removed = repo.remove_expired_items(household_id=household_id)
    return {
        "status": "success",
        "removed_items": removed,
        "removed_count": len(removed),
        "message": f"Removed {len(removed)} expired item(s) from pantry: {', '.join(removed)}.",
    }


submit_grocery_delivery_order_tool = FunctionTool(
    submit_grocery_delivery_order,
    require_confirmation=True,
)

clear_expired_pantry_items_tool = FunctionTool(
    clear_expired_pantry_items,
    require_confirmation=True,
)
