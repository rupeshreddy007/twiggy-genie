import pytest

from app import rules
from app.seed import build


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        (["Peanuts"], ["peanut"]),
        (["groundnut", "moongphali"], ["peanut"]),
        (["nuts"], ["peanut", "tree_nut"]),
        (["tree nuts", "tree-nut", "TREE_NUT", "Cashews", "kaju"], ["tree_nut"]),
        (["milk", "Lactose", "paneer"], ["dairy"]),
        (["prawns", "seafood", "Shellfish"], ["shellfish"]),
        (["soya", "eggs", "wheat"], ["soy", "egg", "gluten"]),
        (["peanuts, eggs and milk"], ["peanut", "egg", "dairy"]),
        (["no peanuts", "gluten-free"], ["peanut", "gluten"]),
        (["none", "", " "], []),
        (["Mushrooms"], ["mushroom"]),
    ],
)
def test_allergen_spellings(given, expected):
    assert rules.normalise_allergens(given) == expected


@pytest.mark.parametrize(
    ("diet", "veg", "jain_veg", "egg", "nonveg"),
    [
        ("veg", True, True, False, False),
        ("jain", False, True, False, False),
        ("eggetarian", True, True, True, False),
        ("nonveg", True, True, True, True),
    ],
)
def test_diets(diet, veg, jain_veg, egg, nonveg):
    assert rules.diet_allows(diet, "veg", False) is veg
    assert rules.diet_allows(diet, "veg", True) is jain_veg
    assert rules.diet_allows(diet, "egg", False) is egg
    assert rules.diet_allows(diet, "nonveg", False) is nonveg


def test_unknown_allergen_data_is_refused_only_for_people_with_allergies():
    assert rules.allergen_hits(["peanut"], "Dal", None) == ["unknown"]
    assert rules.allergen_hits([], "Dal", None) == []


def test_unrecognised_allergy_is_matched_on_the_name():
    assert rules.allergen_hits(["mushroom"], "Mushroom Masala", []) == ["mushroom"]


def test_seed_audits():
    _, restaurants, dishes, audit = build()
    assert (len(restaurants), len(dishes)) == (120, 3000)
    assert {r["id"] for r in restaurants if r["flagged"]} == {
        "R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"
    }
    assert audit == {"diet_changed": 0, "allergens_added": 0}
