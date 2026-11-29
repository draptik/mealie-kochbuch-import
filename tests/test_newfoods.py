"""Offline-Test der Freigabe neuer Lebensmittel (kein Mealie, kein Sprachmodell)."""

import csv

import pytest

from kochbuch_import import newfoods

FOODS = [
    {"name": n}
    for n in (
        "Spinat",
        "Babyspinat",
        "Feta",
        "Currypulver",
        "Minze",
        "Tahini",
        "Salz",
        "Gemüsezwiebel (n)",
        "Handvoll Minze",
    )
]


def test_candidates_by_base_word_alias_and_spelling():
    aliases = {"fetakäse": ("Feta", "")}
    assert newfoods.candidates("Spinatsalat", FOODS, {}, set())[:1] == ["Spinat"]
    assert "Spinat" in newfoods.candidates("Baby-Blattspinatsalat", FOODS, {}, set())
    assert newfoods.candidates("Fetakäse aus Schafsmilch", FOODS, aliases, set())[0] == "Feta"
    assert "Currypulver" in newfoods.candidates("mildes Currypulver", FOODS, {}, set())
    assert newfoods.candidates("Blättchen Minze", FOODS, {}, set()) == ["Minze"]  # ohne Reste wie "Handvoll Minze"
    assert newfoods.candidates("Gemüsezwiebel", FOODS, {}, set()) == []
    assert newfoods.candidates("Tahin", FOODS, {}, set()) == ["Tahini"]
    assert newfoods.candidates("Spinatsalat", FOODS, {}, {"babyspinat"}) == ["Spinat"]  # offene ausgenommen


def test_propose_only_maps_to_candidates(tmp_path):
    items = [
        {"name": "Tahin", "lines": [{"line": "1 TL Tahin"}], "candidates": ["Tahini"]},
        {"name": "Saftorange", "lines": [{"line": "½ Saftorange"}], "candidates": []},
    ]
    answer = {
        "items": [
            {"name": "Tahin", "action": "map", "target": "Tahini", "note": "", "reason": "Schreibweise"},
            {"name": "Saftorange", "action": "map", "target": "Orange", "note": "", "reason": "?"},
        ]
    }
    calls = []
    proposals = newfoods.propose(items, lambda payload: calls.append(payload) or answer, tmp_path)
    assert proposals["Tahin"]["target"] == "Tahini"
    assert proposals["Saftorange"]["action"] == "keep"  # „Orange“ stand nicht zur Wahl
    newfoods.propose(items, lambda payload: calls.append(payload) or answer, tmp_path)
    assert len(calls) == 1  # zweiter Aufruf aus dem Cache


def test_apply_writes_tables_once(tmp_path):
    approved, aliases = tmp_path / "approved.csv", tmp_path / "aliases.csv"
    approved.write_text("name\n")
    aliases.write_text("name,food,note\n")
    rows = [
        {"decision": "keep", "name": "Saftorange", "target": "", "note": ""},
        {"decision": "map", "name": "mildes Currypulver", "target": "Currypulver", "note": "mild"},
    ]
    names = {"currypulver"}
    assert newfoods.apply(rows, names, approved, aliases) == (["Saftorange"], ["mildes Currypulver"])
    assert newfoods.apply(rows, names, approved, aliases) == ([], [])  # zweimal übernehmen schreibt nichts doppelt
    with aliases.open() as f:
        assert list(csv.DictReader(f)) == [{"name": "mildes Currypulver", "food": "Currypulver", "note": "mild"}]
    assert newfoods.load_approved(approved) == {"saftorange"}
    with pytest.raises(SystemExit):
        newfoods.apply([{"decision": "map", "name": "X", "target": "Gibtsnicht", "note": ""}], names, approved, aliases)


def test_review_page_preselects_proposal(tmp_path):
    items = [
        {
            "name": "Tahin",
            "plural": None,
            "lines": [{"recipe": "R030", "line": "1 TL Tahin", "now": "1 TL Tahin"}],
            "candidates": ["Tahini"],
        }
    ]
    proposals = {"Tahin": {"action": "map", "target": "Tahini", "note": "", "reason": "Schreibweise"}}
    newfoods.write_review(items, proposals, ["Tahini"], "Buch", tmp_path / "p.html")
    page = (tmp_path / "p.html").read_text()
    assert 'value="map" checked' in page and '<option value="Tahini" selected>' in page
    assert "Zuordnung ohne Ziel" in page  # Herunterladen bricht ab, wenn bei „zuordnen“ das Ziel fehlt


def test_review_page_has_findings_with_fix_field(tmp_path):
    findings = [
        {
            "recipe": "R172",
            "name": "Chicken Wings",
            "line": "150 dicke Möhren",
            "now": "150 dicke Möhren",
            "problems": ["Menge fehlt"],
        }
    ]
    newfoods.write_review([], {}, [], "Buch", tmp_path / "p.html", findings)
    page = (tmp_path / "p.html").read_text()
    assert 'data-recipe="R172" data-line="150 dicke Möhren"' in page and "Menge fehlt" in page
    assert "'fix'" in page  # Korrekturen gehen mit in die Freigabedatei


def test_apply_line_fixes(tmp_path):
    rows = [
        {"decision": "keep", "name": "Tahin", "target": "", "note": ""},
        {"decision": "fix", "name": "150 dicke Möhren", "target": "150 g dicke Möhren", "note": "r172"},
        {"decision": "fix", "name": "x", "target": " ", "note": "R001"},  # leer: nichts
    ]
    path = tmp_path / "line_fixes.csv"
    assert newfoods.apply_line_fixes(rows, path) == ["R172"]
    assert newfoods.apply_line_fixes(rows[1:2], path) == ["R172"]
    assert path.read_text().splitlines() == [
        "recipe,line,replacement",
        "R172,150 dicke Möhren,150 g dicke Möhren",  # zweimal freigegeben: nur einmal eingetragen
    ]
