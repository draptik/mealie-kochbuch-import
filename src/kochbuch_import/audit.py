"""Zutaten-Prüfung importierter Rezepte: findet Zeilen, die der Parser oder die Reparaturen
vermutlich falsch zerlegt haben, und schreibt eine filterbare Prüfseite (zutaten.html)."""

import html
import json
import re
from pathlib import Path

from .ingredients import load_food_aliases, unit_words
from .jsonfile import read_json
from .mealie import Mealie
from .names import same_spelling
from .naming import name_key
from .reparse import MIN_COVERAGE, coverage, show

ALTERNATIVE = re.compile(r"\b(oder|wahlweise|alternativ|ersatzweise)\b", re.IGNORECASE)
AMOUNT_IN_NAME = re.compile(r"^\s*[\d½¼¾⅓⅔]|\d\s*(g|kg|ml|l|cl|EL|TL)\b")  # "10g Basilikumblätter"
RANGE = re.compile(r"\d\s*[–-]\s*\d")
STARTS_WITH_NUMBER = re.compile(r"^\s*(\d|[½¼¾⅓⅔])")

# Art des Fundes -> Erklärung auf der Prüfseite
PROBLEMS = {
    "kein Lebensmittel": "Zeile ohne verknüpftes Lebensmittel",
    "Text verloren": "Wörter der Originalzeile fehlen im Ergebnis",
    "Alternative fehlt": "„oder …“ steht weder im Hinweis noch als eigene Zeile",
    "Spanne fehlt": "„1–2“ in der Zeile, aber keine Spanne im Hinweis",
    "Menge fehlt": "Zeile beginnt mit einer Zahl, die Zutat hat keine Menge",
    "Einheit im Hinweis": "Einheit steht zusätzlich im Hinweis",
    "mehrere im Namen": "Lebensmittel-Name enthält „und“ oder ein Komma",
    "Plural zweifelhaft": "Pluralname ist keine Form des Namens (englisch? anderes Wort?)",
    "Menge im Namen": "Lebensmittel-Name beginnt mit einer Zahl oder enthält „10g“ o. Ä.",
    "Einheit doppelt": "Einheit und Lebensmittel sind dasselbe Wort („3 Knoblauchzehen Knoblauchzehe“)",
    "Zutaten aus Zubereitung?": "die halbe Liste ohne Menge: Mealies KI hat die gedruckte Liste wohl nicht"
    " gelesen, sondern Zutaten aus den Schritten gesammelt - mit dem Befehl zutaten-lesen neu lesen",
}
BOOK_READS = "zutatenlisten"  # data/<album>/zutatenlisten/R001.json: selbst gelesene gedruckte Liste
SAME_LIST_SHARE = 0.8  # so viele von Mealies Zeilen stehen wörtlich in der gedruckten Liste: Liste ist richtig
WHOLE_LIST = "(ganze Zutatenliste)"  # Fund, der das ganze Rezept betrifft, nicht eine Zeile
MIN_LINES_FOR_LIST_CHECK = 6
MAX_SHARE_WITHOUT_AMOUNT = 0.5


def _unit_in_note(row: dict) -> bool:
    """Einheit als eigenes Wort im Hinweis, aber nicht direkt nach einer Zahl ("à 80 g" ist richtig)."""
    unit = (row.get("unit") or {}).get("name") or ""
    note = row.get("note") or ""
    if len(unit) <= 2 or not note:
        return False
    return bool(re.search(rf"(?<![\d½¼¾] )(?<![\d½¼¾])\b{re.escape(unit)}\b", note, re.IGNORECASE))


def _unit_doubles_food(row: dict) -> bool:
    """Einheit, die das Lebensmittel wiederholt ("Knoblauchzehen" + Knoblauchzehe, "Zehe" + Knoblauchzehe)."""
    food = ((row.get("food") or {}).get("name") or "").casefold()
    if len(food) < 3:
        return False
    return any(len(w) >= 3 and (food.endswith(w) or w.startswith(food)) for w in unit_words(row.get("unit")))


def _alias_names(aliases: dict) -> dict[str, list[str]]:
    """Lebensmittel -> freigegebene Namen dafür ("Balsamicoessig" -> ["balsamessig"])."""
    names: dict[str, list[str]] = {}
    for name, (food, _) in aliases.items():
        names.setdefault(name_key(food), []).append(name)
    return names


def line_problems(line: str, rows: list[dict], alias_names: dict[str, list[str]] | None = None) -> list[str]:
    """Funde für eine Originalzeile und die daraus entstandenen Zutaten (eine oder mehrere).
    Freigegebene Zuordnungen (food_aliases.csv: Balsamessig -> Balsamicoessig) gelten nicht als
    verlorener Text."""
    problems = []
    alias_names = alias_names or {}
    notes = " ".join(row.get("note") or "" for row in rows)
    foods = [row.get("food") or {} for row in rows]
    if any(not food.get("name") for food in foods):
        problems.append("kein Lebensmittel")
    shown = [show(row) for row in rows]
    shown += [n for food in foods for n in alias_names.get(name_key(food.get("name") or ""), [])]
    shown += [w for row in rows for w in unit_words(row.get("unit"))]  # "Tröpfchen" ist Einheit Tropfen
    # "Lieblings-Ramen-Nudeln" -> Ramen-Nudeln: "Lieblings" ist Tonfall des Buchs, kein verlorener Text
    if coverage(re.sub(r"\bLieblings-?", "", line, flags=re.IGNORECASE), shown) < MIN_COVERAGE:
        problems.append("Text verloren")
    if ALTERNATIVE.search(line) and not ALTERNATIVE.search(notes) and len(rows) == 1:
        problems.append("Alternative fehlt")
    if RANGE.search(line) and not RANGE.search(notes):
        problems.append("Spanne fehlt")
    if STARTS_WITH_NUMBER.match(line) and not any(row.get("quantity") for row in rows):
        problems.append("Menge fehlt")
    if any(_unit_in_note(row) for row in rows):
        problems.append("Einheit im Hinweis")
    if any(re.search(r"\bund\b|,", food.get("name") or "") for food in foods):
        problems.append("mehrere im Namen")
    if any(AMOUNT_IN_NAME.search(food.get("name") or "") for food in foods):
        problems.append("Menge im Namen")
    if any(_unit_doubles_food(row) for row in rows):
        problems.append("Einheit doppelt")
    if any(food.get("pluralName") and not same_spelling(food["name"], food["pluralName"]) for food in foods):
        problems.append("Plural zweifelhaft")
    return problems


def parts(row: dict) -> dict:
    """Menge, Einheit, Lebensmittel, Hinweis einer zerlegten Zutat - zum Anzeigen."""
    quantity = row.get("quantity") or 0
    return {
        "quantity": f"{quantity:g}" if quantity else "",
        "unit": (row.get("unit") or {}).get("name") or "",
        "food": (row.get("food") or {}).get("name") or "",
        "note": row.get("note") or "",
    }


def list_from_steps(lines: list[str]) -> bool:
    """Gedruckte Zutatenlisten haben fast immer Mengen; fehlen sie bei mindestens der Hälfte der
    Zeilen, hat Mealies KI die Zutaten vermutlich aus der Zubereitung gesammelt (Buch 5: „8
    Kardamomkapseln“ wurde zu „Kardamomkapseln“, „etwa ½ TL Kardamomsamen“, „1 Prise Kardamom“)."""
    if len(lines) < MIN_LINES_FOR_LIST_CHECK:
        return False
    without = sum(not STARTS_WITH_NUMBER.match(re.sub(r"^\s*etwa\s+", "", line)) for line in lines)
    return without / len(lines) >= MAX_SHARE_WITHOUT_AMOUNT


def book_lines(folder: Path, recipe_id: str) -> list[str] | None:
    """Selbst gelesene gedruckte Zutatenliste (zutaten-lesen), falls schon gelesen."""
    path = folder / BOOK_READS / f"{recipe_id}.json"
    if not path.exists():
        return None
    return [line for section in json.loads(path.read_text())["sections"] for line in section["lines"]]


def _plain(line: str) -> str:
    return re.sub(r"\s+", " ", line).strip(" .,;").casefold()


def same_list(mealie_lines: list[str], printed: list[str]) -> bool:
    """Hat Mealie die gedruckte Liste gelesen? Dann druckt das Buch wirklich Zutaten ohne Menge
    (Buch 4: „Möhren / Salz / etwas Butter“) und „Zutaten aus Zubereitung?“ ist ein Fehlalarm."""
    if not mealie_lines or not printed:
        return False
    book = {_plain(line) for line in printed}
    return sum(_plain(line) in book for line in mealie_lines) / len(mealie_lines) >= SAME_LIST_SHARE


def has_list_from_steps(findings: list[dict]) -> bool:
    """Ob die ganze Zutatenliste aus der Zubereitung stammt - dann ersetzt `zutaten-lesen` sie
    ohnehin, Funde in einzelnen Zeilen zählen nicht."""
    return any(f["line"] == WHOLE_LIST for f in findings)


def recipe_findings(recipe: dict, alias_names: dict[str, list[str]] | None = None) -> list[dict]:
    """Funde eines Rezepts, je Originalzeile einer; Zwischenüberschriften zählen nicht. Dazu
    ggf. ein Fund für die ganze Liste (Zutaten aus der Zubereitung statt aus der Liste)."""
    lines: dict[str, list[dict]] = {}
    for row in recipe.get("recipeIngredient") or []:
        line = (row.get("originalText") or "").strip()
        if line:
            lines.setdefault(line, []).append(row)
    findings = []
    if list_from_steps(list(lines)):
        findings.append({"line": WHOLE_LIST, "rows": [], "parts": [], "problems": ["Zutaten aus Zubereitung?"]})
    for line, rows in lines.items():
        problems = line_problems(line, rows, alias_names)
        if problems:
            findings.append(
                {
                    "line": line,
                    "rows": [show(row) for row in rows],
                    "parts": [parts(row) for row in rows],
                    "problems": problems,
                }
            )
    return findings


def run(mealie: Mealie, base_url: str, state_file: Path, out_dir: Path, only: set[str] | None = None) -> dict:
    """Prüft alle neu angelegten Rezepte des Albums (Dubletten nicht: deren Zutaten sind
    unverändert), schreibt audit.json + zutaten.html und gibt die Funde zurück."""
    state = read_json(state_file, {})
    result = {"recipes": [], "new_foods": [f["name"] for f in state.get("created_foods", [])]}
    alias_names = _alias_names(load_food_aliases())
    for recipe_id, slug in sorted(state.get("recipes", {}).items()):
        if only and recipe_id not in only:
            continue
        recipe = mealie.recipe(slug)
        findings = recipe_findings(recipe, alias_names)
        printed = book_lines(out_dir, recipe_id) if has_list_from_steps(findings) else None
        lines = list(dict.fromkeys((r.get("originalText") or "").strip() for r in recipe.get("recipeIngredient") or []))
        # leer: das Rezept hat gar keine gedruckte Liste (Kurzrezept, Buch 4) - Mealies Sammlung ist alles
        if printed is not None and (not printed or same_list([line for line in lines if line], printed)):
            findings = [f for f in findings if f["line"] != WHOLE_LIST]
        result["recipes"].append(
            {
                "id": recipe_id,
                "slug": slug,
                "name": recipe.get("name", slug),
                "lines": len(recipe.get("recipeIngredient") or []),
                "findings": findings,
            }
        )
    (out_dir / "audit.json").write_text(json.dumps(result, ensure_ascii=False, indent=1))
    write_page(result, base_url, out_dir / "zutaten.html")
    return result


def summary(result: dict) -> list[str]:
    counts: dict[str, int] = {}
    for recipe in result["recipes"]:
        for finding in recipe["findings"]:
            for problem in finding["problems"]:
                counts[problem] = counts.get(problem, 0) + 1
    flagged = sum(1 for r in result["recipes"] if r["findings"])
    out = [f"Zutaten-Prüfung: {flagged} von {len(result['recipes'])} Rezepten mit Funden"]
    out += [f"  {problem}: {n}" for problem, n in sorted(counts.items(), key=lambda x: -x[1])]
    return out


STYLE = """
:root { --bg:#fff; --fg:#1d1d1f; --muted:#6e6e73; --card:#f5f5f7; --warn:#b25000; --line:#d2d2d7; }
@media (prefers-color-scheme: dark) {
  :root { --bg:#161617; --fg:#f5f5f7; --muted:#a1a1a6; --card:#232325; --warn:#ff9f0a; --line:#3a3a3c; }
}
[hidden] { display:none !important; }
body { background:var(--bg); color:var(--fg); font:15px/1.4 system-ui,sans-serif; margin:0 auto;
       padding:16px; max-width:1100px; }
h1 { font-size:1.5rem; } .muted { color:var(--muted); }
.filters { position:sticky; top:0; background:var(--bg); padding:8px 0; display:flex; gap:6px;
           flex-wrap:wrap; border-bottom:1px solid var(--line); }
.filters label { background:var(--card); border-radius:14px; padding:3px 10px; cursor:pointer; }
.card { background:var(--card); border-radius:10px; padding:10px 12px; margin:10px 0; }
.card h2 { font-size:1.05rem; margin:0 0 6px; } .card h2 a { color:inherit; }
table { border-collapse:collapse; width:100%; }
td { border-top:1px solid var(--line); padding:4px 6px; vertical-align:top; }
td.p { color:var(--warn); white-space:nowrap; }
@media (max-width:640px) { td.p { white-space:normal; } }
"""

SCRIPT = """
function update() {
  const on = new Set([...document.querySelectorAll('.filters input:checked')].map(i => i.value));
  document.querySelectorAll('tr[data-p]').forEach(tr => {
    tr.hidden = !tr.dataset.p.split('|').some(p => on.has(p));
  });
  document.querySelectorAll('.card').forEach(c => {
    c.hidden = !c.querySelector('tr[data-p]:not([hidden])');
  });
}
document.querySelectorAll('.filters input').forEach(i => i.addEventListener('change', update));
"""


def write_page(result: dict, base_url: str, target: Path) -> None:
    esc = html.escape
    counts: dict[str, int] = {}
    cards = []
    for recipe in result["recipes"]:
        if not recipe["findings"]:
            continue
        rows = []
        for finding in recipe["findings"]:
            for problem in finding["problems"]:
                counts[problem] = counts.get(problem, 0) + 1
            rows.append(
                f'<tr data-p="{esc("|".join(finding["problems"]))}"><td>{esc(finding["line"])}</td>'
                f"<td>{'<br>'.join(esc(r) for r in finding['rows'])}</td>"
                f'<td class="p">{"<br>".join(esc(p) for p in finding["problems"])}</td></tr>'
            )
        url = f"{base_url}/g/home/r/{recipe['slug']}"
        cards.append(
            f'<div class="card"><h2><span class="muted">{esc(recipe["id"])}</span> '
            f'<a href="{esc(url)}" target="_blank">{esc(recipe["name"])}</a></h2>'
            f"<table>{''.join(rows)}</table></div>"
        )
    filters = "".join(
        f'<label title="{esc(PROBLEMS.get(p, ""))}"><input type="checkbox" value="{esc(p)}" checked> '
        f"{esc(p)} ({n})</label>"
        for p, n in sorted(counts.items(), key=lambda x: -x[1])
    )
    new_foods = ", ".join(esc(n) for n in result["new_foods"]) or "keine"
    flagged = len(cards)
    target.write_text(
        f'<!doctype html><html lang="de"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>Zutaten-Prüfung</title><style>{STYLE}</style></head><body>"
        f"<h1>Zutaten-Prüfung</h1><p class=muted>{flagged} von {len(result['recipes'])} Rezepten mit "
        f"Funden. Spalten: Originalzeile, Ergebnis in Mealie, Fund.</p>"
        f"<p><b>Neu angelegte Lebensmittel:</b> {new_foods}</p>"
        f'<div class="filters">{filters}</div>{"".join(cards)}<script>{SCRIPT}</script></body></html>'
    )
