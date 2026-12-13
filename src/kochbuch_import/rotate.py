"""Drehliste: verkehrt herum gespeicherte Fotos vor Analyse und Zuschnitt drehen.

`data/<buch>/rotate.csv` mit den Spalten `pages,degrees`, z. B. `P200-P273,180` oder `P012,90`
(Grad gegen den Uhrzeigersinn). Seiten-Labels wie auf der Prüfseite: Aufnahmereihenfolge in
`assets.json` - kommen später ältere Fotos dazu, verschieben sie sich, die Liste dann anpassen.

Das Original bleibt in `previews-original/`; `rotations.json` dort hält fest, was angewendet
ist. Dadurch ist `apply_rotations` wiederholbar und eine gestrichene Zeile stellt das Original
wieder her.
"""

import csv
import json
import shutil
from pathlib import Path

from PIL import Image

LIST_FILE = "rotate.csv"
ORIGINALS = "previews-original"
STATE_FILE = "rotations.json"
TRANSPOSE = {
    90: Image.Transpose.ROTATE_90,
    180: Image.Transpose.ROTATE_180,
    270: Image.Transpose.ROTATE_270,
}


def _label_numbers(spec: str) -> range:
    first, _, last = spec.strip().upper().partition("-")
    start = int(first.removeprefix("P"))
    end = int(last.removeprefix("P")) if last else start
    if end < start:
        raise ValueError(f"{LIST_FILE}: Bereich {spec!r} ist rückwärts")
    return range(start, end + 1)


def read_rotations(folder: Path) -> dict[str, int]:
    """Label (P001) -> Grad; leer ohne Drehliste."""
    path = folder / LIST_FILE
    if not path.exists():
        return {}
    wanted: dict[str, int] = {}
    with path.open(newline="") as f:
        for row in csv.DictReader(f):
            if not (row.get("pages") or "").strip():
                continue
            degrees = int(row.get("degrees") or 180) % 360
            if degrees and degrees not in TRANSPOSE:
                raise ValueError(f"{LIST_FILE}: nur 90, 180 oder 270 Grad, nicht {degrees}")
            for number in _label_numbers(row["pages"]):
                wanted[f"P{number:03d}"] = degrees
    return wanted


def apply_rotations(folder: Path, entries: list[dict]) -> list[str]:
    """Dreht die Vorschaubilder laut Drehliste; gibt die Labels zurück, deren Bild sich geändert hat."""
    wanted = read_rotations(folder)
    originals = folder / ORIGINALS
    state_path = originals / STATE_FILE
    applied: dict[str, int] = json.loads(state_path.read_text()) if state_path.exists() else {}
    labels = {f"P{i:03d}" for i in range(1, len(entries) + 1)}
    unknown = sorted(set(wanted) - labels)
    if unknown:
        raise ValueError(f"{LIST_FILE}: Seiten gibt es nicht ({', '.join(unknown[:5])}, …)")
    changed = []
    for number, entry in enumerate(entries, 1):
        label, asset_id = f"P{number:03d}", entry["asset_id"]
        degrees = wanted.get(label, 0)
        if applied.get(asset_id, 0) == degrees:
            continue
        preview = folder / entry["preview"]
        original = originals / preview.name
        if not original.exists():
            originals.mkdir(exist_ok=True)
            shutil.copy2(preview, original)
        if degrees:
            with Image.open(original) as image:
                image.transpose(TRANSPOSE[degrees]).save(preview, format=image.format, quality=95)
            applied[asset_id] = degrees
        else:
            shutil.copy2(original, preview)
            original.unlink()
            applied.pop(asset_id, None)
        changed.append(label)
    if changed:
        originals.mkdir(exist_ok=True)
        state_path.write_text(json.dumps(applied, indent=1, sort_keys=True))
    return changed


def label_ranges(labels: list[str]) -> list[str]:
    """["P003", "P004", "P005", "P009"] -> ["P003-P005", "P009"]."""
    numbers = sorted(int(label.removeprefix("P")) for label in labels)
    ranges: list[list[int]] = []
    for number in numbers:
        if ranges and number == ranges[-1][1] + 1:
            ranges[-1][1] = number
        else:
            ranges.append([number, number])
    return [f"P{a:03d}" if a == b else f"P{a:03d}-P{b:03d}" for a, b in ranges]


def add_rotations(folder: Path, labels: list[str], degrees: int = 180) -> None:
    """Seiten an die Drehliste anhängen (legt sie bei Bedarf an)."""
    path = folder / LIST_FILE
    new = not path.exists()
    with path.open("a", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        if new:
            writer.writerow(["pages", "degrees"])
        for spec in label_ranges(labels):
            writer.writerow([spec, degrees])
