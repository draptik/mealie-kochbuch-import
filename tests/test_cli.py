"""Offline-Test: Dateien desselben Fotos aus einem anderen Album übernehmen."""

from kochbuch_import.cli import from_other_album


def test_reuse_from_other_album(tmp_path):
    test_album, book = tmp_path / "kochbuch-test", tmp_path / "das-buch"
    (test_album / "previews").mkdir(parents=True)
    (test_album / "previews" / "a1.jpeg").write_bytes(b"jpg")
    (test_album / "analysis").mkdir()
    (test_album / "analysis" / "a1.json").write_text("{}")
    book.mkdir()
    assert from_other_album(tmp_path, test_album, "previews/a1.*") is None  # nicht aus sich selbst
    assert from_other_album(tmp_path, book, "previews/a1.*") == book / "previews" / "a1.jpeg"
    assert (book / "previews" / "a1.jpeg").read_bytes() == b"jpg"
    assert from_other_album(tmp_path, book, "analysis/a1.json", lambda p: False) is None  # veraltet
    assert from_other_album(tmp_path, book, "previews/zz.*") is None
