"""Nachtrag: Notizen, Portionen, Buchdaten und Foto aus recipes.csv in schon importierte Rezepte übernehmen.

Für Korrekturen nach dem Import (falsch gelesene Notiz, Portionen aus einer Notiz, vertauschtes
Foto), ohne Rückbau und Neuimport. Zutaten bleiben unberührt - dafür gibt es refresh.
Buchdaten: Kapitel-Tag (chapters.csv), Autor-Tags (authors.txt) und Beschreibung
(descriptions.csv). Mit book_only nur diese, dann auch bei geprüften Rezepten; bei ergänzten
Dubletten immer nur die Tags (deren Rollback-Fingerabdruck wird nachgeführt), ihre Beschreibung
ist nicht von uns.

Aufbau der Notizen in Mealie nach dem Import: erst Mealies eigene (Infokasten, Tipp), dann unsere
ab „Quelle“ (Quelle + handschriftliche Notizen). Ersetzt wird nur der Teil ab der letzten
„Quelle“; was davor steht, bleibt. Vor jeder Änderung wird der alte Stand gesichert
(sync-backup.json, altes Bild in sync-backup/)."""

import json
import time
from pathlib import Path

from .importer import (
    AUTHOR_PREFIX,
    CHAPTER_PREFIX,
    UNCHECKED_TAG,
    Plan,
    _remember_created,
    fingerprint,
    load_state,
    save_state,
)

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


def _tag_diff(tag_names: list[str], plan: Plan, keep: set[str] | None = None) -> tuple[list[str], list[str]]:
    """(hinzufügen, entfernen) für Kapitel- und Autor-Tags; Autor-Tags werden nie entfernt.

    Eigenes Rezept (keep gesetzt): jedes andere Kapitel geht - auch eins, das Mealies KI beim Import
    aus den vorhandenen Tags gewählt hat -, außer denen in keep (Kapitel der Bücher, die das Rezept
    als Dublette ergänzt haben). Ergänzte Dublette (keep None): sie gehört zu einem anderen Buch,
    nur andere Kapitel dieses Buchs gehen (chapters.csv korrigiert)."""
    wanted = [CHAPTER_PREFIX + plan.chapter] if plan.chapter is not None else []
    wanted += [AUTHOR_PREFIX + a for a in plan.authors]
    current = {t.casefold() for t in tag_names}
    add = [t for t in wanted if t.casefold() not in current]
    if plan.chapter is None:
        return add, []
    if keep is not None:
        allowed = {w.casefold() for w in wanted} | {k.casefold() for k in keep}
        return add, [t for t in tag_names if t.startswith(CHAPTER_PREFIX) and t.casefold() not in allowed]
    own = {(CHAPTER_PREFIX + c).casefold() for c in plan.book_chapters if c != plan.chapter}
    return add, [t for t in tag_names if t.casefold() in own]


def _description_change(recipe: dict, plan: Plan) -> str | None:
    """Neue Beschreibung, wenn descriptions.csv eine andere hat; sonst None."""
    if plan.description is None:
        return None
    old = (recipe.get("description") or "").strip()
    return plan.description if " ".join(plan.description.split()) != " ".join(old.split()) else None


def _description_lines(recipe: dict, new: str) -> list[str]:
    old = (recipe.get("description") or "").strip()
    return [f"  Beschreibung: {_cut(old) or '(leer)'} -> {_cut(new) or '(leer)'}"]


def _cut(text: str, width: int = 70) -> str:
    text = " ".join(text.split())
    return text if len(text) <= width else text[: width - 1] + "…"


def _tag_lines(add: list[str], remove: list[str]) -> list[str]:
    return [f"  + Tag {t}" for t in add] + [f"  - Tag {t}" for t in remove]


def _apply_tags(mealie, slug: str, add: list[str], remove: list[str]) -> None:
    if add:
        mealie.add_tags_and_notes(slug, add, [])
    if remove:
        mealie.remove_tags_and_notes(slug, remove, [])


def _sync_book_only(mealie, state, state_file, plan, slug, merged, dry_run, backup, backup_file, log, keep) -> None:
    """Nur Buchdaten abgleichen - auch bei geprüften Rezepten; Notizen und Portionen bleiben."""
    recipe = mealie.recipe(slug)
    add, remove = _tag_diff([t["name"] for t in recipe.get("tags") or []], plan, None if merged is not None else keep)
    description = None if merged is not None else _description_change(recipe, plan)
    if plan.chapter is None and not plan.authors and plan.description is None:
        log.append(f"{plan.recipe_id} {slug}: keine Buchdaten (kein Kapitel, Autor oder Beschreibung)")
        return
    if not add and not remove and description is None:
        log.append(f"{plan.recipe_id} {slug}: passt")
        return
    log.append(f"{plan.recipe_id} {slug}: {'würde geändert' if dry_run else 'geändert'}")
    log += _tag_lines(add, remove)
    if description is not None:
        log += _description_lines(recipe, description)
    if dry_run:
        return
    entry = {"recipe": plan.recipe_id, "slug": slug, "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    entry["tags"] = recipe.get("tags") or []
    entry["description"] = recipe.get("description") or ""
    backup.append(entry)
    backup_file.write_text(json.dumps(backup, indent=1, ensure_ascii=False))  # erst sichern, dann ändern
    try:
        if description is not None:
            mealie.set_description(slug, description)
        _apply_tags(mealie, slug, add, remove)
        if merged is not None and merged.get("after"):
            merged["after"] = fingerprint(mealie.recipe(slug))  # Rollback erkennt die Ergänzung als unsere
    finally:
        _remember_created(mealie, state)  # neu angelegte Tags: rollback darf sie wieder löschen
        save_state(state_file, state)


def sync(
    mealie,
    state_file: Path,
    plans: list[Plan],
    only: set[str] | None,
    photo: bool = False,
    force: bool = False,
    dry_run: bool = False,
    book_only: bool = False,
    foreign_chapters: dict[str, set[str]] | None = None,
) -> list[str]:
    """Gleicht Notizen, Portionen und Buchdaten (mit photo=True auch das Bild) mit recipes.csv ab.

    foreign_chapters: Slug -> Kapitel-Tags anderer Bücher, die dieses Rezept als Dublette ergänzt
    haben; die bleiben."""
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
        if book_only or merged is not None:  # Dublette: Inhalt nicht von uns, nur die Tags
            keep = (foreign_chapters or {}).get(slug, set())
            _sync_book_only(mealie, state, state_file, plan, slug, merged, dry_run, backup, backup_file, log, keep)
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
        keep = (foreign_chapters or {}).get(slug, set())
        add, remove = _tag_diff([t["name"] for t in recipe.get("tags") or []], plan, keep)
        changes += _tag_lines(add, remove)
        description = _description_change(recipe, plan)
        if description is not None:
            changes += _description_lines(recipe, description)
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
        entry["description"] = recipe.get("description") or ""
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
        if description is not None:
            mealie.set_description(slug, description)
        if add or remove:
            try:
                _apply_tags(mealie, slug, add, remove)
            finally:
                _remember_created(mealie, state)
                save_state(state_file, state)
    return log
