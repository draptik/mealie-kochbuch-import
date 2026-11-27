"""Offline-Tests für den Mealie-Import (Fake-Mealie, keine API-Aufrufe)."""

import json

from kochbuch_import import importer


def test_parse_notes():
    assert importer.parse_notes("") == []
    assert importer.parse_notes("Bewertung (K): [Smiley] lecker | Zutaten: halbe Zuckermenge") == [
        {"title": "Bewertung (K)", "text": "[Smiley] lecker"},
        {"title": "Zutaten", "text": "halbe Zuckermenge"},
    ]
    assert importer.parse_notes("von Hand ergänzt") == [{"title": "Notiz", "text": "von Hand ergänzt"}]


def _row(**changes):
    row = {
        "recipe_id": "R001",
        "title": "Linsensuppe",
        "page": "45",
        "text_pages": "P002",
        "photo_page": "P001",
        "status": "ok",
        "reasons": "",
        "verdict": "lecker",
        "notes": "Zubereitung: länger köcheln",
    }
    return {**row, **changes}


def _pages(tmp_path):
    (tmp_path / "crops").mkdir()
    (tmp_path / "crops" / "a1.jpg").write_bytes(b"jpg")
    return {
        "P001": {"asset_id": "a1", "preview": "previews/a1.jpg", "analysis": {"dish_bbox": None}},
        "P002": {"asset_id": "a2", "preview": "previews/a2.jpg", "analysis": {"dish_bbox": None}},
        "P003": {"asset_id": "a3", "preview": "previews/a3.jpg", "analysis": {"dish_bbox": None}},
    }


def test_build_plan(tmp_path):
    plan = importer.build_plan(_row(), "Kochbuch: Pilot", tmp_path, _pages(tmp_path), {"R001": 44})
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
    plan = importer.build_plan(_row(photo_page="P003", verdict=""), "B", tmp_path, _pages(tmp_path), {})
    assert plan.photo == tmp_path / "previews/a3.jpg"
    assert plan.tags == ["Buch: B", "ungeprüft"]
    assert plan.notes[0] == {"title": "Quelle", "text": "B, S. 45"}


class FakeMealie:
    """Hält Rezepte und Tags wie Mealie; Tags gibt es global, Rezepte verweisen per Name."""

    def __init__(self, existing_tags=()):
        self.recipes = {}
        self.tags = {name: f"id-{name}" for name in existing_tags}
        self.created_tags = []
        self.created = 0

    def exists(self, slug):
        return slug in self.recipes

    def create_from_images(self, images, hint):
        self.created += 1
        slug = f"rezept-{self.created}"
        self.recipes[slug] = {"images": images, "photo": None, "tags": [], "notes": []}
        return slug

    def set_image(self, slug, image):
        self.recipes[slug]["photo"] = image

    def add_tags_and_notes(self, slug, tags, notes):
        for name in tags:
            if name not in self.tags:
                self.tags[name] = f"id-{name}"
                self.created_tags.append(name)
        self.recipes[slug]["tags"] += tags
        self.recipes[slug]["notes"] += notes

    def tag_names(self, slug):
        return self.recipes[slug]["tags"]

    def delete_recipe(self, slug):
        del self.recipes[slug]

    def empty_tags(self):
        used = {name for r in self.recipes.values() for name in r["tags"]}
        return [{"id": tag_id, "name": name} for name, tag_id in self.tags.items() if name not in used]

    def delete_tag(self, tag_id):
        self.tags = {n: i for n, i in self.tags.items() if i != tag_id}


def test_run_is_idempotent(tmp_path):
    plan = importer.build_plan(_row(), "B", tmp_path, _pages(tmp_path), {})
    mealie, state = FakeMealie(), tmp_path / "imported.json"
    assert importer.run(mealie, [plan], state) == ["rezept-1"]
    assert mealie.recipes["rezept-1"]["photo"] == tmp_path / "crops/a1.jpg"
    assert json.loads(state.read_text()) == {
        "recipes": {"R001": "rezept-1"},
        "created_tags": ["Buch: B", "ungeprüft", "lecker"],
    }
    assert importer.run(mealie, [plan], state) == []  # schon da: nichts doppelt
    del mealie.recipes["rezept-1"]  # in Mealie gelöscht: wird neu angelegt
    assert importer.run(mealie, [plan], state) == ["rezept-2"]


def _two_imported(tmp_path, existing_tags=()):
    pages = _pages(tmp_path)
    plans = [
        importer.build_plan(_row(), "B", tmp_path, pages, {}),
        importer.build_plan(_row(recipe_id="R002", verdict=""), "B", tmp_path, pages, {}),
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
    assert json.loads(state.read_text()) == {"recipes": {}, "created_tags": []}


def test_rollback_only(tmp_path):
    mealie, state = _two_imported(tmp_path)
    importer.rollback(mealie, state, {"R002"}, force=False, dry_run=False)
    assert list(mealie.recipes) == ["rezept-1"]
