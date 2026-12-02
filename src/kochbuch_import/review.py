"""Schreibt die Prüfseite (review.html) und die bearbeitbare Zuordnungsliste (recipes.csv)."""

import csv
import html
import re
from pathlib import Path

from PIL import Image

from .group import Page, Recipe, Result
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

DECIDE_STYLE = """
.card > .decide { grid-column:1 / -1; margin-top:4px; padding-top:8px; border-top:1px solid var(--bg);
  display:flex; flex-wrap:wrap; gap:6px 18px; align-items:flex-start; font-size:13px; }
.decide .verdict button { font-size:15px; padding:6px 14px; }
.decide button { font:inherit; border:1px solid var(--muted); background:var(--bg); color:var(--fg);
  border-radius:6px; padding:3px 8px; margin:2px 4px 2px 0; cursor:pointer; vertical-align:top; }
.decide button.on { border:2px solid var(--ok); background:color-mix(in srgb, var(--ok) 15%, var(--bg)); }
.decide .verdict button.on[data-act=skip] { border-color:var(--warn); background:color-mix(in srgb, var(--warn) 15%, var(--bg)); }
.decide .pick { display:flex; flex-wrap:wrap; align-items:flex-start; gap:2px; margin-top:4px; }
.decide .pick img { display:block; height:84px; border-radius:4px; }
.decide .dishview { display:block; width:96px; background-repeat:no-repeat; border-radius:4px; }
.decide .label { color:var(--muted); margin-right:4px; align-self:center; }
.card.changed { outline:3px solid var(--ok); }
#progress { position:sticky; top:0; z-index:5; }
#progress button { font:inherit; padding:4px 12px; margin-left:12px; cursor:pointer; }
"""

DECIDE_SCRIPT = """
// Vorausgewählt ist die Empfehlung aus recipes.csv; gespeichert werden nur Abweichungen.
// Ein gespeicherter Klick gilt nur, solange recipes.csv dieselbe Empfehlung hat (base).
const KEY = 'review:' + document.title;
const state = JSON.parse(localStorage.getItem(KEY) || '{}');
const decks = [...document.querySelectorAll('.decide')];
function base(d) { return [d.dataset.status, d.dataset.photo, d.dataset.dish].join('|'); }
function cur(d) {
  const saved = state[d.dataset.id];
  if (saved && saved.base === base(d)) return saved;
  return {status: d.dataset.status, photo: d.dataset.photo, dish: d.dataset.dish, base: base(d)};
}
function changed(d) { return [cur(d).status, cur(d).photo, cur(d).dish].join('|') !== base(d); }
function render(d) {
  const s = cur(d);
  d.querySelectorAll('[data-act]').forEach(b => b.classList.toggle('on', b.dataset.act === s.status));
  d.querySelectorAll('[data-photo]').forEach(b => b.classList.toggle('on', b.dataset.photo === s.photo));
  d.querySelectorAll('.dishes').forEach(x => { x.hidden = x.dataset.for !== s.photo; });
  d.querySelectorAll('[data-dish]').forEach(b => b.classList.toggle('on', b.dataset.dish === s.dish));
  const card = d.closest('.card');
  card.classList.toggle('changed', changed(d));
  card.dataset.changed = changed(d) ? '1' : '0';
}
function progress() {
  const own = decks.filter(changed).length;
  document.getElementById('count').textContent =
    own ? `${own} von dir geändert.` : '';
}
document.addEventListener('click', e => {
  const b = e.target.closest('.decide button'); if (!b) return;
  e.preventDefault();
  const d = b.closest('.decide'); const s = {...cur(d)};
  if (b.dataset.act) s.status = b.dataset.act;
  if (b.dataset.photo !== undefined) { s.photo = b.dataset.photo; s.dish = ''; s.status = 'ok'; }
  if (b.dataset.dish !== undefined) { s.dish = b.dataset.dish; s.status = 'ok'; }
  state[d.dataset.id] = s;
  localStorage.setItem(KEY, JSON.stringify(state)); render(d); progress();
});
document.getElementById('download').addEventListener('click', () => {
  const rows = decks.filter(d => d.dataset.check === '1' || changed(d))
    .map(d => { const s = cur(d); return [d.dataset.id, s.status, s.photo, s.dish].join(','); });
  const csv = 'recipe_id,status,photo_page,dish\\n' + rows.join('\\n') + '\\n';
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([csv], {type: 'text/csv'}));
  a.download = 'review-freigabe.csv'; a.click();
});
decks.forEach(render); progress();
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


def _decide_block(r: Recipe, pages: dict[str, Page], folder: Path) -> str:
    """Klick-Entscheidungen einer Karte: passt/auslassen, Bildseite, eigener Teller."""
    anchor = r.time_index
    nearby = sorted(
        (p for p in pages.values() if p.type in PHOTO_TYPES and abs(p.index - anchor) <= NEARBY),
        key=lambda p: p.index,
    )
    if r.photo_page and r.photo_page in pages and pages[r.photo_page] not in nearby:
        nearby.append(pages[r.photo_page])
    photos = ["<button data-photo=''>kein Foto</button>"]
    dishes = []
    for p in nearby:
        photos.append(
            f"<button data-photo='{p.label}'><img loading='lazy' src='{html.escape(p.preview)}' alt=''>{p.label}</button>"
        )
        boxes = [d for d in p.analysis.get("dishes") or [] if d.get("bbox")]
        if len(boxes) >= 2:
            size = _photo_size(p, folder)
            buttons = "".join(
                f"<button data-dish='{i}'>{_dish_view(p, d['bbox'], size)}"
                f"{f'Nr. {d["number"]}' if d.get('number') is not None else f'Teller {i}'}</button>"
                for i, d in enumerate(p.analysis["dishes"], 1)
                if d.get("bbox")
            )
            dishes.append(
                f"<div class='pick dishes' data-for='{p.label}' hidden><span class='label'>Teller:</span>"
                f"<button data-dish=''>ganzes Foto</button>{buttons}</div>"
            )
    status = SKIP_STATUS if r.status == SKIP_STATUS else "ok"
    return (
        f"<div class='decide' data-id='{r.id}' data-check='{int(r.status == 'check')}' data-status='{status}' "
        f"data-photo='{r.photo_page or ''}' data-dish='{r.dish or ''}'>"
        "<div class='verdict'><button data-act='ok'>✓ passt</button><button data-act='skip'>⊘ auslassen</button></div>"
        f"<div class='pick'><span class='label'>Foto:</span>{''.join(photos)}</div>{''.join(dishes)}</div>"
    )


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

LAYOUT_STYLE = """
.status { font-size:1.2rem; padding:14px 16px; border-radius:10px; margin:12px 0; }
.status.todo { background:color-mix(in srgb, var(--warn) 14%, var(--bg)); border:2px solid var(--warn); }
.status.clear { background:color-mix(in srgb, var(--ok) 14%, var(--bg)); border:2px solid var(--ok); }
.status .summary { font-size:.9rem; display:block; margin-top:4px; }
h2 .count { color:var(--muted); font-weight:400; }
.card.decision { outline:3px solid var(--warn); background:var(--bg); box-shadow:0 2px 10px rgba(0,0,0,.12); }
.question { margin:6px 0 0; padding:8px 10px; border-radius:6px;
  background:color-mix(in srgb, var(--warn) 12%, var(--bg)); color:var(--fg); }
.question b { color:var(--warn); }
.advice { margin:6px 0 0; padding:8px 10px; border-radius:6px;
  background:color-mix(in srgb, var(--ok) 12%, var(--bg)); }
.examples { display:grid; grid-template-columns:repeat(auto-fill, minmax(260px, 1fr)); gap:10px; }
.example { border:1px dashed var(--muted); border-radius:10px; padding:8px; font-size:13px; color:var(--muted); }
.example img { width:100%; height:150px; object-fit:cover; border-radius:6px; display:block; filter:saturate(.85); }
.example b { color:var(--fg); font-weight:600; }
.example .badge, .hint-none { display:inline-block; font-size:11px; padding:1px 6px; border-radius:8px;
  border:1px solid var(--muted); margin-bottom:4px; }
details { margin-top:2rem; } summary { cursor:pointer; color:var(--muted); font-size:1rem; }
table.all { border-collapse:collapse; width:100%; font-size:13px; margin-top:8px; }
table.all td { border-bottom:1px solid var(--card); padding:3px 6px; }
"""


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
    img = r.crop or (pages[r.photo_page].preview if r.photo_page in pages else pages[r.text_pages[0]].preview)
    number = f"Nr. {r.number} · " if r.number is not None else ""
    return (
        f"<div class='example'><span class='badge'>Beispiel · nichts zu tun</span>"
        f"<a href='{html.escape(img)}' target='_blank'><img loading='lazy' src='{html.escape(img)}' alt=''></a>"
        f"<b>{html.escape(r.title)}</b><br>{number}S. {r.page_number if r.page_number is not None else '?'} · "
        f"{html.escape(_photo_text(r))}</div>"
    )


def _decision_card(r: Recipe, pages: dict[str, Page], folder: Path) -> str:
    advice = [x.removeprefix("Empfehlung: ") for x in r.reasons if x.startswith("Empfehlung: ")]
    questions = [x for x in r.reasons if not x.startswith("Empfehlung: ")]
    figures = [_figure(pages[label]) for label in r.text_pages if label in pages]
    if r.photo_page and r.photo_page not in r.text_pages and r.photo_page in pages:
        figures.append(_figure(pages[r.photo_page]))
    if r.crop and r.photo_page in pages:
        figures.append(_crop_figure(r.crop, pages[r.photo_page]))
    page = f"S. {r.page_number}" if r.page_number is not None else "ohne Seitenzahl"
    return (
        f"<div class='card decision'><div class='meta'><span class='id'>{r.id}</span><br>"
        f"<b>{html.escape(r.title)}</b><br>{page}"
        + "".join(f"<p class='question'><b>Frage:</b> {html.escape(q)}</p>" for q in questions)
        + "".join(f"<p class='advice'><b>Meine Empfehlung:</b> {html.escape(a)}</p>" for a in advice)
        + f"</div><div class='thumbs'>{''.join(figures)}</div>{_decide_block(r, pages, folder)}</div>"
    )


def _page_head(title: str, extra_style: str = "") -> str:
    return (
        "<!doctype html><html lang='de'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{html.escape(title)}</title><style>{STYLE}{LAYOUT_STYLE}{extra_style}</style></head><body>"
    )


def write_html(result: Result, pages: dict[str, Page], album: str, target: Path) -> None:
    """Prüfseite: oben nur, was eine Entscheidung braucht (mit vorausgewählter Empfehlung), darunter
    wenige Beispiele zur Kontrolle, alles andere eingeklappt (Nutzerwunsch 03.12.2026)."""
    recipes = sorted(result.recipes, key=lambda r: (r.page_number is None, r.page_number or 0, r.time_index))
    decisions = [r for r in recipes if r.status == "check"]
    examples = _examples(recipes)
    parts = [_page_head(f"Prüfung {album}", DECIDE_STYLE), f"<h1>Zuordnung prüfen – {html.escape(album)}</h1>"]
    if decisions:
        parts.append(
            f"<div class='status todo' id=progress><b>{len(decisions)} "
            f"{'Rezept braucht' if len(decisions) == 1 else 'Rezepte brauchen'} deine Entscheidung.</b> "
            "<span id=count></span><button id=download>Fertig – review-freigabe.csv herunterladen</button>"
            "<span class='summary'>Meine Empfehlung ist vorausgewählt. Klick nur, wo du anderer Meinung bist.</span></div>"
            f"<h2>Deine Entscheidung <span class='count'>({len(decisions)})</span></h2>"
        )
        parts += [_decision_card(r, pages, target.parent) for r in decisions]
    else:
        parts.append(
            f"<div class='status clear'><b>✓ Keine Entscheidung nötig.</b><span class='summary'>Alle "
            f"{sum(r.status != SKIP_STATUS for r in recipes)} Rezepte sind zugeordnet. Unten einige Beispiele "
            "zur Kontrolle.</span></div>"
        )
    parts.append(
        "<h2>Beispiele <span class='count'>– nur zum Ansehen, nichts zu tun</span></h2><div class='examples'>"
        + "".join(_example_card(r, pages) for r in examples)
        + "</div>"
    )
    rows = "".join(
        f"<tr><td>{r.id}</td><td>{html.escape(r.title)}</td><td>S. {r.page_number if r.page_number is not None else '?'}</td>"
        f"<td>{html.escape(_photo_text(r)) if r.status != SKIP_STATUS else 'ausgelassen'}</td></tr>"
        for r in recipes
    )
    extra = []
    if result.unassigned_photos:
        extra.append(
            "<h3>Fotos ohne Rezept</h3><div class='grid'>"
            + "".join(_figure(pages[u["page"]]) for u in result.unassigned_photos if u["page"] in pages)
            + "</div>"
        )
    if result.other_pages:
        extra.append(
            "<h3>Keine Rezeptseiten</h3><div class='grid'>"
            + "".join(_figure(pages[label]) for label in result.other_pages if label in pages)
            + "</div>"
        )
    parts.append(
        f"<details><summary>Alle {len(recipes)} Rezepte, Fotos ohne Rezept, fehlende Seiten</summary>"
        f"<p class='summary'>Nicht fotografierte Seiten: {_ranges(result.missing_page_numbers) or 'keine'}</p>"
        f"<table class='all'>{rows}</table>{''.join(extra)}</details>"
    )
    parts.append(f"<script>{LIGHTBOX_SCRIPT}{DECIDE_SCRIPT if decisions else ''}</script></body></html>")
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


NOTES_CHECKED = "Notizen geprüft"  # in reasons: Hinweise zu den Notizen sind erledigt


def _notes_list(r: Recipe) -> str:
    notes = parse_notes(" | ".join(_note_text(n) for n in r.notes))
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


def write_notes_html(result: Result, pages: dict[str, Page], album: str, target: Path) -> int:
    """Notizen-Prüfseite wie review.html: oben nur Notizen mit offenem Hinweis, dann wenige
    Beispiele, alles andere eingeklappt. Gibt die Zahl der offenen Hinweise zurück."""
    recipes = sorted(
        (r for r in result.recipes if r.notes and r.status != SKIP_STATUS),
        key=lambda r: (r.page_number is None, r.page_number or 0, r.time_index),
    )
    open_hints = {
        r.id: note_hints(r.notes, r.servings) for r in recipes if not any(NOTES_CHECKED in x for x in r.reasons)
    }
    decisions = [r for r in recipes if open_hints.get(r.id)]
    parts = [_page_head(f"Notizen {album}", NOTES_STYLE), f"<h1>Notizen prüfen – {html.escape(album)}</h1>"]
    if decisions:
        parts.append(
            f"<div class='status todo'><b>{len(decisions)} "
            f"{'Notiz braucht' if len(decisions) == 1 else 'Notizen brauchen'} deine Entscheidung.</b>"
            "<span class='summary'>Sag mir, was richtig ist - ich trage es ein.</span></div>"
            f"<h2>Deine Entscheidung <span class='count'>({len(decisions)})</span></h2>"
        )
        for r in decisions:
            labels = list(dict.fromkeys(r.text_pages + ([r.photo_page] if r.photo_page else [])))
            figures = "".join(_figure(pages[label]) for label in labels if label in pages)
            questions = "".join(f"<p class='question'><b>Frage:</b> {html.escape(h)}</p>" for h in open_hints[r.id])
            parts.append(
                f"<div class='card decision'><div class='meta'><span class='id'>{r.id}</span><br>"
                f"<b>{html.escape(r.title)}</b><br>S. {r.page_number if r.page_number is not None else '?'}"
                f"{questions}<dl class='mealie'>{_notes_list(r)}</dl></div><div class='thumbs'>{figures}</div></div>"
            )
    else:
        parts.append(
            f"<div class='status clear'><b>✓ Keine Entscheidung nötig.</b><span class='summary'>{len(recipes)} "
            "Rezepte haben Notizen, alle sind geprüft. Unten einige Beispiele, wie sie nach Mealie gehen.</span></div>"
        )
    examples = "".join(
        f"<div class='example'><span class='badge'>Beispiel · nichts zu tun</span><br><b>{html.escape(r.title)}</b>"
        f" · S. {r.page_number if r.page_number is not None else '?'}"
        f"{f' · <b>{html.escape(r.verdict)}</b>' if r.verdict else ''}<dl class='mealie'>{_notes_list(r)}</dl></div>"
        for r in _note_examples([r for r in recipes if r not in decisions])
    )
    parts.append(
        f"<h2>Beispiele <span class='count'>– nur zum Ansehen, nichts zu tun</span></h2><div class='examples'>{examples}</div>"
    )
    rows = "".join(
        f"<tr><td>{r.id}</td><td>{html.escape(r.title)}</td><td>{html.escape(r.verdict or '')}</td>"
        f"<td>{html.escape(' | '.join(_note_text(n) for n in r.notes))}</td></tr>"
        for r in recipes
    )
    parts.append(
        f"<details><summary>Alle {len(recipes)} Rezepte mit Notizen</summary><table class='all'>{rows}</table></details>"
        f"<script>{LIGHTBOX_SCRIPT}</script></body></html>"
    )
    target.write_text("\n".join(parts))
    return len(decisions)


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
