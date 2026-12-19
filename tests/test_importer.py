"""Offline-Tests für den Mealie-Import: Lauf, Rollback, refresh (Fake-Mealie, keine API-Aufrufe)."""

import copy
import json

import pytest
from builders import CHAPTERS, make_pages, make_row, synced_recipe, with_web_recipe
from fakes import FakeMealie

from kochbuch_import import importer, planning


def test_run_is_idempotent(tmp_path):
    plan = planning.build_plan(make_row(), planning.Book("B", tmp_path, make_pages(tmp_path), {}))
    mealie, state = FakeMealie(), tmp_path / "imported.json"
    assert importer.run(mealie, [plan], state) == ["rezept-1"]
    assert mealie.recipes["rezept-1"]["photo"] == tmp_path / "crops/a1.jpg"
    assert json.loads(state.read_text()) == {
        "recipes": {"R001": "rezept-1"},
        "created_tags": ["Buch: B", "ungeprüft", "lecker"],
        "created_foods": [{"id": "food-Mehl", "name": "Mehl"}],
        "created_units": [],
        "merged": {},
        "replaced": {},
    }
    first, second = mealie.recipes["rezept-1"]["ingredients"]
    assert (first["title"], first["quantity"], first["unit"]["name"], first["food"]["name"]) == (
        "Teig",
        300,
        "Gramm",
        "Mehl",
    )
    assert first["originalText"] == "300 g Mehl"
    assert (second["food"]["id"], second["unit"]) == ("food-Salz", None)  # vorhandenes Lebensmittel
    assert [step["title"] for step in mealie.recipes["rezept-1"]["steps"]] == ["", ""]  # ohne "Zubereitung"
    assert importer.run(mealie, [plan], state) == []  # schon da: nichts doppelt
    del mealie.recipes["rezept-1"]  # in Mealie gelöscht: wird neu angelegt
    assert importer.run(mealie, [plan], state) == ["rezept-2"]


def _two_imported(tmp_path, existing_tags=()):
    pages = make_pages(tmp_path)
    plans = [
        planning.build_plan(make_row(), planning.Book("B", tmp_path, pages, {})),
        planning.build_plan(make_row(recipe_id="R002", verdict=""), planning.Book("B", tmp_path, pages, {})),
    ]
    mealie, state = FakeMealie(existing_tags), tmp_path / "imported.json"
    importer.run(mealie, plans, state)
    return mealie, state


def test_rollback_dry_run_changes_nothing(tmp_path):
    mealie, state = _two_imported(tmp_path)
    before = state.read_text()
    log = importer.rollback(mealie, state, None, force=False, dry_run=True)
    assert len(mealie.recipes) == 2 and state.read_text() == before
    assert any("würde gelöscht" in line for line in log)


def test_rollback_keeps_checked_recipes_and_foreign_tags(tmp_path):
    # "lecker" gab es schon vor dem Import: darf nie gelöscht werden, auch wenn es leer wird
    mealie, state = _two_imported(tmp_path, existing_tags=["lecker"])
    mealie.recipes["rezept-2"]["tags"].remove("ungeprüft")  # jemand hat R002 geprüft
    importer.rollback(mealie, state, None, force=False, dry_run=False)
    assert list(mealie.recipes) == ["rezept-2"]
    assert json.loads(state.read_text())["recipes"] == {"R002": "rezept-2"}
    assert "lecker" in mealie.tags  # fremder Tag bleibt
    assert "Buch: B" in mealie.tags  # hängt noch an R002

    importer.rollback(mealie, state, None, force=True, dry_run=False)
    assert mealie.recipes == {}
    assert set(mealie.tags) == {"lecker"}  # eigene Tags weg, fremder bleibt
    state_now = json.loads(state.read_text())
    assert state_now["recipes"] == {} and state_now["created_tags"] == []


def test_rollback_only(tmp_path):
    mealie, state = _two_imported(tmp_path)
    importer.rollback(mealie, state, {"R002"}, force=False, dry_run=False)
    assert list(mealie.recipes) == ["rezept-1"]


def test_rollback_removes_only_unused_created_foods(tmp_path):
    mealie, state = _two_imported(tmp_path)
    assert set(mealie.foods) == {"Salz", "Mehl"}
    # ein fremdes Rezept verwendet inzwischen das neu angelegte "Mehl"
    mealie.recipes["fremd"] = {"tags": [], "ingredients": [{"food": {"id": "food-Mehl", "name": "Mehl"}}]}
    importer.rollback(mealie, state, {"R001", "R002"}, force=False, dry_run=False)
    assert "Mehl" in mealie.foods and "Salz" in mealie.foods
    assert json.loads(state.read_text())["created_foods"] == [{"id": "food-Mehl", "name": "Mehl"}]
    del mealie.recipes["fremd"]
    importer.rollback(mealie, state, None, force=False, dry_run=False)
    assert set(mealie.foods) == {"Salz"}  # vorhandenes Lebensmittel bleibt immer
    assert json.loads(state.read_text())["created_foods"] == []


def test_rollback_skips_food_deleted_by_hand(tmp_path):
    # Batch 8: "150 Kohlrabi" war von Hand gelöscht, der Rückbau brach mit 404 ab
    mealie, state = _two_imported(tmp_path)
    del mealie.foods["Mehl"]
    log = importer.rollback(mealie, state, None, force=False, dry_run=False)
    assert "Lebensmittel 'Mehl' war schon entfernt" in log
    assert json.loads(state.read_text())["created_foods"] == []


def test_source_lines_joins_parts_of_one_line():
    rows = [
        {"title": "Teig", "originalText": "300 g Mehl", "referenceId": "r1"},
        {"title": None, "originalText": "Salz, Pfeffer", "referenceId": "r2"},
        {"title": None, "originalText": "Salz, Pfeffer", "referenceId": None},
    ]
    assert importer.source_lines(rows) == [
        {"title": "Teig", "note": "300 g Mehl", "referenceId": "r1"},
        {"title": None, "note": "Salz, Pfeffer", "referenceId": "r2"},
    ]


def test_refresh_reparses_in_place_with_line_fix(tmp_path):
    # statt Rückbau + Neuimport: Zutaten neu zerlegen, Rezept bleibt (Druckfehler "150 Kohlrabi")
    mealie, state = _two_imported(tmp_path)
    fixes = {"R001": {"300 g Mehl": "300 Salz"}}
    log = importer.refresh(mealie, state, {"R001"}, fixes)
    assert log[0] == "R001 rezept-1: 1 Zeilen geändert"
    first = mealie.recipes["rezept-1"]["ingredients"][0]
    assert (first["title"], first["quantity"], first["food"]["name"], first["originalText"]) == (
        "Teig",
        300,
        "Salz",
        "300 g Mehl",  # Buchtext bleibt, die Korrektur gilt bei jedem refresh erneut
    )
    assert importer.refresh(mealie, state, {"R001"}, fixes)[0] == "R001 rezept-1: 0 Zeilen geändert"
    assert mealie.recipes["rezept-2"]["ingredients"][0]["food"]["name"] == "Mehl"  # nur R001
    backup = json.loads((tmp_path / "refresh-backup.json").read_text())
    assert backup[0]["recipe"] == "R001" and backup[0]["ingredients"][0]["food"]["name"] == "Mehl"
    # Mehl hängt noch an R002 und bleibt; ohne R002 wird es als unbenutzt entfernt
    assert "Mehl" in mealie.foods
    importer.refresh(mealie, state, {"R002"}, {"R002": {"300 g Mehl": "300 Salz"}})
    assert "Mehl" not in mealie.foods
    assert json.loads(state.read_text())["created_foods"] == []


def test_refresh_dry_run_creates_and_changes_nothing(tmp_path):
    mealie, state = _two_imported(tmp_path)
    before = copy.deepcopy(mealie.recipes)
    log = importer.refresh(mealie, state, {"R001"}, {"R001": {"Salz": "2 Zucker"}}, dry_run=True)
    assert "R001 rezept-1: 1 Zeilen würden geändert" in log
    assert "würde neue Lebensmittel anlegen: Zucker" in log
    assert mealie.recipes == before and "Zucker" not in mealie.foods
    assert not (tmp_path / "refresh-backup.json").exists()


def test_refresh_leaves_checked_recipes_alone(tmp_path):
    mealie, state = _two_imported(tmp_path)
    mealie.recipes["rezept-1"]["tags"].remove("ungeprüft")  # vom Nutzer geprüft, evtl. von Hand geändert
    log = importer.refresh(mealie, state, {"R001"}, {"R001": {"Salz": "2 Zucker"}})
    assert log[0].endswith("bleibt (geprüft - Tag 'ungeprüft' entfernt; --force mit --only)")


def test_import_applies_line_fixes(tmp_path):
    plan = planning.build_plan(make_row(), planning.Book("B", tmp_path, make_pages(tmp_path), {}))
    mealie, state = FakeMealie(), tmp_path / "imported.json"
    importer.run(mealie, [plan], state, {"R001": {"Salz": "5 Salz"}})
    salt = mealie.recipes["rezept-1"]["ingredients"][1]
    assert (salt["quantity"], salt["food"]["name"], salt["originalText"]) == (5, "Salz", "Salz")


def test_load_line_fixes(tmp_path):
    (tmp_path / "line_fixes.csv").write_text("recipe,line,replacement\nr172,150 Kohlrabi,150 g Kohlrabi\n")
    assert importer.load_line_fixes(tmp_path) == {"R172": {"150 Kohlrabi": "150 g Kohlrabi"}}
    assert importer.load_line_fixes(tmp_path / "fehlt") == {}


def test_batches_skip_imported(tmp_path):
    pages = make_pages(tmp_path)
    plans = [
        planning.build_plan(make_row(recipe_id=f"R00{i}"), planning.Book("B", tmp_path, pages, {})) for i in range(1, 6)
    ]
    state = importer.load_state(tmp_path / "fehlt.json")
    state["recipes"]["R002"] = "x"
    chunks = importer.batches(plans, state, 2)
    assert [[p.recipe_id for p in c] for c in chunks] == [["R001", "R003"], ["R004", "R005"]]


def test_servings_are_set(tmp_path):
    plan = planning.build_plan(
        make_row(servings=""), planning.Book("B", tmp_path, make_pages(tmp_path), {}, default_servings=2)
    )
    mealie = FakeMealie()
    importer.run(mealie, [plan], tmp_path / "imported.json")
    assert mealie.recipes["rezept-1"]["servings"] == 2


def test_duplicate_is_merged_and_rolled_back_exactly(tmp_path):
    mealie, web = with_web_recipe()
    original = copy.deepcopy(web)
    state = tmp_path / "imported.json"
    plan = planning.build_plan(make_row(title="LINSENSUPPE"), planning.Book("B", tmp_path, make_pages(tmp_path), {}))

    assert importer.run(mealie, [plan], state, merge_existing=True) == []  # nichts neu angelegt
    assert list(mealie.recipes) == ["linsensuppe"]
    assert web["photo"] == "web.jpg"  # Bild von der Webseite bleibt
    assert web["tags"] == ["Suppe", "lecker", "Buch: B"]  # kein "ungeprüft"; "lecker" hing schon dran
    assert web["notes"][1:] == plan.notes
    assert importer.run(mealie, [plan], state) == [] and len(web["notes"]) == 3  # nicht doppelt ergänzt

    log = importer.rollback(mealie, state, None, force=False, dry_run=False)
    assert web == original  # exakt der Zustand vor dem Import, "lecker" eingeschlossen
    assert "Buch: B" not in mealie.tags
    assert json.loads(state.read_text())["merged"] == {}
    assert any("exakt wiederhergestellt (alle Felder" in line for line in log)
    assert log[-1].startswith("Ausgangszustand vollständig wiederhergestellt")


def test_merged_recipe_changed_after_import_is_not_touched_without_force(tmp_path):
    mealie, web = with_web_recipe()
    original = copy.deepcopy(web)
    state = tmp_path / "imported.json"
    plan = planning.build_plan(make_row(title="Linsensuppe"), planning.Book("B", tmp_path, make_pages(tmp_path), {}))
    importer.run(mealie, [plan], state, merge_existing=True)
    web["notes"].append({"title": "Kerstin", "text": "mit Speck"})  # jemand ergänzt nach dem Import

    log = importer.rollback(mealie, state, None, force=False, dry_run=False)
    assert any("NICHT zurückgesetzt" in line for line in log)
    assert {"title": "Kerstin", "text": "mit Speck"} in web["notes"]
    assert "R001" in json.loads(state.read_text())["merged"]  # bleibt rückrollbar

    importer.rollback(mealie, state, None, force=True, dry_run=False)
    assert web == original


def test_abort_during_merge_is_still_rolled_back(tmp_path):
    mealie, web = with_web_recipe()
    original = copy.deepcopy(web)
    state = tmp_path / "imported.json"
    plan = planning.build_plan(make_row(title="Linsensuppe"), planning.Book("B", tmp_path, make_pages(tmp_path), {}))

    def fail_after_change(slug, tags, notes):
        FakeMealie.add_tags_and_notes(mealie, slug, tags, notes)
        raise RuntimeError("Verbindung weg")

    mealie.add_tags_and_notes = fail_after_change
    with pytest.raises(RuntimeError):
        importer.run(mealie, [plan], state, merge_existing=True)
    importer.rollback(mealie, state, None, force=False, dry_run=False)
    assert web == original


def test_baseline_reports_leftovers(tmp_path):
    mealie, state = _two_imported(tmp_path)
    mealie.foods["Fremd"] = "food-Fremd"  # z. B. von jemand anderem angelegt
    log = importer.rollback(mealie, state, None, force=False, dry_run=False)
    assert log[-2].startswith("ABWEICHUNG")
    assert "Lebensmittel zusätzlich gegenüber vorher: Fremd" in log[-1]


def test_comparable_ignores_only_mealie_bookkeeping():
    a = {"name": "X", "dateUpdated": "1", "recipeInstructions": [{"id": "a", "text": "Rühren"}]}
    b = {"name": "X", "dateUpdated": "2", "recipeInstructions": [{"id": "b", "text": "Rühren"}]}
    assert importer.comparable(a) == importer.comparable(b)
    c = {"name": "X", "dateUpdated": "2", "recipeInstructions": [{"id": "b", "text": "Schütteln"}]}
    assert importer.comparable(a) != importer.comparable(c)


def test_comparable_ignores_renamed_food_and_unit():
    def recipe(unit_name, unit_id="u1"):
        unit = {"id": unit_id, "name": unit_name}
        return {
            "recipeIngredient": [
                {"unit": unit, "food": {"id": "f1", "name": "Minze"}, "display": f"1 {unit_name} Minze"}
            ]
        }

    assert importer.comparable(recipe("Zweige")) == importer.comparable(recipe("Zweig"))  # fix-names
    assert importer.comparable(recipe("Zweige")) != importer.comparable(recipe("Zweige", "u2"))  # andere Einheit


def test_title_case_fixed_only_when_spelling_matches(tmp_path):
    mealie, state_file = FakeMealie(), tmp_path / "imported.json"
    state = importer.load_state(state_file)
    mealie.recipes["blt"] = {"name": "Blt", "tags": [], "notes": []}
    mealie.recipe = lambda slug: {"name": mealie.recipes[slug]["name"]}
    importer._fix_title_case(mealie, "blt", "BLT", state, "R002", state_file)
    assert mealie.recipes["blt"]["name"] == "BLT"
    mealie.recipes["x"] = {"name": "Zopfbrotstulle", "tags": [], "notes": []}
    importer._fix_title_case(mealie, "x", "ZopfbrotsTULLE", state, "R019", state_file)  # Lesefehler: KI-Name bleibt
    assert mealie.recipes["x"]["name"] == "Zopfbrotstulle"
    mealie.recipes["ramen"] = {"name": "Miso-ramen (rührei-rolle) „garnele“", "tags": [], "notes": []}
    importer._fix_title_case(mealie, "ramen", "MISO-RAMEN (RÜHREI-ROLLE) „GARNELE“", state, "R004", state_file)
    assert mealie.recipes["ramen"]["name"] == "Miso-Ramen (Rührei-Rolle) „Garnele“"


def test_import_sets_author_tag_and_read_description(tmp_path):
    mealie = FakeMealie()
    plan = planning.build_plan(
        make_row(),
        planning.Book(
            "B", tmp_path, make_pages(tmp_path), {}, authors=["Stevan Paul"], descriptions={"R001": "Aus dem Buch."}
        ),
    )
    assert "Autor: Stevan Paul" in plan.tags
    assert "Einleitungstext" in plan.hint
    state = tmp_path / "imported.json"
    importer.run(mealie, [plan], state)
    slug = json.loads(state.read_text())["recipes"]["R001"]
    assert mealie.recipes[slug]["description"] == "Aus dem Buch."


def test_import_drops_chapter_tags_chosen_by_mealies_ai(tmp_path):
    mealie = FakeMealie(existing_tags=("Kapitel: 30 Minuten", "Dashi"))
    mealie.ai_tags = ["Kapitel: 30 Minuten", "Dashi"]
    plan = planning.build_plan(make_row(), planning.Book("B", tmp_path, make_pages(tmp_path), {}, chapters=CHAPTERS))
    importer.run(mealie, [plan], tmp_path / "imported.json")
    tags = mealie.recipes["rezept-1"]["tags"]
    assert "Kapitel: 30 Minuten" not in tags and "Kapitel: Snacks, Salate, Starter" in tags
    assert "Dashi" in tags  # andere Schlagworte der KI bleiben


def test_mark_checked_removes_unchecked_and_batch_tags_with_backup(tmp_path):
    mealie, state, _ = synced_recipe(tmp_path)
    mealie.tags["Batch 1"] = "id-batch-1"
    mealie.recipes["rezept-1"]["tags"].append("Batch 1")
    assert importer.mark_checked(mealie, state, dry_run=True) == ["R001 rezept-1: würde entfernt: ungeprüft, Batch 1"]
    assert "ungeprüft" in mealie.recipes["rezept-1"]["tags"]
    importer.mark_checked(mealie, state)
    tags = mealie.recipes["rezept-1"]["tags"]
    assert "ungeprüft" not in tags and "Batch 1" not in tags and "Buch: B" in tags
    assert "Batch 1" not in mealie.tags  # leerer Batch-Tag gelöscht
    backup = json.loads((tmp_path / "ungeprueft-backup.json").read_text())
    assert {"ungeprüft", "Batch 1"} <= {t["name"] for t in backup["rezept-1"]}
    assert importer.mark_checked(mealie, state) == []


def test_mark_checked_on_merged_duplicate_keeps_exact_rollback(tmp_path):
    mealie, web = with_web_recipe()
    original = copy.deepcopy(web)
    state = tmp_path / "imported.json"
    plan = planning.build_plan(make_row(title="Linsensuppe"), planning.Book("B", tmp_path, make_pages(tmp_path), {}))
    plan.tags.append("Batch 2")
    importer.run(mealie, [plan], state, merge_existing=True)
    assert "Batch 2" in web["tags"]
    importer.mark_checked(mealie, state)
    assert "Batch 2" not in web["tags"]
    importer.rollback(mealie, state, None, force=False, dry_run=False)
    assert web == original


def test_mark_checked_refreshes_fingerprint_after_other_book_removed_batch_tag(tmp_path):
    mealie, web = with_web_recipe()
    original = copy.deepcopy(web)
    state = tmp_path / "imported.json"
    plan = planning.build_plan(make_row(title="Linsensuppe"), planning.Book("B", tmp_path, make_pages(tmp_path), {}))
    plan.tags.append("Batch 3")
    importer.run(mealie, [plan], state, merge_existing=True)
    web["tags"].remove("Batch 3")  # Freigabe des anderen Buchs hat ihn schon entfernt
    log = importer.mark_checked(mealie, state)  # löscht den leeren Tag, führt den Fingerabdruck nach
    assert any("nachgeführt" in line for line in log)
    importer.rollback(mealie, state, None, force=False, dry_run=False)
    assert web == original


def test_mark_checked_keeps_stale_fingerprint_after_manual_change(tmp_path):
    mealie, web = with_web_recipe()
    state = tmp_path / "imported.json"
    importer.run(
        mealie,
        [planning.build_plan(make_row(title="Linsensuppe"), planning.Book("B", tmp_path, make_pages(tmp_path), {}))],
        state,
        merge_existing=True,
    )
    web["notes"].append({"title": "", "text": "von Hand"})
    assert not any("nachgeführt" in line for line in importer.mark_checked(mealie, state))


def test_run_creates_book_version_even_if_recipe_exists(tmp_path):
    mealie, web = with_web_recipe()
    original = copy.deepcopy(web)
    state = tmp_path / "imported.json"
    plan = planning.build_plan(make_row(title="Linsensuppe"), planning.Book("B", tmp_path, make_pages(tmp_path), {}))
    assert importer.run(mealie, [plan], state) == ["rezept-1"]  # Buchfassung angelegt (Nutzer)
    assert web == original and json.loads(state.read_text())["merged"] == {}


def test_refresh_replaces_list_with_reread_book_lines(tmp_path):
    # zutaten-lesen: Mealies KI hatte Zutaten aus der Zubereitung gesammelt - die neu gelesene
    # gedruckte Liste ersetzt sie, Abschnittstitel bleiben erhalten
    mealie, state = _two_imported(tmp_path)
    book = {"R001": [{"title": None, "note": "2 Zucker"}, {"title": "Salsa", "note": "3 Salz"}]}
    log = importer.refresh(mealie, state, {"R001"}, None, dry_run=True, book_lines=book)
    assert any(line.startswith("  entfällt: ") for line in log)
    importer.refresh(mealie, state, {"R001"}, None, book_lines=book)
    rows = mealie.recipes["rezept-1"]["ingredients"]
    assert [(r["quantity"], r["food"]["name"], r.get("title")) for r in rows] == [
        (2, "Zucker", None),
        (3, "Salz", "Salsa"),
    ]
    assert mealie.recipes["rezept-2"]["ingredients"][0]["food"]["name"] == "Mehl"  # nur R001


def test_yield_is_set_instead_of_default_servings(tmp_path):
    (tmp_path / "yields.csv").write_text("recipe_id,quantity,text\nR001,15,Brownie-Cookies\n", encoding="utf-8")
    book = planning.Book(
        "B", tmp_path, make_pages(tmp_path), {}, default_servings=4, yields=planning.load_yields(tmp_path)
    )
    plan = planning.build_plan(make_row(servings=""), book)
    assert (plan.servings, plan.yield_label) == (None, "15 Brownie-Cookies")
    mealie = FakeMealie()
    importer.run(mealie, [plan], tmp_path / "imported.json")
    assert mealie.recipes["rezept-1"]["yield"] == (15, "Brownie-Cookies")
    assert mealie.recipes["rezept-1"].get("servings") is None
