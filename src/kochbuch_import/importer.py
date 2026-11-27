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
from dataclasses import dataclass, field
from pathlib import Path

from . import crop
from .mealie import Mealie

UNCHECKED_TAG = "ungeprüft"
SKIP_STATUS = "skip"  # in recipes.csv als status eintragen, um ein Rezept auszulassen


@dataclass
class Plan:
    recipe_id: str
    title: str
    text_images: list[Path]
    photo: Path | None
    hint: str
    tags: list[str]
    notes: list[dict] = field(default_factory=list)
    servings: float | None = None
    servings_source: str = ""  # recipes.csv | Seite | Buch-Standard | "" (nicht gesetzt)


def normal_case(title: str) -> str:
    """Kapitälchen-Titel aus der Analyse ("HÄHNCHENBRUST UNGARISCH") normal schreiben; Kürzel wie BLT bleiben."""
    if not any(len(word) >= 5 and word.isupper() for word in title.split()):
        return title
    return " ".join(w[:1].upper() + w[1:].lower() if len(w) > 3 else w for w in title.split())


def parse_notes(value: str) -> list[dict]:
    """ "Bewertung (K): lecker | Zutaten: weniger Zucker" -> Mealie-Notizen {title, text}."""
    notes = []
    for part in filter(None, (p.strip() for p in value.split(" | "))):
        title, sep, text = part.partition(": ")
        notes.append({"title": title, "text": text} if sep else {"title": "Notiz", "text": part})
    return notes


def servings_for(row: dict, printed: int | None, default: float | None) -> tuple[float | None, str]:
    """Portionen: recipes.csv (Korrektur) vor Angabe auf der Seite vor Standard des Buchs."""
    value = (row.get("servings") or "").strip().replace(",", ".")
    if value:
        number = float(value)
        return number, "Seite" if printed is not None and number == printed else "recipes.csv"
    if default:
        return default, "Buch-Standard"
    return None, ""


def build_plan(
    row: dict,
    album: str,
    folder: Path,
    pages: dict[str, dict],
    photo_numbers: dict,
    default_servings: float | None = None,
    printed_servings: int | None = None,
) -> Plan:
    """pages: Label -> {"preview", "analysis", "asset_id"}; photo_numbers: Rezept-ID -> erschlossene Fotoseite."""
    text_labels = row["text_pages"].split()
    page = row["page"] or "?"
    source = f"{album}, S. {page}"
    photo = None
    if row["photo_page"]:
        photo = _photo_for(pages[row["photo_page"]], folder)
        if row["photo_page"] not in text_labels and photo_numbers.get(row["recipe_id"]):
            source += f", Foto S. {photo_numbers[row['recipe_id']]}"
    hint = (
        f"Rezept „{normal_case(row['title'])}“ von Seite {page} aus dem Kochbuch „{album}“. Übernimm nur "
        "dieses Rezept, in der Sprache des Buchs und so wie gedruckt. Titel in normaler Groß- und "
        "Kleinschreibung, nicht in Großbuchstaben. Zutaten nur aus der gedruckten Zutatenliste - keine "
        "Zutaten aus dem Zubereitungstext ergänzen. Keine Zeitangaben übernehmen. Handschriftliche "
        "Notizen und Post-its nicht übernehmen."
    )
    tags = [f"Buch: {album}", UNCHECKED_TAG] + ([row["verdict"]] if row.get("verdict") else [])
    servings, servings_source = servings_for(row, printed_servings, default_servings)
    return Plan(
        servings=servings,
        servings_source=servings_source,
        recipe_id=row["recipe_id"],
        title=row["title"],
        text_images=[folder / pages[label]["preview"] for label in text_labels],
        photo=photo,
        hint=hint,
        tags=tags,
        notes=[{"title": "Quelle", "text": source}] + parse_notes(row.get("notes", "")),
    )


def _photo_for(page: dict, folder: Path) -> Path:
    """Zuschnitt des Fotos; fehlt er (z. B. Foto in recipes.csv geändert), wird er jetzt erzeugt."""
    target = folder / "crops" / f"{page['asset_id']}.jpg"
    if target.exists():
        return target
    dish = page["analysis"].get("dish_bbox")
    if not dish:
        return folder / page["preview"]
    return crop.crop_dish(folder / page["preview"], dish, target, page["analysis"].get("photo_bbox"))


def load_plans(album: str, folder: Path, default_servings: float | None = None) -> list[Plan]:
    assets = {e["asset_id"]: e for e in json.loads((folder / "assets.json").read_text())}
    pages = {}
    for label, asset_id in json.loads((folder / "pages.json").read_text()).items():
        analysis = json.loads((folder / "analysis" / f"{asset_id}.json").read_text())
        pages[label] = {"asset_id": asset_id, "preview": assets[asset_id]["preview"], "analysis": analysis}
    groups = json.loads((folder / "groups.json").read_text())
    # erschlossene Fotoseite nur, solange das Foto in recipes.csv nicht geändert wurde
    original_photo = {r["id"]: (r["photo_page"], r["photo_page_number"]) for r in groups["recipes"]}
    with (folder / "recipes.csv").open(newline="") as f:
        rows = [r for r in csv.DictReader(f) if r["status"] != SKIP_STATUS]
    photo_numbers = {
        r["recipe_id"]: original_photo[r["recipe_id"]][1]
        for r in rows
        if r["recipe_id"] in original_photo and original_photo[r["recipe_id"]][0] == r["photo_page"]
    }
    printed = {r["id"]: r.get("servings") for r in groups["recipes"]}
    return [
        build_plan(r, album, folder, pages, photo_numbers, default_servings, printed.get(r["recipe_id"])) for r in rows
    ]


def load_state(state_file: Path) -> dict:
    """{"recipes": {Rezept-ID: Slug}, "created_tags": [...], "created_foods"/"created_units": [{id, name}]}."""
    state = json.loads(state_file.read_text()) if state_file.exists() else {}
    return {
        "recipes": state.get("recipes", {}),
        "created_tags": state.get("created_tags", []),
        "created_foods": state.get("created_foods", []),
        "created_units": state.get("created_units", []),
        # Dubletten: vorhandenes Rezept nur ergänzt - {Rezept-ID: {"slug", "tags", "notes"}}
        "merged": state.get("merged", {}),
    }


def save_state(state_file: Path, state: dict) -> None:
    state_file.write_text(json.dumps(state, indent=1, ensure_ascii=False))


def _remember_created(mealie: Mealie, state: dict) -> None:
    for name in mealie.created_tags:
        if name not in state["created_tags"]:
            state["created_tags"].append(name)
    for kind in ("foods", "units"):
        known = {x["id"] for x in state[f"created_{kind}"]}
        state[f"created_{kind}"] += [x for x in getattr(mealie, f"created_{kind}") if x["id"] not in known]


QUANTITY = re.compile(r"^[\d½¼¾⅓⅔⅛.,/–-]+$")


def _names_food(name: str, line: str) -> bool:
    """Steht der Lebensmittelname als ganzes Wort in der Zeile (Plural erlaubt)? "Spaghetti" in
    "175 g Spaghettini" nicht - dann hat der Parser unscharf mit etwas anderem verknüpft."""
    pattern = r"(?<!\w)" + re.escape(name.strip()) + r"(?:n|en|e|s|es)?(?!\w)"
    return re.search(pattern, line, re.IGNORECASE) is not None


def _food_text(line: str, ingredient: dict) -> str:
    """Lebensmittel aus der Zeile: ohne Menge, Einheit, Hinweis und Klammern."""
    text = re.sub(r"\([^)]*\)", " ", line)
    note = (ingredient.get("note") or "").strip()
    if note:
        text = text.replace(note, " ")
    unit = ingredient.get("unit") or {}
    unit_words = {
        (unit.get(k) or "").casefold() for k in ("name", "pluralName", "abbreviation", "pluralAbbreviation")
    } - {""}
    words = text.split()
    while words and QUANTITY.match(words[0]):
        words.pop(0)
    if words and words[0].casefold().rstrip(".") in unit_words:
        words.pop(0)
    return " ".join(words).strip(" ,;„“\"'")


def _food(ingredient: dict, line: str) -> dict | None:
    food = ingredient.get("food")
    if food and food.get("id") and not _names_food(food["name"], line):
        name = _food_text(line, ingredient)
        return {"id": None, "name": name} if name else None
    return food


def structured_ingredients(mealie: Mealie, current: list[dict]) -> list[dict]:
    """Zerlegt die Zutaten-Textzeilen des KI-Imports in Menge, Einheit, Lebensmittel und Hinweis.

    Zwischenüberschriften (title) bleiben erhalten, die Originalzeile steht in originalText.
    """
    lines = [(i.get("note") or i.get("display") or i.get("originalText") or "").strip() for i in current]
    to_parse = [line for line in lines if line]
    parsed = iter(mealie.parse_ingredients(to_parse)) if to_parse else iter(())
    result = []
    for old, line in zip(current, lines):
        if not line:
            result.append(old)
            continue
        new = next(parsed)["ingredient"]
        result.append(
            {
                "title": old.get("title"),
                "quantity": new.get("quantity") or 0,
                "unit": mealie.organizer("units", new.get("unit")),
                "food": mealie.organizer("foods", _food(new, line)),
                "note": new.get("note") or "",
                "originalText": line,
                "referenceId": old.get("referenceId"),
            }
        )
    return result


def fingerprint(recipe: dict) -> str:
    """Tags und Notizen eines Rezepts - nur diese Felder ändert der Import an vorhandenen Rezepten."""
    tags = sorted(t["id"] for t in recipe.get("tags") or [])
    notes = [[n.get("title"), n.get("text")] for n in recipe.get("notes") or []]
    return json.dumps({"tags": tags, "notes": notes}, ensure_ascii=False, sort_keys=True)


VOLATILE = ("dateUpdated", "updatedAt", "update_at")  # ändert Mealie bei jedem Speichern


def comparable(recipe: dict) -> dict:
    """Rezept ohne das, was Mealie bei jedem Speichern neu setzt: Änderungszeitpunkt und die
    internen IDs der Zubereitungsschritte (Text und Reihenfolge der Schritte bleiben im Vergleich)."""
    result = {k: v for k, v in copy.deepcopy(recipe).items() if k not in VOLATILE}
    for step in result.get("recipeInstructions") or []:
        step.pop("id", None)
    return result


def baseline_file(state_file: Path) -> Path:
    return state_file.with_name("baseline.json")


def _is_empty(state: dict) -> bool:
    return not state["recipes"] and not state["merged"]


def run(mealie: Mealie, plans: list[Plan], state_file: Path) -> list[str]:
    """Importiert, was noch fehlt; gibt die Slugs der neu angelegten Rezepte zurück."""
    state = load_state(state_file)
    created = []
    if _is_empty(state):  # erster Import (oder alles zurückgerollt): Ausgangszustand festhalten
        baseline_file(state_file).write_text(json.dumps(mealie.inventory(), indent=1, ensure_ascii=False))
    for plan in plans:
        slug = state["recipes"].get(plan.recipe_id) or state["merged"].get(plan.recipe_id, {}).get("slug")
        if slug and mealie.exists(slug):
            continue
        ours = set(state["recipes"].values())
        existing = mealie.find_existing(normal_case(plan.title), exclude=ours)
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
                _remember_created(mealie, state)
                save_state(state_file, state)
            continue
        print(f"  {plan.recipe_id} {plan.title} ...", flush=True)
        slug = mealie.create_from_images(plan.text_images, plan.hint)
        state["recipes"][plan.recipe_id] = slug  # sofort merken, damit ein Abbruch nichts doppelt anlegt
        save_state(state_file, state)
        try:
            mealie.set_ingredients(slug, structured_ingredients(mealie, mealie.ingredient_lines(slug)))
            mealie.set_details(slug, plan.servings)  # ohne Wert bleibt, was Mealies KI gelesen hat
            if plan.photo:
                mealie.set_image(slug, plan.photo)
            mealie.add_tags_and_notes(slug, plan.tags, plan.notes)
        finally:
            _remember_created(mealie, state)  # auch bei Abbruch: Angelegtes bleibt rückrollbar
            save_state(state_file, state)
        created.append(slug)
    return created


def rollback(mealie: Mealie, state_file: Path, only: set[str] | None, force: bool, dry_run: bool) -> list[str]:
    """Löscht importierte Rezepte wieder; geprüfte (ohne Tag "ungeprüft") nur mit force.

    Danach werden vom Import angelegte Tags, Lebensmittel und Einheiten entfernt, die kein
    Rezept mehr verwendet. Gibt Protokollzeilen zurück.
    """
    state = load_state(state_file)
    log = []
    for recipe_id, slug in list(state["recipes"].items()):
        if only and recipe_id not in only:
            continue
        if not mealie.exists(slug):
            log.append(f"{recipe_id} {slug}: schon gelöscht")
            if not dry_run:
                del state["recipes"][recipe_id]
            continue
        unchecked = UNCHECKED_TAG.casefold() in {t.casefold() for t in mealie.tag_names(slug)}
        if not unchecked and not force:
            log.append(f"{recipe_id} {slug}: bleibt (geprüft - Tag '{UNCHECKED_TAG}' entfernt; --force löscht)")
            continue
        log.append(f"{recipe_id} {slug}: {'würde gelöscht' if dry_run else 'gelöscht'}")
        if not dry_run:
            mealie.delete_recipe(slug)
            del state["recipes"][recipe_id]
            save_state(state_file, state)

    # umgekehrte Reihenfolge: wurde dasselbe Rezept zweimal ergänzt, gilt am Ende der erste Schnappschuss
    for recipe_id, merged in reversed(list(state["merged"].items())):
        if only and recipe_id not in only:
            continue
        restored = _restore_merged(mealie, recipe_id, merged, force, dry_run, log)
        if restored and not dry_run:
            del state["merged"][recipe_id]
            save_state(state_file, state)

    if dry_run:
        for key, label in (("created_tags", "Tags"), ("created_foods", "Lebensmittel"), ("created_units", "Einheiten")):
            names = [x if isinstance(x, str) else x["name"] for x in state[key]]
            if names:
                log.append(f"danach, falls unbenutzt: {label} aus diesem Import entfernen ({', '.join(names)})")
        return log

    ours = {name.casefold() for name in state["created_tags"]}
    for tag in mealie.empty_tags():
        if tag["name"].casefold() in ours:
            mealie.delete_tag(tag["id"])
            state["created_tags"] = [n for n in state["created_tags"] if n.casefold() != tag["name"].casefold()]
            log.append(f"Tag '{tag['name']}' entfernt (hängt an keinem Rezept mehr)")
    for kind, label in (("foods", "Lebensmittel"), ("units", "Einheit")):
        kept = []
        for item in state[f"created_{kind}"]:
            if mealie.usage(kind, item["id"]):
                kept.append(item)
            else:
                mealie.delete_organizer(kind, item["id"])
                log.append(f"{label} '{item['name']}' entfernt (von keinem Rezept mehr verwendet)")
        state[f"created_{kind}"] = kept
    save_state(state_file, state)
    if _is_empty(state):
        log += verify_baseline(mealie, state_file)
    return log


def _restore_merged(mealie: Mealie, recipe_id: str, merged: dict, force: bool, dry_run: bool, log: list) -> bool:
    """Setzt Tags und Notizen eines ergänzten Rezepts exakt auf den Schnappschuss zurück."""
    slug = merged["slug"]
    if not mealie.exists(slug):
        log.append(f"{recipe_id} {slug}: vorhandenes Rezept inzwischen gelöscht - nichts wiederherzustellen")
        return True
    if "before" not in merged:  # Zustand aus einer älteren Version ohne Schnappschuss
        log.append(
            f"{recipe_id} {slug}: Ergänzungen {'würden entfernt' if dry_run else 'entfernt'} (ohne Schnappschuss)"
        )
        if not dry_run:
            mealie.remove_tags_and_notes(slug, merged["tags"], merged["notes"])
        return True
    current = mealie.recipe(slug)
    if merged.get("after") and fingerprint(current) != merged["after"] and not force:
        log.append(
            f"{recipe_id} {slug}: NICHT zurückgesetzt - Tags/Notizen wurden seit dem Import geändert "
            "(--force setzt sie trotzdem auf den Stand vor dem Import)"
        )
        return False
    if dry_run:
        log.append(f"{recipe_id} {slug}: Tags/Notizen würden auf den Stand vor dem Import gesetzt (Rezept bleibt)")
        return True
    before = merged["before"]
    mealie.set_tags_and_notes(slug, before["tags"], before["notes"])
    now = comparable(mealie.recipe(slug))
    full = merged.get("before_full")
    if full is None:
        ok = fingerprint(now) == fingerprint(before)
        log.append(
            f"{recipe_id} {slug}: Tags/Notizen {'wiederhergestellt' if ok else 'WEICHEN AB'} (ohne Vollvergleich)"
        )
        return ok
    differing = sorted(k for k in full.keys() | now.keys() if full.get(k) != now.get(k))
    if differing:
        log.append(f"{recipe_id} {slug}: WEICHT AB vom Stand vor dem Import in: {', '.join(differing)}")
        return fingerprint(now) == fingerprint(before)  # Tags/Notizen zurück; der Rest ist eine fremde Änderung
    log.append(
        f"{recipe_id} {slug}: exakt wiederhergestellt (alle Felder; neu sind nur Änderungszeitpunkt "
        "und interne Schritt-IDs)"
    )
    return True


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
