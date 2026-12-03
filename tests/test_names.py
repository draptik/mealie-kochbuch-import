"""Offline-Test für fix-names: Korrektur, Sicherung, Rücknahme (Fake-Mealie, keine API-Aufrufe)."""

import copy
import json

import httpx

from kochbuch_import import names
from kochbuch_import.mealie import Mealie


class FakeMealie:
    def __init__(self):
        self.items = {
            "foods": [{"id": "f1", "name": "Orangensaft", "pluralName": "orange juices"}],
            "units": [{"id": "u1", "name": "Zweige", "pluralName": None}],
        }

    def organizers(self, kind):
        return copy.deepcopy(self.items[kind])

    def organizer_by_id(self, kind, item_id):
        return copy.deepcopy(next((i for i in self.items[kind] if i["id"] == item_id), None))

    def update_organizer(self, kind, item_id, fields):
        item = next(i for i in self.items[kind] if i["id"] == item_id)
        item.update(fields)
        return copy.deepcopy(item)


FIXES = [
    {"kind": "foods", "name": "Orangensaft", "field": "pluralName", "value": "Orangensaft"},
    {"kind": "units", "name": "Zweige", "field": "name", "value": "Zweig"},
    {"kind": "units", "name": "Zweig", "field": "pluralName", "value": "Zweige"},  # nach der Umbenennung
]


def test_apply_and_undo_restore_exactly(tmp_path):
    mealie, backup = FakeMealie(), tmp_path / "backup.json"
    original = copy.deepcopy(mealie.items)
    log = names.apply(mealie, backup, dry_run=False, fixes=FIXES)
    assert len(log) == 3
    assert mealie.items["units"][0] == {"id": "u1", "name": "Zweig", "pluralName": "Zweige"}
    assert names.apply(mealie, backup, dry_run=False, fixes=FIXES) == []  # schon korrekt: nichts doppelt
    names.undo(mealie, backup, dry_run=False)
    assert mealie.items == original


def test_dry_run_changes_nothing(tmp_path):
    mealie, backup = FakeMealie(), tmp_path / "backup.json"
    original = copy.deepcopy(mealie.items)
    assert len(names.apply(mealie, backup, dry_run=True, fixes=FIXES)) == 3  # Folgezeile findet "Zweig"
    assert mealie.items == original and not backup.exists()


def test_undo_keeps_values_changed_since(tmp_path):
    mealie, backup = FakeMealie(), tmp_path / "backup.json"
    names.apply(mealie, backup, dry_run=False, fixes=FIXES[:1])
    mealie.items["foods"][0]["pluralName"] = "von Hand geändert"
    log = names.undo(mealie, backup, dry_run=False)
    assert mealie.items["foods"][0]["pluralName"] == "von Hand geändert" and "inzwischen geändert" in log[0]


def test_fixes_file_is_valid():
    fixes = names.load_fixes()
    assert all(
        f["kind"] in ("foods", "units") and f["field"] in ("name", "pluralName", "abbreviation") and f["value"]
        for f in fixes
    )


def test_noun_forms_are_cached(tmp_path):
    calls = []

    def ask(batch):
        calls.append(batch)
        return {"items": [{"input": "Minzeblätter", "singular": "Minzeblatt", "plural": "Minzeblätter"}]}

    forms = names.NounForms(ask, tmp_path / "forms.json")
    assert forms("Minzeblätter") == ("Minzeblatt", "Minzeblätter")
    again = names.NounForms(ask, tmp_path / "forms.json")  # neuer Lauf, gleiche Datei
    assert again("Minzeblätter") == ("Minzeblatt", "Minzeblätter") and len(calls) == 1


def test_new_food_gets_singular_and_plural():
    foods, posted = [{"id": "f1", "name": "Salatblatt", "pluralName": "Salatblätter"}], []

    def handler(request):
        if request.method == "POST":
            body = json.loads(request.content)
            posted.append(body)
            return httpx.Response(200, json={"id": "new", **body})
        return httpx.Response(200, json={"items": foods})

    mealie = Mealie("http://mealie.invalid", "key")
    mealie._http = httpx.Client(base_url="http://mealie.invalid/api", transport=httpx.MockTransport(handler))
    mealie.noun_forms = lambda name, line="": {"Minzeblätter": ("Minzeblatt", "Minzeblätter")}.get(name, (name, name))
    created = mealie.organizer("foods", {"id": None, "name": "Minzeblätter"})
    assert posted == [{"name": "Minzeblatt", "pluralName": "Minzeblätter"}]
    assert mealie.find_organizer("foods", "Minzeblätter")["id"] == created["id"] == "new"
    assert mealie.organizer("foods", {"id": None, "name": "Salatblätter"})["id"] == "f1"  # Plural vorhanden
    assert len(posted) == 1


def test_spelling_change_is_rejected(tmp_path):
    answers = iter([("Minzeblatt", "Minzblätter"), ("Minzblatt", "Minzblätter")])

    def ask(batch):
        singular, plural = next(answers)
        return {"items": [{"input": "Minzblätter", "singular": singular, "plural": plural}]}

    assert names.NounForms(ask, tmp_path / "f.json")("Minzblätter") == ("Minzblatt", "Minzblätter")
    for name, form, same in [
        ("Salatblätter", "Salatblatt", True),
        ("Ananasringe", "Ananasring", True),
        ("Zwetschgen", "Zwetschge", True),
        ("Minzblätter", "Minzeblatt", False),
        ("Wiener Boden", "Wiener Böden", True),
    ]:
        assert names.same_spelling(name, form) is same, (name, form)


def test_overrides_win_over_model(tmp_path):
    overrides = tmp_path / "forms.csv"
    overrides.write_text("name,singular,plural\neingelegte Pflaumen,eingelegte Pflaumen,eingelegte Pflaumen\n")

    def ask(batch):
        raise AssertionError("Modell darf nicht gefragt werden")

    forms = names.NounForms(ask, tmp_path / "cache.json", overrides)
    assert forms("eingelegte Pflaumen") == ("eingelegte Pflaumen", "eingelegte Pflaumen")


def test_case_duplicates_get_their_own_fix(tmp_path):
    mealie = FakeMealie()
    mealie.items["foods"] = [
        {"id": "a", "name": "Sake", "pluralName": "sake"},
        {"id": "b", "name": "sake", "pluralName": "Sake"},
    ]
    fixes = [
        {"kind": "foods", "name": "Sake", "field": "pluralName", "value": "Sake"},
        {"kind": "foods", "name": "sake", "field": "pluralName", "value": "sake"},
    ]
    names.apply(mealie, tmp_path / "b.json", dry_run=False, fixes=fixes)
    assert names.apply(mealie, tmp_path / "b.json", dry_run=False, fixes=fixes) == []  # kein Hin und Her


def test_fix_of_merged_case_duplicate_does_not_touch_the_survivor(tmp_path):
    """ "sake" wurde in "Sake" zusammengeführt: die Zeile für "sake" darf "Sake" nicht ändern."""
    mealie = FakeMealie()
    mealie.items["foods"] = [{"id": "a", "name": "Sake", "pluralName": "Sake"}]
    fixes = [
        {"kind": "foods", "name": "Sake", "field": "pluralName", "value": "Sake"},
        {"kind": "foods", "name": "sake", "field": "pluralName", "value": "sake"},
    ]
    log = names.apply(mealie, tmp_path / "b.json", dry_run=False, fixes=fixes)
    assert mealie.items["foods"][0]["pluralName"] == "Sake"
    assert log == ["foods 'sake' nicht gefunden - übersprungen"]
