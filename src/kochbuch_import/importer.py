"""Import nach Mealie: recipes.csv (mit den Korrekturen des Nutzers) -> ein Mealie-Rezept pro Zeile.

Pro Rezept: KI-Import aus den Textseiten, zugeschnittenes Foto als Rezeptbild, Tags
`Buch: <album>`, `ungeprüft` und ggf. die Bewertung, Notizen mit Quelle und Post-its.
Bereits importierte Rezepte stehen in imported.json und werden übersprungen; dort stehen auch
die vom Import angelegten Tags, damit rollback() genau das wieder entfernen kann.
"""

import copy
import csv
import json
import re
from pathlib import Path

from .ingredients import structured_ingredients, without_generic_titles
from .jsonfile import read_json, write_json
from .mealie import Mealie
from .planning import AUTHOR_PREFIX, CHAPTER_PREFIX, UNCHECKED_TAG, Plan, normal_case


def load_state(state_file: Path) -> dict:
    """{"recipes": {Rezept-ID: Slug}, "created_tags": [...], "created_foods"/"created_units": [{id, name}]}."""
    state = read_json(state_file, {})
    return {
        "recipes": state.get("recipes", {}),
        "created_tags": state.get("created_tags", []),
        "created_foods": state.get("created_foods", []),
        "created_units": state.get("created_units", []),
        # Dubletten: vorhandenes Rezept nur ergänzt - {Rezept-ID: {"slug", "tags", "notes"}}
        "merged": state.get("merged", {}),
        # Web-Fassungen, die durch die Buchfassung ersetzt und gelöscht wurden - {Rezept-ID: {"slug", "name"}}
        "replaced": state.get("replaced", {}),
    }


def save_state(state_file: Path, state: dict) -> None:
    write_json(state_file, state)


def remember_created(mealie: Mealie, state: dict) -> None:
    for name in mealie.created_tags:
        if name not in state["created_tags"]:
            state["created_tags"].append(name)
    for kind in ("foods", "units"):
        known = {x["id"] for x in state[f"created_{kind}"]}
        state[f"created_{kind}"] += [x for x in getattr(mealie, f"created_{kind}") if x["id"] not in known]


def _plausible_case(word: str) -> bool:
    """Abkürzung ("BLT", bis 4 Buchstaben) oder jeder Teil höchstens mit großem Anfangsbuchstaben."""
    if word.isupper() and len(word) <= 4:
        return True
    letters = ["".join(c for c in part if c.isalpha()) for part in word.split("-")]
    return all(part[1:] == part[1:].lower() for part in letters)


def _fix_title_case(mealie: Mealie, slug: str, title: str, state: dict, recipe_id: str, state_file: Path) -> str:
    """Weicht der Name nur in der Groß-/Kleinschreibung ab, gilt unsere Schreibweise: Abkürzungen
    ("Blt" statt "BLT") und Teile nach Bindestrich, „ oder ( ("Miso-ramen" statt "Miso-Ramen").

    Nicht bei Großbuchstaben mitten im Wort - das ist ein Lesefehler, die KI ist genauer
    ("Zopfbrotstulle" statt gelesenem "ZopfbrotsTULLE")."""
    wanted = normal_case(title)
    name = mealie.recipe(slug).get("name") or ""
    ours, theirs = wanted.split(), name.split()
    if name == wanted or len(ours) != len(theirs):
        return slug
    for mine, other in zip(ours, theirs):
        if mine != other and not (mine.casefold() == other.casefold() and _plausible_case(mine)):
            return slug
    new_slug = mealie.set_name(slug, wanted)
    if new_slug != slug:
        state["recipes"][recipe_id] = new_slug
        save_state(state_file, state)
    return new_slug


def fingerprint(recipe: dict) -> str:
    """Tags und Notizen eines Rezepts - nur diese Felder ändert der Import an vorhandenen Rezepten."""
    tags = sorted(t["id"] for t in recipe.get("tags") or [])
    notes = [[n.get("title"), n.get("text")] for n in recipe.get("notes") or []]
    return json.dumps({"tags": tags, "notes": notes}, ensure_ascii=False, sort_keys=True)


VOLATILE = ("dateUpdated", "updatedAt", "update_at")  # ändert Mealie bei jedem Speichern


def comparable(recipe: dict) -> dict:
    """Rezept ohne das, was Mealie bei jedem Speichern neu setzt: Änderungszeitpunkt und die
    internen IDs der Zubereitungsschritte (Text und Reihenfolge der Schritte bleiben im Vergleich).
    Display-Texte, die Mealie aus Lebensmittel-/Einheitsnamen ableitet, fallen ebenfalls weg."""
    result = {k: v for k, v in copy.deepcopy(recipe).items() if k not in VOLATILE}
    for step in result.get("recipeInstructions") or []:
        step.pop("id", None)
    # Lebensmittel/Einheit nur per ID: ihre Namen sind Stammdaten (fix-names), keine Rezeptänderung
    for ingredient in result.get("recipeIngredient") or []:
        ingredient.pop("display", None)
        for key in ("food", "unit"):
            if ingredient.get(key):
                ingredient[key] = {"id": ingredient[key].get("id")}
    return result


def baseline_file(state_file: Path) -> Path:
    return state_file.with_name("baseline.json")


def _is_empty(state: dict) -> bool:
    return not state["recipes"] and not state["merged"]


def batches(plans: list[Plan], state: dict, size: int) -> list[list[Plan]]:
    """Noch nicht importierte Rezepte in Batches zu höchstens size Rezepten."""
    done = set(state["recipes"]) | set(state["merged"])
    pending = [p for p in plans if p.recipe_id not in done]
    return [pending[i : i + size] for i in range(0, len(pending), size)]


def run(
    mealie: Mealie,
    plans: list[Plan],
    state_file: Path,
    line_fixes: dict | None = None,
    merge_existing: bool = False,
) -> list[str]:
    """Importiert, was noch fehlt; gibt die Slugs der neu angelegten Rezepte zurück. Legt immer
    die Buchfassung an (Nutzer, 02.12.2026); Dubletten findet danach duplicates.find, `dublette`
    stellt sie um. merge_existing: alte Voreinstellung - ein Rezept mit gleichem Namen nur
    ergänzen (Tags, Notizen); so entstandene Einträge in merged kann der Rollback weiter exakt
    zurücksetzen."""
    state = load_state(state_file)
    created = []
    if _is_empty(state):  # erster Import (oder alles zurückgerollt): Ausgangszustand festhalten
        write_json(baseline_file(state_file), mealie.inventory())
    for plan in plans:
        slug = state["recipes"].get(plan.recipe_id) or state["merged"].get(plan.recipe_id, {}).get("slug")
        if slug and mealie.exists(slug):
            continue
        ours = set(state["recipes"].values())
        existing = mealie.find_existing(normal_case(plan.title), exclude=ours) if merge_existing else None
        if existing:
            print(
                f"  {plan.recipe_id} {plan.title}: schon vorhanden als '{existing['name']}' - wird ergänzt", flush=True
            )
            # Bild, Zutaten und Text des vorhandenen Rezepts bleiben; kein "ungeprüft", der Inhalt ist nicht von uns
            tags = [t for t in plan.tags if t != UNCHECKED_TAG]
            before = mealie.recipe(existing["slug"])
            entry = {
                "slug": existing["slug"],
                "before": {"tags": before.get("tags") or [], "notes": before.get("notes") or []},
                "before_full": comparable(before),  # zum Prüfen nach dem Rollback, Feld für Feld
                "after": None,
            }
            state["merged"][plan.recipe_id] = entry  # Schnappschuss sichern, bevor etwas geändert wird
            save_state(state_file, state)
            try:
                mealie.add_tags_and_notes(existing["slug"], tags, plan.notes)
                entry["after"] = fingerprint(mealie.recipe(existing["slug"]))
            finally:
                remember_created(mealie, state)
                save_state(state_file, state)
            continue
        print(f"  {plan.recipe_id} {plan.title} ...", flush=True)
        slug = mealie.create_from_images(plan.text_images, plan.hint)
        state["recipes"][plan.recipe_id] = slug  # sofort merken, damit ein Abbruch nichts doppelt anlegt
        save_state(state_file, state)
        try:
            slug = _fix_title_case(mealie, slug, plan.title, state, plan.recipe_id, state_file)
            fixes = (line_fixes or {}).get(plan.recipe_id)
            rows = structured_ingredients(mealie, with_line_fixes(mealie.ingredient_lines(slug), fixes))
            mealie.set_ingredients(slug, with_book_text(rows, fixes))
            steps = without_generic_titles(mealie.instructions(slug))
            if steps is not None:
                mealie.set_instructions(slug, steps)
            # ohne Wert bleibt, was Mealies KI gelesen hat
            mealie.set_details(slug, plan.servings, plan.yield_quantity, plan.yield_text)
            if plan.description is not None:
                mealie.set_description(slug, plan.description)  # gelesener Einleitungstext statt KI-Text
            if plan.photo:
                mealie.set_image(slug, plan.photo)
            stray = [  # Mealies KI wählt auch aus vorhandenen Kapitel-/Autor-Tags ("Kapitel: 30 Minuten")
                t
                for t in mealie.tag_names(slug)
                if t.startswith((CHAPTER_PREFIX, AUTHOR_PREFIX)) and t not in plan.tags
            ]
            if stray:
                mealie.remove_tags_and_notes(slug, stray, [])
            mealie.add_tags_and_notes(slug, plan.tags, plan.notes)
        finally:
            remember_created(mealie, state)  # auch bei Abbruch: Angelegtes bleibt rückrollbar
            save_state(state_file, state)
        created.append(slug)
    return created


BATCH_TAG = re.compile(r"^Batch \d+$")  # Teilmenge eines Importlaufs, nach der Freigabe überflüssig


def mark_checked(mealie: Mealie, state_file: Path, dry_run: bool = False) -> list[str]:
    """Buch nach der Stichprobe des Nutzers freigeben: Tag 'ungeprüft' und die Tags 'Batch N' von
    allen Rezepten nehmen (Batch auch bei ergänzten Dubletten, deren Rollback-Fingerabdruck wird
    nachgeführt), danach leere 'Batch N'-Tags löschen. Die Tags vorher in ungeprueft-backup.json
    (Slug -> Tags; ein älterer Eintrag bleibt). Danach lassen refresh, sync und rollback die
    Rezepte ohne --force in Ruhe."""
    state, log = load_state(state_file), []
    backup_file = state_file.with_name("ungeprueft-backup.json")
    backup = read_json(backup_file, {})
    entries = [(rid, slug, None) for rid, slug in state["recipes"].items()]
    entries += [(rid, m["slug"], m) for rid, m in state["merged"].items()]
    for recipe_id, slug, merged in entries:
        if not mealie.exists(slug):
            log.append(f"{recipe_id} {slug}: nicht mehr in Mealie")
            continue
        tags = mealie.recipe(slug).get("tags") or []
        names = [t["name"] for t in tags]
        drop = [n for n in names if BATCH_TAG.match(n) or (merged is None and n.casefold() == UNCHECKED_TAG.casefold())]
        if not drop:
            continue
        log.append(f"{recipe_id} {slug}: {'würde entfernt' if dry_run else 'entfernt'}: {', '.join(drop)}")
        if dry_run:
            continue
        backup.setdefault(slug, tags)
        write_json(backup_file, backup)  # erst sichern, dann ändern
        mealie.remove_tags_and_notes(slug, drop, [])
        if merged is not None and merged.get("after"):
            merged["after"] = fingerprint(mealie.recipe(slug))  # Rollback erkennt die Ergänzung weiter als unsere
            save_state(state_file, state)
    if not dry_run:
        for tag in mealie.empty_tags():
            if BATCH_TAG.match(tag["name"]):
                mealie.delete_tag(tag["id"])
                log.append(f"Tag '{tag['name']}' gelöscht (hängt an keinem Rezept mehr)")
        log += _refresh_stale_fingerprints(mealie, state, state_file)
    return log


def shorten(text: str, width: int = 160) -> str:
    """Einzeilig und höchstens width Zeichen, für Protokollzeilen ("…" am Ende, wenn gekürzt)."""
    text = " ".join(text.split())
    return text if len(text) <= width else text[: width - 1] + "…"


def _refresh_stale_fingerprints(mealie: Mealie, state: dict, state_file: Path) -> list[str]:
    """Ergänzte Dublette, deren Batch-Tag schon die Freigabe eines anderen Buchs gelöscht hat:
    Fingerabdruck nachführen, wenn der einzige Unterschied Tags sind, die es nicht mehr gibt.
    Andere Abweichungen (Handänderung) bleiben sichtbar, rollback meldet sie weiter."""
    log, existing = [], None
    for recipe_id, merged in state["merged"].items():
        if not merged.get("after") or not mealie.exists(merged["slug"]):
            continue
        current = fingerprint(mealie.recipe(merged["slug"]))
        if current == merged["after"]:
            continue
        old, new = json.loads(merged["after"]), json.loads(current)
        existing = existing if existing is not None else mealie.tag_ids()
        missing = set(old["tags"]) - set(new["tags"])
        if old["notes"] == new["notes"] and set(new["tags"]) <= set(old["tags"]) and not missing & existing:
            merged["after"] = current
            save_state(state_file, state)
            log.append(f"{recipe_id} {merged['slug']}: Rollback-Fingerabdruck nachgeführt (gelöschte Tags)")
    return log


def is_checked(mealie: Mealie, slug: str) -> bool:
    """Geprüft heißt: der Nutzer hat den Tag 'ungeprüft' entfernt."""
    return UNCHECKED_TAG.casefold() not in {t.casefold() for t in mealie.tag_names(slug)}


def _replaced_warning(state: dict, recipe_id: str, slug: str) -> list[str]:
    """Die von dublette gelöschte Web-Fassung kommt beim Rückbau nicht von selbst zurück."""
    web = state["replaced"].get(recipe_id)
    if web is None:
        return []
    return [
        (
            f"{recipe_id} {slug}: ACHTUNG ersetzt die gelöschte Web-Fassung '{web['name']}' ({web['slug']}) - "
            "Inhalt in dubletten-backup.json, ganz zurück nur über das Mealie-Backup"
        )
    ]


def _rollback_recipes(mealie: Mealie, state: dict, state_file: Path, only, force: bool, dry_run: bool) -> list[str]:
    """Eigene Rezepte löschen; geprüfte nur mit force."""
    log = []
    for recipe_id, slug in list(state["recipes"].items()):
        if only and recipe_id not in only:
            continue
        log += _replaced_warning(state, recipe_id, slug)
        exists = mealie.exists(slug)
        if exists and is_checked(mealie, slug) and not force:
            log.append(f"{recipe_id} {slug}: bleibt (geprüft - Tag '{UNCHECKED_TAG}' entfernt; --force löscht)")
            continue
        status = ("würde gelöscht" if dry_run else "gelöscht") if exists else "schon gelöscht"
        log.append(f"{recipe_id} {slug}: {status}")
        if dry_run:
            continue
        if exists:
            mealie.delete_recipe(slug)
        del state["recipes"][recipe_id]
        save_state(state_file, state)
    return log


def _rollback_merged(mealie: Mealie, state: dict, state_file: Path, only, force: bool, dry_run: bool) -> list[str]:
    """Ergänzte Dubletten auf den Stand vor dem Import zurücksetzen. Umgekehrte Reihenfolge: wurde
    dasselbe Rezept zweimal ergänzt, gilt am Ende der erste Schnappschuss."""
    log = []
    for recipe_id, merged in reversed(list(state["merged"].items())):
        if only and recipe_id not in only:
            continue
        restored, lines = restore_merged(mealie, recipe_id, merged, force, dry_run)
        log += lines
        if restored and not dry_run:
            del state["merged"][recipe_id]
            save_state(state_file, state)
    return log


def _cleanup_preview(state: dict) -> list[str]:
    log = []
    for key, label in (("created_tags", "Tags"), ("created_foods", "Lebensmittel"), ("created_units", "Einheiten")):
        names = [x if isinstance(x, str) else x["name"] for x in state[key]]
        if names:
            log.append(f"danach, falls unbenutzt: {label} aus diesem Import entfernen ({', '.join(names)})")
    return log


def _cleanup(mealie: Mealie, state: dict, state_file: Path) -> list[str]:
    """Vom Import angelegte Tags, Lebensmittel und Einheiten entfernen, die niemand mehr nutzt."""
    log = []
    ours = {name.casefold() for name in state["created_tags"]}
    for tag in mealie.empty_tags():
        if tag["name"].casefold() in ours:
            mealie.delete_tag(tag["id"])
            state["created_tags"] = [n for n in state["created_tags"] if n.casefold() != tag["name"].casefold()]
            log.append(f"Tag '{tag['name']}' entfernt (hängt an keinem Rezept mehr)")
    log += _remove_unused_organizers(mealie, state)
    save_state(state_file, state)
    if _is_empty(state):
        log += verify_baseline(mealie, state_file)
    return log


def rollback(mealie: Mealie, state_file: Path, only: set[str] | None, force: bool, dry_run: bool) -> list[str]:
    """Löscht importierte Rezepte wieder; geprüfte (ohne Tag "ungeprüft") nur mit force.

    Danach werden vom Import angelegte Tags, Lebensmittel und Einheiten entfernt, die kein
    Rezept mehr verwendet. Gibt Protokollzeilen zurück.
    """
    state = load_state(state_file)
    log = _rollback_recipes(mealie, state, state_file, only, force, dry_run)
    log += _rollback_merged(mealie, state, state_file, only, force, dry_run)
    return log + (_cleanup_preview(state) if dry_run else _cleanup(mealie, state, state_file))


def _remove_unused_organizers(mealie: Mealie, state: dict) -> list[str]:
    """Vom Import angelegte Lebensmittel/Einheiten entfernen, die kein Rezept mehr verwendet."""
    log = []
    for kind, label in (("foods", "Lebensmittel"), ("units", "Einheit")):
        kept = []
        for item in state[f"created_{kind}"]:
            if mealie.usage(kind, item["id"]):
                kept.append(item)
            else:
                gone = "entfernt (von keinem Rezept mehr verwendet)"
                if not mealie.delete_organizer(kind, item["id"]):
                    gone = "war schon entfernt"
                log.append(f"{label} '{item['name']}' {gone}")
        state[f"created_{kind}"] = kept
    return log


LINE_FIXES_FILE = "line_fixes.csv"  # im Album-Ordner: recipe,line,replacement (z. B. Druckfehler im Buch)


def load_line_fixes(folder: Path) -> dict[str, dict[str, str]]:
    """{Rezept-ID: {Originalzeile: Ersatz}} - wird bei jedem Import und refresh angewendet."""
    path = folder / LINE_FIXES_FILE
    if not path.exists():
        return {}
    fixes: dict[str, dict[str, str]] = {}
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            fixes.setdefault(row["recipe"].strip().upper(), {})[row["line"].strip()] = row["replacement"].strip()
    return fixes


def _line_text(row: dict) -> str:
    return (row.get("note") or row.get("display") or row.get("originalText") or "").strip()


def with_line_fixes(current: list[dict], fixes: dict[str, str] | None) -> list[dict]:
    """Zeilen vor dem Zerlegen ersetzen ("150 Kohlrabi" -> "150 g Kohlrabi")."""
    if not fixes:
        return current
    return [{**row, "note": fixes.get(_line_text(row), _line_text(row))} for row in current]


def with_book_text(rows: list[dict], fixes: dict[str, str] | None) -> list[dict]:
    """Nach dem Zerlegen: originalText wieder wie im Buch, damit ein späteres refresh die
    Korrektur erneut anwendet und die Prüfung den Buchtext zeigt."""
    original = {replacement: line for line, replacement in (fixes or {}).items()}
    return [
        {**row, "originalText": original.get(row.get("originalText") or "", row.get("originalText"))} for row in rows
    ]


def source_lines(rows: list[dict]) -> list[dict]:
    """Schon zerlegte Zutaten zurück in Textzeilen (originalText), wie sie der KI-Import lieferte.
    Aus einer Zeile entstandene Teile ("Salz, Pfeffer") stehen hintereinander mit derselben
    Originalzeile und werden wieder eine Zeile."""
    result, previous = [], None
    for row in rows:
        text = (row.get("originalText") or row.get("display") or "").strip()
        if text and text == previous and not row.get("title"):
            continue
        result.append({"title": row.get("title"), "note": text, "referenceId": row.get("referenceId")})
        previous = text
    return result


class PreviewMealie:
    """Mealie nur lesend: Lebensmittel/Einheiten werden nachgeschlagen, aber nicht angelegt."""

    def __init__(self, mealie: Mealie):
        self._mealie = mealie
        self.created_foods, self.created_units, self.created_tags = [], [], []

    def __getattr__(self, name):
        return getattr(self._mealie, name)

    def organizer(self, kind: str, item: dict | None, line: str = "") -> dict | None:
        if not item or not (item.get("name") or "").strip() or item.get("id"):
            return item if item and (item.get("name") or "").strip() else None
        name = item["name"].strip()
        found = self._mealie.find_organizer(kind, name)
        if not found:
            (self.created_foods if kind == "foods" else self.created_units).append({"id": None, "name": name})
        return found or {"id": None, "name": name}


def _render(row: dict) -> str:
    quantity = f"{row['quantity']:g}" if row.get("quantity") else ""
    unit = (row.get("unit") or {}).get("name") or ""
    food = (row.get("food") or {}).get("name") or ""
    note = f"– {row['note']}" if row.get("note") else ""
    return " ".join(x for x in (quantity, unit, food, note) if x)


def _changes(before: list[dict], after: list[dict]) -> list[str]:
    def by_line(rows):
        grouped: dict[str, list[str]] = {}
        for row in rows:
            grouped.setdefault((row.get("originalText") or "").strip(), []).append(_render(row))
        return grouped

    old, new = by_line(before), by_line(after)
    return [
        f"  {line}: {' + '.join(old.get(line, [])) or '-'} -> {' + '.join(rows)}"
        for line, rows in new.items()
        if line and old.get(line) != rows
    ]


def refresh(
    mealie: Mealie,
    state_file: Path,
    only: set[str] | None,
    line_fixes: dict | None = None,
    dry_run: bool = False,
    force: bool = False,
    book_lines: dict[str, list[dict]] | None = None,
) -> list[str]:
    """Zutaten importierter Rezepte an Ort und Stelle neu zerlegen (nach einer Freigabe), statt
    sie zurückzubauen und neu anzulegen: Rezepttext, Bild und Handkorrekturen bleiben, das Foto
    wird nicht neu gelesen. Nur Rezepte mit Tag 'ungeprüft' (force: auch geprüfte - nur mit
    only, ein ganzes geprüftes Buch neu zu zerlegen brächte auch Verschlechterungen). Die alten Zutaten werden vorher in
    refresh-backup.json gesichert; danach unbenutzte, vom Import angelegte Lebensmittel entfernen.
    book_lines: je Rezept neu gelesene Buchzeilen ({"title", "note"}), die statt der Zeilen in
    Mealie zerlegt werden (`zutaten-lesen`: Mealies KI hatte die gedruckte Liste nicht gelesen)."""
    state, log = load_state(state_file), []
    target = PreviewMealie(mealie) if dry_run else mealie  # Probelauf: neue Lebensmittel nur vormerken
    backup_file = state_file.with_name("refresh-backup.json")
    backup = read_json(backup_file, [])
    for recipe_id, slug in state["recipes"].items():
        if only and recipe_id not in only:
            continue
        if not mealie.exists(slug):
            log.append(f"{recipe_id} {slug}: nicht mehr in Mealie")
            continue
        if not force and is_checked(mealie, slug):
            log.append(f"{recipe_id} {slug}: bleibt (geprüft - Tag '{UNCHECKED_TAG}' entfernt; --force mit --only)")
            continue
        before = mealie.ingredient_lines(slug)
        source = (book_lines or {}).get(recipe_id)
        after = _reparsed(target, before, (line_fixes or {}).get(recipe_id), source)
        changes = _changes(before, after)
        if source is not None:  # ganze Liste ersetzt: alte Zeilen, die wegfallen, auch zeigen
            gone = {(r.get("originalText") or "").strip() for r in before} - {
                (r.get("originalText") or "").strip() for r in after
            }
            changes += [f"  entfällt: {line}" for line in sorted(gone) if line]
        log.append(f"{recipe_id} {slug}: {len(changes)} Zeilen {'würden ' if dry_run else ''}geändert")
        log += changes
        if changes and not dry_run:
            backup.append({"recipe": recipe_id, "slug": slug, "ingredients": before})
            write_json(backup_file, backup)  # erst sichern, dann ändern
            _set_ingredients(mealie, state, state_file, slug, after)
    if dry_run:
        new = sorted({x["name"] for x in target.created_foods})
        return log + ([f"würde neue Lebensmittel anlegen: {', '.join(new)}"] if new else [])
    log += _remove_unused_organizers(mealie, state)
    save_state(state_file, state)
    return log


def _reparsed(mealie, before: list[dict], fixes: dict[str, str] | None, source: list[dict] | None = None) -> list[dict]:
    """Zutaten neu zerlegt aus dem Buchtext der Zeilen (oder aus neu gelesenen Buchzeilen), mit
    den Korrekturen aus line_fixes.csv."""
    lines = source if source is not None else source_lines(before)
    return with_book_text(structured_ingredients(mealie, with_line_fixes(lines, fixes)), fixes)


def _set_ingredients(mealie: Mealie, state: dict, state_file: Path, slug: str, rows: list[dict]) -> None:
    try:
        mealie.set_ingredients(slug, rows)
    finally:
        remember_created(mealie, state)
        save_state(state_file, state)


def restore_merged(
    mealie: Mealie, recipe_id: str, merged: dict, force: bool = False, dry_run: bool = False
) -> tuple[bool, list[str]]:
    """Setzt Tags und Notizen eines ergänzten Rezepts exakt auf den Schnappschuss zurück.

    Gibt (erledigt, Protokollzeilen) zurück; erledigt=False, wenn es seit dem Import von Hand
    geändert wurde (ohne force) oder danach nicht dem Schnappschuss entspricht."""
    slug = merged["slug"]
    if not mealie.exists(slug):
        return True, [f"{recipe_id} {slug}: vorhandenes Rezept inzwischen gelöscht - nichts wiederherzustellen"]
    if "before" not in merged:  # Zustand aus einer älteren Version ohne Schnappschuss
        if not dry_run:
            mealie.remove_tags_and_notes(slug, merged["tags"], merged["notes"])
        verb = "würden entfernt" if dry_run else "entfernt"
        return True, [f"{recipe_id} {slug}: Ergänzungen {verb} (ohne Schnappschuss)"]
    if merged.get("after") and fingerprint(mealie.recipe(slug)) != merged["after"] and not force:
        return False, [
            (
                f"{recipe_id} {slug}: NICHT zurückgesetzt - Tags/Notizen wurden seit dem Import geändert "
                "(--force setzt sie trotzdem auf den Stand vor dem Import)"
            )
        ]
    if dry_run:
        return True, [f"{recipe_id} {slug}: Tags/Notizen würden auf den Stand vor dem Import gesetzt (Rezept bleibt)"]
    before = merged["before"]
    mealie.set_tags_and_notes(slug, before["tags"], before["notes"])
    return _compare_restored(recipe_id, slug, merged, comparable(mealie.recipe(slug)))


def _compare_restored(recipe_id: str, slug: str, merged: dict, now: dict) -> tuple[bool, list[str]]:
    """Zurückgesetztes Rezept mit dem Schnappschuss vergleichen - möglichst mit allen Feldern."""
    before, full = merged["before"], merged.get("before_full")
    tags_and_notes_back = fingerprint(now) == fingerprint(before)
    if full is None:
        state = "wiederhergestellt" if tags_and_notes_back else "WEICHEN AB"
        return tags_and_notes_back, [f"{recipe_id} {slug}: Tags/Notizen {state} (ohne Vollvergleich)"]
    differing = sorted(k for k in full.keys() | now.keys() if full.get(k) != now.get(k))
    if differing:  # Tags/Notizen zurück zählt als erledigt; der Rest ist eine fremde Änderung
        return tags_and_notes_back, [
            f"{recipe_id} {slug}: WEICHT AB vom Stand vor dem Import in: {', '.join(differing)}"
        ]
    return True, [
        (
            f"{recipe_id} {slug}: exakt wiederhergestellt (alle Felder; neu sind nur Änderungszeitpunkt "
            "und interne Schritt-IDs)"
        )
    ]


def verify_baseline(mealie: Mealie, state_file: Path) -> list[str]:
    """Vergleicht Rezepte, Tags, Lebensmittel und Einheiten mit dem Stand vor dem ersten Import."""
    path = baseline_file(state_file)
    if not path.exists():
        return ["Kein Ausgangszustand gespeichert - Vergleich nicht möglich"]
    baseline, now = json.loads(path.read_text()), mealie.inventory()
    labels = {"recipes": "Rezepte", "tags": "Tags", "foods": "Lebensmittel", "units": "Einheiten"}
    diffs = []
    for key, label in labels.items():
        missing = [baseline[key][k] for k in baseline[key].keys() - now[key].keys()]
        extra = [now[key][k] for k in now[key].keys() - baseline[key].keys()]
        if missing:
            diffs.append(f"  {label} fehlen gegenüber vorher: {', '.join(sorted(missing))}")
        if extra:
            diffs.append(f"  {label} zusätzlich gegenüber vorher: {', '.join(sorted(extra))}")
    if not diffs:
        counts = ", ".join(f"{len(now[k])} {labels[k]}" for k in labels)
        return [f"Ausgangszustand vollständig wiederhergestellt ({counts})"]
    return ["ABWEICHUNG vom Stand vor dem ersten Import (evtl. auch Änderungen anderer Nutzer):"] + diffs
