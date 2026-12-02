"""Nachtrag: Notizen, Portionen, Kapitel-Tag und Foto aus recipes.csv in schon importierte Rezepte übernehmen.

Für Korrekturen nach dem Import (falsch gelesene Notiz, Portionen aus einer Notiz, vertauschtes
Foto, Kapitel aus chapters.csv), ohne Rückbau und Neuimport. Zutaten bleiben unberührt - dafür
gibt es refresh. Mit chapters_only nur die Kapitel-Tags, dann auch bei geprüften Rezepten und bei
ergänzten Dubletten (deren Rollback-Fingerabdruck wird nachgeführt).

Aufbau der Notizen in Mealie nach dem Import: erst Mealies eigene (Infokasten, Tipp), dann unsere
ab „Quelle“ (Quelle + handschriftliche Notizen). Ersetzt wird nur der Teil ab der letzten
„Quelle“; was davor steht, bleibt. Vor jeder Änderung wird der alte Stand gesichert
(sync-backup.json, altes Bild in sync-backup/)."""

import json
import time
from pathlib import Path

from .importer import CHAPTER_PREFIX, UNCHECKED_TAG, Plan, _remember_created, fingerprint, load_state, save_state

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


def _chapter_diff(tag_names: list[str], plan: Plan) -> tuple[list[str], list[str]]:
    """(hinzufügen, entfernen) für den Kapitel-Tag; ohne Kapitel im Plan bleibt alles, wie es ist."""
    if plan.chapter is None:
        return [], []
    wanted = CHAPTER_PREFIX + plan.chapter
    current = {t.casefold() for t in tag_names}
    add = [] if wanted.casefold() in current else [wanted]
    remove = [t for t in tag_names if t.startswith(CHAPTER_PREFIX) and t.casefold() != wanted.casefold()]
    return add, remove


def _chapter_lines(add: list[str], remove: list[str]) -> list[str]:
    return [f"  + Tag {t}" for t in add] + [f"  - Tag {t}" for t in remove]


def _apply_chapter(mealie, slug: str, add: list[str], remove: list[str]) -> None:
    if add:
        mealie.add_tags_and_notes(slug, add, [])
    if remove:
        mealie.remove_tags_and_notes(slug, remove, [])


def _sync_chapter_only(mealie, state, state_file, plan, slug, merged, dry_run, backup, backup_file, log) -> None:
    """Nur den Kapitel-Tag abgleichen - auch bei geprüften Rezepten, Notizen und Portionen bleiben."""
    recipe = mealie.recipe(slug)
    add, remove = _chapter_diff([t["name"] for t in recipe.get("tags") or []], plan)
    if plan.chapter is None:
        log.append(f"{plan.recipe_id} {slug}: kein Kapitel (Seite fehlt oder vor dem ersten Kapitel)")
        return
    if not add and not remove:
        log.append(f"{plan.recipe_id} {slug}: passt")
        return
    log.append(f"{plan.recipe_id} {slug}: {'würde geändert' if dry_run else 'geändert'}")
    log += _chapter_lines(add, remove)
    if dry_run:
        return
    entry = {"recipe": plan.recipe_id, "slug": slug, "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    entry["tags"] = recipe.get("tags") or []
    backup.append(entry)
    backup_file.write_text(json.dumps(backup, indent=1, ensure_ascii=False))  # erst sichern, dann ändern
    try:
        _apply_chapter(mealie, slug, add, remove)
        if merged is not None and merged.get("after"):
            merged["after"] = fingerprint(mealie.recipe(slug))  # Rollback erkennt die Ergänzung als unsere
    finally:
        _remember_created(mealie, state)  # neu angelegte Kapitel-Tags: rollback darf sie wieder löschen
        save_state(state_file, state)


def sync(
    mealie,
    state_file: Path,
    plans: list[Plan],
    only: set[str] | None,
    photo: bool = False,
    force: bool = False,
    dry_run: bool = False,
    chapters_only: bool = False,
) -> list[str]:
    """Gleicht Notizen, Portionen und Kapitel-Tag (mit photo=True auch das Bild) mit recipes.csv ab."""
    state, log = load_state(state_file), []
    backup_file = state_file.with_name("sync-backup.json")
    backup = json.loads(backup_file.read_text()) if backup_file.exists() else []
    for plan in plans:
        recipe_id = plan.recipe_id
        merged = state["merged"].get(recipe_id)
        slug = state["recipes"].get(recipe_id) or (merged or {}).get("slug")
        if (only and recipe_id not in only) or not slug:
            continue
        if not mealie.exists(slug):
            log.append(f"{recipe_id} {slug}: nicht mehr in Mealie")
            continue
        if chapters_only or merged is not None:  # Dublette: Inhalt nicht von uns, nur das Kapitel
            _sync_chapter_only(mealie, state, state_file, plan, slug, merged, dry_run, backup, backup_file, log)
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
        add, remove = _chapter_diff([t["name"] for t in recipe.get("tags") or []], plan)
        changes += _chapter_lines(add, remove)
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
        entry["tags"] = recipe.get("tags") or []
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
        if add or remove:
            try:
                _apply_chapter(mealie, slug, add, remove)
            finally:
                _remember_created(mealie, state)
                save_state(state_file, state)
    return log
