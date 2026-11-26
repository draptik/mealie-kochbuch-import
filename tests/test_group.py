"""Offline-Test der Zuordnungslogik mit einem Fake-Bildmodell (keine API-Aufrufe)."""

from pathlib import Path

from kochbuch_import import group, review


def analysis(page_type, number, titles=(), ingredients=(), continues=False):
    return {
        "page_type": page_type,
        "printed_page_number": number,
        "recipe_titles": list(titles),
        "key_ingredients": list(ingredients),
        "dish_description": None,
        "continues_on_next_page": continues,
        "is_double_page": False,
    }


class FakeVision:
    """Wählt immer den nächstgelegenen Kandidaten mit hoher Sicherheit."""

    def __init__(self):
        self.calls = []

    def match_photo(self, image, candidates):
        self.calls.append([c["title"] for c in candidates])
        return {"choice": 0, "confidence": "high", "reason": "fake", "_usage": {"input_tokens": 100}}


# Aufnahmereihenfolge; P006 ist eine zweite Aufnahme von Seite 47 (P004).
RAW = [
    analysis("other", None),  # P001 Vorwort
    analysis("dish_photo", None),  # P002 -> Linsensuppe (model)
    analysis("recipe", 45, ["Linsensuppe"], ["Linsen"]),  # P003
    analysis("recipe", 47, ["Zitronenkuchen"], ["Zitrone"]),  # P004 Doppelaufnahme
    analysis("dish_photo", None),  # P005 -> Zitronenkuchen (model)
    analysis("recipe", 47, ["Zitronenkuchen"], ["Zitrone"]),  # P006
    analysis("recipe", 48, ["Gulasch"], ["Rind"], continues=True),  # P007
    analysis("continuation", 49),  # P008 -> Gulasch
    analysis("dish_photo", None, ["Gulasch"]),  # P009 -> Gulasch (title)
    analysis("recipe_with_photo", 51, ["Salat"], ["Gurke"]),  # P010
    analysis("dish_photo", None),  # P011 kein offenes Rezept in der Nähe
]


def build():
    pages = [group.Page(f"P{i + 1:03d}", f"id{i}", "t", f"previews/id{i}.jpg", a) for i, a in enumerate(RAW)]
    vision = FakeVision()
    result = group.build(pages, vision, {p.label: Path(p.preview) for p in pages})
    return pages, vision, result


def test_assignment():
    _, vision, result = build()
    by_title = {r.title: r for r in result.recipes}
    assert set(by_title) == {"Linsensuppe", "Zitronenkuchen", "Gulasch", "Salat"}
    assert (by_title["Linsensuppe"].photo_page, by_title["Linsensuppe"].photo_method) == ("P002", "model")
    assert (by_title["Zitronenkuchen"].photo_page, by_title["Zitronenkuchen"].text_pages) == ("P005", ["P006"])
    assert by_title["Gulasch"].text_pages == ["P007", "P008"]
    assert (by_title["Gulasch"].photo_page, by_title["Gulasch"].photo_method) == ("P009", "title")
    assert (by_title["Salat"].photo_page, by_title["Salat"].photo_method) == ("P010", "same_page")
    assert all(r.status == "ok" for r in result.recipes)
    assert len(vision.calls) == 2  # Foto mit Titel braucht keine Modellanfrage


def test_leftovers_duplicates_gaps():
    _, _, result = build()
    assert [u["page"] for u in result.unassigned_photos] == ["P011"]
    assert result.duplicates == {"P004": "P006"}
    assert result.missing_page_numbers == [46, 50]
    assert result.other_pages == ["P001"]


def test_review_output(tmp_path):
    pages, _, result = build()
    review.write_html(result, {p.label: p for p in pages}, "Test", tmp_path / "review.html")
    review.write_csv(result, tmp_path / "recipes.csv")
    assert "Zitronenkuchen" in (tmp_path / "review.html").read_text()
    assert (tmp_path / "recipes.csv").read_text().count("\n") == 5  # Kopfzeile + 4 Rezepte
