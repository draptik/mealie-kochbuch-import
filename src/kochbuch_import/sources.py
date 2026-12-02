"""Schlagwort für Rezepte, die nicht aus einem Buch stammen (Nutzer, 02.12.2026).

Buchrezepte tragen `Buch: <album>`; jedes andere Rezept mit Quell-Link kommt von einer Webseite
und bekommt `Quelle: Web`. Rezepte ohne Buch und ohne Link werden nur gemeldet - woher sie
stammen, weiß nur der Nutzer. Wiederholbar: neue Web-Importe werden beim nächsten Lauf
nachgezogen, Vorhandenes bleibt."""

import json
from pathlib import Path

from .importer import BOOK_PREFIX
from .mealie import Mealie

WEB_TAG = "Quelle: Web"


def tag_web_recipes(mealie: Mealie, backup_file: Path, dry_run: bool = False) -> list[str]:
    log, missing_link = [], []
    backup = json.loads(backup_file.read_text()) if backup_file.exists() else {}
    for recipe in sorted(mealie.all_recipes(), key=lambda r: r["name"].casefold()):
        names = [t["name"] for t in recipe.get("tags") or []]
        if any(n.startswith(BOOK_PREFIX) for n in names) or WEB_TAG in names:
            continue
        if not recipe.get("orgURL"):
            missing_link.append(f"  ohne Buch und ohne Link, bleibt: {recipe['name']} ({recipe['slug']})")
            continue
        log.append(f"{recipe['name']} ({recipe['slug']}): {'würde' if dry_run else 'bekommt'} '{WEB_TAG}'")
        if dry_run:
            continue
        backup.setdefault(recipe["slug"], recipe.get("tags") or [])
        backup_file.write_text(json.dumps(backup, indent=1, ensure_ascii=False))  # erst sichern, dann ändern
        mealie.add_tags_and_notes(recipe["slug"], [WEB_TAG], [])
    return log + missing_link
