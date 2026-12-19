"""Neu angelegte Lebensmittel eines Imports freigeben: behalten oder auf ein vorhandenes abbilden.

collect(): die noch nicht freigegebenen neuen Lebensmittel mit ihren Rezeptzeilen und ähnlichen
vorhandenen Einträgen. propose(): Vorschlag des Sprachmodells (gecacht). write_review(): lokale
Prüfseite, Freigabe als CSV in den Downloadordner. apply(): Freigabe übernehmen -
`approved_foods.csv` (behalten) bzw. `food_aliases.csv` (zuordnen, Name korrigieren); die
betroffenen Rezepte werden danach mit refresh neu zerlegt.
"""

import csv
import hashlib
import html
import json
import re
from difflib import SequenceMatcher
from pathlib import Path

from .audit import PROBLEMS
from .ingredients import FOOD_ALIASES_FILE, LIGATURES, load_food_aliases
from .mealie import Mealie
from .naming import name_key, squeezed
from .reparse import show

APPROVED_FILE = Path(__file__).with_name("approved_foods.csv")  # vom Nutzer behaltene neue Lebensmittel
MAX_CANDIDATES = 8
# Erklärung der Prüffunde in Alltagssprache (Kürzel aus audit.PROBLEMS)
PROBLEM_TEXT = {
    **PROBLEMS,
    "Text verloren": "Ein Teil der Buchzeile fehlt in Mealie",
    "Alternative fehlt": "Die Alternative („oder …“) fehlt in Mealie",
    "Spanne fehlt": "Die Spanne (z. B. „1–2“) fehlt in Mealie",
    "Menge fehlt": "Die Zeile beginnt mit einer Zahl, in Mealie steht keine Menge",
    "Zutaten aus Zubereitung?": "Die Zutaten stammen wohl aus der Zubereitung, nicht aus der gedruckten Liste",
}


# Claudes Vorsortierung der auffälligen Zeilen (Schritt 6): recipe,line,decision(ok|fix),replacement,reason
FINDING_HINTS_FILE = "finding_hints.csv"


def load_finding_hints(path: Path) -> dict[tuple[str, str], dict]:
    """(Rezept, Buchzeile) -> {decision, replacement, reason}; leer ohne Datei."""
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as f:
        return {(r["recipe"].strip().upper(), r["line"].strip()): r for r in csv.DictReader(f)}


# Claudes Empfehlung zu neuen Lebensmitteln, überschreibt den Modellvorschlag: name,decision(keep|map|rename),target,note,reason
FOOD_HINTS_FILE = "food_hints.csv"


def with_food_hints(proposals: dict[str, dict], path: Path) -> dict[str, dict]:
    """Modellvorschläge mit Claudes Empfehlungen aus food_hints.csv überschreiben."""
    if not path.exists():
        return proposals
    with path.open(newline="", encoding="utf-8") as f:
        hints = {r["name"].strip(): r for r in csv.DictReader(f)}
    result = dict(proposals)
    for name, h in hints.items():
        if name in result:
            result[name] = {
                "action": h["decision"].strip(),
                "target": h["target"].strip(),
                "note": h["note"].strip(),
                "reason": h["reason"].strip(),
                "settled": not _ask(h),  # von Claude geprüft: keine Frage an den Nutzer
            }
    return result


def _ask(hint: dict) -> bool:
    """Optionale Spalte ask=ja: Empfehlung steht, aber der Nutzer soll entscheiden."""
    return (hint.get("ask") or "").strip().lower() in ("ja", "1", "yes")


def load_approved(path: Path = APPROVED_FILE) -> set[str]:
    if not path.exists():
        return set()
    with path.open(newline="", encoding="utf-8") as f:
        return {name_key(row["name"]) for row in csv.DictReader(f)}


# Reste alter Importe ("Gemüsezwiebel (n)", "Handvoll frische Petersilie", "dünner, weißer Spargel")
# sind keine guten Ziele
BROKEN = re.compile(r"[(),/\d]|^(ein|eine|einige|etwas|handvoll|zweig|dünner|eher|saft|mit|vom|aus)\b", re.IGNORECASE)


def usable(name: str) -> bool:
    return bool(name) and not BROKEN.search(name) and len(name.split()) <= 3


def candidates(name: str, foods: list[dict], aliases: dict, exclude: set[str]) -> list[str]:
    """Vorhandene Lebensmittel, die gemeint sein könnten: gleiches Grundwort ("Spinatsalat" ->
    Spinat, "Fetakäse aus Schafsmilch" -> Feta über food_aliases.csv), ähnliche Schreibweise."""
    words = [w for w in re.findall(r"[^\W\d_][\w-]*", name) if len(w) >= 3]
    targets = {name_key(aliases[name_key(w)][0]) for w in words + [name] if name_key(w) in aliases}
    scored = []
    for food in foods:
        other = food["name"].strip()
        key = name_key(other)
        if not usable(other) or key in exclude or key == name_key(name):
            continue
        score = 0.0
        if key in targets:
            score = 3
        elif len(key) >= 4 and any(
            squeezed(w).endswith(squeezed(other)) or squeezed(w).startswith(squeezed(other)) for w in words
        ):
            score = 2 + len(key) / 100  # längeres Grundwort ist genauer ("Babyspinat" vor "Spinat")
        elif any(len(w) >= 4 and squeezed(other).endswith(squeezed(w)) for w in words):
            score = 1.5
        elif len(key) >= 5 and any(squeezed(other) in squeezed(w) for w in words):
            score = 1.2 + len(key) / 100  # "Baby-Blattspinatsalat" enthält "Spinat"
        else:
            ratio = SequenceMatcher(None, squeezed(name), squeezed(other)).ratio()
            score = ratio if ratio >= 0.75 else 0
        if score:
            scored.append((score, other))
    return [other for _, other in sorted(scored, key=lambda x: (-x[0], x[1]))[:MAX_CANDIDATES]]


def collect(mealie: Mealie, state: dict, approved: set[str], aliases: dict) -> list[dict]:
    """Neue Lebensmittel dieses Albums, die weder behalten noch zugeordnet sind, mit ihren Zeilen."""
    foods = mealie.organizers("foods")
    existing = {f["id"]: f for f in foods}
    open_items = {
        f["id"]: existing[f["id"]]
        for f in state.get("created_foods", [])
        if f["id"] in existing
        and name_key(existing[f["id"]]["name"]) not in approved
        and name_key(existing[f["id"]]["name"]) not in aliases
    }
    lines: dict[str, list[dict]] = {food_id: [] for food_id in open_items}
    for recipe_id, slug in sorted(state.get("recipes", {}).items()):
        for row in mealie.recipe(slug).get("recipeIngredient") or []:
            food_id = (row.get("food") or {}).get("id")
            if food_id in lines:
                lines[food_id].append({"recipe": recipe_id, "line": row.get("originalText") or "", "now": show(row)})
    unreviewed = {name_key(f["name"]) for f in open_items.values()}
    return [
        {
            "id": food_id,
            "name": food["name"].strip(),
            "plural": food.get("pluralName"),
            "lines": lines[food_id],
            "candidates": candidates(food["name"].strip(), foods, aliases, unreviewed),
        }
        for food_id, food in sorted(open_items.items(), key=lambda x: x[1]["name"].casefold())
        if lines[food_id]
    ]


def propose(items: list[dict], ask, cache_dir: Path) -> dict[str, dict]:
    """Vorschlag pro Lebensmittel (Name -> {action, target, note, reason}), gecacht."""
    if not items:
        return {}
    payload = [
        {"name": i["name"], "lines": [x["line"] for x in i["lines"][:3]], "candidates": i["candidates"]} for i in items
    ]
    key = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached = cache_dir / f"new-foods-{key}.json"
    if not cached.exists():
        cached.write_text(json.dumps(ask(payload), ensure_ascii=False, indent=1))
    answer = json.loads(cached.read_text())
    proposals = {}
    for item in items:
        found = next((a for a in answer["items"] if a["name"] == item["name"]), None)
        if found and found["action"] == "map" and found["target"] not in item["candidates"]:
            found = {**found, "action": "keep", "reason": f"Vorschlag „{found['target']}“ ist kein Kandidat"}
        proposals[item["name"]] = found or {"action": "keep", "target": None, "note": "", "reason": "kein Vorschlag"}
    return proposals


STYLE = """
:root { --bg:#fff; --fg:#1d1d1f; --muted:#6e6e73; --card:#f5f5f7; --line:#d2d2d7; --accent:#0a66c2;
        --ok:#1a7f37; --okbg:#e8f5ec; --warn:#9a6700; --warnbg:#fff4d6; }
@media (prefers-color-scheme: dark) {
  :root { --bg:#161617; --fg:#f5f5f7; --muted:#a1a1a6; --card:#232325; --line:#3a3a3c; --accent:#4ea1ff;
          --ok:#3fb950; --okbg:#12261a; --warn:#d29922; --warnbg:#2b2210; }
}
[hidden] { display:none !important; }
body { background:var(--bg); color:var(--fg); font:15px/1.45 system-ui,sans-serif; margin:0 auto;
       padding:0 16px 80px; max-width:980px; }
h1 { font-size:1.4rem; margin:18px 0 6px; } small, .muted { color:var(--muted); }
.steps { background:var(--card); border-radius:12px; padding:12px 16px 12px 36px; margin:10px 0 16px; }
.steps li { margin:3px 0; }
#bar { position:sticky; top:0; z-index:2; background:var(--bg); padding:10px 0; border-bottom:1px solid var(--line);
       display:flex; gap:12px; flex-wrap:wrap; align-items:center; }
#progress { font-weight:600; } #progress.done { color:var(--ok); }
button { font:inherit; padding:6px 12px; border-radius:8px; border:1px solid var(--line); background:var(--card);
         color:var(--fg); cursor:pointer; }
button.primary { background:var(--accent); border-color:var(--accent); color:#fff; font-weight:600; }
#done { background:var(--okbg); border:1px solid var(--ok); border-radius:10px; padding:10px 14px; margin:12px 0; }
h2.section { font-size:1.2rem; margin:26px 0 2px; }
h2.section .count { font-weight:400; color:var(--muted); font-size:1rem; }
.intro { color:var(--muted); margin:2px 0 10px; }
.item { border:2px solid var(--line); border-radius:12px; padding:12px 14px; margin:12px 0; }
.head { display:flex; justify-content:space-between; gap:10px; align-items:baseline; }
.head h3 { margin:0; font-size:1.1rem; }
.compare { display:grid; grid-template-columns:max-content 1fr; gap:2px 10px; margin:8px 0; }
.compare dt { color:var(--muted); } .compare dd { margin:0; }
.problem { background:var(--warnbg); color:var(--warn); border-radius:6px; padding:2px 8px; display:inline-block;
           margin:2px 0 6px; font-size:.92rem; }
.question { font-weight:600; margin:10px 0 4px; }
.option { display:block; border:1px solid var(--line); border-radius:10px; padding:8px 10px; margin:6px 0;
          cursor:pointer; }
.option:has(input:checked) { border-color:var(--accent); box-shadow:0 0 0 1px var(--accent); }
.option .extra { margin:6px 0 0 24px; display:none; gap:8px; flex-wrap:wrap; align-items:center; }
.option:has(input:checked) .extra { display:flex; }
.badge { background:var(--accent); color:#fff; border-radius:6px; padding:0 6px; font-size:.8rem; margin-left:6px; }
.why { color:var(--muted); font-size:.9rem; margin-top:6px; }
input[type=text], select { font:inherit; padding:4px 8px; border-radius:6px; border:1px solid var(--line);
       background:var(--bg); color:var(--fg); }
input.wide { width:100%; box-sizing:border-box; }
.uses { margin:6px 0; padding-left:0; list-style:none; }
.label { color:var(--muted); font-size:.85rem; margin:8px 0 2px; }
.bookline { font-size:1.02rem; }
table.parts { border-collapse:collapse; font-size:.95rem; }
table.parts th { text-align:left; color:var(--muted); font-weight:400; font-size:.85rem; padding:0 14px 0 0; }
table.parts td { padding:2px 14px 2px 0; vertical-align:top; }
.advice { background:var(--card); border-radius:8px; padding:6px 10px; margin:8px 0 2px; }
.option small { flex-basis:100%; }
.uses li { margin:3px 0; }
.status { font-size:1.15rem; padding:12px 16px; border-radius:10px; margin:12px 0; display:flex; gap:12px;
          flex-wrap:wrap; align-items:center; position:sticky; top:0; z-index:2; }
.status.todo { background:var(--warnbg); border:2px solid var(--warn); }
.status .sub { font-size:.9rem; color:var(--muted); flex-basis:100%; }
.item.ask { border:3px solid var(--warn); box-shadow:0 2px 10px rgba(0,0,0,.12); }
.item.decided { border-color:var(--accent); }
.item.decided .state::before { content:"von dir geändert"; color:var(--accent); font-weight:600; }
.examples { display:grid; grid-template-columns:repeat(auto-fill, minmax(280px, 1fr)); gap:10px; }
.example { border:1px dashed var(--muted); border-radius:10px; padding:8px 10px; font-size:13px; color:var(--muted); }
.example b { color:var(--fg); font-weight:600; }
.example .tag { display:inline-block; font-size:11px; padding:0 6px; border-radius:8px; border:1px solid var(--muted);
                margin-bottom:4px; }
details.rest { margin-top:24px; } details.rest > summary { cursor:pointer; color:var(--muted); font-size:1rem; }
"""

SCRIPT = """
const KEY = 'pruefung:' + document.body.dataset.album;
const saved = JSON.parse(localStorage.getItem(KEY) || '{}');
const items = [...document.querySelectorAll('.item')];
function choice(item) { const r = item.querySelector('input[type=radio]:checked'); return r ? r.value : null; }
function save() {
  const state = {};
  items.forEach(item => {
    state[item.dataset.key] = {
      decided: item.classList.contains('decided'), choice: choice(item),
      values: [...item.querySelectorAll('input[type=text], select')].map(e => e.value),
    };
  });
  localStorage.setItem(KEY, JSON.stringify(state));
}
function update() {
  const own = items.filter(i => i.classList.contains('decided')).length;
  document.getElementById('progress').textContent = own ? `${own} von dir geändert` : '';
  items.forEach(item => {
    const select = item.querySelector('select.target');
    if (select) item.querySelector('input.other').hidden = select.value !== '__other';
  });
  save();
}
items.forEach(item => {
  const old = saved[item.dataset.key];
  if (old && old.decided) {  // nur echte Entscheidungen; sonst gilt der (vielleicht neue) Vorschlag
    if (old.choice) { const r = item.querySelector(`input[type=radio][value="${old.choice}"]`); if (r) r.checked = true; }
    item.querySelectorAll('input[type=text], select').forEach((e, n) => { if (old.values[n] !== undefined) e.value = old.values[n]; });
    item.classList.toggle('decided', old.decided);
  }
  item.querySelectorAll('input, select').forEach(e => {
    e.addEventListener('change', () => { item.classList.add('decided'); update(); });
    e.addEventListener('input', () => { item.classList.add('decided'); update(); });
  });
});
function target(item) {
  const select = item.querySelector('select.target');
  return select.value === '__other' ? item.querySelector('input.other').value.trim() : select.value;
}
document.getElementById('dl').onclick = () => {
  const rows = [], errors = [];
  items.forEach(item => {
    const name = item.dataset.name, c = choice(item);
    if (item.dataset.kind === 'fix') {
      const value = item.querySelector('input.fix').value.trim();
      if (c === 'fix' && value && value !== item.dataset.line) rows.push(['fix', item.dataset.line, value, item.dataset.recipe]);
      return;
    }
    if (c === 'keep') rows.push(['keep', name, '', '']);
    if (c === 'map') {
      const t = target(item);
      if (!t) errors.push(`„${name}“: vorhandenes Lebensmittel fehlt`);
      rows.push(['map', name, t, item.querySelector('input.note').value.trim()]);
    }
    if (c === 'rename') {
      const t = item.querySelector('input.rename').value.trim();
      if (!t || t === name) errors.push(`„${name}“: neuen Namen eintragen`);
      rows.push(['rename', name, t, '']);
    }
  });
  if (errors.length) { alert('Bitte noch ergänzen:\\n' + errors.join('\\n')); return; }
  const q = v => /[",\\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v;
  const csv = 'decision,name,target,note\\n' + rows.map(r => r.map(q).join(',')).join('\\n') + '\\n';
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([csv], {type: 'text/csv'}));
  a.download = 'freigabe.csv';
  a.click();
  document.getElementById('done').hidden = false;
  document.getElementById('done').scrollIntoView({behavior: 'smooth'});
};
update();
"""


def _option(group: str, value: str, label: str, checked: bool, proposed: bool, extra: str = "") -> str:
    badge = '<span class="badge">Vorschlag</span>' if proposed else ""
    return (
        f'<label class="option"><input type="radio" name="{group}" value="{value}"{" checked" if checked else ""}> '
        f"{label}{badge}{f'<span class=extra>{extra}</span>' if extra else ''}</label>"
    )


def _parts_table(parts: list[dict]) -> str:
    esc = html.escape
    head = "<tr><th>Menge</th><th>Einheit</th><th>Lebensmittel</th><th>Hinweis</th></tr>"
    body = "".join(
        f"<tr><td>{esc(p['quantity']) or '–'}</td><td>{esc(p['unit']) or '–'}</td>"
        f"<td><b>{esc(p['food']) or '–'}</b></td><td>{esc(p['note']) or '–'}</td></tr>"
        for p in parts
    )
    return f'<table class="parts">{head}{body}</table>'


def _fix_item(n: int, f: dict, hint: dict | None, ask: bool = False) -> str:
    esc = html.escape
    problems = "".join(f'<span class="problem">{esc(PROBLEM_TEXT.get(p, p))}</span> ' for p in f["problems"])
    group = f"f{n}"
    fix = bool(hint and hint.get("decision") == "fix" and hint.get("replacement"))
    replacement = hint["replacement"] if fix else f["line"]
    result = _parts_table(f["parts"]) if f.get("parts") else f"<p>{esc(f['now'])}</p>"
    advice = (
        f'<div class="advice"><b>Empfehlung:</b> '
        f"{'neu zerlegen mit der geänderten Zeile' if fix else 'so lassen'} – {esc(hint.get('reason') or '')}</div>"
        if hint
        else ""
    )
    return (
        f'<div class="item{" ask" if ask else ""}" data-kind="fix" data-key="fix:{esc(f["recipe"])}:{esc(f["line"])}" '
        f'data-recipe="{esc(f["recipe"])}" data-line="{esc(f["line"])}">'
        f'<div class="head"><h3>{esc(f["recipe"])} · {esc(f["name"])}</h3><span class="state"></span></div>'
        f'<div class="label">Zeile im Buch</div><div class="bookline">{esc(f["line"])}</div>'
        f'<div class="label">So steht sie jetzt in Mealie</div>{result}'
        f'<div class="label">Auffällig</div>{problems}{advice}'
        f'<div class="question">Was soll passieren?</div>'
        + _option(group, "ok", "So lassen – das Ergebnis oben ist in Ordnung", not fix, hint is not None and not fix)
        + _option(
            group,
            "fix",
            "Neu zerlegen mit dieser geänderten Zeile:",
            fix,
            fix,
            f'<input type="text" class="fix wide" value="{esc(replacement)}">'
            f"<small>Die Zeile wird dann so gelesen, als stünde sie so im Buch. Schreib sie so, dass "
            f"vorne Menge und Einheit stehen, dann das Lebensmittel und Zusätze in Klammern, z. B. "
            f"„1–2 TL Chili-Ingwer-Paste (oder Rayu-Chili-Öl)“. Im Rezept bleibt der Buchtext sichtbar.</small>",
        )
        + "</div>"
    )


def _food_item(n: int, item: dict, proposal: dict, ask: bool = False) -> str:
    esc = html.escape
    action = proposal["action"]
    group = f"d{n}"
    choices = list(item["candidates"])
    if action == "map" and proposal.get("target") and proposal["target"] not in choices:
        choices.insert(0, proposal["target"])  # Empfehlung, die nicht unter den Kandidaten ist
    options = [
        f'<option value="{esc(c)}"{" selected" if c == proposal.get("target") else ""}>{esc(c)}</option>'
        for c in choices
    ]
    options.append('<option value="__other">anderes …</option>')
    uses = "".join(
        f"<li><small>{esc(x['recipe'])}</small> {esc(x['line'])}<br><small>→ in Mealie: {esc(x['now'])}</small></li>"
        for x in item["lines"]
    )
    plural = (
        f" <small>(Mehrzahl: {esc(item['plural'])})</small>"
        if item.get("plural") and item["plural"] != item["name"]
        else ""
    )
    target = esc(proposal.get("target") or "")
    reason = esc(proposal.get("reason") or "")
    what = {"map": f"dasselbe wie „{target}“", "rename": f"Name korrigieren zu „{target}“"}.get(action, "neu anlegen")
    why = f"Vorschlag: {what} – {reason}"
    map_extra = (
        f'<select class="target">{"".join(options)}</select>'
        f'<input type="text" class="other" list="foods" placeholder="Name des vorhandenen Lebensmittels" hidden>'
        f"<small>Hinweis an der Zutat (optional):</small>"
        f'<input type="text" class="note" placeholder="z. B. gelb" value="{esc(proposal.get("note") or "")}">'
    )
    return (
        f'<div class="item{" ask" if ask else ""}" data-kind="food" data-key="food:{esc(item["name"])}" data-name="{esc(item["name"])}">'
        f'<div class="head"><h3>„{esc(item["name"])}“{plural}</h3><span class="state"></span></div>'
        f'<ul class="uses">{uses}</ul>'
        f'<div class="question">Was ist „{esc(item["name"])}“?</div>'
        + _option(
            group, "keep", "Ein eigenes Lebensmittel – so anlegen, wie es heißt", action == "keep", action == "keep"
        )
        + _option(
            group, "map", "Dasselbe wie ein vorhandenes Lebensmittel:", action == "map", action == "map", map_extra
        )
        + _option(
            group,
            "rename",
            "Ein eigenes Lebensmittel, aber der Name ist falsch – richtig heißt es:",
            action == "rename",
            action == "rename",
            f'<input type="text" class="rename" placeholder="z. B. Tsukemono" '
            f'value="{esc(proposal["target"] if action == "rename" else item["name"])}">',
        )
        + f'<div class="why">{why}</div></div>'
    )


EXAMPLES = 5  # so viele geklärte Fälle zeigt die Seite offen als Beispiel
RECOMMENDED = "empfehlungen"  # review-foods --apply empfehlungen: Claudes Empfehlungen ohne Seite übernehmen


def _finding_hint(f: dict, hints: dict) -> dict | None:
    return hints.get((f["recipe"].upper(), f["line"].strip()))


def open_cases(items: list[dict], proposals: dict[str, dict], findings: list[dict], hints: dict) -> list[str]:
    """Was der Nutzer entscheiden muss: Funde ohne/mit ask-Empfehlung, Lebensmittel ohne geprüfte Empfehlung."""
    cases = [f"{f['recipe']}: {f['line']}" for f in findings if (h := _finding_hint(f, hints)) is None or _ask(h)]
    return cases + [i["name"] for i in items if not proposals.get(i["name"], {}).get("settled")]


def recommended_rows(items: list[dict], proposals: dict[str, dict], findings: list[dict], hints: dict) -> list[dict]:
    """Die Freigabe, die die Seite mit lauter vorausgewählten Empfehlungen herunterladen würde."""
    rows = []
    for f in findings:
        h = _finding_hint(f, hints)
        if h and h["decision"] == "fix" and h.get("replacement"):
            rows.append({"decision": "fix", "name": f["line"], "target": h["replacement"], "note": f["recipe"]})
    for item in items:
        p = proposals[item["name"]]
        target = "" if p["action"] == "keep" else p.get("target") or ""
        note = p.get("note") or "" if p["action"] == "map" else ""
        rows.append({"decision": p["action"], "name": item["name"], "target": target, "note": note})
    return rows


def _fix_example(f: dict, hint: dict) -> str:
    esc = html.escape
    what = f"neu zerlegen als „{esc(hint['replacement'])}“" if hint["decision"] == "fix" else "so lassen"
    return (
        f'<div class="example"><span class="tag">Beispiel · nichts zu tun</span><br>'
        f"<b>{esc(f['line'])}</b><br>{esc(f['recipe'])} · {esc(f['name'])}<br>"
        f"Meine Entscheidung: {what} – {esc(hint.get('reason') or '')}</div>"
    )


def _food_example(item: dict, proposal: dict) -> str:
    esc = html.escape
    target = esc(proposal.get("target") or "")
    what = {"map": f"dasselbe wie „{target}“", "rename": f"umbenennen in „{target}“"}.get(
        proposal["action"], "neu anlegen"
    )
    line = esc(item["lines"][0]["line"]) if item["lines"] else ""
    return (
        f'<div class="example"><span class="tag">Beispiel · nichts zu tun</span><br>'
        f"<b>„{esc(item['name'])}“</b> → {what}<br>{line}<br>{esc(proposal.get('reason') or '')}</div>"
    )


def _spread(entries: list, count: int) -> list:
    step = max(len(entries) // count, 1)
    return entries[::step][:count]


def write_review(
    items: list[dict],
    proposals: dict[str, dict],
    all_foods: list[str],
    album: str,
    target: Path,
    findings: list[dict] | None = None,
    hints: dict[tuple[str, str], dict] | None = None,
) -> int:
    """Gemeinsame Prüfseite für Zutaten mit Funden und neue Lebensmittel, aufgebaut wie review.html:
    oben nur, was der Nutzer entscheiden soll; was Claude geprüft hat (finding_hints.csv,
    food_hints.csv), zeigt die Seite an wenigen Beispielen und sonst eingeklappt. Vorausgewählt ist
    überall die Empfehlung; die Freigabedatei enthält alles.

    Gibt es nichts zu entscheiden, schreibt sie keine Seite (eine alte wird entfernt) - dann gelten
    die Empfehlungen (review-foods --apply empfehlungen). Gibt die Zahl der offenen Fälle zurück."""
    esc = html.escape
    if not open_cases(items, proposals, findings or [], hints or {}):
        target.unlink(missing_ok=True)
        return 0
    findings = findings or []
    default = {"action": "keep", "target": None, "note": "", "reason": ""}
    hints = hints or {}

    asked, settled, examples = [], [], []
    for n, f in enumerate(findings):
        hint = hints.get((f["recipe"].upper(), f["line"].strip()))
        ask = hint is None or _ask(hint)
        (asked if ask else settled).append(_fix_item(n, f, hint, ask))
        if not ask:
            examples.append(_fix_example(f, hint))
    food_examples = []
    for n, item in enumerate(items):
        proposal = proposals.get(item["name"], default)
        ask = not proposal.get("settled")
        (asked if ask else settled).append(_food_item(n, item, proposal, ask))
        if not ask:
            food_examples.append(_food_example(item, proposal))
    # Beispiele aus beiden Arten, gleichmäßig verteilt
    shown = _spread(examples, (EXAMPLES + 1) // 2) + _spread(food_examples, EXAMPLES // 2)
    shown = (shown + _spread(examples + food_examples, EXAMPLES))[:EXAMPLES] if len(shown) < EXAMPLES else shown
    shown = list(dict.fromkeys(shown))

    button = '<button id="dl" class="primary">Fertig – freigabe.csv herunterladen</button><span id="progress"></span>'
    status = (
        f'<div class="status todo"><b>{len(asked)} {"Fall braucht" if len(asked) == 1 else "Fälle brauchen"} '
        f"deine Entscheidung.</b>{button}<span class=sub>Meine Empfehlung ist vorausgewählt. Klick nur, wo "
        f"du anderer Meinung bist. Die übrigen {len(settled)} habe ich geprüft und entschieden.</span></div>"
        f'<h2 class="section">Deine Entscheidung <span class="count">({len(asked)})</span></h2>' + "".join(asked)
    )
    example_html = (
        f'<h2 class="section">Beispiele <span class="count">– nur zum Ansehen, nichts zu tun</span></h2>'
        f'<div class="examples">{"".join(shown)}</div>'
        if shown
        else ""
    )
    rest = (
        f'<details class="rest"><summary>Alle {len(settled)} von mir entschiedenen Fälle – nur öffnen, wenn du '
        f"etwas ändern willst</summary>{''.join(settled)}</details>"
        if settled
        else ""
    )
    datalist = "".join(f'<option value="{esc(f)}">' for f in all_foods)
    target.write_text(
        f'<!doctype html><html lang="de"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>Prüfung {esc(album)}</title><style>{STYLE}</style></head>"
        f'<body data-album="{esc(album)}">'
        f"<h1>Zutaten prüfen – {esc(album)}</h1>{status}"
        f'<div id="done" hidden><b>Fertig:</b> <code>freigabe.csv</code> liegt im Downloadordner. '
        f"Sag Claude jetzt „Freigabe ist da“.</div>"
        f"{example_html}{rest}"
        f'<datalist id="foods">{datalist}</datalist><script>{SCRIPT}</script></body></html>'
    )
    return len(asked)


def apply_line_fixes(rows: list[dict], path: Path) -> list[str]:
    """Zeilen mit decision=fix (name=Originalzeile, target=Ersatz, note=Rezept) an
    line_fixes.csv anhängen; gibt die betroffenen Rezepte zurück."""
    fixes = [r for r in rows if r["decision"] == "fix" and r["target"].strip()]
    if not fixes:
        return []
    new_file = not path.exists()
    existing = set() if new_file else {tuple(r) for r in csv.reader(path.open(encoding="utf-8"))}
    with path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        if new_file:
            writer.writerow(["recipe", "line", "replacement"])
        for r in fixes:
            row = (r["note"].strip().upper(), r["name"].strip(), r["target"].strip())
            if row not in existing:
                writer.writerow(row)
                existing.add(row)
    return sorted({r["note"].strip().upper() for r in fixes})


def apply(
    rows: list[dict],
    food_names: set[str],
    approved_file: Path = APPROVED_FILE,
    aliases_file: Path = FOOD_ALIASES_FILE,
    plurals: dict[str, str] | None = None,
) -> tuple[list[str], list[str], list[str]]:
    """Freigabe übernehmen; gibt (behalten, zugeordnet, umbenannt) zurück. Ziel einer Zuordnung muss
    es in Mealie geben; ein neuer Name (rename) wird als Zuordnung eingetragen und gleich freigegeben,
    das Lebensmittel entsteht beim Neuzerlegen. plurals (name_key -> Mehrzahl, aus new-foods.json):
    die Zuordnung gilt auch für die Mehrzahl - die Alias-Suche sieht den Namen vor der Einzahl-Form
    („Limettenblätter“, Buch 6)."""
    approved, aliases = load_approved(approved_file), load_food_aliases(aliases_file)
    bad = [r["name"] for r in rows if r["decision"] == "map" and name_key(r["target"]) not in food_names]
    if bad:
        raise SystemExit("Zuordnung auf unbekanntes Lebensmittel: " + ", ".join(bad))
    empty = [r["name"] for r in rows if r["decision"] == "rename" and not r["target"].strip()]
    if empty:
        raise SystemExit("Neuer Name fehlt: " + ", ".join(empty))
    kept, mapped, renamed = [], [], []
    with (
        approved_file.open("a", newline="", encoding="utf-8") as keep_f,
        aliases_file.open("a", newline="", encoding="utf-8") as alias_f,
    ):
        keep_w, alias_w = csv.writer(keep_f, lineterminator="\n"), csv.writer(alias_f, lineterminator="\n")
        for row in rows:
            name = row["name"].strip().translate(LIGATURES)  # so heißt es beim nächsten Import
            target = row["target"].strip()
            if row["decision"] == "keep" and name_key(name) not in approved:
                keep_w.writerow([name])
                approved.add(name_key(name))
                kept.append(name)
            elif row["decision"] == "map" and name_key(name) not in aliases:
                alias_w.writerow([name, target, row["note"].strip()])
                aliases[name_key(name)] = (target, row["note"].strip())
                plural = (plurals or {}).get(name_key(name), "").strip()
                if plural and name_key(plural) not in aliases:
                    alias_w.writerow([plural, target, row["note"].strip()])
                    aliases[name_key(plural)] = (target, row["note"].strip())
                mapped.append(name)
            elif row["decision"] == "rename" and name_key(name) not in aliases:
                alias_w.writerow([name, target, ""])
                if name_key(target) not in approved:
                    keep_w.writerow([target])
                    approved.add(name_key(target))
                renamed.append(name)
    return kept, mapped, renamed
