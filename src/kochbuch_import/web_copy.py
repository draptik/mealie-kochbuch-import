"""Dublette Buch/Webseite: Buchfassung behalten und mit Tags, Bewertung, Essensplan und Bild der
Web-Fassung ergänzen, dann die Web-Fassung sichern und löschen (Befehl dublette)."""

import json
import re
from pathlib import Path

from .importer import _restore_merged, load_state, save_state, shorten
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
    state, log = load_state(state_file), []
    slug = state["recipes"].get(recipe_id)
    if not slug or not mealie.exists(slug):
        return [f"{recipe_id}: keine Buchfassung in Mealie - nichts zu tun"]
    if state["replaced"].get(recipe_id, {}).get("slug") == web_slug:  # Buchfassung trägt evtl. schon den Slug
        return _image_from_backup(mealie, state_file, recipe_id, slug, web_slug, dry_run)
    if not mealie.exists(web_slug):
        return [f"{recipe_id}: {web_slug} gibt es nicht in Mealie"]
    if web_slug in state["recipes"].values() or web_slug == slug:
        return [f"{recipe_id}: {web_slug} ist selbst ein Buchrezept - abgebrochen"]
    book, web = mealie.recipe(slug), mealie.recipe(web_slug)
    on_book = {t["name"].casefold() for t in book.get("tags") or []}
    tags = [t for t in web.get("tags") or [] if t["name"].casefold() not in on_book]
    book_cats = {c["id"] for c in book.get("recipeCategory") or []}
    cats = [c for c in web.get("recipeCategory") or [] if c["id"] not in book_cats]
    book_notes = [(n.get("title"), n.get("text")) for n in book.get("notes") or []]
    notes = [n for n in web.get("notes") or [] if (n.get("title"), n.get("text")) not in book_notes]
    org_url = web.get("orgURL") if not book.get("orgURL") else None
    nutrition = (
        web.get("nutrition") if _has_values(web.get("nutrition")) and not _has_values(book.get("nutrition")) else None
    )
    rating = mealie.self_rating(web["id"])
    plans = mealie.mealplan_entries(web["id"])
    name = re.sub(r"\s*\(\d+\)$", "", book.get("name") or "")
    verb = "würde" if dry_run else "wird"
    log.append(f"{recipe_id} {book.get('name')}")
    log.append(f"  bleibt: Buchfassung {slug}" + (f" - Name ohne Zähler: {name}" if name != book.get("name") else ""))
    log.append(f"  {verb} gelöscht (vorher gesichert): {web.get('name')} ({web_slug})")
    log.append(f"  übernimmt Tags: {', '.join(t['name'] for t in tags) or '-'}")
    log.append(f"  übernimmt Kategorien: {', '.join(c['name'] for c in cats) or '-'}")
    log.append(f"  übernimmt Quell-Link: {org_url or '-'}")
    log.append(f"  übernimmt Nährwerte: {'ja' if nutrition else '-'}")
    log.append(
        f"  übernimmt Notizen: {'; '.join((n.get('title') or '-') + ': ' + shorten(n.get('text') or '', 60) for n in notes) or '-'}"
    )
    fav = (rating or {}).get("isFavorite")
    stars = (rating or {}).get("rating")
    log.append(f"  übernimmt deine Bewertung: {f'{stars:g} Sterne' if stars else '-'}{', Favorit' if fav else ''}")
    log.append(f"  Essensplan umhängen: {', '.join(e['date'] + ' ' + e['entryType'] for e in plans) or '-'}")
    # nur ein echtes Web-Bild: ohne Quell-Link war es ein früherer Foto-Import der Buchseite (Tandoori-Puffer)
    take_image = bool(web.get("image") and web.get("orgURL"))
    log.append(f"  übernimmt Bild: {'ja (Buchfoto wird gesichert)' if take_image else '-'}")
    _differences(book, web, log)
    if dry_run:
        return log

    backup_file = state_file.with_name("dubletten-backup.json")
    backup = json.loads(backup_file.read_text()) if backup_file.exists() else {}
    backup[web_slug] = {"recipe": web, "rating": rating, "mealplans": plans, "replaced_by": slug}
    backup_file.write_text(json.dumps(backup, indent=1, ensure_ascii=False))  # erst sichern, dann ändern
    image = mealie.image_bytes(web["id"])
    web_image = state_file.with_name(f"dubletten-backup-{web_slug}.webp")
    if image:
        web_image.write_bytes(image)
        own = mealie.image_bytes(book["id"]) if take_image else None
        if own:
            state_file.with_name(f"dubletten-backup-{slug}-buchfoto.webp").write_bytes(own)
    fields = {
        "tags": (book.get("tags") or []) + tags,
        "recipeCategory": (book.get("recipeCategory") or []) + cats,
        "notes": (book.get("notes") or []) + notes,
    }
    if org_url:
        fields["orgURL"] = org_url
    if nutrition:
        fields["nutrition"] = nutrition
    mealie.patch_recipe(slug, fields)
    if image and take_image:
        mealie.set_image(slug, web_image)
    if rating and (rating.get("rating") or rating.get("isFavorite")):
        mealie.set_self_rating(slug, rating.get("rating"), bool(rating.get("isFavorite")))
    for entry in plans:
        mealie.set_mealplan_recipe(entry, book["id"])
    mealie.delete_recipe(web_slug)
    state.setdefault("replaced", {})[recipe_id] = {"slug": web_slug, "name": web.get("name")}
    save_state(state_file, state)
    if name and name != book.get("name"):
        new_slug = mealie.set_name(slug, name)
        state["recipes"][recipe_id] = new_slug
        save_state(state_file, state)
        log.append(f"  umbenannt: {name} ({new_slug})")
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
    state, log = load_state(state_file), []
    merged = state["merged"].get(recipe_id)
    if not merged:
        return [f"{recipe_id}: nicht als Dublette ergänzt"]
    if _restore_merged(mealie, recipe_id, merged, force=False, dry_run=dry_run, log=log) and not dry_run:
        del state["merged"][recipe_id]
        save_state(state_file, state)
    return log
