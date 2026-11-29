"""Neu angelegte Lebensmittel eines Imports freigeben: behalten oder auf ein vorhandenes abbilden.

collect(): die noch nicht freigegebenen neuen Lebensmittel mit ihren Rezeptzeilen und ähnlichen
vorhandenen Einträgen. propose(): Vorschlag des Sprachmodells (gecacht). write_review(): lokale
Prüfseite, Freigabe als CSV in den Downloadordner. apply(): Freigabe übernehmen -
`approved_foods.csv` (behalten) bzw. `food_aliases.csv` (zuordnen); die betroffenen Rezepte
werden danach mit rollback/import --only neu angelegt.
"""

import csv
import hashlib
import html
import json
import re
from difflib import SequenceMatcher
from pathlib import Path

from .importer import FOOD_ALIASES_FILE, LIGATURES, load_food_aliases
from .mealie import Mealie
from .reparse import show

APPROVED_FILE = Path(__file__).with_name("approved_foods.csv")  # vom Nutzer behaltene neue Lebensmittel
MAX_CANDIDATES = 8


def load_approved(path: Path = APPROVED_FILE) -> set[str]:
    if not path.exists():
        return set()
    with path.open(newline="", encoding="utf-8") as f:
        return {row["name"].strip().casefold() for row in csv.DictReader(f)}


# Reste alter Importe ("Gemüsezwiebel (n)", "Handvoll frische Petersilie", "dünner, weißer Spargel")
# sind keine guten Ziele
BROKEN = re.compile(r"[(),/\d]|^(ein|eine|einige|etwas|handvoll|zweig|dünner|eher|saft|mit|vom|aus)\b", re.IGNORECASE)


def usable(name: str) -> bool:
    return bool(name) and not BROKEN.search(name) and len(name.split()) <= 3


def _plain(text: str) -> str:
    return text.casefold().replace("-", "").replace(" ", "")


def candidates(name: str, foods: list[dict], aliases: dict, exclude: set[str]) -> list[str]:
    """Vorhandene Lebensmittel, die gemeint sein könnten: gleiches Grundwort ("Spinatsalat" ->
    Spinat, "Fetakäse aus Schafsmilch" -> Feta über food_aliases.csv), ähnliche Schreibweise."""
    words = [w for w in re.findall(r"[^\W\d_][\w-]*", name) if len(w) >= 3]
    targets = {aliases[w.casefold()][0].casefold() for w in words + [name] if w.casefold() in aliases}
    scored = []
    for food in foods:
        other = food["name"].strip()
        key = other.casefold()
        if not usable(other) or key in exclude or key == name.casefold():
            continue
        score = 0.0
        if key in targets:
            score = 3
        elif len(key) >= 4 and any(
            _plain(w).endswith(_plain(other)) or _plain(w).startswith(_plain(other)) for w in words
        ):
            score = 2 + len(key) / 100  # längeres Grundwort ist genauer ("Babyspinat" vor "Spinat")
        elif any(len(w) >= 4 and _plain(other).endswith(_plain(w)) for w in words):
            score = 1.5
        elif len(key) >= 5 and any(_plain(other) in _plain(w) for w in words):
            score = 1.2 + len(key) / 100  # "Baby-Blattspinatsalat" enthält "Spinat"
        else:
            ratio = SequenceMatcher(None, _plain(name), _plain(other)).ratio()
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
        and existing[f["id"]]["name"].strip().casefold() not in approved
        and existing[f["id"]]["name"].strip().casefold() not in aliases
    }
    lines: dict[str, list[dict]] = {food_id: [] for food_id in open_items}
    for recipe_id, slug in sorted(state.get("recipes", {}).items()):
        for row in mealie.recipe(slug).get("recipeIngredient") or []:
            food_id = (row.get("food") or {}).get("id")
            if food_id in lines:
                lines[food_id].append({"recipe": recipe_id, "line": row.get("originalText") or "", "now": show(row)})
    unreviewed = {f["name"].strip().casefold() for f in open_items.values()}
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
:root { --bg:#fff; --fg:#1d1d1f; --muted:#6e6e73; --card:#f5f5f7; --line:#d2d2d7; --accent:#0a66c2; }
@media (prefers-color-scheme: dark) {
  :root { --bg:#161617; --fg:#f5f5f7; --muted:#a1a1a6; --card:#232325; --line:#3a3a3c; --accent:#4ea1ff; }
}
[hidden] { display:none !important; }
body { background:var(--bg); color:var(--fg); font:15px/1.4 system-ui,sans-serif; margin:0 auto;
       padding:16px; max-width:1000px; }
h1 { font-size:1.4rem; } .muted, small { color:var(--muted); }
#bar { position:sticky; top:0; z-index:1; background:var(--bg); padding:8px 0;
       border-bottom:1px solid var(--line); display:flex; gap:10px; flex-wrap:wrap; align-items:center; }
.card { background:var(--card); border-radius:10px; padding:10px 12px; margin:10px 0; }
.card h2 { font-size:1.05rem; margin:0 0 4px; }
.lines { margin:4px 0 8px; padding-left:18px; }
.choice { display:flex; gap:8px; flex-wrap:wrap; align-items:center; }
.choice label { cursor:pointer; }
input[type=text], select { padding:3px 6px; border-radius:6px; border:1px solid var(--line);
       background:var(--bg); color:var(--fg); max-width:100%; }
.why { color:var(--accent); font-size:.9rem; }
h2.section { font-size:1.15rem; margin:22px 0 4px; }
.fix { background:var(--card); border-radius:10px; padding:8px 12px; margin:8px 0; }
.fix .problem { color:var(--accent); font-size:.9rem; }
.fix input { width:100%; box-sizing:border-box; margin-top:4px; }
"""

SCRIPT = """
const cards = [...document.querySelectorAll('.card')];
function sync(card) {
  const map = card.querySelector('input[value=map]').checked;
  card.querySelectorAll('.target, .note').forEach(e => e.disabled = !map);
}
cards.forEach(card => {
  card.querySelectorAll('input[type=radio]').forEach(r => r.addEventListener('change', () => sync(card)));
  const select = card.querySelector('select');
  const other = card.querySelector('input.other');
  const showOther = () => { other.hidden = select.value !== '__other'; };
  select.addEventListener('change', showOther);
  showOther();  // "anderes …" kann schon vorausgewählt sein
  sync(card);
});
document.getElementById('dl').onclick = () => {
  const q = v => /[",\\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v;
  const rows = cards.map(card => {
    const map = card.querySelector('input[value=map]').checked;
    const select = card.querySelector('select');
    const target = select.value === '__other' ? card.querySelector('input.other').value.trim() : select.value;
    return [map ? 'map' : 'keep', card.dataset.name, map ? target : '', map ? card.querySelector('input.note').value.trim() : ''];
  });
  document.querySelectorAll('.fix').forEach(fix => {
    const value = fix.querySelector('input').value.trim();
    if (value && value !== fix.dataset.line) rows.push(['fix', fix.dataset.line, value, fix.dataset.recipe]);
  });
  const missing = rows.filter(r => r[0] === 'map' && !r[2]).map(r => r[1]);
  if (missing.length) { alert('Zuordnung ohne Ziel: ' + missing.join(', ')); return; }
  const csv = 'decision,name,target,note\\n' + rows.map(r => r.map(q).join(',')).join('\\n') + '\\n';
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([csv], {type: 'text/csv'}));
  a.download = 'freigabe.csv';
  a.click();
};
"""


def write_review(
    items: list[dict],
    proposals: dict[str, dict],
    all_foods: list[str],
    album: str,
    target: Path,
    findings: list[dict] | None = None,
) -> None:
    """Gemeinsame Prüfseite: Zutaten mit Funden (Zeile korrigieren -> line_fixes.csv) und neue
    Lebensmittel (behalten/zuordnen); eine Freigabedatei für beides."""
    esc = html.escape
    fixes = "".join(
        f'<div class="fix" data-recipe="{esc(f["recipe"])}" data-line="{esc(f["line"])}">'
        f"<small>{esc(f['recipe'])} {esc(f['name'])}</small><br>{esc(f['line'])} <small>→ {esc(f['now'])}</small>"
        f' <span class="problem">{esc(", ".join(f["problems"]))}</span>'
        f'<input type="text" placeholder="Zeile korrigieren (leer lassen = so lassen)"></div>'
        for f in findings or []
    )
    cards = []
    for n, item in enumerate(items):
        proposal = proposals.get(item["name"], {"action": "keep", "target": None, "note": "", "reason": ""})
        mapped = proposal["action"] == "map"
        options = [
            f'<option value="{esc(c)}"{" selected" if c == proposal["target"] else ""}>{esc(c)}</option>'
            for c in item["candidates"]
        ]
        options.append('<option value="__other">anderes …</option>')
        lines = "".join(
            f"<li><small>{esc(x['recipe'])}</small> {esc(x['line'])} <small>→ {esc(x['now'])}</small></li>"
            for x in item["lines"]
        )
        plural = (
            f" <small>(Plural: {esc(item['plural'])})</small>"
            if item.get("plural") and item["plural"] != item["name"]
            else ""
        )
        cards.append(
            f'<div class="card" data-name="{esc(item["name"])}"><h2>{esc(item["name"])}{plural}</h2>'
            f'<ul class="lines">{lines}</ul>'
            f'<div class="choice"><label><input type="radio" name="d{n}" value="keep"{"" if mapped else " checked"}> behalten</label>'
            f'<label><input type="radio" name="d{n}" value="map"{" checked" if mapped else ""}> zuordnen zu</label>'
            f'<select class="target">{"".join(options)}</select>'
            f'<input type="text" class="target other" list="foods" placeholder="Lebensmittel" hidden>'
            f'<input type="text" class="note" placeholder="Hinweis, z. B. gelb" value="{esc(proposal.get("note") or "")}"></div>'
            f'<div class="why">Vorschlag: {"zuordnen zu " + esc(proposal["target"] or "") if mapped else "behalten"}'
            f" – {esc(proposal.get('reason') or '')}</div></div>"
        )
    datalist = "".join(f'<option value="{esc(f)}">' for f in all_foods)
    target.write_text(
        f'<!doctype html><html lang="de"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>Prüfung</title><style>{STYLE}</style></head><body>"
        f"<h1>Prüfung – {esc(album)}</h1>"
        f'<div id="bar"><span>{len(findings or [])} Zeilen mit Funden, {len(items)} neue Lebensmittel.</span>'
        f'<button id="dl">Freigabe herunterladen</button></div>'
        f'<h2 class="section">Zutaten mit Funden</h2><p class="muted">Korrigierte Zeile eintragen, wenn das '
        f"Buch oder das Bildmodell sich verlesen hat (z. B. „150 g Kohlrabi“); sie wird bei jedem Import "
        f"und refresh statt der Originalzeile zerlegt. Leer lassen, wenn es so passt.</p>{fixes or '<p>keine</p>'}"
        f'<h2 class="section">Neue Lebensmittel</h2><p class="muted">Vorschlag ist vorausgewählt; „zuordnen“ '
        f"schreibt eine Zeile in food_aliases.csv, „behalten“ gibt das Lebensmittel frei.</p>"
        f'{"".join(cards) or "<p>keine</p>"}<datalist id="foods">{datalist}</datalist><script>{SCRIPT}</script></body></html>'
    )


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
) -> tuple[list[str], list[str]]:
    """Freigabe übernehmen; gibt (behalten, zugeordnet) zurück. Ziel muss es in Mealie geben."""
    approved, aliases = load_approved(approved_file), load_food_aliases(aliases_file)
    bad = [r["name"] for r in rows if r["decision"] == "map" and r["target"].strip().casefold() not in food_names]
    if bad:
        raise SystemExit("Zuordnung auf unbekanntes Lebensmittel: " + ", ".join(bad))
    kept, mapped = [], []
    with (
        approved_file.open("a", newline="", encoding="utf-8") as keep_f,
        aliases_file.open("a", newline="", encoding="utf-8") as alias_f,
    ):
        keep_w, alias_w = csv.writer(keep_f, lineterminator="\n"), csv.writer(alias_f, lineterminator="\n")
        for row in rows:
            name = row["name"].strip().translate(LIGATURES)  # so heißt es beim nächsten Import
            if row["decision"] == "keep" and name.casefold() not in approved:
                keep_w.writerow([name])
                kept.append(name)
            elif row["decision"] == "map" and name.casefold() not in aliases:
                alias_w.writerow([name, row["target"].strip(), row["note"].strip()])
                mapped.append(name)
    return kept, mapped
