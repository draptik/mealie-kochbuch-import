"""Schreibt die Prüfseite (review.html) und die bearbeitbare Zuordnungsliste (recipes.csv)."""

import csv
import html
from pathlib import Path

from .group import Page, Result
from .importer import SKIP_STATUS

CSV_FIELDS = [
    "recipe_id",
    "title",
    "page",
    "servings",  # gedruckte Portionen; leer = Standard des Buchs (kochbuch import --portionen)
    "text_pages",
    "photo_page",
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

# Filter (zu prüfen, ohne Foto, mit Notizen, Titelsuche) und große Ansicht der Bilder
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
    parts.append(f"<script>{SCRIPT}</script></body></html>")
    target.write_text("\n".join(parts))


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
                    "status": r.status,
                    "reasons": "; ".join(r.reasons),
                    "verdict": r.verdict or "",
                    "notes": " | ".join(_note_text(n) for n in r.notes),
                }
            )
