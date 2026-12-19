"""Offline-Test der Zuordnungslogik mit einem Fake-Bildmodell (keine API-Aufrufe)."""

import csv
from pathlib import Path

from kochbuch_import import crop, group, review


def analysis(page_type, number, titles=(), ingredients=(), continues=False, notes=(), servings=None):
    return {
        "page_type": page_type,
        "printed_page_number": number,
        "recipe_titles": list(titles),
        "key_ingredients": list(ingredients),
        "dish_description": None,
        "continues_on_next_page": continues,
        "is_double_page": False,
        "handwritten_notes": list(notes),
        "dish_bbox": None,
        "photo_bbox": None,
        "servings": servings,
        "text_legible": True,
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
    analysis("recipe", 45, ["Linsensuppe"], ["Linsen"], servings=4),  # P003 "Für 4 Personen"
    analysis("recipe", 47, ["Zitronenkuchen"], ["Zitrone"]),  # P004 Doppelaufnahme
    analysis("dish_photo", None, notes=["zu süß"]),  # P005 -> Zitronenkuchen (model), Post-it
    analysis("recipe", 47, ["Zitronenkuchen"], ["Zitrone"], notes=["[Herz]"]),  # P006
    analysis("recipe", 48, ["Gulasch"], ["Rind"], continues=True),  # P007
    analysis("continuation", 49, servings=6),  # P008 -> Gulasch, Portionen erst auf der Folgeseite
    analysis("dish_photo", None, ["Gulasch"]),  # P009 -> Gulasch (title)
    analysis("recipe_with_photo", 51, ["Salat"], ["Gurke"]),  # P010
    analysis("dish_photo", None),  # P011 kein offenes Rezept in der Nähe
]


def build(raw=RAW):
    pages = [
        group.Page(f"P{i + 1:03d}", f"id{i}", f"2026-01-01T00:{i:02d}:00.000Z", f"previews/id{i}.jpg", a)
        for i, a in enumerate(raw)
    ]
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
    # 46 (Foto Zitronenkuchen) und 50 (Foto Gulasch) sind erschlossene Bildseiten, keine Lücken
    assert result.missing_page_numbers == []
    assert result.other_pages == ["P001"]


def test_review_output(tmp_path):
    pages, _, result = build()
    result.recipes[0].flag("Foto unsicher")  # eine Entscheidung, sonst gibt es keine Seite
    assert review.write_html(result, {p.label: p for p in pages}, "Test", tmp_path / "review.html") == 1
    review.write_csv(result, tmp_path / "recipes.csv")
    assert "Zitronenkuchen" in (tmp_path / "review.html").read_text()
    assert (tmp_path / "recipes.csv").read_text().count("\n") == 5  # Kopfzeile + 4 Rezepte


def test_photo_page_numbers_and_real_gaps():
    _, _, result = build()
    by_title = {r.title: r for r in result.recipes}
    assert by_title["Linsensuppe"].photo_page_number == 44  # vor S. 45 fotografiert
    assert by_title["Zitronenkuchen"].photo_page_number == 46
    assert by_title["Gulasch"].photo_page_number == 50  # nach der Fortsetzung S. 49
    assert by_title["Salat"].photo_page_number is None  # Foto auf derselben Seite

    raw = [
        analysis("dish_photo", None),  # S. 10
        analysis("recipe", 11, ["A"], ["x"]),
        analysis("dish_photo", None),  # S. 14
        analysis("recipe", 15, ["B"], ["y"]),
    ]
    _, _, result = build(raw)
    assert result.missing_page_numbers == [12, 13]


def test_notes_from_text_and_photo_page():
    _, _, result = build()
    by_title = {r.title: r for r in result.recipes}
    assert [n["text"] for n in by_title["Zitronenkuchen"].notes] == ["[Herz]", "zu süß"]
    assert by_title["Zitronenkuchen"].verdict is None  # Bewertung setzt erst das Nachlesen in cli
    assert by_title["Gulasch"].notes == []


def test_ranges():
    assert review._ranges([34, 35, 40, 42, 43, 44]) == "34–35, 40, 42–44"
    assert review._ranges([]) == ""


def test_crop_box_aspect_and_bounds():
    left, top, right, bottom = crop.crop_box({"x0": 0.3, "y0": 0.5, "x1": 0.7, "y1": 0.7}, 1440, 1920)
    assert abs((right - left) / (bottom - top) - crop.ASPECT) < 0.01
    assert 0 <= left < right <= 1440 and 0 <= top < bottom <= 1920
    # Gericht am Rand: Box bleibt im Bild
    left, top, right, bottom = crop.crop_box({"x0": 0.0, "y0": 0.9, "x1": 0.5, "y1": 1.0}, 1440, 1920)
    assert left == 0 and bottom == 1920


def test_crop_stays_inside_printed_photo():
    photo = (0.2 * 1440, 0.1 * 1920, 0.9 * 1440, 0.9 * 1920)
    left, top, right, bottom = crop.crop_box({"x0": 0.25, "y0": 0.4, "x1": 0.85, "y1": 0.8}, 1440, 1920, photo)
    assert left >= 0.2 * 1440 and right <= 0.9 * 1440 + 1
    assert top >= 0.1 * 1920 and bottom <= 0.9 * 1920 + 1
    # Gericht + Rand ist breiter als das Foto: trotzdem 4:3, um die Mitte des Gerichts
    assert abs((right - left) / (bottom - top) - crop.ASPECT) < 0.01
    assert abs((top + bottom) / 2 - 0.6 * 1920) < 2


def test_note_and_verdict_output(tmp_path):
    pages, _, result = build()
    recipe = next(r for r in result.recipes if r.title == "Zitronenkuchen")
    recipe.notes = [
        {"text": "[Smiley] lecker", "kind": "rating", "verdict": "good", "person": "P"},
        {"text": "halbe Zuckermenge", "kind": "ingredients", "verdict": None, "person": None},
    ]
    recipe.verdict = group.verdict_tag(recipe.notes)
    (tmp_path / "notizen.html").write_text("alt")
    assert review.write_notes_html(result, {p.label: p for p in pages}, "Test", tmp_path / "notizen.html") == 0
    assert not (tmp_path / "notizen.html").exists()  # keine Hinweise: keine Seite, alte entfernt
    review.write_csv(result, tmp_path / "recipes.csv")
    csv_text = (tmp_path / "recipes.csv").read_text()
    assert ",lecker,Bewertung (P): [Smiley] lecker | Zutaten: halbe Zuckermenge" in csv_text


def test_verdict_tag():
    def rating(verdict, person=None):
        return {"text": "", "kind": "rating", "verdict": verdict, "person": person}

    assert group.verdict_tag([]) is None
    assert group.verdict_tag([rating("good")]) == "lecker"
    assert group.verdict_tag([rating("bad", "P"), rating("bad", "K")]) == "nicht unser Geschmack"
    assert group.verdict_tag([rating("good", "P"), rating("bad", "K")]) == "umstritten"
    assert group.verdict_tag([{"text": "x", "kind": "steps", "verdict": None, "person": None}]) is None


def test_crop_is_always_landscape():
    # runde Schale, fast so hoch wie das gedruckte Foto: 4:3, oben und unten gleich viel gekürzt
    # (Nutzerwunsch - Mealie zeigt quer und schnitte ein Hochformat sonst selbst zu)
    dish = {"x0": 0.2, "y0": 0.26, "x1": 0.85, "y1": 0.84}
    photo = (0.17 * 1440, 0.14 * 1920, 0.87 * 1440, 0.96 * 1920)
    left, top, right, bottom = crop.crop_box(dish, 1440, 1920, photo)
    assert abs((right - left) / (bottom - top) - crop.ASPECT) < 0.01
    assert left <= 0.2 * 1440 and right >= 0.85 * 1440  # in der Breite passt das Gericht
    assert abs((top - 0.26 * 1920) - (0.84 * 1920 - bottom)) < 2  # gleichmäßig gekürzt


def test_photo_bounds_stop_at_paper_and_sticky_note():
    import numpy as np

    page = np.full((600, 450, 3), (238, 236, 232), np.uint8)  # weißes Papier
    page[60:560, 50:400] = (205, 205, 205)  # graues gedrucktes Foto
    page[60:200, 120:300] = (240, 225, 120)  # Post-it oben im Foto
    rng = np.random.default_rng(1)
    page[260:480, 120:330] = rng.integers(40, 200, (220, 210, 3))  # Gericht: unruhig wie echtes Essen
    dish = {"x0": 120 / 450, "y0": 260 / 600, "x1": 330 / 450, "y1": 480 / 600}
    left, top, right, bottom = crop.photo_bounds(page, dish)
    assert 50 <= left <= 60 and 390 <= right <= 400  # Fotokante, nicht Papier
    assert 200 <= top <= 215  # Unterkante des Post-its (plus Sicherheitsabstand)
    assert 550 <= bottom <= 560


def test_printed_servings():
    _, _, result = build()
    by_title = {r.title: r.servings for r in result.recipes}
    assert by_title == {"Linsensuppe": 4, "Zitronenkuchen": None, "Gulasch": 6, "Salat": None}


def test_illegible_text_page_is_flagged():
    raw = list(RAW)
    raw[2] = {**raw[2], "text_legible": False}  # P003 Linsensuppe verwackelt
    _, _, result = build(raw)
    soup = next(r for r in result.recipes if r.title == "Linsensuppe")
    assert soup.status == "check" and "P003 unscharf" in soup.reasons[0]
    assert all(r.status == "ok" for r in result.recipes if r.title != "Linsensuppe")


def _book_page(rng):
    """Seite mit schräg fotografiertem Foto: rechte Kante x = 400 - y/20, dahinter Papier im
    Schatten des Buchfalzes (kaum heller als der Fotohintergrund), dann helles Papier."""
    import numpy as np

    page = np.full((600, 480, 3), 200, np.uint8)
    xs = np.arange(480)[None, :]
    edge = (400 - np.arange(600) / 20)[:, None]
    page[(xs >= edge) & (xs < edge + 30)] = 186  # Schatten am Falz
    page[(xs < edge) & (xs >= 40)] = 175  # gedrucktes Foto (Hintergrund)
    page[:40], page[560:] = 200, 200
    page[250:450, 150:360] = rng.integers(40, 200, (200, 210, 3))  # Gericht
    return page


def test_crop_follows_slanted_edge_into_shaded_gutter():
    import numpy as np

    page = _book_page(np.random.default_rng(2))
    # Rahmen des Bildmodells reicht etwas übers Foto hinaus (rechts bis 380, Kante dort bei ~366-378)
    dish = {"x0": 150 / 480, "y0": 250 / 600, "x1": 380 / 480, "y1": 450 / 600}
    left, top, right, bottom = crop.fitted_box(page, dish)
    assert right <= 400 - bottom / 20  # an der engsten Stelle der schrägen Kante, kein Papier im Bild
    assert right >= 400 - bottom / 20 - 12  # aber auch nicht unnötig weit innen
    assert left <= 150  # links ist Platz: Gericht ganz
    assert abs((right - left) / (bottom - top) - crop.ASPECT) < 0.01


def test_plate_rim_is_no_photo_edge():
    import numpy as np

    page = _book_page(np.random.default_rng(3))
    yy, xx = np.mgrid[:600, :480]
    plate = ((xx - 250) / 150) ** 2 + ((yy - 350) / 130) ** 2 <= 1
    page[plate & (page[:, :, 0] == 175)] = 235  # weißer Teller, heller Bogen ums Gericht
    dish = {"x0": 150 / 480, "y0": 250 / 600, "x1": 360 / 480, "y1": 450 / 600}
    edges = crop.photo_edges(page, dish)
    (right, _, _), *_ = edges["right"]
    assert abs(right(300) - (400 - 300 / 20)) <= 3  # Fotokante, nicht der Tellerrand


def test_enhance_neutralizes_yellow_room_light():
    import numpy as np
    from PIL import Image

    page = np.full((100, 100, 3), (200, 186, 160), np.uint8)  # Papier unter Raumlicht (gemessen)
    page[30:70, 30:70] = (160, 149, 128)  # neutralgraues Foto unter demselben Licht
    out = np.asarray(crop.enhance(Image.fromarray(page[30:70, 30:70]), page)).astype(int)
    red, green, blue = out[20, 20]
    assert max(red, green, blue) - min(red, green, blue) <= 6  # wieder neutralgrau
    assert out.mean() > 160  # heller als vorher


def test_yellow_sauce_and_wooden_table_are_no_sticky_notes():
    import numpy as np

    page = _book_page(np.random.default_rng(4))
    page[300:400, 300:350] = (225, 200, 90)  # glatte gelbe Soße im Gericht, heller Teller davor
    page[:, 440:] = (190, 150, 90)  # gelblicher Holztisch hinter dem Papier
    dish = {"x0": 150 / 480, "y0": 250 / 600, "x1": 360 / 480, "y1": 450 / 600}
    edges = crop.photo_edges(page, dish)
    assert len(edges["right"]) == 1  # nur die Fotokante, kein Post-it-Stück


def test_retaken_page_takes_the_place_of_the_blurry_one():
    raw = list(RAW)
    raw[2] = {**raw[2], "text_legible": False}  # P003 Linsensuppe verwackelt
    raw.append(analysis("recipe", 45, ["Linsensuppe"], ["Linsen"], servings=4))  # P012 später neu fotografiert
    _, _, result = build(raw)
    soup = next(r for r in result.recipes if r.title == "Linsensuppe")
    assert soup.text_pages == ["P012"] and soup.status == "ok"
    assert soup.photo_page == "P002"  # Foto wie vorher, obwohl die neue Aufnahme am Ende liegt
    assert result.recipes[0].title == "Linsensuppe"  # Reihenfolge (und IDs) bleiben
    assert result.duplicates["P003"] == "P012"


def test_retake_without_readable_page_number_matches_by_title():
    raw = list(RAW)
    raw[2] = {**raw[2], "printed_page_number": None, "text_legible": False}  # Seitenzahl unlesbar
    raw.append(analysis("recipe", 45, ["Linsensuppe"], ["Linsen"], servings=4))
    _, _, result = build(raw)
    assert [r.title for r in result.recipes].count("Linsensuppe") == 1
    assert result.duplicates["P003"] == "P012"
    soup = next(r for r in result.recipes if r.title == "Linsensuppe")
    assert soup.photo_page == "P002" and soup.status == "ok"


def test_burst_shots_count_once():
    raw = list(RAW)
    raw.insert(2, analysis("dish_photo", None))  # P003: Doppelauslösung von P002 (Linsensuppe)
    raw.insert(4, analysis("recipe", 43, ["Linsensuppe"], ["Linsen"]))  # P005: Seitenzahl falsch gelesen
    pages = [
        group.Page(f"P{i + 1:03d}", f"id{i}", f"2026-01-01T00:{i:02d}:00.000Z", f"p{i}.jpg", a)
        for i, a in enumerate(raw)
    ]
    pages[2].taken_at = pages[1].taken_at[:19] + ".500Z"
    pages[4].taken_at = pages[3].taken_at
    result = group.build(pages, FakeVision(), {p.label: Path(p.preview) for p in pages})
    assert [r.title for r in result.recipes].count("Linsensuppe") == 1
    assert result.duplicates["P002"] == "P003" and result.duplicates["P004"] == "P005"
    assert not result.unassigned_photos or all(u["page"] != "P002" for u in result.unassigned_photos)


def test_crop_is_reused_until_inputs_change(tmp_path, monkeypatch):
    from PIL import Image

    source = tmp_path / "page.jpg"
    Image.new("RGB", (160, 120), (200, 180, 160)).save(source)
    calls = []
    real = crop.fitted_box
    monkeypatch.setattr(crop, "fitted_box", lambda *a: calls.append(1) or real(*a))
    dish = {"x0": 0.2, "y0": 0.2, "x1": 0.8, "y1": 0.8}
    target = tmp_path / "crops" / "a.jpg"
    crop.crop_dish(source, dish, target)
    crop.crop_dish(source, dish, target)
    assert len(calls) == 1  # zweiter Aufruf aus dem Cache
    crop.crop_dish(source, {**dish, "x1": 0.7}, target)
    assert len(calls) == 2  # anderer Gerichtsrahmen: neu
    Image.new("RGB", (160, 120), (90, 90, 90)).save(source)
    crop.crop_dish(source, {**dish, "x1": 0.7}, target)
    assert len(calls) == 3  # anderes Seitenfoto: neu


def test_review_shows_corrections_from_csv(tmp_path):
    pages, _, result = build()
    by_label = {p.label: p for p in pages}
    review.write_csv(result, tmp_path / "recipes.csv")
    rows = list(csv.DictReader((tmp_path / "recipes.csv").open(newline="")))
    cake = next(r for r in rows if r["title"] == "Zitronenkuchen")
    salad = next(r for r in rows if r["title"] == "Salat")
    cake.update(status="skip", verdict="umstritten", notes="Zutaten (P): halbe Zuckermenge")
    salad.update(photo_page="P011", servings="3")
    soup = next(r for r in rows if r["title"] == "Linsensuppe")
    soup.update(status="check", reasons="Foto unsicher")  # eine Entscheidung, damit es eine Seite gibt
    with (tmp_path / "recipes.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=review.CSV_FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    assert review.apply_corrections(result, tmp_path / "recipes.csv", by_label) == []
    review.write_html(result, by_label, "Test", tmp_path / "review.html")
    page = (tmp_path / "review.html").read_text()
    assert "<td>ausgelassen</td>" in page
    cake_recipe = next(r for r in result.recipes if r.title == "Zitronenkuchen")
    assert (cake_recipe.status, cake_recipe.verdict) == ("skip", "umstritten")
    assert review._note_line(cake_recipe.notes[0]) == "Zutaten (P): halbe Zuckermenge"
    salad_recipe = next(r for r in result.recipes if r.title == "Salat")
    assert (salad_recipe.photo_page, salad_recipe.photo_method, salad_recipe.servings) == ("P011", "manual", 3)


def test_review_ignores_corrections_for_other_recipe(tmp_path):
    pages, _, result = build()
    review.write_csv(result, tmp_path / "recipes.csv")
    # nach neuem group steht unter derselben ID ein anderes Rezept (andere Seiten)
    text = (tmp_path / "recipes.csv").read_text().replace("Gulasch,48,6,P007 P008", "Gulasch alt,48,6,P099")
    (tmp_path / "recipes.csv").write_text(text)
    gulasch = next(r for r in result.recipes if r.title == "Gulasch")
    gulasch.status = "check"
    warnings = review.apply_corrections(result, tmp_path / "recipes.csv", {p.label: p for p in pages})
    assert len(warnings) == 1 and "Gulasch alt" in warnings[0]
    assert gulasch.status == "check"


def test_note_hints_flag_typical_misreadings():
    notes = [
        {"kind": "rating", "text": "1 [Smiley]"},
        {"kind": "ingredients", "text": "Hlg. Mengenangaben eher für 4 Portionen"},
        {"kind": "ingredients", "text": "Evtl. mehr Salz; Raclette → [unleserlich]"},
    ]
    hints = review.note_hints(notes, None)
    assert "unleserliche Stelle – am Foto ergänzen" in hints
    assert "nennt 4 Personen – Portionen auf 4 setzen?" in hints
    assert "Abkürzung „Hlg.“ – richtig gelesen?" in hints  # „Evtl.“ ist bekannt
    assert "Zahl vor einem Symbol – vielleicht nur ein Strich?" in hints
    assert review.note_hints([{"kind": "other", "text": "Menge f. 4 Personen"}], 4) == []  # schon gesetzt
    assert review.note_hints([{"kind": "rating", "text": "[Smiley] lecker"}], None) == []


def test_notes_page_shows_notes_as_in_mealie(tmp_path):
    pages, _, result = build()
    cake = next(r for r in result.recipes if r.title == "Zitronenkuchen")
    cake.notes = [
        {"kind": "rating", "text": "[Smiley]", "verdict": "good", "person": None},
        {"kind": "ingredients", "text": "Menge f. 4 Personen", "verdict": None, "person": None},
        {"kind": "ingredients", "text": "weniger Zucker", "verdict": None, "person": None},
    ]
    by_label = {p.label: p for p in pages}
    flagged = review.write_notes_html(result, by_label, "Test", tmp_path / "notizen.html")
    page = (tmp_path / "notizen.html").read_text()
    assert flagged == 1
    # Notizen als Textfeld, eine pro Zeile, so wie sie in recipes.csv stehen
    assert "Zutaten: Menge f. 4 Personen\nZutaten: weniger Zucker</textarea>" in page
    assert "Portionen auf 4 setzen<span class='tag'>Empfehlung" in page
    assert "notizen-freigabe.csv" in page
    # gedruckte Portionen haben Vorrang: Empfehlung „so lassen“
    cake.servings = 6
    review.write_notes_html(result, by_label, "Test", tmp_path / "notizen.html")
    page = (tmp_path / "notizen.html").read_text()
    assert "So lassen: 6 (gedruckt bzw. eingetragen, hat Vorrang)<span class='tag'>Empfehlung" in page
    cake.servings = None
    # Standard des Buchs ist 4: kein Fehlalarm, keine Seite
    assert review.write_notes_html(result, by_label, "Test", tmp_path / "notizen.html", 4) == 0


def test_note_decisions_update_recipes_csv(tmp_path):
    _, _, result = build()
    target = tmp_path / "recipes.csv"
    review.write_csv(result, target)
    cake = next(r.id for r in result.recipes if r.title == "Zitronenkuchen")
    decisions = tmp_path / "notizen-freigabe.csv"
    decisions.write_text(
        f'recipe_id,servings,notes\n{cake},4,"Bewertung: [Smiley] lecker\n\nZutaten: halbe Zuckermenge"\n'
    )
    log = review.apply_note_decisions(target, decisions)
    row = next(r for r in csv.DictReader(target.open()) if r["recipe_id"] == cake)
    assert row["servings"] == "4" and row["notes"] == "Bewertung: [Smiley] lecker | Zutaten: halbe Zuckermenge"
    assert row["reasons"].endswith(review.NOTES_CHECKED)
    assert log[0].endswith("Portionen 4, Notizen korrigiert")
    review.apply_note_decisions(target, decisions)  # zweimal: Vermerk nur einmal
    row = next(r for r in csv.DictReader(target.open()) if r["recipe_id"] == cake)
    assert row["reasons"].count(review.NOTES_CHECKED) == 1


def _dish(number=None, title=None, x=0.0):
    return {"number": number, "title": title, "bbox": {"x0": x, "y0": 0.1, "x1": x + 0.2, "y1": 0.3}}


def _numbered(page_type, number, titles, numbers, dishes=()):
    a = analysis(page_type, number, titles, ["Tomate"])
    a.update(recipe_numbers=list(numbers), dishes=list(dishes))
    return a


def test_numbered_collection_page_shares_photo_with_own_plates():
    # Sammelseite (Simple & Clever Cooking): 3 nummerierte Rezepte, danach eine Bildseite mit
    # allen Tellern, Nummern in anderer Reihenfolge; Teller 3 fehlt auf dem Foto. Ohne
    # Bildbeschreibung entscheidet das Modell.
    photo = _numbered("dish_photo", None, [], [], [_dish(2, x=0.1), _dish(1, x=0.5), _dish(4, x=0.7)])
    photo["key_ingredients"] = []
    raw = [
        _numbered("recipe", 10, ["Tomatensalat", "Tomate-Mozzarella", "Grüne Tomaten"], [1, 2, 3]),
        photo,
        analysis("recipe", 12, ["Kartoffeln"], ["Kartoffel"]),
        analysis("dish_photo", None),
    ]
    _, vision, result = build(raw)
    r1, r2, r3, potato = result.recipes
    assert [r.number for r in result.recipes] == [1, 2, 3, None]
    assert {r.photo_page for r in (r1, r2, r3)} == {"P002"}
    assert (r1.dish, r2.dish, r3.dish) == (2, 1, None)
    assert r1.status == r2.status == "ok"  # nummeriert: kein "mehrere Rezepte auf einer Seite"
    assert r3.status == "check" and "eigener Teller nicht gefunden" in r3.reasons[0]
    assert potato.photo_page == "P004"  # Sammelseite ist vergeben, nicht mehr Kandidat
    assert vision.calls[0] == ["1. Tomatensalat / 2. Tomate-Mozzarella / 3. Grüne Tomaten"]


def test_two_recipes_with_photo_on_one_page_get_plate_by_title():
    raw = [
        _numbered(
            "recipe_with_photo",
            20,
            ["Tomaten-Sauce", "Tomatenwürfel"],
            [None, None],
            [_dish(title="TOMATENWÜRFEL", x=0.5), _dish(title="Tomaten-Sauce", x=0.1)],
        )
    ]
    _, _, result = build(raw)
    assert [(r.photo_page, r.dish) for r in result.recipes] == [("P001", 2), ("P001", 1)]
    # ohne Nummern bleibt der Hinweis: der Import muss das richtige Rezept der Seite treffen
    assert all("mehrere Rezepte auf einer Seite" in r.reasons for r in result.recipes)


def test_single_dish_keeps_whole_photo():
    raw = [_numbered("recipe_with_photo", 30, ["Salat"], [None], [_dish(title="Salat")])]
    _, _, result = build(raw)
    assert result.recipes[0].dish is None and result.recipes[0].status == "ok"


def test_dish_box_and_crop_path(tmp_path):
    a = {"dish_bbox": {"x0": 0}, "dishes": [_dish(1), _dish(2, x=0.5)]}
    assert crop.dish_box(a, 2) == a["dishes"][1]["bbox"]
    assert crop.dish_box(a, None) == crop.dish_box(a, 7) == {"x0": 0}
    assert crop.crop_path(tmp_path, "id", 2) == tmp_path / "crops" / "id-2.jpg"
    assert crop.crop_path(tmp_path, "id", None) == tmp_path / "crops" / "id.jpg"


def test_numbered_photo_matched_by_description_before_model():
    # Echtfall Buch 4: Modell hielt Zucchini-Teller für Fenchel; die Bildbeschreibung der
    # Seitenanalyse ("Zucchinigerichte") passt nur zu einer Sammelseite und entscheidet
    zucchini = _numbered("recipe", 20, ["SNACK-ZUCCHINI", "ZUCCHINI-TATAR"], [1, 2])
    photo = _numbered("dish_photo", None, [], [], [_dish(1), _dish(2, x=0.5)])
    photo["dish_description"] = "Vier verschiedene Zucchinigerichte auf weißen Tellern"
    fennel = _numbered("recipe", 24, ["FENCHELSNACK-SALAT", "FENCHELSALAT MIT ZITRONE"], [1, 2])
    _, vision, result = build([zucchini, photo, fennel])
    assert [r.photo_page for r in result.recipes] == ["P002", "P002", None, None]
    assert {r.photo_method for r in result.recipes[:2]} == {"description"}
    assert vision.calls == []


def test_numbered_photo_with_generic_description_asks_model():
    a = _numbered("recipe", 26, ["BAYERISCHER KRAUTSALAT", "COLESLAW"], [1, 2])
    photo = _numbered("dish_photo", None, [], [], [_dish(1), _dish(2, x=0.5)])
    photo["dish_description"] = "Mehrere Portionen grüner Salat"
    b = _numbered("recipe", 28, ["KOHLRABI-SALAT", "KOHLRABI-CARPACCIO"], [1, 2])
    _, vision, _ = build([a, photo, b])
    assert len(vision.calls) == 1  # "Salat" steht in beiden Titeln: nicht eindeutig


def test_review_decisions_update_recipes_csv(tmp_path):
    _, _, result = build()
    target = tmp_path / "recipes.csv"
    review.write_csv(result, target)
    by_title = {r.title: r.id for r in result.recipes}
    decisions = tmp_path / "review-freigabe.csv"
    decisions.write_text(
        "recipe_id,status,photo_page,dish\n"
        f"{by_title['Linsensuppe']},ok,P002,\n"  # passt
        f"{by_title['Gulasch']},ok,P011,2\n"  # anderes Foto, eigener Teller
        f"{by_title['Salat']},skip,P010,\n"
    )
    log = review.apply_decisions(target, decisions)
    rows = {r["title"]: r for r in csv.DictReader(target.open())}
    assert rows["Linsensuppe"]["reasons"] == "" and log[0].endswith("passt")
    assert (rows["Gulasch"]["photo_page"], rows["Gulasch"]["dish"]) == ("P011", "2")
    assert rows["Gulasch"]["reasons"].endswith("Prüfseite: Foto P011, Teller 2")
    assert rows["Salat"]["status"] == "skip"


def test_review_page_has_click_choices(tmp_path):
    pages, _, result = build()
    by_label = {p.label: p for p in pages}
    soup = next(r for r in result.recipes if r.title == "Linsensuppe")
    soup.flag("Foto unsicher")
    soup.reasons.append("Empfehlung: passt - geprüft")
    review.write_html(result, by_label, "Testbuch", tmp_path / "review.html")
    page = (tmp_path / "review.html").read_text()
    assert "data-field='status' value='ok'" in page and "data-value='P002'" in page and "review-freigabe.csv" in page
    assert "<b>Frage:</b> Foto unsicher" in page and "<b>Meine Empfehlung:</b> passt - geprüft" in page


def test_review_page_separates_decisions_from_examples(tmp_path):
    pages, _, result = build()
    by_label = {p.label: p for p in pages}
    # nichts zu entscheiden: keine Seite (Nutzerwunsch 03.12.2026)
    assert review.write_html(result, by_label, "Testbuch", tmp_path / "review.html") == 0
    assert not (tmp_path / "review.html").exists()
    result.recipes[0].flag("Foto unsicher")
    review.write_html(result, by_label, "Testbuch", tmp_path / "review.html")
    page = (tmp_path / "review.html").read_text()
    assert "1 Rezept braucht" in page
    assert page.count("Beispiel · nichts zu tun") == len(review._examples(result.recipes)) >= 3


def test_dish_view_position():
    view = review._dish_view(
        group.Page("P1", "a", "t", "p.jpg", {}), {"x0": 0.5, "y0": 0.0, "x1": 1.0, "y1": 0.5}, (100, 100)
    )
    assert "background-size:200.0% 200.0%" in view and "background-position:100.0% 0.0%" in view


def test_review_shows_manual_rename_on_same_pages(tmp_path):
    pages, _, result = build()
    review.write_csv(result, tmp_path / "recipes.csv")
    text = (tmp_path / "recipes.csv").read_text().replace("Gulasch,48", "Ungarisches Gulasch,48")
    (tmp_path / "recipes.csv").write_text(text)
    assert review.apply_corrections(result, tmp_path / "recipes.csv", {p.label: p for p in pages}) == []
    assert any(r.title == "Ungarisches Gulasch" for r in result.recipes)


def test_review_drops_manually_assigned_photo_from_unassigned(tmp_path):
    pages, _, result = build()
    review.write_csv(result, tmp_path / "recipes.csv")
    text = (tmp_path / "recipes.csv").read_text().replace("P002", "P011", 1)  # Linsensuppe: Foto von Hand
    (tmp_path / "recipes.csv").write_text(text)
    review.apply_corrections(result, tmp_path / "recipes.csv", {p.label: p for p in pages})
    assert result.unassigned_photos == []


def test_batch_halts_only_on_many_findings():
    from kochbuch_import.cli import halt_limit

    assert halt_limit(None, 25) == 6  # Buch 4, Batch 1: 4 Kleinigkeiten hielten an
    assert halt_limit(None, 8) == 3
    assert halt_limit(2, 25) == 2


def test_reference_targets():
    targets = group.reference_targets
    assert targets("Abbildung siehe folgende Doppelseite (links)", 18) == [20]
    assert targets("Abbildung siehe folgende Doppelseite (rechts)", 19) == [21]
    assert targets("Abbildung siehe vorhergehende Doppelseite (rechts hinten)", 19) == [17]
    assert targets("Abbildung siehe folgende Doppelseite", 18) == [20, 21]
    assert targets("Abbildung siehe rechts, im Hintergrund: Tomatensalat (siehe Seite 48)", 30) == [31]
    assert targets("Abbildung siehe Seite 110-111 (im Hintergrund)", 30) == [110, 111]
    assert targets("Abbildung siehe Seite 63 (links)", 30) == [63]
    assert targets("Abbildung siehe oben", 30) == []
    assert targets("Abbildung siehe rechts", 31) == []  # die eigene Seite


def _with_reference(a, reference):
    return {**a, "photo_reference": reference}


def test_photo_reference_beats_model_and_time():
    raw = [
        _with_reference(analysis("recipe", 18, ["Eier"], ["Ei"]), "Abbildung siehe folgende Doppelseite (rechts)"),
        _with_reference(analysis("recipe", 19, ["Omelett"], ["Ei"]), "Abbildung siehe folgende Doppelseite (links)"),
        analysis("dish_photo", None),  # P003 = S. 20 -> Omelett
        analysis("dish_photo", None),  # P004 = S. 21 -> Eier
        analysis("recipe", 22, ["Frittata"], ["Ei"]),
        _with_reference(analysis("recipe", 23, ["Pilze"], ["Pilz"]), "Abbildung siehe Seite 99"),
    ]
    _, vision, result = build(raw)
    by_title = {r.title: r for r in result.recipes}
    assert (by_title["Omelett"].photo_page, by_title["Omelett"].photo_method) == ("P003", "reference")
    assert (by_title["Eier"].photo_page, by_title["Eier"].photo_page_number) == ("P004", 21)
    assert by_title["Eier"].status == "ok"
    assert vision.calls == []  # beide Fotos über den Hinweis vergeben, kein Modell nötig
    assert "Fotohinweis „Abbildung siehe Seite 99“: passende Bildseite nicht gefunden" in by_title["Pilze"].reasons


def test_page_number_ranges():
    raw = [
        analysis("dish_photo", None),  # P001: nur danach nummeriert -> 17
        analysis("recipe", 18, ["A"]),
        analysis("dish_photo", None),  # P003: 19 von beiden Seiten
        analysis("recipe", 20, ["B"]),
        analysis("dish_photo", None),  # P005: davor 21, danach 23 -> eine Seite fehlt dazwischen
        analysis("recipe", 24, ["C"]),
    ]
    pages = [group.Page(f"P{i + 1:03d}", f"id{i}", "", "", a) for i, a in enumerate(raw)]
    assert group.estimate_page_numbers(pages) == {
        "P001": (17, 17),
        "P002": (18, 18),
        "P003": (19, 19),
        "P004": (20, 20),
        "P005": (21, 23),
        "P006": (24, 24),
    }


def test_ambiguous_reference_confirms_model_choice():
    # S. 20 und 21 in einem Foto: zwei Bildseiten mit Bereich - Hinweis allein reicht nicht, das
    # Modell wählt, der Hinweis bestätigt die Wahl (kein Prüffall wegen Abstand).
    raw = [
        analysis("recipe", 18, ["A"], ["x"]),
        analysis("recipe", 19, ["B"], ["y"]),
        analysis("recipe", 20, ["C"], ["z"]),
        analysis("recipe", 21, ["D"], ["w"]),
        analysis("dish_photo", None),  # P005: 22-24
        analysis("dish_photo", None),  # P006: 23-25
        _with_reference(analysis("recipe", 26, ["Eintopf"], ["Bohne"]), "Abbildung siehe vorhergehende Doppelseite"),
    ]
    _, _, result = build(raw)
    eintopf = next(r for r in result.recipes if r.title == "Eintopf")
    assert eintopf.photo_method == "model"
    assert eintopf.photo_page in {"P005", "P006"}
    assert not any(r.startswith("Fotohinweis") for r in eintopf.reasons)


def test_numbered_photo_page_next_to_recipe_is_no_alarm():
    # Ottolenghi Comfort: Bildseiten tragen Seitenzahlen; eine fotografierte Bildseite neben dem
    # Rezept ist kein Grund zur Prüfung, nur zwei echte Textseiten als Nachbarn.
    raw = [
        analysis("dish_photo", 24),
        analysis("recipe", 25, ["Ei und Kresse"], ["Eier"]),
        analysis("recipe", 26, ["Shakshuka"], ["Eier"]),
        analysis("recipe", 27, ["Frittata"], ["Eier"]),
        analysis("dish_photo", 28),
    ]
    _, _, result = build(raw)
    by_title = {r.title: r for r in result.recipes}
    assert by_title["Ei und Kresse"].photo_page == "P001"
    assert by_title["Ei und Kresse"].status == "ok"
    assert by_title["Frittata"].status == "ok"
    shakshuka = by_title["Shakshuka"]
    assert shakshuka.photo_page is None or any("Nachbarseiten" in r for r in shakshuka.reasons)


def test_misread_page_numbers_are_fixed_from_neighbours():
    # Ottolenghi Comfort: blasse Eckzahl „22“ als „29“ gelesen; ohne Korrektur galt die Seite als
    # Neuaufnahme von S. 29 (Frittata) und das Rezept fehlte.
    raw = [
        analysis("recipe", 29, ["Dutch Baby"], ["Mehl"]),  # P001, eigentlich S. 22
        analysis("dish_photo", 23),
        analysis("dish_photo", 24),
        analysis("recipe", 25, ["Ei und Kresse"], ["Eier"]),
        analysis("recipe", 26, ["Shakshuka"], ["Eier"]),
        analysis("recipe", 246, ["Bananenbrot"], ["Banane"]),  # P006, eigentlich S. 27
        analysis("dish_photo", 28),
        analysis("recipe", 29, ["Frittata"], ["Eier"]),
        analysis("recipe", 30, ["Omelett"], ["Eier"]),
    ]
    _, _, result = build(raw)
    assert result.number_fixes == {"P001": [29, 22], "P006": [246, 27]}
    assert result.duplicates == {}
    by_title = {r.title: r for r in result.recipes}
    assert by_title["Dutch Baby"].page_number == 22
    assert by_title["Bananenbrot"].page_number == 27
    assert any("S. 29 gelesen" in r for r in by_title["Dutch Baby"].reasons)
    assert by_title["Frittata"].status == "ok"


def test_retaken_page_out_of_order_is_no_misread():
    # später neu fotografierte Seite: Zahl passt nicht in die Folge, ist aber richtig
    raw = [
        analysis("recipe", 10, ["Suppe"], ["Linsen"]),
        analysis("recipe", 11, ["Salat"], ["Gurke"]),
        analysis("recipe", 12, ["Kuchen"], ["Mehl"]),
        analysis("recipe", 13, ["Brot"], ["Mehl"]),
        analysis("recipe", 11, ["Salat"], ["Gurke"]),  # Neuaufnahme von S. 11
    ]
    _, _, result = build(raw)
    assert result.number_fixes == {}
    assert result.duplicates == {"P002": "P005"}


def test_same_number_different_title_is_no_retake():
    raw = [
        analysis("recipe", 40, ["Suppe"], ["Linsen"]),
        analysis("recipe", 41, ["Salat"], ["Gurke"]),
        analysis("recipe", 90, ["Kuchen"], ["Mehl"]),
        analysis("recipe", 91, ["Brot"], ["Mehl"]),
        analysis("recipe", 41, ["Pasta"], ["Nudeln"]),  # verlesen, Nachbarn ohne Zahl
    ]
    _, _, result = build(raw)
    assert {r.title for r in result.recipes} == {"Suppe", "Salat", "Kuchen", "Brot", "Pasta"}
