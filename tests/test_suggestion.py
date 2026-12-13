"""Offline-Test: neuer group-Vorschlag gegen eine von Hand bearbeitete recipes.csv."""

from kochbuch_import.suggestion import merge


def _row(rid, title, photo="", notes=""):
    return {"recipe_id": rid, "title": title, "photo_page": photo, "notes": notes}


def test_untouched_fields_are_taken_hand_edits_stay():
    base = [_row("R001", "Eier", "P002"), _row("R002", "Salat", "P004")]
    mine = [_row("R001", "Eier", "P002", notes="T. Mälzer"), _row("R002", "Salat", "P009")]  # von Hand
    new = [_row("R001", "Eier", "P003"), _row("R002", "Salat", "P005"), _row("R003", "Suppe", "P007")]
    result = merge(base, mine, new)
    by_id = {r["recipe_id"]: r for r in result.rows}
    assert by_id["R001"]["photo_page"] == "P003"  # nur der Vorschlag hat es geändert
    assert by_id["R001"]["notes"] == "T. Mälzer"  # Notiz von Hand bleibt
    assert by_id["R002"]["photo_page"] == "P009"  # beide geändert: Konflikt, Hand gewinnt
    assert any("R002 photo_page" in c for c in result.conflicts)
    assert by_id["R003"]["title"] == "Suppe"  # neues Rezept (neu fotografierte Seite)
    assert [r["recipe_id"] for r in result.rows] == ["R001", "R002", "R003"]


def test_shifted_ids_are_not_merged():
    base = [_row(f"R00{i}", t) for i, t in enumerate(["A", "B", "C", "D"], 1)]
    new = [_row(f"R00{i}", t) for i, t in enumerate(["Neu", "A", "B", "C", "D"], 1)]
    result = merge(base, base, new)
    assert result.shifted
    assert result.rows == base
