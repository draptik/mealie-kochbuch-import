"""Schreibt die Prüfseite (review.html) und die bearbeitbare Zuordnungsliste (recipes.csv)."""

import csv
import html
import re
from pathlib import Path

from PIL import Image

from . import pruefseite
from .group import Page, Recipe, Result
from .planning import SKIP_STATUS, parse_notes

CSV_FIELDS = [
    "recipe_id",
    "title",
    "page",
    "servings",  # gedruckte Portionen; leer = Standard des Buchs (kochbuch import --portionen)
    "text_pages",
    "photo_page",
    "number",  # gedruckte Nummer auf einer Sammelseite ("2. Tomate-Mozzarella")
    "dish",  # eigener Teller auf der Bildseite (Position in dishes der Analyse, ab 1); leer = ganzes Gericht
    "status",
    "reasons",
    "verdict",
    "notes",
]

# Anzeige der Notiz-Arten; in recipes.csv als Präfix "Zutaten: ..." (wieder einlesbar)
NOTE_KINDS = {"rating": "Bewertung", "ingredients": "Zutaten", "steps": "Zubereitung", "other": "Notiz"}

# Anzeige von Recipe.photo_method auf der Prüfseite
PHOTO_METHODS = {
    "same_page": "gleiche Seite",
    "title": "Titel",
    "description": "Bildbeschreibung",
    "model": "Bildmodell",
    "manual": "Hand",
}


def _note_line(note: dict) -> str:
    person = f" ({note['person']})" if note.get("person") else ""
    return f"{NOTE_KINDS.get(note['kind'], 'Notiz')}{person}: {note['text']}"


def _ranges(numbers: list[int]) -> str:
    """[34, 35, 40] -> "34–35, 40"."""
    parts, start = [], None
    for i, n in enumerate(numbers):
        start = n if start is None else start
        if i + 1 == len(numbers) or numbers[i + 1] != n + 1:
            parts.append(str(n) if n == start else f"{start}–{n}")
            start = None
    return ", ".join(parts)


NOTE_LABELS = {label: kind for kind, label in NOTE_KINDS.items()}


def _parse_note(text: str) -> dict:
    """Umkehrung von _note_line: "Zutaten (P): halbe Menge" -> {"kind", "person", "text"}."""
    head, sep, body = text.partition(": ")
    label, _, person = head.partition(" (")
    if not sep or label not in NOTE_LABELS:
        return {"text": text, "kind": "other", "verdict": None, "person": None}
    return {"text": body, "kind": NOTE_LABELS[label], "verdict": None, "person": person.rstrip(")") or None}


def apply_corrections(result: Result, csv_path: Path, pages: dict[str, Page]) -> list[str]:
    """Übernimmt Handkorrekturen aus recipes.csv in die Anzeige; gibt Warnungen zurück.

    Nur für die Prüfseite: groups.json und recipes.suggested.csv bleiben der reine Vorschlag.
    """
    rows = {row["recipe_id"]: row for row in csv.DictReader(csv_path.open(newline=""))}
    warnings = []
    for r in result.recipes:
        row = rows.get(r.id)
        if row is None:
            continue
        if row["title"] != r.title:
            if not set(row["text_pages"].split()) & set(r.text_pages):
                warnings.append(
                    f"{r.id}: Titel in recipes.csv ({row['title']!r}) passt nicht, Korrektur nicht angezeigt"
                )
                continue
            r.title = row["title"]  # von Hand umbenannt (gleiche Seiten)
        r.text_pages = row["text_pages"].split() or r.text_pages
        photo = row["photo_page"] or None
        if photo != r.photo_page:
            if photo is not None and photo not in pages:
                warnings.append(f"{r.id}: Foto {photo} gibt es nicht, Korrektur nicht angezeigt")
            else:
                r.photo_page, r.photo_method, r.photo_page_number, r.crop = photo, photo and "manual", None, None
        dish = int(row["dish"]) if (row.get("dish") or "").strip() else None
        if dish != r.dish:  # anderer Teller: Zuschnitt entsteht erst beim Import neu
            r.dish, r.crop = dish, None
        number = (row.get("number") or "").strip()
        r.number = int(number) if number else None
        r.status = row["status"] or r.status
        r.reasons = [x.strip() for x in row["reasons"].split("; ") if x.strip()]
        r.verdict = row["verdict"] or None
        r.servings = int(row["servings"]) if row["servings"].strip() else None
        r.notes = [_parse_note(x.strip()) for x in row["notes"].split(" | ") if x.strip()]
    # von Hand zugeordnete Fotos sind nicht mehr "ohne Rezept"
    used = {r.photo_page for r in result.recipes if r.photo_page}
    result.unassigned_photos = [u for u in result.unassigned_photos if u["page"] not in used]
    return warnings


DECISIONS_FILE = "review-freigabe.csv"
PHOTO_TYPES = ("dish_photo", "recipe_with_photo")
NEARBY = 3  # Bildseiten so viele Aufnahmen vor/nach der Rezeptseite stehen zur Wahl

REVIEW_COLUMNS = ["recipe_id", "status", "photo_page", "dish"]

REVIEW_STYLE = """
.pick .dishview { display:block; width:96px; background-repeat:no-repeat; border-radius:4px; }
"""

# Anderes Foto oder anderer Teller heißt: das Rezept wird übernommen
REVIEW_SCRIPT = """
window.pruefseite = {
  onChange(field, v) {
    if (field === 'photo_page') { v.dish = ''; v.status = 'ok'; }
    if (field === 'dish') v.status = 'ok';
    return v;
  },
};
"""


def _photo_size(page: Page, folder: Path) -> tuple[int, int]:
    try:
        with Image.open(folder / page.preview) as image:
            return image.size
    except OSError:
        return 3, 4


def _dish_view(page: Page, box: dict, size: tuple[int, int]) -> str:
    """Ausschnitt eines Tellers per CSS aus dem Vorschaubild - ohne Zuschnitt-Datei."""
    w = max(min(box["x1"], 1) - max(box["x0"], 0), 0.05)
    h = max(min(box["y1"], 1) - max(box["y0"], 0), 0.05)
    x = 0 if w >= 1 else max(box["x0"], 0) / (1 - w) * 100
    y = 0 if h >= 1 else max(box["y0"], 0) / (1 - h) * 100
    ratio = (w * size[0]) / (h * size[1])
    return (
        f"<span class='dishview' style=\"aspect-ratio:{ratio:.3f};background-image:url('{html.escape(page.preview)}');"
        f'background-size:{100 / w:.1f}% {100 / h:.1f}%;background-position:{x:.1f}% {y:.1f}%"></span>'
    )


def _photo_picks(r: Recipe, pages: dict[str, Page], folder: Path) -> str:
    """Breite Auswahl unter der Karte: Bildseite (Nachbarn der Rezeptseite) und eigener Teller."""
    esc = pruefseite.esc
    anchor = r.time_index
    nearby = sorted(
        (p for p in pages.values() if p.type in PHOTO_TYPES and abs(p.index - anchor) <= NEARBY),
        key=lambda p: p.index,
    )
    if r.photo_page and r.photo_page in pages and pages[r.photo_page] not in nearby:
        nearby.append(pages[r.photo_page])

    def tag(on: bool) -> str:
        return "<span class='tag'>Empfehlung</span>" if on else ""

    photos = [f"<button data-field='photo_page' data-value=''>kein Foto{tag(not r.photo_page)}</button>"]
    dishes = []
    for p in nearby:
        photos.append(
            f"<button data-field='photo_page' data-value='{p.label}'><img loading='lazy' src='{esc(p.preview)}' alt=''>"
            f"{p.label}{tag(p.label == r.photo_page)}</button>"
        )
        boxes = [d for d in p.analysis.get("dishes") or [] if d.get("bbox")]
        if len(boxes) >= 2:
            size = _photo_size(p, folder)
            mine = r.dish if p.label == r.photo_page else None
            buttons = "".join(
                f"<button data-field='dish' data-value='{i}'>{_dish_view(p, d['bbox'], size)}"
                f"{f'Nr. {d["number"]}' if d.get('number') is not None else f'Teller {i}'}{tag(i == mine)}</button>"
                for i, d in enumerate(p.analysis["dishes"], 1)
                if d.get("bbox")
            )
            dishes.append(
                f"<div class='pick' data-show-when='photo_page={p.label}'><span class='label'>Teller:</span>"
                f"<button data-field='dish' data-value=''>ganzes Foto{tag(p.label == r.photo_page and not mine)}</button>"
                f"{buttons}</div>"
            )
    return f"<div class='pick'><span class='label'>Foto:</span>{''.join(photos)}</div>{''.join(dishes)}"


def apply_decisions(csv_path: Path, decisions: Path) -> list[str]:
    """Entscheidungen der Prüfseite (review-freigabe.csv) in recipes.csv übernehmen."""
    with csv_path.open(newline="") as f:
        reader = csv.DictReader(f)
        fields, rows = reader.fieldnames, list(reader)
    by_id = {r["recipe_id"]: r for r in rows}
    log = []
    with decisions.open(newline="") as f:
        for d in csv.DictReader(f):
            row = by_id.get(d["recipe_id"])
            if row is None:
                log.append(f"{d['recipe_id']}: nicht in recipes.csv - übersprungen")
                continue
            changes = []
            if d["status"] == SKIP_STATUS:
                if row["status"] != SKIP_STATUS:
                    changes.append("auslassen")
                row["status"] = SKIP_STATUS
            else:
                if (d["photo_page"], d["dish"]) != (row["photo_page"], row.get("dish") or ""):
                    changes.append(
                        f"Foto {d['photo_page'] or 'keins'}" + (f", Teller {d['dish']}" if d["dish"] else "")
                    )
                row["photo_page"], row["dish"], row["status"] = d["photo_page"], d["dish"], "ok"
            if changes:
                row["reasons"] = "; ".join(x for x in [row["reasons"], "Prüfseite: " + ", ".join(changes)] if x)
            log.append(f"{d['recipe_id']} {row['title']}: {', '.join(changes) or 'passt'}")
    with csv_path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return log


EXAMPLES = 6  # so viele unauffällige Rezepte zeigt die Seite zur Kontrolle


def _examples(recipes: list[Recipe], count: int = EXAMPLES) -> list[Recipe]:
    """Unauffällige Rezepte zur Kontrolle, möglichst verschiedene Fälle: Sammelseite (Nummer),
    eigener Teller, Foto auf derselben Seite, Bildseite per Titel/Modell, ohne Foto."""

    def kind(r: Recipe) -> tuple:
        return (r.number is not None, r.dish is not None, r.photo_method, r.photo_page is None)

    calm = [r for r in recipes if r.status not in ("check", SKIP_STATUS)]
    picked, seen = [], set()
    for r in calm:
        if kind(r) not in seen:
            seen.add(kind(r))
            picked.append(r)
    step = max(len(calm) // count, 1)  # Rest gleichmäßig übers Buch verteilt
    for r in calm[::step]:
        if len(picked) >= count:
            break
        if r not in picked:
            picked.append(r)
    return sorted(picked[:count], key=lambda r: (r.page_number is None, r.page_number or 0, r.time_index))


def _photo_text(r: Recipe) -> str:
    if r.photo_page is None:
        return "kein Foto"
    how = PHOTO_METHODS.get(r.photo_method, r.photo_method)
    dish = f", Teller {r.dish}" if r.dish else ""
    return f"Foto {r.photo_page}{dish} ({how})"


def _example_card(r: Recipe, pages: dict[str, Page]) -> str:
    esc = pruefseite.esc
    img = r.crop or (pages[r.photo_page].preview if r.photo_page in pages else pages[r.text_pages[0]].preview)
    number = f"Nr. {r.number} · " if r.number is not None else ""
    return pruefseite.example_card(
        f"<b>{esc(r.title)}</b><br>{number}S. {r.page_number if r.page_number is not None else '?'} · "
        f"{esc(_photo_text(r))}",
        img,
    )


def _decision_card(r: Recipe, pages: dict[str, Page], folder: Path) -> str:
    advice = [x.removeprefix("Empfehlung: ") for x in r.reasons if x.startswith("Empfehlung: ")]
    questions = [x for x in r.reasons if not x.startswith("Empfehlung: ")]
    labels = list(r.text_pages)
    if r.photo_page and r.photo_page not in labels:
        labels.append(r.photo_page)
    figures = [pruefseite.figure(pages[x].preview, _caption(pages[x])) for x in labels if x in pages]
    if r.crop and r.photo_page in pages:
        figures.append(pruefseite.figure(r.crop, f"Zuschnitt aus {r.photo_page}", "photo"))
    status = SKIP_STATUS if r.status == SKIP_STATUS else "ok"
    choices = [("ok", "Passt – so übernehmen"), (SKIP_STATUS, "Auslassen – nicht importieren")]
    return pruefseite.decision_card(
        key=r.id,
        fixed={"recipe_id": r.id},
        default={"status": status, "photo_page": r.photo_page or "", "dish": str(r.dish or "")},
        head=pruefseite.card_head(
            r.id, r.title, f"S. {r.page_number}" if r.page_number is not None else "ohne Seitenzahl"
        ),
        body="".join(pruefseite.question(q) for q in questions)
        + "".join(pruefseite.advice(a) for a in advice)
        + pruefseite.options("status", choices, status),
        figures="".join(figures),
        below=_photo_picks(r, pages, folder),
    )


def _caption(page: Page) -> str:
    return page.label + (f" · S. {page.number}" if page.number is not None else "")


def write_html(result: Result, pages: dict[str, Page], album: str, target: Path) -> int:
    """Prüfseite: oben nur, was eine Entscheidung braucht (mit vorausgewählter Empfehlung), darunter
    wenige Beispiele zur Kontrolle, alles andere eingeklappt (Nutzerwunsch 03.12.2026). Ohne
    Entscheidung keine Seite (eine alte wird entfernt). Gibt die Zahl der Entscheidungen zurück."""
    esc = pruefseite.esc
    recipes = sorted(result.recipes, key=lambda r: (r.page_number is None, r.page_number or 0, r.time_index))
    decisions = [r for r in recipes if r.status == "check"]
    if not decisions:
        target.unlink(missing_ok=True)
        return 0
    parts = [
        pruefseite.page_head(
            "Zuordnung prüfen",
            kind="review",
            album=album,
            file=DECISIONS_FILE,
            columns=REVIEW_COLUMNS,
            extra_style=REVIEW_STYLE,
        ),
        pruefseite.status_box(len(decisions), "Rezept", "Rezepte"),
        pruefseite.heading("Deine Entscheidung", f"({len(decisions)})"),
    ]
    parts += [_decision_card(r, pages, target.parent) for r in decisions]
    parts.append(pruefseite.examples([_example_card(r, pages) for r in _examples(recipes)]))
    rows = "".join(
        f"<tr><td>{r.id}</td><td>{esc(r.title)}</td><td>S. {r.page_number if r.page_number is not None else '?'}</td>"
        f"<td>{esc(_photo_text(r)) if r.status != SKIP_STATUS else 'ausgelassen'}</td></tr>"
        for r in recipes
    )
    extra = []
    if result.unassigned_photos:
        extra.append(
            "<h3>Fotos ohne Rezept</h3><div class='figures'>"
            + "".join(
                pruefseite.figure(pages[u["page"]].preview, _caption(pages[u["page"]]))
                for u in result.unassigned_photos
                if u["page"] in pages
            )
            + "</div>"
        )
    if result.other_pages:
        extra.append(
            "<h3>Keine Rezeptseiten</h3><div class='figures'>"
            + "".join(pruefseite.figure(pages[x].preview, _caption(pages[x])) for x in result.other_pages if x in pages)
            + "</div>"
        )
    parts.append(
        pruefseite.rest(
            f"Alle {len(recipes)} Rezepte, Fotos ohne Rezept, fehlende Seiten",
            f"<p class='muted'>Nicht fotografierte Seiten: {_ranges(result.missing_page_numbers) or 'keine'}</p>"
            f"<table class='all'>{rows}</table>{''.join(extra)}",
        )
    )
    parts.append(pruefseite.page_end(DECISIONS_FILE, REVIEW_SCRIPT))
    target.write_text("\n".join(parts))
    return len(decisions)


# Typische Lesefehler bei Handschrift (Buch 2): unleserliche Stellen, Personenzahl (gehört in
# servings), unbekannte Abkürzungen („Hlg.“ statt „Allg.“), Strich vor Symbol als Zahl gelesen.
ILLEGIBLE = re.compile(r"\[(?:unleserlich|illegible)[^\]]*\]", re.IGNORECASE)
PERSONS = re.compile(r"(\d+)\s*(?:Pers\b\.?|Personen|Portionen|Port\.)", re.IGNORECASE)
ABBREVIATION = re.compile(r"(?<![\w.])([A-ZÄÖÜa-zäöü][a-zäöü]{0,4}\.)(?=[\s:]|$)")
KNOWN_ABBREVIATIONS = {
    "evtl.", "vlt.", "vllt.", "ca.", "bzw.", "ggf.", "z.", "b.", "pers.", "msp.", "max.", "min.",
    "st.", "pck.", "pkg.", "s.", "tl.", "el.", "f.", "u.", "usw.", "etc.", "inkl.", "allg.", "std.",
}  # fmt: skip
NUMBER_BEFORE_SYMBOL = re.compile(r"(?<![\w.,])\d+\s*\[[^\]]+\]")


def note_persons(notes: list[dict], servings: float | None) -> list[int]:
    """Personenzahlen in den Notizen, die von den Portionen des Rezepts abweichen."""
    text = " | ".join(n["text"] for n in notes)
    return sorted({int(m.group(1)) for m in PERSONS.finditer(text)} - {servings})


def note_hints(notes: list[dict], servings: float | None) -> list[str]:
    """Hinweise zu den Notizen eines Rezepts, die man vor dem Import am Foto prüfen sollte.
    servings: Portionen des Rezepts (Spalte servings, gedruckt oder Standard des Buchs)."""
    hints = []
    text = " | ".join(n["text"] for n in notes)
    if ILLEGIBLE.search(text):
        hints.append("unleserliche Stelle – am Foto ergänzen")
    for number in note_persons(notes, servings):
        hints.append(f"nennt {number} Personen – Portionen auf {number} setzen?")
    odd = sorted({m.group(1) for m in ABBREVIATION.finditer(text) if m.group(1).casefold() not in KNOWN_ABBREVIATIONS})
    if odd:
        hints.append(f"Abkürzung {', '.join(f'„{a}“' for a in odd)} – richtig gelesen?")
    if NUMBER_BEFORE_SYMBOL.search(text):
        hints.append("Zahl vor einem Symbol – vielleicht nur ein Strich?")
    return hints


NOTES_STYLE = """
.decision textarea { width:100%; min-height:7em; font:inherit; padding:6px 8px; border-radius:6px;
  border:1px solid var(--line); background:var(--bg); color:var(--fg); margin-top:4px; }
.mealie { margin:6px 0 0; } .mealie dt { font-weight:600; margin-top:4px; color:var(--fg); }
.mealie dd { margin:0 0 0 12px; white-space:pre-line; }
"""


NOTES_CHECKED = "Notizen geprüft"  # in reasons: Hinweise zu den Notizen sind erledigt
NOTES_FILE = pruefseite.FILES["notizen"]
NOTES_COLUMNS = ["recipe_id", "servings", "notes"]


def _notes_list(r: Recipe) -> str:
    notes = parse_notes(" | ".join(_note_line(n) for n in r.notes))
    return "".join(f"<dt>{html.escape(n['title'])}</dt><dd>{html.escape(n['text'])}</dd>" for n in notes)


def _note_examples(recipes: list[Recipe], count: int = 5) -> list[Recipe]:
    """Verschiedene Arten: zwei Personen uneins, gut, schlecht, Zutaten-Tipp, Zubereitungs-Tipp."""
    wanted = [
        lambda r: r.verdict == "umstritten",
        lambda r: r.verdict == "nicht unser Geschmack",
        lambda r: r.verdict == "lecker",
        lambda r: any(n["kind"] == "ingredients" for n in r.notes),
        lambda r: any(n["kind"] == "steps" for n in r.notes),
    ]
    picked = []
    for test in wanted:
        hit = next((r for r in recipes if test(r) and r not in picked), None)
        if hit:
            picked.append(hit)
    return picked[:count]


def _number(value: float | None) -> str:
    return "" if value is None else f"{value:g}"


def _note_card(r: Recipe, pages: dict[str, Page], hints: list[str], default_servings: float | None) -> str:
    """Notizen als Textfeld (eine pro Zeile, wie sie nach Mealie gehen), Portionen als Auswahl,
    wenn die Notiz eine andere Personenzahl nennt."""
    esc = pruefseite.esc
    labels = list(dict.fromkeys(r.text_pages + ([r.photo_page] if r.photo_page else [])))
    figures = "".join(pruefseite.figure(pages[x].preview, _caption(pages[x])) for x in labels if x in pages)
    current = r.servings if r.servings is not None else default_servings
    persons = note_persons(r.notes, current)
    servings = _number(r.servings)
    if persons:
        # gedruckte oder eingetragene Portionen haben Vorrang (Notiz meist ein Tipp: „auch für 4“);
        # nur wo bisher der Standard des Buchs gilt, ist die Zahl aus der Notiz die Empfehlung
        if r.servings is None:
            now = f"{current:g} (Standard des Buchs)" if current else "keine Angabe"
            default = str(persons[0])
        else:
            now = f"{r.servings:g} (gedruckt bzw. eingetragen, hat Vorrang)"
            default = servings
        choices = [(str(n), f"Portionen auf {n} setzen") for n in persons] + [(servings, f"So lassen: {now}")]
        servings_block = "<div class='label'>Portionen</div>" + pruefseite.options("servings", choices, default)
    else:
        servings_block, default = "", servings
    text = "\n".join(_note_line(n) for n in r.notes)
    return pruefseite.decision_card(
        key=r.id,
        fixed={"recipe_id": r.id},
        default={"servings": default, "notes": text},
        head=pruefseite.card_head(r.id, r.title, f"S. {r.page_number if r.page_number is not None else '?'}"),
        body="".join(pruefseite.question(h) for h in hints)
        + servings_block
        + "<div class='label'>Notizen, eine pro Zeile – so kommen sie nach Mealie. Am Foto prüfen, "
        "falsch Gelesenes direkt korrigieren:</div>"
        + f"<textarea data-field='notes' rows='{max(len(r.notes) + 1, 3)}'>{esc(text)}</textarea>",
        figures=figures,
    )


def write_notes_html(
    result: Result, pages: dict[str, Page], album: str, target: Path, default_servings: float | None = None
) -> int:
    """Notizen-Prüfseite (Bausteine aus pruefseite): oben nur Notizen mit offenem Hinweis, mit
    Portionen-Auswahl und korrigierbarem Text, dann wenige Beispiele, alles andere eingeklappt.
    default_servings: Standard des Buchs (kein Fehlalarm, wenn die Notiz ihn nennt). Gibt die
    Zahl der offenen Hinweise zurück."""
    esc = pruefseite.esc
    recipes = sorted(
        (r for r in result.recipes if r.notes and r.status != SKIP_STATUS),
        key=lambda r: (r.page_number is None, r.page_number or 0, r.time_index),
    )
    open_hints = {
        r.id: note_hints(r.notes, r.servings if r.servings is not None else default_servings)
        for r in recipes
        if not any(NOTES_CHECKED in x for x in r.reasons)
    }
    decisions = [r for r in recipes if open_hints.get(r.id)]
    if not decisions:
        target.unlink(missing_ok=True)
        return 0
    parts = [
        pruefseite.page_head(
            "Notizen prüfen",
            kind="notizen",
            album=album,
            file=NOTES_FILE,
            columns=NOTES_COLUMNS,
            extra_style=NOTES_STYLE,
        ),
        pruefseite.status_box(len(decisions), "Notiz", "Notizen"),
        pruefseite.heading("Deine Entscheidung", f"({len(decisions)})"),
    ]
    parts += [_note_card(r, pages, open_hints[r.id], default_servings) for r in decisions]
    parts.append(
        pruefseite.examples(
            [
                pruefseite.example_card(
                    f"<b>{esc(r.title)}</b> · S. {r.page_number if r.page_number is not None else '?'}"
                    f"{f' · <b>{esc(r.verdict)}</b>' if r.verdict else ''}<dl class='mealie'>{_notes_list(r)}</dl>"
                )
                for r in _note_examples([r for r in recipes if r not in decisions])
            ]
        )
    )
    rows = "".join(
        f"<tr><td>{r.id}</td><td>{esc(r.title)}</td><td>{esc(r.verdict or '')}</td>"
        f"<td>{esc(' | '.join(_note_line(n) for n in r.notes))}</td></tr>"
        for r in recipes
    )
    parts.append(pruefseite.rest(f"Alle {len(recipes)} Rezepte mit Notizen", f"<table class='all'>{rows}</table>"))
    parts.append(pruefseite.page_end(NOTES_FILE))
    target.write_text("\n".join(parts))
    return len(decisions)


def apply_note_decisions(csv_path: Path, decisions: Path) -> list[str]:
    """Freigabe von notizen.html in recipes.csv: Portionen und Notizen (Zeilen -> " | "), dazu
    „Notizen geprüft“, damit die Hinweise erledigt sind."""
    with csv_path.open(newline="") as f:
        reader = csv.DictReader(f)
        fields, rows = reader.fieldnames, list(reader)
    by_id = {r["recipe_id"]: r for r in rows}
    log = []
    with decisions.open(newline="") as f:
        for d in csv.DictReader(f):
            row = by_id.get(d["recipe_id"])
            if row is None:
                log.append(f"{d['recipe_id']}: nicht in recipes.csv - übersprungen")
                continue
            changes = []
            servings = (d.get("servings") or "").strip()
            if servings != row["servings"].strip():
                changes.append(f"Portionen {servings or 'Standard'}")
                row["servings"] = servings
            notes = " | ".join(x.strip() for x in (d.get("notes") or "").splitlines() if x.strip())
            if notes != row["notes"]:
                changes.append("Notizen korrigiert")
                row["notes"] = notes
            if not any(NOTES_CHECKED in x for x in row["reasons"].split("; ")):
                row["reasons"] = "; ".join(x for x in [row["reasons"], NOTES_CHECKED] if x)
            log.append(f"{d['recipe_id']} {row['title']}: {', '.join(changes) or 'passt'}")
    with csv_path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return log


def write_csv(result: Result, target: Path) -> None:
    with target.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for r in result.recipes:
            writer.writerow(
                {
                    "recipe_id": r.id,
                    "title": r.title,
                    "page": r.page_number if r.page_number is not None else "",
                    "servings": r.servings or "",
                    "text_pages": " ".join(r.text_pages),
                    "photo_page": r.photo_page or "",
                    "number": "" if r.number is None else r.number,
                    "dish": r.dish or "",
                    "status": r.status,
                    "reasons": "; ".join(r.reasons),
                    "verdict": r.verdict or "",
                    "notes": " | ".join(_note_line(n) for n in r.notes),
                }
            )
