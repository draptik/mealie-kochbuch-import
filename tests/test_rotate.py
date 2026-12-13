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
