"""Offline-Test der Freigabe neuer Lebensmittel (kein Mealie, kein Sprachmodell)."""

import csv
import html
import json
import re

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


def _cards(page: str) -> dict[str, dict]:
    """Entscheidungskarten der Prüfseite: data-key -> feste Spalten und Empfehlung."""
    cards = {}
    for key, fixed, default in re.findall(r"data-key='([^']*)' data-fixed='([^']*)' data-default='([^']*)'", page):
        cards[html.unescape(key)] = {
            "fixed": json.loads(html.unescape(fixed)),
            "default": json.loads(html.unescape(default)),
        }
    return cards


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
    assert newfoods.apply(rows, names, approved, aliases) == (["Saftorange"], ["mildes Currypulver"], [])
    assert newfoods.apply(rows, names, approved, aliases) == ([], [], [])  # zweimal übernehmen: nichts doppelt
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
    card = _cards(page)["food:Tahin"]
    assert card["default"]["choice"] == "map" and card["default"]["target"] == "Tahini"  # Vorschlag vorausgewählt
    assert "value='map'><span>Dasselbe wie ein vorhandenes Lebensmittel:<span class='tag'>Empfehlung" in page
    assert '<option value="Tahini">' in page
    assert "value='rename'" in page  # dritte Antwort: Name korrigieren
    assert "vorhandenes Lebensmittel fehlt" in page  # Herunterladen bricht ab, wenn bei „zuordnen“ das Ziel fehlt
    assert "1 Fall braucht" in page  # Modellvorschlag ohne Claudes Prüfung: Frage an den Nutzer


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
    card = _cards(page)["fix:R172:150 dicke Möhren"]
    assert card["fixed"] == {"kind": "fix", "recipe": "R172", "line": "150 dicke Möhren"}
    assert "in Mealie steht keine Menge" in page  # Fund in Alltagssprache
    assert card["default"]["replacement"] == "150 dicke Möhren"  # Korrekturfeld mit der Buchzeile vorbefüllt
    assert "decision: 'fix'" in page  # Korrekturen gehen mit in die Freigabedatei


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


def test_apply_rename_maps_and_approves_new_name(tmp_path):
    approved, aliases = tmp_path / "approved.csv", tmp_path / "aliases.csv"
    approved.write_text("name\n")
    aliases.write_text("name,food,note\n")
    rows = [{"decision": "rename", "name": "-Tsukemono", "target": "Tsukemono", "note": ""}]
    assert newfoods.apply(rows, set(), approved, aliases) == ([], [], ["-Tsukemono"])  # Ziel muss es nicht geben
    with aliases.open() as f:
        assert list(csv.DictReader(f)) == [{"name": "-Tsukemono", "food": "Tsukemono", "note": ""}]
    assert newfoods.load_approved(approved) == {"tsukemono"}  # taucht nicht wieder als neu auf
    with pytest.raises(SystemExit):
        newfoods.apply([{"decision": "rename", "name": "X", "target": " ", "note": ""}], set(), approved, aliases)


def test_review_page_shows_parts_and_preselects_hint(tmp_path):
    line = "1–2 TL Chili-Ingwer-Paste oder Rayu-Chili-Öl"
    findings = [
        {
            "recipe": "R049",
            "name": "Tantanmen",
            "line": line,
            "now": "1 Teelöffel Chili-Ingwer-Paste – 1–2",
            "parts": [{"quantity": "1", "unit": "Teelöffel", "food": "Chili-Ingwer-Paste", "note": "1–2"}],
            "problems": ["Alternative fehlt"],
        }
    ]
    hints_file = tmp_path / "finding_hints.csv"
    hints_file.write_text(
        "recipe,line,decision,replacement,reason,ask\n"
        f'r049,{line},fix,"1–2 TL Chili-Ingwer-Paste (oder Rayu-Chili-Öl)",Alternative ging verloren,ja\n'
    )
    hints = newfoods.load_finding_hints(hints_file)
    newfoods.write_review([], {}, [], "Buch", tmp_path / "p.html", findings, hints)
    page = (tmp_path / "p.html").read_text()
    assert "<td><b>Chili-Ingwer-Paste</b></td>" in page  # Ergebnis als Tabelle, nicht als Kurzform
    default = next(iter(_cards(page).values()))["default"]
    assert default == {"choice": "fix", "replacement": "1–2 TL Chili-Ingwer-Paste (oder Rayu-Chili-Öl)"}
    assert "Alternative ging verloren" in page
    assert newfoods.load_finding_hints(tmp_path / "fehlt.csv") == {}


def test_food_hints_override_proposal_and_preselect_rename(tmp_path):
    hints = tmp_path / "food_hints.csv"
    hints.write_text(
        "name,decision,target,note,reason,ask\nfrittierter Tofu**,rename,frittierter Tofu,,Sternchen ist Fußnote,ja\n"
    )
    proposals = {"frittierter Tofu**": {"action": "keep", "target": None, "note": "", "reason": "Modell"}}
    merged = newfoods.with_food_hints(proposals, hints)
    assert merged["frittierter Tofu**"]["action"] == "rename"
    assert newfoods.with_food_hints(proposals, tmp_path / "fehlt.csv") == proposals
    items = [{"name": "frittierter Tofu**", "plural": None, "lines": [], "candidates": []}]
    newfoods.write_review(items, merged, [], "Buch", tmp_path / "p.html")
    page = (tmp_path / "p.html").read_text()
    default = _cards(page)["food:frittierter Tofu**"]["default"]
    assert (default["choice"], default["rename"]) == ("rename", "frittierter Tofu")
    assert "Name korrigieren zu „frittierter Tofu“ – Sternchen ist Fußnote" in page


def test_review_page_asks_only_unsettled(tmp_path):
    findings = [
        {"recipe": f"R00{n}", "name": "X", "line": f"{n} Möhren", "now": f"{n} Möhren", "problems": ["Menge fehlt"]}
        for n in range(1, 4)
    ]
    hints_file = tmp_path / "finding_hints.csv"
    hints_file.write_text(
        "recipe,line,decision,replacement,reason,ask\n"
        "R001,1 Möhren,ok,,passt,\n"
        "R002,2 Möhren,fix,2 Stück Möhren,Einheit fehlt,ja\n"  # Empfehlung, aber Nutzer soll entscheiden
    )  # R003 ohne Empfehlung
    hints = newfoods.load_finding_hints(hints_file)
    food_hints = tmp_path / "food_hints.csv"
    food_hints.write_text("name,decision,target,note,reason\nTahin,map,Tahini,,Schreibweise\n")
    items = [
        {
            "name": "Tahin",
            "plural": None,
            "lines": [{"recipe": "R9", "line": "1 TL Tahin", "now": ""}],
            "candidates": [],
        }
    ]
    proposals = newfoods.with_food_hints(
        {"Tahin": {"action": "keep", "target": None, "note": "", "reason": ""}}, food_hints
    )
    newfoods.write_review(items, proposals, [], "Buch", tmp_path / "p.html", findings, hints)
    page = (tmp_path / "p.html").read_text()
    top = page.split("<details class='rest'>")[0]
    assert "2 Fälle brauchen" in page and top.count("class='decision") == 2
    assert page.count("Beispiel · nichts zu tun") == 2  # R001 und Tahin
    assert "Alle 2 von mir entschiedenen Fälle" in page
    # alles geklärt: keine Seite; die Freigabe ergibt sich aus den Empfehlungen
    assert newfoods.write_review(items, proposals, [], "Buch", tmp_path / "q.html") == 0
    assert not (tmp_path / "q.html").exists()
    assert newfoods.recommended_rows(items, proposals, findings[:1], hints) == [
        {"decision": "map", "name": "Tahin", "target": "Tahini", "note": ""}
    ]  # R001 ok: keine Zeile; Tahin zugeordnet


def test_apply_maps_plural_too(tmp_path):
    # Buch 6: „Limettenblätter“ wird erst nach der Alias-Suche zu „Limettenblatt“
    approved, aliases = tmp_path / "approved.csv", tmp_path / "aliases.csv"
    approved.write_text("name\n")
    aliases.write_text("name,food,note\n")
    rows = [{"decision": "map", "name": "Limettenblatt", "target": "Kaffir-Limettenblatt", "note": ""}]
    plurals = {"limettenblatt": "Limettenblätter"}
    newfoods.apply(rows, {"kaffir-limettenblatt"}, approved, aliases, plurals)
    with aliases.open() as f:
        assert [r["name"] for r in csv.DictReader(f)] == ["Limettenblatt", "Limettenblätter"]
