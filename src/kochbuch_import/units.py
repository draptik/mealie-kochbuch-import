"""Prüfliste typischer Kochbuch-Einheiten (units.csv) gegen Mealie.

Fehlt eine Einheit, weicht Mealies Parser auf eine ähnlich klingende aus („1 Rolle Blätterteig“
-> Knolle). Deshalb vor dem ersten Import eines Buchs prüfen und Fehlendes anlegen.
"""

import csv
from pathlib import Path

from .mealie import Mealie

UNITS_FILE = Path(__file__).with_name("units.csv")


def load_units(path: Path = UNITS_FILE) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return [{k: (v or "").strip() for k, v in row.items()} for row in csv.DictReader(f)]


def check(mealie: Mealie, wanted: list[dict]) -> tuple[list[dict], list[tuple[dict, dict]]]:
    """(fehlende Einheiten, [(vorhandene Einheit, Soll)] ohne Pluralnamen)."""
    missing, without_plural = [], []
    for unit in wanted:
        names = [unit[k] for k in ("name", "pluralName") if unit[k]]
        found = next(filter(None, (mealie.find_organizer("units", n) for n in names)), None)
        if not found:
            missing.append(unit)
        elif not (found.get("pluralName") or "").strip() and unit["pluralName"]:
            without_plural.append((found, unit))
    return missing, without_plural


def apply(mealie: Mealie, missing: list[dict], without_plural: list[tuple[dict, dict]]) -> list[str]:
    log = []
    for unit in missing:
        body = {"name": unit["name"], "pluralName": unit["pluralName"] or None}
        if unit["abbreviation"]:
            body["abbreviation"] = unit["abbreviation"]
        mealie.create_unit(body)
        log.append(f"angelegt: {unit['name']} / {unit['pluralName']}")
    for found, unit in without_plural:
        mealie.update_organizer("units", found["id"], {"pluralName": unit["pluralName"]})
        log.append(f"Plural gesetzt: {found['name']} -> {unit['pluralName']}")
    return log
