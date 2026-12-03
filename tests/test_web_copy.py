"""Offline-Tests für Dubletten Buch/Webseite: ersetzen und zurücksetzen (Fake-Mealie)."""

import copy
import json

from builders import make_pages, make_row, with_web_recipe

from kochbuch_import import importer, planning, web_copy


def _book_and_web(tmp_path):
    mealie, web = with_web_recipe()
    web.update(
        orgURL="https://example.org/linsen",
        categories=[{"id": "c1", "name": "Suppe"}],
        nutrition={"calories": "400"},
        servings=4,
    )
    mealie.ratings = {"id-linsensuppe": {"recipeId": "id-linsensuppe", "rating": 5.0, "isFavorite": True}}
    mealie.mealplans = [{"id": 1, "date": "2025-09-15", "entryType": "dinner", "recipeId": "id-linsensuppe"}]
    state = tmp_path / "imported.json"
    plan = planning.build_plan(make_row(title="Linsensuppe"), planning.Book("B", tmp_path, make_pages(tmp_path), {}))
    importer.run(mealie, [plan], state)  # übersehene Dublette: Buchfassung angelegt
    return mealie, state, plan


def test_replace_web_copy_keeps_book_version_and_takes_over_web_data(tmp_path):
    mealie, state, _ = _book_and_web(tmp_path)
    book = json.loads(state.read_text())["recipes"]["R001"]
    mealie.recipes[book]["name"] = "Linsensuppe (1)"
    log = web_copy.replace_web_copy(mealie, state, "R001", "linsensuppe", dry_run=True)
    assert "linsensuppe" in mealie.recipes
    plan_lines = [
        "  bleibt: Buchfassung rezept-1 - Name ohne Zähler: Linsensuppe",
        "  {} gelöscht (vorher gesichert): Linsensuppe (linsensuppe)",
        "  übernimmt Tags: Suppe",
        "  übernimmt Kategorien: Suppe",
        "  übernimmt Quell-Link: https://example.org/linsen",
        "  übernimmt Nährwerte: ja",
        "  übernimmt Notizen: Tipp: x",
        "  übernimmt deine Bewertung: 5 Sterne, Favorit",
        "  Essensplan umhängen: 2025-09-15 dinner",
        "  übernimmt Bild: ja (Buchfoto wird gesichert)",
        "  Zutaten nur online, entfallen (0): -",
        "  Portionen Buch/online: -/4",
    ]
    assert log == ["R001 Linsensuppe (1)"] + [line.format("würde") for line in plan_lines]
    log = web_copy.replace_web_copy(mealie, state, "R001", "linsensuppe")
    assert log == ["R001 Linsensuppe (1)"] + [line.format("wird") for line in plan_lines] + [
        "  umbenannt: Linsensuppe (rezept-1)",
        "  erledigt (Sicherung in dubletten-backup.json)",
    ]
    assert "linsensuppe" not in mealie.recipes
    kept = mealie.recipes[book]
    assert {"Suppe", "lecker", "Buch: B"} <= set(kept["tags"])
    assert kept["orgURL"] == "https://example.org/linsen" and kept["categories"][0]["name"] == "Suppe"
    assert kept["nutrition"] == {"calories": "400"} and {"title": "Tipp", "text": "x"} in kept["notes"]
    assert kept["name"] == "Linsensuppe"
    assert mealie.ratings[f"id-{book}"]["isFavorite"] and mealie.mealplans[0]["recipeId"] == f"id-{book}"
    backup = json.loads((tmp_path / "dubletten-backup.json").read_text())["linsensuppe"]
    assert backup["recipe"]["name"] == "Linsensuppe" and backup["rating"]["rating"] == 5.0
    assert (tmp_path / "dubletten-backup-linsensuppe.webp").read_bytes() == b"altes-bild"
    assert kept["photo"] == tmp_path / "dubletten-backup-linsensuppe.webp"  # Web-Bild wird Hauptbild
    assert (tmp_path / f"dubletten-backup-{book}-buchfoto.webp").exists()
    assert "schon übernommen" in web_copy.replace_web_copy(mealie, state, "R001", "linsensuppe")[0]
    assert json.loads(state.read_text())["replaced"]["R001"]["slug"] == "linsensuppe"
    log = importer.rollback(mealie, state, None, force=True, dry_run=True)
    assert any("ACHTUNG ersetzt die gelöschte Web-Fassung" in line for line in log)


def test_unmerge_restores_web_version_so_book_version_can_be_created(tmp_path):
    mealie, web = with_web_recipe()
    original = copy.deepcopy(web)
    state = tmp_path / "imported.json"
    plan = planning.build_plan(make_row(title="Linsensuppe"), planning.Book("B", tmp_path, make_pages(tmp_path), {}))
    importer.run(mealie, [plan], state, merge_existing=True)  # beim Import erkannt: nur ergänzt
    assert "Buch: B" in web["tags"]
    web_copy.unmerge(mealie, state, "R001")
    assert web == original and "R001" not in json.loads(state.read_text())["merged"]
    assert importer.run(mealie, [plan], state) == ["rezept-1"]
