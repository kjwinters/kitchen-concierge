"""Recipe search, allergen/time-budget self-evaluation, nutrition, and loop-exit tools."""

from __future__ import annotations

from typing import Any

from google.adk.tools import ToolContext
from pydantic import ValidationError

from kitchen_concierge.schemas.models import (
    AllergenCheckInput,
    AllergenCheckOutput,
    AllergenType,
    DietaryRestriction,
    NutritionProfileInput,
    NutritionProfileOutput,
    RecipeCandidate,
    RecipeSearchInput,
    RecipeSearchOutput,
    guided_tool_error,
)
from kitchen_concierge.tools.recipe_catalog import (
    ALLERGEN_SAFE_SUBSTITUTIONS,
    INGREDIENT_ALLERGEN_MAP,
    INGREDIENT_NUTRITION_TABLE,
    RECIPE_CATALOG,
)


def _normalize_set(values: list[str]) -> set[str]:
    return {v.strip().lower() for v in values if v and v.strip()}


def _detect_ingredient_allergens(ingredient: str) -> set[AllergenType]:
    lowered = ingredient.strip().lower()
    detected: set[AllergenType] = set()
    for keyword, allergens in INGREDIENT_ALLERGEN_MAP.items():
        if keyword in lowered:
            detected.update(allergens)
    return detected


def search_recipes_by_time_and_pantry(
    available_ingredients: list[str],
    max_total_minutes: int,
    dietary_restrictions: list[str] | None = None,
    excluded_allergens: list[str] | None = None,
    max_missing_ingredients: int = 2,
    prioritize_ingredients: list[str] | None = None,
    cuisine_preference: str | None = None,
) -> dict[str, Any]:
    """Search and rank recipes strictly satisfying time budget, pantry stock, and allergen safety.

    Recipes are hard-filtered so that (1) ``prep_minutes + cook_minutes <= max_total_minutes``,
    (2) NO recipe containing any allergen in ``excluded_allergens`` is ever returned, and
    (3) at most ``max_missing_ingredients`` items are missing from ``available_ingredients``.
    Candidates are ranked by pantry coverage ratio and use of expiring-soon items.

    Args:
        available_ingredients: Non-empty list of ingredients currently on hand (from
            ``lookup_pantry_inventory`` or stated directly by the user).
        max_total_minutes: Strict upper bound on combined prep + cook time in minutes
            (integer between 5 and 240).
        dietary_restrictions: Optional list of dietary tags (e.g., ``["vegetarian"]``,
            ``["high_protein", "gluten_free"]``).
        excluded_allergens: Optional list of FDA major allergens to strictly exclude
            (e.g., ``["peanuts", "shellfish"]``).
        max_missing_ingredients: Maximum missing ingredients allowed per recipe (0–10,
            defaults to 2).
        prioritize_ingredients: Optional list of expiring-soon pantry items to boost
            in candidate ranking to minimize food waste.
        cuisine_preference: Optional cuisine name (e.g., ``"mediterranean"``,
            ``"italian"``, ``"mexican"``, ``"asian"``).

    Returns:
        A JSON dictionary matching :class:`RecipeSearchOutput` containing ranked
        :class:`RecipeCandidate` records, or a :class:`ToolErrorResponse` with
        concrete recovery instructions if no recipes fit the constraints.
    """
    try:
        parsed_diets = [
            DietaryRestriction(d.strip().lower())
            for d in (dietary_restrictions or [])
            if d.strip().lower() != "none"
        ]
        parsed_allergens = [AllergenType(a.strip().lower()) for a in (excluded_allergens or [])]
        validated = RecipeSearchInput(
            available_ingredients=available_ingredients,
            max_total_minutes=max_total_minutes,
            dietary_restrictions=parsed_diets,
            excluded_allergens=parsed_allergens,
            max_missing_ingredients=max_missing_ingredients,
            prioritize_ingredients=prioritize_ingredients or [],
            cuisine_preference=cuisine_preference,
        )
    except (ValueError, ValidationError) as exc:
        return guided_tool_error(
            error_code="INVALID_RECIPE_SEARCH_INPUT",
            message=f"Invalid recipe search parameters: {exc}",
            recovery_instructions=(
                "Ensure available_ingredients is non-empty, max_total_minutes is between 5 and 240, "
                "and allergen/diet enums match valid values (e.g., peanuts, shellfish, vegetarian, gluten_free)."
            ),
            suggested_next_tools=["lookup_pantry_inventory", "search_recipes_by_time_and_pantry"],
        )

    on_hand = _normalize_set(validated.available_ingredients)
    priority_set = _normalize_set(validated.prioritize_ingredients)
    excluded_set = set(validated.excluded_allergens)
    required_diets = set(validated.dietary_restrictions)

    scored_candidates: list[tuple[float, RecipeCandidate]] = []
    for recipe in RECIPE_CATALOG:
        total_minutes = recipe.prep_minutes + recipe.cook_minutes
        if total_minutes > validated.max_total_minutes:
            continue
        if excluded_set.intersection(recipe.allergens):
            continue
        if required_diets and not required_diets.issubset(set(recipe.dietary_tags)):
            continue
        if (
            validated.cuisine_preference
            and recipe.cuisine.lower() != validated.cuisine_preference.lower()
        ):
            continue

        matched = [ing for ing in recipe.required_ingredients if ing in on_hand]
        missing = [ing for ing in recipe.required_ingredients if ing not in on_hand]
        if len(missing) > validated.max_missing_ingredients:
            continue

        coverage = round(len(matched) / len(recipe.required_ingredients), 3)
        expiring_used = [ing for ing in matched if ing in priority_set]
        # Rank higher for pantry coverage, expiring-item rescue, and faster cook time.
        rank_score = coverage * 100.0 + len(expiring_used) * 15.0 - total_minutes * 0.25

        candidate = RecipeCandidate(
            recipe_id=recipe.recipe_id,
            title=recipe.title,
            cuisine=recipe.cuisine,
            prep_minutes=recipe.prep_minutes,
            cook_minutes=recipe.cook_minutes,
            total_minutes=total_minutes,
            servings=recipe.servings,
            difficulty=recipe.difficulty,
            required_ingredients=list(recipe.required_ingredients),
            matched_ingredients=matched,
            missing_ingredients=missing,
            pantry_coverage_ratio=coverage,
            uses_expiring_items=expiring_used,
            allergens=list(recipe.allergens),
            dietary_tags=list(recipe.dietary_tags),
            steps=list(recipe.steps),
            substitution_tips=dict(recipe.substitution_tips),
        )
        scored_candidates.append((rank_score, candidate))

    if not scored_candidates:
        recovery_steps = [
            f"No catalog recipes matched within {validated.max_total_minutes} minutes "
            f"and max_missing_ingredients={validated.max_missing_ingredients}."
        ]
        if validated.max_total_minutes < 15:
            recovery_steps.append(
                "Ask the user if they can extend their time budget to 15-20 minutes, "
                "or retry with max_missing_ingredients=3 to discover 8-12 minute no-cook options."
            )
        if validated.cuisine_preference:
            recovery_steps.append(
                f"Drop cuisine_preference='{validated.cuisine_preference}' to broaden matching recipes."
            )
        if validated.dietary_restrictions:
            recovery_steps.append(
                "Relax non-safety dietary preferences and apply allergen-safe ingredient substitutions instead."
            )
        return guided_tool_error(
            error_code="NO_RECIPES_MATCH_CONSTRAINTS",
            message=(
                f"0 recipes found for {len(on_hand)} ingredients under "
                f"{validated.max_total_minutes} minutes."
            ),
            recovery_instructions=" ".join(recovery_steps),
            suggested_next_tools=["search_recipes_by_time_and_pantry", "lookup_pantry_inventory"],
        )

    scored_candidates.sort(key=lambda pair: pair[0], reverse=True)
    ranked = [candidate for _, candidate in scored_candidates[:5]]

    return RecipeSearchOutput(
        max_total_minutes=validated.max_total_minutes,
        total_candidates=len(ranked),
        candidates=ranked,
    ).model_dump(mode="json")


def validate_recipe_allergens_and_time_budget(
    recipe_title: str,
    ingredients: list[str],
    prep_minutes: int,
    cook_minutes: int,
    time_budget_minutes: int,
    household_allergies: list[str] | None = None,
    dietary_restrictions: list[str] | None = None,
) -> dict[str, Any]:
    """Deterministic self-evaluation guardrail checking allergen safety and time feasibility.

    Called by the Safety & Feasibility Critic sub-agent to verify any draft
    recipe before presenting it to the user. Rejects recipes that exceed
    ``time_budget_minutes`` or contain any ingredient linked to a household
    member's registered allergies, and proposes safe substitutions when rejected.

    Args:
        recipe_title: Proposed recipe title being audited.
        ingredients: Full list of ingredient names used in the draft recipe.
        prep_minutes: Estimated active prep time in minutes (0–240).
        cook_minutes: Estimated cook time in minutes (0–240).
        time_budget_minutes: User's maximum allowed total time in minutes (5–240).
        household_allergies: Registered household FDA allergens to check against.
        dietary_restrictions: Dietary restrictions (e.g., ``vegetarian``, ``vegan``,
            ``dairy_free``, ``gluten_free``) to audit.

    Returns:
        A JSON dictionary matching :class:`AllergenCheckOutput` with
        ``status="approved"`` or ``"rejected"``, violation details, and safe
        substitutions.
    """
    try:
        parsed_allergies = [AllergenType(a.strip().lower()) for a in (household_allergies or [])]
        parsed_diets = [
            DietaryRestriction(d.strip().lower())
            for d in (dietary_restrictions or [])
            if d.strip().lower() != "none"
        ]
        validated = AllergenCheckInput(
            recipe_title=recipe_title,
            ingredients=ingredients,
            prep_minutes=prep_minutes,
            cook_minutes=cook_minutes,
            time_budget_minutes=time_budget_minutes,
            household_allergies=parsed_allergies,
            dietary_restrictions=parsed_diets,
        )
    except (ValueError, ValidationError) as exc:
        return guided_tool_error(
            error_code="INVALID_SAFETY_VALIDATION_INPUT",
            message=f"Could not validate safety check inputs: {exc}",
            recovery_instructions=(
                "Provide non-empty recipe_title and ingredients, non-negative prep/cook minutes, "
                "and valid AllergenType/DietaryRestriction enum values."
            ),
            suggested_next_tools=["validate_recipe_allergens_and_time_budget"],
        )

    total_minutes = validated.prep_minutes + validated.cook_minutes
    within_time_budget = total_minutes <= validated.time_budget_minutes
    allergy_set = set(validated.household_allergies)

    allergen_violations: list[str] = []
    safe_substitutions: dict[str, str] = {}
    for ing in validated.ingredients:
        detected = _detect_ingredient_allergens(ing)
        hits = detected.intersection(allergy_set)
        for allergen in sorted(hits, key=lambda x: x.value):
            allergen_violations.append(
                f"Ingredient '{ing}' contains blocked allergen '{allergen.value}'."
            )
            safe_substitutions[ing] = ALLERGEN_SAFE_SUBSTITUTIONS[allergen]

    dietary_violations: list[str] = []
    lower_ingredients = [i.lower() for i in validated.ingredients]
    meat_keywords = ("chicken", "beef", "pork", "bacon", "turkey", "lamb")
    seafood_keywords = ("shrimp", "prawn", "crab", "lobster", "salmon", "tuna", "anchovies")

    if DietaryRestriction.VEGETARIAN in validated.dietary_restrictions:
        for ing in lower_ingredients:
            if any(k in ing for k in (*meat_keywords, *seafood_keywords)):
                dietary_violations.append(f"Ingredient '{ing}' violates vegetarian restriction.")
    if DietaryRestriction.VEGAN in validated.dietary_restrictions:
        for ing in lower_ingredients:
            detected = _detect_ingredient_allergens(ing)
            if (
                any(k in ing for k in (*meat_keywords, *seafood_keywords))
                or AllergenType.DAIRY in detected
                or AllergenType.EGGS in detected
            ):
                dietary_violations.append(f"Ingredient '{ing}' violates vegan restriction.")
    if DietaryRestriction.GLUTEN_FREE in validated.dietary_restrictions:
        for ing in lower_ingredients:
            if AllergenType.WHEAT_GLUTEN in _detect_ingredient_allergens(ing):
                dietary_violations.append(f"Ingredient '{ing}' contains gluten.")
                safe_substitutions.setdefault(ing, ALLERGEN_SAFE_SUBSTITUTIONS[AllergenType.WHEAT_GLUTEN])
    if DietaryRestriction.DAIRY_FREE in validated.dietary_restrictions:
        for ing in lower_ingredients:
            if AllergenType.DAIRY in _detect_ingredient_allergens(ing):
                dietary_violations.append(f"Ingredient '{ing}' contains dairy.")
                safe_substitutions.setdefault(ing, ALLERGEN_SAFE_SUBSTITUTIONS[AllergenType.DAIRY])

    approved = within_time_budget and not allergen_violations and not dietary_violations
    if approved:
        summary = (
            f"APPROVED: '{validated.recipe_title}' fits the {validated.time_budget_minutes}-minute "
            f"budget ({total_minutes} min total) and passed all allergen and dietary checks."
        )
    else:
        reasons: list[str] = []
        if not within_time_budget:
            reasons.append(
                f"Exceeds time budget ({total_minutes} min > {validated.time_budget_minutes} min)."
            )
        reasons.extend(allergen_violations)
        reasons.extend(dietary_violations)
        summary = "REJECTED: " + " ".join(reasons)

    return AllergenCheckOutput(
        status="approved" if approved else "rejected",
        recipe_title=validated.recipe_title,
        total_minutes=total_minutes,
        time_budget_minutes=validated.time_budget_minutes,
        within_time_budget=within_time_budget,
        allergen_violations=allergen_violations,
        dietary_violations=dietary_violations,
        safe_substitutions=safe_substitutions,
        verdict_summary=summary,
    ).model_dump(mode="json")


def calculate_recipe_nutrition_profile(
    ingredients: list[str],
    servings: int = 2,
) -> dict[str, Any]:
    """Calculate estimated per-serving calories and macronutrients for a recipe.

    Args:
        ingredients: Non-empty list of recipe ingredient names.
        servings: Number of portions the recipe yields (1–20, defaults to 2).

    Returns:
        A JSON dictionary matching :class:`NutritionProfileOutput` with estimated
        per-serving calories, protein, carbohydrates, fat, and fiber.
    """
    try:
        validated = NutritionProfileInput(ingredients=ingredients, servings=servings)
    except ValidationError as exc:
        return guided_tool_error(
            error_code="INVALID_NUTRITION_INPUT",
            message=f"Invalid nutrition calculation arguments: {exc.errors()[0]['msg']}",
            recovery_instructions="Provide a non-empty list of ingredient names and servings between 1 and 20.",
            suggested_next_tools=["calculate_recipe_nutrition_profile"],
        )

    total_cal = 0.0
    total_pro = 0.0
    total_carb = 0.0
    total_fat = 0.0
    total_fiber = 0.0
    matched = 0
    unmatched: list[str] = []

    for ing in validated.ingredients:
        key = ing.strip().lower()
        row = INGREDIENT_NUTRITION_TABLE.get(key)
        if row is None:
            # Try substring match against known staples
            for ref_name, ref_vals in INGREDIENT_NUTRITION_TABLE.items():
                if ref_name in key or key in ref_name:
                    row = ref_vals
                    break
        if row is not None:
            matched += 1
            total_cal += row[0]
            total_pro += row[1]
            total_carb += row[2]
            total_fat += row[3]
            total_fiber += row[4]
        else:
            unmatched.append(ing)

    divisor = float(validated.servings)
    return NutritionProfileOutput(
        servings=validated.servings,
        calories_per_serving=round(total_cal / divisor),
        protein_grams=round(total_pro / divisor, 1),
        carbs_grams=round(total_carb / divisor, 1),
        fat_grams=round(total_fat / divisor, 1),
        fiber_grams=round(total_fiber / divisor, 1),
        matched_ingredient_count=matched,
        unmatched_ingredients=unmatched,
    ).model_dump(mode="json")


def approve_recipe_and_exit_critique_loop(
    approval_summary: str,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Signal that the draft recipe passed all safety and time-budget checks and exit the critique loop.

    Call this tool ONLY after ``validate_recipe_allergens_and_time_budget`` returns
    ``status="approved"``. Setting ``tool_context.actions.escalate = True`` terminates
    the ADK ``LoopAgent`` cleanly so the approved meal plan is delivered to the user.

    Args:
        approval_summary: Concise summary of why the recipe passed allergen, dietary,
            pantry, and time-budget verification.
        tool_context: ADK runtime ``ToolContext`` injected automatically.

    Returns:
        Confirmation dictionary recording loop exit approval.
    """
    if tool_context is not None:
        tool_context.actions.escalate = True
        tool_context.state["recipe_critic_approved"] = True
        tool_context.state["recipe_critic_summary"] = approval_summary
    return {
        "status": "approved_and_exited",
        "approval_summary": approval_summary,
    }
