"""Plan pro Rezept aus recipes.csv: Kapitel, Autoren, gedruckte Einleitung, Portionen,
Foto, Notizen und Tags - alles, was der Import und sync aus den Buchdaten übernehmen."""

import csv
import json
from dataclasses import dataclass, field
from pathlib import Path

from . import crop

UNCHECKED_TAG = "ungeprüft"
SKIP_STATUS = "skip"  # in recipes.csv als status eintragen, um ein Rezept auszulassen
CHAPTER_PREFIX = "Kapitel: "  # Tag aus der Kapitel-Kopfzeile, Seitenbereiche in chapters.csv
CHAPTERS_FILE = "chapters.csv"
BOOK_PREFIX = "Buch: "
AUTHOR_PREFIX = "Autor: "  # Tag pro Autor des Buchs, Namen in authors.txt (einer pro Zeile)
AUTHORS_FILE = "authors.txt"
DESCRIPTIONS_FILE = "descriptions.csv"  # recipe_id, description: gedruckter Einleitungstext (Befehl descriptions)
YIELDS_FILE = "yields.csv"  # recipe_id, quantity, text: „Ergibt 15 Brownie-Cookies“ (Befehl ergibt)


@dataclass
class Plan:
    recipe_id: str
    title: str
    text_images: list[Path]
    photo: Path | None
    hint: str
    tags: list[str]
    notes: list[dict] = field(default_factory=list)
    servings: float | None = None
    servings_source: str = ""  # recipes.csv | Seite | Buch-Standard | "" (nicht gesetzt)
    chapter: str | None = None  # None: Buch ohne chapters.csv oder Seite vor dem ersten Kapitel
    book_chapters: list[str] = field(default_factory=list)  # alle Kapitel dieses Buchs (chapters.csv)
    authors: list[str] = field(default_factory=list)  # leer: Buch ohne authors.txt, Tags bleiben, wie sie sind
    description: str | None = None  # None: kein Eintrag in descriptions.csv, Beschreibung bleibt
    yield_quantity: float | None = None  # „Ergibt 15 Brownie-Cookies“: 15 (yields.csv)
    yield_text: str | None = None  # … „Brownie-Cookies“; None: kein Eintrag, Ergibt bleibt leer

    @property
    def yield_label(self) -> str | None:
        if not self.yield_text and self.yield_quantity is None:
            return None
        return " ".join(x for x in (f"{self.yield_quantity:g}" if self.yield_quantity else "", self.yield_text) if x)


# kleine Wörter in Großbuchstaben-Titeln ("SHISHITO- UND SHIITAKE-TERIYAKI"), sonst Kürzel wie BLT
SMALL_TITLE_WORDS = {"und", "oder", "mit", "in", "im", "vom", "von", "auf", "aus", "der", "die", "das", "à"}


def _capitalize(part: str) -> str:
    """ "(RÜHREI" -> "(Rührei", "„GARNELE“" -> "„Garnele“": erster Buchstabe groß, Satzzeichen davor bleiben."""
    lower = part.lower()
    for i, char in enumerate(lower):
        if char.isalpha():
            return lower[:i] + char.upper() + lower[i + 1 :]
    return lower


def _normal_word(word: str, after_comma: bool) -> str:
    if not word.isupper():
        return word  # normal gedruckt ("mit Mandarinen-Mayonnaise") bleibt, wie es ist
    if word.lower() in SMALL_TITLE_WORDS:
        return word.lower()
    if after_comma and "-" not in word:
        return word.lower()  # "GYOZA, TRADITIONELL": nach dem Komma folgt meist eine Beschreibung
    if len(word.strip("()„“\"',.")) <= 3 and "-" not in word:
        return word  # Kürzel wie BLT
    return "-".join(_capitalize(part) for part in word.split("-"))


def normal_case(title: str) -> str:
    """Kapitälchen-Titel aus der Analyse ("HÄHNCHENBRUST UNGARISCH") normal schreiben; Kürzel wie BLT bleiben.

    Nur Wörter in Großbuchstaben ändern sich; Teile nach Bindestrich, „ und ( beginnen groß."""
    words = title.split()
    if not any(len(word) >= 4 and word.isupper() for word in words):
        return title
    return " ".join(_normal_word(w, i > 0 and words[i - 1].endswith(",")) for i, w in enumerate(words))


def parse_notes(value: str) -> list[dict]:
    """ "Bewertung (K): lecker | Zutaten: weniger Zucker" -> Mealie-Notizen {title, text}.

    Einträge mit gleicher Überschrift werden eine Notiz (Markdown-Aufzählung), in der Reihenfolge
    ihres ersten Auftretens."""
    texts: dict[str, list[str]] = {}
    for part in filter(None, (p.strip() for p in value.split(" | "))):
        title, sep, text = part.partition(": ")
        if not sep:
            title, text = "Notiz", part
        texts.setdefault(title, []).append(text.strip())
    return [{"title": title, "text": _bulleted(items)} for title, items in texts.items()]


def _bulleted(items: list[str]) -> str:
    """Ein Eintrag bleibt wie er ist; mehrere werden Aufzählungspunkte (Folgezeilen eingerückt)."""
    if len(items) == 1:
        return items[0]
    bullets = []
    for item in items:
        first, *rest = item.removeprefix("- ").split("\n")
        bullets.append("\n".join([f"- {first}"] + [f"  {line.strip()}" for line in rest]))
    return "\n".join(bullets)


def load_chapters(folder: Path) -> list[tuple[int, str]]:
    """chapters.csv (first_page, chapter): Kapitel gilt ab first_page bis zum nächsten; [] ohne Datei."""
    path = folder / CHAPTERS_FILE
    if not path.exists():
        return []
    with path.open(newline="") as f:
        chapters = [(int(row["first_page"]), row["chapter"].strip()) for row in csv.DictReader(f)]
    return sorted(chapters)


def load_authors(folder: Path) -> list[str]:
    """authors.txt: ein Autor pro Zeile; [] ohne Datei."""
    path = folder / AUTHORS_FILE
    if not path.exists():
        return []
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_descriptions(folder: Path) -> dict[str, str]:
    """descriptions.csv (recipe_id, description) -> {Rezept-ID: Text}; {} ohne Datei."""
    path = folder / DESCRIPTIONS_FILE
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as f:
        return {row["recipe_id"].strip().upper(): row["description"].strip() for row in csv.DictReader(f)}


def load_yields(folder: Path) -> dict[str, tuple[float | None, str]]:
    """yields.csv (recipe_id, quantity, text) -> {Rezept-ID: (Menge, Text)}; {} ohne Datei."""
    path = folder / YIELDS_FILE
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as f:
        return {
            row["recipe_id"].strip().upper(): (
                float(row["quantity"].replace(",", ".")) if row["quantity"].strip() else None,
                row["text"].strip(),
            )
            for row in csv.DictReader(f)
            if row["quantity"].strip() or row["text"].strip()
        }


def chapter_for(page: str, chapters: list[tuple[int, str]]) -> str | None:
    """Kapitel zur gedruckten Seitenzahl; None ohne Seitenzahl oder vor dem ersten Kapitel."""
    if not page.strip().isdigit():
        return None
    found = None
    for first_page, name in chapters:
        if int(page) >= first_page:
            found = name
    return found


def servings_for(
    row: dict, printed: int | None, default: float | None, has_yield: bool = False
) -> tuple[float | None, str]:
    """Portionen: recipes.csv (Korrektur) vor Angabe auf der Seite vor Standard des Buchs. Mit
    Ergibt-Angabe („Ergibt 15 Cookies“) kein Standard: Personen stehen dann nicht im Buch."""
    value = (row.get("servings") or "").strip().replace(",", ".")
    if value:
        number = float(value)
        return number, "Seite" if printed is not None and number == printed else "recipes.csv"
    if default and not has_yield:
        return default, "Buch-Standard"
    return None, ""


@dataclass
class Book:
    """Was für alle Rezepte eines Buchs gleich ist.

    pages: Label -> {"preview", "analysis", "asset_id"}; photo_numbers: Rezept-ID -> erschlossene
    Fotoseite; printed_servings: Rezept-ID -> gedruckte Portionen (aus groups.json)."""

    album: str
    folder: Path
    pages: dict[str, dict]
    photo_numbers: dict
    default_servings: float | None = None
    chapters: list[tuple[int, str]] = ()
    authors: list[str] = ()
    descriptions: dict[str, str] = field(default_factory=dict)
    printed_servings: dict[str, int | None] = field(default_factory=dict)
    yields: dict[str, tuple[float | None, str]] = field(default_factory=dict)


def build_plan(row: dict, book: Book) -> Plan:
    """Plan für eine Zeile aus recipes.csv."""
    album, folder, pages, photo_numbers = book.album, book.folder, book.pages, book.photo_numbers
    text_labels = row["text_pages"].split()
    page = row["page"] or "?"
    source = f"{album}, S. {page}"
    photo = None
    if row["photo_page"]:
        photo = _photo_for(pages[row["photo_page"]], folder, _int(row.get("dish")))
        if row["photo_page"] not in text_labels and photo_numbers.get(row["recipe_id"]):
            source += f", Foto S. {photo_numbers[row['recipe_id']]}"
    analyses = [pages[label]["analysis"] for label in text_labels]
    number = _int(row.get("number"))
    side_notes = list(
        {
            (a["side_note"]["heading"].strip().rstrip(":"), a["side_note"]["text"]): 0
            for a in analyses
            if a.get("side_note")
        }
    )
    ingredients = (
        "Zutaten nur aus der gedruckten Zutatenliste - keine Zutaten aus dem Zubereitungstext ergänzen."
        if all(a.get("has_ingredient_list", True) for a in analyses)
        else "Das Rezept hat keine eigene Zutatenliste: die Zutaten mit Mengen aus seinem Text übernehmen, "
        "nur die dieses Rezepts."
    )
    hint = (
        f"Rezept {f'Nr. {number} ' if number is not None else ''}„{normal_case(row['title'])}“ von Seite "
        f"{page} aus dem Kochbuch „{album}“. Übernimm nur dieses Rezept, in der Sprache des Buchs und so "
        "wie gedruckt. Titel in normaler Groß- und Kleinschreibung, nicht in Großbuchstaben. "
        f"{ingredients} Keine Zeitangaben übernehmen. Handschriftliche "
        "Notizen und Post-its nicht übernehmen. Beschreibung: nur den gedruckten Einleitungstext des "
        "Rezepts wörtlich übernehmen; gibt es keinen, die Beschreibung leer lassen - nichts selbst formulieren."
        + "".join(f" Die Randspalte „{heading}“ gehört nicht zum Rezept." for heading, _ in side_notes)
    )
    tags = [f"{BOOK_PREFIX}{album}", UNCHECKED_TAG] + ([row["verdict"]] if row.get("verdict") else [])
    chapter = chapter_for(row["page"], book.chapters)
    if chapter:
        tags.append(CHAPTER_PREFIX + chapter)
    tags += [AUTHOR_PREFIX + a for a in book.authors]
    printed = book.printed_servings.get(row["recipe_id"])
    yield_quantity, yield_text = book.yields.get(row["recipe_id"], (None, None))
    has_yield = row["recipe_id"] in book.yields
    servings, servings_source = servings_for(row, printed, book.default_servings, has_yield)
    return Plan(
        yield_quantity=yield_quantity,
        yield_text=yield_text or None,
        servings=servings,
        servings_source=servings_source,
        chapter=chapter,
        book_chapters=[name for _, name in book.chapters],
        authors=list(book.authors),
        description=book.descriptions.get(row["recipe_id"]),
        recipe_id=row["recipe_id"],
        title=row["title"],
        text_images=[folder / pages[label]["preview"] for label in text_labels],
        photo=photo,
        hint=hint,
        tags=tags,
        notes=[{"title": "Quelle", "text": source}]
        + [{"title": heading, "text": text} for heading, text in side_notes]
        + parse_notes(row.get("notes", "")),
    )


def _int(value: str | None) -> int | None:
    return int(value) if value and value.strip() else None


def _photo_for(page: dict, folder: Path, dish_position: int | None = None) -> Path:
    """Zuschnitt des Fotos (bei mehreren Gerichten: des eigenen Tellers); fehlt er (z. B. Foto in
    recipes.csv geändert), wird er jetzt erzeugt."""
    target = crop.crop_path(folder, page["asset_id"], dish_position)
    if target.exists():
        return target
    dish = crop.dish_box(page["analysis"], dish_position)
    if not dish:
        return folder / page["preview"]
    return crop.crop_dish(folder / page["preview"], dish, target, page["analysis"].get("photo_bbox"))


def inferred_page_number(label: str, pages: dict[str, dict]) -> int | None:
    """Seitenzahl einer Bildseite (meist ohne gedruckte Zahl) aus der nächsten Seite mit Zahl davor
    und danach (Labels P001… in Aufnahmereihenfolge); nur wenn beide Richtungen übereinstimmen."""
    own = pages[label]["analysis"].get("printed_page_number")
    if own is not None:
        return own
    index, guesses = int(label[1:]), set()
    for step in (-1, 1):
        other = index + step
        while f"P{other:03d}" in pages:
            number = pages[f"P{other:03d}"]["analysis"].get("printed_page_number")
            if number is not None:
                guesses.add(number - (other - index))
                break
            other += step
    return guesses.pop() if len(guesses) == 1 else None


BOOK_FILE = "book.json"  # Angaben zum ganzen Buch, bisher nur der Portionen-Standard


def book_servings(folder: Path, given: float | None = None) -> float | None:
    """Portionen-Standard des Buchs: angegeben (--portionen) wird er gemerkt, sonst der gemerkte.
    So kennt schon group (Notizen-Prüfung) den Standard, und import braucht ihn nicht erneut."""
    file = folder / BOOK_FILE
    data = json.loads(file.read_text()) if file.exists() else {}
    if given is not None:
        if data.get("servings") != given:
            file.write_text(json.dumps({**data, "servings": given}, indent=1) + "\n")
        return given
    return data.get("servings")


def load_plans(album: str, folder: Path, default_servings: float | None = None) -> list[Plan]:
    assets = {e["asset_id"]: e for e in json.loads((folder / "assets.json").read_text())}
    pages = {}
    for label, asset_id in json.loads((folder / "pages.json").read_text()).items():
        analysis = json.loads((folder / "analysis" / f"{asset_id}.json").read_text())
        pages[label] = {"asset_id": asset_id, "preview": assets[asset_id]["preview"], "analysis": analysis}
    groups = json.loads((folder / "groups.json").read_text())
    # erschlossene Fotoseite nur, solange das Foto in recipes.csv nicht geändert wurde
    original_photo = {r["id"]: (r["photo_page"], r["photo_page_number"]) for r in groups["recipes"]}
    with (folder / "recipes.csv").open(newline="") as f:
        rows = [r for r in csv.DictReader(f) if r["status"] != SKIP_STATUS]
    photo_numbers = {}
    for r in rows:
        if r["recipe_id"] in original_photo and original_photo[r["recipe_id"]][0] == r["photo_page"]:
            photo_numbers[r["recipe_id"]] = original_photo[r["recipe_id"]][1]
        elif r["photo_page"] in pages:  # Foto von Hand geändert: Seitenzahl aus den Nachbarseiten
            photo_numbers[r["recipe_id"]] = inferred_page_number(r["photo_page"], pages)
    book = Book(
        album,
        folder,
        pages,
        photo_numbers,
        default_servings,
        chapters=load_chapters(folder),
        authors=load_authors(folder),
        descriptions=load_descriptions(folder),
        printed_servings={r["id"]: r.get("servings") for r in groups["recipes"]},
        yields=load_yields(folder),
    )
    return [build_plan(r, book) for r in rows]
