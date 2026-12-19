"""Offline-Tests für den Plan aus recipes.csv (Notizen, Kapitel, Portionen, Foto)."""

from builders import CHAPTERS, make_pages, make_row

from kochbuch_import import planning


def test_parse_notes():
    assert planning.parse_notes("") == []
    assert planning.parse_notes("Bewertung (K): [Smiley] lecker | Zutaten: halbe Zuckermenge") == [
        {"title": "Bewertung (K)", "text": "[Smiley] lecker"},
        {"title": "Zutaten", "text": "halbe Zuckermenge"},
    ]
    assert planning.parse_notes("von Hand ergänzt") == [{"title": "Notiz", "text": "von Hand ergänzt"}]


def test_parse_notes_merges_same_title():
    value = "Bewertung: [Smiley] | Zutaten: - 100g Zuckerschoten\n200g weglassen | Bewertung: lecker | Zutaten: Mangold"
    assert planning.parse_notes(value) == [
        {"title": "Bewertung", "text": "- [Smiley]\n- lecker"},
        {"title": "Zutaten", "text": "- 100g Zuckerschoten\n  200g weglassen\n- Mangold"},
    ]


def test_build_plan(tmp_path):
    plan = planning.build_plan(
        make_row(), planning.Book("Kochbuch: Pilot", tmp_path, make_pages(tmp_path), {"R001": 44})
    )
    assert plan.text_images == [tmp_path / "previews/a2.jpg"]
    assert plan.photo == tmp_path / "crops/a1.jpg"
    assert plan.tags == ["Buch: Kochbuch: Pilot", "ungeprüft", "lecker"]
    assert plan.notes == [
        {"title": "Quelle", "text": "Kochbuch: Pilot, S. 45, Foto S. 44"},
        {"title": "Zubereitung", "text": "länger köcheln"},
    ]
    assert "Linsensuppe" in plan.hint and "Post-its" in plan.hint


def test_build_plan_corrected_photo_without_crop(tmp_path):
    # Foto in recipes.csv auf eine Seite ohne Zuschnitt und ohne Gerichtsrahmen geändert:
    # ganzes Vorschaubild, keine erschlossene Fotoseite in der Quelle
    plan = planning.build_plan(
        make_row(photo_page="P003", verdict=""), planning.Book("B", tmp_path, make_pages(tmp_path), {})
    )
    assert plan.photo == tmp_path / "previews/a3.jpg"
    assert plan.tags == ["Buch: B", "ungeprüft"]
    assert plan.notes[0] == {"title": "Quelle", "text": "B, S. 45"}


def test_normal_case():
    assert planning.normal_case("HÄHNCHENBRUST UNGARISCH") == "Hähnchenbrust Ungarisch"
    assert planning.normal_case("BLT") == "BLT"
    assert planning.normal_case("Lauch-Miso-Spaghetti") == "Lauch-Miso-Spaghetti"
    assert planning.normal_case("MISO-RAMEN") == "Miso-Ramen"
    assert planning.normal_case("T-BONE-STEAK mit Avocado und Wasabi") == "T-Bone-Steak mit Avocado und Wasabi"
    assert (
        planning.normal_case("CHICKENBURGER mit Mandarinen-Mayonnaise und Wasabi-Ketchup")
        == "Chickenburger mit Mandarinen-Mayonnaise und Wasabi-Ketchup"
    )
    assert planning.normal_case("TAMAGOYAKI (Rührei-Rolle)") == "Tamagoyaki (Rührei-Rolle)"
    assert planning.normal_case("YAKIMESHI „GARNELE“") == "Yakimeshi „Garnele“"
    assert planning.normal_case("MIXED PICKLES „Japanese Style“") == "Mixed Pickles „Japanese Style“"
    assert planning.normal_case("SHISHITO- UND SHIITAKE-TERIYAKI") == "Shishito- und Shiitake-Teriyaki"
    assert planning.normal_case("PILZE IN PONZU-SHOYU-BUTTER") == "Pilze in Ponzu-Shoyu-Butter"
    assert planning.normal_case("GYOZA, TRADITIONELL") == "Gyoza, traditionell"
    assert planning.normal_case("SOJA-EI-BENTO") == "Soja-Ei-Bento"
    assert planning.normal_case("ZARU SOBA") == "Zaru Soba"


def test_servings_precedence():
    # Korrektur in recipes.csv vor gedruckter Angabe vor Standard des Buchs
    assert planning.servings_for({"servings": "3"}, printed=4, default=2) == (3, "recipes.csv")
    assert planning.servings_for({"servings": "4"}, printed=4, default=2) == (4, "Seite")
    assert planning.servings_for({"servings": ""}, printed=None, default=2) == (2, "Buch-Standard")
    assert planning.servings_for({"servings": "1,5"}, printed=None, default=None) == (1.5, "recipes.csv")
    assert planning.servings_for({}, printed=None, default=None) == (None, "")


def test_inferred_page_number_from_both_neighbours():
    def page(number):
        return {"analysis": {"printed_page_number": number}}

    # Buch 2: S. 134 (Karaage), zwei Fotoseiten, S. 137 (Saibling-Karaage)
    pages = {"P067": page(134), "P068": page(None), "P069": page(None), "P070": page(137)}
    assert planning.inferred_page_number("P068", pages) == 135
    assert planning.inferred_page_number("P069", pages) == 136
    pages["P070"] = page(140)  # Lücke oder Doppelaufnahme dazwischen: lieber keine Zahl
    assert planning.inferred_page_number("P069", pages) is None


def test_load_chapters_and_chapter_for(tmp_path):
    assert planning.load_chapters(tmp_path) == []  # Buch ohne chapters.csv
    (tmp_path / "chapters.csv").write_text('first_page,chapter\n76,Sushi & Rice Dishes\n16,"Snacks, Salate, Starter"\n')
    chapters = planning.load_chapters(tmp_path)
    assert chapters == CHAPTERS  # nach Seite sortiert
    assert planning.chapter_for("16", chapters) == "Snacks, Salate, Starter"
    assert planning.chapter_for("75", chapters) == "Snacks, Salate, Starter"
    assert planning.chapter_for("76", chapters) == "Sushi & Rice Dishes"
    assert planning.chapter_for("12", chapters) is None  # vor dem ersten Kapitel
    assert planning.chapter_for("", chapters) is None  # Seitenzahl unbekannt


def test_build_plan_adds_chapter_tag(tmp_path):
    plan = planning.build_plan(make_row(), planning.Book("B", tmp_path, make_pages(tmp_path), {}, chapters=CHAPTERS))
    assert plan.chapter == "Snacks, Salate, Starter"
    assert plan.tags == ["Buch: B", "ungeprüft", "lecker", "Kapitel: Snacks, Salate, Starter"]
    assert planning.build_plan(make_row(), planning.Book("B", tmp_path, make_pages(tmp_path), {})).chapter is None


def test_load_authors_and_descriptions(tmp_path):
    assert planning.load_authors(tmp_path) == [] and planning.load_descriptions(tmp_path) == {}
    (tmp_path / "authors.txt").write_text("Stevan Paul\n\n")
    (tmp_path / "descriptions.csv").write_text('recipe_id,description\nr001,"Curry gehört in ...\n\nZweiter Absatz"\n')
    assert planning.load_authors(tmp_path) == ["Stevan Paul"]
    assert planning.load_descriptions(tmp_path) == {"R001": "Curry gehört in ...\n\nZweiter Absatz"}


def test_build_plan_numbered_recipe_with_side_note_and_own_plate(tmp_path):
    pages = make_pages(tmp_path)
    pages["P002"]["analysis"] = {
        "dish_bbox": None,
        "has_ingredient_list": False,
        "side_note": {"heading": "Tomaten lieben auch:", "text": "Estragon, Kerbel"},
    }
    (tmp_path / "crops" / "a1-2.jpg").write_bytes(b"jpg")
    plan = planning.build_plan(make_row(number="2", dish="2", notes=""), planning.Book("B", tmp_path, pages, {}))
    assert plan.photo == tmp_path / "crops/a1-2.jpg"
    assert plan.notes[1] == {"title": "Tomaten lieben auch", "text": "Estragon, Kerbel"}
    assert "Rezept Nr. 2 „Linsensuppe“" in plan.hint
    assert "keine eigene Zutatenliste" in plan.hint and "gedruckten Zutatenliste" not in plan.hint
    assert "Randspalte „Tomaten lieben auch“ gehört nicht zum Rezept" in plan.hint


def test_build_plan_hint_unchanged_for_old_books(tmp_path):
    # alte Analysen ohne die neuen Felder: Hinweis wie bisher (sonst ändern sich Fingerabdrücke)
    plan = planning.build_plan(make_row(), planning.Book("B", tmp_path, make_pages(tmp_path), {}))
    assert plan.hint.startswith("Rezept „Linsensuppe“ von Seite 45")
    assert "Zutaten nur aus der gedruckten Zutatenliste" in plan.hint and "Randspalte" not in plan.hint


def test_yield_replaces_book_default_servings(tmp_path):
    # Ottolenghi Comfort: „Ergibt 15 Brownie-Cookies“ statt Personenzahl - kein erfundenes „4 Portionen“
    assert planning.servings_for({"servings": ""}, printed=None, default=4, has_yield=True) == (None, "")
    assert planning.servings_for({"servings": "6"}, printed=6, default=4, has_yield=True) == (6, "Seite")
    (tmp_path / "yields.csv").write_text(
        "recipe_id,quantity,text\nr115,15,Brownie-Cookies\nR109,,Springform (Ø 24 cm)\nR001,,\n", encoding="utf-8"
    )
    assert planning.load_yields(tmp_path) == {
        "R115": (15.0, "Brownie-Cookies"),
        "R109": (None, "Springform (Ø 24 cm)"),
    }
    plan = planning.Plan("R115", "Cookies", [], None, "", [], yield_quantity=15, yield_text="Brownie-Cookies")
    assert plan.yield_label == "15 Brownie-Cookies"
    assert planning.Plan("R1", "T", [], None, "", []).yield_label is None


def test_book_servings_are_remembered(tmp_path):
    assert planning.book_servings(tmp_path) is None
    assert planning.book_servings(tmp_path, 4) == 4  # angegeben: gemerkt
    assert planning.book_servings(tmp_path) == 4
    assert planning.book_servings(tmp_path, 2) == 2  # neue Angabe gilt
