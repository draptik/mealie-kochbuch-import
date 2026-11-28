"""Alte Rezeptzeilen mit kaputtem Lebensmittel/Einheit neu zerlegen (Phase 2b, Schritt 3).

Ältere Rezepte (vor diesem Tool importiert) haben Zeilen, bei denen Mealies Parser die ganze
Zeile zum Lebensmittel gemacht hat ("EL Butter", "Salz und Pfeffer") oder ein Adjektiv zur
Einheit ("kleine"). Diese Zeilen - nur diese - laufen durch importer.structured_ingredients.

plan(): nur lesend; neue Lebensmittel werden nicht angelegt, nur vorgemerkt.
apply(): schreibt genau die freigegebenen Zeilen aus dem Plan (legt vorgemerkte Lebensmittel an),
sichert vorher die komplette Zutatenliste des Rezepts (reparse-log.json).
"""

import copy
import json
import re
import unicodedata
from datetime import datetime
from pathlib import Path

from .importer import structured_ingredients
from .mealie import Mealie

FRACTIONS = {"¹/₂": "½", "¹/₄": "¼", "³/₄": "¾", "¹/₃": "⅓", "²/₃": "⅔", "1/2": "½", "1/4": "¼", "3/4": "¾"}
DOUBLE_UNITS = re.compile(
    r"\b(Esslöffel|Teelöffel|Bund|Flasche|Scheiben?|Zweige?|Dosen?)\s+(EL|TL|Bündel|Flasche|Scheiben?|Zweige?|Dosen?)\b\.?"
)
JUICE_OF = re.compile(
    r"^(Saft|Abrieb|Abrieb und Saft|Schale|Saft und Abrieb) von (?:einer |einem )?(.+)$", re.IGNORECASE
)


def clean_line(line: str) -> str:
    """Typische Schäden alter Zeilen vor dem Zerlegen beheben ("1 Esslöffel EL Butter",
    "¹/₂", "Zwiebel (n)", "Saft von 1/2 Zitrone" -> "½ Zitrone (Saft)")."""
    for old, new in FRACTIONS.items():
        line = line.replace(old, new)
    line = DOUBLE_UNITS.sub(lambda m: m.group(1), line)
    line = re.sub(r"\b(EL|TL)\s+(EL|TL)\b", r"\1", line)
    line = re.sub(r"\s*\((n|s|en|e)\)", "", line)  # Pluralmarkierung
    found = JUICE_OF.match(line.strip())
    if found:
        line = f"{found.group(2)} ({found.group(1)})"
    return re.sub(r"\s+", " ", line).strip()


MIN_COVERAGE = 0.9  # so viele Wörter der Originalzeile müssen im Ergebnis wieder vorkommen
FILLER = {"oder", "und", "von", "der", "die", "das", "dem", "den", "ein", "eine", "einer", "etwa", "ca"}


def coverage(line: str, after: list[str]) -> float:
    """Anteil der Wörter der Zeile, die im Ergebnis vorkommen (Endungen und Einheiten-Kürzel
    zählen großzügig: "Zweige" passt zu "Zweig", "Salbeiblätter" zu "Salbeiblatt", "Basmatireis"
    zu "Basmati-Reis", "Shiitakepilze" zu "Shiitake Pilz")."""
    words = [_plain(w) for w in re.findall(r"[^\W\d_]{3,}", line) if w.casefold() not in FILLER]
    if not words:
        return 1.0
    text = _plain(" ".join(after))
    joined = text.replace(" ", "")

    def found(word: str) -> bool:
        stem = word[: -3 if len(word) >= 6 else -2]
        return stem in text or stem in joined

    return sum(1 for w in words if found(w)) / len(words)


def _plain(text: str) -> str:
    """Kleinbuchstaben ohne Umlautpunkte/Akzente und ohne Bindestriche."""
    decomposed = unicodedata.normalize("NFKD", text.casefold().replace("-", ""))
    return "".join(c for c in decomposed if not unicodedata.combining(c))


class _Guarded:
    """Mealie-Hülle: kaputte Einträge gelten als unbekannt (sonst verknüpft der Parser wieder
    "Salz und Pfeffer"); im Probelauf werden neue Einträge nur vorgemerkt."""

    def __init__(self, mealie: Mealie, bad: set[str], create: bool):
        self._mealie, self._bad, self._create = mealie, bad, create
        self.would_create: list[tuple[str, str]] = []

    def __getattr__(self, name):
        return getattr(self._mealie, name)

    def _ok(self, item: dict | None) -> dict | None:
        return None if item and item.get("id") in self._bad else item

    def parse_ingredients(self, lines: list[str]) -> list[dict]:
        parsed = self._mealie.parse_ingredients(lines)
        for entry in parsed:
            for key in ("food", "unit"):
                item = entry["ingredient"].get(key)
                if item and item.get("id") in self._bad:
                    entry["ingredient"][key] = {"id": None, "name": item.get("name")}
        return parsed

    def find_organizer(self, kind: str, name: str) -> dict | None:
        return self._ok(self._mealie.find_organizer(kind, name))

    def organizer(self, kind: str, item: dict | None, line: str = "") -> dict | None:
        if not item or (item.get("id") and item["id"] not in self._bad) or not (item.get("name") or "").strip():
            return item
        name = item["name"].strip()
        existing = self.find_organizer(kind, name)
        if existing:
            return existing
        if kind == "foods" and self._mealie.noun_forms:
            singular, plural = self._mealie.noun_forms(name, line)
            existing = self.find_organizer(kind, singular) or self.find_organizer(kind, plural)
            if existing:
                return existing
            name = singular
        if self._create:
            return self._mealie.organizer(kind, {"id": None, "name": name}, line)
        self.would_create.append((kind, name))
        return {"id": None, "name": name}


def show(ingredient: dict) -> str:
    """Kurzform einer Zutat: Menge Einheit Lebensmittel - Hinweis."""
    quantity = ingredient.get("quantity") or 0
    unit = (ingredient.get("unit") or {}).get("name") or ""
    food = (ingredient.get("food") or {}).get("name") or ""
    text = " ".join(x for x in (f"{quantity:g}" if quantity else "", unit, food) if x)
    note = ingredient.get("note") or ""
    return f"{text} – {note}" if note else text


def plan(mealie: Mealie, bad_foods: set[str], bad_units: set[str]) -> list[dict]:
    """Betroffene Zeilen mit Vorher/Nachher, ohne in Mealie zu schreiben."""
    dry = _Guarded(mealie, bad_foods | bad_units, create=False)
    result = []
    for summary in mealie.all_recipes():
        recipe = mealie.recipe(summary["slug"])
        for index, ingredient in enumerate(recipe.get("recipeIngredient") or []):
            food_id = (ingredient.get("food") or {}).get("id")
            unit_id = (ingredient.get("unit") or {}).get("id")
            if food_id not in bad_foods and unit_id not in bad_units:
                continue
            line = (ingredient.get("originalText") or ingredient.get("display") or "").strip()
            if not line:
                continue
            entry = {
                "note": clean_line(line),
                "title": ingredient.get("title"),
                "referenceId": ingredient.get("referenceId"),
            }
            before_created = len(dry.would_create)
            new = structured_ingredients(dry, [entry])
            for row in new:
                row["originalText"] = line  # Originalzeile bleibt erhalten
            result.append(
                {
                    "recipe": summary["slug"],
                    "recipe_name": recipe.get("name"),
                    "index": index,
                    "line": line,
                    "before": show(ingredient),
                    "after": [show(row) for row in new],
                    "rows": new,
                    "new_items": dry.would_create[before_created:],
                }
            )
            change = result[-1]
            # nicht vorausgewählt: neue Einträge, keine echte Änderung, Klammer im Namen, verlorener Text
            change["coverage"] = coverage(clean_line(line), change["after"])
            change["sure"] = (
                not change["new_items"]
                and change["after"] != [change["before"]]
                and not any("(" in ((row.get("food") or {}).get("name") or "") for row in new)
                and change["coverage"] >= MIN_COVERAGE
            )
    return result


def apply(mealie: Mealie, approved: list[dict], log_file: Path, bad: set[str] = frozenset()) -> list[str]:
    """Freigegebene Zeilen schreiben; pro Rezept vorher die komplette Zutatenliste sichern."""
    mealie = _Guarded(mealie, set(bad), create=True)
    log = json.loads(log_file.read_text()) if log_file.exists() else {"recipes": []}
    done = set(log.setdefault("applied", []))  # ein zweiter Aufruf darf nichts doppelt schreiben
    by_recipe: dict[str, list[dict]] = {}
    for change in approved:
        if _key(change) not in done:
            by_recipe.setdefault(change["recipe"], []).append(change)
    if not by_recipe:
        return ["Alle freigegebenen Zeilen sind schon geschrieben"]
    out = []
    for slug, changes in by_recipe.items():
        current = mealie.ingredient_lines(slug)
        expected = {c["index"]: c["line"] for c in changes}
        stale = [i for i, line in expected.items() if i >= len(current) or _line(current[i]) != line]
        if stale:
            out.append(f"{slug}: Zutaten haben sich seit dem Plan geändert - übersprungen")
            continue
        log["recipes"].append(
            {"at": datetime.now().isoformat(timespec="seconds"), "recipe": slug, "before": copy.deepcopy(current)}
        )
        log_file.write_text(json.dumps(log, indent=1, ensure_ascii=False))  # erst sichern, dann ändern
        new_list = []
        for index, ingredient in enumerate(current):
            change = next((c for c in changes if c["index"] == index), None)
            if change is None:
                new_list.append(ingredient)
                continue
            for row in change["rows"]:  # genau das Freigegebene, nicht neu zerlegt (Parser schwankt)
                row = copy.deepcopy(row)
                row["unit"] = mealie.organizer("units", row.get("unit"), change["line"])
                row["food"] = mealie.organizer("foods", row.get("food"), change["line"])
                new_list.append(row)
        mealie.set_ingredients(slug, new_list)
        log["applied"] += [_key(c) for c in changes]
        log_file.write_text(json.dumps(log, indent=1, ensure_ascii=False))
        out.append(f"{slug}: {len(changes)} Zeilen neu")
    return out


def _key(change: dict) -> str:
    return f"{change['recipe']}#{change['index']}"


def _line(ingredient: dict) -> str:
    return (ingredient.get("originalText") or ingredient.get("display") or "").strip()


def write_review(changes: list[dict], target: Path) -> None:
    """Prüfseite: pro Zeile Vorher/Nachher, Download der freigegebenen Zeilen."""
    import html

    rows = []
    for c in sorted(changes, key=lambda c: (c["recipe_name"] or "", c["index"])):
        key = html.escape(f"{c['recipe']}#{c['index']}")
        new = "".join(f"<div>{html.escape(a)}</div>" for a in c["after"])
        created = ", ".join(f"{n} (neu)" for _, n in c["new_items"])
        rows.append(
            f"<tr><td><input type=checkbox {'checked' if c.get('sure', True) else ''} data-key='{key}'></td>"
            f"<td><small>{html.escape(c['recipe_name'] or c['recipe'])}</small><br>{html.escape(c['line'])}</td>"
            f"<td>{html.escape(c['before'])}</td><td>{new}<small>{html.escape(created)}</small></td></tr>"
        )
    target.write_text(
        "<!doctype html><html lang=de><meta charset=utf-8><title>Alte Zeilen prüfen</title>"
        "<meta name=viewport content='width=device-width,initial-scale=1'><style>"
        ":root{--bg:#fff;--fg:#1d1d1f;--muted:#6e6e73;--line:#ddd}"
        "@media (prefers-color-scheme:dark){:root{--bg:#161617;--fg:#f5f5f7;--muted:#a1a1a6;--line:#333}}"
        "body{background:var(--bg);color:var(--fg);font:15px/1.4 system-ui,sans-serif;max-width:1200px;"
        "margin:0 auto;padding:16px}table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid "
        "var(--line);padding:4px 6px;vertical-align:top;text-align:left}small{color:var(--muted)}"
        "#bar{position:sticky;top:0;background:var(--bg);padding:8px 0;border-bottom:1px solid var(--line)}"
        "</style><div id=bar><b>Alte Rezeptzeilen neu zerlegen</b> – angehakte Zeilen werden ersetzt. "
        "<button id=dl>Freigabe herunterladen</button> <span id=count></span></div>"
        "<table><tr><th></th><th>Zeile im Rezept</th><th>jetzt (Menge Einheit Lebensmittel – Hinweis)</th>"
        "<th>neu</th></tr>" + "".join(rows) + "</table><script>"
        "const boxes=[...document.querySelectorAll('input[type=checkbox]')];"
        "const count=()=>document.getElementById('count').textContent="
        "boxes.filter(b=>b.checked).length+' von '+boxes.length+' angehakt';"
        "boxes.forEach(b=>b.addEventListener('change',count));count();"
        "document.getElementById('dl').onclick=()=>{"
        "const keys=boxes.filter(b=>b.checked).map(b=>b.dataset.key).join('\\n')+'\\n';"
        "const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([keys],{type:'text/plain'}));"
        "a.download='zeilen-freigabe.txt';a.click();};</script></html>"
    )
