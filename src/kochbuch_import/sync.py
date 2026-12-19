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

import time
from dataclasses import dataclass, field
from pathlib import Path

from . import group
from .importer import fingerprint, is_checked, load_state, remember_created, save_state, shorten
from .jsonfile import read_json, write_json
from .planning import AUTHOR_PREFIX, CHAPTER_PREFIX, UNCHECKED_TAG, Plan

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


VERDICT_TAGS = {*group.VERDICT_TAGS.values(), group.MIXED_TAG}


def _verdict_diff(tag_names: list[str], plan: Plan) -> tuple[list[str], list[str]]:
    """(hinzufügen, entfernen) für den Bewertungs-Tag aus recipes.csv (z. B. Post-it einem anderen
    Rezept zugeordnet). Nur beim vollen Abgleich: Buchdaten-Abgleich lässt die Bewertung in Ruhe."""
    wanted = [t for t in plan.tags if t in VERDICT_TAGS]
    return [t for t in wanted if t not in tag_names], [t for t in tag_names if t in VERDICT_TAGS and t not in wanted]


def _description_change(recipe: dict, plan: Plan) -> str | None:
    """Neue Beschreibung, wenn descriptions.csv eine andere hat; sonst None."""
    if plan.description is None:
        return None
    old = (recipe.get("description") or "").strip()
    return plan.description if " ".join(plan.description.split()) != " ".join(old.split()) else None


def _description_lines(recipe: dict, new: str) -> list[str]:
    old = (recipe.get("description") or "").strip()
    return [f"  Beschreibung: {shorten(old, 70) or '(leer)'} -> {shorten(new, 70) or '(leer)'}"]


def _tag_lines(add: list[str], remove: list[str]) -> list[str]:
    return [f"  + Tag {t}" for t in add] + [f"  - Tag {t}" for t in remove]


def _apply_tags(mealie, slug: str, add: list[str], remove: list[str]) -> None:
    if add:
        mealie.add_tags_and_notes(slug, add, [])
    if remove:
        mealie.remove_tags_and_notes(slug, remove, [])


@dataclass
class _Run:
    """Was alle Rezepte eines sync-Laufs teilen."""

    mealie: object
    state: dict
    state_file: Path
    dry_run: bool
    backup: list = field(default_factory=list)

    @property
    def backup_file(self) -> Path:
        return self.state_file.with_name("sync-backup.json")

    def back_up(self, entry: dict) -> None:
        self.backup.append(entry)
        write_json(self.backup_file, self.backup)

    def remember_created_tags(self) -> None:
        """Neu angelegte Tags notieren: rollback darf sie wieder löschen."""
        remember_created(self.mealie, self.state)
        save_state(self.state_file, self.state)


@dataclass
class _Change:
    """Geplante Änderung an einem Rezept. before: die alten Werte für sync-backup.json."""

    recipe: dict
    before: dict
    lines: list[str]
    add: list[str]
    remove: list[str]
    description: str | None
    notes: list[dict] | None = None  # neue Notizen; None = bleiben
    servings: float | None = None
    photo: Path | None = None
    yield_: tuple[float | None, str | None] | None = None  # (Menge, Text); None = bleibt


def _book_data_change(recipe: dict, plan: Plan, keep: set[str] | None, own_description: bool) -> _Change:
    """Nur Kapitel/Autor-Tags und Beschreibung. own_description=False bei ergänzten Dubletten."""
    add, remove = _tag_diff([t["name"] for t in recipe.get("tags") or []], plan, keep)
    description = _description_change(recipe, plan) if own_description else None
    lines = _tag_lines(add, remove) + (_description_lines(recipe, description) if description is not None else [])
    before = {"tags": recipe.get("tags") or [], "description": recipe.get("description") or ""}
    return _Change(recipe, before, lines, add, remove, description)


def _full_change(recipe: dict, plan: Plan, photo: bool, keep: set[str]) -> _Change | None:
    """Notizen, Portionen, ggf. Foto und Buchdaten; None, wenn unsere Notizen nicht zu finden sind."""
    notes = recipe.get("notes") or []
    start = _ours_start(notes)
    if start is None:
        return None
    new_notes = notes[:start] + plan.notes
    lines = _note_changes(notes[start:], plan.notes)
    old_servings = recipe.get("recipeServings")
    servings = plan.servings if plan.servings and plan.servings != old_servings else None
    if servings:
        lines.append(f"  Portionen: {old_servings:g} -> {servings:g}" if old_servings else f"  Portionen: {servings:g}")
    old_yield = (recipe.get("recipeYieldQuantity") or 0, recipe.get("recipeYield") or "")
    new_yield = None
    if plan.yield_label and (plan.yield_quantity or 0, plan.yield_text or "") != old_yield:
        new_yield = (plan.yield_quantity, plan.yield_text)
        old_label = " ".join(x for x in (f"{old_yield[0]:g}" if old_yield[0] else "", old_yield[1]) if x)
        lines.append(f"  Ergibt: {old_label} -> {plan.yield_label}" if old_label else f"  Ergibt: {plan.yield_label}")
    if plan.yield_label and not plan.servings and old_servings:  # Portionen von Mealies KI
        new_yield = (plan.yield_quantity, plan.yield_text)
        lines.append(f"  Portionen: {old_servings:g} -> leer (Ergibt {plan.yield_label})")
    new_photo = plan.photo if photo and plan.photo else None
    if new_photo:
        lines.append(f"  Foto: {new_photo.name}")
    book = _book_data_change(recipe, plan, keep, own_description=True)
    add_verdict, remove_verdict = _verdict_diff([t["name"] for t in recipe.get("tags") or []], plan)
    book.add += add_verdict
    book.remove += remove_verdict
    book.lines += _tag_lines(add_verdict, remove_verdict)
    before = {
        "notes": notes,
        "servings": old_servings,
        "yield_quantity": old_yield[0],
        "yield": old_yield[1],
        **book.before,
    }
    changed_notes = new_notes if _short(notes) != _short(new_notes) else None
    return _Change(
        recipe,
        before,
        lines + book.lines,
        book.add,
        book.remove,
        book.description,
        changed_notes,
        servings,
        new_photo,
        new_yield,
    )


def _back_up_image(run: _Run, slug: str, recipe: dict) -> str | None:
    """Altes Rezeptbild nach sync-backup/ sichern; Pfad relativ zum Buchordner."""
    old_image = run.mealie.image_bytes(recipe["id"]) if recipe.get("image") else None
    if not old_image:
        return None
    target = run.state_file.parent / "sync-backup" / f"{slug}-{time.strftime('%Y%m%d-%H%M%S')}.webp"
    target.parent.mkdir(exist_ok=True)
    target.write_bytes(old_image)
    return str(target.relative_to(run.state_file.parent))


def _apply(run: _Run, recipe_id: str, slug: str, change: _Change, merged: dict | None = None) -> None:
    """Erst sichern, dann ändern."""
    entry = {"recipe": recipe_id, "slug": slug, "time": time.strftime("%Y-%m-%d %H:%M:%S"), **change.before}
    image = _back_up_image(run, slug, change.recipe) if change.photo else None
    if image:
        entry["image"] = image
    run.back_up(entry)
    mealie = run.mealie
    if change.notes is not None:
        mealie.set_tags_and_notes(slug, change.recipe.get("tags") or [], change.notes)
    if change.servings or change.yield_:
        mealie.set_details(slug, change.servings, *(change.yield_ or (None, None)))
    if change.photo:
        mealie.set_image(slug, change.photo)
    if change.description is not None:
        mealie.set_description(slug, change.description)
    try:
        _apply_tags(mealie, slug, change.add, change.remove)
        if merged is not None and merged.get("after"):
            merged["after"] = fingerprint(mealie.recipe(slug))  # Rollback erkennt die Ergänzung als unsere
    finally:
        run.remember_created_tags()


def _report(log: list[str], recipe_id: str, slug: str, change: _Change, dry_run: bool) -> None:
    status = ("würde geändert" if dry_run else "geändert") if change.lines else "passt"
    log.append(f"{recipe_id} {slug}: {status}")
    log += change.lines


def _sync_book_only(run: _Run, plan: Plan, slug: str, merged: dict | None, keep: set[str], log: list[str]) -> None:
    """Nur Buchdaten abgleichen - auch bei geprüften Rezepten; Notizen und Portionen bleiben."""
    if plan.chapter is None and not plan.authors and plan.description is None:
        log.append(f"{plan.recipe_id} {slug}: keine Buchdaten (kein Kapitel, Autor oder Beschreibung)")
        return
    is_merged = merged is not None  # ergänzte Dublette: Beschreibung nicht von uns, Kapitel nur dieses Buchs
    change = _book_data_change(run.mealie.recipe(slug), plan, None if is_merged else keep, not is_merged)
    _report(log, plan.recipe_id, slug, change, run.dry_run)
    if change.lines and not run.dry_run:
        _apply(run, plan.recipe_id, slug, change, merged)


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
    run = _Run(mealie, load_state(state_file), state_file, dry_run)
    run.backup = read_json(run.backup_file, [])
    log: list[str] = []
    for plan in plans:
        recipe_id = plan.recipe_id
        merged = run.state["merged"].get(recipe_id)
        slug = run.state["recipes"].get(recipe_id) or (merged or {}).get("slug")
        if (only and recipe_id not in only) or not slug:
            continue
        if not mealie.exists(slug):
            log.append(f"{recipe_id} {slug}: nicht mehr in Mealie")
            continue
        keep = (foreign_chapters or {}).get(slug, set())
        if book_only or merged is not None:  # Dublette: Inhalt nicht von uns, nur die Tags
            _sync_book_only(run, plan, slug, merged, keep, log)
            continue
        if not force and is_checked(mealie, slug):
            log.append(f"{recipe_id} {slug}: bleibt (geprüft - Tag '{UNCHECKED_TAG}' entfernt; --force ändert)")
            continue
        change = _full_change(mealie.recipe(slug), plan, photo, keep)
        if change is None:
            log.append(f"{recipe_id} {slug}: keine Notiz '{SOURCE_TITLE}' - Notizen von Hand geändert? übersprungen")
            continue
        _report(log, recipe_id, slug, change, dry_run)
        if change.lines and not dry_run:
            _apply(run, recipe_id, slug, change)
    return log
