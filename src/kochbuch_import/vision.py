"""Anfragen ans Bildmodell: Seite einordnen und das Rezept zu einem Foto auswählen.

Die Prompts bleiben Englisch - das Modell folgt ihnen so am zuverlässigsten.
"""

import base64
import json
import mimetypes
from pathlib import Path

from openai import OpenAI

PAGE_TYPES = ["recipe", "recipe_with_photo", "dish_photo", "continuation", "other"]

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
    ],
    "properties": {
        "page_type": {"type": "string", "enum": PAGE_TYPES},
        "printed_page_number": {"type": ["integer", "null"]},
        "recipe_titles": {"type": "array", "items": {"type": "string"}},
        "key_ingredients": {"type": "array", "items": {"type": "string"}},
        "dish_description": {"type": ["string", "null"]},
        "continues_on_next_page": {"type": "boolean"},
        "is_double_page": {"type": "boolean"},
    },
}

PAGE_PROMPT = """\
This is a photo of a cookbook page. Classify it.

Only describe the main page: the one that fills most of the photo. The neighbouring page is
often partly visible at the edge (cut off, at an angle); ignore it completely - its text,
title, ingredients and page number do not belong to this page. A full-page dish photo with a
cut-off recipe page next to it is dish_photo, not recipe_with_photo.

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


class Vision:
    def __init__(self, model: str):
        self._client = OpenAI()
        self._model = model

    def _ask(self, prompt: str, image: Path, detail: str, schema_name: str, schema: dict) -> dict:
        response = self._client.chat.completions.create(
            model=self._model,
            messages=[
                {
                    "role": "user",
                    "content": [{"type": "text", "text": prompt}, _image_part(image, detail)],
                }
            ],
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

    def match_photo(self, image: Path, candidates: list[dict]) -> dict:
        lines = [
            f"{i}. {c['title']} - {', '.join(c['ingredients']) or 'no ingredients known'}"
            for i, c in enumerate(candidates)
        ]
        prompt = MATCH_PROMPT.format(candidates="\n".join(lines))
        return self._ask(prompt, image, "low", "photo_match", MATCH_SCHEMA)
