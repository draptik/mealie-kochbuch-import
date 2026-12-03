"""Bausteine für Tests rund um den Import: eine recipes.csv-Zeile, Seiten, importierte Rezepte."""

from fakes import FakeMealie

from kochbuch_import import importer, planning


def make_row(**changes):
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


def make_pages(tmp_path):
    (tmp_path / "crops").mkdir(exist_ok=True)
    (tmp_path / "crops" / "a1.jpg").write_bytes(b"jpg")
    return {
        "P001": {"asset_id": "a1", "preview": "previews/a1.jpg", "analysis": {"dish_bbox": None}},
        "P002": {"asset_id": "a2", "preview": "previews/a2.jpg", "analysis": {"dish_bbox": None}},
        "P003": {"asset_id": "a3", "preview": "previews/a3.jpg", "analysis": {"dish_bbox": None}},
    }


def with_web_recipe(existing_tags=("lecker", "Suppe")):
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


def synced_recipe(tmp_path, **row_changes):
    """Ein importiertes Rezept mit Infokasten von Mealie vor unseren Notizen."""
    pages = make_pages(tmp_path)
    mealie, state = FakeMealie(), tmp_path / "imported.json"
    importer.run(mealie, [planning.build_plan(make_row(), planning.Book("B", tmp_path, pages, {}))], state)
    mealie.recipes["rezept-1"]["notes"].insert(0, {"title": "", "text": "Infokasten aus dem Buch"})
    plan = planning.build_plan(make_row(**row_changes), planning.Book("B", tmp_path, pages, {}))
    return mealie, state, plan


CHAPTERS = [(16, "Snacks, Salate, Starter"), (76, "Sushi & Rice Dishes")]
