"""Anfragen ans Bildmodell: Seite einordnen und das Rezept zu einem Foto auswählen.

Die Prompts bleiben Englisch - das Modell folgt ihnen so am zuverlässigsten.
"""

import base64
import json
import mimetypes
from pathlib import Path

from openai import OpenAI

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
    },
}

PAGE_PROMPT = """\
This is a photo of a cookbook page. Classify it.

Only describe the main page: the one that fills most of the photo. The neighbouring page is
often partly visible at the edge (cut off, at an angle); ignore it completely - its text,
title, ingredients and page number do not belong to this page. A full-page dish photo with a
cut-off recipe page next to it is dish_photo, not recipe_with_photo.

Sticky notes and handwriting are personal notes stuck or written on the page, not printed
content: never take titles, ingredients or page numbers from them.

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
printing marks. Return an empty list if there is no real note.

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


def _image_part(path: Path, detail: str) -> dict:
    mime = mimetypes.guess_type(path.name)[0] or "image/jpeg"
    data = base64.b64encode(path.read_bytes()).decode()
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}", "detail": detail}}


NOUN_PROMPT = """These are new German food names for a recipe database, each with an ingredient
line it came from. The app shows the "singular" when the quantity is exactly 1 and the "plural"
for any other quantity - also after a unit ("1 EL ...", "400 g ...", "4 Scheiben ..."). Choose
both forms so that every such line reads naturally in German.

Three kinds of foods:
1. Large enough to be counted one by one (onions, eggs, apples, pineapple rings, leaves,
   shrimps, fresh plums, meringues):
   regular singular and plural ("1 Minzeblatt" / "12 Minzeblätter").
2. Small pieces always used as a bunch (berries, flakes, noodles, seeds, nuts, peas, crumbs),
   and countable foods that come in a spoon, jar, can, box or handful (plums from a jar, pine
   nuts, blueberries): plural for both ("1 Handvoll Beeren", "1 EL Pinienkerne",
   "1 Schälchen Blaubeeren", "½ Glas eingelegte Pflaumen"). Remember: with a quantity of 1 or
   less the app shows the singular, even after a unit.
3. Mass, liquids, or things weighed or sliced (oil, juice, sauce, jam, flour, sugar, meat, ham,
   tongue, fish by weight, cheese, bread, toast, cake, Zwieback): singular for both
   ("400 g Zunge", "4 Scheiben Sandwichtoast", "12 Mini-Zwieback").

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


class Vision:
    def __init__(self, model: str):
        self._client = OpenAI()
        self._model = model

    def _ask(self, prompt: str, image: Path | None, detail: str, schema_name: str, schema: dict) -> dict:
        content = [{"type": "text", "text": prompt}] + ([_image_part(image, detail)] if image else [])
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
        return result

    def classify_page(self, image: Path) -> dict:
        return self._ask(PAGE_PROMPT, image, "high", "cookbook_page", PAGE_SCHEMA)

    def transcribe_notes(self, image: Path, title: str, ingredients: list[str], draft: list[str]) -> dict:
        prompt = NOTES_PROMPT.format(
            title=title, ingredients=", ".join(ingredients) or "unbekannt", draft=json.dumps(draft, ensure_ascii=False)
        )
        return self._ask(prompt, image, "high", "handwritten_notes", NOTES_SCHEMA)

    def noun_forms(self, names: list[tuple[str, str]]) -> dict:
        """Singular und Plural deutscher Lebensmittelnamen, je mit Rezeptzeile (nur Text, kein Bild)."""
        prompt = NOUN_PROMPT.format(names="\n".join(f"- {n} (line: {line})" for n, line in names))
        return self._ask(prompt, None, "low", "noun_forms", NOUN_SCHEMA)

    def match_photo(self, image: Path, candidates: list[dict]) -> dict:
        lines = [
            f"{i}. {c['title']} - {', '.join(c['ingredients']) or 'no ingredients known'}"
            for i, c in enumerate(candidates)
        ]
        prompt = MATCH_PROMPT.format(candidates="\n".join(lines))
        return self._ask(prompt, image, "low", "photo_match", MATCH_SCHEMA)
