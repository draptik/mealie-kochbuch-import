"""Offline-Test: alte Zeilen planen (ohne Anlegen) und genau das Freigegebene schreiben."""

import copy
import json

from test_importer import FakeMealie

from kochbuch_import import reparse


def _mealie():
    mealie = FakeMealie(existing_foods=("Butter", "Salz", "Pfeffer"))
    mealie.noun_forms = None
    mealie.recipes["alt"] = {
        "name": "Altes Rezept",
        "ingredients": [
            {"food": {"id": "bad1", "name": "EL Butter"}, "originalText": "1 EL EL Butter", "referenceId": "r1"},
            {"food": {"id": "food-Salz", "name": "Salz"}, "originalText": "Salz"},
            {"food": {"id": "bad2", "name": "Salz und Pfeffer"}, "originalText": "Salz und Pfeffer"},
        ],
    }
    parsed = {
        "1 EL Butter": {
            "quantity": 1,
            "unit": {"id": "unit-el", "name": "Esslöffel"},
            "food": {"id": "food-Butter", "name": "Butter"},
        },
        "Salz und Pfeffer": {"quantity": 0, "unit": None, "food": {"id": "bad2", "name": "Salz und Pfeffer"}},
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    mealie.all_recipes = lambda: [{"slug": "alt"}]
    mealie.recipe = lambda slug: copy.deepcopy(
        {"name": mealie.recipes[slug]["name"], "recipeIngredient": mealie.recipes[slug]["ingredients"]}
    )
    return mealie


def test_plan_does_not_write_and_apply_writes_exactly(tmp_path):
    mealie = _mealie()
    changes = reparse.plan(mealie, {"bad1", "bad2"}, set())
    assert [c["index"] for c in changes] == [0, 2]
    assert changes[0]["after"] == ["1 Esslöffel Butter"]
    assert changes[1]["after"] == ["Salz", "Pfeffer"]
    assert mealie.recipes["alt"]["ingredients"][0]["food"]["id"] == "bad1"  # Plan schreibt nichts
    changes = json.loads(json.dumps(changes))  # wie aus reparse-plan.json gelesen
    out = reparse.apply(mealie, changes[:1], tmp_path / "log.json")
    assert out == ["alt: 1 Zeilen neu"]
    assert reparse.apply(mealie, changes[:1], tmp_path / "log.json") == [
        "Alle freigegebenen Zeilen sind schon geschrieben"
    ]
    rows = mealie.recipes["alt"]["ingredients"]
    assert (rows[0]["food"]["id"], rows[0]["referenceId"]) == ("food-Butter", "r1")
    assert rows[2]["food"]["id"] == "bad2"  # nicht freigegeben: bleibt
    assert json.loads((tmp_path / "log.json").read_text())["recipes"][0]["before"][0]["food"]["id"] == "bad1"


def test_clean_line():
    assert reparse.clean_line("1 Esslöffel EL Butter") == "1 Esslöffel Butter"
    assert reparse.clean_line("¹/₂ Scheibe Toast") == "½ Scheibe Toast"
    assert reparse.clean_line("1 Gemüsezwiebel (n)") == "1 Gemüsezwiebel"
    assert reparse.clean_line("Saft von 1/2 Zitrone") == "½ Zitrone (Saft)"
    assert reparse.clean_line("Abrieb von 1 Bio-Orange") == "1 Bio-Orange (Abrieb)"
    assert reparse.clean_line("½ Flasche Flasche Rotwein") == "½ Flasche Rotwein"


def test_coverage_flags_lost_text():
    assert reparse.coverage("2 Rollen Blätterteig", ["2 Knolle Blätterteig"]) < reparse.MIN_COVERAGE
    line = "als Beilage wahlweise Polenta Baguette oder Ciabatta"
    assert reparse.coverage(line, ["Polenta – als Beilage wahlweise"]) < reparse.MIN_COVERAGE
    assert reparse.coverage("3 Thymian Zweige", ["3 Zweig Thymian"]) >= reparse.MIN_COVERAGE
    assert reparse.coverage("Salz und Pfeffer", ["Salz", "Pfeffer"]) == 1.0
    assert reparse.coverage("8 Salbeiblätter", ["8 Salbeiblatt"]) == 1.0
    assert reparse.coverage("250 g Basmatireis", ["250 Gramm Basmati-Reis"]) == 1.0
    assert reparse.coverage("4 Croutons", ["4 Croûton"]) == 1.0
    assert reparse.coverage("150 g Shiitakepilze", ["150 Gramm Shiitake Pilz"]) == 1.0
    assert reparse.coverage("1 EL Sojasoße", ["1 Esslöffel Sojasprosse"]) < reparse.MIN_COVERAGE
