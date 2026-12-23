"""Curated recipe dataset, allergen taxonomy, and per-ingredient nutrition reference."""

from __future__ import annotations

from dataclasses import dataclass

from kitchen_concierge.schemas.models import AllergenType, DietaryRestriction, DifficultyLevel


@dataclass(frozen=True, slots=True)
class RecipeDefinition:
    """Canonical recipe specification used by search and safety validation tools."""

    recipe_id: str
    title: str
    cuisine: str
    prep_minutes: int
    cook_minutes: int
    servings: int
    difficulty: DifficultyLevel
    required_ingredients: tuple[str, ...]
    allergens: tuple[AllergenType, ...]
    dietary_tags: tuple[DietaryRestriction, ...]
    steps: tuple[str, ...]
    substitution_tips: dict[str, str]


RECIPE_CATALOG: tuple[RecipeDefinition, ...] = (
    RecipeDefinition(
        recipe_id="rec_lemon_garlic_chicken_skillet",
        title="20-Minute Lemon Garlic Chicken & Spinach Skillet",
        cuisine="mediterranean",
        prep_minutes=6,
        cook_minutes=14,
        servings=2,
        difficulty=DifficultyLevel.EASY,
        required_ingredients=(
            "chicken breast",
            "baby spinach",
            "cherry tomatoes",
            "garlic",
            "lemon",
            "olive oil",
        ),
        allergens=(),
        dietary_tags=(
            DietaryRestriction.GLUTEN_FREE,
            DietaryRestriction.DAIRY_FREE,
            DietaryRestriction.LOW_CARB,
            DietaryRestriction.HIGH_PROTEIN,
        ),
        steps=(
            "Slice chicken breast into thin bite-sized strips and season with salt and pepper (4 min).",
            "Sear chicken in hot olive oil over medium-high heat for 6 minutes until golden and 165°F internal temp.",
            "Add minced garlic and halved cherry tomatoes; sauté 3 minutes until tomatoes burst.",
            "Fold in baby spinach and fresh lemon juice; cook 1 minute until spinach wilts and serve.",
        ),
        substitution_tips={
            "chicken breast": "Swap with chickpeas or firm tofu for a vegetarian version.",
            "baby spinach": "Use chopped kale or arugula.",
        },
    ),
    RecipeDefinition(
        recipe_id="rec_15min_garlic_tomato_pasta",
        title="15-Minute Burst Cherry Tomato & Spinach Spaghetti",
        cuisine="italian",
        prep_minutes=4,
        cook_minutes=11,
        servings=2,
        difficulty=DifficultyLevel.EASY,
        required_ingredients=(
            "spaghetti",
            "cherry tomatoes",
            "baby spinach",
            "garlic",
            "olive oil",
            "parmesan cheese",
        ),
        allergens=(AllergenType.WHEAT_GLUTEN, AllergenType.DAIRY),
        dietary_tags=(DietaryRestriction.VEGETARIAN,),
        steps=(
            "Boil spaghetti in salted water for 9 minutes until al dente, reserving 1/2 cup pasta water.",
            "While pasta cooks, blister cherry tomatoes and sliced garlic in olive oil for 6 minutes.",
            "Toss drained pasta, baby spinach, splash of pasta water, and parmesan cheese together for 2 minutes.",
        ),
        substitution_tips={
            "spaghetti": "Use gluten-free brown rice or chickpea pasta.",
            "parmesan cheese": "Use nutritional yeast for dairy-free.",
        },
    ),
    RecipeDefinition(
        recipe_id="rec_12min_avocado_black_bean_tacos",
        title="12-Minute Warm Black Bean, Pepper & Avocado Tacos",
        cuisine="mexican",
        prep_minutes=5,
        cook_minutes=7,
        servings=2,
        difficulty=DifficultyLevel.EASY,
        required_ingredients=(
            "black beans",
            "corn tortillas",
            "avocado",
            "bell pepper",
            "onion",
            "lemon",
            "olive oil",
        ),
        allergens=(),
        dietary_tags=(
            DietaryRestriction.VEGETARIAN,
            DietaryRestriction.VEGAN,
            DietaryRestriction.GLUTEN_FREE,
            DietaryRestriction.DAIRY_FREE,
        ),
        steps=(
            "Dice bell pepper and onion; sauté in olive oil for 4 minutes.",
            "Stir in drained black beans and a squeeze of lemon; warm through for 2 minutes.",
            "Toast corn tortillas directly in a dry skillet for 1 minute, top with bean mix and sliced avocado.",
        ),
        substitution_tips={
            "lemon": "Use lime juice if on hand.",
            "black beans": "Swap with chickpeas or pinto beans.",
        },
    ),
    RecipeDefinition(
        recipe_id="rec_10min_spinach_tomato_scramble",
        title="10-Minute Mediterranean Spinach & Tomato Egg Scramble",
        cuisine="mediterranean",
        prep_minutes=3,
        cook_minutes=7,
        servings=2,
        difficulty=DifficultyLevel.EASY,
        required_ingredients=(
            "eggs",
            "baby spinach",
            "cherry tomatoes",
            "garlic",
            "olive oil",
            "parmesan cheese",
        ),
        allergens=(AllergenType.EGGS, AllergenType.DAIRY),
        dietary_tags=(
            DietaryRestriction.VEGETARIAN,
            DietaryRestriction.GLUTEN_FREE,
            DietaryRestriction.LOW_CARB,
            DietaryRestriction.HIGH_PROTEIN,
        ),
        steps=(
            "Whisk 6 eggs with a pinch of salt and pepper (1 min).",
            "Sauté garlic and halved cherry tomatoes in olive oil for 3 minutes, then wilt baby spinach.",
            "Pour in eggs, gently fold over medium-low heat for 3 minutes until soft curds form, and finish with parmesan.",
        ),
        substitution_tips={
            "parmesan cheese": "Omit or swap with dairy-free feta.",
        },
    ),
    RecipeDefinition(
        recipe_id="rec_18min_egg_fried_rice",
        title="18-Minute Bell Pepper & Egg Jasmine Fried Rice",
        cuisine="asian",
        prep_minutes=6,
        cook_minutes=12,
        servings=2,
        difficulty=DifficultyLevel.EASY,
        required_ingredients=(
            "jasmine rice",
            "eggs",
            "bell pepper",
            "onion",
            "garlic",
            "soy sauce",
            "olive oil",
        ),
        allergens=(AllergenType.EGGS, AllergenType.SOY, AllergenType.WHEAT_GLUTEN),
        dietary_tags=(DietaryRestriction.VEGETARIAN, DietaryRestriction.DAIRY_FREE),
        steps=(
            "Dice bell pepper, onion, and garlic while heating oil in a wide skillet (6 min).",
            "Scramble eggs in the skillet, push aside, and stir-fry vegetables for 4 minutes.",
            "Add cooked jasmine rice and soy sauce; toss on high heat for 4 minutes until crisp and fragrant.",
        ),
        substitution_tips={
            "soy sauce": "Use tamari or coconut aminos for gluten-free or soy-free diets.",
        },
    ),
    RecipeDefinition(
        recipe_id="rec_15min_mediterranean_chickpea_bowl",
        title="15-Minute Warm Chickpea, Avocado & Lemon Yogurt Bowl",
        cuisine="mediterranean",
        prep_minutes=5,
        cook_minutes=10,
        servings=2,
        difficulty=DifficultyLevel.EASY,
        required_ingredients=(
            "chickpeas",
            "baby spinach",
            "cherry tomatoes",
            "avocado",
            "greek yogurt",
            "garlic",
            "lemon",
            "olive oil",
        ),
        allergens=(AllergenType.DAIRY,),
        dietary_tags=(
            DietaryRestriction.VEGETARIAN,
            DietaryRestriction.GLUTEN_FREE,
            DietaryRestriction.HIGH_PROTEIN,
        ),
        steps=(
            "Crisp drained chickpeas with olive oil and garlic in a skillet for 8 minutes.",
            "Whisk greek yogurt with lemon zest and juice (2 min).",
            "Assemble bowls over baby spinach with cherry tomatoes, warm chickpeas, sliced avocado, and lemon yogurt.",
        ),
        substitution_tips={
            "greek yogurt": "Use tahini-lemon drizzle or plant-based yogurt for vegan/dairy-free.",
        },
    ),
    RecipeDefinition(
        recipe_id="rec_25min_chicken_rice_bowl",
        title="25-Minute Garlic Soy Chicken & Bell Pepper Rice Bowl",
        cuisine="asian",
        prep_minutes=8,
        cook_minutes=17,
        servings=2,
        difficulty=DifficultyLevel.MEDIUM,
        required_ingredients=(
            "chicken breast",
            "jasmine rice",
            "bell pepper",
            "onion",
            "garlic",
            "soy sauce",
            "olive oil",
        ),
        allergens=(AllergenType.SOY, AllergenType.WHEAT_GLUTEN),
        dietary_tags=(DietaryRestriction.DAIRY_FREE, DietaryRestriction.HIGH_PROTEIN),
        steps=(
            "Simmer jasmine rice (15 min) while slicing chicken breast, bell pepper, and onion.",
            "Stir-fry chicken strips in olive oil for 6 minutes until cooked to 165°F.",
            "Add bell pepper, onion, garlic, and soy sauce; stir-fry 4 minutes and serve over jasmine rice.",
        ),
        substitution_tips={
            "soy sauce": "Swap with gluten-free tamari or coconut aminos.",
        },
    ),
    RecipeDefinition(
        recipe_id="rec_8min_no_cook_avocado_chickpea_smash",
        title="8-Minute No-Cook Lemon Avocado & Chickpea Smash",
        cuisine="mediterranean",
        prep_minutes=8,
        cook_minutes=0,
        servings=2,
        difficulty=DifficultyLevel.EASY,
        required_ingredients=(
            "chickpeas",
            "avocado",
            "lemon",
            "cherry tomatoes",
            "olive oil",
            "corn tortillas",
        ),
        allergens=(),
        dietary_tags=(
            DietaryRestriction.VEGETARIAN,
            DietaryRestriction.VEGAN,
            DietaryRestriction.GLUTEN_FREE,
            DietaryRestriction.DAIRY_FREE,
        ),
        steps=(
            "Roughly mash drained chickpeas and ripe avocado with lemon juice and olive oil (4 min).",
            "Fold in finely diced cherry tomatoes and season with salt and cracked pepper (2 min).",
            "Serve immediately spooned onto corn tortillas or over baby spinach (2 min).",
        ),
        substitution_tips={
            "corn tortillas": "Serve as lettuce wraps or over toasted sourdough.",
        },
    ),
    RecipeDefinition(
        recipe_id="rec_25min_peanut_shrimp_noodles",
        title="25-Minute Spicy Peanut Shrimp Noodles",
        cuisine="asian",
        prep_minutes=10,
        cook_minutes=15,
        servings=2,
        difficulty=DifficultyLevel.MEDIUM,
        required_ingredients=(
            "shrimp",
            "peanut butter",
            "spaghetti",
            "bell pepper",
            "garlic",
            "soy sauce",
        ),
        allergens=(
            AllergenType.PEANUTS,
            AllergenType.SHELLFISH,
            AllergenType.WHEAT_GLUTEN,
            AllergenType.SOY,
        ),
        dietary_tags=(DietaryRestriction.PESCATARIAN, DietaryRestriction.DAIRY_FREE, DietaryRestriction.HIGH_PROTEIN),
        steps=(
            "Boil noodles 9 minutes; whisk peanut butter, soy sauce, and minced garlic.",
            "Sauté shrimp and bell pepper 4 minutes until shrimp turn opaque pink.",
            "Toss noodles, shrimp, and peanut sauce together for 2 minutes.",
        ),
        substitution_tips={
            "peanut butter": "Use sunflower seed butter for peanut-free households.",
            "shrimp": "Swap with chicken breast or firm tofu for shellfish-free households.",
        },
    ),
    RecipeDefinition(
        recipe_id="rec_35min_chicken_parmesan_pasta",
        title="35-Minute Skillet Chicken & Burst Tomato Spaghetti",
        cuisine="italian",
        prep_minutes=10,
        cook_minutes=25,
        servings=3,
        difficulty=DifficultyLevel.MEDIUM,
        required_ingredients=(
            "chicken breast",
            "spaghetti",
            "cherry tomatoes",
            "garlic",
            "onion",
            "parmesan cheese",
            "baby spinach",
            "olive oil",
        ),
        allergens=(AllergenType.WHEAT_GLUTEN, AllergenType.DAIRY),
        dietary_tags=(DietaryRestriction.HIGH_PROTEIN,),
        steps=(
            "Dice onion and chicken breast; sear chicken in olive oil 7 minutes until 165°F and set aside.",
            "Boil spaghetti while simmering onion, garlic, and cherry tomatoes into a rustic sauce (12 min).",
            "Toss spaghetti, chicken, baby spinach, and parmesan together for 3 minutes.",
        ),
        substitution_tips={
            "spaghetti": "Swap with gluten-free pasta.",
            "parmesan cheese": "Omit or swap with dairy-free parmesan.",
        },
    ),
)

# Maps lowercase ingredient keywords to FDA major allergens for deterministic safety validation.
INGREDIENT_ALLERGEN_MAP: dict[str, tuple[AllergenType, ...]] = {
    "peanut": (AllergenType.PEANUTS,),
    "peanuts": (AllergenType.PEANUTS,),
    "peanut butter": (AllergenType.PEANUTS,),
    "peanut oil": (AllergenType.PEANUTS,),
    "almond": (AllergenType.TREE_NUTS,),
    "walnut": (AllergenType.TREE_NUTS,),
    "cashew": (AllergenType.TREE_NUTS,),
    "pecan": (AllergenType.TREE_NUTS,),
    "pistachio": (AllergenType.TREE_NUTS,),
    "hazelnut": (AllergenType.TREE_NUTS,),
    "pesto": (AllergenType.TREE_NUTS, AllergenType.DAIRY),
    "shrimp": (AllergenType.SHELLFISH,),
    "prawn": (AllergenType.SHELLFISH,),
    "crab": (AllergenType.SHELLFISH,),
    "lobster": (AllergenType.SHELLFISH,),
    "scallop": (AllergenType.SHELLFISH,),
    "mussel": (AllergenType.SHELLFISH,),
    "salmon": (AllergenType.FISH,),
    "tuna": (AllergenType.FISH,),
    "anchovies": (AllergenType.FISH,),
    "fish sauce": (AllergenType.FISH,),
    "milk": (AllergenType.DAIRY,),
    "cheese": (AllergenType.DAIRY,),
    "parmesan cheese": (AllergenType.DAIRY,),
    "greek yogurt": (AllergenType.DAIRY,),
    "butter": (AllergenType.DAIRY,),
    "cream": (AllergenType.DAIRY,),
    "egg": (AllergenType.EGGS,),
    "eggs": (AllergenType.EGGS,),
    "mayonnaise": (AllergenType.EGGS,),
    "spaghetti": (AllergenType.WHEAT_GLUTEN,),
    "pasta": (AllergenType.WHEAT_GLUTEN,),
    "flour": (AllergenType.WHEAT_GLUTEN,),
    "bread": (AllergenType.WHEAT_GLUTEN,),
    "soy sauce": (AllergenType.SOY, AllergenType.WHEAT_GLUTEN),
    "tofu": (AllergenType.SOY,),
    "edamame": (AllergenType.SOY,),
    "sesame": (AllergenType.SESAME,),
    "sesame oil": (AllergenType.SESAME,),
    "tahini": (AllergenType.SESAME,),
}

ALLERGEN_SAFE_SUBSTITUTIONS: dict[AllergenType, str] = {
    AllergenType.PEANUTS: "Use sunflower seed butter or toasted pumpkin seeds instead of peanuts.",
    AllergenType.TREE_NUTS: "Use toasted pumpkin seeds (pepitas) or sunflower seeds instead of tree nuts.",
    AllergenType.SHELLFISH: "Replace shellfish with chicken breast, white beans, or firm tofu.",
    AllergenType.FISH: "Replace fish with chickpeas, capers (for brininess), or chicken breast.",
    AllergenType.DAIRY: "Replace dairy with olive oil, oat yogurt, or nutritional yeast.",
    AllergenType.EGGS: "Replace eggs with chickpea flour scramble or flax-egg binder.",
    AllergenType.WHEAT_GLUTEN: "Use certified gluten-free rice pasta, corn tortillas, or gluten-free tamari.",
    AllergenType.SOY: "Replace soy sauce with coconut aminos and tofu with chickpeas.",
    AllergenType.SESAME: "Use olive oil or toasted pumpkin seeds instead of sesame/tahini.",
}

# Approximate per-recipe-portion nutrition (calories, protein_g, carbs_g, fat_g, fiber_g).
INGREDIENT_NUTRITION_TABLE: dict[str, tuple[int, float, float, float, float]] = {
    "chicken breast": (330, 62.0, 0.0, 7.2, 0.0),
    "eggs": (280, 24.0, 2.0, 20.0, 0.0),
    "baby spinach": (35, 4.3, 5.4, 0.6, 3.3),
    "cherry tomatoes": (45, 2.2, 9.8, 0.5, 3.0),
    "garlic": (18, 0.8, 4.0, 0.1, 0.3),
    "lemon": (17, 0.6, 5.4, 0.2, 1.6),
    "spaghetti": (440, 15.0, 86.0, 2.6, 4.0),
    "jasmine rice": (410, 8.2, 90.0, 0.8, 1.4),
    "chickpeas": (360, 19.0, 60.0, 6.0, 17.0),
    "olive oil": (240, 0.0, 0.0, 27.0, 0.0),
    "soy sauce": (20, 3.2, 1.8, 0.0, 0.2),
    "greek yogurt": (140, 18.0, 7.0, 4.0, 0.0),
    "parmesan cheese": (160, 14.0, 1.4, 11.0, 0.0),
    "black beans": (320, 21.0, 58.0, 1.4, 21.0),
    "corn tortillas": (240, 6.0, 48.0, 3.0, 6.0),
    "avocado": (240, 3.0, 12.8, 22.0, 10.0),
    "bell pepper": (40, 1.4, 9.0, 0.4, 3.0),
    "onion": (44, 1.2, 10.0, 0.1, 1.8),
    "shrimp": (200, 42.0, 1.0, 2.0, 0.0),
    "peanut butter": (380, 16.0, 12.0, 32.0, 4.0),
}
