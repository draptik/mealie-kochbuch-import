"""Schreibt die Prüfseite (review.html) und die bearbeitbare Zuordnungsliste (recipes.csv)."""

import csv
import html
import re
from pathlib import Path

from .group import Page, Result
from .importer import SKIP_STATUS, parse_notes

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

STYLE = """
:root { --bg:#fff; --fg:#1d1d1f; --muted:#6e6e73; --card:#f5f5f7; --warn:#b25000; --ok:#1a7f37; }
@media (prefers-color-scheme: dark) {
  :root { --bg:#161617; --fg:#f5f5f7; --muted:#a1a1a6; --card:#232325; --warn:#ff9f0a; --ok:#30d158; }
}
[hidden] { display:none !important; }
body { background:var(--bg); color:var(--fg); font:15px/1.4 system-ui,sans-serif; margin:0 auto;
       padding:16px; max-width:1200px; }
h1 { font-size:1.5rem; } h2 { font-size:1.15rem; margin-top:2rem; }
.summary { color:var(--muted); }
.card { background:var(--card); border-radius:10px; padding:12px; margin:10px 0;
        display:grid; grid-template-columns:220px 1fr; gap:12px; }
.card.check { outline:2px solid var(--warn); }
.card.skip { opacity:.45; } .skipped { color:var(--muted); font-weight:600; }
.meta b { font-size:1.05rem; } .meta .id { color:var(--muted); }
.reasons { color:var(--warn); margin:4px 0 0; padding-left:18px; }
.thumbs { display:flex; gap:8px; flex-wrap:wrap; }
figure { margin:0; } figcaption { font-size:.85rem; color:var(--muted); text-align:center; }
figure img { height:220px; border-radius:6px; display:block; }
figure.photo img { outline:3px solid var(--ok); }
.tag { display:inline-block; margin-top:4px; padding:1px 8px; border-radius:10px;
       background:var(--fg); color:var(--bg); font-size:.85rem; }
.notes { background:#fff8b0; color:#3a3000; border-radius:6px; padding:6px 10px; margin:6px 0 0;
         list-style:none; }
.grid { display:flex; gap:8px; flex-wrap:wrap; }
.filters { position:sticky; top:0; z-index:1; background:var(--bg); padding:8px 0; display:flex;
           gap:6px; flex-wrap:wrap; align-items:center; border-bottom:1px solid var(--card); }
.filters label { background:var(--card); border-radius:14px; padding:3px 10px; cursor:pointer; }
.filters input[type=search] { flex:1; min-width:160px; padding:4px 8px; border-radius:8px;
           border:1px solid var(--muted); background:var(--bg); color:var(--fg); }
#lightbox { position:fixed; inset:0; background:rgba(0,0,0,.85); display:flex; align-items:center;
            justify-content:center; cursor:zoom-out; z-index:2; }
#lightbox img { max-width:96vw; max-height:96vh; }
@media (max-width:640px) { .card { grid-template-columns:1fr; } figure img { height:160px; } }
"""

# Große Ansicht der Bilder (Klick aufs Vorschaubild, Esc oder Klick schließt)
LIGHTBOX_SCRIPT = """
document.addEventListener('click', e => {
  const a = e.target.closest('figure a');
  const box = document.getElementById('lightbox');
  if (box) { box.remove(); e.preventDefault(); return; }
  if (!a || e.ctrlKey || e.metaKey) return;
  e.preventDefault();
  const div = document.createElement('div');
  div.id = 'lightbox';
  div.innerHTML = '<img alt="">';
  div.firstChild.src = a.href;
  document.body.append(div);
});
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') document.getElementById('lightbox')?.remove();
});
"""

# Filter (zu prüfen, ohne Foto, mit Notizen, Titelsuche)
SCRIPT = """
const boxes = [...document.querySelectorAll('.filters input[type=checkbox]')];
const search = document.querySelector('.filters input[type=search]');
function update() {
  const want = boxes.filter(b => b.checked).map(b => b.value);
  const q = search.value.trim().toLowerCase();
  let shown = 0;
  document.querySelectorAll('.card').forEach(c => {
    const ok = want.every(w => c.dataset[w] === '1') && (!q || c.textContent.toLowerCase().includes(q));
    c.hidden = !ok; shown += ok;
  });
  document.getElementById('shown').textContent = shown;
}
boxes.concat(search).forEach(i => i.addEventListener('input', update));
"""


def _figure(page: Page, css_class: str = "") -> str:
    caption = page.label + (f" · S. {page.number}" if page.number is not None else "")
    return (
        f'<figure class="{css_class}"><a href="{html.escape(page.preview)}" target="_blank">'
        f'<img loading="lazy" src="{html.escape(page.preview)}" alt="{page.label}"></a>'
        f"<figcaption>{html.escape(caption)}</figcaption></figure>"
    )


def _note_text(note: dict) -> str:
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


def _crop_figure(crop: str, page: Page) -> str:
    caption = f"Zuschnitt aus {page.label}"
    return (
        f'<figure class="photo"><a href="{html.escape(crop)}" target="_blank">'
        f'<img loading="lazy" src="{html.escape(crop)}" alt="{caption}"></a>'
        f"<figcaption>{html.escape(caption)}</figcaption></figure>"
    )


NOTE_LABELS = {label: kind for kind, label in NOTE_KINDS.items()}


def _parse_note(text: str) -> dict:
    """Umkehrung von _note_text: "Zutaten (P): halbe Menge" -> {"kind", "person", "text"}."""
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
            warnings.append(f"{r.id}: Titel in recipes.csv ({row['title']!r}) passt nicht, Korrektur nicht angezeigt")
            continue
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
    return warnings


def write_html(result: Result, pages: dict[str, Page], album: str, target: Path) -> None:
    recipes = sorted(result.recipes, key=lambda r: (r.page_number is None, r.page_number or 0, r.time_index))
    checks = sum(r.status == "check" for r in recipes)
    skipped = sum(r.status == SKIP_STATUS for r in recipes)
    with_photo = sum(r.photo_page is not None for r in recipes)
    parts = [
        (
            f"<!doctype html><html lang='de'><head><meta charset='utf-8'>"
            f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>Prüfung {html.escape(album)}</title><style>{STYLE}</style></head><body>"
        ),
        f"<h1>{html.escape(album)}</h1>",
        (
            f"<p class='summary'>{len(recipes)} Rezepte, davon {with_photo} mit Foto, "
            f"<b>{checks} zu prüfen</b>{f' · {skipped} ausgelassen' if skipped else ''} · {result.photo_page_count} Bildseiten · "
            f"{len(result.unassigned_photos)} Fotos ohne Rezept · {len(result.duplicates)} Doppelaufnahmen</p>"
        ),
        (
            f"<p class='summary'>Korrekturen in <code>recipes.csv</code> (Spalte <code>photo_page</code>, "
            f"Labels wie P017). Fehlende Seiten (nicht fotografiert?): "
            f"<b>{_ranges(result.missing_page_numbers) or 'keine'}</b></p>"
        ),
        "<h2>Rezepte</h2>",
        (
            "<div class='filters'><label><input type=checkbox value=check> nur zu prüfen</label>"
            "<label><input type=checkbox value=nophoto> ohne Foto</label>"
            "<label><input type=checkbox value=notes> mit Notizen</label>"
            "<input type=search placeholder='Titel, ID, Seite …'>"
            f"<span class='summary'><span id=shown>{len(recipes)}</span> angezeigt</span></div>"
        ),
    ]
    for r in recipes:
        figures = [_figure(pages[label]) for label in r.text_pages]
        if r.photo_page and r.photo_page not in r.text_pages:
            figures.append(_figure(pages[r.photo_page]))
        if r.crop:
            figures.append(_crop_figure(r.crop, pages[r.photo_page]))
        reasons = "".join(f"<li>{html.escape(x)}</li>" for x in r.reasons)
        notes = "".join(f"<li>✎ {html.escape(_note_text(n))}</li>" for n in r.notes)
        page = f"S. {r.page_number}" if r.page_number is not None else "ohne Seitenzahl"
        if r.photo_page_number is not None:
            page += f", Foto S. {r.photo_page_number}"
        if r.servings:
            page += f" · {r.servings} Portionen"
        if r.verdict:
            page += f"<br><span class='tag'>{html.escape(r.verdict)}</span>"
        method = (
            f" · Foto per {PHOTO_METHODS.get(r.photo_method, r.photo_method)}" if r.photo_method else " · kein Foto"
        )
        parts.append(
            f"<div class='card {r.status}' data-check='{int(r.status == 'check')}' "
            f"data-nophoto='{int(r.photo_page is None)}' data-notes='{int(bool(r.notes))}'><div class='meta'><span class='id'>{r.id}</span><br>"
            f"<b>{html.escape(r.title)}</b><br>{page}{method}"
            f"{'<br><span class=skipped>ausgelassen (skip)</span>' if r.status == SKIP_STATUS else ''}"
            f"{f'<ul class=reasons>{reasons}</ul>' if reasons else ''}"
            f"{f'<ul class=notes>{notes}</ul>' if notes else ''}</div>"
            f"<div class='thumbs'>{''.join(figures)}</div></div>"
        )

    def section(title: str, labels: list[str], notes: dict[str, str] | None = None) -> None:
        if not labels:
            return
        parts.append(f"<h2>{title}</h2><div class='grid'>")
        for label in labels:
            parts.append(_figure(pages[label]))
            if notes and label in notes:
                parts.append(f"<p class='reasons'>{html.escape(notes[label])}</p>")
        parts.append("</div>")

    section(
        "Fotos ohne Rezept",
        [u["page"] for u in result.unassigned_photos],
        {u["page"]: u["reason"] for u in result.unassigned_photos},
    )
    section(
        "Doppelaufnahmen (verworfen)",
        list(result.duplicates),
        {k: f"gleiche Seite wie {v}" for k, v in result.duplicates.items()},
    )
    section("Keine Rezeptseiten", result.other_pages)
    parts.append(f"<script>{SCRIPT}{LIGHTBOX_SCRIPT}</script></body></html>")
    target.write_text("\n".join(parts))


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


def note_hints(notes: list[dict], servings: int | None) -> list[str]:
    """Hinweise zu den Notizen eines Rezepts, die man vor dem Import am Foto prüfen sollte."""
    hints = []
    text = " | ".join(n["text"] for n in notes)
    if ILLEGIBLE.search(text):
        hints.append("unleserliche Stelle – am Foto ergänzen")
    persons = {int(m.group(1)) for m in PERSONS.finditer(text)}
    for number in sorted(persons - {servings}):
        hints.append(f"nennt {number} Personen/Portionen – Spalte servings auf {number} setzen?")
    odd = sorted({m.group(1) for m in ABBREVIATION.finditer(text) if m.group(1).casefold() not in KNOWN_ABBREVIATIONS})
    if odd:
        hints.append(f"Abkürzung {', '.join(f'„{a}“' for a in odd)} – richtig gelesen?")
    if NUMBER_BEFORE_SYMBOL.search(text):
        hints.append("Zahl vor einem Symbol – vielleicht nur ein Strich?")
    return hints


NOTES_STYLE = """
.hints { color:var(--warn); margin:6px 0 0; padding-left:18px; }
.mealie { margin:6px 0 0; } .mealie dt { font-weight:600; margin-top:4px; }
.mealie dd { margin:0 0 0 12px; white-space:pre-line; }
.thumbs figure img { height:300px; }
"""


def write_notes_html(result: Result, pages: dict[str, Page], album: str, target: Path) -> int:
    """Notizen-Prüfseite: Notizen so, wie sie nach Mealie gehen, neben den Fotos der Zettel.

    Gibt die Zahl der Rezepte mit Hinweisen zurück."""
    recipes = sorted(
        (r for r in result.recipes if r.notes and r.status != SKIP_STATUS),
        key=lambda r: (r.page_number is None, r.page_number or 0, r.time_index),
    )
    cards, flagged = [], 0
    for r in recipes:
        hints = note_hints(r.notes, r.servings)
        flagged += bool(hints)
        notes = parse_notes(" | ".join(_note_text(n) for n in r.notes))
        shown = "".join(f"<dt>{html.escape(n['title'])}</dt><dd>{html.escape(n['text'])}</dd>" for n in notes)
        labels = list(dict.fromkeys(r.text_pages + ([r.photo_page] if r.photo_page else [])))
        figures = "".join(_figure(pages[label]) for label in labels if label in pages)
        servings = f"{r.servings} Portionen (recipes.csv)" if r.servings else "Portionen: Standard des Buchs"
        hint_list = "".join(f"<li>{html.escape(h)}</li>" for h in hints)
        cards.append(
            f"<div class='card{' check' if hints else ''}' data-check='{int(bool(hints))}'>"
            f"<div class='meta'><span class='id'>{r.id}</span><br><b>{html.escape(r.title)}</b><br>"
            f"S. {r.page_number if r.page_number is not None else '?'} · {servings}"
            f"{f'<ul class=hints>{hint_list}</ul>' if hint_list else ''}<dl class='mealie'>{shown}</dl></div>"
            f"<div class='thumbs'>{figures}</div></div>"
        )
    parts = [
        (
            "<!doctype html><html lang='de'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>Notizen {html.escape(album)}</title><style>{STYLE}{NOTES_STYLE}</style></head><body>"
        ),
        f"<h1>Notizen – {html.escape(album)}</h1>",
        (
            f"<p class='summary'>{len(recipes)} Rezepte mit handschriftlichen Notizen, <b>{flagged} mit Hinweisen</b>. "
            "Text so, wie er nach Mealie geht; Fotos anklicken für die große Ansicht.</p>"
        ),
        (
            "<p class='summary'>Korrekturen vor dem Import in <code>recipes.csv</code> (Spalten <code>notes</code> "
            "und <code>servings</code>), dann <code>kochbuch group</code> erneut – kostet nichts, die Antworten "
            "des Bildmodells sind gespeichert.</p>"
        ),
        "<div class='filters'><label><input type=checkbox id=only> nur mit Hinweisen</label></div>",
        *cards,
        (
            "<script>document.getElementById('only').addEventListener('input', e => document.querySelectorAll('.card')"
            ".forEach(c => c.hidden = e.target.checked && c.dataset.check !== '1'));"
            f"{LIGHTBOX_SCRIPT}</script></body></html>"
        ),
    ]
    target.write_text("\n".join(parts))
    return flagged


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
                    "notes": " | ".join(_note_text(n) for n in r.notes),
                }
            )
