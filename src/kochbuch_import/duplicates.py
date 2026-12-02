"""Dubletten Buch/Webseite finden: Rezepte, die es schon in Mealie gibt (z. B. von Effilee).

Der Import legt immer die Buchfassung an (Nutzer); danach vergleicht `find` jedes Buchrezept mit
den übrigen Rezepten in Mealie - nach Titel und Lebensmitteln. Treffer stellt `dublette` um.
Rezepte aus anderen Büchern zählen nicht: Das sind eigene Buchrezepte, beide bleiben.

Grenzen am echten Bestand geprüft (02.12.2026): Die 10 bekannten Dubletten aus Buch 1 haben
Titel 0,95-1,00 und Lebensmittel 0,57-1,00; ähnlich benannte, aber andere Rezepte höchstens 0,27
("Bánh mì Chicken & Egg" / "Bánh Mì")."""

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

SAME_TITLE = 0.9  # Titel (mit Titelanfang und Wortvergleich) ab hier ähnlich genug
SAME_FOODS = 0.5  # Anteil gemeinsamer Lebensmittel (am kleineren Rezept) ab hier dasselbe Rezept
STOP_WORDS = {"mit", "und", "auf", "in", "im", "vom", "von", "der", "die", "das", "a", "la", "le", "aus", "zum", "zur"}
# kommen in fast jedem Rezept vor und machen verschiedene Rezepte ähnlich
BASICS = {"salz", "pfeffer", "schwarzer pfeffer", "zucker", "olivenol", "ol", "wasser", "butter"}
BASICS |= {"sonnenblumenol", "pflanzenol", "rapsol"}


@dataclass
class Duplicate:
    recipe_id: str
    slug: str
    name: str
    other_slug: str
    other_name: str
    title: float
    foods: float


def plain(text: str) -> str:
    """Zum Vergleichen: ohne Mealies Zähler "(1)", Akzente ("sò" = "Sô"), Groß-/Kleinschreibung, Satzzeichen."""
    text = re.sub(r"\s*\(\d+\)\s*$", "", text or "")
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)).casefold()
    return re.sub(r"[^\w]+", " ", text).strip()


def _head(title: str) -> str:
    """Titel vor dem Gedankenstrich: "Pretty on Pink – Glasnudelsalat …" -> "pretty on pink"."""
    return plain(re.split(r"\s[–-]\s", title or "")[0])


def title_score(a: str, b: str) -> float:
    """1.0 bei gleichem Titelanfang, 0.95 wenn alle Wörter des kürzeren im längeren stehen
    ("Meatball Marinara mit Aubergine" in "Salsiccia Meatball Marinara Spaghetti mit Aubergine"),
    sonst die Ähnlichkeit der Zeichenfolgen."""
    pa, pb = plain(a), plain(b)
    score = SequenceMatcher(None, pa, pb).ratio()
    if _head(a) == _head(b):
        score = 1.0
    words_a, words_b = set(pa.split()) - STOP_WORDS, set(pb.split()) - STOP_WORDS
    short, long = sorted((words_a, words_b), key=len)
    if len(short) >= 2 and short <= long:
        score = max(score, 0.95)
    return score


def foods(recipe: dict) -> set[str]:
    names = {plain((i.get("food") or {}).get("name") or "") for i in recipe.get("recipeIngredient") or []}
    return {n for n in names if n and n not in BASICS}


def food_overlap(a: set[str], b: set[str]) -> float:
    """Anteil der Lebensmittel des kleineren Rezepts, die das andere auch hat (fast gleiche
    Namen zählen: "glasnudel"/"glasnudeln")."""
    if not a or not b:
        return 0.0
    small, large = sorted((a, b), key=len)
    hits = sum(1 for x in small if any(x == y or SequenceMatcher(None, x, y).ratio() >= 0.85 for y in large))
    return hits / len(small)


def title_candidates(title: str, recipes: list[dict], exclude: set[str]) -> list[dict]:
    """Vor dem Import, nur nach Titel: vorhandene Rezepte, die Dubletten sein könnten."""
    return [r for r in recipes if r["slug"] not in exclude and title_score(title, r["name"]) >= SAME_TITLE]


def find(book: dict[str, str], recipes: list[dict], exclude: set[str], fetch) -> list[Duplicate]:
    """book: Rezept-ID -> Slug der Buchfassung; recipes: alle Rezepte in Mealie (Kurzform);
    exclude: Slugs aus allen Büchern; fetch(slug) liefert das ganze Rezept."""
    others = [r for r in recipes if r["slug"] not in exclude]
    by_slug = {r["slug"]: r for r in recipes}
    found = []
    for recipe_id, slug in book.items():
        name = by_slug.get(slug, {}).get("name")
        if name is None:
            continue
        for other in others:
            title = title_score(name, other["name"])
            if title < SAME_TITLE:
                continue
            overlap = food_overlap(foods(fetch(slug)), foods(fetch(other["slug"])))
            if overlap >= SAME_FOODS:
                found.append(Duplicate(recipe_id, slug, name, other["slug"], other["name"], title, overlap))
    return found
