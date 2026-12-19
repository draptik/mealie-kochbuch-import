"""Offline-Tests für sync: Notizen, Portionen, Foto und Buchdaten nachtragen (Fake-Mealie)."""

import copy
import json

from builders import CHAPTERS, make_pages, make_row, synced_recipe, with_web_recipe

from kochbuch_import import importer, planning, sync


def test_sync_replaces_only_our_notes_and_sets_servings(tmp_path):
    mealie, state, plan = synced_recipe(
        tmp_path, notes="Zubereitung: länger köcheln | Zubereitung: mehr Salz", servings="4"
    )
    before = copy.deepcopy(mealie.recipes["rezept-1"])
    log = sync.sync(mealie, state, [plan], None, dry_run=True)
    assert mealie.recipes["rezept-1"] == before and "R001 rezept-1: würde geändert" in log
    assert "  Portionen: 4" in log

    sync.sync(mealie, state, [plan], None)
    recipe = mealie.recipes["rezept-1"]
    assert recipe["notes"] == [
        {"title": "", "text": "Infokasten aus dem Buch"},  # Mealies eigene Notiz bleibt
        {"title": "Quelle", "text": "B, S. 45"},
        {"title": "Zubereitung", "text": "- länger köcheln\n- mehr Salz"},
    ]
    assert recipe["servings"] == 4 and recipe["photo"] == tmp_path / "crops/a1.jpg"  # Foto nur mit photo=True
    backup = json.loads((tmp_path / "sync-backup.json").read_text())
    assert backup[0]["notes"] == before["notes"] and backup[0]["servings"] is None
    assert sync.sync(mealie, state, [plan], None) == ["R001 rezept-1: passt"]  # zweiter Lauf: nichts mehr


def test_sync_skips_recipe_without_our_source_note(tmp_path):
    mealie, state, plan = synced_recipe(tmp_path, notes="Zubereitung: anders")
    recipe = mealie.recipes["rezept-1"]
    recipe["notes"] = [n for n in recipe["notes"] if n["title"] != "Quelle"]  # von Hand geändert
    before = copy.deepcopy(recipe)
    assert "keine Notiz 'Quelle'" in sync.sync(mealie, state, [plan], None)[0]
    assert mealie.recipes["rezept-1"] == before and not (tmp_path / "sync-backup.json").exists()


def test_sync_reports_recipe_deleted_in_mealie(tmp_path):
    mealie, state, plan = synced_recipe(tmp_path)
    del mealie.recipes["rezept-1"]
    assert sync.sync(mealie, state, [plan], None) == ["R001 rezept-1: nicht mehr in Mealie"]


def test_sync_photo_backs_up_old_image(tmp_path):
    mealie, state, plan = synced_recipe(tmp_path, photo_page="P003")
    sync.sync(mealie, state, [plan], {"R001"}, photo=True)
    assert mealie.recipes["rezept-1"]["photo"] == tmp_path / "previews/a3.jpg"
    backup = json.loads((tmp_path / "sync-backup.json").read_text())
    assert (tmp_path / backup[0]["image"]).read_bytes() == b"altes-bild"


def test_sync_leaves_checked_recipes_alone(tmp_path):
    mealie, state, plan = synced_recipe(tmp_path, notes="Zubereitung: anders")
    mealie.recipes["rezept-1"]["tags"].remove("ungeprüft")
    before = copy.deepcopy(mealie.recipes["rezept-1"])
    assert "geprüft" in sync.sync(mealie, state, [plan], None)[0]
    assert mealie.recipes["rezept-1"] == before
    sync.sync(mealie, state, [plan], None, force=True)
    assert mealie.recipes["rezept-1"]["notes"][-1] == {"title": "Zubereitung", "text": "anders"}


def test_sync_chapter_only_also_for_checked_recipes(tmp_path):
    mealie, state, _ = synced_recipe(tmp_path)
    mealie.recipes["rezept-1"]["tags"].remove("ungeprüft")  # Buch abgeschlossen
    notes = copy.deepcopy(mealie.recipes["rezept-1"]["notes"])
    plan = planning.build_plan(
        make_row(notes="Zubereitung: anders"), planning.Book("B", tmp_path, make_pages(tmp_path), {}, chapters=CHAPTERS)
    )

    log = sync.sync(mealie, state, [plan], None, book_only=True, dry_run=True)
    assert log == ["R001 rezept-1: würde geändert", "  + Tag Kapitel: Snacks, Salate, Starter"]
    assert "Kapitel: Snacks, Salate, Starter" not in mealie.recipes["rezept-1"]["tags"]

    sync.sync(mealie, state, [plan], None, book_only=True)
    recipe = mealie.recipes["rezept-1"]
    assert recipe["tags"] == ["Buch: B", "lecker", "Kapitel: Snacks, Salate, Starter"]
    assert recipe["notes"] == notes  # Notizen bleiben trotz anderer Notiz in recipes.csv
    assert "Kapitel: Snacks, Salate, Starter" in json.loads(state.read_text())["created_tags"]
    backup = json.loads((tmp_path / "sync-backup.json").read_text())
    assert [t["name"] for t in backup[0]["tags"]] == ["Buch: B", "lecker"]
    assert sync.sync(mealie, state, [plan], None, book_only=True) == ["R001 rezept-1: passt"]

    # Kapitel in chapters.csv korrigiert: alter Kapitel-Tag geht, neuer kommt
    moved = planning.build_plan(
        make_row(page="80"), planning.Book("B", tmp_path, make_pages(tmp_path), {}, chapters=CHAPTERS)
    )
    sync.sync(mealie, state, [moved], None, book_only=True)
    assert recipe["tags"] == ["Buch: B", "lecker", "Kapitel: Sushi & Rice Dishes"]


def test_sync_without_chapters_leaves_chapter_tags(tmp_path):
    mealie, state, plan = synced_recipe(tmp_path)
    mealie.tags["Kapitel: von Hand"] = "id-hand"
    mealie.recipes["rezept-1"]["tags"].append("Kapitel: von Hand")
    assert sync.sync(mealie, state, [plan], None) == ["R001 rezept-1: passt"]
    assert "keine Buchdaten" in sync.sync(mealie, state, [plan], None, book_only=True)[0]
    assert "Kapitel: von Hand" in mealie.recipes["rezept-1"]["tags"]


def test_sync_adds_chapter_tag_with_notes(tmp_path):
    mealie, state, _ = synced_recipe(tmp_path)
    plan = planning.build_plan(
        make_row(servings="4"), planning.Book("B", tmp_path, make_pages(tmp_path), {}, chapters=CHAPTERS)
    )
    log = sync.sync(mealie, state, [plan], None)
    assert "  + Tag Kapitel: Snacks, Salate, Starter" in log and "  Portionen: 4" in log
    assert mealie.recipes["rezept-1"]["tags"][-1] == "Kapitel: Snacks, Salate, Starter"


def test_sync_chapter_on_merged_duplicate_keeps_exact_rollback(tmp_path):
    mealie, web = with_web_recipe()
    original = copy.deepcopy(web)
    state = tmp_path / "imported.json"
    importer.run(
        mealie,
        [planning.build_plan(make_row(title="Linsensuppe"), planning.Book("B", tmp_path, make_pages(tmp_path), {}))],
        state,
        merge_existing=True,
    )

    plan = planning.build_plan(
        make_row(title="Linsensuppe"), planning.Book("B", tmp_path, make_pages(tmp_path), {}, chapters=CHAPTERS)
    )
    sync.sync(mealie, state, [plan], None, book_only=True)
    assert web["tags"][-1] == "Kapitel: Snacks, Salate, Starter"

    log = importer.rollback(mealie, state, None, force=False, dry_run=False)  # ohne force: gilt als unsere Ergänzung
    assert web == original
    assert "Kapitel: Snacks, Salate, Starter" not in mealie.tags
    assert log[-1].startswith("Ausgangszustand vollständig wiederhergestellt")


def test_sync_book_data_sets_author_and_description_with_backup(tmp_path):
    mealie, state, _ = synced_recipe(tmp_path)
    recipe = mealie.recipes["rezept-1"]
    recipe["tags"].remove("ungeprüft")  # geprüft: Buchdaten gehen trotzdem
    recipe["description"] = "Von der KI ausgedacht."
    plan = planning.build_plan(
        make_row(),
        planning.Book(
            "B",
            tmp_path,
            make_pages(tmp_path),
            {},
            authors=["Stevan Paul"],
            descriptions={"R001": "Curry gehört in ..."},
        ),
    )
    assert sync.sync(mealie, state, [plan], None, book_only=True, dry_run=True) == [
        "R001 rezept-1: würde geändert",
        "  + Tag Autor: Stevan Paul",
        "  Beschreibung: Von der KI ausgedacht. -> Curry gehört in ...",
    ]
    assert sync.sync(mealie, state, [plan], None) == [
        "R001 rezept-1: bleibt (geprüft - Tag 'ungeprüft' entfernt; --force ändert)"
    ]
    sync.sync(mealie, state, [plan], None, book_only=True)
    assert recipe["description"] == "Curry gehört in ..."
    assert recipe["tags"][-1] == "Autor: Stevan Paul"
    backup = json.loads((tmp_path / "sync-backup.json").read_text())
    assert backup[-1]["description"] == "Von der KI ausgedacht."
    assert sync.sync(mealie, state, [plan], None, book_only=True) == ["R001 rezept-1: passt"]


def test_sync_book_data_on_merged_duplicate_keeps_its_description(tmp_path):
    mealie, web = with_web_recipe()
    web["description"] = "Fremder Text"
    state = tmp_path / "imported.json"
    importer.run(
        mealie,
        [planning.build_plan(make_row(title="Linsensuppe"), planning.Book("B", tmp_path, make_pages(tmp_path), {}))],
        state,
        merge_existing=True,
    )
    plan = planning.build_plan(
        make_row(title="Linsensuppe"),
        planning.Book("B", tmp_path, make_pages(tmp_path), {}, authors=["A"], descriptions={"R001": "Buch"}),
    )
    sync.sync(mealie, state, [plan], None, book_only=True)
    assert web["description"] == "Fremder Text" and web["tags"][-1] == "Autor: A"


def test_sync_keeps_chapter_and_author_tags_of_other_books(tmp_path):
    mealie, state, _ = synced_recipe(tmp_path)
    recipe = mealie.recipes["rezept-1"]
    for tag in ("Kapitel: Aus Buch 2", "Autor: Andere Autorin", "Kapitel: Sushi & Rice Dishes"):
        mealie.tags[tag] = f"id-{tag}"
        recipe["tags"].append(tag)
    plan = planning.build_plan(
        make_row(), planning.Book("B", tmp_path, make_pages(tmp_path), {}, chapters=CHAPTERS, authors=["Stevan Paul"])
    )
    log = sync.sync(mealie, state, [plan], None, book_only=True, foreign_chapters={"rezept-1": {"Kapitel: Aus Buch 2"}})
    assert "  - Tag Kapitel: Sushi & Rice Dishes" in log  # anderes Kapitel dieses Buchs: korrigiert
    assert "Kapitel: Aus Buch 2" in recipe["tags"] and "Autor: Andere Autorin" in recipe["tags"]
    assert {"Kapitel: Snacks, Salate, Starter", "Autor: Stevan Paul"} <= set(recipe["tags"])


def test_sync_removes_stray_chapter_of_other_book_from_own_recipe(tmp_path):
    mealie, state, _ = synced_recipe(tmp_path)
    recipe = mealie.recipes["rezept-1"]
    mealie.tags["Kapitel: 30 Minuten"] = "id-30"
    recipe["tags"].append("Kapitel: 30 Minuten")  # von Mealies KI beim Import gewählt
    plan = planning.build_plan(make_row(), planning.Book("B", tmp_path, make_pages(tmp_path), {}, chapters=CHAPTERS))
    log = sync.sync(mealie, state, [plan], None, book_only=True, foreign_chapters={})
    assert "  - Tag Kapitel: 30 Minuten" in log
    assert "Kapitel: 30 Minuten" not in recipe["tags"]


def test_sync_sets_yield_with_backup(tmp_path):
    mealie, state, plan = synced_recipe(tmp_path, notes="", servings="")
    plan.yield_quantity, plan.yield_text = 6, "Fladenbrote"
    log = sync.sync(mealie, state, [plan], None, dry_run=True)
    assert "  Ergibt: 6 Fladenbrote" in log
    sync.sync(mealie, state, [plan], None)
    assert mealie.recipes["rezept-1"]["yield"] == (6, "Fladenbrote")
    backup = json.loads((tmp_path / "sync-backup.json").read_text())
    assert (backup[0]["yield_quantity"], backup[0]["yield"]) == (0, "")
    assert sync.sync(mealie, state, [plan], None) == ["R001 rezept-1: passt"]


def test_sync_clears_servings_from_mealie_ai_when_yield_is_printed(tmp_path):
    mealie, state, plan = synced_recipe(tmp_path, notes="", servings="")
    plan.yield_quantity, plan.yield_text = 15, "Brownie-Cookies"
    sync.sync(mealie, state, [plan], None)
    mealie.recipes["rezept-1"]["servings"] = 15  # von Mealies KI gelesen
    log = sync.sync(mealie, state, [plan], None, dry_run=True)
    assert "  Portionen: 15 -> leer (Ergibt 15 Brownie-Cookies)" in log
    sync.sync(mealie, state, [plan], None)
    assert mealie.recipes["rezept-1"]["servings"] is None
    assert sync.sync(mealie, state, [plan], None) == ["R001 rezept-1: passt"]


def test_sync_moves_verdict_tag_with_backup(tmp_path):
    mealie, state, _ = synced_recipe(tmp_path)  # importiert mit Bewertung „lecker“
    plan = planning.build_plan(
        make_row(verdict="nicht unser Geschmack"), planning.Book("B", tmp_path, make_pages(tmp_path), {})
    )
    log = sync.sync(mealie, state, [plan], None, dry_run=True)
    assert "  + Tag nicht unser Geschmack" in log and "  - Tag lecker" in log
    sync.sync(mealie, state, [plan], None)
    tags = mealie.recipes["rezept-1"]["tags"]
    assert "nicht unser Geschmack" in tags and "lecker" not in tags
    backup = json.loads((tmp_path / "sync-backup.json").read_text())
    assert "lecker" in [t["name"] for t in backup[0]["tags"]]
    assert sync.sync(mealie, state, [plan], None) == ["R001 rezept-1: passt"]


def test_sync_removes_verdict_tag_when_note_moved_away(tmp_path):
    mealie, state, _ = synced_recipe(tmp_path)
    plan = planning.build_plan(make_row(verdict="", notes=""), planning.Book("B", tmp_path, make_pages(tmp_path), {}))
    sync.sync(mealie, state, [plan], None)
    assert "lecker" not in mealie.recipes["rezept-1"]["tags"]


def test_sync_book_only_leaves_verdict_tag(tmp_path):
    mealie, state, _ = synced_recipe(tmp_path)
    plan = planning.build_plan(make_row(verdict=""), planning.Book("B", tmp_path, make_pages(tmp_path), {}))
    sync.sync(mealie, state, [plan], None, book_only=True)
    assert "lecker" in mealie.recipes["rezept-1"]["tags"]  # nur Buchdaten; Bewertung ggf. von Hand gesetzt
