"""Schlagwort 'Quelle: Web' für Rezepte ohne Buch."""

import json

from kochbuch_import import sources


class FakeMealie:
    def __init__(self, recipes):
        self.recipes = recipes

    def all_recipes(self):
        return self.recipes

    def add_tags_and_notes(self, slug, tags, notes):
        recipe = next(r for r in self.recipes if r["slug"] == slug)
        recipe["tags"] = recipe["tags"] + [{"name": t} for t in tags]


def test_tags_only_web_recipes_without_book_and_backs_up(tmp_path):
    recipes = [
        {"slug": "web", "name": "Linsensuppe", "orgURL": "https://example.org", "tags": [{"name": "Suppe"}]},
        {"slug": "buch", "name": "Pretty on Pink", "orgURL": "https://example.org", "tags": [{"name": "Buch: B"}]},
        {"slug": "eigen", "name": "Omas Kuchen", "orgURL": None, "tags": []},
    ]
    mealie, backup = FakeMealie(recipes), tmp_path / "backup.json"
    log = sources.tag_web_recipes(mealie, backup, dry_run=True)
    assert log[0].startswith("Linsensuppe (web): würde") and "ohne Buch und ohne Link" in log[1]
    assert not backup.exists()
    sources.tag_web_recipes(mealie, backup)
    assert [t["name"] for t in recipes[0]["tags"]] == ["Suppe", "Quelle: Web"]
    assert recipes[1]["tags"] == [{"name": "Buch: B"}] and recipes[2]["tags"] == []
    assert json.loads(backup.read_text()) == {"web": [{"name": "Suppe"}]}
    assert sources.tag_web_recipes(mealie, backup) == ["  ohne Buch und ohne Link, bleibt: Omas Kuchen (eigen)"]
