"""Offline-Test: Drehliste dreht Vorschaubilder wiederholbar und stellt Originale wieder her."""

import pytest
from PIL import Image

from kochbuch_import.rotate import apply_rotations, read_rotations


def _album(tmp_path, count=3):
    (tmp_path / "previews").mkdir()
    entries = []
    for i in range(count):
        image = Image.new("RGB", (4, 2), "white")
        image.putpixel((0, 0), (255, 0, 0))  # Markierung oben links
        image.save(tmp_path / "previews" / f"a{i}.png")
        entries.append({"asset_id": f"a{i}", "preview": f"previews/a{i}.png"})
    return entries


def _marker_top_left(path) -> bool:
    with Image.open(path) as image:
        return image.getpixel((0, 0))[:3] == (255, 0, 0)


def test_read_ranges_and_default(tmp_path):
    (tmp_path / "rotate.csv").write_text("pages,degrees\nP002-P003,\np005,90\n")
    assert read_rotations(tmp_path) == {"P002": 180, "P003": 180, "P005": 90}
    assert read_rotations(tmp_path / "fehlt") == {}


def test_rotate_once_and_restore(tmp_path):
    entries = _album(tmp_path)
    (tmp_path / "rotate.csv").write_text("pages,degrees\nP002-P003,180\n")
    assert apply_rotations(tmp_path, entries) == ["P002", "P003"]
    assert _marker_top_left(tmp_path / "previews/a0.png")
    assert not _marker_top_left(tmp_path / "previews/a1.png")
    with Image.open(tmp_path / "previews/a1.png") as image:
        assert image.getpixel((3, 1))[:3] == (255, 0, 0)  # jetzt unten rechts
    assert apply_rotations(tmp_path, entries) == []  # zweimal laden dreht nicht zurück

    (tmp_path / "rotate.csv").write_text("pages,degrees\nP003,180\n")
    assert apply_rotations(tmp_path, entries) == ["P002"]
    assert _marker_top_left(tmp_path / "previews/a1.png")
    assert not (tmp_path / "previews-original" / "a1.png").exists()
    assert (tmp_path / "previews-original" / "a2.png").exists()


def test_unknown_page_rejected(tmp_path):
    entries = _album(tmp_path, count=2)
    (tmp_path / "rotate.csv").write_text("pages,degrees\nP002-P004,180\n")
    with pytest.raises(ValueError, match="P003"):
        apply_rotations(tmp_path, entries)


def test_label_ranges_and_append(tmp_path):
    from kochbuch_import.rotate import add_rotations, label_ranges

    assert label_ranges(["P005", "P003", "P004", "P009"]) == ["P003-P005", "P009"]
    add_rotations(tmp_path, ["P002", "P003"])
    add_rotations(tmp_path, ["P007"])
    assert read_rotations(tmp_path) == {"P002": 180, "P003": 180, "P007": 180}


def test_upside_down_pages_are_listed_turned_and_reported(tmp_path):
    import json

    from kochbuch_import.cli import _rotate_upside_down

    entries = _album(tmp_path)
    (tmp_path / "analysis").mkdir()
    for i, flag in enumerate([False, True, True]):
        (tmp_path / "analysis" / f"a{i}.json").write_text(json.dumps({"upside_down": flag}))
    assert _rotate_upside_down(tmp_path, entries, {"a0", "a1", "a2"}) == {"a1", "a2"}
    assert read_rotations(tmp_path) == {"P002": 180, "P003": 180}
    assert not _marker_top_left(tmp_path / "previews/a1.png")
    # schon gelistete Seiten werden nicht nochmal eingetragen
    assert _rotate_upside_down(tmp_path, entries, {"a0", "a1", "a2"}) == set()


def test_photo_pages_follow_their_text_neighbours():
    from kochbuch_import.cli import _upside_down_labels

    pages = [
        ("P001", False, False),
        ("P002", False, True),  # Bild zwischen aufrechter und verkehrter Seite: bleibt
        ("P003", True, False),
        ("P004", True, True),  # Bild zwischen zwei verkehrten Seiten: drehen
        ("P005", True, False),
        ("P006", True, True),  # am Ende ohne Textseite danach: nicht raten
    ]
    assert [label for label, turn in _upside_down_labels(pages) if turn] == ["P003", "P004", "P005"]
