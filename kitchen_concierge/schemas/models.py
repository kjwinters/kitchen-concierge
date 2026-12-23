"""Strict Pydantic v2 input/output schemas and guided error contracts.

All tool arguments and structured agent outputs are validated against these
schemas with ``extra="forbid"`` so malformed or hallucinated arguments are
rejected cleanly with actionable recovery instructions back to the LLM.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AllergenType(StrEnum):
    """FDA major food allergens tracked for household safety guardrails."""

    PEANUTS = "peanuts"
    TREE_NUTS = "tree_nuts"
    SHELLFISH = "shellfish"
    FISH = "fish"
    DAIRY = "dairy"
    EGGS = "eggs"
    WHEAT_GLUTEN = "wheat_gluten"
    SOY = "soy"
    SESAME = "sesame"


class DietaryRestriction(StrEnum):
    """Supported household dietary preferences and restrictions."""

    NONE = "none"
    VEGETARIAN = "vegetarian"
    VEGAN = "vegan"
    GLUTEN_FREE = "gluten_free"
    DAIRY_FREE = "dairy_free"
    LOW_CARB = "low_carb"
    HIGH_PROTEIN = "high_protein"
    PESCATARIAN = "pescatarian"
    HALAL = "halal"
    KOSHER = "kosher"


class DifficultyLevel(StrEnum):
    """Recipe skill and effort tier."""

    EASY = "easy"
    MEDIUM = "medium"
    ADVANCED = "advanced"


class StrictSchema(BaseModel):
    """Base schema forbidding unknown fields to constrain LLM tool arguments."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# ---------------------------------------------------------------------------
# Guided Error Contract (Rubric: Guided Error Handling)
# ---------------------------------------------------------------------------


class ToolErrorResponse(StrictSchema):
    """Structured error payload instructing the LLM how to recover safely."""

    status: Literal["error"] = "error"
    error_code: str = Field(..., description="Machine-readable error identifier.")
    message: str = Field(..., description="Clear human-readable explanation of what failed.")
    recovery_instructions: str = Field(
        ...,
        description="Concrete step-by-step recovery guidance telling the LLM what to do next.",
    )
    suggested_next_tools: list[str] = Field(
        default_factory=list,
        description="Recommended tool names to call next to recover from this error.",
    )
    retryable: bool = Field(
        default=True,
        description="Whether retrying with corrected parameters is expected to succeed.",
    )


def guided_tool_error(
    *,
    error_code: str,
    message: str,
    recovery_instructions: str,
    suggested_next_tools: list[str] | None = None,
    retryable: bool = True,
) -> dict[str, object]:
    """Build a schema-validated guided error dictionary for returning to the LLM."""
    return ToolErrorResponse(
        error_code=error_code,
        message=message,
        recovery_instructions=recovery_instructions,
        suggested_next_tools=suggested_next_tools or [],
        retryable=retryable,
    ).model_dump(mode="json")


# ---------------------------------------------------------------------------
# Domain Entities
# ---------------------------------------------------------------------------


class PantryItem(StrictSchema):
    """A single ingredient tracked in the household pantry database."""

    name: str = Field(..., min_length=1, max_length=80, description="Canonical lowercase ingredient name.")
    quantity: float = Field(..., ge=0.0, description="Available quantity in the specified unit.")
    unit: str = Field(..., min_length=1, max_length=32, description="Measurement unit (e.g., g, ml, count, cups).")
    category: str = Field(
        default="pantry",
        description="Storage zone: produce, protein, dairy, grain, spice, pantry, frozen.",
    )
    expires_in_days: int | None = Field(
        default=None,
        ge=-30,
        le=3650,
        description="Estimated days until expiration (negative means already expired).",
    )
    allergens: list[AllergenType] = Field(
        default_factory=list,
        description="Known FDA major allergens associated with this ingredient.",
    )


class HouseholdProfile(StrictSchema):
    """Household dietary constraints, allergies, and default cooking preferences."""

    household_id: str = Field(default="default_household", min_length=1, max_length=64)
    allergies: list[AllergenType] = Field(
        default_factory=list,
        description="Non-negotiable allergens that must NEVER appear in recommended recipes or orders.",
    )
    dietary_restrictions: list[DietaryRestriction] = Field(
        default_factory=list,
        description="Dietary preferences to honor during meal planning.",
    )
    disliked_ingredients: list[str] = Field(
        default_factory=list,
        description="Ingredients the household prefers to avoid.",
    )
    default_servings: int = Field(default=2, ge=1, le=20)
    max_weeknight_minutes: int = Field(default=30, ge=5, le=240)
    preferred_cuisines: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Pantry Tool Schemas
# ---------------------------------------------------------------------------


class LookupPantryInput(StrictSchema):
    """Validated input for ``lookup_pantry_inventory``."""

    household_id: str = Field(default="default_household", min_length=1, max_length=64)
    category_filter: str | None = Field(
        default=None,
        description="Optional storage category filter (produce, protein, dairy, grain, spice, pantry, frozen).",
    )
    expiring_within_days: int | None = Field(
        default=None,
        ge=0,
        le=365,
        description="If provided, return only non-expired items expiring within this many days.",
    )
    include_expired: bool = Field(
        default=False,
        description="Whether to include already-expired items (expires_in_days < 0).",
    )


class LookupPantryOutput(StrictSchema):
    """Validated output for ``lookup_pantry_inventory``."""

    status: Literal["success"] = "success"
    household_id: str
    total_items: int
    expiring_soon_items: list[str] = Field(
        default_factory=list,
        description="Items expiring within 3 days that should be prioritized to reduce food waste.",
    )
    items: list[PantryItem]
    household_profile: HouseholdProfile


class RestockPantryInput(StrictSchema):
    """Validated input for ``add_or_restock_pantry_item``."""

    household_id: str = Field(default="default_household", min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=80)
    quantity: float = Field(..., gt=0.0, le=100_000.0)
    unit: str = Field(..., min_length=1, max_length=32)
    category: str = Field(default="pantry", min_length=1, max_length=32)
    expires_in_days: int | None = Field(default=14, ge=0, le=3650)
    allergens: list[AllergenType] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, v: str) -> str:
        return v.strip().lower()


class RestockPantryOutput(StrictSchema):
    """Validated output for ``add_or_restock_pantry_item``."""

    status: Literal["success"] = "success"
    action: Literal["added", "restocked"]
    item: PantryItem


class IngredientUsage(StrictSchema):
    """Amount of a pantry ingredient consumed by cooking a recipe."""

    name: str = Field(..., min_length=1, max_length=80)
    quantity_used: float = Field(..., gt=0.0, le=100_000.0)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, v: str) -> str:
        return v.strip().lower()


class DeductPantryInput(StrictSchema):
    """Validated input for ``deduct_pantry_ingredients_after_cooking``."""

    household_id: str = Field(default="default_household", min_length=1, max_length=64)
    recipe_title: str = Field(..., min_length=1, max_length=120)
    ingredients_used: list[IngredientUsage] = Field(..., min_length=1, max_length=30)


class DeductPantryOutput(StrictSchema):
    """Validated output for ``deduct_pantry_ingredients_after_cooking``."""

    status: Literal["success", "confirmation_required", "cancelled"] = "success"
    recipe_title: str
    updated_items: list[dict[str, object]] = Field(default_factory=list)
    depleted_items: list[str] = Field(default_factory=list)
    message: str


# ---------------------------------------------------------------------------
# Recipe Search, Validation & Nutrition Schemas
# ---------------------------------------------------------------------------


class RecipeSearchInput(StrictSchema):
    """Validated input for ``search_recipes_by_time_and_pantry``."""

    available_ingredients: list[str] = Field(
        ...,
        min_length=1,
        max_length=50,
        description="List of ingredient names currently on hand.",
    )
    max_total_minutes: int = Field(
        ...,
        ge=5,
        le=240,
        description="Strict upper bound on combined prep + cook time in minutes.",
    )
    dietary_restrictions: list[DietaryRestriction] = Field(default_factory=list)
    excluded_allergens: list[AllergenType] = Field(default_factory=list)
    max_missing_ingredients: int = Field(
        default=2,
        ge=0,
        le=10,
        description="Maximum number of missing non-staple ingredients tolerated.",
    )
    prioritize_ingredients: list[str] = Field(
        default_factory=list,
        description="Expiring-soon ingredients to boost in ranking.",
    )
    cuisine_preference: str | None = Field(default=None, max_length=40)


class RecipeCandidate(StrictSchema):
    """Structured recipe candidate matched against pantry inventory and time budget."""

    recipe_id: str
    title: str
    cuisine: str
    prep_minutes: int = Field(..., ge=0)
    cook_minutes: int = Field(..., ge=0)
    total_minutes: int = Field(..., ge=1)
    servings: int = Field(..., ge=1)
    difficulty: DifficultyLevel
    required_ingredients: list[str]
    matched_ingredients: list[str]
    missing_ingredients: list[str]
    pantry_coverage_ratio: float = Field(..., ge=0.0, le=1.0)
    uses_expiring_items: list[str] = Field(default_factory=list)
    allergens: list[AllergenType] = Field(default_factory=list)
    dietary_tags: list[DietaryRestriction] = Field(default_factory=list)
    steps: list[str]
    substitution_tips: dict[str, str] = Field(default_factory=dict)


class RecipeSearchOutput(StrictSchema):
    """Validated output for ``search_recipes_by_time_and_pantry``."""

    status: Literal["success"] = "success"
    max_total_minutes: int
    total_candidates: int
    candidates: list[RecipeCandidate]


class AllergenCheckInput(StrictSchema):
    """Validated input for ``validate_recipe_allergens_and_time_budget``."""

    recipe_title: str = Field(..., min_length=1, max_length=120)
    ingredients: list[str] = Field(..., min_length=1, max_length=50)
    prep_minutes: int = Field(..., ge=0, le=240)
    cook_minutes: int = Field(..., ge=0, le=240)
    time_budget_minutes: int = Field(..., ge=5, le=240)
    household_allergies: list[AllergenType] = Field(default_factory=list)
    dietary_restrictions: list[DietaryRestriction] = Field(default_factory=list)


class AllergenCheckOutput(StrictSchema):
    """Validated output for ``validate_recipe_allergens_and_time_budget``."""

    status: Literal["approved", "rejected"]
    recipe_title: str
    total_minutes: int
    time_budget_minutes: int
    within_time_budget: bool
    allergen_violations: list[str] = Field(default_factory=list)
    dietary_violations: list[str] = Field(default_factory=list)
    safe_substitutions: dict[str, str] = Field(default_factory=dict)
    verdict_summary: str


class NutritionProfileInput(StrictSchema):
    """Validated input for ``calculate_recipe_nutrition_profile``."""

    ingredients: list[str] = Field(..., min_length=1, max_length=50)
    servings: int = Field(default=2, ge=1, le=20)


class NutritionProfileOutput(StrictSchema):
    """Estimated per-serving macronutrient breakdown."""

    status: Literal["success"] = "success"
    servings: int
    calories_per_serving: int
    protein_grams: float
    carbs_grams: float
    fat_grams: float
    fiber_grams: float
    matched_ingredient_count: int
    unmatched_ingredients: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Grocery Delivery (High-Stakes HITL) Schemas
# ---------------------------------------------------------------------------


class GroceryOrderItem(StrictSchema):
    """Single line item for a grocery delivery order."""

    name: str = Field(..., min_length=1, max_length=80)
    quantity: float = Field(..., gt=0.0, le=50.0)
    unit: str = Field(..., min_length=1, max_length=32)
    estimated_unit_price_usd: float = Field(..., gt=0.0, le=200.0)


class GroceryOrderInput(StrictSchema):
    """Validated input for ``submit_grocery_delivery_order`` (HITL-protected)."""

    household_id: str = Field(default="default_household", min_length=1, max_length=64)
    vendor: Literal["fresh_market_express", "local_grocer_direct", "pantry_club"] = Field(
        default="fresh_market_express",
        description="Approved grocery fulfillment vendor.",
    )
    items: list[GroceryOrderItem] = Field(..., min_length=1, max_length=30)
    delivery_window: str = Field(
        default="Today 5:00 PM - 7:00 PM",
        min_length=3,
        max_length=80,
    )
    delivery_notes: str = Field(default="", max_length=240)


class GroceryOrderOutput(StrictSchema):
    """Validated output for ``submit_grocery_delivery_order``."""

    status: Literal["submitted", "confirmation_required", "cancelled"]
    order_id: str | None = None
    vendor: str
    item_count: int
    estimated_total_usd: float
    delivery_window: str
    message: str


# ---------------------------------------------------------------------------
# Culinary Memory Tool Schemas
# ---------------------------------------------------------------------------


class MemorySearchInput(StrictSchema):
    """Validated input for ``retrieve_household_culinary_memory``."""

    user_id: str = Field(default="default_user", min_length=1, max_length=64)
    query: str = Field(..., min_length=2, max_length=300)
    top_k: int = Field(default=5, ge=1, le=20)


class MemorySearchOutput(StrictSchema):
    """Validated output for ``retrieve_household_culinary_memory``."""

    status: Literal["success"] = "success"
    query: str
    result_count: int
    memories: list[dict[str, object]]


class MemoryConsolidationInput(StrictSchema):
    """Validated input for ``schedule_async_preference_consolidation``."""

    user_id: str = Field(default="default_user", min_length=1, max_length=64)
    category: Literal["allergy", "dietary_preference", "liked_recipe", "disliked_ingredient", "cooking_note"] = Field(
        default="cooking_note",
    )
    fact_summary: str = Field(..., min_length=3, max_length=500)


class MemoryConsolidationOutput(StrictSchema):
    """Validated output for ``schedule_async_preference_consolidation``."""

    status: Literal["queued"] = "queued"
    job_id: str
    category: str
    redacted_preview: str
    message: str


# ---------------------------------------------------------------------------
# Structured Sub-Agent Output Schemas (for LlmAgent.output_schema / state)
# ---------------------------------------------------------------------------


class PantryAnalysisOutput(StrictSchema):
    """Structured handoff emitted by the Pantry & Constraint Analyst sub-agent."""

    time_budget_minutes: int = Field(..., ge=5, le=240)
    available_ingredients: list[str]
    expiring_soon_ingredients: list[str] = Field(default_factory=list)
    household_allergies: list[AllergenType] = Field(default_factory=list)
    dietary_restrictions: list[DietaryRestriction] = Field(default_factory=list)
    user_cravings_or_notes: str = ""


class CriticEvaluationOutput(StrictSchema):
    """Structured self-evaluation verdict emitted by the Safety & Feasibility Critic."""

    approved: bool
    within_time_budget: bool
    allergen_safe: bool
    pantry_alignment_score: float = Field(..., ge=0.0, le=1.0)
    issues: list[str] = Field(default_factory=list)
    revision_instructions: str = ""
