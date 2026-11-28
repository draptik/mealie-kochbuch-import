"""Stammdaten in Mealie prüfen: Lebensmittel und Einheiten mit Namen, Plural, Verwendung.

Ablauf (Phase 2b, siehe docs/strategie.md):
1. inventory(): alle Einträge mit Verwendung und Beispielzeilen aus den Rezepten (nur lesend).
2. propose(): Sprachmodell schlägt Korrekturen vor (Plural nach Mealies Anzeigeregel,
   Übersetzung englischer Namen ohne Eigennamen); Leerzeichen und Dubletten erkennt der Code.
3. write_review(): lokale Prüfseite; freigegebene Zeilen werden als CSV im Format von
   name_fixes.csv heruntergeladen und mit `fix-names --add` übernommen.

Zusammenführen von Dubletten und Bereinigen kaputter Einträge ist ein eigener Schritt (mit
frischem Backup) - hier werden sie nur gesammelt.
"""

import hashlib
import html
import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .mealie import Mealie
from .names import same_spelling

BATCH = 60
EXAMPLES = 2  # Beispielzeilen pro Eintrag


def _squeezed(name: str) -> str:
    return re.sub(r"[\s\-]+", "", name).casefold()


def inventory(mealie: Mealie) -> dict:
    """Alle Lebensmittel/Einheiten mit Verwendung und Beispielzeilen (liest jedes Rezept einmal)."""
    usage: dict[str, int] = {}
    lines: dict[str, list[str]] = {}
    for summary in mealie.all_recipes():
        for ingredient in mealie.recipe(summary["slug"]).get("recipeIngredient") or []:
            line = (ingredient.get("originalText") or ingredient.get("display") or "").strip()
            for key in ("food", "unit"):
                item_id = (ingredient.get(key) or {}).get("id")
                if item_id:
                    usage[item_id] = usage.get(item_id, 0) + 1
                    if line and len(lines.setdefault(item_id, [])) < EXAMPLES and line not in lines[item_id]:
                        lines[item_id].append(line)
    result = {}
    for kind in ("foods", "units"):
        result[kind] = [
            {
                "id": item["id"],
                "name": item.get("name") or "",
                "pluralName": item.get("pluralName"),
                "abbreviation": item.get("abbreviation"),
                "aliases": [a["name"] for a in item.get("aliases") or []],
                "usage": usage.get(item["id"], 0),
                "lines": lines.get(item["id"], []),
            }
            for item in mealie.organizers(kind)
        ]
    return result


def duplicates(items: list[dict]) -> list[list[dict]]:
    """Gruppen gleichnamiger Einträge (ohne Groß-/Kleinschreibung, Leerzeichen, Bindestriche,
    Name gegen Plural des anderen): Kandidaten fürs Zusammenführen."""
    groups: dict[str, list[dict]] = {}
    for item in items:
        keys = {_squeezed(item["name"])} | ({_squeezed(item["pluralName"])} if item.get("pluralName") else set())
        for key in keys:
            groups.setdefault(key, [])
            if item not in groups[key]:
                groups[key].append(item)
    seen, result = set(), []
    for group in groups.values():
        ids = frozenset(i["id"] for i in group)
        if len(group) > 1 and ids not in seen:
            seen.add(ids)
            result.append(group)
    return result


def _batches(items: list, size: int) -> list[list]:
    return [items[i : i + size] for i in range(0, len(items), size)]


def propose(items: list[dict], kind: str, ask, cache_dir: Path) -> list[dict]:
    """Vorschläge des Modells, gecacht pro Paket (erneuter Lauf kostet nichts)."""
    cache_dir.mkdir(parents=True, exist_ok=True)

    def one(batch: list[dict]) -> list[dict]:
        payload = [
            {"id": i["id"], "name": i["name"], "plural": i.get("pluralName"), "lines": i["lines"]} for i in batch
        ]
        key = hashlib.sha256(json.dumps([kind, payload], sort_keys=True).encode()).hexdigest()[:16]
        cached = cache_dir / f"{kind}-{key}.json"
        if not cached.exists():
            cached.write_text(json.dumps(ask(kind, payload), ensure_ascii=False, indent=1))
        return json.loads(cached.read_text())["items"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        answers = [a for batch in pool.map(one, _batches(items, BATCH)) for a in batch]
    by_id = {i["id"]: i for i in items}
    return [_classify(by_id[a["id"]], a, by_id) for a in answers if a.get("id") in by_id]


def _classify(item: dict, answer: dict, by_id: dict) -> dict:
    """Vorschlag einordnen: Kategorie, Konflikt mit vorhandenem Namen, Schreibweise geändert."""
    name, plural = (answer.get("name") or "").strip(), (answer.get("plural_name") or "").strip()
    current = {(i["name"].strip().casefold()) for i in by_id.values() if i["id"] != item["id"]}
    proposal = {
        "id": item["id"],
        "name": item["name"],
        "pluralName": item.get("pluralName"),
        "usage": item["usage"],
        "lines": item["lines"],
        "new_name": name or item["name"],
        "new_plural": plural or None,
        "reason": answer.get("reason") or "",
        "problem": answer.get("problem"),
    }
    if proposal["problem"]:
        proposal["category"] = "problem"
    elif name and name.casefold() != item["name"].strip().casefold() and name.casefold() in current:
        proposal["category"] = "conflict"  # Name gibt es schon -> zusammenführen statt umbenennen
    elif answer.get("translated"):
        proposal["category"] = "translation"
    elif name != item["name"] and not same_spelling(item["name"].strip(), name):
        proposal["category"] = "spelling"  # mehr als Endung geändert - genau ansehen
    elif name != item["name"]:
        proposal["category"] = "name"
    else:
        proposal["category"] = "plural"
    return proposal


def trims(items: list[dict]) -> list[dict]:
    """Leerzeichen am Rand: nur umbenennen, wenn es den sauberen Namen nicht schon gibt."""
    clean = {i["name"].casefold() for i in items if i["name"] == i["name"].strip()}
    result = []
    for item in items:
        if item["name"] != item["name"].strip():
            conflict = item["name"].strip().casefold() in clean
            result.append(
                {
                    **{k: item[k] for k in ("id", "name", "pluralName", "usage", "lines")},
                    "new_name": item["name"].strip(),
                    "new_plural": item.get("pluralName"),
                    "reason": "Leerzeichen am Rand",
                    "problem": None,
                    "category": "conflict" if conflict else "trim",
                }
            )
    return result


def fixes_for(proposal: dict, kind: str) -> list[dict]:
    """Zeilen im Format von name_fixes.csv (erst umbenennen, dann Plural des neuen Namens)."""
    rows = []
    name = proposal["name"].strip()
    if proposal["new_name"] != proposal["name"]:
        rows.append({"kind": kind, "name": name, "field": "name", "value": proposal["new_name"]})
        name = proposal["new_name"]
    if proposal["new_plural"] and proposal["new_plural"] != (proposal.get("pluralName") or ""):
        rows.append({"kind": kind, "name": name, "field": "pluralName", "value": proposal["new_plural"]})
    return rows


CATEGORIES = [
    ("plural", "Plural korrigieren", True),
    ("name", "Name (Singular/Plural) anpassen", True),
    ("translation", "Übersetzen", True),
    ("trim", "Leerzeichen entfernen", True),
    ("spelling", "Schreibweise geändert - genau prüfen", False),
    ("conflict", "Name existiert schon - später zusammenführen", None),
    ("problem", "Kein einzelnes Lebensmittel - später bereinigen", None),
]


def write_review(proposals: dict[str, list[dict]], groups: dict[str, list[list[dict]]], target: Path) -> None:
    """Prüfseite: pro Zeile übernehmen/verwerfen, Download als CSV für `fix-names --add`."""
    rows_html = []
    for kind, label_kind in (("foods", "Lebensmittel"), ("units", "Einheiten")):
        for category, title, default in CATEGORIES:
            items = [p for p in proposals.get(kind, []) if p["category"] == category]
            if not items:
                continue
            selectable = default is not None
            rows_html.append(f"<h2>{label_kind}: {html.escape(title)} ({len(items)})</h2><table>")
            rows_html.append("<tr><th></th><th>jetzt</th><th>Vorschlag</th><th>Begründung / Beispiel</th></tr>")
            for p in sorted(items, key=lambda x: (-x["usage"], x["name"].casefold())):
                fixes = fixes_for(p, kind) if selectable else []
                box = (
                    f"<input type=checkbox {'checked' if default else ''} data-fixes='{html.escape(json.dumps(fixes))}'>"
                    if fixes
                    else ""
                )
                now = f"{html.escape(repr(p['name']))} / {html.escape(str(p.get('pluralName') or '–'))}"
                new = f"{html.escape(p['new_name'])} / {html.escape(str(p['new_plural'] or '–'))}"
                why = html.escape(p.get("problem") or p["reason"])
                example = "<br><small>" + html.escape(" · ".join(p["lines"])) + "</small>" if p["lines"] else ""
                rows_html.append(
                    f"<tr><td>{box}</td><td>{now}<br><small>{p['usage']}× verwendet</small></td>"
                    f"<td>{new}</td><td>{why}{example}</td></tr>"
                )
            rows_html.append("</table>")
    for kind, label_kind in (("foods", "Lebensmittel"), ("units", "Einheiten")):
        if groups.get(kind):
            rows_html.append(
                f"<h2>{label_kind}: gleichnamige Einträge - später zusammenführen ({len(groups[kind])})</h2><ul>"
            )
            for group in groups[kind]:
                text = " · ".join(f"{html.escape(repr(i['name']))} ({i['usage']}×)" for i in group)
                rows_html.append(f"<li>{text}</li>")
            rows_html.append("</ul>")
    target.write_text(
        "<!doctype html><html lang=de><meta charset=utf-8><title>Stammdaten prüfen</title>"
        "<meta name=viewport content='width=device-width,initial-scale=1'><style>"
        ":root{--bg:#fff;--fg:#1d1d1f;--muted:#6e6e73;--line:#ddd}"
        "@media (prefers-color-scheme:dark){:root{--bg:#161617;--fg:#f5f5f7;--muted:#a1a1a6;--line:#333}}"
        "body{background:var(--bg);color:var(--fg);font:15px/1.4 system-ui,sans-serif;max-width:1100px;"
        "margin:0 auto;padding:16px}table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid "
        "var(--line);padding:4px 6px;text-align:left;vertical-align:top}small{color:var(--muted)}"
        "#bar{position:sticky;top:0;background:var(--bg);padding:8px 0;border-bottom:1px solid var(--line)}"
        "</style><div id=bar><b>Stammdaten prüfen</b> – angehakte Zeilen werden übernommen. "
        "<button id=dl>Freigabe herunterladen</button> <span id=count></span></div>" + "".join(rows_html) + "<script>"
        "const boxes=[...document.querySelectorAll('input[type=checkbox]')];"
        "const count=()=>document.getElementById('count').textContent="
        "boxes.filter(b=>b.checked).length+' von '+boxes.length+' angehakt';"
        "boxes.forEach(b=>b.addEventListener('change',count));count();"
        "document.getElementById('dl').onclick=()=>{"
        "const q=v=>/[\",\\n]/.test(v)?'\"'+v.replace(/\"/g,'\"\"')+'\"':v;"
        "const rows=boxes.filter(b=>b.checked).flatMap(b=>JSON.parse(b.dataset.fixes));"
        "const csv='kind,name,field,value\\n'+rows.map(r=>[r.kind,r.name,r.field,r.value].map(q).join(',')).join('\\n')+'\\n';"
        "const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([csv],{type:'text/csv'}));"
        "a.download='stammdaten-freigabe.csv';a.click();};"
        "</script></html>"
    )


def _alias_targets() -> set[str]:
    from .importer import load_food_aliases

    return {food.casefold() for food, _ in load_food_aliases().values()}


def _target_score(item: dict, preferred: set[str] = frozenset()) -> tuple:
    """Welcher Eintrag einer Gruppe bleibt: Ziel aus food_aliases.csv (Nutzerentscheidung), dann
    sauberer Name, großgeschrieben, meistverwendet."""
    name = item["name"]
    return (name.strip().casefold() in preferred, name == name.strip(), name[:1].isupper(), item["usage"], -len(name))


PLURAL_MARK = re.compile(r"\s*\((n|s|en|e|er)\)\s*$")  # "Zwiebel (n)" ist nur eine Pluralmarkierung


def merge_candidates(
    foods: list[dict], proposals: list[dict], held_back: list[str], preferred: set[str] | None = None
) -> list[dict]:
    """Paare (von -> nach) fürs Zusammenführen, mit Vorauswahl nur für eindeutige Fälle."""
    preferred = _alias_targets() if preferred is None else preferred
    score = lambda item: _target_score(item, preferred)
    by_name = {}
    for food in foods:
        by_name.setdefault(food["name"].strip().casefold(), []).append(food)
    by_id = {f["id"]: f for f in foods}
    pairs, seen = [], set()

    targets_of = set()

    def add(source: dict, target: dict, reason: str, sure: bool) -> None:
        # jede Quelle nur einmal, und nie in Gegenrichtung (Walnuss -> Walnüsse und zurück)
        if source["id"] == target["id"] or source["id"] in seen or source["id"] in targets_of:
            return
        if (
            PLURAL_MARK.search(source["name"])
            and PLURAL_MARK.sub("", source["name"]).casefold() == target["name"].casefold()
        ):
            sure = True
        seen.add(source["id"])
        targets_of.add(target["id"])
        pairs.append({"from": source, "to": target, "reason": reason, "sure": sure})

    for group in duplicates(foods):
        target = max(group, key=score)
        for source in group:
            add(source, target, "gleicher Name", True)
    held = {h.strip().casefold() for h in held_back}
    for proposal in proposals:
        source = by_id.get(proposal["id"])
        if not source or proposal["category"] != "conflict":
            continue
        targets = [t for t in by_name.get(proposal["new_name"].strip().casefold(), []) if t["id"] != source["id"]]
        if targets:
            english = proposal["name"].strip().casefold() in held or not re.search(r"[äöüß]", proposal["name"])
            sure = english and source["name"][:1].islower()  # englischer Seed-Eintrag -> deutsches Ziel
            add(source, max(targets, key=score), proposal["reason"] or "Übersetzung existiert schon", sure)
    return pairs


def write_merge_review(pairs: list[dict], target: Path) -> None:
    """Prüfseite fürs Zusammenführen; Download als Zeilen für merges.csv."""
    rows = []
    for pair in sorted(pairs, key=lambda p: (not p["sure"], -p["from"]["usage"] - p["to"]["usage"])):
        source, dest = pair["from"], pair["to"]
        data = html.escape(json.dumps({"kind": "foods", "from": source["name"], "to": dest["name"]}))
        lines = " · ".join(source["lines"])
        rows.append(
            f"<tr><td><input type=checkbox {'checked' if pair['sure'] else ''} data-merge='{data}'></td>"
            f"<td>{html.escape(repr(source['name']))}<br><small>{source['usage']}× · {html.escape(lines)}</small></td>"
            f"<td>→ {html.escape(repr(dest['name']))}<br><small>{dest['usage']}×</small></td>"
            f"<td><small>{html.escape(pair['reason'])}</small></td></tr>"
        )
    target.write_text(
        "<!doctype html><html lang=de><meta charset=utf-8><title>Zusammenführen prüfen</title>"
        "<meta name=viewport content='width=device-width,initial-scale=1'><style>"
        ":root{--bg:#fff;--fg:#1d1d1f;--muted:#6e6e73;--line:#ddd}"
        "@media (prefers-color-scheme:dark){:root{--bg:#161617;--fg:#f5f5f7;--muted:#a1a1a6;--line:#333}}"
        "body{background:var(--bg);color:var(--fg);font:15px/1.4 system-ui,sans-serif;max-width:1100px;"
        "margin:0 auto;padding:16px}table{border-collapse:collapse;width:100%}td{border-bottom:1px solid "
        "var(--line);padding:4px 6px;vertical-align:top}small{color:var(--muted)}"
        "#bar{position:sticky;top:0;background:var(--bg);padding:8px 0;border-bottom:1px solid var(--line)}"
        "</style><div id=bar><b>Lebensmittel zusammenführen</b> – links wird gelöscht, seine Rezeptzeilen "
        "hängen danach am rechten. <button id=dl>Freigabe herunterladen</button> <span id=count></span></div>"
        "<table>" + "".join(rows) + "</table><script>"
        "const boxes=[...document.querySelectorAll('input[type=checkbox]')];"
        "const count=()=>document.getElementById('count').textContent="
        "boxes.filter(b=>b.checked).length+' von '+boxes.length+' angehakt';"
        "boxes.forEach(b=>b.addEventListener('change',count));count();"
        "document.getElementById('dl').onclick=()=>{"
        "const q=v=>/[\",\\n]/.test(v)?'\"'+v.replace(/\"/g,'\"\"')+'\"':v;"
        "const rows=boxes.filter(b=>b.checked).map(b=>JSON.parse(b.dataset.merge));"
        "const csv='kind,from,to\\n'+rows.map(r=>[r.kind,r.from,r.to].map(q).join(',')).join('\\n')+'\\n';"
        "const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([csv],{type:'text/csv'}));"
        "a.download='zusammenfuehren-freigabe.csv';a.click();};</script></html>"
    )
