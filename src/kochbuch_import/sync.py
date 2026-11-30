"""Nachtrag: Notizen, Portionen und Foto aus recipes.csv in schon importierte Rezepte übernehmen.

Für Korrekturen nach dem Import (falsch gelesene Notiz, Portionen aus einer Notiz, vertauschtes
Foto), ohne Rückbau und Neuimport. Zutaten bleiben unberührt - dafür gibt es refresh.

Aufbau der Notizen in Mealie nach dem Import: erst Mealies eigene (Infokasten, Tipp), dann unsere
ab „Quelle“ (Quelle + handschriftliche Notizen). Ersetzt wird nur der Teil ab der letzten
„Quelle“; was davor steht, bleibt. Vor jeder Änderung wird der alte Stand gesichert
(sync-backup.json, altes Bild in sync-backup/)."""

import json
import time
from pathlib import Path

from .importer import UNCHECKED_TAG, Plan, load_state

SOURCE_TITLE = "Quelle"


def _ours_start(notes: list[dict]) -> int | None:
    """Index der letzten Quelle-Notiz: ab dort stehen die Notizen aus dem Import."""
    starts = [i for i, n in enumerate(notes) if n.get("title") == SOURCE_TITLE]
    return starts[-1] if starts else None


def _short(notes: list[dict]) -> list[tuple[str, str]]:
    return [(n.get("title") or "", n.get("text") or "") for n in notes]


def _note_changes(old: list[dict], new: list[dict]) -> list[str]:
    old_s, new_s = _short(old), _short(new)
    lines = [f"  - {t}: {x!r}" for t, x in old_s if (t, x) not in new_s]
    lines += [f"  + {t}: {x!r}" for t, x in new_s if (t, x) not in old_s]
    if not lines and old_s != new_s:
        lines.append("  Notizen neu geordnet")
    return lines


def sync(
    mealie,
    state_file: Path,
    plans: list[Plan],
    only: set[str] | None,
    photo: bool = False,
    force: bool = False,
    dry_run: bool = False,
) -> list[str]:
    """Gleicht Notizen und Portionen (mit photo=True auch das Bild) mit recipes.csv ab."""
    state, log = load_state(state_file), []
    backup_file = state_file.with_name("sync-backup.json")
    backup = json.loads(backup_file.read_text()) if backup_file.exists() else []
    for plan in plans:
        recipe_id = plan.recipe_id
        slug = state["recipes"].get(recipe_id)
        if (only and recipe_id not in only) or not slug:
            continue
        if not mealie.exists(slug):
            log.append(f"{recipe_id} {slug}: nicht mehr in Mealie")
            continue
        if not force and UNCHECKED_TAG.casefold() not in {t.casefold() for t in mealie.tag_names(slug)}:
            log.append(f"{recipe_id} {slug}: bleibt (geprüft - Tag '{UNCHECKED_TAG}' entfernt; --force ändert)")
            continue
        recipe = mealie.recipe(slug)
        notes = recipe.get("notes") or []
        start = _ours_start(notes)
        if start is None:
            log.append(f"{recipe_id} {slug}: keine Notiz '{SOURCE_TITLE}' - Notizen von Hand geändert? übersprungen")
            continue
        new_notes = notes[:start] + plan.notes
        changes = _note_changes(notes[start:], plan.notes)
        old_servings = recipe.get("recipeServings")
        servings = plan.servings if plan.servings and plan.servings != old_servings else None
        if servings:
            changes.append(
                f"  Portionen: {old_servings:g} -> {servings:g}" if old_servings else f"  Portionen: {servings:g}"
            )
        new_photo = plan.photo if photo and plan.photo else None
        if new_photo:
            changes.append(f"  Foto: {new_photo.name}")
        log.append(
            f"{recipe_id} {slug}: {'würde geändert' if dry_run else 'geändert'}"
            if changes
            else f"{recipe_id} {slug}: passt"
        )
        log += changes
        if dry_run or not changes:
            continue
        entry = {"recipe": recipe_id, "slug": slug, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "notes": notes}
        entry["servings"] = old_servings
        if new_photo:
            old_image = mealie.image_bytes(recipe["id"]) if recipe.get("image") else None
            if old_image:
                target = state_file.parent / "sync-backup" / f"{slug}-{time.strftime('%Y%m%d-%H%M%S')}.webp"
                target.parent.mkdir(exist_ok=True)
                target.write_bytes(old_image)
                entry["image"] = str(target.relative_to(state_file.parent))
        backup.append(entry)
        backup_file.write_text(json.dumps(backup, indent=1, ensure_ascii=False))  # erst sichern, dann ändern
        if _short(notes) != _short(new_notes):
            mealie.set_tags_and_notes(slug, recipe.get("tags") or [], new_notes)
        if servings:
            mealie.set_details(slug, servings)
        if new_photo:
            mealie.set_image(slug, new_photo)
    return log
