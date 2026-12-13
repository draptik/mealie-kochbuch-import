"""Offline-Test: Hinweise auf ein noch unvollständiges Album."""

from datetime import UTC, datetime

from kochbuch_import.immich import upload_warnings

NOW = datetime(2026, 12, 13, 16, 0, tzinfo=UTC)


def test_recent_upload_and_missing_previews_warn():
    assets = [
        {"createdAt": "2026-12-13T14:00:00.000Z", "resized": True},
        {"createdAt": "2026-12-13T15:55:00.000Z", "resized": False},
    ]
    warnings = upload_warnings(assets, NOW)
    assert any("vor 5 Minuten" in w for w in warnings)
    assert any("1 Fotos noch ohne Vorschaubild" in w for w in warnings)


def test_finished_album_is_quiet():
    assets = [{"createdAt": "2026-12-13T14:00:00.000Z", "resized": True}]
    assert upload_warnings(assets, NOW) == []
