"""Analysierte Seiten zu Rezepten zusammenfassen: Textseiten, Fortsetzungen und das passende Foto.

Die Fotos liegen ungefähr, aber nicht verlässlich in Seitenreihenfolge, und Bildseiten haben oft
keine gedruckte Seitenzahl. Verwendete Hinweise, der stärkste zuerst:
0. ein gedruckter Fotohinweis auf der Rezeptseite („Abbildung siehe folgende Doppelseite
   (links)“, `photo_reference`); die Seitenzahl der Bildseite wird dafür aus den nummerierten
   Nachbaraufnahmen geschätzt
1. gedruckte Seitenzahlen (Textseiten, Fortsetzungen, Doppelaufnahmen)
2. ein auf der Bildseite gedruckter Titel
3. das Bildmodell vergleicht das Foto mit den Zutaten benachbarter Rezepte
4. zeitliche Nähe (direkt vor/nach der Rezeptseite fotografiert)
5. eine Lücke in den Seitenzahlen neben dem Rezept (dort säße eine Bildseite ohne Seitenzahl)

Sammelseiten (z. B. „Simple & Clever Cooking“): mehrere nummerierte Kurzrezepte auf einer Seite,
eine Bildseite zeigt alle Gerichte mit derselben Nummer. Die Bildseite gehört dann allen Rezepten
der Seite, jedes bekommt seinen eigenen Teller (`dish`, Position in `dishes` der Analyse).
Ebenso zwei Rezepte mit Foto auf einer Seite: Teller nach dem danebengedruckten Titel.
"""

import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from difflib import SequenceMatcher
from itertools import pairwise

from .vision import Vision

TIME_WINDOW = 4  # Bildseiten werden nur mit Rezepten verglichen, die höchstens so viele Aufnahmen entfernt sind
MAX_CANDIDATES = 5
AUTO_MAX_DISTANCE = 2
TITLE_MATCH_RATIO = 0.8
# Titelwörter, die nichts über das Gericht verraten ("Salat" steht in vielen Titeln einer Seite)
GENERIC_WORDS = {"salat", "gemüse", "gebraten", "gebratene", "gebratener", "gebratenes", "snack", "suppe", "ofen"}


@dataclass
class Page:
    label: str  # "P001", in Aufnahmereihenfolge - so zeigen es Prüfseite und CSV
    asset_id: str
    taken_at: str
    preview: str
    analysis: dict
    slot: int | None = None  # Platz in der Aufnahmereihenfolge, falls abweichend (neu fotografiert)
    number_fix: int | None = None  # aus den Nachbaraufnahmen erschlossen, Modell hat sich verlesen

    @property
    def number(self) -> int | None:
        if self.number_fix is not None:
            return self.number_fix
        return self.analysis["printed_page_number"]

    @property
    def type(self) -> str:
        return self.analysis["page_type"]

    @property
    def index(self) -> int:
        return self.slot if self.slot is not None else int(self.label[1:]) - 1


@dataclass
class Recipe:
    id: str
    title: str
    page_number: int | None
    ingredients: list[str]
    text_pages: list[str]
    time_index: int
    photo_page: str | None = None
    photo_method: str | None = None  # same_page | reference | title | description | model | manual
    photo_page_number: int | None = None  # erschlossen: Bildseiten haben meist keine gedruckte Zahl
    # Post-its und Randnotizen aller Seiten:
    # {"text", "kind": rating|ingredients|steps|other, "verdict": good|bad|None, "person"}
    notes: list[dict] = field(default_factory=list)
    verdict: str | None = None  # Tag aus den Smileys, siehe verdict_tag()
    servings: int | None = None  # auf der Rezeptseite gedruckt ("Für 4 Personen"), sonst None
    crop: str | None = None  # zugeschnittenes Rezeptfoto, relativ zum Albumordner
    status: str = "ok"  # ok | check
    reasons: list[str] = field(default_factory=list)
    shares_page_with: list[str] = field(default_factory=list)
    number: int | None = None  # gedruckte Nummer auf einer Sammelseite ("2. Tomate-Mozzarella")
    dish: int | None = None  # Teller auf der Bildseite: Position in analysis["dishes"], ab 1

    def flag(self, reason: str) -> None:
        self.status = "check"
        self.reasons.append(reason)


@dataclass
class Result:
    recipes: list[Recipe]
    unassigned_photos: list[dict]
    duplicates: dict[str, str]  # Label -> Label der behaltenen Seite
    other_pages: list[str]
    missing_page_numbers: list[int]  # nur echte Lücken - erschlossene Bildseiten zählen als vorhanden
    photo_page_count: int
    match_usage: dict
    number_fixes: dict[str, list[int]] = field(default_factory=dict)  # Label -> [gelesen, erschlossen]

    def to_json(self) -> dict:
        data = asdict(self)
        data["recipes"] = [asdict(r) for r in self.recipes]
        return data


VERDICT_TAGS = {"good": "lecker", "bad": "nicht unser Geschmack"}
MIXED_TAG = "umstritten"


def verdict_tag(notes: list[dict]) -> str | None:
    """Smiley/Grumpy -> Tag; gehen die Meinungen (z. B. zweier Personen) auseinander: umstritten."""
    verdicts = {n["verdict"] for n in notes if n["kind"] == "rating" and n.get("verdict")}
    if len(verdicts) > 1:
        return MIXED_TAG
    return VERDICT_TAGS.get(verdicts.pop()) if verdicts else None


def _title_ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a.casefold(), b.casefold()).ratio()


def _drop_bursts(pages: list[Page]) -> tuple[list[Page], dict[str, str]]:
    """Zwei Aufnahmen gleichen Typs in derselben Sekunde = Doppelauslösung (bildgleich); die
    zweite bleibt. Fängt auch Gerichtsfotos ab, die keine Seitenzahl haben, und Seiten, bei
    denen das Modell die Seitenzahl einmal falsch liest."""
    duplicates = {}
    for prev, page in pairwise(pages):
        if prev.type == page.type and prev.taken_at[:19] == page.taken_at[:19]:
            duplicates[prev.label] = page.label
    return [p for p in pages if p.label not in duplicates], duplicates


NUMBER_WINDOW = 3  # Seitenzahlen je Seite, gegen die eine gelesene Zahl geprüft wird
NUMBER_MIN_CONFLICTS = 2  # so viele Nachbarn widersprechen: verlesen


def _same_titles(a: Page, b: Page) -> bool:
    """Ohne Titel auf einer Seite (Fortsetzung, Bildseite) nicht entscheidbar: gilt als gleich."""
    ta, tb = a.analysis.get("recipe_titles") or [], b.analysis.get("recipe_titles") or []
    return not ta or not tb or any(_title_ratio(x, y) >= TITLE_MATCH_RATIO for x in ta for y in tb)


def _number_conflicts(numbered: list[Page], i: int) -> int:
    """Wie viele der nächsten Nachbarn mit Seitenzahl stehen zur Zahl von numbered[i] in falscher
    Reihenfolge (davor eine größere oder gleiche, danach eine kleinere oder gleiche)?"""
    n = numbered[i].number
    before = numbered[max(0, i - NUMBER_WINDOW) : i]
    after = numbered[i + 1 : i + 1 + NUMBER_WINDOW]
    return sum(p.number >= n for p in before) + sum(p.number <= n for p in after)


def _is_retake(page: Page, pages: list[Page]) -> bool:
    """Neu fotografierte Seite: gleicher Typ und gleicher Titel (Zahl der ersten Aufnahme kann
    fehlen), ohne Titel gleiche Zahl."""
    titled = bool(page.analysis.get("recipe_titles"))
    return any(
        other is not page
        and other.type == page.type
        and _same_titles(page, other)
        and (other.number == page.number or (titled and other.analysis.get("recipe_titles")))
        for other in pages
    )


def _fix_misread_numbers(pages: list[Page]) -> dict[str, list[int]]:
    """Seitenzahlen, die nicht in die Folge der Nachbaraufnahmen passen, hat das Modell verlesen
    (blass gedruckt, schräg fotografiert: „29“ statt „22“). Die schlimmste zuerst ersetzen, bis
    keine mehr heraussticht; neu fotografierte Seiten (gleiche Zahl, gleicher Titel) bleiben."""
    fixes = {}
    while True:
        numbered = sorted((p for p in pages if p.number is not None), key=lambda p: p.index)
        candidates = [(_number_conflicts(numbered, i), i) for i, p in enumerate(numbered) if not _is_retake(p, pages)]
        conflicts, worst = max(candidates, default=(0, -1))
        if conflicts < NUMBER_MIN_CONFLICTS:
            return fixes
        page = numbered[worst]
        read = page.number
        prev = numbered[worst - 1] if worst > 0 else None
        nxt = numbered[worst + 1] if worst + 1 < len(numbered) else None
        if prev is not None:
            guess = prev.number + (page.index - prev.index)
            if nxt is not None and guess >= nxt.number:
                guess = prev.number + 1 if prev.number + 1 < nxt.number else None
        else:
            guess = nxt.number - (nxt.index - page.index)
        page.analysis = {**page.analysis, "printed_page_number": None}  # verlesene Zahl gilt nicht mehr
        page.number_fix = guess
        fixes[page.label] = [read, guess]


def _drop_duplicates(pages: list[Page]) -> tuple[list[Page], dict[str, str]]:
    """Gleiche Seitenzahl (unlesbar: gleicher Titel) und gleicher Typ zweimal = Seite neu
    fotografiert; die letzte Aufnahme bleibt.

    Sie nimmt den Platz der ersten Aufnahme ein: Eine Seite, die später (z. B. weil verwackelt)
    nachfotografiert wurde, gehört zeitlich zu ihrem Gericht und den Nachbarseiten, nicht ans Ende.
    """
    last_shot: dict[tuple[int, str], Page] = {}
    for page in pages:
        if page.number is not None and page.type != "dish_photo":
            last_shot[(page.number, page.type)] = page

    def keeper_of(page: Page) -> Page | None:
        if page.number is not None:
            keeper = last_shot.get((page.number, page.type))
            # gleiche Zahl, anderer Titel: eine der beiden Zahlen ist verlesen, keine Neuaufnahme
            return keeper if keeper is not None and _same_titles(page, keeper) else None
        # Seitenzahl auf der (unscharfen) alten Aufnahme unlesbar: gleicher Titel auf einer späteren
        titles = page.analysis.get("recipe_titles") or []
        if page.type == "dish_photo" or not titles:
            return None
        return next(
            (
                later
                for later in last_shot.values()
                if later.type == page.type
                and later.index > page.index
                and any(
                    _title_ratio(t, u) >= TITLE_MATCH_RATIO for t in titles for u in later.analysis["recipe_titles"]
                )
            ),
            None,
        )

    duplicates = {}
    kept = []
    placed = set()
    for page in pages:
        keeper = keeper_of(page)
        if keeper is None or keeper is page:
            if id(page) not in placed:
                kept.append(page)
            continue
        duplicates[page.label] = keeper.label
        if id(keeper) not in placed:
            keeper.slot = page.index if keeper.slot is None else keeper.slot
            kept.append(keeper)
            placed.add(id(keeper))
    return kept, duplicates


def _pick_dish(recipe: Recipe, page: Page) -> None:
    """Eigenen Teller wählen, wenn das Foto mehrere Gerichte zeigt: nach gedruckter Nummer, sonst
    nach dem daneben gedruckten Titel. Kein Treffer: ganzes Foto, zur Prüfung markiert."""
    dishes = page.analysis.get("dishes") or []
    if len(dishes) < 2:
        return
    for position, dish in enumerate(dishes, 1):
        if recipe.number is not None and dish.get("number") == recipe.number:
            recipe.dish = position
            return
    for position, dish in enumerate(dishes, 1):
        if dish.get("title") and _title_ratio(dish["title"], recipe.title) >= TITLE_MATCH_RATIO:
            recipe.dish = position
            return
    recipe.flag(f"Foto {page.label} zeigt {len(dishes)} Gerichte, eigener Teller nicht gefunden")


def _title_words(title: str) -> set[str]:
    return {w for w in re.split(r"[^\wäöüß]+", title.casefold()) if len(w) >= 5} - GENERIC_WORDS


def _described(page: Page, recipes: list[Recipe]) -> bool:
    """Nennt die Seitenanalyse des Fotos (hohe Bilddetailstufe) ein Wort aus den Titeln?
    "Zucchinigerichte" -> Snack-Zucchini, Zucchini-Tatar, …"""
    text = " ".join([page.analysis.get("dish_description") or "", *page.analysis.get("key_ingredients", [])]).casefold()
    return any(w in text for r in recipes for w in _title_words(r.title))


def _numbered_dishes(page: Page) -> bool:
    return sum(d.get("number") is not None for d in page.analysis.get("dishes") or []) >= 2


def _build_recipes(pages: list[Page]) -> list[Recipe]:
    recipes: list[Recipe] = []
    for page in pages:
        if page.type not in ("recipe", "recipe_with_photo"):
            continue
        titles = page.analysis["recipe_titles"] or ["(ohne Titel)"]
        numbers = page.analysis.get("recipe_numbers") or []
        if len(numbers) != len(titles):
            numbers = [None] * len(titles)
        on_page = []
        for title, number in zip(titles, numbers, strict=True):
            recipe = Recipe(
                id=f"R{len(recipes) + 1:03d}",
                title=title,
                page_number=page.number,
                ingredients=page.analysis["key_ingredients"],
                text_pages=[page.label],
                time_index=page.index,
                servings=page.analysis.get("servings"),
                number=number,
            )
            if page.type == "recipe_with_photo":
                recipe.photo_page, recipe.photo_method = page.label, "same_page"
                _pick_dish(recipe, page)
            if title == "(ohne Titel)":
                recipe.flag("kein Titel erkannt")
            recipes.append(recipe)
            on_page.append(recipe)
        if len(on_page) > 1:
            for recipe in on_page:
                recipe.shares_page_with = [r.id for r in on_page if r is not recipe]
                if recipe.number is None:  # nummerierte Sammelseite: Rezept über die Nummer eindeutig
                    recipe.flag("mehrere Rezepte auf einer Seite")
    return recipes


def _attach_continuations(pages: list[Page], recipes: list[Recipe]) -> list[Page]:
    """Gibt die Fortsetzungsseiten zurück, die keinem Rezept zugeordnet werden konnten."""
    by_number = {r.page_number: r for r in recipes if r.page_number is not None}
    orphans = []
    for page in pages:
        if page.type != "continuation":
            continue
        owner = by_number.get(page.number - 1) if page.number is not None else None
        if owner is None:
            earlier = [r for r in recipes if r.time_index < page.index]
            owner = max(earlier, key=lambda r: r.time_index, default=None)
            if owner is None:
                orphans.append(page)
                continue
            owner.flag(f"Fortsetzung {page.label} nur nach Aufnahmezeit zugeordnet")
        owner.text_pages.append(page.label)
        if owner.servings is None:
            owner.servings = page.analysis.get("servings")
        if owner.page_number is not None and page.number is not None:
            by_number[page.number] = owner  # eine dritte Seite kann hieran anschließen
    return orphans


TEXT_PAGE_TYPES = ("recipe", "recipe_with_photo", "continuation")


def _expects_photo(recipe: Recipe, seen_numbers: set[int]) -> bool:
    n = recipe.page_number
    return n is not None and (n - 1 not in seen_numbers or n + 1 not in seen_numbers)


def _check_distance(recipe: Recipe, page: Page, answer: dict, text_numbers: set[int]) -> None:
    distance = abs(recipe.time_index - page.index)
    if answer["confidence"] != "high":
        recipe.flag(f"Foto {page.label}: Modell nur '{answer['confidence']}' sicher ({answer['reason']})")
    elif distance > AUTO_MAX_DISTANCE:
        recipe.flag(f"Foto {page.label}: {distance} Aufnahmen vom Rezept entfernt")
    elif recipe.page_number is not None and not _expects_photo(recipe, text_numbers):
        recipe.flag(f"Foto {page.label}: beide Nachbarseiten von S. {recipe.page_number} sind Textseiten")


def _match_numbered_photo(
    page: Page, recipes: list[Recipe], text_numbers: set[int], vision: Vision, images: dict, usage: Counter
) -> dict | None:
    """Bildseite mit nummerierten Tellern: gehört einer ganzen Sammelseite. Gibt bei Misserfolg
    den Eintrag für unassigned zurück."""
    sets: dict[str, list[Recipe]] = {}
    for r in recipes:
        if r.photo_page is None and r.number is not None and abs(r.time_index - page.index) <= TIME_WINDOW:
            sets.setdefault(r.text_pages[0], []).append(r)
    candidates = sorted(sets.values(), key=lambda rs: abs(rs[0].time_index - page.index))[:MAX_CANDIDATES]
    if not candidates:
        return {"page": page.label, "reason": "Teller nummeriert, aber keine Sammelseite ohne Foto in zeitlicher Nähe"}
    described = [rs for rs in candidates if _described(page, rs)]
    if len(described) == 1:
        for recipe in described[0]:
            recipe.photo_page, recipe.photo_method = page.label, "description"
            _pick_dish(recipe, page)
            if abs(recipe.time_index - page.index) > AUTO_MAX_DISTANCE:
                recipe.flag(f"Foto {page.label}: {abs(recipe.time_index - page.index)} Aufnahmen vom Rezept entfernt")
        return None
    answer = vision.match_photo(
        images[page.label],
        [
            {
                "title": " / ".join(f"{r.number}. {r.title}" for r in rs),
                "ingredients": rs[0].ingredients,
            }
            for rs in candidates
        ],
    )
    usage.update(answer.pop("_usage"))
    choice = answer["choice"]
    if choice is None or not 0 <= choice < len(candidates):
        return {"page": page.label, "reason": f"Modell: keine Sammelseite passt ({answer['reason']})"}
    for recipe in candidates[choice]:
        recipe.photo_page, recipe.photo_method = page.label, "model"
        _pick_dish(recipe, page)
        _check_distance(recipe, page, answer, text_numbers)
    return None


def reference_targets(reference: str, page_number: int) -> list[int]:
    """Gedruckter Fotohinweis -> mögliche Seitenzahlen der Bildseite; leer, wenn das Foto auf der
    Rezeptseite selbst steht oder der Hinweis nicht verstanden wird. Linke Seiten haben gerade
    Nummern. Nur der Teil vor Komma/Doppelpunkt zählt: „siehe rechts, im Hintergrund: X (siehe
    Seite 119)“ nennt mit 119 das andere Rezept."""
    head = re.split(r"[,:]", reference.casefold())[0]
    left = page_number - page_number % 2
    if "doppelseite" in head:
        if re.search(r"folgend|nächst", head):
            shift = 2
        elif re.search(r"vorher|vorig", head):
            shift = -2
        else:
            return []
        targets = [left + shift, left + shift + 1]
    elif match := re.search(r"seiten?\s+(\d+)(?:\s*[-–]\s*(\d+))?", head):
        first = int(match[1])
        return list(range(first, int(match[2] or first) + 1))
    else:
        targets = [left, left + 1]
    if re.search(r"\blinks\b", head):
        targets = targets[:1]
    elif re.search(r"\brechts\b", head):
        targets = targets[1:]
    elif "doppelseite" not in head:
        return []  # „siehe oben/unten“: auf derselben Seite
    return [t for t in targets if t != page_number]


def estimate_page_numbers(pages: list[Page]) -> dict[str, tuple[int, int]]:
    """Mögliche Seitenzahlen jeder Aufnahme als Bereich (von, bis): gedruckt, sonst von der
    nächsten nummerierten Aufnahme davor vorwärts und von der danach rückwärts abgezählt. Fehlen
    dazwischen Seiten (Doppelseite in einem Foto, nicht fotografiert), wird der Bereich breiter."""
    ordered = sorted(pages, key=lambda p: p.index)
    numbered = [(pos, p.number) for pos, p in enumerate(ordered) if p.number is not None]
    estimates = {}
    for pos, page in enumerate(ordered):
        if page.number is not None:
            estimates[page.label] = (page.number, page.number)
            continue
        guesses = [n + pos - at for at, n in numbered if at < pos][-1:]
        guesses += [n - (at - pos) for at, n in numbered if at > pos][:1]
        if guesses:
            estimates[page.label] = (min(guesses), max(guesses))
    return estimates


def _match_references(pages: list[Page], recipes: list[Recipe]) -> tuple[set[str], dict[str, tuple[str, set[str]]]]:
    """Fotos über den gedruckten Hinweis zuordnen: Bildseite mit genau passender Seitenzahl, sonst
    die einzige, auf die der Hinweis passen kann. Gibt die vergebenen Bildseiten zurück und je
    offenem Rezept den Hinweis mit den Bildseiten, die dazu passen könnten (fürs Bildmodell)."""
    by_label = {p.label: p for p in pages}
    estimates = estimate_page_numbers(pages)
    photos = [p for p in pages if p.type == "dish_photo" and p.label in estimates]
    claimed: set[str] = set()
    open_hints: dict[str, tuple[str, set[str]]] = {}
    for recipe in recipes:
        if recipe.photo_page is not None:
            continue
        for label in recipe.text_pages:
            page = by_label[label]
            reference = page.analysis.get("photo_reference")
            if not reference or page.number is None:
                continue
            targets = reference_targets(reference, page.number)
            if not targets:
                continue
            exact = [p for p in photos if estimates[p.label][0] == estimates[p.label][1] in targets]
            possible = [p for p in photos if any(estimates[p.label][0] <= t <= estimates[p.label][1] for t in targets)]
            hits = exact or (possible if len(possible) == 1 else [])
            if not hits:
                open_hints[recipe.id] = (reference, {p.label for p in possible})
                continue
            hit = min(hits, key=lambda p: (p.label in claimed, abs(p.index - recipe.time_index)))
            recipe.photo_page, recipe.photo_method = hit.label, "reference"
            recipe.photo_page_number = estimates[hit.label][0] if hit in exact else None
            claimed.add(hit.label)
            open_hints.pop(recipe.id, None)
            break
    return claimed, open_hints


def _match_photos(
    pages: list[Page],
    recipes: list[Recipe],
    text_numbers: set[int],
    vision: Vision,
    images: dict,
    claimed: frozenset[str] = frozenset(),
) -> tuple[list[dict], dict]:
    usage = Counter()
    unassigned = []
    for page in pages:
        if page.type != "dish_photo" or page.label in claimed:
            continue
        if _numbered_dishes(page):
            miss = _match_numbered_photo(page, recipes, text_numbers, vision, images, usage)
            if miss:
                unassigned.append(miss)
            continue
        open_recipes = [r for r in recipes if r.photo_page is None]
        titled = [
            r
            for t in page.analysis["recipe_titles"]
            for r in open_recipes
            if _title_ratio(t, r.title) >= TITLE_MATCH_RATIO
        ]
        if len(titled) == 1:
            recipe = titled[0]
            recipe.photo_page, recipe.photo_method = page.label, "title"
            continue

        candidates = sorted(
            (r for r in open_recipes if abs(r.time_index - page.index) <= TIME_WINDOW),
            key=lambda r: abs(r.time_index - page.index),
        )[:MAX_CANDIDATES]
        if not candidates:
            unassigned.append({"page": page.label, "reason": "kein Rezept ohne Foto in zeitlicher Nähe"})
            continue

        answer = vision.match_photo(
            images[page.label], [{"title": r.title, "ingredients": r.ingredients} for r in candidates]
        )
        usage.update(answer.pop("_usage"))
        choice = answer["choice"]
        if choice is None or not 0 <= choice < len(candidates):
            unassigned.append({"page": page.label, "reason": f"Modell: keins passt ({answer['reason']})"})
            continue

        recipe = candidates[choice]
        recipe.photo_page, recipe.photo_method = page.label, "model"
        _check_distance(recipe, page, answer, text_numbers)
    return unassigned, dict(usage)


def _infer_photo_numbers(recipes: list[Recipe], by_label: dict[str, Page], seen_numbers: set[int]) -> None:
    """Gibt jeder getrennten Bildseite die Nummer der freien Nachbarseite ihres Rezepts.

    Vor dem Rezept fotografiert -> Seite vor der ersten Textseite, danach -> nach der letzten.
    Sind beide Nachbarseiten frei, entscheidet die Aufnahmereihenfolge.
    """
    for recipe in recipes:
        if recipe.photo_page is None or recipe.photo_method in ("same_page", "reference"):
            continue
        numbers = [by_label[label].number for label in recipe.text_pages if by_label[label].number is not None]
        if not numbers:
            continue
        before, after = min(numbers) - 1, max(numbers) + 1
        free = [n for n in (before, after) if n not in seen_numbers]
        if len(free) == 1:
            recipe.photo_page_number = free[0]
        elif len(free) == 2:
            photo_first = by_label[recipe.photo_page].index < recipe.time_index
            recipe.photo_page_number = before if photo_first else after


def _collect_notes(recipes: list[Recipe], by_label: dict[str, Page]) -> None:
    for recipe in recipes:
        labels = list(recipe.text_pages)
        if recipe.photo_page and recipe.photo_page not in labels:
            labels.append(recipe.photo_page)
        for label in labels:
            for text in by_label[label].analysis.get("handwritten_notes", []):
                note = {"text": text, "kind": "other", "verdict": None, "person": None}  # Art: erst beim Nachlesen
                if note not in recipe.notes:
                    recipe.notes.append(note)


def _flag_illegible(recipes: list[Recipe], by_label: dict[str, Page]) -> None:
    for recipe in recipes:
        for label in recipe.text_pages:
            if by_label[label].analysis.get("text_legible") is False:
                recipe.flag(f"Seite {label} unscharf - bitte neu fotografieren (Neuaufnahme ins selbe Album)")


def build(pages: list[Page], vision: Vision, images: dict) -> Result:
    pages, bursts = _drop_bursts(pages)
    number_fixes = _fix_misread_numbers(pages)
    pages, duplicates = _drop_duplicates(pages)
    duplicates = {**bursts, **duplicates}
    seen_numbers = {p.number for p in pages if p.number is not None}
    # Nur Textseiten: eine fotografierte Bildseite daneben spricht für, nicht gegen ein Foto.
    text_numbers = {p.number for p in pages if p.number is not None and p.type in TEXT_PAGE_TYPES}
    recipes = _build_recipes(pages)
    orphans = _attach_continuations(pages, recipes)
    claimed, open_hints = _match_references(pages, recipes)
    unassigned, usage = _match_photos(pages, recipes, text_numbers, vision, images, frozenset(claimed))
    for recipe in recipes:
        if recipe.id not in open_hints:
            continue
        reference, possible = open_hints[recipe.id]
        if recipe.photo_page in possible:  # Hinweis bestätigt die Wahl des Modells
            recipe.reasons = [r for r in recipe.reasons if not r.startswith(f"Foto {recipe.photo_page}:")]
            recipe.status = "check" if recipe.reasons else "ok"
        else:
            recipe.flag(f"Fotohinweis „{reference}“: passende Bildseite nicht gefunden")
    unassigned += [{"page": p.label, "reason": "Fortsetzung ohne Rezept"} for p in orphans]

    for recipe in recipes:
        if recipe.photo_page is None and _expects_photo(recipe, seen_numbers):
            recipe.reasons.append("kein Foto, Nachbarseite fehlt (Bildseite nicht fotografiert?)")

    for recipe in recipes:
        for label in recipe.text_pages:
            if label in number_fixes:
                read, guess = number_fixes[label]
                recipe.flag(f"Seite {label}: S. {read} gelesen, aus den Nachbarseiten S. {guess or '?'} erschlossen")

    by_label = {p.label: p for p in pages}
    _infer_photo_numbers(recipes, by_label, seen_numbers)
    _collect_notes(recipes, by_label)
    _flag_illegible(recipes, by_label)

    missing = []
    if seen_numbers:
        known = seen_numbers | {r.photo_page_number for r in recipes if r.photo_page_number is not None}
        missing = [n for n in range(min(seen_numbers), max(seen_numbers) + 1) if n not in known]

    return Result(
        recipes=recipes,
        unassigned_photos=unassigned,
        duplicates=duplicates,
        other_pages=[p.label for p in pages if p.type == "other"],
        missing_page_numbers=missing,
        photo_page_count=sum(p.type == "dish_photo" for p in pages),
        match_usage=usage,
        number_fixes=number_fixes,
    )
