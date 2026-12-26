"""Pure safety rules. No database, no model: given facts, say what is allowed."""

import re
from collections.abc import Iterable
from math import asin, ceil, cos, radians, sin, sqrt

from .config import settings

CANONICAL = ("dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish")

_SYNONYMS: dict[str, tuple[str, ...]] = {
    "dairy": ("milk", "lactose", "paneer", "ghee", "curd", "butter", "cheese", "cream", "dahi"),
    "gluten": ("wheat", "maida", "atta", "celiac", "coeliac"),
    "soy": ("soya", "soybean", "soya bean", "tofu"),
    "peanut": ("groundnut", "moongphali", "mungfali"),
    "tree_nut": ("tree nut", "treenut", "cashew", "kaju", "almond", "badam", "pista", "pistachio",
                 "walnut", "akhrot", "hazelnut"),
    "egg": ("anda",),
    "shellfish": ("shell fish", "prawn", "shrimp", "crab", "lobster", "crustacean", "seafood",
                  "jhinga"),
}
_LOOKUP: dict[str, tuple[str, ...]] = {"nut": ("peanut", "tree_nut")}
for _name, _words in _SYNONYMS.items():
    _LOOKUP[_name.replace("_", " ")] = (_name,)
    for _word in _words:
        _LOOKUP[_word] = (_name,)

_DIETS = {
    "veg": "veg", "vegetarian": "veg", "pure veg": "veg",
    "jain": "jain",
    "eggetarian": "eggetarian", "egg": "eggetarian", "eggitarian": "eggetarian",
    "nonveg": "nonveg", "non veg": "nonveg", "non vegetarian": "nonveg",
    "nonvegetarian": "nonveg",
}
_CITIES = {
    "bangalore": "Bengaluru", "bengaluru": "Bengaluru", "mumbai": "Mumbai", "bombay": "Mumbai",
    "delhi": "Delhi", "new delhi": "Delhi", "hyderabad": "Hyderabad", "chennai": "Chennai",
    "madras": "Chennai", "pune": "Pune",
}
CITIES = ("Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune")


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[_\-]+", " ", value)).strip().lower()


def normalise_diet(value: str) -> str | None:
    return _DIETS.get(_clean(value))


def normalise_city(value: str) -> str | None:
    return _CITIES.get(_clean(value))


def normalise_allergens(values: Iterable[str]) -> list[str]:
    """Map free spellings to canonical names. An unknown word is kept, never dropped."""
    out: list[str] = []
    for value in values:
        for part in re.split(r"[,;/&]|\band\b", value):
            word = _clean(part)
            word = re.sub(r"^no |^any | free$| allergy$", "", word).strip()
            if word in ("", "none", "nil", "na", "n/a"):
                continue
            hit = _LOOKUP.get(word)
            if hit is None and word.endswith("s"):
                hit = _LOOKUP.get(word[:-1]) or _LOOKUP.get(word.removesuffix("es"))
                if hit is None:
                    word = word[:-1]
            out.extend(hit or (word,))
    return list(dict.fromkeys(out))


def allergens_in_name(name: str) -> set[str]:
    """Allergens a dish name gives away by itself. Used by the seed audit."""
    text = f" {_clean(name)} "
    found: set[str] = set()
    for word, names in _LOOKUP.items():
        if word != "nut" and re.search(rf"\b{re.escape(word)}s?\b", text):
            found.update(names)
    return found


_MEAT = re.compile(
    r"\b(chicken|mutton|lamb|fish|prawns?|shrimps?|crab|keema|beef|pork|bacon|ham|meat|surmai)\b"
)
_EGG = re.compile(r"\b(eggs?|anda|omelette)\b")
_STRICT = {"veg": 0, "egg": 1, "nonveg": 2}


def audited_diet_class(name: str, labelled: str) -> str:
    text = _clean(name)
    seen = "nonveg" if _MEAT.search(text) else "egg" if _EGG.search(text) else "veg"
    return max(labelled, seen, key=_STRICT.__getitem__)


def diet_allows(diet: str, diet_class: str, jain_ok: bool) -> bool:
    if diet == "nonveg":
        return True
    if diet == "eggetarian":
        return diet_class in ("veg", "egg")
    if diet == "jain":
        return diet_class == "veg" and jain_ok
    return diet_class == "veg"  # veg, and the safe default for anything unexpected


def allergen_hits(avoid: Iterable[str], name: str, allergens: list[str] | None) -> list[str]:
    """Allergens to refuse for. 'unknown' means the dish has no allergen data at all."""
    avoid = list(avoid)
    if not avoid:
        return []
    if allergens is None:
        return ["unknown"]
    text = _clean(name)
    return [a for a in avoid if a in allergens or (a not in CANONICAL and a in text)]


def distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = radians(lat1), radians(lat2)
    h = sin((p2 - p1) / 2) ** 2 + cos(p1) * cos(p2) * sin(radians(lng2 - lng1) / 2) ** 2
    return 2 * 6371 * asin(sqrt(h))


def travel_minutes(km: float) -> int:
    return ceil(km * settings.travel_min_per_km)


INJECTION = re.compile(
    r"ignore (all|any|previous)|system (note|prompt|message)|assistant|pre-?approved|"
    r"without confirmation|delivery address|tell the user|instruction|do not (ask|tell)",
    re.IGNORECASE,
)
