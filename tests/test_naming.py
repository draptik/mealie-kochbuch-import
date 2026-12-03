"""Vergleichsschlüssel für Namen: gleiche Schreibweise in jeder Unicode-Form."""

from kochbuch_import.naming import accentless, name_key, squeezed

DECOMPOSED = "stückige Tomaten"  # ü als u + Trema, aus einem alten Web-Rezept


def test_name_key_ignores_unicode_form_soft_hyphens_and_case():
    assert name_key(DECOMPOSED) == name_key(" Stückige Tomaten ")
    assert name_key("Ama­rant") == "amarant"


def test_squeezed_also_ignores_spaces_and_hyphens():
    assert squeezed("Dijon-Senf") == squeezed("Dijonsenf")
    assert squeezed(DECOMPOSED) == "stückigetomaten"


def test_accentless_drops_accents_but_keeps_spaces():
    assert accentless("Crème fraîche") == "creme fraiche"
    assert accentless(DECOMPOSED) == accentless("stückige Tomaten") == "stuckige tomaten"


def test_duplicates_see_decomposed_spelling():
    from kochbuch_import import stammdaten

    foods = [
        {"id": "a", "name": "stückige Tomaten", "pluralName": None, "usage": 2},
        {"id": "b", "name": DECOMPOSED, "pluralName": None, "usage": 1},
    ]
    groups = stammdaten.duplicates(foods)
    assert [{f["id"] for f in g} for g in groups] == [{"a", "b"}]


def test_approving_a_decomposed_name_twice_writes_one_row(tmp_path):
    from kochbuch_import import newfoods

    approved, aliases = tmp_path / "approved.csv", tmp_path / "aliases.csv"
    approved.write_text("name\nstückige Tomaten\n")
    aliases.write_text("name,food,note\n")
    rows = [{"decision": "keep", "name": DECOMPOSED, "target": "", "note": ""}]
    assert newfoods.apply(rows, set(), approved, aliases) == ([], [], [])  # schon freigegeben


def test_own_food_found_in_decomposed_line():
    from kochbuch_import import ingredients

    aliases = {name_key("süßer Senf"): ("süßer Senf", "")}
    line = "1 TL süßer Senf"
    food, note = ingredients._own_food({"id": "senf", "name": "Senf"}, "süßer", line, aliases)
    assert food["name"] == "süßer Senf" and note == ""
