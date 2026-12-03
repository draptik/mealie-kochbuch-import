"""Dublette Buch/Webseite: Buchfassung behalten und mit Tags, Bewertung, Essensplan und Bild der
Web-Fassung ergänzen, dann die Web-Fassung sichern und löschen (Befehl dublette)."""

import re
from dataclasses import dataclass
from pathlib import Path

from .importer import load_state, restore_merged, save_state, shorten
from .jsonfile import read_json, write_json
from .mealie import Mealie


def _ingredient_texts(recipe: dict) -> list[str]:
    return [
        (i.get("originalText") or i.get("display") or i.get("note") or "").strip()
        for i in recipe.get("recipeIngredient") or []
    ]


def _has_values(nutrition: dict | None) -> bool:
    return any(v not in (None, "", 0) for v in (nutrition or {}).values())


def _differences(book: dict, web: dict, log: list[str]) -> None:
    """Was die Web-Fassung anders hat - geht mit ihr verloren (Inhalt), steht im Backup."""
    lost = [x for x in _ingredient_texts(web) if x not in _ingredient_texts(book)]
    log.append(f"  Zutaten nur online, entfallen ({len(lost)}): {' | '.join(lost) or '-'}")
    log.append(f"  Portionen Buch/online: {book.get('recipeServings') or '-'}/{web.get('recipeServings') or '-'}")
    if " ".join((book.get("description") or "").split()) != " ".join((web.get("description") or "").split()):
        log.append(f"  Beschreibung online, entfällt: {shorten(web.get('description') or '-')}")


def replace_web_copy(
    mealie: Mealie, state_file: Path, recipe_id: str, web_slug: str, dry_run: bool = False
) -> list[str]:
    """Dublette Buch/Webseite: die Buchfassung bleibt (geprüft, Buchportionen, Buchfoto). Sie
    bekommt von der Web-Fassung Tags, Kategorien, Quell-Link, Nährwerte (falls leer), deren eigene
    Notizen, die Bewertung/den Favoriten des Nutzers und deren Essensplan-Einträge; danach wird die
    Web-Fassung gesichert (dubletten-backup.json, Bild daneben) und gelöscht. Das Web-Bild wird
    Hauptbild (Nutzer: dasselbe Foto in besserer Qualität; das Buchfoto liegt daneben in der
    Sicherung und kommt mit sync --foto zurück). Ist die Web-Fassung schon ersetzt, wird nur das Bild
    aus der Sicherung nachgetragen. Mealies Zähler "(1)"
    im Namen der Buchfassung fällt dann weg. Nur für ein Rezept, das als eigenes Rezept importiert
    ist; ein bloß ergänztes erst mit unmerge() zurücksetzen und neu anlegen."""
    state = load_state(state_file)
    slug = state["recipes"].get(recipe_id)
    if not slug or not mealie.exists(slug):
        return [f"{recipe_id}: keine Buchfassung in Mealie - nichts zu tun"]
    if state["replaced"].get(recipe_id, {}).get("slug") == web_slug:  # Buchfassung trägt evtl. schon den Slug
        return _image_from_backup(mealie, state_file, recipe_id, slug, web_slug, dry_run)
    if not mealie.exists(web_slug):
        return [f"{recipe_id}: {web_slug} gibt es nicht in Mealie"]
    if web_slug in state["recipes"].values() or web_slug == slug:
        return [f"{recipe_id}: {web_slug} ist selbst ein Buchrezept - abgebrochen"]
    takeover = _takeover(mealie, recipe_id, slug, web_slug)
    log = _describe(takeover, "würde" if dry_run else "wird")
    if not dry_run:
        log += _apply_takeover(mealie, state_file, state, takeover)
    return log


@dataclass
class _Takeover:
    """Was die Buchfassung von der Web-Fassung übernimmt (nur, was ihr fehlt)."""

    recipe_id: str
    slug: str  # Buchfassung
    web_slug: str
    book: dict
    web: dict
    tags: list[dict]
    categories: list[dict]
    notes: list[dict]
    org_url: str | None
    nutrition: dict | None
    rating: dict | None
    mealplans: list[dict]
    name: str  # Name der Buchfassung ohne Mealies Zähler "(1)"
    # nur ein echtes Web-Bild: ohne Quell-Link war es ein früherer Foto-Import der Buchseite (Tandoori-Puffer)
    take_image: bool


def _takeover(mealie: Mealie, recipe_id: str, slug: str, web_slug: str) -> _Takeover:
    book, web = mealie.recipe(slug), mealie.recipe(web_slug)
    on_book = {t["name"].casefold() for t in book.get("tags") or []}
    book_cats = {c["id"] for c in book.get("recipeCategory") or []}
    book_notes = [(n.get("title"), n.get("text")) for n in book.get("notes") or []]
    web_nutrition = web.get("nutrition")
    return _Takeover(
        recipe_id=recipe_id,
        slug=slug,
        web_slug=web_slug,
        book=book,
        web=web,
        tags=[t for t in web.get("tags") or [] if t["name"].casefold() not in on_book],
        categories=[c for c in web.get("recipeCategory") or [] if c["id"] not in book_cats],
        notes=[n for n in web.get("notes") or [] if (n.get("title"), n.get("text")) not in book_notes],
        org_url=web.get("orgURL") if not book.get("orgURL") else None,
        nutrition=web_nutrition if _has_values(web_nutrition) and not _has_values(book.get("nutrition")) else None,
        rating=mealie.self_rating(web["id"]),
        mealplans=mealie.mealplan_entries(web["id"]),
        name=re.sub(r"\s*\(\d+\)$", "", book.get("name") or ""),
        take_image=bool(web.get("image") and web.get("orgURL")),
    )


def _describe(t: _Takeover, verb: str) -> list[str]:
    recipe_id, slug, web_slug, book, web = t.recipe_id, t.slug, t.web_slug, t.book, t.web
    renamed = f" - Name ohne Zähler: {t.name}" if t.name != book.get("name") else ""
    notes = "; ".join((n.get("title") or "-") + ": " + shorten(n.get("text") or "", 60) for n in t.notes)
    stars, favorite = (t.rating or {}).get("rating"), (t.rating or {}).get("isFavorite")
    log = [
        f"{recipe_id} {book.get('name')}",
        f"  bleibt: Buchfassung {slug}{renamed}",
        f"  {verb} gelöscht (vorher gesichert): {web.get('name')} ({web_slug})",
        f"  übernimmt Tags: {', '.join(x['name'] for x in t.tags) or '-'}",
        f"  übernimmt Kategorien: {', '.join(c['name'] for c in t.categories) or '-'}",
        f"  übernimmt Quell-Link: {t.org_url or '-'}",
        f"  übernimmt Nährwerte: {'ja' if t.nutrition else '-'}",
        f"  übernimmt Notizen: {notes or '-'}",
        f"  übernimmt deine Bewertung: {f'{stars:g} Sterne' if stars else '-'}{', Favorit' if favorite else ''}",
        f"  Essensplan umhängen: {', '.join(e['date'] + ' ' + e['entryType'] for e in t.mealplans) or '-'}",
        f"  übernimmt Bild: {'ja (Buchfoto wird gesichert)' if t.take_image else '-'}",
    ]
    _differences(book, web, log)
    return log


def _apply_takeover(mealie: Mealie, state_file: Path, state: dict, t: _Takeover) -> list[str]:
    """Erst die Web-Fassung (und ggf. beide Bilder) sichern, dann übernehmen und löschen."""
    recipe_id, slug, web_slug, book, web = t.recipe_id, t.slug, t.web_slug, t.book, t.web
    backup_file = state_file.with_name("dubletten-backup.json")
    backup = read_json(backup_file, {})
    backup[web_slug] = {"recipe": web, "rating": t.rating, "mealplans": t.mealplans, "replaced_by": slug}
    write_json(backup_file, backup)
    image = mealie.image_bytes(web["id"])
    web_image = state_file.with_name(f"dubletten-backup-{web_slug}.webp")
    if image:
        web_image.write_bytes(image)
        own = mealie.image_bytes(book["id"]) if t.take_image else None
        if own:
            state_file.with_name(f"dubletten-backup-{slug}-buchfoto.webp").write_bytes(own)
    fields = {
        "tags": (book.get("tags") or []) + t.tags,
        "recipeCategory": (book.get("recipeCategory") or []) + t.categories,
        "notes": (book.get("notes") or []) + t.notes,
    }
    if t.org_url:
        fields["orgURL"] = t.org_url
    if t.nutrition:
        fields["nutrition"] = t.nutrition
    mealie.patch_recipe(slug, fields)
    if image and t.take_image:
        mealie.set_image(slug, web_image)
    if t.rating and (t.rating.get("rating") or t.rating.get("isFavorite")):
        mealie.set_self_rating(slug, t.rating.get("rating"), bool(t.rating.get("isFavorite")))
    for entry in t.mealplans:
        mealie.set_mealplan_recipe(entry, book["id"])
    mealie.delete_recipe(web_slug)
    state.setdefault("replaced", {})[recipe_id] = {"slug": web_slug, "name": web.get("name")}
    save_state(state_file, state)
    log = []
    if t.name and t.name != book.get("name"):
        new_slug = mealie.set_name(slug, t.name)
        state["recipes"][recipe_id] = new_slug
        save_state(state_file, state)
        log.append(f"  umbenannt: {t.name} ({new_slug})")
    log.append(f"  erledigt (Sicherung in {backup_file.name})")
    return log


def _image_from_backup(
    mealie: Mealie, state_file: Path, recipe_id: str, slug: str, web_slug: str, dry_run: bool
) -> list[str]:
    """Web-Bild einer schon ersetzten Web-Fassung aus der Sicherung als Hauptbild nachtragen."""
    web_image = state_file.with_name(f"dubletten-backup-{web_slug}.webp")
    if not web_image.exists():
        return [f"{recipe_id}: Web-Fassung schon ersetzt, kein gesichertes Web-Bild"]
    own_file = state_file.with_name(f"dubletten-backup-{slug}-buchfoto.webp")
    if own_file.exists():
        return [f"{recipe_id}: Web-Fassung schon ersetzt, Web-Bild schon übernommen"]
    if dry_run:
        return [f"{recipe_id}: Web-Fassung schon ersetzt - Web-Bild würde Hauptbild (Buchfoto wird gesichert)"]
    own = mealie.image_bytes(mealie.recipe(slug)["id"])
    if own:
        own_file.write_bytes(own)
    mealie.set_image(slug, web_image)
    return [f"{recipe_id}: Web-Bild aus der Sicherung übernommen (Buchfoto in {own_file.name})"]


def unmerge(mealie: Mealie, state_file: Path, recipe_id: str, dry_run: bool = False) -> list[str]:
    """Beim Import nur ergänzte Dublette exakt auf den Stand vor dem Import zurücksetzen und aus
    merged nehmen - damit die Buchfassung danach als eigenes Rezept angelegt werden kann."""
    state = load_state(state_file)
    merged = state["merged"].get(recipe_id)
    if not merged:
        return [f"{recipe_id}: nicht als Dublette ergänzt"]
    restored, log = restore_merged(mealie, recipe_id, merged, dry_run=dry_run)
    if restored and not dry_run:
        del state["merged"][recipe_id]
        save_state(state_file, state)
    return log
