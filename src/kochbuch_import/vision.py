"""Anfragen ans Bildmodell: Seite einordnen und das Rezept zu einem Foto auswählen.

Die Prompts bleiben Englisch - das Modell folgt ihnen so am zuverlässigsten.
"""

import base64
import json
import mimetypes
from pathlib import Path

from openai import OpenAI

from . import activity
from .config import usd

PAGE_TYPES = ["recipe", "recipe_with_photo", "dish_photo", "continuation", "other"]

BOX = {
    "anyOf": [
        {"type": "null"},
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["x0", "y0", "x1", "y1"],
            "properties": {k: {"type": "number"} for k in ("x0", "y0", "x1", "y1")},
        },
    ]
}

PAGE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "page_type",
        "printed_page_number",
        "recipe_titles",
        "key_ingredients",
        "dish_description",
        "continues_on_next_page",
        "is_double_page",
        "handwritten_notes",
        "dish_bbox",
        "photo_bbox",
        "servings",
        "text_legible",
        "recipe_numbers",
        "has_ingredient_list",
        "side_note",
        "dishes",
        "photo_reference",
        "upside_down",
    ],
    "properties": {
        "page_type": {"type": "string", "enum": PAGE_TYPES},
        "printed_page_number": {"type": ["integer", "null"]},
        "recipe_titles": {"type": "array", "items": {"type": "string"}},
        "key_ingredients": {"type": "array", "items": {"type": "string"}},
        "dish_description": {"type": ["string", "null"]},
        "continues_on_next_page": {"type": "boolean"},
        "is_double_page": {"type": "boolean"},
        "handwritten_notes": {"type": "array", "items": {"type": "string"}},
        "dish_bbox": BOX,
        "photo_bbox": BOX,
        "servings": {"type": ["integer", "null"]},
        "text_legible": {"type": "boolean"},
        "recipe_numbers": {"type": "array", "items": {"type": ["integer", "null"]}},
        "has_ingredient_list": {"type": "boolean"},
        "side_note": {
            "anyOf": [
                {"type": "null"},
                {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["heading", "text"],
                    "properties": {"heading": {"type": "string"}, "text": {"type": "string"}},
                },
            ]
        },
        "dishes": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["number", "title", "bbox"],
                "properties": {
                    "number": {"type": ["integer", "null"]},
                    "title": {"type": ["string", "null"]},
                    "bbox": BOX,
                },
            },
        },
        "photo_reference": {"type": ["string", "null"]},
        "upside_down": {"type": "boolean"},
    },
}
# Felder, deren Fehlen eine vorhandene Analyse nicht veraltet macht (sonst würde jedes Buch neu
# analysiert); upside_down braucht man nur beim ersten Lauf eines Buchs
OPTIONAL_IN_OLD_ANALYSES = {"upside_down"}

PAGE_PROMPT = """\
This is a photo of a cookbook page. Classify it.

Only describe the main page: the one that fills most of the photo. The neighbouring page is
often partly visible at the edge (cut off, at an angle); ignore it completely - its text,
title, ingredients and page number do not belong to this page. A full-page dish photo with a
cut-off recipe page next to it is dish_photo, not recipe_with_photo.

Sticky notes and handwriting are personal notes stuck or written on the page, not printed
content: never take titles, ingredients or page numbers from them.
Printed lettering in a handwriting-style or decorative font (slogans like "Kiss the Cook",
"ALL IN", stamps, labels in the page design, a large hand-lettered word next to or above the
printed title like "Millionenglück" or "Pappardelle", writing that is part of a photo) is part of
the book, not a note. A real note is written in pen or pencil, or stuck on, and comments on the
recipe.

page_type:
- recipe: recipe text (ingredients and/or steps), no large photo of the dish
- recipe_with_photo: recipe text and a photo of the dish on the same page
- dish_photo: mainly a photo of a dish, little or no recipe text
- continuation: continues a recipe from the previous page (no new recipe title)
- other: foreword, table of contents, index, chapter title, etc.

printed_page_number: the page number printed on the page, or null if none is visible.
Never guess it from context.
recipe_titles: titles of the recipes on this page, exactly as printed (original language).
Also fill this for dish_photo pages if a title is printed there.
key_ingredients: up to 8 main ingredients of the recipe(s) on this page, in the original language.
dish_description: for pages showing a dish photo, a short description of what the photo
shows, in the language of the book (e.g. "Linsensuppe mit Petersilie in tiefem Teller");
otherwise null.
continues_on_next_page: true if the recipe text is visibly cut off and continues overleaf.
is_double_page: true only if two facing pages are both fully visible and equally prominent.
handwritten_notes: the text of every sticky note and handwritten annotation on the main page,
one entry per note, transcribed word for word in its original language. Describe drawn symbols
in square brackets in the language of the book (e.g. "[trauriger Smiley]", "[Herz]",
"[durchgestrichen]"). Ignore specks, stains, printing marks and tiny marks without readable text
or a recognisable symbol. Empty list if there are none.
dish_bbox: for pages showing a dish photo, the box around the dish itself (plate or bowl with
the food and garnish), as fractions of the image width/height (0 = left/top, 1 = right/bottom).
Leave out sticky notes, page edges, text and anything outside the page. null if there is no
dish photo.
text_legible: false if the printed text of the main page is blurred, out of focus, in shadow or
otherwise hard to read with certainty (amounts, small italic ingredient lists); true if every
word and number can be read reliably. Pages without text: true.
servings: the number of servings/persons printed for the recipe on this page (e.g. "Für 4
Personen", "4 Portionen", "Serves 6"); null if none is printed. Never guess it, and ignore yields
like "ergibt 12 Stück" or "für eine Springform".
photo_bbox: for pages showing a dish photo, the box of the printed photograph itself (its
rectangular edges on the main page), same coordinates. It must not include the page margin,
the neighbouring page, the book edge or the table. null if there is no dish photo.
recipe_numbers: same length and order as recipe_titles: the number printed in front of each
recipe title (e.g. 2 for "2. TOMATE-MOZZARELLA"), null for a title without a number.
has_ingredient_list: true if the recipes on this page have a separate printed ingredient list;
false if the ingredients are only mentioned inside the running text (short numbered recipes).
side_note: a printed side column or box with tips that applies to all recipes on the page (e.g.
"Tomaten lieben auch: Estragon, Kerbel, …"): its heading and its text word for word, without
the heading; null if there is none. Not a recipe, not an introduction to a single recipe.
dishes: for pages showing a dish photo, every separately plated dish (plate, bowl, glass) in
the photo, ordered by printed number if the dishes are numbered: number = the small number
printed next to it (null if none), title = the recipe title printed directly next to or under
this dish on the same page (null if none), bbox = box around this dish as in dish_bbox. One
entry for a photo of a single dish; empty list if there is no dish photo.
photo_reference: a printed hint where the photo of this page's recipe is, word for word (e.g.
"Abbildung siehe folgende Doppelseite (rechts)", "Abbildung Seite 87", "Foto auf der vorherigen
Seite"), usually a small line at the bottom of the page; null if there is none.
upside_down: true if the page is rotated by 180 degrees in this photo (the printed text reads
upside down); then still describe the page, with all boxes relative to the photo as shown.
"""

NOTE_KINDS = ["rating", "ingredients", "steps", "other"]

NOTES_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["notes"],
    "properties": {
        "notes": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["text", "kind", "verdict", "person"],
                "properties": {
                    "text": {"type": "string"},
                    "kind": {"type": "string", "enum": NOTE_KINDS},
                    "verdict": {"type": ["string", "null"], "enum": ["good", "bad", None]},
                    "person": {"type": ["string", "null"]},
                },
            },
        }
    },
}

NOTES_PROMPT = """\
This cookbook page has handwritten notes (sticky notes or writing on the page). Transcribe each
note word for word in its original language, one entry per note. Describe drawn symbols in
square brackets in the language of the book (e.g. "[trauriger Smiley]"). Ignore specks and
printing marks. Printed lettering in a handwriting-style or decorative font (slogans like "Kiss the
Cook", "ALL IN", stamps, labels in the page design, a large hand-lettered word next to or above the
printed title like "Millionenglück" or "Pappardelle", writing that is part of a photo) is part of
the book, not a note: leave it out. A real note is written in pen or pencil, or stuck on.
Return an empty list if there is no real note.

Give each entry a kind; split a note into several entries if it mixes kinds:
- rating: a verdict on the dish - a smiley or a grumpy face, "lecker", "nie wieder", "nicht
  unser Geschmack". Two people may rate separately (two faces, each with initials or a name):
  make one rating entry per face.
- ingredients: about ingredients - substitutions, amounts, where to buy, what to leave out
- steps: about the preparation - times, temperatures, order of steps, tools, tips
- other: anything else (dates, occasions, who liked it, page references)
verdict: only for rating - "good" (smiley, "lecker") or "bad" (grumpy face, "nicht unser
Geschmack"); null for the other kinds.
person: the initials or name written next to that note or face, exactly as written; null if none.

The notes are about this recipe, which helps to read unclear handwriting - but only use a word
from it if the handwriting really fits:
Recipe: {title}
Ingredients: {ingredients}

A first reading gave: {draft}
"""

# nur für Sammelseiten mit nummerierten Rezepten (Buch 4: "① nicht versalzen … ③ auch lecker")
NOTES_NUMBERED = """
This page holds several numbered recipes; this note reading is for recipe number {number} only.
A note marked with a number (e.g. "①", "(3)", "[eingekreiste 4]") belongs to the recipe with that
number: keep it only if it is {number}, and leave out the marker itself. Leave out notes that
clearly belong to a marked note of another number (e.g. written right after it). Keep notes
without any number that plainly refer to the whole page.
"""

MATCH_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["choice", "confidence", "reason"],
    "properties": {
        "choice": {"type": ["integer", "null"]},
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        "reason": {"type": "string"},
    },
}

MATCH_PROMPT = """\
The photo shows a dish from a cookbook. Which of these recipes does it show?
Answer with the number of the recipe in "choice", or null if none fits.

{candidates}
"""


INTRO_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["intro"],
    "properties": {"intro": {"type": ["string", "null"]}},
}

YIELD_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["quantity", "text", "persons_range"],
    "properties": {
        "quantity": {"type": ["number", "null"]},
        "text": {"type": ["string", "null"]},
        "persons_range": {"type": ["string", "null"]},
    },
}

YIELD_PROMPT = """\
These photos show the page(s) of one recipe in a cookbook: "{title}".
Find the printed yield line of this recipe, usually in bold above the preparation steps, e.g.
"Ergibt 15 Brownie-Cookies", "Ergibt 6 Fladenbrote", "Für 1 Springform (Ø 24 cm)",
"Für 8–10 Stück". Return its amount and what it yields, in the language of the book:
- quantity: the number (a range like "8–10": the first number; "1 Springform": 1). null if the
  line has no number.
- text: the rest after the number, as printed, without "Ergibt"/"Für" (e.g. "Brownie-Cookies",
  "Springform (Ø 24 cm)", "Stück").
- Both null if the recipe prints servings for persons ("Für 4 Personen", "4 Portionen") or no
  yield at all. Never guess; ignore handwriting and sticky notes.
- persons_range: if the servings line gives a range of persons ("Für 6–8 Personen als
  Vorspeise", "Für 4–6 Personen"), the range as printed, e.g. "6–8"; otherwise null.
"""

INTRO_PROMPT = """\
These photos show the page(s) of one recipe in a cookbook: "{title}".
Transcribe the printed introductory text of this recipe word for word: the short paragraph(s)
about the dish, usually right below or next to the title, before the ingredient list or steps.
- Copy it exactly as printed, in its original language: no corrections, no summary, no additions.
- Join words hyphenated at a line break ("Ge-\nmüse" -> "Gemüse"); keep hyphens that belong to
  the word ("Miso-Paste"). Separate paragraphs with one empty line, otherwise no line breaks.
- Leave out: title and subtitle, servings ("Für 2 Personen"), times, the ingredient list, the
  preparation steps, tip or info boxes ("Tipp", "Info"), photo captions, photo hints ("siehe
  S. 95", "s. a. folgende Doppelseite"), page headers (chapter
  names), page numbers, and all handwriting and sticky notes.
- If the page has several recipes with their own titles and intros, only the intro of "{title}".
- If "{title}" is one of several short variants or parts under one common page title with one
  common intro (e.g. "Dreierlei Edamame", "Vier Rezeptideen mit ..."), use that common intro:
  the text under the variant's own small sub-heading is its preparation, not an intro.
- Use only characters that are printed on the page.
- intro: null if this recipe has no printed introductory text.
"""

INGREDIENTS_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["sections"],
    "properties": {
        "sections": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["title", "lines"],
                "properties": {
                    "title": {"type": ["string", "null"]},
                    "lines": {"type": "array", "items": {"type": "string"}},
                },
            },
        }
    },
}

INGREDIENTS_PROMPT = """\
These photos show the page(s) of one recipe in a cookbook: "{title}".
Transcribe the printed ingredient list of this recipe word for word - only the list, not the
preparation steps.
- One entry per ingredient, exactly as printed, in its original language: amount, unit, name and
  the additions after it ("4 Makrelenfilets mit Haut, sorgfältig entgrätet (260 g)"). Join lines
  that wrap inside the narrow column; join words hyphenated at a line break.
- Keep the printed order. A list printed in two columns: first the whole left column, then the
  right one.
- A heading inside the list (e.g. "SALSA", "Für die Sauce") starts a new section with that title;
  the ingredients before the first heading form a section with title null.
- Leave out: the servings line ("Für 4 Personen"), the introductory text, the preparation steps,
  page headers and numbers, and all handwriting and sticky notes.
- Never add ingredients that are only mentioned in the steps.
- Use only characters that are printed on the page.
"""

ACTIVITY = {  # Anzeige in der Statuszeile
    "recipe_ingredients": "Zutatenliste lesen",
    "cookbook_page": "Seite einordnen",
    "handwritten_notes": "Notizen lesen",
    "photo_match": "Foto zuordnen",
    "recipe_intro": "Einleitung lesen",
    "recipe_yield": "Ergibt lesen",
    "noun_forms": "Singular/Plural",
    "new_foods": "Vorschlag neue Lebensmittel",
    "review": "Stammdaten-Vorschlag",
}


def _image_part(path: Path, detail: str) -> dict:
    mime = mimetypes.guess_type(path.name)[0] or "image/jpeg"
    data = base64.b64encode(path.read_bytes()).decode()
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}", "detail": detail}}


NOUN_PROMPT = """These are new German food names for a recipe database, each with the ingredient
line it came from. The app shows the "singular" when the quantity is 1 or less and the "plural"
for any larger quantity - also after a unit ("1 EL ...", "250 g ...", "4 Scheiben ..."). Choose
both forms so that such lines read naturally in German. Decide by the kind of food and the line:

A. Counted without a unit in the line, or with "Stück" ("2 Zwiebeln", "1 Lachsfiletschnitte",
   "3 Ananasringe", "12 Minzeblätter", "1 Stück Wirsingkopf"): regular singular and plural.
B. Countable things given with a unit or weight ("250 g Zwetschgen", "1 EL Pinienkerne",
   "1 Schälchen Blaubeeren", "½ Glas eingelegte Pflaumen"), and small pieces always used as a
   bunch (berries, flakes, noodles, seeds, nuts): plural for both.
C. Not countable: mass, liquids, and food that is weighed or sliced from one piece (oil, juice,
   sauce, jam, flour, sugar, meat, ham, tongue, cheese, bread, toast, cake, Zwieback): singular
   for both ("400 g Zunge", "4 Scheiben Sandwichtoast", "12 Mini-Zwieback").

Keep the name otherwise unchanged: same adjectives (inflect them to match), spelling,
hyphenation, capitalization. Proper names and brand names stay unchanged.

Names with their ingredient line:
{names}
"""

NOUN_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["items"],
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["input", "singular", "plural"],
                "properties": {
                    "input": {"type": "string"},
                    "singular": {"type": "string"},
                    "plural": {"type": "string"},
                },
            },
        }
    },
}


REVIEW_PROMPT = {
    "foods": """You review the food list of a German recipe database (Mealie). Each entry has an
id, the name, the plural name and up to two example ingredient lines from recipes using it.

The app shows "name" when the quantity is 1 or less and "plural" for any larger quantity - also
after a unit ("1 EL ...", "250 g ...", "4 Scheiben ..."). Both must read naturally in German:
A. Counted without a unit ("2 Zwiebeln", "1 Lachsfiletschnitte"): regular singular and plural.
B. Countable things given with a unit or weight ("250 g Zwetschgen", "1 EL Pinienkerne",
   "1 Schälchen Blaubeeren"), and small pieces used as a bunch (berries, flakes, noodles, seeds,
   nuts): plural form for both.
C. Mass, liquids, and food weighed or sliced from one piece (oil, juice, sauce, jam, flour,
   sugar, yogurt, meat, ham, cheese, bread, cake): singular form for both.
Use the example lines when there are any; otherwise decide by how the food is typically used.

Also:
- Translate generic English names into German ("balsamic glaze" -> "Balsamico-Creme"). Keep
  proper names, brand names, protected designations and foreign terms common in German cooking
  unchanged (Worcestershire-Sauce, Aceto Balsamico di Modena, Sambal Oelek, Sriracha, Pul biber,
  Miso, Tahini, Gin, Popcorn, Tofu, Wasabi ...).
- Do not change anything else: no spelling corrections, no capitalization changes, no shorter or
  more general names.
- If an entry is not a single food (contains a unit or quantity like "EL", "TL", "Msp.", several
  foods, or a preparation note), do not fix it; set "problem" to a short German reason.

Return ONLY entries that need a change or have a problem. For each: id, name (new or unchanged),
plural_name, translated (true if translated), problem (null if none), reason (short, German).

Entries:
{entries}
""",
    "units": """You review the unit list of a German recipe database (Mealie). Each entry has an
id, the name, the plural name and up to two example ingredient lines.

The app shows "name" when the quantity is 1 or less and "plural" for any larger quantity
("1 Zweig" / "2 Zweige", "1 Scheibe" / "3 Scheiben", "1 Glas" / "2 Gläser", "1 Prise" /
"2 Prisen"). Units with the same form in both ("Stück", "Bund", "Gramm", "Esslöffel") keep it.
Abbreviations ("EL", "TL", "g", "ml", "Msp") stay as they are.
- Translate generic English unit names into German ("tablespoon" -> "Esslöffel").
- If an entry is not a unit (an adjective like "kleine", a food, a mixture like "g slices"),
  set "problem" to a short German reason and do not fix it.

Return ONLY entries that need a change or have a problem. For each: id, name (new or unchanged),
plural_name, translated (true if translated), problem (null if none), reason (short, German).

Entries:
{entries}
""",
}

REVIEW_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["items"],
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "name", "plural_name", "translated", "problem", "reason"],
                "properties": {
                    "id": {"type": "string"},
                    "name": {"type": "string"},
                    "plural_name": {"type": "string"},
                    "translated": {"type": "boolean"},
                    "problem": {"type": ["string", "null"]},
                    "reason": {"type": "string"},
                },
            },
        }
    },
}


NEW_FOODS_PROMPT = """You help curate the food list of a German recipe database (Mealie). A cookbook import
created new food entries. For each one you get the ingredient lines that use it and existing
foods with similar names ("candidates"). Decide per entry:

- "keep": a real, distinct food that is missing so far. Product varieties that are a different
  product stay their own food ("getrocknete Tomaten", "süßer Senf", "Sahnequark", "Saftorange",
  "Kasseler Nacken"), also regional or proper names.
- "map": the entry means an existing food. Then "target" is the exact name of one candidate and
  "note" keeps what the name adds, as a short German hint in base form (no inflection):
  * plain synonyms or spelling variants -> the existing food, note "" ("Tahin" -> "Tahini",
    "Asia-Fischsauce" -> "Fischsauce", "Mizuna-Salat" -> "Mizuna")
  * colour, mildness, saltiness, fat streaks and similar descriptions of the same product ->
    base food + note ("gelbes Currypulver" -> "Currypulver", note "gelb"; "gesalzene
    Rauchmandeln" -> "Rauchmandeln", note "gesalzen"; "durchwachsener Speck" -> "Speck", note
    "durchwachsen")
  * a unit or count word inside the name -> the food ("Blättchen Minze" -> "Minze", note
    "Blättchen")
  * two alternatives in one name ("Lamm- oder Rinderhack") -> the first alternative if it exists,
    note "oder ..." with the second
- Only map to a name from the candidate list. If no candidate fits, choose "keep".
- When in doubt between "keep" and "map", choose "keep" and say why in "reason".
"reason": one short German sentence.

Entries:
{entries}"""

NEW_FOODS_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["items"],
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["name", "action", "target", "note", "reason"],
                "properties": {
                    "name": {"type": "string"},
                    "action": {"type": "string", "enum": ["keep", "map"]},
                    "target": {"type": ["string", "null"]},
                    "note": {"type": "string"},
                    "reason": {"type": "string"},
                },
            },
        }
    },
}


class Vision:
    def __init__(self, model: str):
        self._client = OpenAI()
        self._model = model

    def _ask(self, prompt: str, image: Path | list[Path] | None, detail: str, schema_name: str, schema: dict) -> dict:
        images = image if isinstance(image, list) else [image] if image else []
        content = [{"type": "text", "text": prompt}] + [_image_part(i, detail) for i in images]
        what = ACTIVITY.get("review" if schema_name.startswith("review_") else schema_name, schema_name)
        with activity.active("openai", f"{what} ({'Bild' if image else 'Text'})"):
            response = self._client.chat.completions.create(
                model=self._model,
                messages=[{"role": "user", "content": content}],
                response_format={
                    "type": "json_schema",
                    "json_schema": {"name": schema_name, "strict": True, "schema": schema},
                },
            )
        result = json.loads(response.choices[0].message.content)
        result["_usage"] = {
            "input_tokens": response.usage.prompt_tokens,
            "output_tokens": response.usage.completion_tokens,
        }
        activity.spend(usd(result["_usage"]), what)
        return result

    def classify_page(self, image: Path) -> dict:
        return self._ask(PAGE_PROMPT, image, "high", "cookbook_page", PAGE_SCHEMA)

    def transcribe_notes(
        self, image: Path, title: str, ingredients: list[str], draft: list[str], number: int | None = None
    ) -> dict:
        prompt = NOTES_PROMPT.format(
            title=title, ingredients=", ".join(ingredients) or "unbekannt", draft=json.dumps(draft, ensure_ascii=False)
        )
        if number is not None:
            prompt += NOTES_NUMBERED.format(number=number)
        return self._ask(prompt, image, "high", "handwritten_notes", NOTES_SCHEMA)

    def noun_forms(self, names: list[tuple[str, str]]) -> dict:
        """Singular und Plural deutscher Lebensmittelnamen, je mit Rezeptzeile (nur Text, kein Bild)."""
        prompt = NOUN_PROMPT.format(names="\n".join(f"- {n} (line: {line})" for n, line in names))
        return self._ask(prompt, None, "low", "noun_forms", NOUN_SCHEMA)

    def review_names(self, kind: str, entries: list[dict]) -> dict:
        """Korrekturvorschläge für Lebensmittel bzw. Einheiten (nur Text)."""
        prompt = REVIEW_PROMPT[kind].format(entries=json.dumps(entries, ensure_ascii=False, indent=0))
        return self._ask(prompt, None, "low", f"review_{kind}", REVIEW_SCHEMA)

    def review_new_foods(self, entries: list[dict]) -> dict:
        """Vorschläge für neu angelegte Lebensmittel: behalten oder auf ein vorhandenes abbilden."""
        prompt = NEW_FOODS_PROMPT.format(entries=json.dumps(entries, ensure_ascii=False, indent=0))
        return self._ask(prompt, None, "low", "new_foods", NEW_FOODS_SCHEMA)

    def read_intro(self, images: list[Path], title: str) -> dict:
        """Gedruckter Einleitungstext eines Rezepts von seinen Textseiten, wörtlich; intro None, wenn keiner."""
        return self._ask(INTRO_PROMPT.format(title=title), images, "high", "recipe_intro", INTRO_SCHEMA)

    def read_yield(self, images: list[Path], title: str) -> dict:
        """Gedruckte Ergibt-Angabe („Ergibt 15 Brownie-Cookies“): quantity und text, beide None ohne."""
        return self._ask(YIELD_PROMPT.format(title=title), images, "high", "recipe_yield", YIELD_SCHEMA)

    def read_ingredients(self, images: list[Path], title: str) -> dict:
        """Gedruckte Zutatenliste eines Rezepts, wörtlich, in Abschnitten (Zwischenüberschriften)."""
        return self._ask(
            INGREDIENTS_PROMPT.format(title=title), images, "high", "recipe_ingredients", INGREDIENTS_SCHEMA
        )

    def match_photo(self, image: Path, candidates: list[dict]) -> dict:
        lines = [
            f"{i}. {c['title']} - {', '.join(c['ingredients']) or 'no ingredients known'}"
            for i, c in enumerate(candidates)
        ]
        prompt = MATCH_PROMPT.format(candidates="\n".join(lines))
        return self._ask(prompt, image, "low", "photo_match", MATCH_SCHEMA)
