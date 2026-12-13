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


def test_new_unit_halts_the_batch_run(tmp_path, monkeypatch, capsys):
    from types import SimpleNamespace

    from kochbuch_import import cli

    plans = [SimpleNamespace(recipe_id=f"R{i:03d}", tags=[]) for i in range(1, 5)]
    mealie = SimpleNamespace(created_units=[])
    imported = []

    def fake_run(mealie, chunk, state_file, line_fixes):
        imported.extend(p.recipe_id for p in chunk)
        if chunk[0].recipe_id == "R001":
            mealie.created_units.append({"id": "u1", "name": "Knoblauchzehen"})
        return []

    monkeypatch.setattr(cli.importer, "run", fake_run)
    monkeypatch.setattr(cli.audit, "run", lambda *a, **k: {"recipes": []})
    settings = SimpleNamespace(mealie_url="http://mealie")
    args = SimpleNamespace(batch_size=2, batch=None, halt=None)
    cli._import_batches(settings, mealie, plans, tmp_path, {}, args)
    assert imported == ["R001", "R002"]  # Batch 2 läuft nicht mehr
    assert "neue Einheit(en) Knoblauchzehen" in capsys.readouterr().out
