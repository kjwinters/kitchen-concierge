"""Multi-agent ADK orchestration patterns powered by the Gemini 4 model family.

Architecture:
    kitchen_concierge_coordinator (LlmAgent, Gemini 4 Hydrogen — LOW thinking)
      ├── meal_planning_pipeline (SequentialAgent)
      │     ├── pantry_and_constraint_analyst (LlmAgent, Gemini 4 Hydrogen — LOW thinking)
      │     └── recipe_design_and_critique_loop (LoopAgent, max_iterations=2)
      │           ├── executive_chef_planner (LlmAgent, Gemini 4 Neon — MEDIUM thinking)
      │           └── culinary_safety_and_feasibility_critic (LlmAgent, Gemini 4 Hydrogen — LOW thinking)
      └── fulfillment_and_pantry_executor (LlmAgent, Gemini 4 Hydrogen — LOW thinking, HITL-gated)
"""

from __future__ import annotations

from google.adk.agents import LlmAgent, LoopAgent, SequentialAgent

from kitchen_concierge.prompts.constitution import (
    COORDINATOR_INSTRUCTION,
    EXECUTIVE_CHEF_PLANNER_INSTRUCTION,
    FULFILLMENT_SPECIALIST_INSTRUCTION,
    GLOBAL_KITCHEN_CONSTITUTION,
    PANTRY_ANALYST_INSTRUCTION,
    SAFETY_CRITIC_INSTRUCTION,
)
from kitchen_concierge.routing.model_router import ModelRouter, TaskTier, get_model_router
from kitchen_concierge.tools.grocery_tools import (
    clear_expired_pantry_items_tool,
    submit_grocery_delivery_order_tool,
)
from kitchen_concierge.tools.memory_tools import (
    retrieve_household_culinary_memory,
    schedule_async_preference_consolidation,
)
from kitchen_concierge.tools.pantry_tools import (
    add_or_restock_pantry_item,
    deduct_pantry_ingredients_tool,
    lookup_pantry_inventory,
)
from kitchen_concierge.tools.recipe_tools import (
    approve_recipe_and_exit_critique_loop,
    calculate_recipe_nutrition_profile,
    search_recipes_by_time_and_pantry,
    validate_recipe_allergens_and_time_budget,
)


def build_pantry_analyst(router: ModelRouter | None = None) -> LlmAgent:
    """Build Stage 1 specialist (Gemini 4 Hydrogen) analyzing pantry stock, allergies, and time."""
    active_router = router or get_model_router()
    decision = active_router.select_model_for_task("pantry_lookup")
    return LlmAgent(
        name="pantry_and_constraint_analyst",
        model=decision.model_name,
        description=(
            "Inspects persistent pantry stock, expiring-soon items, household allergies, "
            "and long-term culinary memory to produce a grounded planning brief."
        ),
        instruction=PANTRY_ANALYST_INSTRUCTION,
        tools=[
            lookup_pantry_inventory,
            retrieve_household_culinary_memory,
        ],
        output_key="pantry_analysis",
        generate_content_config=active_router.build_generate_content_config(decision.selected_tier),
    )


def build_recipe_critique_loop(router: ModelRouter | None = None) -> LoopAgent:
    """Build Stage 2 Critique-and-Refine Loop (Gemini 4 Neon Chef + Gemini 4 Hydrogen Critic)."""
    active_router = router or get_model_router()
    planner_decision = active_router.select_model_for_task("meal_planning")
    critic_decision = active_router.select_model_for_task("safety_critic")

    executive_chef_planner = LlmAgent(
        name="executive_chef_planner",
        model=planner_decision.model_name,
        description=(
            "Gemini 4 Neon culinary planner optimizing recipes, substitutions, and parallel "
            "prep schedules to fit exact on-hand ingredients and time budgets."
        ),
        instruction=EXECUTIVE_CHEF_PLANNER_INSTRUCTION,
        tools=[search_recipes_by_time_and_pantry],
        output_key="draft_recipe",
        generate_content_config=active_router.build_generate_content_config(
            planner_decision.selected_tier
        ),
    )

    safety_critic = LlmAgent(
        name="culinary_safety_and_feasibility_critic",
        model=critic_decision.model_name,
        description=(
            "Self-evaluation critic verifying allergen zero-tolerance compliance, dietary rules, "
            "time-budget feasibility, and nutrition before exiting the critique loop."
        ),
        instruction=SAFETY_CRITIC_INSTRUCTION,
        tools=[
            validate_recipe_allergens_and_time_budget,
            calculate_recipe_nutrition_profile,
            approve_recipe_and_exit_critique_loop,
        ],
        output_key="critic_feedback",
        generate_content_config=active_router.build_generate_content_config(
            critic_decision.selected_tier
        ),
    )

    return LoopAgent(
        name="recipe_design_and_critique_loop",
        description=(
            "Iteratively designs and self-evaluates recipes against allergies, dietary rules, "
            "and strict time budgets until approved (up to 2 iterations)."
        ),
        sub_agents=[executive_chef_planner, safety_critic],
        max_iterations=2,
    )


def build_meal_planning_pipeline(router: ModelRouter | None = None) -> SequentialAgent:
    """Build the 2-stage SequentialAgent pipeline for end-to-end verified meal planning."""
    active_router = router or get_model_router()
    return SequentialAgent(
        name="meal_planning_pipeline",
        description=(
            "End-to-end meal planning workflow: analyzes pantry & allergies first, then "
            "iteratively plans and safety-validates a time-budgeted recipe."
        ),
        sub_agents=[
            build_pantry_analyst(active_router),
            build_recipe_critique_loop(active_router),
        ],
    )


def build_fulfillment_executor(router: ModelRouter | None = None) -> LlmAgent:
    """Build HITL-protected specialist executing pantry mutations and grocery delivery orders."""
    active_router = router or get_model_router()
    decision = active_router.select_model_for_task("fulfillment")
    return LlmAgent(
        name="fulfillment_and_pantry_executor",
        model=decision.model_name,
        description=(
            "Executes pantry restocks, post-cooking deductions, expired-item cleanups, "
            "and grocery delivery orders with mandatory Human-in-the-Loop confirmation gates."
        ),
        instruction=FULFILLMENT_SPECIALIST_INSTRUCTION,
        tools=[
            lookup_pantry_inventory,
            add_or_restock_pantry_item,
            deduct_pantry_ingredients_tool,
            clear_expired_pantry_items_tool,
            submit_grocery_delivery_order_tool,
        ],
        generate_content_config=active_router.build_generate_content_config(decision.selected_tier),
    )


def build_kitchen_concierge_coordinator(router: ModelRouter | None = None) -> LlmAgent:
    """Build the root Coordinator LlmAgent orchestrating meal planning, memory, and fulfillment."""
    active_router = router or get_model_router()
    coordinator_model = active_router.get_model(TaskTier.FAST)

    return LlmAgent(
        name="kitchen_concierge_coordinator",
        model=coordinator_model,
        description=(
            "Primary Kitchen Concierge coordinator routing between multi-stage meal planning, "
            "HITL-protected pantry/grocery fulfillment, and persistent culinary memory."
        ),
        global_instruction=GLOBAL_KITCHEN_CONSTITUTION,
        instruction=COORDINATOR_INSTRUCTION,
        tools=[
            lookup_pantry_inventory,
            retrieve_household_culinary_memory,
            schedule_async_preference_consolidation,
        ],
        sub_agents=[
            build_meal_planning_pipeline(active_router),
            build_fulfillment_executor(active_router),
        ],
        generate_content_config=active_router.build_generate_content_config(TaskTier.FAST),
    )
