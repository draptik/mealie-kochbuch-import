"""kochbuch albums | fetch | analyze | group | run | import | audit | rollback | refresh | sync | descriptions | freigeben | check-units | fix-names | review-names | merge | reparse

Bedienung: README.md und docs/ablauf.md, Stammdaten-Befehle: docs/stammdaten.md."""

import argparse
import csv
import hashlib
import json
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from . import (
    activity,
    audit,
    crop,
    descriptions,
    duplicates,
    group,
    importer,
    ingredients,
    merge,
    names,
    newfoods,
    planning,
    pruefseite,
    reparse,
    review,
    rotate,
    sources,
    stammdaten,
    suggestion,
    sync,
    units,
    web_copy,
)
from .config import Settings, load_settings, slugify, usd
from .immich import Immich, upload_warnings
from .jsonfile import read_json, write_json
from .mealie import Mealie
from .naming import name_key
from .vision import OPTIONAL_IN_OLD_ANALYSES, PAGE_SCHEMA, Vision

REVIEW_PAGE = "pruefung.html"  # Zutaten mit Funden + neue Lebensmittel, eine Freigabe
PARSER_CACHE = "parser-cache.json"  # Antworten von Mealies Parser pro Zeile, für alle Bücher


def _mealie(settings: Settings) -> Mealie:
    return Mealie(settings.mealie_url, settings.mealie_api_key)


def _album_dir(settings: Settings, album: str) -> Path:
    path = settings.data_dir / slugify(album)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _cost(usage: dict) -> str:
    tokens_in, tokens_out = usage.get("input_tokens", 0), usage.get("output_tokens", 0)
    return f"{tokens_in:,} in / {tokens_out:,} out tokens, ca. ${usd(usage):.3f}"


def cmd_albums(settings: Settings, _args) -> None:
    for album in sorted(Immich(settings.immich_url, settings.immich_api_key).albums(), key=lambda a: a["albumName"]):
        print(f"{album['assetCount']:5d}  {album['albumName']}")


def from_other_album(data_dir: Path, folder: Path, relative: str, valid=lambda path: True) -> Path | None:
    """Datei desselben Immich-Fotos aus einem anderen Album-Ordner übernehmen (Vorschaubild,
    Analyse): ein Foto, das in mehreren Alben liegt (Testlauf -> ganzes Buch), kostet nur einmal.
    `relative` darf ein Glob-Muster sein ("previews/<id>.*")."""
    for other in sorted(data_dir.glob(f"*/{relative}")):
        if other.parent.parent != folder and valid(other):
            target = folder / other.relative_to(other.parent.parent)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(other, target)
            return target
    return None


def cmd_fetch(settings: Settings, args) -> None:
    immich = Immich(settings.immich_url, settings.immich_api_key)
    folder = _album_dir(settings, args.album)
    previews = folder / "previews"
    previews.mkdir(exist_ok=True)
    assets = immich.album_assets(immich.find_album(args.album)["id"])
    for warning in upload_warnings(assets):
        print(f"Achtung: {warning}")
    entries = []
    for asset in assets:
        existing = next(previews.glob(f"{asset['id']}.*"), None) or from_other_album(
            settings.data_dir, folder, f"previews/{asset['id']}.*"
        )
        path = existing or immich.download_preview(asset["id"], previews / asset["id"])
        entries.append(
            {"asset_id": asset["id"], "taken_at": asset["localDateTime"], "preview": str(path.relative_to(folder))}
        )
    (folder / "assets.json").write_text(json.dumps(entries, indent=1))
    print(f"{len(entries)} Fotos in {folder}")
    turned = rotate.apply_rotations(folder, entries)
    if turned:
        print(f"Gedreht laut {rotate.LIST_FILE}: {len(turned)} Fotos ({turned[0]}-{turned[-1]})")
        by_label = {f"P{i:03d}": e["asset_id"] for i, e in enumerate(entries, 1)}
        stale = [label for label in turned if (folder / "analysis" / f"{by_label[label]}.json").exists()]
        if stale:
            print(f"Achtung: {len(stale)} davon sind schon analysiert ({', '.join(stale[:5])} …) -")
            print("  Analyse und Zuschnitt beziehen sich auf die alte Ausrichtung, ggf. neu analysieren.")


def _analysis_current(path: Path) -> bool:
    """Fehlt eine Analyse oder ein Feld, das neuere Prompts liefern, wird die Seite neu analysiert."""
    needed = set(PAGE_SCHEMA["required"]) - OPTIONAL_IN_OLD_ANALYSES
    return path.exists() and needed <= json.loads(path.read_text()).keys()


def cmd_analyze(settings: Settings, args) -> None:
    folder = _album_dir(settings, args.album)
    entries = json.loads((folder / "assets.json").read_text())
    out = folder / "analysis"
    out.mkdir(exist_ok=True)
    reused = 0
    for entry in entries:
        name = f"{entry['asset_id']}.json"
        if not _analysis_current(out / name) and from_other_album(
            settings.data_dir, folder, f"analysis/{name}", _analysis_current
        ):
            data = json.loads((out / name).read_text())
            data["_usage"] = {}  # schon in einem anderen Album bezahlt
            write_json(out / name, data)
            reused += 1
    if reused:
        print(f"{reused} Analysen aus anderen Alben übernommen (kostenlos)")
    todo = [e for e in entries if not _analysis_current(out / f"{e['asset_id']}.json")]
    if args.limit:
        todo = todo[: args.limit]
    vision = Vision(settings.openai_model)

    def analyse(entry: dict) -> None:
        result = vision.classify_page(folder / entry["preview"])
        write_json(out / f"{entry['asset_id']}.json", result)

    print(f"Analysiere {len(todo)} von {len(entries)} Fotos ...")
    with ThreadPoolExecutor(max_workers=4) as pool:
        for i, _ in enumerate(pool.map(analyse, todo), 1):
            if i % 10 == 0:
                print(f"  {i}/{len(todo)}")
    turned = _rotate_upside_down(folder, entries, {e["asset_id"] for e in todo})
    if turned:  # Analyse und Kästen gelten für das gedrehte Bild: diese Seiten neu analysieren
        again = [e for e in entries if e["asset_id"] in turned]
        print(f"Analysiere {len(again)} gedrehte Fotos neu ...")
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(analyse, again))
    usage = {"input_tokens": 0, "output_tokens": 0}
    for f in out.glob("*.json"):
        for key, value in json.loads(f.read_text())["_usage"].items():
            usage[key] += value
    print(f"Analyse gesamt bisher: {_cost(usage)}")


def _upside_down_labels(pages: list[tuple[str, bool, bool]]) -> list[tuple[str, bool]]:
    """Label -> drehen? Bei reinen Bildseiten sieht das Modell die Ausrichtung nicht (Buch 5, P210):
    sie folgen den nächsten Textseiten davor und danach, wenn beide auf dem Kopf stehen."""
    text = [(i, upside) for i, (_, upside, photo) in enumerate(pages) if not photo]
    result = []
    for i, (label, upside, photo) in enumerate(pages):
        if photo:
            before = [u for j, u in text if j < i][-1:]
            after = [u for j, u in text if j > i][:1]
            upside = bool(before and after and before[0] and after[0])
        result.append((label, upside))
    return result


def _rotate_upside_down(folder: Path, entries: list[dict], analysed: set[str]) -> set[str]:
    """Vom Bildmodell als „auf dem Kopf“ erkannte Fotos in die Drehliste eintragen und drehen
    (Buch 5: Immich zeigte 74 Aufnahmen verkehrt herum). Gibt die Asset-IDs der gedrehten zurück."""
    listed = rotate.read_rotations(folder)
    pages = []  # (Label, auf dem Kopf?, reine Bildseite?)
    for number, entry in enumerate(entries, 1):
        path = folder / "analysis" / f"{entry['asset_id']}.json"
        if entry["asset_id"] in analysed and path.exists():
            data = json.loads(path.read_text())
            pages.append((f"P{number:03d}", bool(data.get("upside_down")), data.get("page_type") == "dish_photo"))
    found = [label for label, label_ok in _upside_down_labels(pages) if label_ok and label not in listed]
    if not found:
        return set()
    rotate.add_rotations(folder, found)
    changed = set(rotate.apply_rotations(folder, entries))
    print(f"Auf dem Kopf (Bildmodell): {len(found)} Fotos in {rotate.LIST_FILE} eingetragen und gedreht")
    return {e["asset_id"] for number, e in enumerate(entries, 1) if f"P{number:03d}" in changed}


class CachedVision:
    """Merkt sich Foto-Zuordnungen, damit ein erneutes `group` nach einer Analysekorrektur nichts extra kostet."""

    def __init__(self, vision: Vision, cache_file: Path):
        self._vision, self._file = vision, cache_file
        self._cache = read_json(cache_file, {})

    def _cached(self, key_data: str, ask) -> dict:
        key = hashlib.sha256(key_data.encode()).hexdigest()
        if key not in self._cache:
            self._cache[key] = ask()
            write_json(self._file, self._cache)
            return dict(self._cache[key])
        return {**self._cache[key], "_usage": {}}

    def match_photo(self, image: Path, candidates: list[dict]) -> dict:
        return self._cached(
            f"{image.name}|{json.dumps(candidates, sort_keys=True)}",
            lambda: self._vision.match_photo(image, candidates),
        )

    def transcribe_notes(
        self, image: Path, title: str, ingredients: list[str], draft: list[str], number: int | None = None
    ) -> dict:
        # Nummer nur im Schlüssel, wenn es eine gibt: Antworten der fertigen Bücher bleiben gültig
        numbered = f"|nr{number}" if number is not None else ""
        return self._cached(
            f"notes-v3|{image.name}|{title}{numbered}|{json.dumps([ingredients, draft], ensure_ascii=False)}",
            lambda: self._vision.transcribe_notes(image, title, ingredients, draft, number),
        )


def _reread_notes(recipes: list[group.Recipe], by_label: dict, vision: CachedVision, images: dict) -> dict:
    """Liest Seiten mit Notizen noch einmal, mit Titel und Zutaten des Rezepts als Lesehilfe."""
    usage = {"input_tokens": 0, "output_tokens": 0}
    for recipe in recipes:
        labels = list(dict.fromkeys(recipe.text_pages + ([recipe.photo_page] if recipe.photo_page else [])))
        notes = []
        for label in labels:
            draft = by_label[label].analysis.get("handwritten_notes", [])
            if not draft:
                continue
            answer = vision.transcribe_notes(images[label], recipe.title, recipe.ingredients, draft, recipe.number)
            for key, value in answer.pop("_usage").items():
                usage[key] += value
            notes += [n for n in answer["notes"] if n not in notes]
        recipe.notes = notes
        recipe.verdict = group.verdict_tag(notes)
    return usage


def cmd_review_decisions(settings: Settings, args) -> None:
    """Entscheidungen von review.html übernehmen, dann Prüfseite neu schreiben (aus dem Zwischenspeicher)."""
    folder = _album_dir(settings, args.album)
    if not args.datei.exists():
        raise SystemExit(f"{args.datei} fehlt - auf review.html herunterladen")
    for line in review.apply_decisions(folder / "recipes.csv", args.datei):
        print(line)
    cmd_group(settings, args)


def cmd_freigabe(settings: Settings, args) -> None:
    """Heruntergeladene Freigabe einer Prüfseite übernehmen; die Seite erkennt der Dateiname."""
    datei = args.datei or pruefseite.newest_download(Path.home() / "Downloads")
    if datei is None or not datei.exists():
        raise SystemExit(f"{datei or 'Keine *-freigabe.csv im Downloadordner'} - auf der Prüfseite herunterladen")
    kind = pruefseite.kind_of(datei.name)
    print(f"Freigabe: {datei} ({kind or 'unbekannt'})")
    if kind in ("review", "notizen"):
        apply = review.apply_decisions if kind == "review" else review.apply_note_decisions
        for line in apply(_album_dir(settings, args.album) / "recipes.csv", datei):
            print(line)
        cmd_group(settings, argparse.Namespace(album=args.album, vorschlag_uebernehmen=False, portionen=None))
    elif kind == "beschreibungen":
        for line in descriptions.apply_decisions(_album_dir(settings, args.album) / planning.DESCRIPTIONS_FILE, datei):
            print(line)
        print(f'Nach Mealie mit: kochbuch sync "{args.album}" --nur-buchdaten')
    elif kind == "pruefung":
        cmd_review_foods(settings, argparse.Namespace(album=args.album, apply=str(datei)))
    else:
        raise SystemExit(f"{datei.name}: Freigabe dieser Seite wird (noch) nicht unterstützt")


def _compare_suggestion(folder: Path, take: bool) -> None:
    """Abweichungen des neuen Vorschlags von recipes.csv nennen, auf Wunsch übernehmen (Buch 5:
    die Prüfseite zeigte den alten Stand, der neue Vorschlag war besser)."""
    base_file = folder / suggestion.BASE_FILE
    mine = suggestion.read_rows(folder / "recipes.csv")
    new = suggestion.read_rows(folder / "recipes.suggested.csv")
    if not base_file.exists():  # Bücher von vor dem Abgleich: nur zählen
        old = {r["recipe_id"]: r for r in mine}
        differ = [r["recipe_id"] for r in new if old.get(r["recipe_id"]) != r]
        if differ:
            print(f"Vorschlag weicht bei {len(differ)} Rezepten ab ({' '.join(differ[:8])} …) - von Hand abgleichen")
        return
    merged = suggestion.merge(suggestion.read_rows(base_file), mine, new)
    if merged.shifted:
        print("Rezept-IDs haben sich verschoben (neue Seite dazwischen?) - Vorschlag von Hand abgleichen")
        return
    for line in merged.conflicts:
        print(f"  Konflikt: {line}")
    if not merged.taken:
        print("Neuer Vorschlag: nichts zu übernehmen")
        return
    for line in merged.taken[:20]:
        print(f"  {'übernommen' if take else 'übernehmbar'}: {line}")
    if not take:
        print(f"{len(merged.taken)} Änderungen übernehmbar - mit --vorschlag-uebernehmen in recipes.csv schreiben")
        return
    suggestion.write_rows(folder / "recipes.csv", merged.rows, review.CSV_FIELDS)
    shutil.copy2(folder / "recipes.suggested.csv", base_file)
    print(f"{len(merged.taken)} Änderungen in recipes.csv übernommen")


def cmd_group(settings: Settings, args) -> None:
    folder = _album_dir(settings, args.album)
    entries = json.loads((folder / "assets.json").read_text())
    pages, missing = [], 0
    for entry in entries:
        analysis_file = folder / "analysis" / f"{entry['asset_id']}.json"
        if not analysis_file.exists():
            missing += 1
            continue
        pages.append(
            group.Page(
                label=f"P{len(pages) + 1:03d}",
                asset_id=entry["asset_id"],
                taken_at=entry["taken_at"],
                preview=entry["preview"],
                analysis=json.loads(analysis_file.read_text()),
            )
        )
    if missing:
        print(f"Hinweis: {missing} Fotos noch nicht analysiert, sie fehlen in der Zuordnung.")

    vision = CachedVision(Vision(settings.openai_model), folder / "matches.json")
    images = {p.label: folder / p.preview for p in pages}
    result = group.build(pages, vision, images)
    by_label = {p.label: p for p in pages}
    notes_usage = _reread_notes(result.recipes, by_label, vision, images)
    for recipe in result.recipes:
        photo = by_label.get(recipe.photo_page)
        dish = crop.dish_box(photo.analysis, recipe.dish) if photo else None
        if dish:
            target = crop.crop_path(folder, photo.asset_id, recipe.dish)
            crop.crop_dish(folder / photo.preview, dish, target, photo.analysis.get("photo_bbox"))
            recipe.crop = str(target.relative_to(folder))

    write_json(folder / "groups.json", result.to_json())
    (folder / "pages.json").write_text(json.dumps({p.label: p.asset_id for p in pages}, indent=1))
    csv_target = folder / "recipes.csv"
    if csv_target.exists():
        print("recipes.csv existiert schon (evtl. mit Korrekturen) - neuer Vorschlag in recipes.suggested.csv")
        review.write_csv(result, folder / "recipes.suggested.csv")
        _compare_suggestion(folder, getattr(args, "vorschlag_uebernehmen", False))
    else:
        review.write_csv(result, csv_target)
        review.write_csv(result, folder / suggestion.BASE_FILE)
    checks = sum(r.status == "check" for r in result.recipes)
    # Prüfseite zeigt den Stand von recipes.csv, also mit den Korrekturen von Hand
    for warning in review.apply_corrections(result, csv_target, by_label):
        print(f"Warnung: {warning}")
    for recipe in result.recipes:  # von Hand geändertes Foto/Teller: Zuschnitt für die Prüfseite
        photo = by_label.get(recipe.photo_page)
        dish = crop.dish_box(photo.analysis, recipe.dish) if photo else None
        if recipe.crop is None and dish:
            target = crop.crop_path(folder, photo.asset_id, recipe.dish)
            crop.crop_dish(folder / photo.preview, dish, target, photo.analysis.get("photo_bbox"))
            recipe.crop = str(target.relative_to(folder))
    decisions = review.write_html(result, by_label, args.album, folder / "review.html")
    default = planning.book_servings(folder, getattr(args, "portionen", None))
    flagged = review.write_notes_html(result, by_label, args.album, folder / "notizen.html", default)

    print(f"{len(result.recipes)} Rezepte, {checks} zu prüfen, {len(result.unassigned_photos)} Fotos ohne Rezept")
    for label, (read, guess) in result.number_fixes.items():
        print(f"  Seitenzahl {label}: {read} gelesen, aus den Nachbarseiten {guess or '?'} erschlossen")
    print(f"Foto-Zuordnung (neue Anfragen): {_cost(result.match_usage)}")
    print(f"Notizen nachgelesen (neue Anfragen): {_cost(notes_usage)}")
    for count, page, what in ((decisions, "review.html", "Zuordnung"), (flagged, "notizen.html", "Notizen")):
        if count:
            print(f"{what}: {count} Entscheidungen - Prüfseite: {(folder / page).resolve()}")
        else:
            print(f"{what}: keine Entscheidung nötig, keine Prüfseite")


def cmd_import(settings: Settings, args) -> None:
    folder = _album_dir(settings, args.album)
    if not (folder / "recipes.csv").exists():
        raise SystemExit(f"{folder / 'recipes.csv'} fehlt - erst 'kochbuch group' ausführen")
    plans = planning.load_plans(args.album, folder, planning.book_servings(folder, args.portionen))
    if args.only:
        wanted = {x.strip().upper() for x in args.only.split(",")}
        plans = [p for p in plans if p.recipe_id in wanted]
    if args.limit:
        plans = plans[: args.limit]
    if args.batch and not args.batch_size:  # Schlagwort, um einen Batch in Mealie zu filtern; Rollback entfernt es
        for plan in plans:
            plan.tags.append(f"Batch {args.batch}")
    if args.dry_run:
        # Dubletten-Prüfung nur lesend; ohne Mealie-Zugang wird sie übersprungen
        mealie = _mealie(settings) if settings.mealie_api_key else None
        state = importer.load_state(folder / "imported.json")
        recipes = mealie.all_recipes() if mealie else []
        book_slugs = _book_slugs(settings)
        for plan in plans:
            if plan.recipe_id in state["recipes"] or plan.recipe_id in state["merged"]:
                print(f"{plan.recipe_id} {plan.title}\n  schon importiert")
                continue
            title = planning.normal_case(plan.title)
            for other in duplicates.title_candidates(title, recipes, book_slugs):
                print(
                    f"{plan.recipe_id} {plan.title}\n  mögliche Dublette (Titel): '{other['name']}' ({other['slug']})"
                )
            photo = plan.photo.relative_to(folder) if plan.photo else "kein Foto"
            texts = ", ".join(str(i.relative_to(folder)) for i in plan.text_images)
            print(f"{plan.recipe_id} {plan.title}\n  Textseiten: {texts}\n  Foto: {photo}")
            print(f"  Tags: {', '.join(plan.tags)}")
            servings = f"{plan.servings:g} ({plan.servings_source})" if plan.servings else "ohne Portionen"
            print(f"  Portionen: {servings}")
            if plan.yield_label:
                print(f"  Ergibt: {plan.yield_label}")
            for note in plan.notes:
                print(f"  Notiz {note['title']}: {note['text']}")
        print(f"{len(plans)} Rezepte (Probelauf, nichts angelegt)")
        return
    mealie = _mealie(settings)
    # neue Lebensmittel mit Singular/Plural ("Minzeblatt"/"Minzeblätter"), gemerkt für alle Bücher
    mealie.noun_forms = names.NounForms(Vision(settings.openai_model).noun_forms, settings.data_dir / "noun-forms.json")
    mealie.parse_cache = ingredients.ParseCache(settings.data_dir / PARSER_CACHE)
    state_file, line_fixes = folder / "imported.json", importer.load_line_fixes(folder)
    if args.batch_size:
        created = _import_batches(settings, mealie, plans, folder, line_fixes, args)
    else:
        print(f"Importiere bis zu {len(plans)} Rezepte nach Mealie ...")
        created = importer.run(mealie, plans, state_file, line_fixes)
        print(f"{len(created)} neu angelegt, {len(plans) - len(created)} übersprungen")
    for slug in created:
        print(f"  {settings.mealie_url}/g/home/r/{slug}")
    for label, items in (("Lebensmittel", mealie.created_foods), ("Einheiten", mealie.created_units)):
        if items:
            print(f"Neu angelegte {label} ({len(items)}): {', '.join(i['name'] for i in items)}")
    # freigegebene Namenskorrekturen auch auf neu angelegte Einträge (z. B. Einheit "Blätter" -> Blatt)
    fixed = names.apply(mealie, settings.data_dir / "name-fixes-backup.json", dry_run=False)
    if fixed:
        print("Namen korrigiert (name_fixes.csv):\n  " + "\n  ".join(fixed))
    _audit(settings, mealie, folder)
    _report_duplicates(settings, mealie, args.album, folder, {p.recipe_id for p in plans})


def _book_slugs(settings: Settings) -> set[str]:
    """Slugs aller Buchrezepte (alle Alben) - die sind keine Dubletten voneinander."""
    slugs = set()
    for other in settings.data_dir.iterdir():
        if (other / "imported.json").exists():
            slugs |= set(importer.load_state(other / "imported.json")["recipes"].values())
    return slugs


def _report_duplicates(settings: Settings, mealie: Mealie, album: str, folder: Path, only: set[str] | None) -> int:
    """Buchrezepte, die es schon in Mealie gibt (z. B. von der Webseite), mit dem Befehl zum Umstellen."""
    state = importer.load_state(folder / "imported.json")
    book = {rid: slug for rid, slug in state["recipes"].items() if not only or rid in only}
    cache: dict[str, dict] = {}

    def fetch(slug: str) -> dict:
        if slug not in cache:
            cache[slug] = mealie.recipe(slug)
        return cache[slug]

    found = duplicates.find(book, mealie.all_recipes(), _book_slugs(settings), fetch)
    print(f"Dubletten-Prüfung: {len(found)} von {len(book)} Rezepten gibt es schon in Mealie")
    for d in found:
        print(f"  {d.recipe_id} {d.name} <-> {d.other_name} (Titel {d.title:.2f}, Lebensmittel {d.foods:.2f})")
        print(f'    mise run kochbuch -- dublette "{album}" {d.recipe_id} {d.other_slug} --dry-run')
    return len(found)


def cmd_web_source(settings: Settings, args) -> None:
    mealie = _mealie(settings)
    log = sources.tag_web_recipes(mealie, settings.data_dir / "quelle-web-backup.json", args.dry_run)
    tagged = sum(1 for line in log if not line.startswith("  "))
    print("\n".join(log))
    print(f"{tagged} Rezepte" + (" (Probelauf, nichts geändert)" if args.dry_run else ""))


def cmd_duplicates(settings: Settings, args) -> None:
    folder = _album_dir(settings, args.album)
    if not (folder / "imported.json").exists():
        raise SystemExit(f"{folder / 'imported.json'} fehlt - aus diesem Album wurde nichts importiert")
    only = {x.strip().upper() for x in args.only.split(",")} if args.only else None
    _report_duplicates(settings, _mealie(settings), args.album, folder, only)


def halt_limit(halt: int | None, size: int) -> int:
    """Ab wie vielen Rezepten mit Funden ein Batch anhält: --halt oder ein Viertel des Batches."""
    return halt if halt is not None else max(3, size // 4)


def _import_batches(settings: Settings, mealie: Mealie, plans: list, folder: Path, line_fixes: dict, args) -> list:
    """Alle Batches nacheinander; hält an, wenn ein Batch mehr als --halt Rezepte mit Funden hat
    (Standard: ein Viertel des Batches - bei Buch 4 hielt die feste 3 wegen Kleinigkeiten an)."""
    state_file = folder / "imported.json"
    chunks = importer.batches(plans, importer.load_state(state_file), args.batch_size)
    first = int(args.batch or 1)
    print(f"{sum(map(len, chunks))} Rezepte in {len(chunks)} Batches (ab Batch {first})")
    created = []
    for number, chunk in enumerate(chunks, first):
        for plan in chunk:
            plan.tags.append(f"Batch {number}")
        print(f"Batch {number}: {chunk[0].recipe_id}-{chunk[-1].recipe_id}", flush=True)
        units_before = len(mealie.created_units)
        created += importer.run(mealie, chunk, state_file, line_fixes)
        new_units = [u["name"] for u in mealie.created_units[units_before:]]
        result = audit.run(mealie, settings.mealie_url, state_file, folder, {p.recipe_id for p in chunk})
        from_steps = [r["id"] for r in result["recipes"] if audit.has_list_from_steps(r["findings"])]
        if from_steps:  # gegenprüfen: gedruckte Liste selbst lesen; stimmt sie mit Mealies überein, Fehlalarm
            vision = Vision(settings.openai_model)
            for plan in (p for p in chunk if p.recipe_id in from_steps):
                _read_book_list(folder, plan, vision)
            result = audit.run(mealie, settings.mealie_url, state_file, folder, {p.recipe_id for p in chunk})
            confirmed = [r["id"] for r in result["recipes"] if audit.has_list_from_steps(r["findings"])]
            false_alarms = [rid for rid in from_steps if rid not in confirmed]
            if false_alarms:
                print(f"  Batch {number}: gedruckte Liste ohne Mengen, kein Fehler: {' '.join(false_alarms)}")
            from_steps = confirmed
        flagged = [r["id"] for r in result["recipes"] if r["findings"] and r["id"] not in from_steps]
        print(f"  Batch {number}: {len(flagged)} Rezepte mit Funden {' '.join(flagged)}".rstrip(), flush=True)
        if from_steps:
            ids = ",".join(from_steps)
            print(f"  Batch {number}: Zutaten aus Zubereitung, ersetzen mit: zutaten-lesen --only {ids}", flush=True)
        limit = halt_limit(args.halt, len(chunk))
        last = number == first + len(chunks) - 1
        if new_units and not last:  # Buch 5: Parser legte "Knoblauchzehen" als Einheit an (15 Rezepte)
            print(f"Angehalten: neue Einheit(en) {', '.join(new_units)} - meist ein Parser-Fehler, erst prüfen")
            break
        if len(flagged) > limit and not last:
            print(f"Angehalten: mehr als {limit} Rezepte mit Funden - erst prüfen (zutaten.html)")
            break
    return created


def _audit(settings: Settings, mealie: Mealie, folder: Path, only: set[str] | None = None) -> None:
    result = audit.run(mealie, settings.mealie_url, folder / "imported.json", folder, only)
    print("\n".join(audit.summary(result)))
    print(f"Prüfseite: {(folder / 'zutaten.html').resolve()}")


def cmd_audit(settings: Settings, args) -> None:
    folder = _album_dir(settings, args.album)
    only = {x.strip().upper() for x in args.only.split(",")} if args.only else None
    _audit(settings, _mealie(settings), folder, only)


def cmd_rollback(settings: Settings, args) -> None:
    folder = _album_dir(settings, args.album)
    state_file = folder / "imported.json"
    if not state_file.exists():
        raise SystemExit(f"{state_file} fehlt - aus diesem Album wurde nichts importiert")
    only = {x.strip().upper() for x in args.only.split(",")} if args.only else None
    mealie = _mealie(settings)
    for line in importer.rollback(mealie, state_file, only, args.force, args.dry_run):
        print(line)
    if args.dry_run:
        print("(Probelauf, nichts gelöscht)")


def _refresh(
    settings: Settings,
    folder: Path,
    only: set[str] | None,
    dry_run: bool,
    fresh: bool = False,
    force: bool = False,
    book_lines: dict[str, list[dict]] | None = None,
) -> None:
    mealie = _mealie(settings)
    mealie.noun_forms = names.NounForms(Vision(settings.openai_model).noun_forms, settings.data_dir / "noun-forms.json")
    mealie.parse_cache = ingredients.ParseCache(settings.data_dir / PARSER_CACHE, fresh)
    state_file = folder / "imported.json"
    line_fixes = importer.load_line_fixes(folder)
    print("\n".join(importer.refresh(mealie, state_file, only, line_fixes, dry_run, force, book_lines)))
    if dry_run:
        print("(Probelauf, nichts geändert)")
        return
    for label, items in (("Lebensmittel", mealie.created_foods), ("Einheiten", mealie.created_units)):
        if items:
            print(f"Neu angelegte {label} ({len(items)}): {', '.join(i['name'] for i in items)}")
    fixed = names.apply(mealie, settings.data_dir / "name-fixes-backup.json", dry_run=False)
    if fixed:
        print("Namen korrigiert (name_fixes.csv):\n  " + "\n  ".join(fixed))
    _audit(settings, mealie, folder, only)


def cmd_refresh(settings: Settings, args) -> None:
    folder = _album_dir(settings, args.album)
    if not (folder / "imported.json").exists():
        raise SystemExit(f"{folder / 'imported.json'} fehlt - aus diesem Album wurde nichts importiert")
    only = {x.strip().upper() for x in args.only.split(",")} if args.only else None
    if args.force and not only:
        raise SystemExit("--force nur zusammen mit --only (geprüfte Rezepte gezielt neu zerlegen)")
    _refresh(settings, folder, only, args.dry_run, args.neu_fragen, args.force)


def _read_book_list(folder: Path, plan, vision: Vision, fresh: bool = False) -> Path:
    """Gedruckte Zutatenliste eines Rezepts lesen (🌐 OpenAI, ca. 1 Cent) und zwischenspeichern."""
    target = folder / audit.BOOK_READS / f"{plan.recipe_id}.json"
    if fresh or not target.exists():
        target.parent.mkdir(exist_ok=True)
        write_json(target, vision.read_ingredients(plan.text_images, planning.normal_case(plan.title)))
    return target


def cmd_read_ingredients(settings: Settings, args) -> None:
    """Gedruckte Zutatenliste selbst lesen (kostet) und statt Mealies Lesung zerlegen lassen."""
    folder = _album_dir(settings, args.album)
    only = {x.strip().upper() for x in args.only.split(",") if x.strip()}
    state = importer.load_state(folder / "imported.json")
    plans = [p for p in planning.load_plans(args.album, folder) if p.recipe_id in only]
    missing = only - {p.recipe_id for p in plans if p.recipe_id in state["recipes"]}
    if missing:
        raise SystemExit(f"nicht importiert oder unbekannt: {', '.join(sorted(missing))}")
    vision = Vision(settings.openai_model)
    book_lines = {}
    for plan in plans:
        target = _read_book_list(folder, plan, vision, args.neu_lesen)
        sections = json.loads(target.read_text())["sections"]
        rows = [
            {"title": section["title"] if i == 0 else None, "note": line.strip()}
            for section in sections
            for i, line in enumerate(section["lines"])
            if line.strip()
        ]
        print(f"{plan.recipe_id} {plan.title}: {len(rows)} Zeilen gelesen")
        for row in rows:
            print(f"    {'[' + row['title'] + '] ' if row['title'] else ''}{row['note']}")
        book_lines[plan.recipe_id] = rows
    _refresh(settings, folder, only, args.dry_run, book_lines=book_lines)


def _foreign_chapters(settings: Settings, folder: Path) -> dict[str, set[str]]:
    """Slug -> Kapitel-Tags anderer Bücher, die dieses Rezept als Dublette ergänzt haben."""
    result: dict[str, set[str]] = {}
    for other in settings.data_dir.iterdir():
        if other == folder or not (other / "imported.json").exists():
            continue
        tags = {planning.CHAPTER_PREFIX + name for _, name in planning.load_chapters(other)}
        for entry in importer.load_state(other / "imported.json")["merged"].values():
            result.setdefault(entry["slug"], set()).update(tags)
    return result


def cmd_merge_duplicate(settings: Settings, args) -> None:
    folder = _album_dir(settings, args.album)
    state_file = folder / "imported.json"
    state = importer.load_state(state_file)
    rid = args.rezept.upper()
    mealie = _mealie(settings)
    if rid in state["recipes"]:
        print("\n".join(web_copy.replace_web_copy(mealie, state_file, rid, args.ziel, args.dry_run)))
    elif state["merged"].get(rid, {}).get("slug") == args.ziel:
        # Schritt 1 von 2: bisher nur ergänzt - Web-Fassung exakt zurücksetzen, Buchfassung neu anlegen
        if not planning.book_servings(folder, args.portionen):
            raise SystemExit("Schritt 1 legt die Buchfassung an: --portionen wie beim Import des Buchs angeben")
        plans = [
            p
            for p in planning.load_plans(args.album, folder, planning.book_servings(folder, args.portionen))
            if p.recipe_id == rid
        ]
        if not plans:
            raise SystemExit(f"{rid} steht nicht (oder als skip) in recipes.csv")
        print("\n".join(web_copy.unmerge(mealie, state_file, rid, args.dry_run)))
        if args.dry_run:
            print(f"{rid}: Buchfassung würde neu angelegt (🌐 OpenAI über Mealie), mit Tag 'ungeprüft'")
            print(f'  danach prüfen, dann erneut: dublette "{args.album}" {rid} {args.ziel}')
        elif rid not in importer.load_state(state_file)["merged"]:
            mealie.noun_forms = names.NounForms(
                Vision(settings.openai_model).noun_forms, settings.data_dir / "noun-forms.json"
            )
            mealie.parse_cache = ingredients.ParseCache(settings.data_dir / PARSER_CACHE)
            created = importer.run(mealie, plans, state_file, importer.load_line_fixes(folder))
            for slug in created:
                print(f"{rid}: Buchfassung angelegt {settings.mealie_url}/g/home/r/{slug}")
            print(f'  prüfen, dann erneut: dublette "{args.album}" {rid} {args.ziel}')
    else:
        raise SystemExit(f"{rid} ist in diesem Album weder importiert noch als Dublette von {args.ziel} ergänzt")
    if args.dry_run:
        print("(Probelauf, nichts geändert)")


def cmd_mark_checked(settings: Settings, args) -> None:
    folder = _album_dir(settings, args.album)
    if not (folder / "imported.json").exists():
        raise SystemExit(f"{folder / 'imported.json'} fehlt - aus diesem Album wurde nichts importiert")
    mealie = _mealie(settings)
    log = importer.mark_checked(mealie, folder / "imported.json", args.dry_run)
    print("\n".join(log) or "nichts zu tun - kein Rezept hat noch 'ungeprüft' oder 'Batch N'")
    count = sum(1 for line in log if "entfernt: " in line)
    print(f"{count} Rezepte" + (" (Probelauf, nichts geändert)" if args.dry_run else ""))


def cmd_sync(settings: Settings, args) -> None:
    folder = _album_dir(settings, args.album)
    if not (folder / "imported.json").exists():
        raise SystemExit(f"{folder / 'imported.json'} fehlt - aus diesem Album wurde nichts importiert")
    only = {x.strip().upper() for x in args.only.split(",")} if args.only else None
    if args.foto and not only:
        raise SystemExit("--foto nur zusammen mit --only (Bilder werden immer neu hochgeladen)")
    plans = planning.load_plans(args.album, folder, planning.book_servings(folder, args.portionen))
    mealie = _mealie(settings)
    log = sync.sync(
        mealie,
        folder / "imported.json",
        plans,
        only,
        args.foto,
        args.force,
        args.dry_run,
        args.nur_buchdaten,
        _foreign_chapters(settings, folder),
    )
    print("\n".join(log))
    if args.dry_run:
        print("(Probelauf, nichts geändert)")


def cmd_yields(settings: Settings, args) -> None:
    """Ergibt-Zeilen („Ergibt 15 Brownie-Cookies“) der Rezepte ohne gedruckte Personenzahl lesen
    (kostet wenig), yields.csv schreiben."""
    folder = _album_dir(settings, args.album)
    plans = [p for p in planning.load_plans(args.album, folder) if p.servings is None]
    cache = folder / "yields"
    cache.mkdir(exist_ok=True)
    todo = [p for p in plans if args.neu_lesen or not (cache / f"{p.recipe_id}.json").exists()]
    vision = Vision(settings.openai_model)

    def read(plan) -> None:
        write_json(
            cache / f"{plan.recipe_id}.json", vision.read_yield(plan.text_images, planning.normal_case(plan.title))
        )

    print(f"Lese Ergibt: {len(todo)} von {len(plans)} Rezepten ohne Personenzahl ...")
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(read, todo))
    usage = {"input_tokens": 0, "output_tokens": 0}
    found, spans = {}, {}
    for plan in plans:
        data = json.loads((cache / f"{plan.recipe_id}.json").read_text())
        for key, value in data.get("_usage", {}).items():
            usage[key] += value
        quantity, text = data.get("quantity"), (data.get("text") or "").strip()
        label = " ".join(x for x in (f"{quantity:g}" if quantity else "", text) if x)
        persons = data.get("persons_range")
        if persons:
            # wie bei Zutaten-Spannen: die kleinere Zahl (Spalte servings in recipes.csv)
            low = re.match(r"\d+", persons)
            spans[plan.recipe_id] = low.group() if low else None
        shown = label or (f"Für {persons} Personen -> {spans[plan.recipe_id]}" if persons else "- (Buch-Standard)")
        print(f"  {plan.recipe_id} {plan.title}: {shown}")
        if label:
            found[plan.recipe_id] = (quantity, text)
    print(f"Ergibt gelesen: {_cost(usage)}")
    target = folder / planning.YIELDS_FILE
    if target.exists():
        target = folder / "yields.suggested.csv"  # Korrekturen in der vorhandenen Datei nicht überschreiben
    with target.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["recipe_id", "quantity", "text"])
        writer.writerows([rid, f"{q:g}" if q else "", t] for rid, (q, t) in sorted(found.items()))
    print(f"{len(found)} mit Ergibt: {target}")
    if spans:
        ids = ",".join(f"{rid}={n}" for rid, n in sorted(spans.items()) if n)
        print(f"{len(spans)} mit Personen-Spanne - kleinere Zahl in recipes.csv (Spalte servings): {ids}")


def cmd_descriptions(settings: Settings, args) -> None:
    """Einleitungstexte lesen (kostet), mit Mealie vergleichen, descriptions.csv + Prüfseite schreiben."""
    folder = _album_dir(settings, args.album)
    plans = planning.load_plans(args.album, folder)
    only = {x.strip().upper() for x in args.only.split(",")} if args.only else None
    state = importer.load_state(folder / "imported.json") if (folder / "imported.json").exists() else None
    if state:  # ergänzte Dubletten: deren Beschreibung ist nicht von uns
        plans = [p for p in plans if p.recipe_id not in state["merged"]]
    if only:
        plans = [p for p in plans if p.recipe_id in only]
    cache = folder / "intros"
    cache.mkdir(exist_ok=True)
    todo = [p for p in plans if args.neu_lesen or not (cache / f"{p.recipe_id}.json").exists()]
    vision = Vision(settings.openai_model)

    def read(plan) -> None:
        result = vision.read_intro(plan.text_images, planning.normal_case(plan.title))
        write_json(cache / f"{plan.recipe_id}.json", result)

    print(f"Lese Einleitungstexte: {len(todo)} von {len(plans)} Rezepten ...")
    with ThreadPoolExecutor(max_workers=4) as pool:
        for i, _ in enumerate(pool.map(read, todo), 1):
            if i % 10 == 0:
                print(f"  {i}/{len(todo)}")
    usage = {"input_tokens": 0, "output_tokens": 0}
    intros = {}
    for plan in plans:
        data = json.loads((cache / f"{plan.recipe_id}.json").read_text())
        intros[plan.recipe_id], _ = descriptions.split_photo_reference((data.get("intro") or "").strip() or None)
        for key, value in data.get("_usage", {}).items():
            usage[key] += value
    print(f"Einleitungstexte gesamt: {_cost(usage)}")
    target = folder / planning.DESCRIPTIONS_FILE
    chosen = planning.load_descriptions(folder)  # schon vorhanden: mit Korrekturen, das schreibt sync
    if target.exists() and not only:
        target = folder / "descriptions.suggested.csv"  # Korrekturen in der vorhandenen Datei nicht überschreiben
    if not only:
        descriptions.write_csv(target, intros)
        print(f"Texte: {target}")
    if chosen:
        intros = {rid: chosen.get(rid) for rid in intros}
    mealie = _mealie(settings) if state else None
    pages = {p.recipe_id: p for p in plans}
    rows = {r["recipe_id"]: r for r in csv.DictReader((folder / "recipes.csv").open(newline="", encoding="utf-8"))}
    items = []
    for rid, intro in intros.items():
        slug = (state or {}).get("recipes", {}).get(rid)
        current = (mealie.recipe(slug).get("description") or "") if slug and mealie.exists(slug) else ""
        items.append(
            {
                "id": rid,
                "title": planning.normal_case(pages[rid].title),
                "page": rows[rid]["page"],
                "pages": [str(i.relative_to(folder)) for i in pages[rid].text_images],
                "current": current,
                "intro": intro,
                "status": descriptions.status(current, intro),
                "similarity": descriptions.similarity(current, intro),
            }
        )
    page = folder / descriptions.PAGE
    hints = descriptions.load_hints(folder / descriptions.HINTS_FILE)
    asked = descriptions.write_page(page, args.album, items, hints)
    counts = {s: sum(1 for i in items if i["status"] == s) for s in descriptions.STATUS_TEXT}
    print(", ".join(f"{s}: {n}" for s, n in counts.items()))
    odd = [i["id"] for i in items if descriptions.foreign_chars(i["intro"])]
    if odd:
        print(f"Fremde Zeichen (Lesefehler?): {', '.join(odd)} - am Foto prüfen, in descriptions.csv korrigieren")
    if asked:
        print(f"{asked} Texte brauchen eine Entscheidung - Prüfseite: {page.resolve()}")
    else:
        print("Keine offene Frage, keine Prüfseite (Texte am Foto prüfen; Fragen in description_hints.csv)")


def _food_review_data(settings: Settings, folder: Path, mealie: Mealie) -> tuple:
    """Neue Lebensmittel (mit Vorschlägen, Claudes Empfehlungen) und Funde für review-foods."""
    state = importer.load_state(folder / "imported.json")
    items = newfoods.collect(mealie, state, newfoods.load_approved(), ingredients.load_food_aliases())
    write_json(folder / "new-foods.json", items)
    proposals = newfoods.propose(items, Vision(settings.openai_model).review_new_foods, folder / "answers")
    proposals = newfoods.with_food_hints(proposals, folder / newfoods.FOOD_HINTS_FILE)
    result = audit.run(mealie, settings.mealie_url, folder / "imported.json", folder)
    findings = [
        {
            "recipe": r["id"],
            "name": r["name"],
            "line": f["line"],
            "now": " + ".join(f["rows"]),
            "parts": f.get("parts", []),
            "problems": f["problems"],
        }
        for r in result["recipes"]
        for f in r["findings"]
    ]
    hints = newfoods.load_finding_hints(folder / newfoods.FINDING_HINTS_FILE)
    return items, proposals, findings, hints


def cmd_review_foods(settings: Settings, args) -> None:
    folder = _album_dir(settings, args.album)
    mealie = _mealie(settings)
    if args.apply == newfoods.RECOMMENDED:
        items, proposals, findings, hints = _food_review_data(settings, folder, mealie)
        cases = newfoods.open_cases(items, proposals, findings, hints)
        if cases:
            raise SystemExit(f"{len(cases)} Fälle ohne geprüfte Empfehlung ({', '.join(cases[:5])} …) - erst Prüfseite")
        _apply_food_decisions(settings, folder, mealie, newfoods.recommended_rows(items, proposals, findings, hints))
        return
    if args.apply:
        with open(args.apply, newline="", encoding="utf-8") as f:
            _apply_food_decisions(settings, folder, mealie, list(csv.DictReader(f)))
        return
    items, proposals, findings, hints = _food_review_data(settings, folder, mealie)
    all_foods = sorted({f["name"].strip() for f in mealie.organizers("foods") if f["name"].strip()}, key=str.casefold)
    asked = newfoods.write_review(items, proposals, all_foods, args.album, folder / REVIEW_PAGE, findings, hints)
    mapped = sum(p["action"] == "map" for p in proposals.values())
    print(f"{len(findings)} Zeilen mit Funden")
    print(f"{len(items)} neue Lebensmittel offen, Vorschlag: {mapped} zuordnen, {len(items) - mapped} behalten")
    if asked:
        print(f"{asked} Fälle brauchen eine Entscheidung - Prüfseite: {(folder / REVIEW_PAGE).resolve()}")
    else:
        print(
            "Keine Entscheidung nötig (alles hat eine geprüfte Empfehlung), keine Prüfseite. Übernehmen mit:\n"
            f'  kochbuch review-foods "{args.album}" --apply {newfoods.RECOMMENDED}'
        )


def _apply_food_decisions(settings: Settings, folder: Path, mealie: Mealie, rows: list[dict]) -> None:
    names = {name_key(f["name"]) for f in mealie.organizers("foods")}
    new_foods = folder / "new-foods.json"
    plurals = (
        {name_key(f["name"]): f.get("plural") or "" for f in json.loads(new_foods.read_text())}
        if new_foods.exists()
        else {}
    )
    kept, mapped, renamed = newfoods.apply(rows, names, plurals=plurals)
    fixed = newfoods.apply_line_fixes(rows, folder / importer.LINE_FIXES_FILE)
    print(f"Behalten ({len(kept)}): {', '.join(kept) or '-'}")
    print(f"Zugeordnet ({len(mapped)}, food_aliases.csv): {', '.join(mapped) or '-'}")
    print(f"Name korrigiert ({len(renamed)}, food_aliases.csv): {', '.join(renamed) or '-'}")
    mapped = mapped + renamed
    print(f"Zeilen korrigiert (line_fixes.csv) in: {', '.join(fixed) or '-'}")
    items_file = folder / "new-foods.json"
    items = read_json(items_file, [])
    redo = sorted({x["recipe"] for i in items if i["name"] in mapped for x in i["lines"]} | set(fixed))
    if redo:
        print(f"Zutaten neu zerlegen: {','.join(redo)}")
        _refresh(settings, folder, set(redo), dry_run=False)


def cmd_review_names(settings: Settings, args) -> None:
    mealie = _mealie(settings)
    folder = settings.data_dir / "stammdaten"
    folder.mkdir(parents=True, exist_ok=True)
    print("Lese Lebensmittel, Einheiten und alle Rezepte ...")
    inv = stammdaten.inventory(mealie)
    write_json(folder / "inventory.json", inv)
    vision = Vision(settings.openai_model)
    proposals, groups = {}, {}
    for kind in ("foods", "units"):
        print(f"Prüfe {len(inv[kind])} {'Lebensmittel' if kind == 'foods' else 'Einheiten'} ...")
        found = stammdaten.propose(inv[kind], kind, vision.review_names, folder / "answers")
        trimmed = {t["id"]: t for t in stammdaten.trims(inv[kind])}
        proposals[kind] = [p for p in found if p["id"] not in trimmed] + list(trimmed.values())
        groups[kind] = stammdaten.duplicates(inv[kind])
    write_json(folder / "proposals.json", proposals)
    stammdaten.write_review(proposals, groups, folder / "review.html")
    usage = {"input_tokens": 0, "output_tokens": 0}
    for f in (folder / "answers").glob("*.json"):
        for key, value in json.loads(f.read_text()).get("_usage", {}).items():
            usage[key] += value
    for kind in ("foods", "units"):
        counts = {}
        for p in proposals[kind]:
            counts[p["category"]] = counts.get(p["category"], 0) + 1
        print(f"{kind}: {counts}, gleichnamige Gruppen: {len(groups[kind])}")
    print(f"Kosten gesamt: {_cost(usage)}")
    print(f"Prüfseite: {folder / 'review.html'}")


def cmd_fix_names(settings: Settings, args) -> None:
    mealie = _mealie(settings)
    if args.add:
        added = names.add_fixes(Path(args.add))
        print(f"{added} neue Zeilen in name_fixes.csv übernommen")
    backup = settings.data_dir / "name-fixes-backup.json"
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    log = (names.undo if args.undo else names.apply)(mealie, backup, args.dry_run)
    print("\n".join(log) or "Alles schon korrekt")
    if args.dry_run:
        print("(Probelauf, nichts geändert)")
    elif not args.undo:
        print(f"Alte Werte gesichert in {backup} - zurücknehmen mit: fix-names --undo")


def cmd_merge(settings: Settings, args) -> None:
    mealie = _mealie(settings)
    log_file = settings.data_dir / "stammdaten" / "merge-log.json"
    log_file.parent.mkdir(parents=True, exist_ok=True)
    started = datetime.now().isoformat(timespec="seconds")
    done = merge.run(mealie, log_file, args.dry_run)
    print("\n".join(done) or "Nichts zusammenzuführen")
    if args.dry_run:
        print("(Probelauf, nichts geändert)")
        return
    if not done:
        return  # nichts geändert, also nichts zu prüfen
    problems = merge.verify(mealie, log_file, since=started)
    print("\n".join(problems) if problems else f"Geprüft: alle Zeilen beim Ziel. Notiert in {log_file}")


JUNK_UNITS = {"kleine", "g slices", "einige Blättchen", "einige Halme"}


def cmd_reparse(settings: Settings, args) -> None:
    mealie = _mealie(settings)
    mealie.noun_forms = names.NounForms(Vision(settings.openai_model).noun_forms, settings.data_dir / "noun-forms.json")
    folder = settings.data_dir / "stammdaten"
    plan_file = folder / "reparse-plan.json"
    if args.apply:
        keys = {k.strip() for k in Path(args.apply).read_text().splitlines() if k.strip()}
        changes = [c for c in json.loads(plan_file.read_text()) if f"{c['recipe']}#{c['index']}" in keys]
        print(f"{len(changes)} freigegebene Zeilen")
        proposals = json.loads((folder / "proposals.json").read_text())["foods"]
        bad = {p["id"] for p in proposals if p["category"] == "problem"}
        bad |= {u["id"] for u in mealie.organizers("units") if u["name"] in JUNK_UNITS}
        print("\n".join(reparse.apply(mealie, changes, folder / "reparse-log.json", bad)))
        for label, items in (("Lebensmittel", mealie.created_foods), ("Einheiten", mealie.created_units)):
            if items:
                print(f"Neu angelegte {label} ({len(items)}): {', '.join(i['name'] for i in items)}")
        return
    proposals = json.loads((folder / "proposals.json").read_text())["foods"]
    bad_foods = {p["id"] for p in proposals if p["category"] == "problem"}
    bad_units = {u["id"] for u in mealie.organizers("units") if u["name"] in JUNK_UNITS}
    changes = reparse.plan(mealie, bad_foods, bad_units)
    write_json(plan_file, changes)
    reparse.write_review(changes, folder / "reparse-review.html")
    created = sorted({n for c in changes for _, n in c["new_items"]})
    print(f"{len(changes)} Zeilen in {len({c['recipe'] for c in changes})} Rezepten; neu anzulegen: {len(created)}")
    print(f"Prüfseite: {folder / 'reparse-review.html'}")


def cmd_check_units(settings: Settings, args) -> None:
    mealie = _mealie(settings)
    missing, without_plural = units.check(mealie, units.load_units())
    print(f"Fehlende Einheiten ({len(missing)}): {', '.join(u['name'] for u in missing) or '-'}")
    print(f"Ohne Plural ({len(without_plural)}): {', '.join(f['name'] for f, _ in without_plural) or '-'}")
    if args.apply:
        print("\n".join(units.apply(mealie, missing, without_plural)) or "nichts zu tun")
    elif missing or without_plural:
        print("(nichts geändert - anlegen mit --apply)")


def cmd_run(settings: Settings, args) -> None:
    cmd_fetch(settings, args)
    cmd_analyze(settings, args)
    cmd_group(settings, args)


def main() -> None:
    parser = argparse.ArgumentParser(prog="kochbuch", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("albums", help="Immich-Alben auflisten")
    for name, help_text in [
        ("fetch", "Vorschaubilder eines Albums laden"),
        ("analyze", "Seiten mit dem Bildmodell einordnen (kostet)"),
        ("group", "Rezepte bilden, Fotos zuordnen, Prüfseite schreiben"),
        ("run", "fetch + analyze + group"),
    ]:
        p = sub.add_parser(name, help=help_text)
        p.add_argument("album", help="Albumname in Immich, z. B. 'Kochbuch: Pilot'")
        if name in ("analyze", "run"):
            p.add_argument("--limit", type=int, help="höchstens so viele neue Fotos analysieren")
        if name in ("group", "run"):
            p.add_argument(
                "--portionen",
                type=float,
                help="Standard des Buchs (wird in book.json gemerkt; Notizen-Prüfung und import nutzen ihn)",
            )
            p.add_argument(
                "--vorschlag-uebernehmen",
                action="store_true",
                help="Änderungen des neuen Vorschlags in recipes.csv übernehmen, wo nichts von Hand geändert ist",
            )
    p = sub.add_parser("review-freigabe", help="Klick-Entscheidungen aus review.html in recipes.csv übernehmen")
    p.add_argument("album", help="Albumname in Immich, z. B. 'Kochbuch: Pilot'")
    p.add_argument("datei", type=Path, help="heruntergeladene review-freigabe.csv")
    p = sub.add_parser("freigabe", help="heruntergeladene Freigabe einer Prüfseite übernehmen (Seite am Dateinamen)")
    p.add_argument("album", help="Albumname in Immich, z. B. 'Kochbuch: Pilot'")
    p.add_argument("datei", type=Path, nargs="?", help="Freigabedatei; ohne Angabe die jüngste im Downloadordner")
    p = sub.add_parser("import", help="Rezepte aus recipes.csv nach Mealie importieren (kostet)")
    p.add_argument("album", help="Albumname in Immich, z. B. 'Kochbuch: Pilot'")
    p.add_argument("--dry-run", action="store_true", help="nur anzeigen, was angelegt würde")
    p.add_argument("--only", help="nur diese Rezepte, z. B. R013,R002")
    p.add_argument("--limit", type=int, help="höchstens so viele Rezepte")
    p.add_argument(
        "--batch", help="zusätzliches Schlagwort 'Batch <wert>', z. B. --batch 3 (mit --batch-size: erste Nummer)"
    )
    p.add_argument("--batch-size", type=int, help="alle Rezepte in Batches dieser Größe nacheinander, z. B. 25")
    p.add_argument(
        "--halt",
        type=int,
        help="mit --batch-size: anhalten, wenn ein Batch mehr Rezepte mit Funden hat (Standard: ein "
        "Viertel des Batches, mindestens 3; nach dem letzten Batch nie)",
    )
    p.add_argument(
        "--portionen",
        type=float,
        help="Standard des Buchs für Rezepte ohne eigene Angabe (Seite bzw. Spalte servings in recipes.csv)",
    )
    p = sub.add_parser("audit", help="Zutaten importierter Rezepte prüfen, Prüfseite zutaten.html schreiben")
    p.add_argument("album", help="Albumname in Immich, z. B. 'Kochbuch: Pilot'")
    p.add_argument("--only", help="nur diese Rezepte, z. B. R013,R002")
    p = sub.add_parser("rollback", help="importierte Rezepte dieses Albums wieder aus Mealie löschen")
    p.add_argument("album", help="Albumname in Immich, z. B. 'Kochbuch: Pilot'")
    p.add_argument("--dry-run", action="store_true", help="nur anzeigen, was gelöscht würde")
    p.add_argument("--only", help="nur diese Rezepte, z. B. R013,R002")
    p.add_argument("--force", action="store_true", help="auch geprüfte Rezepte (ohne Tag 'ungeprüft') löschen")
    p = sub.add_parser(
        "refresh", help="Zutaten importierter Rezepte neu zerlegen (nach Freigabe, line_fixes.csv), ohne Neuanlegen"
    )
    p.add_argument("album", help="Albumname in Immich, z. B. 'Kochbuch: Pilot'")
    p.add_argument("--only", help="nur diese Rezepte, z. B. R013,R002")
    p.add_argument("--dry-run", action="store_true", help="nur anzeigen, was sich ändern würde (legt nichts an)")
    p.add_argument("--force", action="store_true", help="auch geprüfte Rezepte (ohne 'ungeprüft'), nur mit --only")
    p.add_argument(
        "--neu-fragen",
        action="store_true",
        help="Parser neu fragen statt gespeicherter Antwort (z. B. nach neuer Einheit)",
    )
    p = sub.add_parser(
        "zutaten-lesen",
        help="gedruckte Zutatenliste selbst lesen (kostet wenig) und statt Mealies Lesung zerlegen",
    )
    p.add_argument("album", help="Albumname in Immich, z. B. 'Kochbuch: Pilot'")
    p.add_argument("--only", required=True, help="diese Rezepte, z. B. R088,R116")
    p.add_argument("--dry-run", action="store_true", help="nur anzeigen, was sich ändern würde (legt nichts an)")
    p.add_argument("--neu-lesen", action="store_true", help="Liste neu lesen statt gespeicherter Lesung")
    p = sub.add_parser(
        "sync",
        help="Notizen, Portionen, Buchdaten (und mit --foto das Bild) in importierte Rezepte nachtragen",
    )
    p.add_argument("album", help="Albumname in Immich, z. B. 'Kochbuch: Pilot'")
    p.add_argument("--only", help="nur diese Rezepte, z. B. R013,R002")
    p.add_argument("--dry-run", action="store_true", help="nur anzeigen, was sich ändern würde")
    p.add_argument("--foto", action="store_true", help="auch das Bild neu setzen (nur mit --only)")
    p.add_argument("--force", action="store_true", help="auch geprüfte Rezepte (ohne Tag 'ungeprüft') ändern")
    p.add_argument(
        "--nur-buchdaten",
        "--nur-kapitel",
        dest="nur_buchdaten",
        action="store_true",
        help="nur Kapitel (chapters.csv), Autor (authors.txt) und Beschreibung (descriptions.csv) abgleichen, "
        "auch bei geprüften Rezepten; bei Dubletten nur die Tags",
    )
    p.add_argument(
        "--portionen",
        type=float,
        help="Standard des Buchs wie beim Import; ohne: nur Portionen aus der Spalte servings bzw. der Seite",
    )
    p = sub.add_parser(
        "descriptions", help="Einleitungstexte der Rezepte lesen (kostet), descriptions.csv + Prüfseite schreiben"
    )
    p.add_argument("album", help="Albumname in Immich, z. B. 'Kochbuch: Pilot'")
    p.add_argument("--only", help="nur diese Rezepte, z. B. R013,R002 (nur Prüfseite, CSV bleibt)")
    p.add_argument("--neu-lesen", action="store_true", help="auch schon gelesene Texte neu lesen lassen")
    p = sub.add_parser(
        "ergibt", help="Ergibt-Zeilen („Ergibt 15 Cookies“) der Rezepte ohne Personenzahl lesen (kostet wenig)"
    )
    p.add_argument("album", help="Albumname in Immich, z. B. 'Kochbuch: Pilot'")
    p.add_argument("--neu-lesen", action="store_true", help="auch schon gelesene Zeilen neu lesen lassen")
    p = sub.add_parser(
        "freigeben", help="nach der Stichprobe: Tags 'ungeprüft' und 'Batch N' von allen Rezepten des Buchs nehmen"
    )
    p.add_argument("album", help="Albumname in Immich, z. B. 'Kochbuch: Pilot'")
    p.add_argument("--dry-run", action="store_true", help="nur anzeigen, was sich ändern würde")
    p = sub.add_parser("quelle-web", help="Schlagwort 'Quelle: Web' an Rezepte ohne Buch mit Quell-Link hängen")
    p.add_argument("--dry-run", action="store_true", help="nur anzeigen, was sich ändern würde")
    p = sub.add_parser("dubletten", help="Buchrezepte suchen, die es schon in Mealie gibt (nur lesen)")
    p.add_argument("album", help="Albumname in Immich, z. B. 'Kochbuch: Pilot'")
    p.add_argument("--only", help="nur diese Rezepte, z. B. R013,R002")
    p = sub.add_parser(
        "dublette", help="Dublette Buch/Webseite: Buchfassung behalten, Web-Fassung übernehmen und löschen"
    )
    p.add_argument("album", help="Albumname in Immich, z. B. 'Kochbuch: Pilot'")
    p.add_argument("rezept", help="Rezeptnummer im Buch, z. B. R170")
    p.add_argument("ziel", help="Slug der Web-Fassung, die ersetzt wird")
    p.add_argument("--portionen", type=float, help="wie beim Import")
    p.add_argument("--dry-run", action="store_true", help="nur anzeigen, was sich ändern würde")
    p = sub.add_parser("check-units", help="typische Kochbuch-Einheiten (units.csv) gegen Mealie prüfen")
    p.add_argument("--apply", action="store_true", help="fehlende Einheiten anlegen, fehlende Plurale setzen")
    p = sub.add_parser("fix-names", help="freigegebene Namen/Pluralnamen in Mealie korrigieren (name_fixes.csv)")
    p.add_argument("--dry-run", action="store_true", help="nur anzeigen, was geändert würde")
    p.add_argument("--undo", action="store_true", help="gesicherte alte Werte wiederherstellen")
    p.add_argument("--add", help="freigegebene Zeilen (CSV von der Stammdaten-Prüfseite) erst übernehmen")
    p = sub.add_parser("merge", help="freigegebene Dubletten zusammenführen (merges.csv, vorher Backup!)")
    p.add_argument("--dry-run", action="store_true", help="nur anzeigen, was zusammengeführt würde")
    p = sub.add_parser("reparse", help="alte Rezeptzeilen mit kaputtem Lebensmittel neu zerlegen (erst Plan)")
    p.add_argument("--apply", help="freigegebene Zeilen (Datei von der Prüfseite) schreiben")
    p = sub.add_parser(
        "review-foods", help="Prüfseite: Zutaten mit Funden und neue Lebensmittel freigeben (kostet wenig)"
    )
    p.add_argument("album", help="Albumname in Immich, z. B. 'Kochbuch: Pilot'")
    p.add_argument(
        "--apply",
        help="Freigabe (CSV von der Prüfseite) übernehmen, oder 'empfehlungen': Claudes Empfehlungen ohne Seite",
    )
    sub.add_parser("review-names", help="Lebensmittel/Einheiten prüfen lassen, Prüfseite schreiben (kostet wenig)")
    args = parser.parse_args()
    settings = load_settings()
    activity.start(
        settings.data_dir / "activity.json", " ".join(filter(None, [args.command, getattr(args, "album", "")]))
    )
    commands = {
        "albums": cmd_albums,
        "fetch": cmd_fetch,
        "analyze": cmd_analyze,
        "group": cmd_group,
        "review-freigabe": cmd_review_decisions,
        "freigabe": cmd_freigabe,
        "run": cmd_run,
        "import": cmd_import,
        "rollback": cmd_rollback,
        "refresh": cmd_refresh,
        "zutaten-lesen": cmd_read_ingredients,
        "sync": cmd_sync,
        "descriptions": cmd_descriptions,
        "ergibt": cmd_yields,
        "freigeben": cmd_mark_checked,
        "dublette": cmd_merge_duplicate,
        "dubletten": cmd_duplicates,
        "quelle-web": cmd_web_source,
        "check-units": cmd_check_units,
        "audit": cmd_audit,
        "fix-names": cmd_fix_names,
        "review-names": cmd_review_names,
        "review-foods": cmd_review_foods,
        "merge": cmd_merge,
        "reparse": cmd_reparse,
    }
    commands[args.command](settings, args)
