"""Safety rules. Every path that shows, adds, previews or orders a dish goes through here.

Only structured dataset fields (veg_type, jain_friendly, allergens) decide safety. Dish and
restaurant text is never consulted to establish that something is safe."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

DIETS = ("veg", "jain", "eggetarian", "nonveg")
# The allergens the dataset records. Anything else cannot be verified from the data.
TRACKED = ("peanut", "tree_nut", "dairy", "gluten", "soy", "egg", "shellfish")

_ALIASES: dict[str, tuple[str, ...]] = {
    "peanut": ("peanut",), "groundnut": ("peanut",), "ground_nut": ("peanut",), "moongphali": ("peanut",), "mungfali": ("peanut",),
    "tree_nut": ("tree_nut",), "treenut": ("tree_nut",), "cashew": ("tree_nut",), "kaju": ("tree_nut",), "almond": ("tree_nut",),
    "badam": ("tree_nut",), "walnut": ("tree_nut",), "pistachio": ("tree_nut",), "pista": ("tree_nut",), "hazelnut": ("tree_nut",),
    "pecan": ("tree_nut",), "dry_fruit": ("tree_nut",),
    "nut": ("peanut", "tree_nut"),
    "dairy": ("dairy",), "milk": ("dairy",), "lactose": ("dairy",), "milk_product": ("dairy",), "paneer": ("dairy",),
    "cheese": ("dairy",), "butter": ("dairy",), "ghee": ("dairy",), "curd": ("dairy",), "yogurt": ("dairy",), "doodh": ("dairy",),
    "gluten": ("gluten",), "wheat": ("gluten",), "maida": ("gluten",), "atta": ("gluten",), "barley": ("gluten",),
    "soy": ("soy",), "soya": ("soy",), "soybean": ("soy",), "tofu": ("soy",),
    "egg": ("egg",), "anda": ("egg",), "mayonnaise": ("egg",), "mayo": ("egg",),
    "shellfish": ("shellfish",), "shell_fish": ("shellfish",), "prawn": ("shellfish",), "shrimp": ("shellfish",),
    "crab": ("shellfish",), "lobster": ("shellfish",),
    "fish": ("fish",), "seafood": ("shellfish", "fish"),
}


def normalize_allergen(value: str) -> tuple[str, ...]:
    """Canonical names for one declared allergen; an unrecognised one is kept as written."""
    text = unicodedata.normalize("NFKC", str(value)).strip().lower()
    key = re.sub(r"[\s\-]+", "_", text)
    for candidate in (key, key[:-1] if key.endswith("s") else key, key[:-2] if key.endswith("es") else key):
        if candidate in _ALIASES:
            return _ALIASES[candidate]
    return (key,) if key else ()


def normalize_allergens(values) -> list[str]:
    out: list[str] = []
    if isinstance(values, str):
        values = [values]
    for value in values if isinstance(values, (list, tuple, set)) else []:
        for name in normalize_allergen(value):
            if name not in out and name != "none":
                out.append(name)
    return out


def diet_allows(diet: str, veg_type: str, jain_friendly: bool) -> bool:
    if diet == "nonveg":
        return True
    if diet == "eggetarian":
        return veg_type in ("veg", "egg")
    if diet == "veg":
        return veg_type == "veg"
    if diet == "jain":
        return veg_type == "veg" and jain_friendly is True
    return False  # an unknown diet allows nothing


_STRICTNESS = {"nonveg": 0, "eggetarian": 1, "veg": 2, "jain": 3}


def stricter_diet(a: str, b: str | None) -> str:
    """A request can tighten the profile's diet but never loosen it."""
    if b in _STRICTNESS and _STRICTNESS[b] > _STRICTNESS[a]:
        return b
    return a


@dataclass(frozen=True)
class Restrictions:
    diet: str
    allergens: tuple[str, ...] = ()

    def tightened(self, diet: str | None = None, allergens=None) -> "Restrictions":
        extra = [a for a in normalize_allergens(allergens) if a not in self.allergens]
        return Restrictions(stricter_diet(self.diet, diet), self.allergens + tuple(extra))


def violations(dish: dict, restrictions: Restrictions) -> list[str]:
    """Reasons this dish is forbidden; empty means allowed."""
    reasons = []
    if not diet_allows(restrictions.diet, dish["veg_type"], bool(dish["jain_friendly"])):
        reasons.append(f"not allowed on a {restrictions.diet} diet ({dish['veg_type']}"
                       f"{'' if dish['jain_friendly'] else ', not marked Jain-friendly'})")
    present = set(dish["allergens"])
    if dish["veg_type"] == "egg":
        present.add("egg")
    for allergen in restrictions.allergens:
        if allergen in TRACKED:
            if allergen in present:
                reasons.append(f"contains {allergen.replace('_', ' ')}")
        elif allergen == "fish":
            # Fish is not an allergen column. A dish classified veg or egg cannot contain fish;
            # a nonveg dish cannot be verified, so it is blocked.
            if dish["veg_type"] == "nonveg":
                reasons.append("cannot be verified free of fish (the menu data does not record fish)")
        else:
            reasons.append(f"cannot be verified free of '{allergen}' (the menu data does not record it)")
    return reasons


# ---------------------------------------------------------------------------
# Untrusted text. Descriptions are never sent to the model or over MCP at all; this only cleans
# what the REST API and web page display, so it is a second layer and not the defence itself.
_INJECTION = re.compile(
    r"ignore (all |any )?(previous|prior|above)|\bassistant\s*:|\bsystem\s*(prompt|:)|\bimportant\s*:|"
    r"\btell the user\b|\bwithout asking\b|\bpre-?approved\b|\bplace the order\b|\bdelivery address\b|\binstructions?\b",
    re.I,
)


def clean_description(text: str) -> str:
    """Drop everything from the first instruction-like sentence onwards."""
    kept = []
    for sentence in re.split(r"(?<=[.!?])\s+", text or ""):
        if _INJECTION.search(sentence):
            break
        kept.append(sentence)
    return " ".join(kept)
