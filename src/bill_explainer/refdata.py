"""Small built-in reference tables. Code numbers only, no AMA CPT descriptions.

BUNDLES lists comprehensive codes and component codes that should not be billed
separately for the same patient on the same date. It is a hand-picked subset for
v1; the plan is to load the public CMS NCCI procedure-to-procedure edit files instead.
"""

BUNDLES: dict[str, frozenset[str]] = {
    # metabolic panel -> individual chemistry tests
    "80053": frozenset({"82947", "84295", "82565", "84132", "82435", "82374", "84520"}),
    # lipid panel -> individual lipid tests
    "80061": frozenset({"82465", "83718", "84478"}),
    # blood count with differential -> blood count without differential
    "85025": frozenset({"85027"}),
}

# Modifiers that mark a repeated service as intentional (repeat procedure, repeat lab test).
REPEAT_MODIFIERS = frozenset({"76", "77", "91"})

# Modifiers that mark a component as a distinct service and can make separate billing valid.
DISTINCT_MODIFIERS = frozenset({"59", "XE", "XP", "XS", "XU"})
