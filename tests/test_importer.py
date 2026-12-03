"""Offline-Tests für den Mealie-Import (Fake-Mealie, keine API-Aufrufe)."""

import copy
import json

import httpx
import pytest

from kochbuch_import import importer, ingredients, planning, sync, web_copy
from kochbuch_import.mealie import Mealie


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


def _row(**changes):
    row = {
        "recipe_id": "R001",
        "title": "Linsensuppe",
        "page": "45",
        "servings": "",
        "text_pages": "P002",
        "photo_page": "P001",
        "status": "ok",
        "reasons": "",
        "verdict": "lecker",
        "notes": "Zubereitung: länger köcheln",
    }
    return {**row, **changes}


def _pages(tmp_path):
    (tmp_path / "crops").mkdir(exist_ok=True)
    (tmp_path / "crops" / "a1.jpg").write_bytes(b"jpg")
    return {
        "P001": {"asset_id": "a1", "preview": "previews/a1.jpg", "analysis": {"dish_bbox": None}},
        "P002": {"asset_id": "a2", "preview": "previews/a2.jpg", "analysis": {"dish_bbox": None}},
        "P003": {"asset_id": "a3", "preview": "previews/a3.jpg", "analysis": {"dish_bbox": None}},
    }


def test_build_plan(tmp_path):
    plan = planning.build_plan(_row(), "Kochbuch: Pilot", tmp_path, _pages(tmp_path), {"R001": 44})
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
    plan = planning.build_plan(_row(photo_page="P003", verdict=""), "B", tmp_path, _pages(tmp_path), {})
    assert plan.photo == tmp_path / "previews/a3.jpg"
    assert plan.tags == ["Buch: B", "ungeprüft"]
    assert plan.notes[0] == {"title": "Quelle", "text": "B, S. 45"}


class FakeMealie:
    """Hält Rezepte und Tags wie Mealie; Tags gibt es global, Rezepte verweisen per Name."""

    def __init__(self, existing_tags=(), existing_foods=("Salz",)):
        self.recipes = {}
        self.tags = {name: f"id-{name}" for name in existing_tags}
        self.created_tags = []
        self.created = 0
        self.foods = {name: f"food-{name}" for name in existing_foods}
        self.created_foods, self.created_units = [], []
        self.ai_tags = []
        self.ratings, self.mealplans = {}, []

    def exists(self, slug):
        return slug in self.recipes

    def create_from_images(self, images, hint):
        self.created += 1
        slug = f"rezept-{self.created}"
        lines = [{"title": "Teig", "note": "300 g Mehl"}, {"title": None, "note": "Salz"}]
        steps = [{"title": "Zubereitung", "text": "Kneten"}, {"title": "", "text": "Backen"}]
        self.recipes[slug] = {
            "images": images,
            "photo": None,
            "tags": list(self.ai_tags),  # Mealies KI wählt aus vorhandenen Tags
            "notes": [],
            "ingredients": lines,
            "steps": steps,
        }
        return slug

    def ingredient_lines(self, slug):
        return self.recipes[slug]["ingredients"]

    def instructions(self, slug):
        return self.recipes[slug]["steps"]

    def set_instructions(self, slug, steps):
        self.recipes[slug]["steps"] = steps

    def parse_ingredients(self, lines):
        def parse(line):
            *amount, food = line.split()
            known = self.foods.get(food)
            unit = {"id": "unit-g", "name": "Gramm"} if amount else None
            return {"quantity": float(amount[0]) if amount else 0, "unit": unit, "food": {"id": known, "name": food}}

        return [{"input": line, "ingredient": parse(line)} for line in lines]

    def organizer(self, kind, item, line=""):
        if not item or item.get("id"):
            return item
        if kind == "units":
            self.created_units.append({"id": f"unit-{item['name']}", "name": item["name"]})
            return {"id": f"unit-{item['name']}", "name": item["name"]}
        self.foods[item["name"]] = f"food-{item['name']}"
        self.created_foods.append({"id": self.foods[item["name"]], "name": item["name"]})
        return {"id": self.foods[item["name"]], "name": item["name"]}

    def set_details(self, slug, servings):
        self.recipes[slug]["servings"] = servings

    def set_ingredients(self, slug, ingredients):
        self.recipes[slug]["ingredients"] = ingredients

    def usage(self, kind, item_id):
        return sum(
            1
            for r in self.recipes.values()
            for i in r["ingredients"]
            if isinstance(i.get("food"), dict) and i["food"]["id"] == item_id
        )

    def delete_organizer(self, kind, item_id):
        existed = item_id in self.foods.values()
        self.foods = {n: i for n, i in self.foods.items() if i != item_id}
        return existed

    def set_image(self, slug, image):
        self.recipes[slug]["photo"] = image

    def add_tags_and_notes(self, slug, tags, notes):
        added = []
        for name in tags:
            if name not in self.tags:
                self.tags[name] = f"id-{name}"
                self.created_tags.append(name)
            if name not in self.recipes[slug]["tags"]:
                self.recipes[slug]["tags"].append(name)
                added.append(name)
        self.recipes[slug]["notes"] += notes
        return added

    def remove_tags_and_notes(self, slug, tags, notes):
        recipe = self.recipes[slug]
        recipe["tags"] = [t for t in recipe["tags"] if t not in tags]
        recipe["notes"] = [n for n in recipe["notes"] if n not in notes]

    def recipe(self, slug):
        r = self.recipes[slug]
        return copy.deepcopy(
            {
                "id": f"id-{slug}",
                "image": "img" if r["photo"] else None,
                "recipeServings": r.get("servings"),
                "tags": [{"id": self.tags[n], "name": n} for n in r["tags"]],
                "notes": r["notes"],
                "description": r.get("description", ""),
                "name": r.get("name", slug),
                "orgURL": r.get("orgURL"),
                "recipeCategory": r.get("categories", []),
                "nutrition": r.get("nutrition", {}),
            }
        )

    def patch_recipe(self, slug, fields):
        r = self.recipes[slug]
        if "tags" in fields:
            for tag in fields["tags"]:
                self.tags.setdefault(tag["name"], tag["id"])
            r["tags"] = [tag["name"] for tag in fields["tags"]]
        if "notes" in fields:
            r["notes"] = fields["notes"]
        if "recipeCategory" in fields:
            r["categories"] = fields["recipeCategory"]
        for key, field in (("orgURL", "orgURL"), ("nutrition", "nutrition")):
            if key in fields:
                r[field] = fields[key]

    def self_rating(self, recipe_id):
        return self.ratings.get(recipe_id)

    def set_self_rating(self, slug, rating, favorite):
        self.ratings[f"id-{slug}"] = {"recipeId": f"id-{slug}", "rating": rating, "isFavorite": favorite}

    def mealplan_entries(self, recipe_id):
        return [e for e in self.mealplans if e["recipeId"] == recipe_id]

    def set_mealplan_recipe(self, entry, recipe_id):
        entry["recipeId"] = recipe_id

    def set_description(self, slug, text):
        self.recipes[slug]["description"] = text

    def image_bytes(self, recipe_id):
        return b"altes-bild"

    def set_tags_and_notes(self, slug, tags, notes):
        self.recipes[slug]["tags"] = [t["name"] for t in tags]
        self.recipes[slug]["notes"] = copy.deepcopy(notes)

    def inventory(self):
        return copy.deepcopy(
            {
                "recipes": {slug: r.get("name", slug) for slug, r in self.recipes.items()},
                "tags": {i: n for n, i in self.tags.items()},
                "foods": {i: n for n, i in self.foods.items()},
                "units": {},
            }
        )

    def find_organizer(self, kind, name):
        food_id = self.foods.get(name) if kind == "foods" else None
        return {"id": food_id, "name": name} if food_id else None

    def set_name(self, slug, name):
        self.recipes[slug]["name"] = name
        return slug

    def find_existing(self, title, exclude):
        for slug, recipe in self.recipes.items():
            if slug not in exclude and recipe.get("name", "").casefold() == title.casefold():
                return {"slug": slug, "name": recipe["name"]}
        return None

    def tag_names(self, slug):
        return self.recipes[slug]["tags"]

    def delete_recipe(self, slug):
        del self.recipes[slug]

    def empty_tags(self):
        used = {name for r in self.recipes.values() for name in r["tags"]}
        return [{"id": tag_id, "name": name} for name, tag_id in self.tags.items() if name not in used]

    def delete_tag(self, tag_id):
        self.tags = {n: i for n, i in self.tags.items() if i != tag_id}

    def tag_ids(self):
        return set(self.tags.values())


def test_run_is_idempotent(tmp_path):
    plan = planning.build_plan(_row(), "B", tmp_path, _pages(tmp_path), {})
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
    pages = _pages(tmp_path)
    plans = [
        planning.build_plan(_row(), "B", tmp_path, pages, {}),
        planning.build_plan(_row(recipe_id="R002", verdict=""), "B", tmp_path, pages, {}),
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
    plan = planning.build_plan(_row(), "B", tmp_path, _pages(tmp_path), {})
    mealie, state = FakeMealie(), tmp_path / "imported.json"
    importer.run(mealie, [plan], state, {"R001": {"Salz": "5 Salz"}})
    salt = mealie.recipes["rezept-1"]["ingredients"][1]
    assert (salt["quantity"], salt["food"]["name"], salt["originalText"]) == (5, "Salz", "Salz")


def test_load_line_fixes(tmp_path):
    (tmp_path / "line_fixes.csv").write_text("recipe,line,replacement\nr172,150 Kohlrabi,150 g Kohlrabi\n")
    assert importer.load_line_fixes(tmp_path) == {"R172": {"150 Kohlrabi": "150 g Kohlrabi"}}
    assert importer.load_line_fixes(tmp_path / "fehlt") == {}


def test_parse_cache_gives_same_answer_and_current_ids(tmp_path):
    mealie = FakeMealie(existing_foods=("Salz", "Mehl"))
    answers = iter(["Salz", "Zucker"])  # zweite Antwort wäre anders - darf nicht gefragt werden
    calls = []

    def parse(lines):
        calls.append(lines)
        return [{"input": x, "ingredient": {"food": {"id": "food-Salz", "name": next(answers)}}} for x in lines]

    mealie.parse_ingredients = parse
    mealie.parse_cache = ingredients.ParseCache(tmp_path / "cache.json")
    first = ingredients._parse(mealie, ["etwas Salz", "etwas Salz"])
    assert calls == [["etwas Salz"]] and first[1]["ingredient"]["food"]["name"] == "Salz"
    del mealie.foods["Salz"]  # Lebensmittel inzwischen entfernt: gespeicherte ID gilt nicht mehr
    again = ingredients.ParseCache(tmp_path / "cache.json")  # neuer Lauf liest die Datei
    mealie.parse_cache = again
    assert ingredients._parse(mealie, ["etwas Salz"])[0]["ingredient"]["food"] == {"id": None, "name": "Salz"}
    assert len(calls) == 1
    mealie.parse_cache = ingredients.ParseCache(tmp_path / "cache.json", fresh=True)
    assert ingredients._parse(mealie, ["etwas Salz"])[0]["ingredient"]["food"]["name"] == "Zucker"
    assert len(calls) == 2


def test_batches_skip_imported(tmp_path):
    pages = _pages(tmp_path)
    plans = [planning.build_plan(_row(recipe_id=f"R00{i}"), "B", tmp_path, pages, {}) for i in range(1, 6)]
    state = importer.load_state(tmp_path / "fehlt.json")
    state["recipes"]["R002"] = "x"
    chunks = importer.batches(plans, state, 2)
    assert [[p.recipe_id for p in c] for c in chunks] == [["R001", "R003"], ["R004", "R005"]]


def test_range_not_twice_when_parser_writes_upper_bound():
    # Batch 8, R183: Parser schreibt "bis 300 ml" in den Hinweis
    assert ingredients._with_range("bis 300 ml", "200–300 ml Gemüsebrühe") == "200–300"
    assert ingredients._with_range("bis 300 ml, heiß", "200–300 ml Gemüsebrühe") == "heiß, 200–300"
    assert ingredients._with_range("", "200–300 ml Gemüsebrühe") == "200–300"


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


def test_fuzzy_food_match_is_rejected():
    gram = {"name": "Gramm", "abbreviation": "g"}
    spaghetti = {"quantity": 175, "unit": gram, "food": {"id": "f1", "name": "Spaghetti"}, "note": ""}
    assert ingredients._food(spaghetti, "175 g Spaghettini") == {"id": None, "name": "Spaghettini"}
    ml = {"name": "Milliliter", "abbreviation": "ml"}
    water = {"quantity": 75, "unit": ml, "food": {"id": "f2", "name": "EL Nudelkochwasser"}, "note": ""}
    assert ingredients._food(water, "75 ml Nudelkochwasser") == {"id": None, "name": "Nudelkochwasser"}
    # Plural und Hinweis: vorhandenes Lebensmittel bleibt verknüpft
    onion = {"food": {"id": "f3", "name": "Perlzwiebel"}, "note": "aus dem Glas", "unit": None}
    assert ingredients._food(onion, "4 EL Perlzwiebeln aus dem Glas")["id"] == "f3"
    tofu = {"food": {"id": "f4", "name": "Seidentofu"}, "note": "firm", "unit": gram}
    assert ingredients._food(tofu, "300 g Seidentofu „firm“")["id"] == "f4"


def test_servings_precedence():
    # Korrektur in recipes.csv vor gedruckter Angabe vor Standard des Buchs
    assert planning.servings_for({"servings": "3"}, printed=4, default=2) == (3, "recipes.csv")
    assert planning.servings_for({"servings": "4"}, printed=4, default=2) == (4, "Seite")
    assert planning.servings_for({"servings": ""}, printed=None, default=2) == (2, "Buch-Standard")
    assert planning.servings_for({"servings": "1,5"}, printed=None, default=None) == (1.5, "recipes.csv")
    assert planning.servings_for({}, printed=None, default=None) == (None, "")


def test_servings_are_set(tmp_path):
    plan = planning.build_plan(_row(servings=""), "B", tmp_path, _pages(tmp_path), {}, default_servings=2)
    mealie = FakeMealie()
    importer.run(mealie, [plan], tmp_path / "imported.json")
    assert mealie.recipes["rezept-1"]["servings"] == 2


def _with_web_recipe(existing_tags=("lecker", "Suppe")):
    mealie = FakeMealie(existing_tags=existing_tags)
    web = {
        "name": "Linsensuppe",
        "photo": "web.jpg",
        "tags": ["Suppe", "lecker"],
        "notes": [{"title": "Tipp", "text": "x"}],
    }
    web["ingredients"] = [{"food": {"id": "food-Salz", "name": "Salz"}}]
    mealie.recipes["linsensuppe"] = web
    return mealie, web


def test_duplicate_is_merged_and_rolled_back_exactly(tmp_path):
    mealie, web = _with_web_recipe()
    original = copy.deepcopy(web)
    state = tmp_path / "imported.json"
    plan = planning.build_plan(_row(title="LINSENSUPPE"), "B", tmp_path, _pages(tmp_path), {})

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
    mealie, web = _with_web_recipe()
    original = copy.deepcopy(web)
    state = tmp_path / "imported.json"
    plan = planning.build_plan(_row(title="Linsensuppe"), "B", tmp_path, _pages(tmp_path), {})
    importer.run(mealie, [plan], state, merge_existing=True)
    web["notes"].append({"title": "Kerstin", "text": "mit Speck"})  # jemand ergänzt nach dem Import

    log = importer.rollback(mealie, state, None, force=False, dry_run=False)
    assert any("NICHT zurückgesetzt" in line for line in log)
    assert {"title": "Kerstin", "text": "mit Speck"} in web["notes"]
    assert "R001" in json.loads(state.read_text())["merged"]  # bleibt rückrollbar

    importer.rollback(mealie, state, None, force=True, dry_run=False)
    assert web == original


def test_abort_during_merge_is_still_rolled_back(tmp_path):
    mealie, web = _with_web_recipe()
    original = copy.deepcopy(web)
    state = tmp_path / "imported.json"
    plan = planning.build_plan(_row(title="Linsensuppe"), "B", tmp_path, _pages(tmp_path), {})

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


def test_split_descriptors():
    assert ingredients.split_descriptors("superfrische Eier") == ("Eier", "superfrische")
    assert ingredients.split_descriptors("kalte Gemüsebrühe") == ("Gemüsebrühe", "kalte")
    assert ingredients.split_descriptors("eine Handvoll Beeren") == ("Beeren", "eine Handvoll")
    assert ingredients.split_descriptors("etwas Öl") == ("Öl", "etwas")
    assert ingredients.split_descriptors("getrocknete Tomaten") == ("getrocknete Tomaten", "")  # eigenes Lebensmittel
    assert ingredients.split_descriptors("frisch") == ("frisch", "")  # nie alles wegnehmen


def test_descriptors_link_existing_food():
    mealie = FakeMealie(existing_foods=("Eier", "Öl", "Tomaten"))
    parsed = {
        "2 superfrische Eier": {"quantity": 2, "unit": None, "food": {"id": None, "name": "superfrische Eier"}},
        "etwas Öl": {"quantity": 0, "unit": None, "food": None, "note": "etwas Öl"},
        "50 g getrocknete Tomaten": {
            "quantity": 50,
            "unit": {"id": "unit-g", "name": "Gramm"},
            "food": {"id": None, "name": "getrocknete Tomaten"},
        },
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    result = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    eggs, oil, tomatoes = result
    assert (eggs["food"]["id"], eggs["note"]) == ("food-Eier", "superfrische")
    assert (oil["food"]["id"], oil["note"]) == ("food-Öl", "etwas")
    assert tomatoes["food"]["name"] == "getrocknete Tomaten"  # neu angelegt, nicht mit Tomaten verknüpft
    assert [f["name"] for f in mealie.created_foods] == ["getrocknete Tomaten"]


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


def test_parser_quirks_are_repaired():
    mealie = FakeMealie(existing_foods=("Salz", "Pfeffer", "Lorbeerblatt", "Bratwurst", "Dijonsenf"))
    scheiben = {"id": "unit-sch", "name": "Scheiben"}
    parsed = {
        "1 Lorbeerblatt": {"quantity": 1, "unit": {"id": None, "name": "Lorbeerblatt"}, "food": None},
        "1 Scheibe echter Kochschinken": {
            "quantity": 1,
            "unit": scheiben,
            "food": {"id": None, "name": "Scheibe echter Kochschinken"},
        },
        "Salz, Pfeffer": {"quantity": 0, "unit": None, "food": {"id": None, "name": "Salz, Pfeffer"}},
        "2 lange Lieblingsbratwürste": {
            "quantity": 2,
            "unit": None,
            "food": {"id": None, "name": "lange Lieblingsbratwürste"},
        },
        "1 EL scharfer Dijonsenf": {"quantity": 1, "unit": None, "food": {"id": None, "name": "scharfer Dijonsenf"}},
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    current = [{"note": line, "referenceId": f"ref{i}"} for i, line in enumerate(parsed)]
    bay, ham, salt, pepper, sausage, mustard = ingredients.structured_ingredients(mealie, current)
    assert (bay["food"]["id"], bay["unit"]) == ("food-Lorbeerblatt", None)
    assert (ham["unit"], ham["food"]["name"], ham["note"]) == (scheiben, "Kochschinken", "echter")
    assert (salt["food"]["id"], pepper["food"]["id"]) == ("food-Salz", "food-Pfeffer")
    assert (salt["referenceId"], pepper["referenceId"]) == ("ref2", None)
    assert salt["originalText"] == pepper["originalText"] == "Salz, Pfeffer"
    assert (sausage["food"]["id"], sausage["note"]) == ("food-Bratwurst", "lange")
    assert (mustard["food"]["id"], mustard["note"]) == ("food-Dijonsenf", "scharfer")
    assert [f["name"] for f in mealie.created_foods] == ["Kochschinken"]
    assert mealie.created_units == []  # "Lorbeerblatt" wurde keine Einheit


def test_second_food_in_note_gets_own_row():
    mealie = FakeMealie(existing_foods=("Salz", "Pfeffer", "Kümmelsaat", "Kümmel", "Majoran", "Zucker"))
    tl = {"id": "unit-tl", "name": "Teelöffel"}
    parsed = {
        "Salz, Pfeffer": {"quantity": 0, "unit": None, "food": {"id": "food-Salz", "name": "Salz"}, "note": "Pfeffer"},
        "1 TL Kümmelsaat und getrockneter Majoran": {
            "quantity": 1,
            "unit": tl,
            "food": {"id": "food-Kümmelsaat", "name": "Kümmelsaat"},
            "note": "und getrockneter Majoran",
        },
        "Pfeffer aus der Mühle": {
            "quantity": 0,
            "unit": None,
            "food": {"id": "food-Pfeffer", "name": "Pfeffer"},
            "note": "aus der Mühle",
        },
        "Zucker, 2 EL Salz": {
            "quantity": 0,
            "unit": None,
            "food": {"id": "food-Zucker", "name": "Zucker"},
            "note": "2 EL Salz",
        },
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    current = [
        {"note": line, "referenceId": f"ref{i}", "title": "Teig" if i == 1 else None} for i, line in enumerate(parsed)
    ]
    salt, pepper, caraway, marjoram, mill, sugar = ingredients.structured_ingredients(mealie, current)
    assert (salt["food"]["id"], salt["note"], pepper["food"]["id"]) == ("food-Salz", "", "food-Pfeffer")
    assert (salt["referenceId"], pepper["referenceId"]) == ("ref0", None)
    assert (caraway["quantity"], caraway["unit"], caraway["note"], caraway["title"]) == (1, tl, "", "Teig")
    assert (marjoram["food"]["id"], marjoram["note"], marjoram["quantity"]) == ("food-Majoran", "getrockneter", 0)
    assert (marjoram["referenceId"], marjoram["title"]) == (None, None)
    assert marjoram["originalText"] == "1 TL Kümmelsaat und getrockneter Majoran"
    assert mill["note"] == "aus der Mühle"  # kein Lebensmittel -> Hinweis bleibt
    assert sugar["note"] == "2 EL Salz"  # Menge im Hinweis -> nicht aufteilen
    assert mealie.created_foods == []


def test_descriptor_not_repeated_and_alternative_kept():
    mealie = FakeMealie(existing_foods=("Kochschinken", "Rinderbrühe", "Gemüsebrühe"))
    scheiben, el = {"id": "unit-sch", "name": "Scheiben"}, {"id": "unit-el", "name": "Esslöffel"}
    parsed = {
        "1 Scheibe echter Kochschinken (ca. 125 g)": {
            "quantity": 1,
            "unit": scheiben,
            "food": {"id": None, "name": "echter Kochschinken"},
            "note": "echt; ca. 125 g",
        },
        "4 EL Rinderbrühe (oder Gemüsebrühe)": {
            "quantity": 4,
            "unit": el,
            "food": {"id": "food-Rinderbrühe", "name": "Rinderbrühe"},
            "note": None,
        },
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    ham, broth = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])  # keine 3. Zeile
    assert (ham["food"]["id"], ham["note"]) == ("food-Kochschinken", "echt, ca. 125 g")  # ";" vereinheitlicht
    assert broth["note"] == "oder Gemüsebrühe"
    assert ingredients.merge_note("superfrische", "superfrische, M") == "superfrische, M"
    assert ingredients.merge_note("lange", "") == "lange"


def test_food_index_prefers_clean_name():
    foods = [{"id": "padded", "name": " Butter"}, {"id": "clean", "name": "Butter", "pluralName": "Butter"}]
    mealie = Mealie("http://mealie.invalid", "key")
    mealie._http = httpx.Client(
        base_url="http://mealie.invalid/api",
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"items": foods})),
    )
    assert mealie.find_organizer("foods", "Butter")["id"] == "clean"


def test_aliases_ranges_and_piece_unit():
    mealie = FakeMealie(existing_foods=("Gruyère", "Bohnenkraut", "Senf", "Tomate", "Rührkuchen"))
    parsed = {
        "60 g Gruyère-Käse, gerieben": {
            "quantity": 60,
            "unit": {"id": "unit-g", "name": "Gramm"},
            "food": {"id": None, "name": "Gruyère-Käse"},
            "note": "gerieben",
        },
        "getrocknetes Bohnenkraut": {
            "quantity": 0,
            "unit": None,
            "food": {"id": None, "name": "getrocknetes Bohnenkraut"},
        },
        "süßer Senf": {"quantity": 0, "unit": None, "food": {"id": None, "name": "süßer Senf"}},
        "1–2 kleine Tomaten": {
            "quantity": 1,
            "unit": None,
            "food": {"id": "food-Tomate", "name": "Tomate"},
            "note": "kleine",
        },
        "1 Stück Rührkuchen": {
            "quantity": 1,
            "unit": {"id": "unit-st", "name": "Stückchen"},
            "food": {"id": "food-Rührkuchen", "name": "Rührkuchen"},
        },
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    cheese, savory, mustard, tomato, cake = ingredients.structured_ingredients(
        mealie, [{"note": line} for line in parsed]
    )
    assert (cheese["food"]["id"], cheese["note"]) == ("food-Gruyère", "gerieben")
    assert (savory["food"]["id"], savory["note"]) == ("food-Bohnenkraut", "getrocknetes")
    assert (mustard["food"]["name"], mustard["note"]) == ("süßer Senf", "")  # eigenes Lebensmittel, nicht Senf
    assert (tomato["quantity"], tomato["note"]) == (1, "kleine, 1–2")
    assert cake["unit"]["name"] == "Stück"
    assert [f["name"] for f in mealie.created_foods] == ["süßer Senf"]
    assert [u["name"] for u in mealie.created_units] == ["Stück"]


def test_food_aliases_file_is_valid():
    aliases = ingredients.load_food_aliases()
    assert aliases["getrocknetes Bohnenkraut".casefold()] == ("Bohnenkraut", "getrocknetes")
    assert aliases["süßer Senf".casefold()] == ("süßer Senf", "")  # Nutzer: eigenes Lebensmittel
    assert all(food for food, _ in aliases.values())


def test_whole_line_in_note_is_split_into_food_and_hint():
    mealie = FakeMealie(existing_foods=("Meerrettich",))
    line = "optional: frisch geriebene Meerrettichwurzel nach Geschmack"
    mealie.parse_ingredients = lambda lines: [
        {"input": line, "ingredient": {"quantity": 0, "unit": None, "food": None, "note": line}}
    ]
    (horseradish,) = ingredients.structured_ingredients(mealie, [{"note": line}])
    assert horseradish["food"]["id"] == "food-Meerrettich"
    assert horseradish["note"] == "frisch geriebene, optional, nach Geschmack"


def test_own_food_is_not_mapped_to_base_food():
    mealie = FakeMealie(existing_foods=("Senf",))
    parsed = {
        "süßer Senf": {"quantity": 0, "unit": None, "food": {"id": "food-Senf", "name": "Senf"}, "note": "süßer"},
        "1 EL Senf": {"quantity": 1, "unit": None, "food": {"id": "food-Senf", "name": "Senf"}},
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    sweet, plain = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    assert (sweet["food"]["name"], sweet["note"]) == ("süßer Senf", "")
    assert plain["food"]["id"] == "food-Senf"
    assert [f["name"] for f in mealie.created_foods] == ["süßer Senf"]


def test_generic_section_titles_are_dropped():
    mealie = FakeMealie(existing_foods=("Mehl", "Zucker"))
    current = [
        {"title": "Zutaten", "note": "300 g Mehl"},
        {"title": "Teig:", "note": ""},  # echte Zwischenüberschrift ohne Zeile bleibt
        {"title": "Zutaten", "note": ""},  # allgemeine Überschrift ohne Zeile fällt weg
        {"title": None, "note": "Zucker"},
    ]
    result = ingredients.structured_ingredients(mealie, current)
    assert [(row["title"], row.get("originalText")) for row in result] == [
        (None, "300 g Mehl"),
        ("Teig:", None),
        (None, "Zucker"),
    ]
    assert ingredients.without_generic_titles([{"title": "Füllung", "text": "x"}]) is None


def test_each_splits_with_quantity_and_plural_lookup():
    mealie = FakeMealie(existing_foods=("Minze", "Basilikum", "Minigurken"))
    zweige = {"id": "unit-zw", "name": "Zweige"}
    parsed = {
        "je 2 Zweiglein kleinblättrige Minze und Basilikum": {
            "quantity": 2,
            "unit": zweige,
            "food": {"id": None, "name": "kleinblättrige Minze und Basilikum"},
            "note": "je",
        },
        "½ Minigurke": {"quantity": 0.5, "unit": None, "food": {"id": None, "name": "Minigurke"}},
        "2 EL Minze und Basilikum": {"quantity": 2, "unit": None, "food": {"id": None, "name": "Minze und Basilikum"}},
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    mint, basil, cucumber, mixed_mint, mixed_basil = ingredients.structured_ingredients(
        mealie, [{"note": line} for line in parsed]
    )
    assert (mint["food"]["id"], mint["quantity"], mint["unit"], mint["note"]) == (
        "food-Minze",
        2,
        zweige,
        "kleinblättrig",
    )
    assert (basil["food"]["id"], basil["quantity"], basil["unit"]) == ("food-Basilikum", 2, zweige)
    assert basil["note"] == "kleinblättrig"  # ungebeugt, passt zu die Minze und der Basilikum
    assert cucumber["food"]["id"] == "food-Minigurken"
    # ohne "je": Menge nur an der ersten Zutat, die ganze Zeile steht in originalText
    assert (mixed_mint["food"]["id"], mixed_mint["quantity"]) == ("food-Minze", 2)
    assert (mixed_basil["food"]["id"], mixed_basil["quantity"], mixed_basil["unit"]) == ("food-Basilikum", 0, None)


def test_compound_word_taken_for_existing_unit_is_the_food():
    mealie = FakeMealie(existing_foods=("Minze", "Lollo bianco"))
    blaetter = {"id": "unit-bl", "name": "Blätter"}
    parsed = {
        "12 kleine Minzeblätter": {"quantity": 12, "unit": blaetter, "food": None, "note": "kleine"},
        "2 Blätter Lollo bianco": {
            "quantity": 2,
            "unit": blaetter,
            "food": {"id": "food-Lollo bianco", "name": "Lollo bianco"},
        },
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    mint, lettuce = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    # gezählte Blätter sind ein eigenes Lebensmittel (Nutzer: "12 Minzeblätter", nicht "12 Minze")
    assert (mint["food"]["name"], mint["unit"], mint["quantity"], mint["note"]) == ("Minzeblätter", None, 12, "kleine")
    assert lettuce["unit"] == blaetter  # echte Einheit bleibt


def test_optional_alternative_and_unit_not_repeated():
    mealie = FakeMealie(existing_foods=("Orangenlikör", "Beeren"))
    handvoll = {"id": "unit-hv", "name": "Handvoll"}
    parsed = {
        "1 EL Orangenlikör (wahlweise Orangensaft)": {
            "quantity": 1,
            "unit": {"id": "unit-el", "name": "Esslöffel"},
            "food": {"id": "food-Orangenlikör", "name": "Orangenlikör"},
        },
        "eine Handvoll Beeren nach Marktlage": {
            "quantity": 1,
            "unit": handvoll,
            "food": {"id": "food-Beeren", "name": "Beeren"},
            "note": "eine Handvoll, nach Marktlage",
        },
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    liqueur, berries = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    assert liqueur["note"] == "wahlweise Orangensaft"
    assert (berries["unit"], berries["note"]) == (handvoll, "nach Marktlage")


def test_explanation_in_parentheses_is_no_second_ingredient():
    mealie = FakeMealie(existing_foods=("Chiliflocken (Pulbiber)", "Chiliflocken"))
    line = "Pul biber (Chiliflocken)"
    mealie.parse_ingredients = lambda lines: [
        {
            "input": line,
            "ingredient": {
                "quantity": 0,
                "unit": None,
                "food": {"id": None, "name": "Pul biber"},
                "note": "Chiliflocken",
            },
        }
    ]
    rows = ingredients.structured_ingredients(mealie, [{"note": line}])
    assert [r["food"]["name"] for r in rows] == ["Chiliflocken (Pulbiber)"]


def test_unit_in_food_ranges_lists_and_linked_alias():
    mealie = FakeMealie(
        existing_foods=("Knoblauchzehe", "Limette", "Salz", "Weißfischfilet", "Chiliflocke", "Chiliflocken")
    )
    zehe = {"id": "unit-z", "name": "Zehe", "pluralName": "Zehen"}
    parsed = {
        "1 Knoblauchzehe": {"quantity": 1, "unit": zehe, "food": {"id": "food-Knoblauchzehe", "name": "Knoblauchzehe"}},
        "ca. 3–4 Limetten (für 50 ml frischen Limettensaft)": {
            "quantity": 3,
            "unit": None,
            "food": {"id": "food-Limette", "name": "Limette"},
            "note": "ca.; für 50 ml frischen Limettensaft",
        },
        "2 Weißfischfilets à 80–100 g (küchenfertig, ohne Gräten)": {
            "quantity": 2,
            "unit": None,
            "food": {"id": "food-Weißfischfilet", "name": "Weißfischfilet"},
            "note": "à 80 g, küchenfertig, ohne Gräten",
        },
        "schwarze Sesamsaat, Salz": {
            "quantity": 0,
            "unit": None,
            "food": {"id": None, "name": "schwarze Sesamsaat, Salz"},
        },
        "geröstete, gesalzene Erdnüsse": {
            "quantity": 0,
            "unit": None,
            "food": {"id": None, "name": "geröstete, gesalzene Erdnüsse"},
        },
        "1 Msp. Chiliflocken": {"quantity": 1, "unit": None, "food": {"id": "food-Chiliflocke", "name": "Chiliflocke"}},
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    garlic, limes, fish, sesame, salt, peanuts, chili = ingredients.structured_ingredients(
        mealie, [{"note": line} for line in parsed]
    )
    assert garlic["unit"] is None  # nicht "1 Zehe Knoblauchzehe"
    assert limes["note"] == "für 50 ml frischen Limettensaft, ca. 3–4"
    assert fish["note"] == "à 80–100 g, küchenfertig, ohne Gräten"
    assert (sesame["food"]["name"], salt["food"]["id"]) == ("schwarze Sesamsaat", "food-Salz")
    assert peanuts["food"]["name"] == "geröstete, gesalzene Erdnüsse"  # Beiwörter, keine zwei Zutaten
    assert chili["food"]["id"] == "food-Chiliflocken"  # Tabelle, obwohl der Parser schon verknüpft hatte


def test_list_with_quantity_and_compound_unit_word():
    mealie = FakeMealie(existing_foods=("Kümmel", "Majoran", "Lorbeerblatt", "Olivenöl"))
    tl, blatt = {"id": "unit-tl", "name": "Teelöffel"}, {"id": "unit-bl", "name": "Blatt", "pluralName": "Blätter"}
    parsed = {
        "1 TL Kümmelsaat und getrockneter Majoran": {
            "quantity": 1,
            "unit": tl,
            "food": {"id": None, "name": "Kümmelsaat und getrockneter Majoran"},
        },
        "1 Lorbeerblatt": {"quantity": 1, "unit": blatt, "food": {"id": None, "name": "Lorbeer"}},
        "bestes Olivenöl": {"quantity": 0, "unit": None, "food": {"id": None, "name": "bestes Olivenöl"}},
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    caraway, marjoram, bay, oil = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    assert (caraway["food"]["id"], caraway["quantity"], caraway["unit"]) == ("food-Kümmel", 1, tl)  # Tabelle
    assert (marjoram["food"]["id"], marjoram["quantity"], marjoram["note"]) == ("food-Majoran", 0, "getrockneter")
    assert (bay["food"]["id"], bay["unit"]) == ("food-Lorbeerblatt", None)  # nicht "1 Blatt Lorbeer"
    assert (oil["food"]["id"], oil["note"]) == ("food-Olivenöl", "bestes")
    assert mealie.created_foods == []


def test_unit_found_by_abbreviation():
    units = [{"id": "u-el", "name": "Esslöffel", "pluralName": "Esslöffel", "abbreviation": "EL"}]
    mealie = Mealie("http://mealie.invalid", "key")
    mealie._http = httpx.Client(
        base_url="http://mealie.invalid/api",
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"items": units})),
    )
    assert mealie.organizer("units", {"id": None, "name": "EL"})["id"] == "u-el"  # nicht neu angelegt


def test_unit_after_number_stays_in_note():
    gramm = {"id": "unit-g", "name": "Gramm", "abbreviation": "g"}
    kopf = {"id": "unit-k", "name": "Kopf", "pluralName": "Köpfe"}
    assert ingredients._without_unit("davon 30 g für die Sauce", gramm) == "davon 30 g für die Sauce"
    assert ingredients._without_unit("oder ½ Kopf Spitzkohl", kopf) == "oder ½ Kopf Spitzkohl"
    assert ingredients._without_unit("TL", {"name": "Teelöffel", "abbreviation": "TL"}) == ""
    assert ingredients._without_unit("eine Handvoll, nach Marktlage", {"name": "Handvoll"}) == "nach Marktlage"


def test_new_unit_compound_unit_in_food_name_and_lost_descriptor():
    """Batch 1 „Kochbuch Schneller Teller“: Einheit noch nicht in Mealie, Einheit im Namen,
    verschlucktes Beiwort, „ersatzweise“."""
    mealie = FakeMealie(existing_foods=("Lorbeerblatt", "Dill", "Bulgur", "Marmelade"))
    zweig = {"id": "unit-zw", "name": "Zweig", "pluralName": "Zweige"}
    mealie.find_organizer = lambda kind, name: (
        zweig if kind == "units" and name in ("Zweig", "Zweige") else FakeMealie.find_organizer(mealie, kind, name)
    )
    gramm = {"id": "unit-g", "name": "Gramm"}
    parsed = {
        "1 Lorbeerblatt": {
            "quantity": 1,
            "unit": {"id": None, "name": "Blatt"},
            "food": {"id": None, "name": "Lorbeer"},
        },
        "2 Rotbarschfilets à 125–150 g": {
            "quantity": 2,
            "unit": {"id": None, "name": "Filets"},
            "food": {"id": None, "name": "Rotbarsch"},
            "note": "à 125 g",
        },
        "einige Zweige Dill": {
            "quantity": 0,
            "unit": None,
            "food": {"id": None, "name": "Zweige Dill"},
            "note": "einige",
        },
        "ein paar Zweige Dill": {"quantity": 0, "unit": None, "food": {"id": None, "name": "ein paar Zweige Dill"}},
        "100 g grober Bulgur": {"quantity": 100, "unit": gramm, "food": {"id": "food-Bulgur", "name": "Bulgur"}},
        "60 g Marmelade (ersatzweise jede Beerenmarmelade)": {
            "quantity": 60,
            "unit": gramm,
            "food": {"id": "food-Marmelade", "name": "Marmelade"},
        },
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    bay, fish, dill, dill2, bulgur, jam = ingredients.structured_ingredients(
        mealie, [{"note": line} for line in parsed]
    )
    assert (bay["food"]["id"], bay["unit"]) == ("food-Lorbeerblatt", None)  # nicht „1 Blatt Lorbeer“
    assert (fish["food"]["name"], fish["unit"], fish["note"]) == ("Rotbarschfilets", None, "à 125–150 g")
    assert (dill["food"]["id"], dill["unit"], dill["note"]) == ("food-Dill", zweig, "einige")
    assert (dill2["food"]["id"], dill2["unit"], dill2["note"]) == ("food-Dill", zweig, "ein paar")
    assert (bulgur["food"]["id"], bulgur["note"]) == ("food-Bulgur", "grober")
    assert jam["note"] == "ersatzweise jede Beerenmarmelade"
    assert mealie.created_units == []


def test_batch2_alternatives_explanations_adjectives_and_parts():
    """Batch 2 „Kochbuch Schneller Teller“: ganze Alternative, Erklärung in Klammern, gebeugte
    Adjektive, „Schale einer …“, Wortrest „er“ vorn."""
    mealie = FakeMealie(
        existing_foods=("Saiblingsfilets", "Pasta", "Butter", "Maisgrieß", "Polenta", "Zitrone", "Feta")
    )
    gramm = {"id": "unit-g", "name": "Gramm"}
    cm = {"id": "unit-cm", "name": "cm"}
    parsed = {
        "200 g Saiblingsfilets, grätenfrei (stattdessen auch Forellenfilet, Felchen oder Eglifilet)": {
            "quantity": 200,
            "unit": gramm,
            "food": {"id": "food-Saiblingsfilets", "name": "Saiblingsfilets"},
            "note": "grätenfrei",
        },
        "50 g Pasta, empfehlenswert z. B. Lasagne-Platten oder Cannelloni": {
            "quantity": 50,
            "unit": gramm,
            "food": {"id": "food-Pasta", "name": "Pasta"},
            "note": "empfehlenswert z. B.",
        },
        "40 g gesalzene Butter": {
            "quantity": 40,
            "unit": gramm,
            "food": {"id": "food-Butter", "name": "Butter"},
            "note": "gesalzen",
        },
        "75 g Maisgrieß (Polenta)": {
            "quantity": 75,
            "unit": gramm,
            "food": {"id": "food-Maisgrieß", "name": "Maisgrieß"},
            "note": "Polenta",
        },
        "2 cm Schale einer unbehandelten Zitrone": {
            "quantity": 2,
            "unit": cm,
            "food": {"id": None, "name": "Schale einer unbehandelten Zitrone"},
        },
        "60 g eingelegter Feta": {
            "quantity": 60,
            "unit": gramm,
            "food": {"id": None, "name": "er Feta"},
            "note": "eingelegt",
        },
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    rows = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    fish, pasta, butter, grits, zest, feta = rows  # keine zweite Zeile „Polenta“
    assert fish["note"] == "grätenfrei, stattdessen auch Forellenfilet, Felchen oder Eglifilet"
    assert pasta["note"] == "empfehlenswert z. B. Lasagne-Platten oder Cannelloni"
    assert butter["note"] == "gesalzen"  # nicht „gesalzene, gesalzen“
    assert (grits["food"]["id"], grits["note"]) == ("food-Maisgrieß", "Polenta")
    assert (zest["food"]["id"], zest["unit"], zest["note"]) == ("food-Zitrone", cm, "unbehandelten, Schale")
    assert (feta["food"]["id"], feta["note"]) == ("food-Feta", "eingelegt")
    assert mealie.created_foods == []


def test_approved_new_unit_is_created_from_food_name():
    mealie = FakeMealie(existing_foods=("Schnittlauch",))
    parsed = {
        "einige Halme Schnittlauch": {
            "quantity": 0,
            "unit": None,
            "food": {"id": None, "name": "Halme Schnittlauch"},
            "note": "einige",  # so liefert es Mealies Parser
        }
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    (row,) = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    assert (row["food"]["id"], row["unit"]["name"], row["note"]) == ("food-Schnittlauch", "Halm", "einige")
    assert mealie.created_units == [{"id": "unit-Halm", "name": "Halm"}] and mealie.created_foods == []


def test_ligature_and_partial_alternative_replaced():
    mealie = FakeMealie(existing_foods=("Tacofladen",))
    line = "8–10 kleine Taco\ufb02aden (oder 4–6 große Taco\ufb02aden)"
    clean = line.replace("\ufb02", "fl")
    parsed = {
        clean: {
            "quantity": 8,
            "unit": None,
            "food": {"id": "food-Tacofladen", "name": "Tacofladen"},
            "note": "kleine, alternativ 4–6",
        }
    }
    mealie.parse_ingredients = lambda lines: [{"input": x, "ingredient": parsed[x]} for x in lines]
    (row,) = ingredients.structured_ingredients(mealie, [{"note": line}])
    assert row["originalText"] == clean
    assert row["note"] == "kleine, oder 4–6 große Tacofladen, 8–10"


def test_unit_equal_to_food_and_alias_variants(tmp_path):
    mealie = FakeMealie(existing_foods=("Knoblauchzehe", "Zupfsalat", "Lammkotelett"))
    parsed = {
        "½ Knoblauchzehe": {
            "quantity": 0.5,
            "unit": {"id": None, "name": "Knoblauchzehe"},
            "food": {"id": "food-Knoblauchzehe", "name": "Knoblauchzehe"},
        },
        "20 g bunte Zupfsalatmischung": {
            "quantity": 20,
            "unit": {"id": "unit-g", "name": "Gramm"},
            "food": {"id": None, "name": "bunte Zupfsalatmischung"},
        },
        "6 Lammstielkoteletts": {"quantity": 6, "unit": None, "food": {"id": None, "name": "Lammstielkoteletts"}},
    }
    aliases = tmp_path / "aliases.csv"
    aliases.write_text(
        "name,food,note\nbunte Zupfsalat-mischung,Zupfsalat,bunt\nLammstielkotelett,Lammkotelett,Stiel\n"
    )
    mealie.parse_ingredients = lambda lines: [{"input": x, "ingredient": parsed[x]} for x in lines]
    original = ingredients.FOOD_ALIASES_FILE
    ingredients.load_food_aliases.__defaults__ = (aliases,)
    try:
        garlic, salad, lamb = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    finally:
        ingredients.load_food_aliases.__defaults__ = (original,)
    assert (garlic["food"]["id"], garlic["unit"]) == ("food-Knoblauchzehe", None)
    assert (salad["food"]["id"], salad["note"]) == ("food-Zupfsalat", "bunt")
    assert (lamb["food"]["id"], lamb["note"]) == ("food-Lammkotelett", "Stiel")
    assert mealie.created_units == [] and mealie.created_foods == []


def test_alias_with_split_adjective_and_hyphen_enumeration(tmp_path):
    mealie = FakeMealie(existing_foods=("Bio-Zitrone",))
    parsed = {
        "1 TL abgeriebene Bio-Zitronenschale": {
            "quantity": 1,
            "unit": {"id": "unit-TL", "name": "Teelöffel"},
            "food": {"id": None, "name": "Bio-Zitronenschale"},
            "note": "abgeriebene",  # so liefert es Mealies Parser
        },
        "75–100 g Somen-, Ramen- oder Udon-Nudeln": {
            "quantity": 75,
            "unit": {"id": "unit-g", "name": "Gramm"},
            "food": {"id": None, "name": "Somen-, Ramen- oder Udon-Nudeln"},
            "note": "Ramen- oder Udon-Nudeln",
        },
    }
    aliases = tmp_path / "aliases.csv"
    aliases.write_text(
        "name,food,note\nabgeriebene Bio-Zitronenschale,Bio-Zitrone,abgeriebene Schale\n"
        '"Somen-, Ramen- oder Udon-Nudeln",Somen-Nudeln,oder Ramen- oder Udon-Nudeln\n'
    )
    mealie.parse_ingredients = lambda lines: [{"input": x, "ingredient": parsed[x]} for x in lines]
    original = ingredients.FOOD_ALIASES_FILE
    ingredients.load_food_aliases.__defaults__ = (aliases,)
    try:
        lemon, noodles = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    finally:
        ingredients.load_food_aliases.__defaults__ = (original,)
    assert (lemon["food"]["id"], lemon["note"]) == ("food-Bio-Zitrone", "abgeriebene Schale")
    assert noodles["food"]["name"].startswith("Somen-Nudel")
    assert noodles["note"] == "oder Ramen- oder Udon-Nudeln, 75–100"


def test_existing_food_finds_plural_name():
    mealie = FakeMealie(existing_foods=("Hokkaidokürbisse", "Cranberrys", "Röstzwiebeln"))
    for name, found in (
        ("Hokkaidokürbis", "Hokkaidokürbisse"),
        ("Cranberry", "Cranberrys"),
        ("Röstzwiebel", "Röstzwiebeln"),
    ):
        assert ingredients.existing_food(mealie, name)["name"] == found


def test_batch5_singular_alias_ground_descriptor_own_food(tmp_path):
    mealie = FakeMealie(existing_foods=("Ingwer", "Kardamom", "eingelegter Sushi-Ingwer"))
    parsed = {
        "20 g Ingwerknolle": {
            "quantity": 20,
            "unit": {"id": "unit-g", "name": "Gramm"},
            "food": {"id": None, "name": "Ingwerknolle"},
        },
        "1 Msp. gemahlener Kardamom": {
            "quantity": 1,
            "unit": {"id": "unit-Msp", "name": "Msp"},
            "food": {"id": None, "name": "gemahlener Kardamom"},
        },
        "250 ml dunkles Malzbier": {
            "quantity": 250,
            "unit": {"id": "unit-ml", "name": "Milliliter"},
            "food": {"id": None, "name": "Malzbier"},
            "note": "dunkles",  # so liefert es Mealies Parser
        },
        "50 g eingelegter Sushi-Ingwer": {
            "quantity": 50,
            "unit": {"id": "unit-g", "name": "Gramm"},
            "food": {"id": "food-eingelegter Sushi-Ingwer", "name": "eingelegter Sushi-Ingwer"},
        },
    }
    aliases, approved = tmp_path / "aliases.csv", tmp_path / "approved.csv"
    aliases.write_text("name,food,note\nIngwerknollen,Ingwer,Knolle\n")
    approved.write_text("name\ndunkles Malzbier\nPorree\n")
    mealie.parse_ingredients = lambda lines: [{"input": x, "ingredient": parsed[x]} for x in lines]
    originals = ingredients.load_food_aliases.__defaults__, ingredients.load_own_foods.__defaults__
    ingredients.load_food_aliases.__defaults__, ingredients.load_own_foods.__defaults__ = (aliases,), (approved,)
    try:
        ginger, cardamom, beer, sushi = ingredients.structured_ingredients(mealie, [{"note": x} for x in parsed])
    finally:
        ingredients.load_food_aliases.__defaults__, ingredients.load_own_foods.__defaults__ = originals
    assert (ginger["food"]["id"], ginger["note"]) == ("food-Ingwer", "Knolle")
    assert (cardamom["food"]["id"], cardamom["note"]) == ("food-Kardamom", "gemahlener")
    assert (beer["food"]["name"], beer["note"]) == ("dunkles Malzbier", "")
    assert sushi["note"] == ""


def test_garbled_parse_retried_name_words_and_range_not_repeated():
    mealie = FakeMealie(existing_foods=("eingelegter Sushi-Ingwer", "Schlagsahne"))
    good = {
        "50 g eingelegter Sushi-Ingwer": {
            "quantity": 50,
            "unit": {"id": "unit-g", "name": "Gramm"},
            "food": {"id": "food-eingelegter Sushi-Ingwer", "name": "eingelegter Sushi-Ingwer"},
            "note": "eingelegter",  # so liefert es Mealies Parser
        },
        "25–50 ml Schlagsahne": {
            "quantity": 25,
            "unit": {"id": "unit-ml", "name": "Milliliter"},
            "food": {"id": "food-Schlagsahne", "name": "Schlagsahne"},
            "note": "25–50 ml",
        },
    }
    garbled = {**good, "25–50 ml Schlagsahne": {**good["25–50 ml Schlagsahne"], "food": {"id": None, "name": "\r6l"}}}
    answers = iter([garbled, good])
    mealie.parse_ingredients = lambda lines: [{"input": x, "ingredient": a[x]} for a in [next(answers)] for x in lines]
    sushi, cream = ingredients.structured_ingredients(mealie, [{"note": x} for x in good])
    assert sushi["note"] == ""
    assert (cream["food"]["id"], cream["note"]) == ("food-Schlagsahne", "25–50 ml")
    mealie.parse_ingredients = lambda lines: [{"input": x, "ingredient": garbled[x]} for x in lines]
    with pytest.raises(RuntimeError):
        ingredients.structured_ingredients(mealie, [{"note": x} for x in good])


def test_unit_at_start_of_compound_word():
    # Batch 6, R141: Parser zerlegt "Bundmöhren" in Einheit "Bund" + Möhre; das ganze Wort gilt,
    # food_aliases.csv ordnet es dann zu (Bundmöhren -> Möhre)
    mealie = FakeMealie(existing_foods=("Möhre",))
    parsed = {
        "2 junge Bundmöhren": {
            "quantity": 2,
            "unit": {"id": "unit-bund", "name": "Bund"},
            "food": {"id": "food-Möhre", "name": "Möhre"},
            "note": "junge",
        },
        "1 Bund Möhren": {
            "quantity": 1,
            "unit": {"id": "unit-bund", "name": "Bund"},
            "food": {"id": "food-Möhre", "name": "Möhre"},
        },
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    young, bunch = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    assert (young["quantity"], young["unit"], young["food"]["name"], young["note"]) == (2, None, "Möhre", "junge")
    assert (bunch["unit"]["name"], bunch["food"]["name"]) == ("Bund", "Möhre")  # Einheit steht als Wort da
    assert mealie.created_foods == []


def test_unit_after_hyphen_is_its_own_word():
    # Batch 6, R139: "Yufkateig-Platten" - Einheit Platte steht hinter dem Bindestrich als eigenes Wort,
    # also kein zusammengesetztes Lebensmittel "Yufkateig-Platten"
    mealie = FakeMealie(existing_foods=("Yufka",))  # food_aliases.csv: Yufkateig -> Yufka
    line = "2 Yufkateig-Platten »für Börek«"
    parsed = {
        "quantity": 2,
        "unit": {"id": "unit-platte", "name": "Platte", "pluralName": "Platten"},
        "food": {"id": None, "name": "Yufkateig"},
        "note": "für Börek",
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed}]
    (row,) = ingredients.structured_ingredients(mealie, [{"note": line}])
    assert (row["quantity"], row["unit"]["name"], row["food"]["name"]) == (2, "Platte", "Yufka")
    assert "für Börek" in row["note"]


def test_count_times_piece_weight():
    # Batch 8, R183: Parser liefert ein falsches Lebensmittel (Fischfilet), der Name aus der Zeile
    # darf nicht "x 80 g Hirschfilet" heißen
    mealie = FakeMealie(existing_foods=("Fischfilet",))
    line = "2 x 80 g Hirschfilet"
    parsed = {"quantity": 2, "unit": None, "food": {"id": "food-Fischfilet", "name": "Fischfilet"}, "note": "je 80 g"}
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed}]
    (row,) = ingredients.structured_ingredients(mealie, [{"note": line}])
    assert (row["quantity"], row["food"]["name"], row["note"]) == (2, "Hirschfilet", "je 80 g")


def test_second_food_in_note_after_descriptor_and_alias():
    # Batch 6, R133: Hinweis "etwas; und Zitronenschalenabrieb" - "etwas" gehört zum Zitronensaft,
    # Zitronenschalenabrieb ist per food_aliases.csv Zitrone
    mealie = FakeMealie(existing_foods=("Zitronensaft", "Zitrone"))
    line = "etwas Zitronensaft und Zitronenschalenabrieb"
    parsed = {
        line: {
            "quantity": 0,
            "unit": None,
            "food": {"id": "food-Zitronensaft", "name": "Zitronensaft"},
            "note": "etwas; und Zitronenschalenabrieb",
        }
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    juice, zest = ingredients.structured_ingredients(mealie, [{"note": line}])
    assert (juice["food"]["name"], juice["note"]) == ("Zitronensaft", "etwas")
    assert zest["food"]["name"] == "Zitrone"
    assert mealie.created_foods == []


def test_alternative_clause_not_in_name_or_twice_in_note():
    # Batch 6, R130: "z. B. …" einmal im Hinweis, nicht im Namen des neuen Lebensmittels
    mealie = FakeMealie(existing_foods=())
    line = "einige Zweige Bittersalat, z. B. Rauke oder Frisèe"
    zweig = {"id": "unit-zweig", "name": "Zweig", "pluralName": "Zweige"}
    for food_name, note in (("Bittersalat", "einige; z. B."), ("Bittersalat, z. B. Rauke oder Frisèe", "einige")):
        parsed = {"quantity": 0, "unit": zweig, "food": {"id": None, "name": food_name}, "note": note}
        mealie.parse_ingredients = lambda lines, parsed=parsed: [{"input": x, "ingredient": parsed} for x in lines]
        (row,) = ingredients.structured_ingredients(mealie, [{"note": line}])
        assert (row["food"]["name"], row["note"]) == ("Bittersalat", "einige, z. B. Rauke oder Frisèe")
    mealie.find_organizer = lambda kind, name: zweig if kind == "units" and name == "Zweige" else None
    whole = {"quantity": 0, "unit": None, "food": None, "note": line}  # ganze Zeile im Hinweis
    mealie.parse_ingredients = lambda lines: [{"input": x, "ingredient": whole} for x in lines]
    (row,) = ingredients.structured_ingredients(mealie, [{"note": line}])
    assert (row["unit"]["name"], row["food"]["name"]) == ("Zweig", "Bittersalat")
    assert row["note"] == "einige, z. B. Rauke oder Frisèe"
    assert ingredients._without_alternative("Somen-, Ramen- oder Udon-Nudeln") == (
        "Somen-, Ramen- oder Udon-Nudeln",
        "",
    )
    assert ingredients._without_alternative("Wasabi-Salat oder Mizuna-Salat") == ("Wasabi-Salat", "oder Mizuna-Salat")
    assert ingredients._without_alternative("Yakisoba- oder Mie-Bratnudeln") == ("Yakisoba- oder Mie-Bratnudeln", "")


def test_young_is_descriptor_but_young_cheese_is_a_variety():
    # Nutzer: bei Möhren ist "jung" wie "frisch", junger Gouda ist eine Sorte (food_aliases.csv)
    assert ingredients.split_descriptors("junge Bundmöhren") == ("Bundmöhren", "junge")
    mealie = FakeMealie(existing_foods=("Möhre", "Gouda"))
    parsed = {
        "2 junge Bundmöhren": {"quantity": 2, "unit": None, "food": {"id": None, "name": "junge Bundmöhren"}},
        "100 g junger Gouda": {
            "quantity": 100,
            "unit": {"id": "unit-g", "name": "Gramm"},
            "food": {"id": None, "name": "junger Gouda"},
        },
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    carrots, cheese = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    assert (carrots["food"]["name"], carrots["note"]) == ("Möhre", "junge")
    assert (cheese["food"]["name"], cheese["note"]) == ("junger Gouda", "")


def test_book_spellings_of_units_are_not_part_of_the_food():
    pack = {"name": "Packung", "pluralName": "Packungen", "abbreviation": "Pck"}
    drop = {"name": "Tropfen", "pluralName": "Tropfen", "abbreviation": ""}
    assert ingredients._food_text("1 Pk. Gyoza-Teigblätter (TK, siehe Tipp)", {"unit": pack}) == "Gyoza-Teigblätter"
    assert ingredients._drop_unit_word("Pk. Gyoza-Teigblätter", pack) == "Gyoza-Teigblätter"
    assert ingredients._drop_unit_word("Tröpfchen Reisessig", drop) == "Reisessig"
    assert ingredients._drop_unit_word("Pk. Gyoza-Teigblätter", drop) == "Pk. Gyoza-Teigblätter"
    pck = {"name": "Pck", "pluralName": "Pck", "abbreviation": ""}  # so heißt die Einheit in Mealie
    assert ingredients._food_text("1 Pk. Gyoza-Teigblätter", {"unit": pck}) == "Gyoza-Teigblätter"


def test_alias_note_with_alternative_is_kept_whole():
    assert ingredients._with_alias_note("oder Reisessig", "oder Weißweinessig") == "oder Reisessig"
    assert ingredients._with_alias_note("oder rote", "oder rote Miso-Paste, 80–100") == "oder rote, 80–100"
    assert ingredients._with_alias_note("mild", "hell") == "mild, hell"  # ohne Alternative wie bisher
    assert ingredients._with_alias_note("oder Erdnussbutter", "oder Erdnussbutter nach Belieben, 1–2") == (
        "oder Erdnussbutter, nach Belieben, 1–2"
    )


def test_note_phrase_and_scattered_note_stay_out_of_the_food():
    # Plural auf -er und Bindestriche: Parser-Lebensmittel steht doch in der Zeile
    assert ingredients._names_food("Soja-Ei", "2–4 Soja-Eier, nach Belieben (s. S. 120)")
    assert ingredients._names_food("Wasabipaste", "Wasabi-Paste (s. S. 11) nach Belieben")
    assert ingredients._names_food("Minuten-Schnitzel vom Schwein", "4 kleine Minutenschnitzel vom Schwein, à ca. 50 g")
    assert not ingredients._names_food("Reisweinessig", "2 EL Reis- oder 1–2 EL Weißweinessig")
    assert ingredients._names_food("Nori", "½ Nori-Blatt")  # Wortteil vor dem Bindestrich
    # Hinweis steht nicht am Stück in der Zeile
    line = "4 kleine Minutenschnitzel vom Schwein, à ca. 50 g"
    assert ingredients._food_text(line, {"note": "kleine, à ca. 50 g"}) == "Minutenschnitzel vom Schwein"
    assert ingredients._food_text("Wasabi-Paste (s. S. 11) nach Belieben", {"note": "s. S. 11; nach Belieben"}) == (
        "Wasabi-Paste"
    )
    # "nach Belieben" ist nie eine zweite Zutat, auch wenn es versehentlich als Lebensmittel existiert
    mealie = FakeMealie(existing_foods=("Salz", "nach Belieben"))
    assert ingredients._note_foods("nach Belieben", mealie) is None


def test_inferred_page_number_from_both_neighbours():
    def page(number):
        return {"analysis": {"printed_page_number": number}}

    # Buch 2: S. 134 (Karaage), zwei Fotoseiten, S. 137 (Saibling-Karaage)
    pages = {"P067": page(134), "P068": page(None), "P069": page(None), "P070": page(137)}
    assert planning.inferred_page_number("P068", pages) == 135
    assert planning.inferred_page_number("P069", pages) == 136
    pages["P070"] = page(140)  # Lücke oder Doppelaufnahme dazwischen: lieber keine Zahl
    assert planning.inferred_page_number("P069", pages) is None


def _synced(tmp_path, **row_changes):
    """Ein importiertes Rezept mit Infokasten von Mealie vor unseren Notizen."""
    pages = _pages(tmp_path)
    mealie, state = FakeMealie(), tmp_path / "imported.json"
    importer.run(mealie, [planning.build_plan(_row(), "B", tmp_path, pages, {})], state)
    mealie.recipes["rezept-1"]["notes"].insert(0, {"title": "", "text": "Infokasten aus dem Buch"})
    plan = planning.build_plan(_row(**row_changes), "B", tmp_path, pages, {})
    return mealie, state, plan


def test_sync_replaces_only_our_notes_and_sets_servings(tmp_path):
    mealie, state, plan = _synced(tmp_path, notes="Zubereitung: länger köcheln | Zubereitung: mehr Salz", servings="4")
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


def test_sync_photo_backs_up_old_image(tmp_path):
    mealie, state, plan = _synced(tmp_path, photo_page="P003")
    sync.sync(mealie, state, [plan], {"R001"}, photo=True)
    assert mealie.recipes["rezept-1"]["photo"] == tmp_path / "previews/a3.jpg"
    backup = json.loads((tmp_path / "sync-backup.json").read_text())
    assert (tmp_path / backup[0]["image"]).read_bytes() == b"altes-bild"


def test_sync_leaves_checked_recipes_alone(tmp_path):
    mealie, state, plan = _synced(tmp_path, notes="Zubereitung: anders")
    mealie.recipes["rezept-1"]["tags"].remove("ungeprüft")
    before = copy.deepcopy(mealie.recipes["rezept-1"])
    assert "geprüft" in sync.sync(mealie, state, [plan], None)[0]
    assert mealie.recipes["rezept-1"] == before
    sync.sync(mealie, state, [plan], None, force=True)
    assert mealie.recipes["rezept-1"]["notes"][-1] == {"title": "Zubereitung", "text": "anders"}


CHAPTERS = [(16, "Snacks, Salate, Starter"), (76, "Sushi & Rice Dishes")]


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
    plan = planning.build_plan(_row(), "B", tmp_path, _pages(tmp_path), {}, chapters=CHAPTERS)
    assert plan.chapter == "Snacks, Salate, Starter"
    assert plan.tags == ["Buch: B", "ungeprüft", "lecker", "Kapitel: Snacks, Salate, Starter"]
    assert planning.build_plan(_row(), "B", tmp_path, _pages(tmp_path), {}).chapter is None


def test_sync_chapter_only_also_for_checked_recipes(tmp_path):
    mealie, state, _ = _synced(tmp_path)
    mealie.recipes["rezept-1"]["tags"].remove("ungeprüft")  # Buch abgeschlossen
    notes = copy.deepcopy(mealie.recipes["rezept-1"]["notes"])
    plan = planning.build_plan(
        _row(notes="Zubereitung: anders"), "B", tmp_path, _pages(tmp_path), {}, chapters=CHAPTERS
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
    moved = planning.build_plan(_row(page="80"), "B", tmp_path, _pages(tmp_path), {}, chapters=CHAPTERS)
    sync.sync(mealie, state, [moved], None, book_only=True)
    assert recipe["tags"] == ["Buch: B", "lecker", "Kapitel: Sushi & Rice Dishes"]


def test_sync_without_chapters_leaves_chapter_tags(tmp_path):
    mealie, state, plan = _synced(tmp_path)
    mealie.tags["Kapitel: von Hand"] = "id-hand"
    mealie.recipes["rezept-1"]["tags"].append("Kapitel: von Hand")
    assert sync.sync(mealie, state, [plan], None) == ["R001 rezept-1: passt"]
    assert "keine Buchdaten" in sync.sync(mealie, state, [plan], None, book_only=True)[0]
    assert "Kapitel: von Hand" in mealie.recipes["rezept-1"]["tags"]


def test_sync_adds_chapter_tag_with_notes(tmp_path):
    mealie, state, _ = _synced(tmp_path)
    plan = planning.build_plan(_row(servings="4"), "B", tmp_path, _pages(tmp_path), {}, chapters=CHAPTERS)
    log = sync.sync(mealie, state, [plan], None)
    assert "  + Tag Kapitel: Snacks, Salate, Starter" in log and "  Portionen: 4" in log
    assert mealie.recipes["rezept-1"]["tags"][-1] == "Kapitel: Snacks, Salate, Starter"


def test_sync_chapter_on_merged_duplicate_keeps_exact_rollback(tmp_path):
    mealie, web = _with_web_recipe()
    original = copy.deepcopy(web)
    state = tmp_path / "imported.json"
    importer.run(
        mealie,
        [planning.build_plan(_row(title="Linsensuppe"), "B", tmp_path, _pages(tmp_path), {})],
        state,
        merge_existing=True,
    )

    plan = planning.build_plan(_row(title="Linsensuppe"), "B", tmp_path, _pages(tmp_path), {}, chapters=CHAPTERS)
    sync.sync(mealie, state, [plan], None, book_only=True)
    assert web["tags"][-1] == "Kapitel: Snacks, Salate, Starter"

    log = importer.rollback(mealie, state, None, force=False, dry_run=False)  # ohne force: gilt als unsere Ergänzung
    assert web == original
    assert "Kapitel: Snacks, Salate, Starter" not in mealie.tags
    assert log[-1].startswith("Ausgangszustand vollständig wiederhergestellt")


def test_suspended_hyphen_is_written_out_for_the_parser():
    assert ingredients.expand_suspended_hyphen("Daikon- und Shiso-Kresse") == "Daikon-Kresse und Shiso-Kresse"
    assert ingredients.expand_suspended_hyphen("Somen-, Ramen- oder Udon-Nudeln") == "Somen-, Ramen- oder Udon-Nudeln"
    assert ingredients.expand_suspended_hyphen("einige Zweige Wasabi- oder Mizuna-Salat") == (
        "einige Zweige Wasabi-Salat oder Mizuna-Salat"
    )
    mealie = FakeMealie(existing_foods=("Daikon-Kresse", "Shiso-Kresse"))
    seen = []

    def parse(lines):
        seen.extend(lines)
        food = {"id": "food-Daikon-Kresse", "name": "Daikon-Kresse"}
        return [
            {"input": lines[0], "ingredient": {"quantity": 0, "unit": None, "food": food, "note": "und Shiso-Kresse"}}
        ]

    mealie.parse_ingredients = parse
    rows = ingredients.structured_ingredients(mealie, [{"note": "Daikon- und Shiso-Kresse"}])
    assert seen == ["Daikon-Kresse und Shiso-Kresse"]
    assert [r["food"]["name"] for r in rows] == ["Daikon-Kresse", "Shiso-Kresse"]
    assert {r["originalText"] for r in rows} == {"Daikon- und Shiso-Kresse"}  # Buchtext bleibt


def test_optional_range_and_leftover_hyphen_of_lieblings():
    mealie = FakeMealie(existing_foods=())
    parsed = {
        "optional: 2–3 Tropfen Knoblauchöl": {
            "quantity": 2,
            "unit": {"id": "unit-tr", "name": "Tropfen"},
            "food": {"id": None, "name": "Knoblauchöl"},
            "note": "optional",
        },
        "Lieblings-Tsukemono (z. B. Menma)": {
            "quantity": 0,
            "unit": None,
            "food": {"id": None, "name": "-Tsukemono"},
            "note": "z. B. Menma",
        },
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    oil, pickles = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    assert (oil["quantity"], oil["note"]) == (2, "optional, 2–3")
    assert pickles["food"]["name"] == "Tsukemono"
    parsed["Lieblings-Tsukemono (z. B. Menma)"]["food"] = {"id": "food--Tsukemono", "name": "-Tsukemono"}
    _, pickles = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    assert pickles["food"]["name"] == "Tsukemono"  # kaputter Name aus einem früheren Lauf gilt nicht


def test_shared_noun_alternative_and_leading_colon():
    mealie = FakeMealie(existing_foods=("Miso-Paste",))
    parsed = {
        "100 g helle oder hellbraune Miso-Paste": {
            "quantity": 100,
            "unit": {"id": "unit-g", "name": "Gramm"},
            "food": {"id": None, "name": "helle oder hellbraune Miso-Paste"},  # so liefert es der Parser
        },
        "optional: Mayu-Testöl (s. S. 103)": {
            "quantity": 0,
            "unit": None,
            "food": {"id": None, "name": ": Mayu-Testöl"},
            "note": "optional, Mayu, s. S. 103",
        },
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    miso, oil = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    assert (miso["food"]["name"], miso["note"]) == ("Miso-Paste", "helle oder hellbraune")
    assert ingredients._without_alternative("rote oder braune Miso-Paste") == ("Miso-Paste", "rote oder braune")
    assert oil["food"]["name"] == "Mayu-Testöl"  # Name nicht in food_aliases.csv


def test_load_authors_and_descriptions(tmp_path):
    assert planning.load_authors(tmp_path) == [] and planning.load_descriptions(tmp_path) == {}
    (tmp_path / "authors.txt").write_text("Stevan Paul\n\n")
    (tmp_path / "descriptions.csv").write_text('recipe_id,description\nr001,"Curry gehört in ...\n\nZweiter Absatz"\n')
    assert planning.load_authors(tmp_path) == ["Stevan Paul"]
    assert planning.load_descriptions(tmp_path) == {"R001": "Curry gehört in ...\n\nZweiter Absatz"}


def test_import_sets_author_tag_and_read_description(tmp_path):
    mealie = FakeMealie()
    plan = planning.build_plan(
        _row(), "B", tmp_path, _pages(tmp_path), {}, authors=["Stevan Paul"], descriptions={"R001": "Aus dem Buch."}
    )
    assert "Autor: Stevan Paul" in plan.tags
    assert "Einleitungstext" in plan.hint
    state = tmp_path / "imported.json"
    importer.run(mealie, [plan], state)
    slug = json.loads(state.read_text())["recipes"]["R001"]
    assert mealie.recipes[slug]["description"] == "Aus dem Buch."


def test_sync_book_data_sets_author_and_description_with_backup(tmp_path):
    mealie, state, _ = _synced(tmp_path)
    recipe = mealie.recipes["rezept-1"]
    recipe["tags"].remove("ungeprüft")  # geprüft: Buchdaten gehen trotzdem
    recipe["description"] = "Von der KI ausgedacht."
    plan = planning.build_plan(
        _row(),
        "B",
        tmp_path,
        _pages(tmp_path),
        {},
        authors=["Stevan Paul"],
        descriptions={"R001": "Curry gehört in ..."},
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
    mealie, web = _with_web_recipe()
    web["description"] = "Fremder Text"
    state = tmp_path / "imported.json"
    importer.run(
        mealie,
        [planning.build_plan(_row(title="Linsensuppe"), "B", tmp_path, _pages(tmp_path), {})],
        state,
        merge_existing=True,
    )
    plan = planning.build_plan(
        _row(title="Linsensuppe"), "B", tmp_path, _pages(tmp_path), {}, authors=["A"], descriptions={"R001": "Buch"}
    )
    sync.sync(mealie, state, [plan], None, book_only=True)
    assert web["description"] == "Fremder Text" and web["tags"][-1] == "Autor: A"


def test_sync_keeps_chapter_and_author_tags_of_other_books(tmp_path):
    mealie, state, _ = _synced(tmp_path)
    recipe = mealie.recipes["rezept-1"]
    for tag in ("Kapitel: Aus Buch 2", "Autor: Andere Autorin", "Kapitel: Sushi & Rice Dishes"):
        mealie.tags[tag] = f"id-{tag}"
        recipe["tags"].append(tag)
    plan = planning.build_plan(_row(), "B", tmp_path, _pages(tmp_path), {}, chapters=CHAPTERS, authors=["Stevan Paul"])
    log = sync.sync(mealie, state, [plan], None, book_only=True, foreign_chapters={"rezept-1": {"Kapitel: Aus Buch 2"}})
    assert "  - Tag Kapitel: Sushi & Rice Dishes" in log  # anderes Kapitel dieses Buchs: korrigiert
    assert "Kapitel: Aus Buch 2" in recipe["tags"] and "Autor: Andere Autorin" in recipe["tags"]
    assert {"Kapitel: Snacks, Salate, Starter", "Autor: Stevan Paul"} <= set(recipe["tags"])


def test_import_drops_chapter_tags_chosen_by_mealies_ai(tmp_path):
    mealie = FakeMealie(existing_tags=("Kapitel: 30 Minuten", "Dashi"))
    mealie.ai_tags = ["Kapitel: 30 Minuten", "Dashi"]
    plan = planning.build_plan(_row(), "B", tmp_path, _pages(tmp_path), {}, chapters=CHAPTERS)
    importer.run(mealie, [plan], tmp_path / "imported.json")
    tags = mealie.recipes["rezept-1"]["tags"]
    assert "Kapitel: 30 Minuten" not in tags and "Kapitel: Snacks, Salate, Starter" in tags
    assert "Dashi" in tags  # andere Schlagworte der KI bleiben


def test_sync_removes_stray_chapter_of_other_book_from_own_recipe(tmp_path):
    mealie, state, _ = _synced(tmp_path)
    recipe = mealie.recipes["rezept-1"]
    mealie.tags["Kapitel: 30 Minuten"] = "id-30"
    recipe["tags"].append("Kapitel: 30 Minuten")  # von Mealies KI beim Import gewählt
    plan = planning.build_plan(_row(), "B", tmp_path, _pages(tmp_path), {}, chapters=CHAPTERS)
    log = sync.sync(mealie, state, [plan], None, book_only=True, foreign_chapters={})
    assert "  - Tag Kapitel: 30 Minuten" in log
    assert "Kapitel: 30 Minuten" not in recipe["tags"]


def test_approximate_single_amount_drops_ca():
    line = "ca. 400 g Pimientos de Padrón (Bratpaprika)"
    assert ingredients._with_range("ca., Bratpaprika", line) == "Bratpaprika"
    assert ingredients._with_range("ca. 400 g, Bratpaprika", line) == "Bratpaprika"
    assert ingredients._with_range("ca.", "ca. 150 g Bayonne-Schinken") == ""
    assert ingredients._with_range("ca. 400, Bratpaprika", line) == "Bratpaprika"
    assert ingredients._with_range("ca. 3–4", "ca. 3–4 Limetten") == "ca. 3–4"  # Spanne wie bisher


def test_mark_checked_removes_unchecked_and_batch_tags_with_backup(tmp_path):
    mealie, state, _ = _synced(tmp_path)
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
    mealie, web = _with_web_recipe()
    original = copy.deepcopy(web)
    state = tmp_path / "imported.json"
    plan = planning.build_plan(_row(title="Linsensuppe"), "B", tmp_path, _pages(tmp_path), {})
    plan.tags.append("Batch 2")
    importer.run(mealie, [plan], state, merge_existing=True)
    assert "Batch 2" in web["tags"]
    importer.mark_checked(mealie, state)
    assert "Batch 2" not in web["tags"]
    importer.rollback(mealie, state, None, force=False, dry_run=False)
    assert web == original


def test_mark_checked_refreshes_fingerprint_after_other_book_removed_batch_tag(tmp_path):
    mealie, web = _with_web_recipe()
    original = copy.deepcopy(web)
    state = tmp_path / "imported.json"
    plan = planning.build_plan(_row(title="Linsensuppe"), "B", tmp_path, _pages(tmp_path), {})
    plan.tags.append("Batch 3")
    importer.run(mealie, [plan], state, merge_existing=True)
    web["tags"].remove("Batch 3")  # Freigabe des anderen Buchs hat ihn schon entfernt
    log = importer.mark_checked(mealie, state)  # löscht den leeren Tag, führt den Fingerabdruck nach
    assert any("nachgeführt" in line for line in log)
    importer.rollback(mealie, state, None, force=False, dry_run=False)
    assert web == original


def test_mark_checked_keeps_stale_fingerprint_after_manual_change(tmp_path):
    mealie, web = _with_web_recipe()
    state = tmp_path / "imported.json"
    importer.run(
        mealie,
        [planning.build_plan(_row(title="Linsensuppe"), "B", tmp_path, _pages(tmp_path), {})],
        state,
        merge_existing=True,
    )
    web["notes"].append({"title": "", "text": "von Hand"})
    assert not any("nachgeführt" in line for line in importer.mark_checked(mealie, state))


def _book_and_web(tmp_path):
    mealie, web = _with_web_recipe()
    web.update(
        orgURL="https://example.org/linsen",
        categories=[{"id": "c1", "name": "Suppe"}],
        nutrition={"calories": "400"},
        servings=4,
    )
    mealie.ratings = {"id-linsensuppe": {"recipeId": "id-linsensuppe", "rating": 5.0, "isFavorite": True}}
    mealie.mealplans = [{"id": 1, "date": "2025-09-15", "entryType": "dinner", "recipeId": "id-linsensuppe"}]
    state = tmp_path / "imported.json"
    plan = planning.build_plan(_row(title="Linsensuppe"), "B", tmp_path, _pages(tmp_path), {})
    importer.run(mealie, [plan], state)  # übersehene Dublette: Buchfassung angelegt
    return mealie, state, plan


def test_replace_web_copy_keeps_book_version_and_takes_over_web_data(tmp_path):
    mealie, state, _ = _book_and_web(tmp_path)
    book = json.loads(state.read_text())["recipes"]["R001"]
    mealie.recipes[book]["name"] = "Linsensuppe (1)"
    log = web_copy.replace_web_copy(mealie, state, "R001", "linsensuppe", dry_run=True)
    assert "linsensuppe" in mealie.recipes and any("5 Sterne, Favorit" in line for line in log)
    web_copy.replace_web_copy(mealie, state, "R001", "linsensuppe")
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
    mealie, web = _with_web_recipe()
    original = copy.deepcopy(web)
    state = tmp_path / "imported.json"
    plan = planning.build_plan(_row(title="Linsensuppe"), "B", tmp_path, _pages(tmp_path), {})
    importer.run(mealie, [plan], state, merge_existing=True)  # beim Import erkannt: nur ergänzt
    assert "Buch: B" in web["tags"]
    web_copy.unmerge(mealie, state, "R001")
    assert web == original and "R001" not in json.loads(state.read_text())["merged"]
    assert importer.run(mealie, [plan], state) == ["rezept-1"]


def test_run_creates_book_version_even_if_recipe_exists(tmp_path):
    mealie, web = _with_web_recipe()
    original = copy.deepcopy(web)
    state = tmp_path / "imported.json"
    plan = planning.build_plan(_row(title="Linsensuppe"), "B", tmp_path, _pages(tmp_path), {})
    assert importer.run(mealie, [plan], state) == ["rezept-1"]  # Buchfassung angelegt (Nutzer)
    assert web == original and json.loads(state.read_text())["merged"] == {}


def test_build_plan_numbered_recipe_with_side_note_and_own_plate(tmp_path):
    pages = _pages(tmp_path)
    pages["P002"]["analysis"] = {
        "dish_bbox": None,
        "has_ingredient_list": False,
        "side_note": {"heading": "Tomaten lieben auch:", "text": "Estragon, Kerbel"},
    }
    (tmp_path / "crops" / "a1-2.jpg").write_bytes(b"jpg")
    plan = planning.build_plan(_row(number="2", dish="2", notes=""), "B", tmp_path, pages, {})
    assert plan.photo == tmp_path / "crops/a1-2.jpg"
    assert plan.notes[1] == {"title": "Tomaten lieben auch", "text": "Estragon, Kerbel"}
    assert "Rezept Nr. 2 „Linsensuppe“" in plan.hint
    assert "keine eigene Zutatenliste" in plan.hint and "gedruckten Zutatenliste" not in plan.hint
    assert "Randspalte „Tomaten lieben auch“ gehört nicht zum Rezept" in plan.hint


def test_build_plan_hint_unchanged_for_old_books(tmp_path):
    # alte Analysen ohne die neuen Felder: Hinweis wie bisher (sonst ändern sich Fingerabdrücke)
    plan = planning.build_plan(_row(), "B", tmp_path, _pages(tmp_path), {})
    assert plan.hint.startswith("Rezept „Linsensuppe“ von Seite 45")
    assert "Zutaten nur aus der gedruckten Zutatenliste" in plan.hint and "Randspalte" not in plan.hint


def test_written_package_unit_wins_over_parser():
    mealie = FakeMealie(existing_foods=("Vanillezucker", "Hefe"))
    parsed = {
        "1 Pkg. Vanillezucker": {  # Mealies Parser las "kg" heraus (Buch 4, R116)
            "quantity": 1,
            "unit": {"id": "unit-kg", "name": "Kilogramm", "abbreviation": "kg"},
            "food": {"id": "food-Vanillezucker", "name": "Vanillezucker"},
        },
        "½ Pckg. Hefe": {"quantity": 0.5, "unit": None, "food": {"id": "food-Hefe", "name": "Hefe"}},
        "1 kg Vanillezucker": {
            "quantity": 1,
            "unit": {"id": "unit-kg", "name": "Kilogramm", "abbreviation": "kg"},
            "food": {"id": "food-Vanillezucker", "name": "Vanillezucker"},
        },
        "1 Pck. Vanillezucker": {
            "quantity": 1,
            "unit": {"id": "unit-pck", "name": "Packung", "abbreviation": "Pck"},
            "food": {"id": "food-Vanillezucker", "name": "Vanillezucker"},
        },
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    pkg, pckg, kilo, pck = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    assert pkg["unit"]["name"] == "Packung" and pckg["unit"]["name"] == "Packung"
    assert kilo["unit"]["id"] == "unit-kg"  # echte Kilogramm bleiben
    assert pck["unit"]["id"] == "unit-pck"  # schon richtig: vorhandene Einheit bleibt
    assert pkg["food"]["id"] == "food-Vanillezucker"


def test_for_parser_moves_vague_drops_behind_the_food():
    assert ingredients.for_parser("wenige Tropfen Rapsöl (oder Olivenöl)") == "Rapsöl (oder Olivenöl; wenige Tropfen)"
    assert ingredients.for_parser("ein paar Spritzern Zitronensaft") == "Zitronensaft (ein paar Spritzer)"
    assert ingredients.for_parser("1–2 Spritzern Weißweinessig") == "1–2 Spritzer Weißweinessig"
    assert ingredients.for_parser("2 Tropfen Vanilleextrakt") == "2 Tropfen Vanilleextrakt"  # Zahl versteht der Parser


def test_inflected_names_find_existing_foods():
    mealie = FakeMealie(
        existing_foods=(
            "schwarzer Pfeffer",
            "saure Sahne",
            "Kräuter der Provence",
            "flüssiger Honig",
            "Paprikapulver",
            "Fenchelgrü",
        )
    )
    aliases = {"edelsüßes Paprikapulver".casefold(): ("Paprikapulver", "edelsüß")}  # wie load_food_aliases
    found = {
        name: ingredients.uninflected(name, mealie, aliases)
        for name in (
            "schwarzem Pfeffer",
            "Schwarzen Pfeffer",
            "em schwarzem Pfeffer",  # Rest von "frisch gemahlenem schwarzem Pfeffer"
            "saurer Sahne",
            "Kräutern der Provence",
            "flüssigen Honig",
            "edelsüßem Paprikapulver",
            "schnittfesten Joghurt",  # Grundform gibt es nicht: unverändert
            "Paprikapulver",
            "Fenchelgrün",  # letztes Wort: kein Dativ-n abschneiden
        )
    }
    assert found == {
        "schwarzem Pfeffer": ("schwarzer Pfeffer", None),
        "Schwarzen Pfeffer": ("schwarzer Pfeffer", None),
        "em schwarzem Pfeffer": ("schwarzer Pfeffer", None),
        "saurer Sahne": ("saure Sahne", None),
        "Kräutern der Provence": ("Kräuter der Provence", None),
        "flüssigen Honig": ("flüssiger Honig", None),
        "edelsüßem Paprikapulver": ("edelsüßes Paprikapulver", ("Paprikapulver", "edelsüß")),
        "schnittfesten Joghurt": ("schnittfesten Joghurt", None),
        "Paprikapulver": ("Paprikapulver", None),
        "Fenchelgrün": ("Fenchelgrün", None),
    }


def test_inflected_food_in_a_line_uses_the_existing_food():
    mealie = FakeMealie(existing_foods=("schwarzer Pfeffer",))
    line = "etwas schwarzem Pfeffer aus der Mühle"
    mealie.parse_ingredients = lambda lines: [
        {
            "input": x,
            "ingredient": {
                "quantity": 0,
                "unit": None,
                "food": {"id": None, "name": "schwarzem Pfeffer"},
                "note": "aus der Mühle",
            },
        }
        for x in lines
    ]
    (pepper,) = ingredients.structured_ingredients(mealie, [{"note": line}])
    assert pepper["food"]["id"] == "food-schwarzer Pfeffer"
    assert mealie.created_foods == []


def test_lookup_ignores_unicode_form_and_soft_hyphens():
    foods = [
        {"id": "nfd", "name": "stückige Tomaten"},  # zerlegtes ü aus einem alten Web-Rezept
        {"id": "shy", "name": "Ama­rant"},
    ]
    mealie = Mealie("http://mealie.invalid", "key")
    mealie._http = httpx.Client(
        base_url="http://mealie.invalid/api",
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"items": foods})),
    )
    assert mealie.find_organizer("foods", "stückige Tomaten")["id"] == "nfd"  # kein zweites anlegen
    assert mealie.find_organizer("foods", "Amarant")["id"] == "shy"
