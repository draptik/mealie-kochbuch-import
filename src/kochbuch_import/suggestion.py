"""Neuen Vorschlag von `group` mit einer schon bearbeiteten `recipes.csv` abgleichen.

`group` schreibt `recipes.csv` nur beim ersten Lauf; danach landet der Vorschlag in
`recipes.suggested.csv`, damit Korrekturen von Hand erhalten bleiben. Bei Buch 5 zeigte die
Prüfseite deshalb den alten Stand, obwohl der neue Vorschlag besser war.

Abgleich zu dritt: `recipes.base.csv` ist der Vorschlag, aus dem `recipes.csv` entstanden ist.
Ein Feld, das der Nutzer nicht geändert hat (recipes.csv = base), der neue Vorschlag aber schon,
lässt sich gefahrlos übernehmen. Haben beide es geändert, ist es ein Konflikt und bleibt.
"""

import csv
from dataclasses import dataclass, field
from pathlib import Path

BASE_FILE = "recipes.base.csv"
MIN_SHIFTED_TITLES = 3  # so viele Titel unter anderer ID: Rezept-IDs haben sich verschoben


@dataclass
class Merge:
    rows: list[dict]  # neue recipes.csv
    taken: list[str] = field(default_factory=list)  # "R017 photo_page: P030 -> P031"
    conflicts: list[str] = field(default_factory=list)
    shifted: bool = False  # IDs verschoben (neue Seite dazwischen) - nicht automatisch abgleichen


def read_rows(path: Path) -> list[dict]:
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def write_rows(path: Path, rows: list[dict], fields: list[str]) -> None:
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def _shifted(base: dict[str, dict], new: dict[str, dict]) -> bool:
    titles = {row["title"]: rid for rid, row in base.items()}
    moved = sum(1 for rid, row in new.items() if titles.get(row["title"], rid) != rid)
    return moved >= MIN_SHIFTED_TITLES


def merge(base_rows: list[dict], mine_rows: list[dict], new_rows: list[dict]) -> Merge:
    """Änderungen des neuen Vorschlags übernehmen, wo der Nutzer nichts geändert hat."""
    base = {r["recipe_id"]: r for r in base_rows}
    new = {r["recipe_id"]: r for r in new_rows}
    if _shifted(base, new):
        return Merge(rows=mine_rows, shifted=True)
    result = Merge(rows=[])
    for mine in mine_rows:
        rid = mine["recipe_id"]
        old, fresh = base.get(rid), new.get(rid)
        if fresh is None:
            result.conflicts.append(f"{rid}: fehlt im neuen Vorschlag - bleibt")
            result.rows.append(mine)
            continue
        row = dict(mine)
        for key, value in fresh.items():
            before = (old or {}).get(key, "")
            if key == "recipe_id" or value == before or value == mine.get(key, ""):
                continue
            if mine.get(key, "") == before:
                row[key] = value
                result.taken.append(f"{rid} {key}: {before or '-'} -> {value or '-'}")
            else:
                result.conflicts.append(f"{rid} {key}: von Hand {mine.get(key) or '-'}, Vorschlag {value or '-'}")
        result.rows.append(row)
    known = {r["recipe_id"] for r in mine_rows}
    for rid, fresh in new.items():
        if rid not in known:
            result.rows.append(fresh)
            result.taken.append(f"{rid}: neues Rezept {fresh['title']}")
    result.rows.sort(key=lambda r: r["recipe_id"])
    return result
