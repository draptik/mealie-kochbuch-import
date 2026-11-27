"""Import nach Mealie: recipes.csv (mit den Korrekturen des Nutzers) -> ein Mealie-Rezept pro Zeile.

Pro Rezept: KI-Import aus den Textseiten, zugeschnittenes Foto als Rezeptbild, Tags
`Buch: <album>`, `ungeprüft` und ggf. die Bewertung, Notizen mit Quelle und Post-its.
Bereits importierte Rezepte stehen in imported.json und werden übersprungen; dort stehen auch
die vom Import angelegten Tags, damit rollback() genau das wieder entfernen kann.
"""

import csv
import json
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


def parse_notes(value: str) -> list[dict]:
    """ "Bewertung (K): lecker | Zutaten: weniger Zucker" -> Mealie-Notizen {title, text}."""
    notes = []
    for part in filter(None, (p.strip() for p in value.split(" | "))):
        title, sep, text = part.partition(": ")
        notes.append({"title": title, "text": text} if sep else {"title": "Notiz", "text": part})
    return notes


def build_plan(row: dict, album: str, folder: Path, pages: dict[str, dict], photo_numbers: dict) -> Plan:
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
        f"Rezept „{row['title']}“ von Seite {page} aus dem Kochbuch „{album}“. Übernimm nur dieses "
        "Rezept, in der Sprache des Buchs und so wie gedruckt. Handschriftliche Notizen und Post-its "
        "nicht übernehmen."
    )
    tags = [f"Buch: {album}", UNCHECKED_TAG] + ([row["verdict"]] if row.get("verdict") else [])
    return Plan(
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


def load_plans(album: str, folder: Path) -> list[Plan]:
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
    return [build_plan(r, album, folder, pages, photo_numbers) for r in rows]


def load_state(state_file: Path) -> dict:
    """{"recipes": {Rezept-ID: Slug}, "created_tags": [...]}."""
    state = json.loads(state_file.read_text()) if state_file.exists() else {}
    return {"recipes": state.get("recipes", {}), "created_tags": state.get("created_tags", [])}


def save_state(state_file: Path, state: dict) -> None:
    state_file.write_text(json.dumps(state, indent=1, ensure_ascii=False))


def run(mealie: Mealie, plans: list[Plan], state_file: Path) -> list[str]:
    """Importiert, was noch fehlt; gibt die Slugs der neu angelegten Rezepte zurück."""
    state = load_state(state_file)
    created = []
    for plan in plans:
        slug = state["recipes"].get(plan.recipe_id)
        if slug and mealie.exists(slug):
            continue
        print(f"  {plan.recipe_id} {plan.title} ...", flush=True)
        slug = mealie.create_from_images(plan.text_images, plan.hint)
        state["recipes"][plan.recipe_id] = slug  # sofort merken, damit ein Abbruch nichts doppelt anlegt
        save_state(state_file, state)
        if plan.photo:
            mealie.set_image(slug, plan.photo)
        mealie.add_tags_and_notes(slug, plan.tags, plan.notes)
        for name in mealie.created_tags:
            if name not in state["created_tags"]:
                state["created_tags"].append(name)
        save_state(state_file, state)
        created.append(slug)
    return created


def rollback(mealie: Mealie, state_file: Path, only: set[str] | None, force: bool, dry_run: bool) -> list[str]:
    """Löscht importierte Rezepte wieder; geprüfte (ohne Tag "ungeprüft") nur mit force.

    Danach werden vom Import angelegte Tags entfernt, die an keinem Rezept mehr hängen.
    Gibt Protokollzeilen zurück.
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

    ours = {name.casefold() for name in state["created_tags"]}
    if dry_run:
        if ours:
            log.append(f"danach: leere Tags aus diesem Import entfernen ({', '.join(state['created_tags'])})")
        return log
    for tag in mealie.empty_tags():
        if tag["name"].casefold() in ours:
            mealie.delete_tag(tag["id"])
            state["created_tags"] = [n for n in state["created_tags"] if n.casefold() != tag["name"].casefold()]
            log.append(f"Tag '{tag['name']}' entfernt (hängt an keinem Rezept mehr)")
    save_state(state_file, state)
    return log
