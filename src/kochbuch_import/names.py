"""Namen und Pluralnamen vorhandener Lebensmittel/Einheiten in Mealie korrigieren.

Mealie zeigt bei Mengen über 1 den Pluralnamen - viele vorhandene Einträge haben falsche
(„orange juices“, „Sonnenblumenöle“) oder nur Pluralnamen („1 Zweige“). Die vom Nutzer
freigegebenen Korrekturen stehen in name_fixes.csv (eine Zeile pro Feld, in Reihenfolge: erst
umbenennen, dann den Plural des neuen Namens setzen). Vorher wird jeder alte Wert gesichert;
undo() stellt genau diese Werte wieder her, sofern niemand sie inzwischen geändert hat.
"""

import csv
import json
from pathlib import Path

from .mealie import Mealie
from .naming import name_key

FIXES_FILE = Path(__file__).with_name("name_fixes.csv")
FORMS_FILE = Path(__file__).with_name("noun_forms.csv")  # vom Nutzer korrigierte Formen, vor dem Modell


def load_fixes(path: Path = FIXES_FILE) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as f:
        return [{k: v.strip() for k, v in row.items()} for row in csv.DictReader(f)]


def add_fixes(source: Path, target: Path = FIXES_FILE) -> int:
    """Freigegebene Zeilen (gleiches Format) an name_fixes.csv anhängen, ohne Doppelte."""
    existing = load_fixes(target)
    known = {(f["kind"], f["name"], f["field"]) for f in existing}
    new = [f for f in load_fixes(source) if (f["kind"], f["name"], f["field"]) not in known]
    with target.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["kind", "name", "field", "value"], lineterminator="\n")
        writer.writerows(new)
    return len(new)


def _find(items: list[dict], name: str, claimed: frozenset[str] = frozenset()) -> dict | None:
    """Eintrag mit genau diesem Namen, sonst ohne Groß-/Kleinschreibung und Leerzeichen am Rand
    ("Sake" und "sake" sind in Mealie zwei Einträge - jeder bekommt seine eigene Korrektur).
    Ein Eintrag, der unter seinem genauen Namen eigene Korrekturen hat (claimed), wird nicht über
    die ungenaue Suche gefunden: Sonst ändert die Zeile einer inzwischen zusammengeführten
    Dublette ("sake") den verbliebenen Eintrag ("Sake"), und beide Zeilen kippen hin und her."""
    exact = next((i for i in items if (i.get("name") or "").strip() == name), None)
    if exact:
        return exact
    return next(
        (
            i
            for i in items
            if name_key(i.get("name") or "") == name_key(name) and (i.get("name") or "").strip() not in claimed
        ),
        None,
    )


def apply(mealie: Mealie, backup_file: Path, dry_run: bool, fixes: list[dict] | None = None) -> list[str]:
    """Korrekturen anwenden; bereits korrekte Werte bleiben unangetastet (mehrfach ausführbar)."""
    backup = json.loads(backup_file.read_text()) if backup_file.exists() else {"changes": []}
    log, items = [], {kind: mealie.organizers(kind) for kind in ("foods", "units")}
    fixes = fixes if fixes is not None else load_fixes()
    claimed = {kind: frozenset(f["name"] for f in fixes if f["kind"] == kind) for kind in items}
    for fix in fixes:
        item = _find(items[fix["kind"]], fix["name"], claimed[fix["kind"]])
        if item is None and fix["field"] == "name" and _find(items[fix["kind"]], fix["value"]):
            continue  # schon umbenannt
        if item is None:
            log.append(f"{fix['kind']} '{fix['name']}' nicht gefunden - übersprungen")
            continue
        before = item.get(fix["field"])
        if before == fix["value"]:
            continue
        log.append(f"{fix['kind']} '{fix['name']}': {fix['field']} {before!r} -> {fix['value']!r}")
        if dry_run:
            item[fix["field"]] = fix["value"]  # Folgezeilen (Plural nach Umbenennung) finden den neuen Namen
            continue
        change = {"kind": fix["kind"], "id": item["id"], "field": fix["field"], "before": before, "after": fix["value"]}
        backup["changes"].append(change)
        backup_file.write_text(json.dumps(backup, indent=1, ensure_ascii=False))  # erst sichern, dann ändern
        item.update(mealie.update_organizer(fix["kind"], item["id"], {fix["field"]: fix["value"]}))
    return log


def undo(mealie: Mealie, backup_file: Path, dry_run: bool) -> list[str]:
    """Alle gesicherten Änderungen in umgekehrter Reihenfolge zurücknehmen."""
    if not backup_file.exists():
        return ["Nichts zurückzunehmen"]
    backup = json.loads(backup_file.read_text())
    log, remaining = [], []
    for change in reversed(backup["changes"]):
        current = mealie.organizer_by_id(change["kind"], change["id"])
        if current is None or current.get(change["field"]) != change["after"]:
            log.append(f"{change['kind']} {change['id']}: {change['field']} inzwischen geändert - bleibt")
            remaining.insert(0, change)
            continue
        log.append(f"{change['kind']} '{current['name']}': {change['field']} -> {change['before']!r}")
        if not dry_run:
            mealie.update_organizer(change["kind"], change["id"], {change["field"]: change["before"]})
    if not dry_run:
        backup["changes"] = remaining
        backup_file.write_text(json.dumps(backup, indent=1, ensure_ascii=False))
    return log


UMLAUTS = str.maketrans("äöüÄÖÜ", "aouAOU")


def same_spelling(name: str, form: str) -> bool:
    """Gleiche Schreibweise bis auf Endung und Umlaut ("Salatblätter"/"Salatblatt" ja,
    "Minzblätter"/"Minzeblatt" nein): höchstens die letzten 3 Zeichen dürfen abweichen."""
    a, b = name.casefold().translate(UMLAUTS), form.casefold().translate(UMLAUTS)
    common = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    return common >= max(len(a), len(b)) - 3


class NounForms:
    """Singular/Plural neuer Lebensmittel vom Sprachmodell, gemerkt in einer Datei: ein erneuter
    Import (nach Rollback) bekommt dieselben Namen und kostet nichts."""

    def __init__(self, ask, cache_file: Path, overrides_file: Path = FORMS_FILE):
        self._ask, self._file = ask, cache_file  # ask([(name, line)]) -> {"items": [{input, singular, plural}]}
        self._cache = json.loads(cache_file.read_text()) if cache_file.exists() else {}
        with overrides_file.open(newline="", encoding="utf-8") as f:
            self._overrides = {
                r["name"].strip(): (r["singular"].strip(), r["plural"].strip()) for r in csv.DictReader(f)
            }

    def __call__(self, name: str, line: str = "") -> tuple[str, str]:
        if name in self._overrides:
            return self._overrides[name]
        if name not in self._cache:
            forms = None
            for _ in range(2):  # einmal nachfragen, wenn das Modell die Schreibweise ändert
                answer = self._ask([(name, line or name)])
                item = next((i for i in answer["items"] if i["input"] == name), None)
                candidate = (item["singular"].strip(), item["plural"].strip()) if item else None
                if candidate and all(same_spelling(name, form) for form in candidate):
                    forms = candidate
                    break
            self._cache[name] = list(forms or (name, name))
            self._file.parent.mkdir(parents=True, exist_ok=True)
            self._file.write_text(json.dumps(self._cache, indent=1, ensure_ascii=False, sort_keys=True))
        singular, plural = self._cache[name]
        return singular, plural
