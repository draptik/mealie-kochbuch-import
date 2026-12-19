"""Gemeinsame Bausteine der Prüfseiten: Dateinamen der Freigaben, Entscheidungskarten."""

import json
import os
import re

from kochbuch_import import pruefseite


def test_kind_of_download_names():
    assert pruefseite.kind_of("review-freigabe.csv") == "review"
    assert pruefseite.kind_of("review-freigabe (1).csv") == "review"  # zweiter Download im Browser
    assert pruefseite.kind_of("notizen-freigabe.csv") == "notizen"
    assert pruefseite.kind_of("pruefung-freigabe.csv") == "pruefung"
    assert pruefseite.kind_of("freigabe.csv") == "pruefung"  # alter Name von pruefung.html
    assert pruefseite.kind_of("zeilen-freigabe.txt") is None


def test_newest_download_picks_latest_known_file(tmp_path):
    for i, name in enumerate(["review-freigabe.csv", "notizen-freigabe.csv", "sonstwas-freigabe.csv"]):
        (tmp_path / name).write_text("x")
        os.utime(tmp_path / name, (1000 + i, 1000 + i))
    assert pruefseite.newest_download(tmp_path).name == "notizen-freigabe.csv"  # unbekannte Datei zählt nicht
    assert pruefseite.newest_download(tmp_path / "leer") is None


def test_decision_card_carries_recommendation_and_fixed_columns():
    card = pruefseite.decision_card(
        key="R001",
        fixed={"recipe_id": "R001"},
        default={"status": "ok"},
        head=pruefseite.card_head("R001", "Ei & Kresse", "S. 25"),
        body=pruefseite.options("status", [("ok", "Passt"), ("skip", "Auslassen")], "ok"),
    )
    fixed = re.search(r"data-fixed='([^']*)'", card).group(1)
    assert json.loads(fixed.replace("&quot;", '"')) == {"recipe_id": "R001"}
    assert "Ei &amp; Kresse" in card
    assert card.count("Empfehlung") == 1 and card.index("Empfehlung") < card.index("Auslassen")


def test_page_without_examples_has_no_heading():
    assert pruefseite.examples([]) == ""
    assert pruefseite.status_box(1, "Rezept", "Rezepte").count("1 Rezept braucht") == 1
    assert "2 Notizen brauchen" in pruefseite.status_box(2, "Notiz", "Notizen")
