"""Doppelte Lebensmittel/Einheiten in Mealie zusammenführen (Mealies eigene Merge-Funktion).

Mealie hängt dabei alle Rezeptzeilen vom einen auf den anderen Eintrag um und löscht den einen -
nicht per Knopfdruck rückgängig zu machen (dafür das VM-Backup). Damit sich der Inhalt notfalls
wiederherstellen lässt, wird vorher jede betroffene Rezeptzeile notiert (merge-log.json).
Freigegebene Paare stehen in merges.csv.
"""

import csv
import json
from datetime import datetime
from pathlib import Path

from .mealie import Mealie

MERGES_FILE = Path(__file__).with_name("merges.csv")
KEY = {"foods": "food", "units": "unit"}


def load_merges(path: Path = MERGES_FILE) -> list[dict]:
    """Namen bleiben ungekürzt: " Butter" (mit Leerzeichen) ist ein anderer Eintrag als "Butter"."""
    with path.open(newline="", encoding="utf-8") as f:
        return [{**row, "kind": row["kind"].strip()} for row in csv.DictReader(f)]


def _exact(items: list[dict], name: str) -> dict | None:
    return next((i for i in items if (i.get("name") or "") == name), None) or next(
        (i for i in items if (i.get("name") or "").strip() == name), None
    )


def usages(mealie: Mealie) -> dict[str, list[dict]]:
    """Eintrags-ID -> betroffene Rezeptzeilen (Rezept, Position, Originaltext)."""
    result: dict[str, list[dict]] = {}
    for summary in mealie.all_recipes():
        for index, ingredient in enumerate(mealie.recipe(summary["slug"]).get("recipeIngredient") or []):
            for key in KEY.values():
                item_id = (ingredient.get(key) or {}).get("id")
                if item_id:
                    result.setdefault(item_id, []).append(
                        {
                            "recipe": summary["slug"],
                            "index": index,
                            "referenceId": ingredient.get("referenceId"),
                            "originalText": ingredient.get("originalText"),
                        }
                    )
    return result


def run(mealie: Mealie, log_file: Path, dry_run: bool, merges: list[dict] | None = None) -> list[str]:
    plan = merges if merges is not None else load_merges()
    items = {kind: mealie.organizers(kind) for kind in KEY}
    refs = usages(mealie)
    log = json.loads(log_file.read_text()) if log_file.exists() else {"merges": []}
    out = []
    for merge in plan:
        kind = merge["kind"]
        source, target = _exact(items[kind], merge["from"]), _exact(items[kind], merge["to"])
        if source is None:
            continue  # schon zusammengeführt
        if target is None or target["id"] == source["id"]:
            out.append(f"{kind} '{merge['from']}' -> '{merge['to']}': Ziel fehlt - übersprungen")
            continue
        lines = refs.get(source["id"], [])
        out.append(f"{kind} '{source['name']}' -> '{target['name']}' ({len(lines)} Rezeptzeilen)")
        if dry_run:
            continue
        entry = {"at": datetime.now().isoformat(timespec="seconds"), "kind": kind, "from": source, "to": target}
        entry["lines"] = lines
        log["merges"].append(entry)
        log_file.write_text(json.dumps(log, indent=1, ensure_ascii=False))  # erst notieren, dann ändern
        mealie.merge_organizer(kind, source["id"], target["id"])
        items[kind] = [i for i in items[kind] if i["id"] != source["id"]]
        refs.setdefault(target["id"], []).extend(lines)
    return out


def verify(mealie: Mealie, log_file: Path, since: str = "") -> list[str]:
    """Nach dem Zusammenführen: Quelle weg, jede notierte Zeile zeigt jetzt aufs Ziel. Mit since nur
    die Einträge ab diesem Zeitpunkt - ältere Zeilen hat refresh/reparse seither oft neu zerlegt.
    since und "at" sind beide datetime.isoformat(timespec="seconds"), also als Text vergleichbar."""
    if not log_file.exists():
        return []
    refs, problems = usages(mealie), []
    for entry in json.loads(log_file.read_text())["merges"]:
        if entry.get("at", "") < since:
            continue
        if mealie.organizer_by_id(entry["kind"], entry["from"]["id"]) is not None:
            problems.append(f"'{entry['from']['name']}' existiert noch")
        at_target = {(r["recipe"], r["index"]) for r in refs.get(entry["to"]["id"], [])}
        missing = [line for line in entry["lines"] if (line["recipe"], line["index"]) not in at_target]
        if missing:
            problems.append(f"'{entry['from']['name']}': {len(missing)} Zeilen nicht beim Ziel")
    return problems
