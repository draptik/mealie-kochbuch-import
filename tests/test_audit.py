"""Offline-Test der Zutaten-Prüfung."""

import json

from kochbuch_import import audit


def _row(line, food=None, quantity=0, unit=None, note="", plural=None):
    return {
        "originalText": line,
        "quantity": quantity,
        "unit": {"name": unit} if unit else None,
        "food": {"name": food, "pluralName": plural} if food else None,
        "note": note,
    }


def test_clean_lines_have_no_findings():
    assert audit.line_problems("2 EL Olivenöl", [_row("2 EL Olivenöl", "Olivenöl", 2, "Esslöffel")]) == []
    line = "Salz und Pfeffer"
    assert audit.line_problems(line, [_row(line, "Salz"), _row(line, "Pfeffer")]) == []
    line = "1–2 Knoblauchzehen"
    rows = [_row(line, "Knoblauchzehe", 1, note="1–2", plural="Knoblauchzehen")]
    assert audit.line_problems(line, rows) == []
    line = "2 Kugeln Mozzarella à 125 g"
    assert audit.line_problems(line, [_row(line, "Mozzarella", 2, "Kugel", note="à 125 g")]) == []
    line = "100 g Butter oder Margarine"
    assert audit.line_problems(line, [_row(line, "Butter", 100, "g", note="oder Margarine")]) == []


def test_findings():
    line = "1–2 Zwiebeln"
    assert "Spanne fehlt" in audit.line_problems(line, [_row(line, "Zwiebel", 1)])
    line = "200 g Butter oder Margarine"
    assert "Alternative fehlt" in audit.line_problems(line, [_row(line, "Butter", 200, "g")])
    line = "3 Eier"
    assert "Menge fehlt" in audit.line_problems(line, [_row(line, "Ei")])
    line = "2 Rollen Blätterteig"
    assert "Text verloren" in audit.line_problems(line, [_row(line, "Blätterteig", 2, "Knolle")])
    line = "1 Zweig Thymian"
    assert "Einheit im Hinweis" in audit.line_problems(line, [_row(line, "Thymian", 1, "Zweig", note="Zweig")])
    line = "Salz und Pfeffer"
    assert "mehrere im Namen" in audit.line_problems(line, [_row(line, "Salz und Pfeffer")])
    line = "2 Orangensäfte"
    assert "Plural zweifelhaft" in audit.line_problems(line, [_row(line, "Orangensaft", 2, plural="orange juices")])
    assert "kein Lebensmittel" in audit.line_problems("etwas Deko", [_row("etwas Deko")])


class _Mealie:
    def __init__(self, recipes):
        self.recipes = recipes

    def recipe(self, slug):
        return self.recipes[slug]


def test_run_writes_page_and_skips_merged(tmp_path):
    state = {
        "recipes": {"R001": "suppe", "R002": "kuchen"},
        "merged": {"R003": {"slug": "alt"}},
        "created_foods": [{"id": "x", "name": "Zunge"}],
    }
    (tmp_path / "imported.json").write_text(json.dumps(state))
    mealie = _Mealie(
        {
            "suppe": {"name": "Suppe", "recipeIngredient": [_row("1–2 Zwiebeln", "Zwiebel", 1)]},
            "kuchen": {"name": "Kuchen", "recipeIngredient": [{"title": "Teig", "note": ""}]},
        }
    )
    result = audit.run(mealie, tmp_path / "imported.json", tmp_path)
    assert [r["id"] for r in result["recipes"]] == ["R001", "R002"]
    assert result["recipes"][0]["findings"][0]["problems"] == ["Spanne fehlt"]
    assert result["recipes"][1]["findings"] == []
    assert audit.summary(result)[0] == "Zutaten-Prüfung: 1 von 2 Rezepten mit Funden"
    assert audit.details(result) == ["  R001 Suppe: Spanne fehlt – 1–2 Zwiebeln"]
    assert not (tmp_path / "zutaten.html").exists()  # keine eigene Seite mehr
    assert audit.details(result, limit=0) == ["  … und 1 weitere (audit.json)"]


def test_approved_alias_is_no_lost_text():
    line = "1 TL Balsamessig"
    rows = [_row(line, "Balsamicoessig", 1, "Teelöffel")]
    assert audit.line_problems(line, rows) == ["Text verloren"]
    names = audit._alias_names({"balsamessig": ("Balsamicoessig", "")})
    assert audit.line_problems(line, rows, names) == []


def test_book_spelling_of_unit_is_no_lost_text():
    line = "1 Tröpfchen Reis- oder Weißweinessig"
    rows = [_row(line, "Weißweinessig", 1, "Tropfen", note="oder Reisessig")]
    assert audit.line_problems(line, rows) == []


def test_lieblings_is_not_lost_text():
    line = "200 g Lieblings-Ramen-Nudeln"
    assert audit.line_problems(line, [_row(line, "Ramen-Nudeln", 200, "Gramm", plural="Ramen-Nudeln")]) == []


def test_ingredients_collected_from_steps_are_flagged():
    # Buch 5, Makrele: Mealies KI hat die Liste aus der Zubereitung gebaut - kaum Mengen
    from_steps = ["Kardamomkapseln", "etwa ½ TL Kardamomsamen", "1 Prise Kardamom", "Makrelenfilets", "Ingwer"]
    from_steps += ["Sahne", "Pistazien", "1½ EL Öl"]
    printed = ["8 Kardamomkapseln", "4 Makrelenfilets", "30 g Sahne", "25 g Pistazienkerne", "1 grüne Chilischote"]
    printed += ["Salz"]
    assert audit.list_from_steps(from_steps)
    assert not audit.list_from_steps(printed)
    assert not audit.list_from_steps(["Salz", "Pfeffer", "Öl"])  # zu kurz für ein Urteil
    recipe = {"recipeIngredient": [{"originalText": line, "food": {"name": line}} for line in from_steps]}
    whole = audit.recipe_findings(recipe)[0]
    assert (whole["line"], whole["problems"]) == (audit.WHOLE_LIST, ["Zutaten aus Zubereitung?"])


def test_list_from_steps_detected_among_findings():
    whole = {"line": audit.WHOLE_LIST, "rows": [], "parts": [], "problems": ["Zutaten aus Zubereitung?"]}
    line = {"line": "Salz", "rows": [], "parts": [], "problems": ["x"]}
    assert audit.has_list_from_steps([whole, line])
    assert not audit.has_list_from_steps([line])


def test_amount_in_food_name_is_flagged():
    line = "10g Basilikumblätter"
    rows = [_row(line, "10g Basilikumblätter", 10, "Gramm")]
    assert "Menge im Namen" in audit.line_problems(line, rows)
    line = "200 g Weizenmehl Type 550"
    assert "Menge im Namen" not in audit.line_problems(line, [_row(line, "Weizenmehl Type 550", 200, "Gramm")])


def test_unit_repeating_the_food_is_flagged():
    line = "3 Knoblauchzehen, zerdrückt"
    rows = [_row(line, "Knoblauchzehe", 3, "Knoblauchzehen", note="zerdrückt")]
    assert "Einheit doppelt" in audit.line_problems(line, rows)
    line = "2 Stangen Lauch"
    assert "Einheit doppelt" not in audit.line_problems(line, [_row(line, "Lauch", 2, "Stange")])


def test_list_without_amounts_is_fine_when_the_book_prints_it_so(tmp_path):
    lines = ["Möhren", "Salz", "2–3 getrocknete Aprikosen", "etwas Butter", "Brühe", "Kerbel (optional)"]
    recipe = {"name": "Möhrengemüse", "recipeIngredient": [_row(line, line.split()[-1]) for line in lines]}

    class FakeMealie:
        def recipe(self, slug):
            return recipe

    state = tmp_path / "imported.json"
    state.write_text(json.dumps({"recipes": {"R011": "moehren"}}))
    result = audit.run(FakeMealie(), state, tmp_path)
    assert audit.has_list_from_steps(result["recipes"][0]["findings"])  # noch nicht gegengelesen

    (tmp_path / audit.BOOK_READS).mkdir()
    printed = {"sections": [{"title": None, "lines": lines}]}
    (tmp_path / audit.BOOK_READS / "R011.json").write_text(json.dumps(printed))
    result = audit.run(FakeMealie(), state, tmp_path)
    assert not audit.has_list_from_steps(result["recipes"][0]["findings"])  # Buch druckt es so

    printed = {"sections": []}  # Kurzrezept ohne gedruckte Liste
    (tmp_path / audit.BOOK_READS / "R011.json").write_text(json.dumps(printed))
    result = audit.run(FakeMealie(), state, tmp_path)
    assert not audit.has_list_from_steps(result["recipes"][0]["findings"])


def test_same_list_rejects_lines_collected_from_steps():
    printed = ["8 Kardamomkapseln", "2 Makrelenfilets", "1 Zitrone"]
    assert not audit.same_list(["Kardamomkapseln", "etwa ½ TL Kardamomsamen", "1 Prise Kardamom"], printed)
    assert audit.same_list(["8 Kardamomkapseln", "2 Makrelenfilets", "1 Zitrone."], printed)
