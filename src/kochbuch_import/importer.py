"""Import nach Mealie: recipes.csv (mit den Korrekturen des Nutzers) -> ein Mealie-Rezept pro Zeile.

Pro Rezept: KI-Import aus den Textseiten, zugeschnittenes Foto als Rezeptbild, Tags
`Buch: <album>`, `ungeprüft` und ggf. die Bewertung, Notizen mit Quelle und Post-its.
Bereits importierte Rezepte stehen in imported.json und werden übersprungen; dort stehen auch
die vom Import angelegten Tags, damit rollback() genau das wieder entfernen kann.
"""

import copy
import csv
import itertools
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import crop
from .mealie import Mealie
from .naming import name_key

FOOD_ALIASES_FILE = Path(__file__).with_name("food_aliases.csv")  # vom Nutzer freigegebene Zuordnungen
APPROVED_FOODS_FILE = Path(__file__).with_name("approved_foods.csv")  # vom Nutzer behaltene neue Lebensmittel
UNCHECKED_TAG = "ungeprüft"
SKIP_STATUS = "skip"  # in recipes.csv als status eintragen, um ein Rezept auszulassen
CHAPTER_PREFIX = "Kapitel: "  # Tag aus der Kapitel-Kopfzeile, Seitenbereiche in chapters.csv
CHAPTERS_FILE = "chapters.csv"
BOOK_PREFIX = "Buch: "
AUTHOR_PREFIX = "Autor: "  # Tag pro Autor des Buchs, Namen in authors.txt (einer pro Zeile)
AUTHORS_FILE = "authors.txt"
DESCRIPTIONS_FILE = "descriptions.csv"  # recipe_id, description: gedruckter Einleitungstext (Befehl descriptions)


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


def chapter_for(page: str, chapters: list[tuple[int, str]]) -> str | None:
    """Kapitel zur gedruckten Seitenzahl; None ohne Seitenzahl oder vor dem ersten Kapitel."""
    if not page.strip().isdigit():
        return None
    found = None
    for first_page, name in chapters:
        if int(page) >= first_page:
            found = name
    return found


def servings_for(row: dict, printed: int | None, default: float | None) -> tuple[float | None, str]:
    """Portionen: recipes.csv (Korrektur) vor Angabe auf der Seite vor Standard des Buchs."""
    value = (row.get("servings") or "").strip().replace(",", ".")
    if value:
        number = float(value)
        return number, "Seite" if printed is not None and number == printed else "recipes.csv"
    if default:
        return default, "Buch-Standard"
    return None, ""


def build_plan(
    row: dict,
    album: str,
    folder: Path,
    pages: dict[str, dict],
    photo_numbers: dict,
    default_servings: float | None = None,
    printed_servings: int | None = None,
    chapters: list[tuple[int, str]] = (),
    authors: list[str] = (),
    descriptions: dict[str, str] | None = None,
) -> Plan:
    """pages: Label -> {"preview", "analysis", "asset_id"}; photo_numbers: Rezept-ID -> erschlossene Fotoseite."""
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
    chapter = chapter_for(row["page"], chapters)
    if chapter:
        tags.append(CHAPTER_PREFIX + chapter)
    tags += [AUTHOR_PREFIX + a for a in authors]
    servings, servings_source = servings_for(row, printed_servings, default_servings)
    return Plan(
        servings=servings,
        servings_source=servings_source,
        chapter=chapter,
        book_chapters=[name for _, name in chapters],
        authors=list(authors),
        description=(descriptions or {}).get(row["recipe_id"]),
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
    printed = {r["id"]: r.get("servings") for r in groups["recipes"]}
    chapters, authors, descriptions = load_chapters(folder), load_authors(folder), load_descriptions(folder)
    return [
        build_plan(
            r,
            album,
            folder,
            pages,
            photo_numbers,
            default_servings,
            printed.get(r["recipe_id"]),
            chapters,
            authors,
            descriptions,
        )
        for r in rows
    ]


def load_state(state_file: Path) -> dict:
    """{"recipes": {Rezept-ID: Slug}, "created_tags": [...], "created_foods"/"created_units": [{id, name}]}."""
    state = json.loads(state_file.read_text()) if state_file.exists() else {}
    return {
        "recipes": state.get("recipes", {}),
        "created_tags": state.get("created_tags", []),
        "created_foods": state.get("created_foods", []),
        "created_units": state.get("created_units", []),
        # Dubletten: vorhandenes Rezept nur ergänzt - {Rezept-ID: {"slug", "tags", "notes"}}
        "merged": state.get("merged", {}),
        # Web-Fassungen, die durch die Buchfassung ersetzt und gelöscht wurden - {Rezept-ID: {"slug", "name"}}
        "replaced": state.get("replaced", {}),
    }


def save_state(state_file: Path, state: dict) -> None:
    state_file.write_text(json.dumps(state, indent=1, ensure_ascii=False))


def _remember_created(mealie: Mealie, state: dict) -> None:
    for name in mealie.created_tags:
        if name not in state["created_tags"]:
            state["created_tags"].append(name)
    for kind in ("foods", "units"):
        known = {x["id"] for x in state[f"created_{kind}"]}
        state[f"created_{kind}"] += [x for x in getattr(mealie, f"created_{kind}") if x["id"] not in known]


# Beiwörter, die kein eigenes Lebensmittel ausmachen ("superfrische Eier" -> Eier, Hinweis
# "superfrische"). Bewusst kurz: "getrocknete Tomaten" bleibt ein eigenes Lebensmittel.
DESCRIPTOR = re.compile(
    r"^(super)?(frisch|echt|cremig|kalt|warm|heiß|lauwarm|zimmerwarm|klein|groß|lang|reif|fein|grob|weich"
    r"|scharf|hochwertig|gut|best|bio|etwas|einige|wenig|viel|jung"  # jung wie frisch (Nutzer); Sorten wie junger Gouda: food_aliases.csv
    r"|gerieben|gehackt|gemahlen|gewürfelt|geschält|unbehandelt)\w*$",  # Zubereitung, kein eigenes Produkt (anders als getrocknet)
    re.IGNORECASE,
)
# Ganze Zeile im Hinweis ("optional: frisch geriebene Meerrettichwurzel nach Geschmack"): das ist Hinweis
OPTIONAL_PHRASES = re.compile(r"^\s*optional:?\s*|\s*,?\s*\b(nach Geschmack|nach Belieben)\s*$", re.IGNORECASE)


def _split_optional(line: str) -> tuple[str, str]:
    """ "optional: Meerrettich nach Geschmack" -> ("Meerrettich", "optional, nach Geschmack")."""
    phrases = [m.group().strip(" ,:") for m in OPTIONAL_PHRASES.finditer(line)]
    return OPTIONAL_PHRASES.sub("", line).strip(), ", ".join(phrases)


DESCRIPTOR_PHRASES = ("eine handvoll", "ein paar", "eine prise", "ein schuss", "ein spritzer")


def split_descriptors(name: str) -> tuple[str, str]:
    """ "superfrische Eier" -> ("Eier", "superfrische"); ohne bekanntes Beiwort unverändert."""
    words, prefix = name.split(), []
    while len(words) > 1:
        two = " ".join(words[:2]).casefold()
        if two in DESCRIPTOR_PHRASES:
            prefix += words[:2]
            words = words[2:]
        elif DESCRIPTOR.match(words[0]):
            prefix.append(words.pop(0))
        else:
            break
    if words and words[0].casefold().startswith("lieblings") and len(words[0]) > len("lieblings"):
        rest = words[0][len("lieblings") :]  # "Lieblings-" ist kein Hinweis zur Zutat, nur Tonfall des Buchs
        words[0] = rest[:1].upper() + rest[1:]
    if words and words[0].startswith("-") and len(words[0]) > 1:
        rest = words[0].lstrip("-")  # Parser hat "Lieblings" schon abgetrennt: "-Tsukemono"
        words[0] = rest[:1].upper() + rest[1:]
    while words and words[0] in (":", ";"):  # "optional: geröstetes Knoblauchöl" -> ": geröstetes Knoblauchöl"
        words.pop(0)
    return " ".join(words), " ".join(prefix)


def _stem(word: str) -> str:
    return re.sub(r"(e|er|es|en|em)$", "", word.casefold().strip(".,;:()"))


def _base_form(word: str) -> str:
    """Ungebeugtes Adjektiv ("kleinblättrige" -> "kleinblättrig"); passt zu jedem Geschlecht."""
    if word.isalpha() and word.islower() and len(word) > 4:
        return re.sub(r"(em|en|er|es|e)$", "", word)
    return word


def merge_note(descriptors: str, note: str) -> str:
    """Beiwörter vor den Hinweis setzen, außer sie stehen schon darin ("echter" + "echt; ca. 125 g")."""
    present = {_stem(w) for w in note.split()}
    new = " ".join(w for w in descriptors.split() if _stem(w) not in present)
    return f"{new}, {note}" if new and note else new or note


ALTERNATIVE_WORDS = r"\b(oder|wahlweise|alternativ|ersatzweise|stattdessen)\b"
ALTERNATIVE = re.compile(r"\(?" + ALTERNATIVE_WORDS + r"[^)]*\)?", re.IGNORECASE)


def _with_alternative(note: str, line: str) -> str:
    """ "4 EL Rinderbrühe (oder Gemüsebrühe)": der Parser verschluckt die Alternative oft - wieder anhängen.
    Steht sie in Klammern oder hinter einem Komma, gilt die ganze Klammer bzw. der ganze Nebensatz
    ("…, empfehlenswert z. B. Lasagne-Platten oder Cannelloni"), nicht erst ab "oder"."""
    paren = re.search(r"\(([^)]*" + ALTERNATIVE_WORDS + r"[^)]*)\)", line, re.IGNORECASE)
    clause = re.search(r",\s*([^,]*" + ALTERNATIVE_WORDS + r"[^,]*)$", line, re.IGNORECASE)
    found = ALTERNATIVE.search(line)
    if (paren or clause) and re.search(ALTERNATIVE_WORDS, note, re.IGNORECASE):
        # Parser hat nur einen Teil der Alternative behalten ("alternativ 4–6"): durch die ganze ersetzen
        note = ", ".join(s for s in note.split(", ") if not re.search(ALTERNATIVE_WORDS, s, re.IGNORECASE))
    elif re.search(ALTERNATIVE_WORDS, note, re.IGNORECASE):
        return note
    if paren:
        alternative = paren.group(1).strip()
    elif clause:
        alternative = clause.group(1).strip()
        if line[clause.start() - 1] == "-":  # "Somen-, Ramen- oder Udon-Nudeln": Aufzählung mit Ergänzungsstrich
            alternative = f"oder {alternative}"
    elif found:
        alternative = found.group().strip("() ,")
    else:
        return note
    # Teile, die der Parser vom Anfang der Alternative behalten hat ("einige; z. B."), fallen weg
    kept = [p for p in re.split(r"\s*[;,]\s*", note) if p and p.casefold() not in alternative.casefold()]
    return ", ".join([*kept, alternative])


def _with_alias_note(alias_note: str, note: str) -> str:
    """Hinweis aus food_aliases.csv vor den Hinweis setzen. Enthält er selbst eine Alternative
    ("Reis- oder Weißweinessig" -> Weißweinessig, "oder Reisessig"), gilt er wörtlich und ersetzt
    die aus der Zeile angehängte; sonst wortweise wie merge_note."""
    if not re.search(ALTERNATIVE_WORDS, alias_note, re.IGNORECASE):
        return merge_note(alias_note, note)
    rest = []
    for part in filter(None, note.split(", ")):
        if not re.search(ALTERNATIVE_WORDS, part, re.IGNORECASE):
            rest.append(part)
        elif alias_note.casefold() in part.casefold():  # "oder Erdnussbutter nach Belieben": Wendung bleibt
            start = part.casefold().index(alias_note.casefold())
            tail = (part[:start] + part[start + len(alias_note) :]).strip()
            if NOTE_PHRASE.match(tail + " "):
                rest.append(tail)
    return ", ".join(filter(None, [alias_note, *rest]))


# "helle oder hellbraune Miso-Paste": zwei Beiwörter teilen sich ein Lebensmittel
SHARED_NOUN = re.compile(r"^([a-zäöüß]+e)\s+oder\s+([a-zäöüß]+e)\s+([A-ZÄÖÜ][\wäöüß-]*)$")


def _without_alternative(name: str) -> tuple[str, str]:
    """ "Bittersalat, z. B. Rauke oder Frisèe" -> ("Bittersalat", "z. B. Rauke oder Frisèe"): der
    Nebensatz mit der Alternative gehört in den Hinweis, nicht in den Namen."""
    clause = re.search(r"(?<!-),([^,]*" + ALTERNATIVE_WORDS + r".*)$", name, re.IGNORECASE)  # nicht "Somen-, …"
    if clause:
        return name[: clause.start()].strip(), clause.group(1).strip()
    shared = SHARED_NOUN.match(name)
    if shared:  # "rote oder braune Miso-Paste" -> Miso-Paste, Hinweis "rote oder braune"
        return shared.group(3), f"{shared.group(1)} oder {shared.group(2)}"
    # "Wasabi-Salat oder Mizuna-Salat" (ausgeschriebener Ergänzungsstrich): zweite Sorte in den Hinweis;
    # "Yakisoba- oder Mie-Bratnudeln" bleibt (Strich vor "oder")
    plain = re.match(r"^(.*[^\s-])\s+(oder\s+\S.*)$", name, re.IGNORECASE)
    return (plain.group(1).strip(), plain.group(2).strip()) if plain else (name, "")


def _alias_with_words_before(line: str, name: str, aliases: dict) -> tuple[tuple[str, str] | None, set[str]]:
    """Zuordnung für den Namen samt bis zu drei davorstehenden Wörtern der Zeile; gibt auch die
    verbrauchten Wörter zurück (kleingeschrieben), damit sie nicht zusätzlich im Hinweis stehen."""
    at = line.casefold().find(name.casefold())
    if at < 0 or not name:
        return None, set()
    before = line[:at].split()
    for k in range(min(3, len(before)), 0, -1):
        words = before[-k:]
        alias = aliases.get(name_key(" ".join([*words, name])))
        if alias:
            return alias, {w.casefold() for w in words}
    return None, set()


def _with_explanation(note: str, line: str, food: dict | None) -> str:
    """ "75 g Maisgrieß (Polenta)": Erklärung in Klammern, die weder im Namen noch im Hinweis
    steht, kommt in den Hinweis."""
    known = " ".join([(food or {}).get("name") or "", note]).casefold()
    for content in re.findall(r"\(([^)]*)\)", line):
        words = [w.casefold() for w in re.findall(r"[^\W\d_]{3,}", content)]
        if words and not all(w[:-2] in known for w in words):
            note = f"{note}, {content.strip()}" if note else content.strip()
    return note


UMLAUT = str.maketrans("äöüÄÖÜ", "aouAOU")


def existing_food(mealie: Mealie, name: str) -> dict | None:
    """Vorhandenes Lebensmittel zu einem Namen, notfalls über Singular oder Plural ("Bratwürste" ->
    Bratwurst, "Minigurke" -> Minigurken)."""
    # "Pinienkern" findet "Pinienkerne", "Hokkaidokürbis" "Hokkaidokürbisse", "Cranberry" "Cranberrys"
    candidates = [name, name + "e", name + "n", name + "en", name + "se", name + "s"]
    for ending in ("en", "n", "e", "s"):
        if name.endswith(ending) and len(name) - len(ending) >= 3:
            stem = name[: -len(ending)]
            candidates += [stem, stem.translate(UMLAUT)]
    for candidate in candidates:
        found = mealie.find_organizer("foods", candidate)
        if found:
            return found
    return None


# Schreibweisen derselben Einheit in Kochbüchern ("1 Pk. Gyoza-Teigblätter"); in Mealie heißt
# die Einheit je nach Bestand anders ("Pck", "Packung"). Schlüssel = Name der Einheit in Mealie.
UNIT_SPELLINGS = {
    "Packung": {"packung", "packungen", "pck", "pckg", "pk", "pkg", "päckchen"},
    "Tropfen": {"tropfen", "tröpfchen"},
}


def unit_words(unit: dict | None) -> set[str]:
    """Name, Plural, Abkürzungen und bekannte Buch-Schreibweisen einer Einheit, kleingeschrieben ohne Punkt."""
    unit = unit or {}
    words = {
        (unit.get(k) or "").casefold().rstrip(".") for k in ("name", "pluralName", "abbreviation", "pluralAbbreviation")
    }
    for group in UNIT_SPELLINGS.values():
        if words & group:
            words |= group
    return words - {""}


def _drop_unit_word(name: str, unit: dict | None) -> str:
    """ "Scheibe echter Kochschinken" mit Einheit "Scheiben" -> "echter Kochschinken"."""
    words = name.split()
    if not unit or len(words) < 2:
        return name
    spellings = unit_words(unit)
    first = words[0].casefold().rstrip(".")
    if any(u and (u == first or u.startswith(first) or first.startswith(u)) for u in spellings):
        return " ".join(words[1:])
    return name


PART_OF = re.compile(
    r"^(Saft|Abrieb|Schale)(?: und (?:Saft|Abrieb|Schale))? (?:von )?(?:einer |eines |einem |der |des )?(.+)$",
    re.IGNORECASE,
)
FRAGMENT = re.compile(r"^[a-zäöüß]{1,2} (?=[A-ZÄÖÜ])")  # "er Fetakäse" aus "eingelegter Fetakäse"
LEADING_PIECE = re.compile(r"^[a-zäöüß]{1,2} (?=\S)")  # "em schwarzem Pfeffer" aus "frisch gemahlenem …"
INFLECTED = re.compile(r"^(.{3,}?)(em|en|er|es|e)$")  # Beiwort mit Endung: "schwarz|em"
MAX_FORMS = 300


def _word_forms(word: str, last: bool) -> list[str]:
    """Mögliche Grundformen eines Worts im Namen: Beiwort in jeder Endung ("schwarzem" ->
    schwarzer/schwarzes/schwarze/…, auch klein: "Schwarzen"), Nomen ohne Dativ-n ("Kräutern")."""
    match = INFLECTED.match(word)
    if not last and word.isalpha() and match:
        stem = match[1][:1].lower() + match[1][1:]
        return list(dict.fromkeys([word] + [stem + e for e in ("er", "es", "e", "en", "")]))
    if not last and word[:1].isupper() and word.endswith("n") and not word.endswith("en") and len(word) > 4:
        return [word, word[:-1]]  # nur vorn: "Kräutern der Provence", nicht "Fenchelgrün"
    return [word]


def uninflected(name: str, mealie: Mealie, aliases: dict) -> tuple[str, tuple[str, str] | None]:
    """Gebeugte Formen auf Vorhandenes zurückführen (Buch 4: ~20 neue Lebensmittel nur durch Beugung):
    "schwarzem Pfeffer" -> schwarzer Pfeffer, "saurer Sahne" -> saure Sahne, "Kräutern der Provence"
    -> Kräuter der Provence, "edelsüßem Paprikapulver" -> Alias von "edelsüßes Paprikapulver".

    Gibt (Name, Alias) zurück; nur wenn es die Grundform als Lebensmittel oder Alias schon gibt,
    sonst unverändert."""
    if aliases.get(name_key(name)) or existing_food(mealie, name):
        return name, None
    words = LEADING_PIECE.sub("", name).split()
    options = [_word_forms(w, i == len(words) - 1) for i, w in enumerate(words)]
    for combo in itertools.islice(itertools.product(*options), MAX_FORMS):
        candidate = " ".join(combo)
        if candidate == name:
            continue
        alias = aliases.get(name_key(candidate))
        if alias:
            return candidate, alias
        found = mealie.find_organizer("foods", candidate)
        if found:
            return found["name"], None
    return name, None


def _part_of(name: str) -> tuple[str, str]:
    """ "Schale einer unbehandelten Zitrone" -> ("unbehandelten Zitrone", "Schale"); Wortrest vorn weg."""
    name = FRAGMENT.sub("", name)
    found = PART_OF.match(name)
    return (found.group(2), found.group(0)[: found.start(2)].split()[0]) if found else (name, "")


# Vom Nutzer freigegebene Einheiten, die der Import bei Bedarf anlegt (Singular -> Plural; der
# Plural kommt per name_fixes.csv dazu): "einige Halme Schnittlauch" -> Einheit Halm
NEW_UNITS = {"Halm": "Halme"}


def _unit_word_in_name(name: str, mealie: Mealie) -> tuple[str, dict | None]:
    """ "Zweige Dill" -> ("Dill", Einheit Zweig), wenn das erste Wort eine vorhandene oder
    freigegebene Einheit ist."""
    words = name.split()
    if len(words) < 2:
        return name, None
    unit = mealie.find_organizer("units", words[0])
    for singular, plural in NEW_UNITS.items():
        if not unit and words[0] in (singular, plural):
            unit = {"id": None, "name": singular}
    return (" ".join(words[1:]), unit) if unit else (name, None)


NOT_ADJECTIVES = {"eine", "einer", "einem", "einen", "eines", "der", "die", "das", "dem", "den", "des", "jede", "jeder"}


def _adjective(word: str) -> bool:
    """Bekanntes Beiwort oder gebeugtes Adjektiv ("gesalzene", "gemischtes"), kein Artikel."""
    if DESCRIPTOR.match(word):
        return True
    return (
        word.isalpha() and word.islower() and bool(re.search(r"(e|er|es|en|em)$", word)) and word not in NOT_ADJECTIVES
    )


def _lost_descriptors(line: str, food: dict | None, note: str) -> str:
    """ "100 g grober Bulgur", "40 g gesalzene Butter": Parser verschluckt das Beiwort direkt vor
    dem Lebensmittel."""
    name = ((food or {}).get("name") or "").strip()
    if not name:
        return note
    words = [w.strip(".,;:()") for w in line.split()]
    head = name.split()[0].casefold().translate(UMLAUT)
    position = next(
        (
            i
            for i, w in enumerate(words)
            if len(w) >= 3 and w.casefold().translate(UMLAUT)[: len(head) - 2] == head[:-2]
        ),
        None,
    )
    if position is None:
        return note
    lost = []
    for word in reversed(words[:position]):
        if not word.islower() or not _adjective(word):
            break
        lost.insert(0, word)
    present = [w.casefold() for w in re.findall(r"\w{4,}", note)]
    lost = [w for w in lost if not any(w.casefold().startswith(n) or n.startswith(w.casefold()) for n in present)]
    in_name = {_stem(w) for w in name.split()}  # "eingelegter Sushi-Ingwer": Beiwort steht schon im Namen
    lost = [w for w in lost if _stem(w) not in in_name]
    return merge_note(" ".join(lost), note) if lost else note


def _resolve_part(part: str, mealie: Mealie, aliases: dict) -> tuple[dict | None, str]:
    """Ein Teil einer Aufzählung -> (vorhandenes Lebensmittel oder None, Beiwörter)."""
    name, descriptors = split_descriptors(part)
    if name_key(name) in aliases:
        name, alias_note = aliases[name_key(name)]
        descriptors = merge_note(alias_note, descriptors)
    food = existing_food(mealie, name)
    words = name.split()
    if not food and len(words) > 1 and words[-1][:1].isupper() and all(w.islower() for w in words[:-1]):
        food = existing_food(mealie, words[-1])  # "getrockneter Majoran" -> Majoran + Hinweis
        descriptors = " ".join([descriptors, *words[:-1]]).strip() if food else descriptors
    return food, descriptors


def _split_list(food_name: str, mealie: Mealie, aliases: dict | None = None) -> list[tuple[dict, str]] | None:
    """ "Salz, Pfeffer" / "schwarze Sesamsaat, Salz" -> je ein Lebensmittel, sonst None.

    Jeder Teil braucht ein Nomen ("geröstete, gesalzene Erdnüsse" ist eine Zutat), und
    mindestens einer muss schon in Mealie stehen - sonst ist es eher ein zusammengesetzter Name.
    """
    parts = [p.strip() for p in re.split(r",|\bund\b|&", food_name) if p.strip()]
    if len(parts) < 2 or not all(any(w[:1].isupper() for w in p.split()) for p in parts):
        return None
    resolved = [_resolve_part(part, mealie, aliases or {}) for part in parts]
    if not any(food for food, _ in resolved):
        return None
    return [(food or {"id": None, "name": part}, d) for (food, d), part in zip(resolved, parts)]


def load_food_aliases(path: Path = FOOD_ALIASES_FILE) -> dict[str, tuple[str, str]]:
    """food_aliases.csv: Name aus dem Parser -> (vorhandenes Lebensmittel, Hinweis), z. B.
    "Gruyère-Käse" -> Gruyère, "süßer Senf" -> Senf + "süßer"."""
    with path.open(newline="", encoding="utf-8") as f:
        aliases = {name_key(row["name"]): (row["food"].strip(), row["note"].strip()) for row in csv.DictReader(f)}
    # Der Parser schreibt mal ohne Bindestrich ("Zupfsalatmischung"), mal im Plural ("Lammstielkoteletts");
    # ausdrückliche Zeilen gehen vor
    for key, value in list(aliases.items()):
        variants = [key.replace("-", ""), key + "s", key + "e", key + "n", key + "en"]
        # freigegeben im Plural ("Ingwerknollen"), in der Zeile im Singular ("20 g Ingwerknolle")
        variants += [key[: -len(e)] for e in ("en", "n", "e", "s") if key.endswith(e) and len(key) - len(e) >= 4]
        for variant in variants:
            aliases.setdefault(variant, value)
    return aliases


def load_own_foods(path: Path = APPROVED_FOODS_FILE) -> dict[str, tuple[str, str]]:
    """Behaltene Lebensmittel mit Beiwort ("dunkles Malzbier") wie eigene Lebensmittel aus
    food_aliases.csv behandeln: liefert der Parser Malzbier + "dunkles", bleibt es dunkles Malzbier."""
    with path.open(newline="", encoding="utf-8") as f:
        names = [row["name"].strip() for row in csv.DictReader(f)]
    return {name_key(n): (n, "") for n in names if " " in n and n[:1].islower()}


def _own_food(food: dict | None, note: str, line: str, aliases: dict) -> tuple[dict | None, str]:
    """ "süßer Senf" steht in food_aliases.csv als eigenes Lebensmittel (name = food): auch wenn der
    Parser Senf + Hinweis "süßer" liefert, wird es "süßer Senf" und der Hinweis verliert das Beiwort."""
    if not food:
        return food, note
    text, current = name_key(line), name_key(food["name"])
    for key, (target, _) in aliases.items():
        own = key == name_key(target)
        if own and current != key and current in key and re.search(r"(?<!\w)" + re.escape(key) + r"(?!\w)", text):
            key_stems = {_stem(w) for w in key.split()}
            rest = [w for w in re.split(r"(?<=,)\s*|\s+", note) if w and _stem(w.rstrip(",")) not in key_stems]
            return {"id": None, "name": target}, " ".join(rest).strip(" ,")
    return food, note


NUMBER = r"[\d½¼¾⅓⅔⅛.,/]+"
RANGE = re.compile(r"^\s*(?:optional:?\s*)?((?:ca\.\s*)?" + NUMBER + r"\s*[–-]\s*" + NUMBER + r")(?=\s|$)")
APPROX = re.compile(r"^\s*(?:optional:?\s*)?ca\.\s*(" + NUMBER + r")(?=\s|$)")  # einzelne Menge mit "ca."
INNER_RANGE = re.compile(r"(\d+)\s*[–-]\s*(\d+)")


def _with_range(note: str, line: str) -> str:
    """Spannen erhalten: "1–2 kleine Tomaten" / "ca. 3–4 Limetten" - Menge ist die kleinere
    Zahl, die Spanne kommt in den Hinweis. "à 80–100 g" im Hinweis kürzt der Parser auf "à 80 g"."""
    note = re.sub(r"\s*;\s*", ", ", note).strip(" ,")  # Parser trennt mal mit ";", mal mit ","
    found = RANGE.match(line)
    for inner in INNER_RANGE.finditer(line[found.end() :] if found else line):
        low, high = inner.groups()
        note = re.sub(rf"(?<![\d–-]){low}(?!\s*[–-]|\d)", f"{low}–{high}", note, count=1)
    if not found:
        about = APPROX.match(line)
        if not about:
            return note
        # "ca. 400 g Pimientos": Mealie kann nichts vor die Menge setzen, die Menge ist ohnehin ein
        # Richtwert - "ca." fällt weg (Nutzer), auch mit Zahl ("ca. 400 g"), wie es der Parser liefert
        approx = rf"ca\.(\s*{re.escape(about.group(1))}(\s*[^\s,]+)?)?"
        return re.sub(rf"(^|,\s*){approx}(?=,|$)", "", note).strip(" ,")
    span = re.sub(r"\s*[–-]\s*", "–", found.group(1))
    if span.startswith("ca."):
        note = re.sub(r"(^|,\s*)ca\.(?=,|$)", "", note).strip(" ,")  # "ca." steht jetzt bei der Spanne
    if span in note:  # Parser hat die Spanne schon im Hinweis ("25–50 ml")
        return note
    high = re.escape(span.split("–")[-1].strip())  # "bis 300 ml" sagt dasselbe wie die Spanne
    note = ", ".join(p for p in note.split(", ") if not re.fullmatch(rf"bis\s*{high}(\s*\w+\.?)?", p.strip()))
    return f"{note}, {span}" if note else span


def _unit(unit: dict | None, line: str) -> dict | None:
    """Mealie kennt nur "Stückchen" - "1 Stück Rührkuchen" bekommt die Einheit "Stück".
    Steht eine bekannte Buch-Schreibweise hinter der Menge, gilt sie: Mealies Parser liest
    "1 Pkg. Vanillezucker" als Kilogramm (Buch 4, R116)."""
    if unit and (unit.get("name") or "").casefold() == "stückchen" and re.search(r"\bStück\b", line):
        return {"id": None, "name": "Stück"}
    written = _written_unit(line)
    if written and not unit_words(unit) & UNIT_SPELLINGS[written]:
        return {"id": None, "name": written}
    return unit


def _written_unit(line: str) -> str | None:
    """Einheit aus UNIT_SPELLINGS, die im Buch direkt hinter der Menge steht ("½ Pckg. Hefe")."""
    words = line.split()
    for word, following in itertools.pairwise(words):
        if QUANTITY.match(word):
            token = following.casefold().rstrip(".")
            return next((name for name, group in UNIT_SPELLINGS.items() if token in group), None)
    return None


NOTE_PHRASE = re.compile(r"^(nach|zum|zur|für|je|à|ca\.|s\.)\s", re.IGNORECASE)


def _note_foods(note: str, mealie: Mealie, aliases: dict | None = None) -> tuple[list[tuple[dict, str]], str] | None:
    """Hinweis "Pfeffer" (zu "Salz") / "und getrockneter Majoran" -> (vorhandene Lebensmittel mit
    Beiwörtern, verbleibender Hinweis der ersten Zutat).

    Der Parser hängt eine zweite Zutat gern als Hinweis an, auch hinter einem Beiwort der ersten
    ("etwas; und Zitronenschalenabrieb": "etwas" bleibt Hinweis). Nur wenn jeder Teil ein
    vorhandenes oder freigegebenes Lebensmittel ist und keine Menge vorkommt, sonst None (der
    Hinweis bleibt dann, wie er ist).
    """
    if not note or re.search(r"\d", note) or re.search(ALTERNATIVE_WORDS, note, re.IGNORECASE):
        return None  # Menge im Hinweis oder nur eine Alternative ("oder Gemüsebrühe"): keine zweite Zutat
    found, kept = [], []
    for part in (p.strip() for p in re.split(r"[,;]|\bund\b|&", note)):
        if not part:
            continue
        if NOTE_PHRASE.match(part):
            kept.append(part)  # "nach Belieben", "zum Braten": nie ein Lebensmittel
            continue
        if not found and all(DESCRIPTOR.match(w) for w in part.split()):
            kept.append(part)  # Beiwort vor der zweiten Zutat gehört zur ersten ("etwas Zitronensaft")
            continue
        # "getrockneter Majoran" -> Majoran + Beiwort; freigegebene Zuordnungen gelten auch hier
        food, descriptors = _resolve_part(part, mealie, aliases or {})
        if not food:
            return None
        found.append((food, descriptors))
    return (found, ", ".join(kept)) if found else None


QUANTITY = re.compile(r"^[\d½¼¾⅓⅔⅛.,/–-]+$")


def _names_food(name: str, line: str) -> bool:
    """Steht der Lebensmittelname als ganzes Wort in der Zeile (Plural erlaubt)? "Spaghetti" in
    "175 g Spaghettini" nicht - dann hat der Parser unscharf mit etwas anderem verknüpft."""

    # auch ohne Bindestriche ("Wasabipaste" in "Wasabi-Paste"), Plural auch auf -er ("Soja-Eier")
    def found(name: str, line: str) -> bool:
        pattern = r"(?<!\w)" + re.escape(name.strip()) + r"(?:n|en|e|s|es|er)?(?!\w)"
        return re.search(pattern, line, re.IGNORECASE) is not None

    return found(name, line) or found(name.replace("-", ""), line.replace("-", ""))


PIECE_WEIGHT_UNITS = {"g", "kg", "ml", "l", "cl"}


def _food_text(line: str, ingredient: dict) -> str:
    """Lebensmittel aus der Zeile: ohne Menge, Einheit, Hinweis und Klammern."""
    text = re.sub(r"\([^)]*\)", " ", line)
    note = (ingredient.get("note") or "").strip()
    if note:
        text = text.replace(note, " ")
    # Teile des Hinweises einzeln: "kleine, à ca. 50 g" steht in der Zeile nicht am Stück
    for part in re.split(r"\s*[;,]\s*", re.sub(r"\([^)]*\)", " ", note)):
        if len(part.strip()) > 1:
            text = text.replace(part.strip(), " ")
    spellings = unit_words(ingredient.get("unit"))
    words = text.split()
    while words and QUANTITY.match(words[0]):
        words.pop(0)
    # "2 x 80 g Hirschfilet": Stückgewicht steht im Hinweis ("je 80 g")
    if len(words) > 2 and words[0] in ("x", "×") and QUANTITY.match(words[1]):
        del words[:2]
        if words[0].casefold().rstrip(".") in PIECE_WEIGHT_UNITS:
            words.pop(0)
    if words and words[0].casefold().rstrip(".") in spellings:
        words.pop(0)
    return " ".join(words).strip(" ,;„“\"'")


def _without_unit(note: str, unit: dict | None) -> str:
    """ "eine Handvoll" nicht im Hinweis wiederholen, wenn Handvoll schon die Einheit ist."""
    # nach einer Zahl gehört die Einheit zu einer eigenen Mengenangabe ("davon 30 g", "oder ½ Kopf")
    after_number = r"(?<![\d½¼¾⅓⅔⅛]\s)(?<![\d½¼¾⅓⅔⅛])"
    for key in ("name", "pluralName", "abbreviation"):
        word = (unit or {}).get(key) or ""
        if len(word) > 2:
            pattern = after_number + r"(?<!\w)(eine?n?\s+)?" + re.escape(word) + r"(?!\w)"
            note = re.sub(pattern, "", note, flags=re.IGNORECASE)
        elif word:  # "TL", "EL": nur als ganzes Wort in genau dieser Schreibweise ("1 Teelöffel TL Zucker")
            note = re.sub(after_number + r"(?<!\w)" + re.escape(word) + r"\.?(?!\w)", "", note)
    return re.sub(r"\s*,\s*(,\s*)+", ", ", note).strip(" ,")


def _compound_with_unit(unit: dict, line: str) -> str | None:
    """Wort der Zeile, das mit der Einheit endet ("Lorbeerblatt") oder beginnt ("Bundmöhren"),
    wenn die Einheit nicht selbst als Wort dasteht."""
    if _unit_in_line(unit, line):
        return None
    names = {(unit.get(k) or "").casefold() for k in ("name", "pluralName")} - {""}
    for word in (w.strip(".,;()") for w in line.split()):
        folded = word.casefold()
        if any(len(n) >= 3 and folded != n and (folded.endswith(n) or folded.startswith(n)) for n in names):
            return word
    return None


def _unit_in_food(unit: dict | None, food: dict | None) -> bool:
    """Endet der Lebensmittelname auf die Einheit ("Knoblauchzehe"/Zehe, "Salatblätter"/Blatt) oder
    ist er die Einheit ("Knoblauchzehe"/Knoblauchzehe - der Parser hat das Wort doppelt vergeben)?"""
    if not unit or not food:
        return False
    name = (food.get("name") or "").strip().casefold()
    words = {(unit.get(k) or "").casefold() for k in ("name", "pluralName")} - {""}
    return any(len(w) >= 3 and name.endswith(w) for w in words)


def _unit_in_line(unit: dict, line: str) -> bool:
    """Steht die Einheit als eigenes Wort in der Zeile ("2 Blätter Lollo", "Yufkateig-Platten",
    nicht "Minzeblätter")?"""
    names = {(unit.get(k) or "").casefold() for k in ("name", "pluralName", "abbreviation", "pluralAbbreviation")}
    return any(word.casefold().strip(".,;()") in names - {""} for word in re.split(r"[\s-]+", line))


def _food(ingredient: dict, line: str) -> dict | None:
    food = ingredient.get("food")
    if food and food.get("id") and not _names_food(food["name"], line):
        name = _food_text(line, ingredient)
        return {"id": None, "name": name} if name else None
    return food


# Allgemeine Abschnittstitel, die Mealies KI manchmal setzt - Mealie zeigt "Zutaten"/"Zubereitung"
# ohnehin als Überschrift. Echte Abschnitte ("Teig", "Füllung") bleiben.
GENERIC_TITLES = {"zutaten", "zubereitung", "anleitung", "zubereitungsschritte"}


def _is_generic_title(title: str | None) -> bool:
    return (title or "").strip().strip(":").casefold() in GENERIC_TITLES


def without_generic_titles(steps: list[dict]) -> list[dict] | None:
    """Schritte ohne Titel "Zubereitung"; None, wenn es nichts zu ändern gibt."""
    if not any(_is_generic_title(step.get("title")) for step in steps):
        return None
    return [{**step, "title": ""} if _is_generic_title(step.get("title")) else step for step in steps]


# Satzschrift-Ligaturen aus der Bilderkennung ("Tacoﬂaden"); NFKC ginge auch, zerlegte aber "½"
LIGATURES = str.maketrans({"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"})


PARSE_ATTEMPTS = 3


def _has_control_chars(value) -> bool:
    if isinstance(value, str):
        return any(ord(c) < 32 for c in value)
    if isinstance(value, dict):
        return any(_has_control_chars(v) for v in value.values())
    if isinstance(value, list):
        return any(_has_control_chars(v) for v in value)
    return False


def _parse(mealie: Mealie, lines: list[str]) -> list[dict]:
    """Mit Zwischenspeicher (mealie.parse_cache), sonst direkt."""
    cache = getattr(mealie, "parse_cache", None)
    return (
        cache.parse(mealie, lines, lambda missing: _parse_fresh(mealie, missing))
        if cache
        else _parse_fresh(mealie, lines)
    )


class ParseCache:
    """Antworten von Mealies Parser pro Zeile, für alle Bücher (data/parser-cache.json).

    Der Parser antwortet nicht immer gleich ("junge Bundmöhren" mal ein, mal zwei Lebensmittel).
    Mit dem Speicher bekommen Import, refresh und Probelauf für dieselbe Zeile dieselbe Antwort;
    nach einer Freigabe ändern sich nur die Zeilen, die die Freigabe betrifft. fresh=True fragt
    neu (z. B. nachdem eine Einheit angelegt wurde, die der Parser vorher nicht kannte)."""

    def __init__(self, path: Path, fresh: bool = False):
        self.path, self.fresh = path, fresh
        self.data = json.loads(path.read_text()) if path.exists() else {}
        self._asked: set[str] = set()

    def parse(self, mealie: Mealie, lines: list[str], ask) -> list[dict]:
        missing = [x for x in dict.fromkeys(lines) if x not in self.data or (self.fresh and x not in self._asked)]
        if missing:
            for line, answer in zip(missing, ask(missing)):
                self.data[line] = answer["ingredient"]
                self._asked.add(line)
            self.path.write_text(json.dumps(self.data, indent=1, ensure_ascii=False))
        return [{"input": line, "ingredient": self._current(mealie, self.data[line])} for line in lines]

    @staticmethod
    def _current(mealie: Mealie, ingredient: dict) -> dict:
        """Gespeicherte IDs können veraltet sein (Lebensmittel inzwischen entfernt oder umbenannt):
        über den Namen neu nachschlagen, sonst als neu behandeln."""
        result = copy.deepcopy(ingredient)
        for key, kind in (("food", "foods"), ("unit", "units")):
            item = result.get(key)
            if item and item.get("id"):
                found = mealie.find_organizer(kind, item.get("name") or "")
                result[key] = found or {**item, "id": None}
        return result


def _parse_fresh(mealie: Mealie, lines: list[str]) -> list[dict]:
    """Mealies Parser liefert gelegentlich kaputte Umlaute ("Gem\x0fcsebr\x0fche", "\r6l" für Öl):
    dann neu zerlegen lassen; bleibt es kaputt, abbrechen statt solche Lebensmittel anzulegen."""
    for _ in range(PARSE_ATTEMPTS):
        parsed = mealie.parse_ingredients(lines)
        if not _has_control_chars(parsed):
            return parsed
    raise RuntimeError(f"Zutaten-Parser liefert nach {PARSE_ATTEMPTS} Versuchen Steuerzeichen: {lines}")


def _without_name_words(note: str, food: dict | None) -> str:
    """ "eingelegter Sushi-Ingwer" + Hinweis "eingelegter": Teile, die nur wiederholen, was schon im
    Namen steht, fallen weg."""
    name_stems = {_stem(w) for w in ((food or {}).get("name") or "").split()}
    if not name_stems or not note:
        return note
    parts = [x for x in note.split(", ") if not all(_stem(w) in name_stems for w in x.split())]
    return ", ".join(parts)


# "Daikon- und Shiso-Kresse", "Wasabi- oder Mizuna-Salat": Ergänzungsstrich - ausgeschrieben zerlegt
# der Parser die Zeile richtig ("Wasabi-Salat oder Mizuna-Salat", die Alternative kommt in den
# Hinweis). Aufzählungen mit Komma ("Somen-, Ramen- oder Udon-Nudeln") behandelt _with_alternative.
SUSPENDED_HYPHEN = re.compile(
    r"(?<!-,\s)(?<!-,)\b([A-ZÄÖÜ][\wäöüß]*)-\s+(und|oder)\s+([A-ZÄÖÜ][\wäöüß]*)-([\wäöüß][\wäöüß-]*)"
)


def expand_suspended_hyphen(line: str) -> str:
    return SUSPENDED_HYPHEN.sub(r"\1-\4 \2 \3-\4", line)


# Mealies Parser findet in "wenige Tropfen Rapsöl (oder Olivenöl)" kein Lebensmittel (Buch 4):
# die ungefähre Menge nach hinten in die Klammer, das Lebensmittel nach vorn
VAGUE_SMALL_AMOUNT = re.compile(r"^(ein paar|wenige|einige)\s+(Tropfen|Spritzer)\s+(.+)$", re.IGNORECASE)


def for_parser(line: str) -> str:
    """Buchzeile so umstellen, wie Mealies Parser sie versteht ("1–2 Spritzern Weißweinessig" ->
    "Spritzer"; "wenige Tropfen Rapsöl (oder Olivenöl)" -> "Rapsöl (oder Olivenöl; wenige Tropfen)")."""
    line = re.sub(r"\bSpritzern\b", "Spritzer", line)
    match = VAGUE_SMALL_AMOUNT.match(line)
    if not match:
        return line
    amount, rest = f"{match[1]} {match[2]}", match[3].strip()
    inner = re.match(r"^(.*?)\s*\((.*)\)$", rest)
    return f"{inner[1]} ({inner[2]}; {amount})" if inner else f"{rest} ({amount})"


def structured_ingredients(mealie: Mealie, current: list[dict]) -> list[dict]:
    """Zerlegt die Zutaten-Textzeilen des KI-Imports in Menge, Einheit, Lebensmittel und Hinweis.

    Zwischenüberschriften (title) bleiben erhalten, die Originalzeile steht in originalText.
    """
    book = [
        (i.get("note") or i.get("display") or i.get("originalText") or "").strip().translate(LIGATURES) for i in current
    ]
    lines = [for_parser(expand_suspended_hyphen(line)) for line in book]
    result = _structured(mealie, current, lines)
    written = {line: original for line, original in zip(lines, book) if line != original}
    for row in result:  # originalText wie im Buch, auch wenn ausgeschrieben zerlegt wurde
        row["originalText"] = written.get(row.get("originalText") or "", row.get("originalText"))
    return result


def _structured(mealie: Mealie, current: list[dict], lines: list[str]) -> list[dict]:
    to_parse = [line for line in lines if line]
    parsed = iter(_parse(mealie, to_parse)) if to_parse else iter(())
    result, aliases = [], load_food_aliases()
    for key, value in load_own_foods().items():
        aliases.setdefault(key, value)
    for old, line in zip(current, lines):
        if _is_generic_title(old.get("title")):
            old = {**old, "title": None}
        if not line:
            if old.get("title"):  # reine Überschriftzeile; eine allgemeine fällt weg
                result.append(old)
            continue
        new = next(parsed)["ingredient"]
        note = _with_range(_with_alternative((new.get("note") or "").strip(), line), line)
        food, unit = _food(new, line), _unit(new.get("unit"), line)
        food, note = _own_food(food, note, line, aliases)
        alias = aliases.get(name_key((food or {}).get("name", ""))) if food and food.get("id") else None
        if alias and name_key(alias[0]) != name_key(food["name"]):  # "Chiliflocke" -> Chiliflocken
            food = existing_food(mealie, alias[0]) or {"id": None, "name": alias[0]}
            note = _with_alias_note(alias[1], note)
        extra = _note_foods(note, mealie, aliases) if food else None
        if extra:  # "Salz" + Hinweis "Pfeffer" -> zweite Zeile "Pfeffer"
            extra, note = extra
        if not food and not new.get("quantity") and note == line:  # "etwas Öl": Parser lässt alles im Hinweis
            name, note = _split_optional(line)
            food = {"id": None, "name": name}
        # auch bei einer Einheit, die es in Mealie (noch) nicht gibt ("2 Rotbarschfilets" -> "Filets")
        compound = _compound_with_unit(unit, line) if food and unit else None
        if compound:  # "1 Lorbeerblatt": Parser macht daraus Einheit "Blatt" + Lebensmittel "Lorbeer"
            food, unit = {"id": None, "name": compound}, None
        if not food and unit and (not unit.get("id") or not _unit_in_line(unit, line)):
            # "1 Lorbeerblatt", "12 kleine Minzeblätter": Parser hält das Lebensmittel für die Einheit
            name = unit["name"] if not unit.get("id") else _food_text(line, {"note": note})
            food, unit = {"id": None, "name": name}, None
        if food and food.get("id") and food["name"].startswith(("-", ":")):  # "-Tsukemono", ": Knoblauchöl"
            food = {"id": None, "name": food["name"]}  # auch wenn es den kaputten Namen schon gibt
        if food and not food.get("id"):
            whole = _drop_unit_word(food["name"], unit)
            full, alternative = _without_alternative(whole)
            if alternative:  # Bruchstücke, die schon aus der Zeile im Hinweis stehen ("oder hellbraune Miso-Paste")
                note = ", ".join(x for x in note.split(", ") if x and x.casefold() not in whole.casefold())
            if alternative.casefold() not in note.casefold():
                note = merge_note("", f"{note}, {alternative}".strip(", "))
            full, part = _part_of(full)
            if part:  # "Schale einer unbehandelten Zitrone" -> Zitrone, Hinweis "Schale"
                note = merge_note(part, note)
            name, descriptors = split_descriptors(full)
            if not unit:  # "einige Zweige Dill": Lebensmittel "Zweige Dill" ohne Einheit
                name, unit = _unit_word_in_name(name, mealie)
            note = merge_note(descriptors, note)
            alias = aliases.get(name_key(full)) or aliases.get(name_key(name))
            if not alias:  # "abgeriebene Bio-Zitronenschale": Parser hat das Beiwort schon abgetrennt
                alias, consumed = _alias_with_words_before(line, full, aliases)
                note = ", ".join(x for x in note.split(", ") if x and x.casefold() not in consumed)
            if not alias:  # "schwarzem Pfeffer", "saurer Sahne": Grundform gibt es schon
                name, alias = uninflected(name, mealie, aliases)
            if alias:  # "süßer Senf" -> Senf + Hinweis "süßer"
                name, note = alias[0], _with_alias_note(alias[1], note)
            parts = _split_list(name, mealie, aliases)
            if parts:  # "Salz, Pfeffer", "1 TL Kümmelsaat und getrockneter Majoran" -> je eine Zeile
                result += _part_rows(old, line, new, unit, parts, note, descriptors, mealie)
                _only_first_keeps_reference(result, len(parts))
                continue
            food = existing_food(mealie, name) or {"id": None, "name": name}
        note = _without_unit(note, unit)
        note = _with_explanation(_lost_descriptors(line, food, note), line, food)
        note = _without_name_words(note, food)
        if _unit_in_food(unit, food):  # "1 Zehe Knoblauchzehe", "2 Blätter Salatblätter"
            unit = None
        result.append(
            _ingredient(
                old,
                line,
                new.get("quantity") or 0,
                mealie.organizer("units", unit),
                mealie.organizer("foods", food, line),
                note,
            )
        )
        main = name_key((result[-1]["food"] or {}).get("name", ""))
        # "Pul biber (Chiliflocken)": die Erklärung ist schon im Namen, keine zweite Zutat;
        # "Maisgrieß (Polenta)": Erklärung in Klammern steht im Hinweis, keine zweite Zutat
        explained = name_key(" ".join(re.findall(r"\(([^)]*)\)", line)))
        main_words = re.findall(r"\w+", main)  # ganze Wörter: Zitrone steckt nicht in Zitronensaft
        extra = [
            (part, d)
            for part, d in extra or []
            if name_key(part["name"]) not in (main, *main_words) and name_key(part["name"]) not in explained
        ]
        if extra:  # Menge und Einheit gehören zur ersten Zutat, die Zeile steht vollständig in originalText
            result += [_ingredient(old, line, 0, None, part, descriptors) for part, descriptors in extra]
            _only_first_keeps_reference(result, len(extra) + 1)
    return result


def _part_rows(old, line, new, unit, parts, note, descriptors, mealie) -> list[dict]:
    """Zeilen für eine Aufzählung. Mit "je" bekommt jede die Menge, sonst nur die erste (die
    Originalzeile steht vollständig in originalText). Gemeinsames Beiwort ungebeugt."""
    each = re.search(r"\bje\b", line, re.IGNORECASE) is not None  # "je 2 Zweige Minze und Basilikum"
    if descriptors:  # "Minze/Basilikum – kleinblättrig"
        note = note.replace(descriptors, " ".join(_base_form(w) for w in descriptors.split()), 1)
    note = re.sub(r"(^|,\s*)je\b\s*,?\s*", r"\1", note).strip(" ,")
    quantity, part_unit = new.get("quantity") or 0, mealie.organizer("units", unit)
    rows = []
    for i, (part, part_descriptors) in enumerate(parts):
        amount = (quantity, part_unit) if each or i == 0 else (0, None)
        food = mealie.organizer("foods", part, line)
        rows.append(_ingredient(old, line, *amount, food, merge_note(part_descriptors, note)))
    return rows


def _only_first_keeps_reference(result: list[dict], rows: int) -> None:
    """Aus einer Zeile wurden mehrere: Referenz-ID und Überschrift nur an der ersten - Mealie
    verknüpft über die Referenz-ID Zutaten mit Schritten."""
    for row in result[len(result) - rows + 1 :]:
        row["referenceId"], row["title"] = None, None


def _ingredient(old: dict, line: str, quantity: float, unit: dict | None, food: dict | None, note: str) -> dict:
    return {
        "title": old.get("title"),
        "quantity": quantity,
        "unit": unit,
        "food": food,
        "note": note,
        "originalText": line,
        "referenceId": old.get("referenceId"),
    }


def _plausible_case(word: str) -> bool:
    """Abkürzung ("BLT", bis 4 Buchstaben) oder jeder Teil höchstens mit großem Anfangsbuchstaben."""
    if word.isupper() and len(word) <= 4:
        return True
    letters = ["".join(c for c in part if c.isalpha()) for part in word.split("-")]
    return all(part[1:] == part[1:].lower() for part in letters)


def _fix_title_case(mealie: Mealie, slug: str, title: str, state: dict, recipe_id: str, state_file: Path) -> str:
    """Weicht der Name nur in der Groß-/Kleinschreibung ab, gilt unsere Schreibweise: Abkürzungen
    ("Blt" statt "BLT") und Teile nach Bindestrich, „ oder ( ("Miso-ramen" statt "Miso-Ramen").

    Nicht bei Großbuchstaben mitten im Wort - das ist ein Lesefehler, die KI ist genauer
    ("Zopfbrotstulle" statt gelesenem "ZopfbrotsTULLE")."""
    wanted = normal_case(title)
    name = mealie.recipe(slug).get("name") or ""
    ours, theirs = wanted.split(), name.split()
    if name == wanted or len(ours) != len(theirs):
        return slug
    for mine, other in zip(ours, theirs):
        if mine != other and not (mine.casefold() == other.casefold() and _plausible_case(mine)):
            return slug
    new_slug = mealie.set_name(slug, wanted)
    if new_slug != slug:
        state["recipes"][recipe_id] = new_slug
        save_state(state_file, state)
    return new_slug


def fingerprint(recipe: dict) -> str:
    """Tags und Notizen eines Rezepts - nur diese Felder ändert der Import an vorhandenen Rezepten."""
    tags = sorted(t["id"] for t in recipe.get("tags") or [])
    notes = [[n.get("title"), n.get("text")] for n in recipe.get("notes") or []]
    return json.dumps({"tags": tags, "notes": notes}, ensure_ascii=False, sort_keys=True)


VOLATILE = ("dateUpdated", "updatedAt", "update_at")  # ändert Mealie bei jedem Speichern


def comparable(recipe: dict) -> dict:
    """Rezept ohne das, was Mealie bei jedem Speichern neu setzt: Änderungszeitpunkt und die
    internen IDs der Zubereitungsschritte (Text und Reihenfolge der Schritte bleiben im Vergleich).
    Display-Texte, die Mealie aus Lebensmittel-/Einheitsnamen ableitet, fallen ebenfalls weg."""
    result = {k: v for k, v in copy.deepcopy(recipe).items() if k not in VOLATILE}
    for step in result.get("recipeInstructions") or []:
        step.pop("id", None)
    # Lebensmittel/Einheit nur per ID: ihre Namen sind Stammdaten (fix-names), keine Rezeptänderung
    for ingredient in result.get("recipeIngredient") or []:
        ingredient.pop("display", None)
        for key in ("food", "unit"):
            if ingredient.get(key):
                ingredient[key] = {"id": ingredient[key].get("id")}
    return result


def baseline_file(state_file: Path) -> Path:
    return state_file.with_name("baseline.json")


def _is_empty(state: dict) -> bool:
    return not state["recipes"] and not state["merged"]


def batches(plans: list[Plan], state: dict, size: int) -> list[list[Plan]]:
    """Noch nicht importierte Rezepte in Batches zu höchstens size Rezepten."""
    done = set(state["recipes"]) | set(state["merged"])
    pending = [p for p in plans if p.recipe_id not in done]
    return [pending[i : i + size] for i in range(0, len(pending), size)]


def run(
    mealie: Mealie,
    plans: list[Plan],
    state_file: Path,
    line_fixes: dict | None = None,
    merge_existing: bool = False,
) -> list[str]:
    """Importiert, was noch fehlt; gibt die Slugs der neu angelegten Rezepte zurück. Legt immer
    die Buchfassung an (Nutzer, 02.12.2026); Dubletten findet danach duplicates.find, `dublette`
    stellt sie um. merge_existing: alte Voreinstellung - ein Rezept mit gleichem Namen nur
    ergänzen (Tags, Notizen); so entstandene Einträge in merged kann der Rollback weiter exakt
    zurücksetzen."""
    state = load_state(state_file)
    created = []
    if _is_empty(state):  # erster Import (oder alles zurückgerollt): Ausgangszustand festhalten
        baseline_file(state_file).write_text(json.dumps(mealie.inventory(), indent=1, ensure_ascii=False))
    for plan in plans:
        slug = state["recipes"].get(plan.recipe_id) or state["merged"].get(plan.recipe_id, {}).get("slug")
        if slug and mealie.exists(slug):
            continue
        ours = set(state["recipes"].values())
        existing = mealie.find_existing(normal_case(plan.title), exclude=ours) if merge_existing else None
        if existing:
            print(
                f"  {plan.recipe_id} {plan.title}: schon vorhanden als '{existing['name']}' - wird ergänzt", flush=True
            )
            # Bild, Zutaten und Text des vorhandenen Rezepts bleiben; kein "ungeprüft", der Inhalt ist nicht von uns
            tags = [t for t in plan.tags if t != UNCHECKED_TAG]
            before = mealie.recipe(existing["slug"])
            entry = {
                "slug": existing["slug"],
                "before": {"tags": before.get("tags") or [], "notes": before.get("notes") or []},
                "before_full": comparable(before),  # zum Prüfen nach dem Rollback, Feld für Feld
                "after": None,
            }
            state["merged"][plan.recipe_id] = entry  # Schnappschuss sichern, bevor etwas geändert wird
            save_state(state_file, state)
            try:
                mealie.add_tags_and_notes(existing["slug"], tags, plan.notes)
                entry["after"] = fingerprint(mealie.recipe(existing["slug"]))
            finally:
                _remember_created(mealie, state)
                save_state(state_file, state)
            continue
        print(f"  {plan.recipe_id} {plan.title} ...", flush=True)
        slug = mealie.create_from_images(plan.text_images, plan.hint)
        state["recipes"][plan.recipe_id] = slug  # sofort merken, damit ein Abbruch nichts doppelt anlegt
        save_state(state_file, state)
        try:
            slug = _fix_title_case(mealie, slug, plan.title, state, plan.recipe_id, state_file)
            fixes = (line_fixes or {}).get(plan.recipe_id)
            rows = structured_ingredients(mealie, with_line_fixes(mealie.ingredient_lines(slug), fixes))
            mealie.set_ingredients(slug, with_book_text(rows, fixes))
            steps = without_generic_titles(mealie.instructions(slug))
            if steps is not None:
                mealie.set_instructions(slug, steps)
            mealie.set_details(slug, plan.servings)  # ohne Wert bleibt, was Mealies KI gelesen hat
            if plan.description is not None:
                mealie.set_description(slug, plan.description)  # gelesener Einleitungstext statt KI-Text
            if plan.photo:
                mealie.set_image(slug, plan.photo)
            stray = [  # Mealies KI wählt auch aus vorhandenen Kapitel-/Autor-Tags ("Kapitel: 30 Minuten")
                t
                for t in mealie.tag_names(slug)
                if t.startswith((CHAPTER_PREFIX, AUTHOR_PREFIX)) and t not in plan.tags
            ]
            if stray:
                mealie.remove_tags_and_notes(slug, stray, [])
            mealie.add_tags_and_notes(slug, plan.tags, plan.notes)
        finally:
            _remember_created(mealie, state)  # auch bei Abbruch: Angelegtes bleibt rückrollbar
            save_state(state_file, state)
        created.append(slug)
    return created


BATCH_TAG = re.compile(r"^Batch \d+$")  # Teilmenge eines Importlaufs, nach der Freigabe überflüssig


def mark_checked(mealie: Mealie, state_file: Path, dry_run: bool = False) -> list[str]:
    """Buch nach der Stichprobe des Nutzers freigeben: Tag 'ungeprüft' und die Tags 'Batch N' von
    allen Rezepten nehmen (Batch auch bei ergänzten Dubletten, deren Rollback-Fingerabdruck wird
    nachgeführt), danach leere 'Batch N'-Tags löschen. Die Tags vorher in ungeprueft-backup.json
    (Slug -> Tags; ein älterer Eintrag bleibt). Danach lassen refresh, sync und rollback die
    Rezepte ohne --force in Ruhe."""
    state, log = load_state(state_file), []
    backup_file = state_file.with_name("ungeprueft-backup.json")
    backup = json.loads(backup_file.read_text()) if backup_file.exists() else {}
    entries = [(rid, slug, None) for rid, slug in state["recipes"].items()]
    entries += [(rid, m["slug"], m) for rid, m in state["merged"].items()]
    for recipe_id, slug, merged in entries:
        if not mealie.exists(slug):
            log.append(f"{recipe_id} {slug}: nicht mehr in Mealie")
            continue
        tags = mealie.recipe(slug).get("tags") or []
        names = [t["name"] for t in tags]
        drop = [n for n in names if BATCH_TAG.match(n) or (merged is None and n.casefold() == UNCHECKED_TAG.casefold())]
        if not drop:
            continue
        log.append(f"{recipe_id} {slug}: {'würde entfernt' if dry_run else 'entfernt'}: {', '.join(drop)}")
        if dry_run:
            continue
        backup.setdefault(slug, tags)
        backup_file.write_text(json.dumps(backup, indent=1, ensure_ascii=False))  # erst sichern, dann ändern
        mealie.remove_tags_and_notes(slug, drop, [])
        if merged is not None and merged.get("after"):
            merged["after"] = fingerprint(mealie.recipe(slug))  # Rollback erkennt die Ergänzung weiter als unsere
            save_state(state_file, state)
    if not dry_run:
        for tag in mealie.empty_tags():
            if BATCH_TAG.match(tag["name"]):
                mealie.delete_tag(tag["id"])
                log.append(f"Tag '{tag['name']}' gelöscht (hängt an keinem Rezept mehr)")
        log += _refresh_stale_fingerprints(mealie, state, state_file)
    return log


def _ingredient_texts(recipe: dict) -> list[str]:
    return [
        (i.get("originalText") or i.get("display") or i.get("note") or "").strip()
        for i in recipe.get("recipeIngredient") or []
    ]


def _has_values(nutrition: dict | None) -> bool:
    return any(v not in (None, "", 0) for v in (nutrition or {}).values())


def _differences(book: dict, web: dict, log: list[str]) -> None:
    """Was die Web-Fassung anders hat - geht mit ihr verloren (Inhalt), steht im Backup."""
    lost = [x for x in _ingredient_texts(web) if x not in _ingredient_texts(book)]
    log.append(f"  Zutaten nur online, entfallen ({len(lost)}): {' | '.join(lost) or '-'}")
    log.append(f"  Portionen Buch/online: {book.get('recipeServings') or '-'}/{web.get('recipeServings') or '-'}")
    if " ".join((book.get("description") or "").split()) != " ".join((web.get("description") or "").split()):
        log.append(f"  Beschreibung online, entfällt: {shorten(web.get('description') or '-')}")


def replace_web_copy(
    mealie: Mealie, state_file: Path, recipe_id: str, web_slug: str, dry_run: bool = False
) -> list[str]:
    """Dublette Buch/Webseite: die Buchfassung bleibt (geprüft, Buchportionen, Buchfoto). Sie
    bekommt von der Web-Fassung Tags, Kategorien, Quell-Link, Nährwerte (falls leer), deren eigene
    Notizen, die Bewertung/den Favoriten des Nutzers und deren Essensplan-Einträge; danach wird die
    Web-Fassung gesichert (dubletten-backup.json, Bild daneben) und gelöscht. Das Web-Bild wird
    Hauptbild (Nutzer: dasselbe Foto in besserer Qualität; das Buchfoto liegt daneben in der
    Sicherung und kommt mit sync --foto zurück). Ist die Web-Fassung schon ersetzt, wird nur das Bild
    aus der Sicherung nachgetragen. Mealies Zähler "(1)"
    im Namen der Buchfassung fällt dann weg. Nur für ein Rezept, das als eigenes Rezept importiert
    ist; ein bloß ergänztes erst mit unmerge() zurücksetzen und neu anlegen."""
    state, log = load_state(state_file), []
    slug = state["recipes"].get(recipe_id)
    if not slug or not mealie.exists(slug):
        return [f"{recipe_id}: keine Buchfassung in Mealie - nichts zu tun"]
    if state["replaced"].get(recipe_id, {}).get("slug") == web_slug:  # Buchfassung trägt evtl. schon den Slug
        return _image_from_backup(mealie, state_file, recipe_id, slug, web_slug, dry_run)
    if not mealie.exists(web_slug):
        return [f"{recipe_id}: {web_slug} gibt es nicht in Mealie"]
    if web_slug in state["recipes"].values() or web_slug == slug:
        return [f"{recipe_id}: {web_slug} ist selbst ein Buchrezept - abgebrochen"]
    book, web = mealie.recipe(slug), mealie.recipe(web_slug)
    on_book = {t["name"].casefold() for t in book.get("tags") or []}
    tags = [t for t in web.get("tags") or [] if t["name"].casefold() not in on_book]
    book_cats = {c["id"] for c in book.get("recipeCategory") or []}
    cats = [c for c in web.get("recipeCategory") or [] if c["id"] not in book_cats]
    book_notes = [(n.get("title"), n.get("text")) for n in book.get("notes") or []]
    notes = [n for n in web.get("notes") or [] if (n.get("title"), n.get("text")) not in book_notes]
    org_url = web.get("orgURL") if not book.get("orgURL") else None
    nutrition = (
        web.get("nutrition") if _has_values(web.get("nutrition")) and not _has_values(book.get("nutrition")) else None
    )
    rating = mealie.self_rating(web["id"])
    plans = mealie.mealplan_entries(web["id"])
    name = re.sub(r"\s*\(\d+\)$", "", book.get("name") or "")
    verb = "würde" if dry_run else "wird"
    log.append(f"{recipe_id} {book.get('name')}")
    log.append(f"  bleibt: Buchfassung {slug}" + (f" - Name ohne Zähler: {name}" if name != book.get("name") else ""))
    log.append(f"  {verb} gelöscht (vorher gesichert): {web.get('name')} ({web_slug})")
    log.append(f"  übernimmt Tags: {', '.join(t['name'] for t in tags) or '-'}")
    log.append(f"  übernimmt Kategorien: {', '.join(c['name'] for c in cats) or '-'}")
    log.append(f"  übernimmt Quell-Link: {org_url or '-'}")
    log.append(f"  übernimmt Nährwerte: {'ja' if nutrition else '-'}")
    log.append(
        f"  übernimmt Notizen: {'; '.join((n.get('title') or '-') + ': ' + shorten(n.get('text') or '', 60) for n in notes) or '-'}"
    )
    fav = (rating or {}).get("isFavorite")
    stars = (rating or {}).get("rating")
    log.append(f"  übernimmt deine Bewertung: {f'{stars:g} Sterne' if stars else '-'}{', Favorit' if fav else ''}")
    log.append(f"  Essensplan umhängen: {', '.join(e['date'] + ' ' + e['entryType'] for e in plans) or '-'}")
    # nur ein echtes Web-Bild: ohne Quell-Link war es ein früherer Foto-Import der Buchseite (Tandoori-Puffer)
    take_image = bool(web.get("image") and web.get("orgURL"))
    log.append(f"  übernimmt Bild: {'ja (Buchfoto wird gesichert)' if take_image else '-'}")
    _differences(book, web, log)
    if dry_run:
        return log

    backup_file = state_file.with_name("dubletten-backup.json")
    backup = json.loads(backup_file.read_text()) if backup_file.exists() else {}
    backup[web_slug] = {"recipe": web, "rating": rating, "mealplans": plans, "replaced_by": slug}
    backup_file.write_text(json.dumps(backup, indent=1, ensure_ascii=False))  # erst sichern, dann ändern
    image = mealie.image_bytes(web["id"])
    web_image = state_file.with_name(f"dubletten-backup-{web_slug}.webp")
    if image:
        web_image.write_bytes(image)
        own = mealie.image_bytes(book["id"]) if take_image else None
        if own:
            state_file.with_name(f"dubletten-backup-{slug}-buchfoto.webp").write_bytes(own)
    fields = {
        "tags": (book.get("tags") or []) + tags,
        "recipeCategory": (book.get("recipeCategory") or []) + cats,
        "notes": (book.get("notes") or []) + notes,
    }
    if org_url:
        fields["orgURL"] = org_url
    if nutrition:
        fields["nutrition"] = nutrition
    mealie.patch_recipe(slug, fields)
    if image and take_image:
        mealie.set_image(slug, web_image)
    if rating and (rating.get("rating") or rating.get("isFavorite")):
        mealie.set_self_rating(slug, rating.get("rating"), bool(rating.get("isFavorite")))
    for entry in plans:
        mealie.set_mealplan_recipe(entry, book["id"])
    mealie.delete_recipe(web_slug)
    state.setdefault("replaced", {})[recipe_id] = {"slug": web_slug, "name": web.get("name")}
    save_state(state_file, state)
    if name and name != book.get("name"):
        new_slug = mealie.set_name(slug, name)
        state["recipes"][recipe_id] = new_slug
        save_state(state_file, state)
        log.append(f"  umbenannt: {name} ({new_slug})")
    log.append(f"  erledigt (Sicherung in {backup_file.name})")
    return log


def _image_from_backup(
    mealie: Mealie, state_file: Path, recipe_id: str, slug: str, web_slug: str, dry_run: bool
) -> list[str]:
    """Web-Bild einer schon ersetzten Web-Fassung aus der Sicherung als Hauptbild nachtragen."""
    web_image = state_file.with_name(f"dubletten-backup-{web_slug}.webp")
    if not web_image.exists():
        return [f"{recipe_id}: Web-Fassung schon ersetzt, kein gesichertes Web-Bild"]
    own_file = state_file.with_name(f"dubletten-backup-{slug}-buchfoto.webp")
    if own_file.exists():
        return [f"{recipe_id}: Web-Fassung schon ersetzt, Web-Bild schon übernommen"]
    if dry_run:
        return [f"{recipe_id}: Web-Fassung schon ersetzt - Web-Bild würde Hauptbild (Buchfoto wird gesichert)"]
    own = mealie.image_bytes(mealie.recipe(slug)["id"])
    if own:
        own_file.write_bytes(own)
    mealie.set_image(slug, web_image)
    return [f"{recipe_id}: Web-Bild aus der Sicherung übernommen (Buchfoto in {own_file.name})"]


def unmerge(mealie: Mealie, state_file: Path, recipe_id: str, dry_run: bool = False) -> list[str]:
    """Beim Import nur ergänzte Dublette exakt auf den Stand vor dem Import zurücksetzen und aus
    merged nehmen - damit die Buchfassung danach als eigenes Rezept angelegt werden kann."""
    state, log = load_state(state_file), []
    merged = state["merged"].get(recipe_id)
    if not merged:
        return [f"{recipe_id}: nicht als Dublette ergänzt"]
    if _restore_merged(mealie, recipe_id, merged, force=False, dry_run=dry_run, log=log) and not dry_run:
        del state["merged"][recipe_id]
        save_state(state_file, state)
    return log


def shorten(text: str, width: int = 160) -> str:
    """Einzeilig und höchstens width Zeichen, für Protokollzeilen ("…" am Ende, wenn gekürzt)."""
    text = " ".join(text.split())
    return text if len(text) <= width else text[: width - 1] + "…"


def _refresh_stale_fingerprints(mealie: Mealie, state: dict, state_file: Path) -> list[str]:
    """Ergänzte Dublette, deren Batch-Tag schon die Freigabe eines anderen Buchs gelöscht hat:
    Fingerabdruck nachführen, wenn der einzige Unterschied Tags sind, die es nicht mehr gibt.
    Andere Abweichungen (Handänderung) bleiben sichtbar, rollback meldet sie weiter."""
    log, existing = [], None
    for recipe_id, merged in state["merged"].items():
        if not merged.get("after") or not mealie.exists(merged["slug"]):
            continue
        current = fingerprint(mealie.recipe(merged["slug"]))
        if current == merged["after"]:
            continue
        old, new = json.loads(merged["after"]), json.loads(current)
        existing = existing if existing is not None else mealie.tag_ids()
        missing = set(old["tags"]) - set(new["tags"])
        if old["notes"] == new["notes"] and set(new["tags"]) <= set(old["tags"]) and not missing & existing:
            merged["after"] = current
            save_state(state_file, state)
            log.append(f"{recipe_id} {merged['slug']}: Rollback-Fingerabdruck nachgeführt (gelöschte Tags)")
    return log


def rollback(mealie: Mealie, state_file: Path, only: set[str] | None, force: bool, dry_run: bool) -> list[str]:
    """Löscht importierte Rezepte wieder; geprüfte (ohne Tag "ungeprüft") nur mit force.

    Danach werden vom Import angelegte Tags, Lebensmittel und Einheiten entfernt, die kein
    Rezept mehr verwendet. Gibt Protokollzeilen zurück.
    """
    state = load_state(state_file)
    log = []
    for recipe_id, slug in list(state["recipes"].items()):
        if only and recipe_id not in only:
            continue
        if recipe_id in state["replaced"]:  # die Web-Fassung kommt nicht von selbst zurück
            web = state["replaced"][recipe_id]
            log.append(
                f"{recipe_id} {slug}: ACHTUNG ersetzt die gelöschte Web-Fassung '{web['name']}' ({web['slug']}) - "
                "Inhalt in dubletten-backup.json, ganz zurück nur über das Mealie-Backup"
            )
        if not mealie.exists(slug):
            log.append(f"{recipe_id} {slug}: schon gelöscht")
            if not dry_run:
                del state["recipes"][recipe_id]
            continue
        unchecked = UNCHECKED_TAG.casefold() in {t.casefold() for t in mealie.tag_names(slug)}
        if not unchecked and not force:
            log.append(f"{recipe_id} {slug}: bleibt (geprüft - Tag '{UNCHECKED_TAG}' entfernt; --force löscht)")
            continue
        log.append(f"{recipe_id} {slug}: {'würde gelöscht' if dry_run else 'gelöscht'}")
        if not dry_run:
            mealie.delete_recipe(slug)
            del state["recipes"][recipe_id]
            save_state(state_file, state)

    # umgekehrte Reihenfolge: wurde dasselbe Rezept zweimal ergänzt, gilt am Ende der erste Schnappschuss
    for recipe_id, merged in reversed(list(state["merged"].items())):
        if only and recipe_id not in only:
            continue
        restored = _restore_merged(mealie, recipe_id, merged, force, dry_run, log)
        if restored and not dry_run:
            del state["merged"][recipe_id]
            save_state(state_file, state)

    if dry_run:
        for key, label in (("created_tags", "Tags"), ("created_foods", "Lebensmittel"), ("created_units", "Einheiten")):
            names = [x if isinstance(x, str) else x["name"] for x in state[key]]
            if names:
                log.append(f"danach, falls unbenutzt: {label} aus diesem Import entfernen ({', '.join(names)})")
        return log

    ours = {name.casefold() for name in state["created_tags"]}
    for tag in mealie.empty_tags():
        if tag["name"].casefold() in ours:
            mealie.delete_tag(tag["id"])
            state["created_tags"] = [n for n in state["created_tags"] if n.casefold() != tag["name"].casefold()]
            log.append(f"Tag '{tag['name']}' entfernt (hängt an keinem Rezept mehr)")
    log += _remove_unused_organizers(mealie, state)
    save_state(state_file, state)
    if _is_empty(state):
        log += verify_baseline(mealie, state_file)
    return log


def _remove_unused_organizers(mealie: Mealie, state: dict) -> list[str]:
    """Vom Import angelegte Lebensmittel/Einheiten entfernen, die kein Rezept mehr verwendet."""
    log = []
    for kind, label in (("foods", "Lebensmittel"), ("units", "Einheit")):
        kept = []
        for item in state[f"created_{kind}"]:
            if mealie.usage(kind, item["id"]):
                kept.append(item)
            else:
                gone = "entfernt (von keinem Rezept mehr verwendet)"
                if not mealie.delete_organizer(kind, item["id"]):
                    gone = "war schon entfernt"
                log.append(f"{label} '{item['name']}' {gone}")
        state[f"created_{kind}"] = kept
    return log


LINE_FIXES_FILE = "line_fixes.csv"  # im Album-Ordner: recipe,line,replacement (z. B. Druckfehler im Buch)


def load_line_fixes(folder: Path) -> dict[str, dict[str, str]]:
    """{Rezept-ID: {Originalzeile: Ersatz}} - wird bei jedem Import und refresh angewendet."""
    path = folder / LINE_FIXES_FILE
    if not path.exists():
        return {}
    fixes: dict[str, dict[str, str]] = {}
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            fixes.setdefault(row["recipe"].strip().upper(), {})[row["line"].strip()] = row["replacement"].strip()
    return fixes


def _line_text(row: dict) -> str:
    return (row.get("note") or row.get("display") or row.get("originalText") or "").strip()


def with_line_fixes(current: list[dict], fixes: dict[str, str] | None) -> list[dict]:
    """Zeilen vor dem Zerlegen ersetzen ("150 Kohlrabi" -> "150 g Kohlrabi")."""
    if not fixes:
        return current
    return [{**row, "note": fixes.get(_line_text(row), _line_text(row))} for row in current]


def with_book_text(rows: list[dict], fixes: dict[str, str] | None) -> list[dict]:
    """Nach dem Zerlegen: originalText wieder wie im Buch, damit ein späteres refresh die
    Korrektur erneut anwendet und die Prüfung den Buchtext zeigt."""
    original = {replacement: line for line, replacement in (fixes or {}).items()}
    return [
        {**row, "originalText": original.get(row.get("originalText") or "", row.get("originalText"))} for row in rows
    ]


def source_lines(rows: list[dict]) -> list[dict]:
    """Schon zerlegte Zutaten zurück in Textzeilen (originalText), wie sie der KI-Import lieferte.
    Aus einer Zeile entstandene Teile ("Salz, Pfeffer") stehen hintereinander mit derselben
    Originalzeile und werden wieder eine Zeile."""
    result, previous = [], None
    for row in rows:
        text = (row.get("originalText") or row.get("display") or "").strip()
        if text and text == previous and not row.get("title"):
            continue
        result.append({"title": row.get("title"), "note": text, "referenceId": row.get("referenceId")})
        previous = text
    return result


class PreviewMealie:
    """Mealie nur lesend: Lebensmittel/Einheiten werden nachgeschlagen, aber nicht angelegt."""

    def __init__(self, mealie: Mealie):
        self._mealie = mealie
        self.created_foods, self.created_units, self.created_tags = [], [], []

    def __getattr__(self, name):
        return getattr(self._mealie, name)

    def organizer(self, kind: str, item: dict | None, line: str = "") -> dict | None:
        if not item or not (item.get("name") or "").strip() or item.get("id"):
            return item if item and (item.get("name") or "").strip() else None
        name = item["name"].strip()
        found = self._mealie.find_organizer(kind, name)
        if not found:
            (self.created_foods if kind == "foods" else self.created_units).append({"id": None, "name": name})
        return found or {"id": None, "name": name}


def _render(row: dict) -> str:
    quantity = f"{row['quantity']:g}" if row.get("quantity") else ""
    unit = (row.get("unit") or {}).get("name") or ""
    food = (row.get("food") or {}).get("name") or ""
    note = f"– {row['note']}" if row.get("note") else ""
    return " ".join(x for x in (quantity, unit, food, note) if x)


def _changes(before: list[dict], after: list[dict]) -> list[str]:
    def by_line(rows):
        grouped: dict[str, list[str]] = {}
        for row in rows:
            grouped.setdefault((row.get("originalText") or "").strip(), []).append(_render(row))
        return grouped

    old, new = by_line(before), by_line(after)
    return [
        f"  {line}: {' + '.join(old.get(line, [])) or '-'} -> {' + '.join(rows)}"
        for line, rows in new.items()
        if line and old.get(line) != rows
    ]


def refresh(
    mealie: Mealie,
    state_file: Path,
    only: set[str] | None,
    line_fixes: dict | None = None,
    dry_run: bool = False,
    force: bool = False,
) -> list[str]:
    """Zutaten importierter Rezepte an Ort und Stelle neu zerlegen (nach einer Freigabe), statt
    sie zurückzubauen und neu anzulegen: Rezepttext, Bild und Handkorrekturen bleiben, das Foto
    wird nicht neu gelesen. Nur Rezepte mit Tag 'ungeprüft' (force: auch geprüfte - nur mit
    only, ein ganzes geprüftes Buch neu zu zerlegen brächte auch Verschlechterungen). Die alten Zutaten werden vorher in
    refresh-backup.json gesichert; danach unbenutzte, vom Import angelegte Lebensmittel entfernen."""
    state, log = load_state(state_file), []
    target = PreviewMealie(mealie) if dry_run else mealie
    backup_file = state_file.with_name("refresh-backup.json")
    backup = json.loads(backup_file.read_text()) if backup_file.exists() else []
    for recipe_id, slug in state["recipes"].items():
        if only and recipe_id not in only:
            continue
        if not mealie.exists(slug):
            log.append(f"{recipe_id} {slug}: nicht mehr in Mealie")
            continue
        if not force and UNCHECKED_TAG.casefold() not in {t.casefold() for t in mealie.tag_names(slug)}:
            log.append(f"{recipe_id} {slug}: bleibt (geprüft - Tag '{UNCHECKED_TAG}' entfernt; --force mit --only)")
            continue
        before = mealie.ingredient_lines(slug)
        fixes = (line_fixes or {}).get(recipe_id)
        after = with_book_text(structured_ingredients(target, with_line_fixes(source_lines(before), fixes)), fixes)
        changes = _changes(before, after)
        log.append(f"{recipe_id} {slug}: {len(changes)} Zeilen {'würden ' if dry_run else ''}geändert")
        log += changes
        if dry_run or not changes:
            continue
        backup.append({"recipe": recipe_id, "slug": slug, "ingredients": before})
        backup_file.write_text(json.dumps(backup, indent=1, ensure_ascii=False))  # erst sichern, dann ändern
        try:
            mealie.set_ingredients(slug, after)
        finally:
            _remember_created(mealie, state)
            save_state(state_file, state)
    if dry_run:
        new = sorted({x["name"] for x in target.created_foods})
        if new:
            log.append(f"würde neue Lebensmittel anlegen: {', '.join(new)}")
        return log
    log += _remove_unused_organizers(mealie, state)
    save_state(state_file, state)
    return log


def _restore_merged(mealie: Mealie, recipe_id: str, merged: dict, force: bool, dry_run: bool, log: list) -> bool:
    """Setzt Tags und Notizen eines ergänzten Rezepts exakt auf den Schnappschuss zurück."""
    slug = merged["slug"]
    if not mealie.exists(slug):
        log.append(f"{recipe_id} {slug}: vorhandenes Rezept inzwischen gelöscht - nichts wiederherzustellen")
        return True
    if "before" not in merged:  # Zustand aus einer älteren Version ohne Schnappschuss
        log.append(
            f"{recipe_id} {slug}: Ergänzungen {'würden entfernt' if dry_run else 'entfernt'} (ohne Schnappschuss)"
        )
        if not dry_run:
            mealie.remove_tags_and_notes(slug, merged["tags"], merged["notes"])
        return True
    current = mealie.recipe(slug)
    if merged.get("after") and fingerprint(current) != merged["after"] and not force:
        log.append(
            f"{recipe_id} {slug}: NICHT zurückgesetzt - Tags/Notizen wurden seit dem Import geändert "
            "(--force setzt sie trotzdem auf den Stand vor dem Import)"
        )
        return False
    if dry_run:
        log.append(f"{recipe_id} {slug}: Tags/Notizen würden auf den Stand vor dem Import gesetzt (Rezept bleibt)")
        return True
    before = merged["before"]
    mealie.set_tags_and_notes(slug, before["tags"], before["notes"])
    now = comparable(mealie.recipe(slug))
    full = merged.get("before_full")
    if full is None:
        ok = fingerprint(now) == fingerprint(before)
        log.append(
            f"{recipe_id} {slug}: Tags/Notizen {'wiederhergestellt' if ok else 'WEICHEN AB'} (ohne Vollvergleich)"
        )
        return ok
    differing = sorted(k for k in full.keys() | now.keys() if full.get(k) != now.get(k))
    if differing:
        log.append(f"{recipe_id} {slug}: WEICHT AB vom Stand vor dem Import in: {', '.join(differing)}")
        return fingerprint(now) == fingerprint(before)  # Tags/Notizen zurück; der Rest ist eine fremde Änderung
    log.append(
        f"{recipe_id} {slug}: exakt wiederhergestellt (alle Felder; neu sind nur Änderungszeitpunkt "
        "und interne Schritt-IDs)"
    )
    return True


def verify_baseline(mealie: Mealie, state_file: Path) -> list[str]:
    """Vergleicht Rezepte, Tags, Lebensmittel und Einheiten mit dem Stand vor dem ersten Import."""
    path = baseline_file(state_file)
    if not path.exists():
        return ["Kein Ausgangszustand gespeichert - Vergleich nicht möglich"]
    baseline, now = json.loads(path.read_text()), mealie.inventory()
    labels = {"recipes": "Rezepte", "tags": "Tags", "foods": "Lebensmittel", "units": "Einheiten"}
    diffs = []
    for key, label in labels.items():
        missing = [baseline[key][k] for k in baseline[key].keys() - now[key].keys()]
        extra = [now[key][k] for k in now[key].keys() - baseline[key].keys()]
        if missing:
            diffs.append(f"  {label} fehlen gegenüber vorher: {', '.join(sorted(missing))}")
        if extra:
            diffs.append(f"  {label} zusätzlich gegenüber vorher: {', '.join(sorted(extra))}")
    if not diffs:
        counts = ", ".join(f"{len(now[k])} {labels[k]}" for k in labels)
        return [f"Ausgangszustand vollständig wiederhergestellt ({counts})"]
    return ["ABWEICHUNG vom Stand vor dem ersten Import (evtl. auch Änderungen anderer Nutzer):"] + diffs
