"""Zutatenzeilen zerlegen: Mealies Parser plus eigene Regeln (Beiwörter, Alternativen, Einheiten im
Namen, gebeugte Formen, Aufzählungen) und die freigegebenen Zuordnungen aus food_aliases.csv."""

import copy
import csv
import itertools
import re
from pathlib import Path

from .jsonfile import read_json, write_json
from .mealie import Mealie
from .naming import name_key

FOOD_ALIASES_FILE = Path(__file__).with_name("food_aliases.csv")  # vom Nutzer freigegebene Zuordnungen
APPROVED_FOODS_FILE = Path(__file__).with_name("approved_foods.csv")  # vom Nutzer behaltene neue Lebensmittel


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
    # Dezimalkomma („1,5 cm“) trennt nicht
    parts = re.split(r"\s*;\s*|\s*(?<!\d),\s*|\s*,(?!\d)\s*", note)
    kept = [p for p in parts if p and p.casefold() not in alternative.casefold()]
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
    # auch Einzahl im Lebensmittel, Mehrzahl als Einheit ("Knoblauchzehe"/Knoblauchzehen, Buch 5)
    return any(len(w) >= 3 and (name.endswith(w) or (len(name) >= 3 and w.startswith(name))) for w in words)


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
        self.data = read_json(path, {})
        self._asked: set[str] = set()

    def parse(self, mealie: Mealie, lines: list[str], ask) -> list[dict]:
        missing = [x for x in dict.fromkeys(lines) if x not in self.data or (self.fresh and x not in self._asked)]
        if missing:
            for line, answer in zip(missing, ask(missing)):
                self.data[line] = answer["ingredient"]
                self._asked.add(line)
            write_json(self.path, self.data)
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


# "10g Basilikumblätter": ohne Leerzeichen liest Mealies Parser "10g" als Teil des Lebensmittels (Buch 5)
GLUED_UNIT = re.compile(r"^(\d+(?:[.,]\d+)?|\d*[½¼¾⅓⅔])(g|kg|ml|l)(?=\s)")


def for_parser(line: str) -> str:
    """Buchzeile so umstellen, wie Mealies Parser sie versteht ("1–2 Spritzern Weißweinessig" ->
    "Spritzer"; "wenige Tropfen Rapsöl (oder Olivenöl)" -> "Rapsöl (oder Olivenöl; wenige Tropfen)";
    "10g Basilikumblätter" -> "10 g Basilikumblätter")."""
    line = GLUED_UNIT.sub(r"\1 \2", line)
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
        elif not food and unit and existing_food(mealie, unit["name"]):
            # "3 große Knoblauchzehen": Mealie legte "Knoblauchzehen" als Einheit an (Buch 5)
            food, unit = {"id": None, "name": unit["name"]}, None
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
