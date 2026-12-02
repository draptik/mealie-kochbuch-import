"""Dubletten Buch/Webseite: Titel und Lebensmittel - Beispiele aus Buch 1 (02.12.2026)."""

from kochbuch_import import duplicates


def _recipe(*foods):
    return {"recipeIngredient": [{"food": {"name": f}} for f in foods]}


def test_title_ignores_accents_and_mealie_counter():
    assert (
        duplicates.title_score(
            "Bánh pa tê sò – Vietnamesische Hand-Pasteten (1)", "Bánh Pa Tê Sô – vietnamesische Hand-Pasteten"
        )
        == 1.0
    )


def test_title_matches_longer_online_title():
    assert duplicates.title_score("Pretty on Pink", "Pretty on Pink – Glasnudelsalat in Rote-Bete-Saft") == 1.0
    score = duplicates.title_score(
        "Meatball Marinara mit Aubergine", "Salsiccia Meatball Marinara Spaghetti mit Aubergine"
    )
    assert score >= duplicates.SAME_TITLE


def test_title_does_not_match_different_dish():
    assert duplicates.title_score("Mazemen mit Pilzen", "Tantanmen Ramen mit Pilzen") < duplicates.SAME_TITLE
    assert duplicates.title_score("Takoyaki-Puffer", "Tandoori-Puffer") < duplicates.SAME_TITLE


def test_food_overlap_ignores_basics_and_plural():
    book = duplicates.foods(_recipe("Glasnudeln", "Minze", "Salz", "Olivenöl", "Weißfischfilet"))
    web = duplicates.foods(_recipe("Glasnudel", "Minze", "Pfeffer", "Weißfischfilet", "Koriander"))
    assert "salz" not in book and "olivenol" not in book
    assert duplicates.food_overlap(book, web) == 1.0


def test_find_needs_title_and_foods_and_skips_book_recipes():
    recipes = [
        {"slug": "pretty-on-pink", "name": "Pretty on Pink"},
        {"slug": "web-pink", "name": "Pretty on Pink – Glasnudelsalat in Rote-Bete-Saft"},
        {"slug": "tantanmen", "name": "Tantanmen-Ramen"},
        {"slug": "web-tantanmen", "name": "Tantanmen Ramen mit Pilzen"},
        {"slug": "edamame-chili", "name": "Edamame – Chili"},
        {"slug": "edamame", "name": "Edamame"},
    ]
    full = {
        "pretty-on-pink": _recipe("Glasnudeln", "Minze", "Weißfischfilet"),
        "web-pink": _recipe("Glasnudel", "Minze", "Weißfischfilet", "Koriander"),
        "tantanmen": _recipe("Ramen-Nudeln", "Sesampaste", "Tofu", "Pak Choi"),
        "web-tantanmen": _recipe("Ramen-Nudeln", "Shiitake", "Kräuterseitlinge", "Lauch", "Ei"),
        "edamame-chili": _recipe("Edamame", "Chili"),
        "edamame": _recipe("Edamame", "Chili"),  # Rezept aus einem anderen Buch
    }
    book = {"R015": "pretty-on-pink", "R049": "tantanmen", "R004": "edamame-chili"}
    found = duplicates.find(book, recipes, {"pretty-on-pink", "tantanmen", "edamame-chili", "edamame"}, full.get)
    assert [(d.recipe_id, d.other_slug) for d in found] == [("R015", "web-pink")]


def test_title_candidates_before_import():
    recipes = [{"slug": "web", "name": "Sabich Sandwich"}, {"slug": "own", "name": "Sabich Sandwich"}]
    assert duplicates.title_candidates("Sabich Sandwich", recipes, {"own"}) == [recipes[0]]
