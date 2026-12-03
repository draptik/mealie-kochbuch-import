"""Offline-Test fürs Zusammenführen: notieren, umhängen, prüfen (Fake-Mealie)."""

import copy
import json

from kochbuch_import import merge


class FakeMealie:
    def __init__(self):
        self.units = [{"id": "u1", "name": "EL"}, {"id": "u2", "name": "Esslöffel"}, {"id": "u3", "name": "tl"}]
        self.recipes = {
            "a": {"recipeIngredient": [{"unit": {"id": "u1"}, "originalText": "1 EL Öl", "referenceId": "r1"}]},
            "b": {"recipeIngredient": [{"unit": {"id": "u2"}}, {"unit": {"id": "u1"}, "originalText": "2 EL Mehl"}]},
        }

    def organizers(self, kind):
        return copy.deepcopy(self.units if kind == "units" else [])

    def all_recipes(self):
        return [{"slug": s} for s in self.recipes]

    def recipe(self, slug):
        return copy.deepcopy(self.recipes[slug])

    def organizer_by_id(self, kind, item_id):
        return next((u for u in self.units if u["id"] == item_id), None)

    def merge_organizer(self, kind, from_id, to_id):
        for r in self.recipes.values():
            for i in r["recipeIngredient"]:
                if i["unit"]["id"] == from_id:
                    i["unit"] = {"id": to_id}
        self.units = [u for u in self.units if u["id"] != from_id]


PLAN = [{"kind": "units", "from": "EL", "to": "Esslöffel"}, {"kind": "units", "from": "tl", "to": "Teelöffel"}]


def test_merge_logs_lines_and_verifies(tmp_path):
    mealie, log = FakeMealie(), tmp_path / "log.json"
    assert merge.run(mealie, log, dry_run=True, merges=PLAN)[0] == "units 'EL' -> 'Esslöffel' (2 Rezeptzeilen)"
    assert len(mealie.units) == 3 and not log.exists()  # Probelauf ändert nichts
    out = merge.run(mealie, log, dry_run=False, merges=PLAN)
    assert "Ziel fehlt" in out[1]  # Teelöffel gibt es im Fake nicht: tl bleibt
    assert [u["name"] for u in mealie.units] == ["Esslöffel", "tl"]
    assert merge.verify(mealie, log) == []
    data = json.loads(log.read_text())  # alter Eintrag, dessen Quelle es noch gibt (später neu zerlegt)
    data["merges"].insert(
        0,
        {
            "at": "2026-11-28T18:45:26",
            "kind": "units",
            "from": {"id": "u3", "name": "tl"},
            "to": {"id": "u2", "name": "Esslöffel"},
            "lines": [],
        },
    )
    log.write_text(json.dumps(data))
    assert merge.verify(mealie, log) == ["'tl' existiert noch"]
    assert merge.verify(mealie, log, since="2026-12-01") == []  # nur der aktuelle Lauf zählt
    assert merge.run(mealie, log, dry_run=False, merges=PLAN[:1]) == []  # schon erledigt
    assert merge.load_merges()  # Datei im Repo lesbar


def test_leading_space_is_kept(tmp_path):
    path = tmp_path / "m.csv"
    path.write_text("kind,from,to\nfoods, Butter,Butter\n")
    assert merge.load_merges(path) == [{"kind": "foods", "from": " Butter", "to": "Butter"}]
