"""JSON-Dateien in data/ lesen und schreiben - überall gleich formatiert (eingerückt, Umlaute lesbar)."""

import json
from pathlib import Path


def read_json(path: Path, default):
    """Inhalt der Datei oder default, wenn es sie (noch) nicht gibt."""
    return json.loads(path.read_text()) if path.exists() else default


def write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False))
