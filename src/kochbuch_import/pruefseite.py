"""Gemeinsame Bausteine der Prüfseiten (review.html, notizen.html, pruefung.html, beschreibungen.html).

Aufbau (Variante B, mit dem Nutzer abgestimmt 19.12.2026): Statuskasten, oben nur die
Entscheidungskarten mit vorausgewählter Empfehlung und großen Fotos, darunter wenige gestrichelte
Beispiele, der Rest eingeklappt, unten eine feste Leiste mit Stand und Download-Knopf.

Rückweg: Die Seite lädt `<seite>-freigabe.csv` herunter, `kochbuch freigabe "<album>"` übernimmt
sie. Eine Entscheidungskarte trägt ihre festen Spalten (`data-fixed`) und die Empfehlung
(`data-default`) als JSON; Eingaben mit `data-field` ändern den Wert eines Felds. Jede Karte wird
zu einer Zeile der Freigabe; eine Seite kann das über `window.pruefseite` anpassen (`onChange`,
`rows`, `check`)."""

import html
import json
from pathlib import Path

STYLE = """
:root { --bg:#fff; --fg:#1f2328; --muted:#5f6670; --line:#d6d9de; --soft:#f4f5f7; --accent:#0b63c5;
        --ok:#1d7a3a; --warn:#a64b00; --warnbg:#fbeee3; }
@media (prefers-color-scheme: dark) {
  :root { --bg:#161617; --fg:#f2f2f4; --muted:#a1a1a6; --line:#3a3a3e; --soft:#232325; --accent:#4c9bf5;
          --ok:#30d158; --warn:#ff9f0a; --warnbg:#3a2a18; }
}
[hidden] { display:none !important; }
* { box-sizing:border-box; }
body { background:var(--bg); color:var(--fg); font:15px/1.45 system-ui,sans-serif; margin:0 auto;
       padding:24px 24px 96px; max-width:1200px; }
h1 { font-size:1.4rem; margin:0 0 16px; }
h2 { font-size:1.1rem; margin:28px 0 8px; } h2 .count, .muted { color:var(--muted); font-weight:400; }
.status { border:2px solid var(--warn); background:var(--warnbg); border-radius:10px; padding:12px 16px; margin:0 0 8px; }
.status b { font-size:1.1rem; } .status .sub { display:block; color:var(--muted); font-size:.9rem; margin-top:2px; }
.decision { border:2px solid var(--warn); border-radius:12px; padding:16px; margin:12px 0;
            display:grid; grid-template-columns:minmax(280px, 1fr) 2fr; gap:16px; background:var(--bg); }
.decision.changed { border-color:var(--accent); }
.decision.wide { grid-template-columns:1fr; } .decision.wide .figures { display:none; }
details.rest .decision { border-color:var(--line); } details.rest .decision.changed { border-color:var(--accent); }
.decision .id { color:var(--muted); font-size:.85rem; }
.decision h3 { margin:2px 0 8px; font-size:1.1rem; }
.decision .below { grid-column:1 / -1; border-top:1px solid var(--line); padding-top:10px; }
.question { margin:8px 0; } .question b { color:var(--warn); }
.advice { background:var(--soft); border-radius:6px; padding:8px 12px; margin:8px 0; color:var(--muted); }
.advice b { color:var(--fg); }
.opt { display:flex; gap:8px; align-items:flex-start; border:1px solid var(--line); border-radius:8px;
       padding:8px 12px; margin:6px 0; cursor:pointer; background:var(--bg); }
.opt.on { border-color:var(--accent); box-shadow:0 0 0 1px var(--accent); }
.opt input[type=radio] { margin-top:3px; }
.opt .extra { display:none; margin-top:6px; } .opt.on .extra { display:block; }
.opt .extra input[type=text], .opt .extra select { font:inherit; padding:4px 8px; border-radius:6px; margin:2px 0;
  border:1px solid var(--line); background:var(--bg); color:var(--fg); }
.opt .extra input[type=text] { width:100%; } .opt .extra small { display:block; color:var(--muted); }
.label { color:var(--muted); font-size:.85rem; margin:8px 0 2px; }
.tag { font-size:11px; background:var(--accent); color:#fff; border-radius:4px; padding:1px 6px; margin-left:6px;
       white-space:nowrap; }
.figures { display:flex; gap:8px; flex-wrap:wrap; align-content:flex-start; }
figure { margin:0; } figcaption { font-size:.8rem; color:var(--muted); text-align:center; }
figure img { height:220px; max-width:100%; object-fit:contain; border-radius:6px; display:block; }
figure.photo img { outline:3px solid var(--ok); }
.pick { display:flex; flex-wrap:wrap; gap:4px; align-items:center; margin:4px 0; }
.pick .label { color:var(--muted); margin-right:4px; font-size:.9rem; min-width:3.5em; }
.pick button { font:inherit; font-size:13px; border:1px solid var(--line); background:var(--bg); color:var(--fg);
               border-radius:6px; padding:3px 8px; cursor:pointer; }
.pick button.on { border:2px solid var(--accent); background:color-mix(in srgb, var(--accent) 12%, var(--bg)); }
.pick button img { display:block; height:84px; border-radius:4px; }
.examples { display:grid; grid-template-columns:repeat(auto-fill, minmax(250px, 1fr)); gap:10px; }
.example { border:1px dashed var(--muted); border-radius:10px; padding:10px; font-size:13px; color:var(--muted);
           background:var(--soft); }
.example .badge { display:block; width:max-content; font-size:11px; border:1px solid var(--muted); border-radius:10px;
                  padding:0 8px; margin-bottom:6px; }
.example img { width:100%; height:150px; object-fit:cover; border-radius:6px; display:block; margin-bottom:4px; }
.example b { color:var(--fg); font-weight:600; }
details.rest { margin-top:28px; } details.rest > summary { cursor:pointer; color:var(--muted); font-size:1rem; }
table.all { border-collapse:collapse; width:100%; font-size:13px; margin-top:8px; }
table.all td { border-bottom:1px solid var(--line); padding:3px 6px; vertical-align:top; }
.bar { position:fixed; left:0; right:0; bottom:0; background:var(--bg); border-top:1px solid var(--line);
       padding:10px 16px; display:flex; gap:16px; justify-content:center; align-items:center; z-index:5; }
.bar button { font:inherit; font-weight:600; background:var(--accent); color:#fff; border:0; border-radius:8px;
              padding:10px 16px; cursor:pointer; }
#done { color:var(--ok); }
#lightbox { position:fixed; inset:0; background:rgba(0,0,0,.85); display:flex; align-items:center;
            justify-content:center; cursor:zoom-out; z-index:9; }
#lightbox img { max-width:96vw; max-height:96vh; }
@media (max-width:720px) { .decision { grid-template-columns:1fr; } figure img { height:180px; } }
"""

# Große Ansicht der Bilder (Klick aufs Bild, Esc oder Klick schließt)
LIGHTBOX_SCRIPT = """
document.addEventListener('click', e => {
  const box = document.getElementById('lightbox');
  if (box) { box.remove(); e.preventDefault(); return; }
  const a = e.target.closest('a.zoom');
  if (!a || e.ctrlKey || e.metaKey) return;
  e.preventDefault();
  const div = document.createElement('div');
  div.id = 'lightbox';
  div.innerHTML = '<img alt="">';
  div.firstChild.src = a.href;
  document.body.append(div);
});
document.addEventListener('keydown', e => { if (e.key === 'Escape') document.getElementById('lightbox')?.remove(); });
"""

# Entscheidungen: vorausgewählt ist die Empfehlung (data-default); gespeichert werden nur Werte zu
# einer unveränderten Empfehlung - ändert sich die Empfehlung, gilt wieder sie.
DECIDE_SCRIPT = """
const PAGE = document.body.dataset;
const KEY = 'pruefseite:' + PAGE.kind + ':' + PAGE.album;
const state = JSON.parse(localStorage.getItem(KEY) || '{}');
const cards = [...document.querySelectorAll('.decision[data-key]')];
const hooks = window.pruefseite || {};
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const dflt = c => JSON.parse(c.dataset.default);
function values(c) {
  const saved = state[c.dataset.key];
  return saved && same(saved.base, dflt(c)) ? {...dflt(c), ...saved.values} : dflt(c);
}
function render(c) {
  const v = values(c);
  c.querySelectorAll('button[data-field]').forEach(b => b.classList.toggle('on', v[b.dataset.field] === b.dataset.value));
  c.querySelectorAll('input[type=radio][data-field]').forEach(r => {
    r.checked = v[r.dataset.field] === r.value; r.closest('.opt')?.classList.toggle('on', r.checked);
  });
  c.querySelectorAll('input[type=text][data-field], textarea[data-field], select[data-field]').forEach(e => {
    if (document.activeElement !== e) e.value = v[e.dataset.field] ?? '';
  });
  c.querySelectorAll('[data-show-when]').forEach(e => {
    const [field, value] = e.dataset.showWhen.split('='); e.hidden = v[field] !== value;
  });
  c.classList.toggle('changed', !same(v, dflt(c)));
}
function progress() {
  const own = cards.filter(c => c.classList.contains('changed')).length;
  const n = cards.filter(c => !c.closest('details.rest')).length;  // eingeklappt: schon entschieden
  document.getElementById('progress').textContent = `${n} ${n === 1 ? 'Entscheidung' : 'Entscheidungen'} · ` +
    (own ? `${own} von dir geändert, der Rest wie empfohlen` : 'alle wie empfohlen');
}
function set(c, field, value) {
  let v = {...values(c), [field]: value};
  if (hooks.onChange) v = hooks.onChange(field, v) || v;
  state[c.dataset.key] = {base: dflt(c), values: v};
  localStorage.setItem(KEY, JSON.stringify(state));
  render(c); progress();
}
document.addEventListener('click', e => {
  const b = e.target.closest('.decision button[data-field]'); if (!b) return;
  e.preventDefault(); set(b.closest('.decision'), b.dataset.field, b.dataset.value);
});
['change', 'input'].forEach(type => document.addEventListener(type, e => {
  const i = e.target.closest('.decision input[data-field], .decision textarea[data-field], .decision select[data-field]');
  if (i) set(i.closest('.decision'), i.dataset.field, i.value);
}));
document.getElementById('download').addEventListener('click', () => {
  const columns = PAGE.columns.split(',');
  const errors = cards.map(c => hooks.check ? hooks.check(c, values(c)) : null).filter(Boolean);
  if (errors.length) { alert('Bitte noch ergänzen:\\n' + errors.join('\\n')); return; }
  const rows = cards.flatMap(c => {
    const row = {...JSON.parse(c.dataset.fixed || '{}'), ...values(c)};
    return hooks.rows ? hooks.rows(c, row) : [row];
  });
  const q = v => /[",\\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v;
  const csv = [columns.join(','), ...rows.map(r => columns.map(k => q(String(r[k] ?? ''))).join(','))].join('\\n') + '\\n';
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([csv], {type: 'text/csv'}));
  a.download = PAGE.file; a.click();
  document.getElementById('done').hidden = false;
});
cards.forEach(render); progress();
"""


def esc(text: object) -> str:
    return html.escape(str(text), quote=True)


def _json_attr(data: dict) -> str:
    return esc(json.dumps(data, ensure_ascii=False))


def page_head(title: str, *, kind: str, album: str, file: str, columns: list[str], extra_style: str = "") -> str:
    """Kopf bis <body>; kind trennt die gespeicherten Klicks der Seiten, file/columns legen die Freigabe fest."""
    return (
        "<!doctype html><html lang='de'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{esc(title)} – {esc(album)}</title><style>{STYLE}{extra_style}</style></head>"
        f"<body data-kind='{esc(kind)}' data-album='{esc(album)}' data-file='{esc(file)}' "
        f"data-columns='{esc(','.join(columns))}'><h1>{esc(title)} – {esc(album)}</h1>"
    )


def status_box(count: int, singular: str, plural: str, sub: str = "") -> str:
    """„1 Rezept braucht deine Entscheidung.“ / „3 Rezepte brauchen …“."""
    what = f"{count} {singular} braucht" if count == 1 else f"{count} {plural} brauchen"
    hint = sub or "Meine Empfehlung ist vorausgewählt. Klick nur, wo du anderer Meinung bist, dann unten auf „Fertig“."
    return f"<div class='status'><b>{what} deine Entscheidung.</b><span class='sub'>{esc(hint)}</span></div>"


def heading(text: str, note: str = "") -> str:
    return f"<h2>{esc(text)}{f' <span class=count>{esc(note)}</span>' if note else ''}</h2>"


def figure(src: str, caption: str, css: str = "") -> str:
    return (
        f"<figure class='{css}'><a class='zoom' href='{esc(src)}' target='_blank'>"
        f"<img loading='lazy' src='{esc(src)}' alt='{esc(caption)}'></a><figcaption>{esc(caption)}</figcaption></figure>"
    )


def question(text: str) -> str:
    return f"<p class='question'><b>Frage:</b> {esc(text)}</p>"


def advice(text: str, label: str = "Meine Empfehlung") -> str:
    return f"<p class='advice'><b>{esc(label)}:</b> {esc(text)}</p>"


def options(field: str, choices: list[tuple[str, str]], recommended: str, extra: dict[str, str] | None = None) -> str:
    """Auswahl als Zeilen mit Radioknopf; die Empfehlung trägt das Schild „Empfehlung“. extra: HTML
    unter einer Option (z. B. Textfeld), nach Wert."""
    extra = extra or {}
    rows = []
    for value, label in choices:
        tag = "<span class='tag'>Empfehlung</span>" if value == recommended else ""
        more = f"<span class='extra'>{extra[value]}</span>" if value in extra else ""
        rows.append(
            f"<label class='opt'><input type='radio' data-field='{esc(field)}' value='{esc(value)}'>"
            f"<span>{esc(label)}{tag}{more}</span></label>"
        )
    return "".join(rows)


def decision_card(
    key: str, fixed: dict, default: dict, head: str, body: str, figures: str = "", below: str = ""
) -> str:
    """Eine Entscheidung: links Kopf und Text mit Optionen, rechts die Bilder, darunter optional eine
    breite Auswahl (z. B. Fotos). fixed: feste Spalten der Freigabezeile, default: Empfehlung je Feld."""
    return (
        f"<div class='decision{'' if figures else ' wide'}' data-key='{esc(key)}' data-fixed='{_json_attr(fixed)}' "
        f"data-default='{_json_attr(default)}'><div class='text'>{head}{body}</div>"
        f"<div class='figures'>{figures}</div>{f'<div class=below>{below}</div>' if below else ''}</div>"
    )


def card_head(ident: str, title: str, where: str = "") -> str:
    return f"<span class='id'>{esc(ident)}{f' · {esc(where)}' if where else ''}</span><h3>{esc(title)}</h3>"


def example_card(body: str, img: str | None = None) -> str:
    picture = f"<a class='zoom' href='{esc(img)}' target='_blank'><img loading='lazy' src='{esc(img)}' alt=''></a>"
    return (
        f"<div class='example'><span class='badge'>Beispiel · nichts zu tun</span>{picture if img else ''}{body}</div>"
    )


def examples(cards: list[str]) -> str:
    if not cards:
        return ""
    return heading("Beispiele", "– nur zum Ansehen, nichts zu tun") + f"<div class='examples'>{''.join(cards)}</div>"


def rest(summary: str, inner: str) -> str:
    return f"<details class='rest'><summary>{esc(summary)}</summary>{inner}</details>"


def page_end(file: str, script: str = "") -> str:
    """Feste Leiste mit Stand und Download, dann die Skripte; script (z. B. window.pruefseite = …)
    läuft vor dem gemeinsamen Skript."""
    return (
        f"<div class='bar'><span id='progress'></span><button id='download'>Fertig – {esc(file)} herunterladen"
        f"</button><span id='done' hidden>Liegt im Downloadordner – sag mir „fertig“.</span></div>"
        f"<script>{script}{LIGHTBOX_SCRIPT}{DECIDE_SCRIPT}</script></body></html>"
    )


# Freigabedateien: Name beginnt mit der Seite; der Browser hängt bei Wiederholung " (1)" an.
FILES = {
    "review": "review-freigabe.csv",
    "notizen": "notizen-freigabe.csv",
    "beschreibungen": "beschreibungen-freigabe.csv",
    "pruefung": "pruefung-freigabe.csv",
}
LEGACY_FILES = {"freigabe": "pruefung"}  # freigabe.csv von pruefung.html vor dem Umbau


def kind_of(filename: str) -> str | None:
    """Zu welcher Prüfseite eine heruntergeladene Freigabe gehört (am Dateinamen)."""
    name = filename.lower()
    for kind, file in FILES.items():
        if name.startswith(file.removesuffix(".csv")):
            return kind
    return next((kind for prefix, kind in LEGACY_FILES.items() if name.startswith(prefix)), None)


def newest_download(folder: Path) -> Path | None:
    """Jüngste Freigabedatei im Downloadordner."""
    files = [f for f in folder.glob("*freigabe*.csv") if kind_of(f.name)]
    return max(files, key=lambda f: f.stat().st_mtime, default=None)
