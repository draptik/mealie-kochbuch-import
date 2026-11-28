"""Offline-Tests für die Stammdaten-Prüfung (Fake-Modell, keine API-Aufrufe)."""

import csv

from kochbuch_import import names, stammdaten


def item(id_, name, plural=None, usage=0, lines=()):
    return {
        "id": id_,
        "name": name,
        "pluralName": plural,
        "abbreviation": None,
        "aliases": [],
        "usage": usage,
        "lines": list(lines),
    }


ITEMS = [
    item("f1", "Orangensaft", "orange juices", 3, ["2 EL Orangensaft"]),
    item("f2", "balsamic glaze", None),
    item("f3", "Balsamico-Creme", None),
    item("f4", "EL Minzeblätter (gezupft)", None),
    item("f5", " Butter", None, 7),
    item("f6", "Butter", "Butter", 40),
    item("f7", "Cornflakes ", None, 1),
    item("f8", "Pinienkern", "Pinienkerne", 4, ["1 EL Pinienkerne"]),
    item("f9", "Minigurken", None),
]


def fake_ask(kind, entries):
    answers = {
        "f1": {"name": "Orangensaft", "plural_name": "Orangensaft", "translated": False, "problem": None},
        "f2": {"name": "Balsamico-Creme", "plural_name": "Balsamico-Creme", "translated": True, "problem": None},
        "f4": {
            "name": "EL Minzeblätter (gezupft)",
            "plural_name": "",
            "translated": False,
            "problem": "enthält Einheit",
        },
        "f8": {"name": "Pinienkerne", "plural_name": "Pinienkerne", "translated": False, "problem": None},
        "f9": {"name": "Minigurke", "plural_name": "Minigurken", "translated": False, "problem": None},
    }
    return {"items": [{"id": e["id"], "reason": "x", **answers[e["id"]]} for e in entries if e["id"] in answers]}


def test_proposals_are_classified(tmp_path):
    found = {p["id"]: p for p in stammdaten.propose(ITEMS, "foods", fake_ask, tmp_path)}
    assert found["f1"]["category"] == "plural"
    assert found["f2"]["category"] == "conflict"  # Balsamico-Creme gibt es schon -> zusammenführen
    assert found["f4"]["category"] == "problem"
    assert found["f8"]["category"] == "name"
    assert found["f9"]["category"] == "name"
    calls = []
    stammdaten.propose(ITEMS, "foods", lambda k, e: calls.append(1) or fake_ask(k, e), tmp_path)
    assert calls == []  # gecacht


def test_trims_and_duplicates():
    trims = {t["id"]: t["category"] for t in stammdaten.trims(ITEMS)}
    assert trims == {"f5": "conflict", "f7": "trim"}  # " Butter" gibt es sauber schon
    groups = [{i["id"] for i in g} for g in stammdaten.duplicates(ITEMS)]
    assert {"f5", "f6"} in groups


def test_fixes_rename_then_plural(tmp_path):
    proposal = {"name": "Minigurken", "pluralName": None, "new_name": "Minigurke", "new_plural": "Minigurken"}
    assert stammdaten.fixes_for(proposal, "foods") == [
        {"kind": "foods", "name": "Minigurken", "field": "name", "value": "Minigurke"},
        {"kind": "foods", "name": "Minigurke", "field": "pluralName", "value": "Minigurken"},
    ]


def test_review_page_and_add_fixes(tmp_path):
    proposals = {"foods": stammdaten.propose(ITEMS, "foods", fake_ask, tmp_path) + stammdaten.trims(ITEMS), "units": []}
    page = tmp_path / "review.html"
    stammdaten.write_review(proposals, {"foods": stammdaten.duplicates(ITEMS)}, page)
    text = page.read_text()
    assert "Freigabe herunterladen" in text and "Balsamico-Creme" in text and "Cornflakes" in text
    target, source = tmp_path / "fixes.csv", tmp_path / "freigabe.csv"
    target.write_text("kind,name,field,value\nfoods,Orangensaft,pluralName,Orangensaft\n")
    source.write_text(
        "kind,name,field,value\nfoods,Orangensaft,pluralName,Orangensaft\nfoods,Cornflakes ,name,Cornflakes\n"
    )
    assert names.add_fixes(source, target) == 1
    rows = list(csv.DictReader(target.open()))
    assert rows[-1] == {"kind": "foods", "name": "Cornflakes", "field": "name", "value": "Cornflakes"}
