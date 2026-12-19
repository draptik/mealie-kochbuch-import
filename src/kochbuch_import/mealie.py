"""Zugriff auf Mealie (API v3): Rezept per KI aus Seitenfotos anlegen, Bild, Tags, Notizen."""

import re
from difflib import SequenceMatcher
from pathlib import Path

import httpx

from . import activity
from .naming import name_key, squeezed

AI_TIMEOUT = 300  # der KI-Import liest mehrere Bilder, das dauert
SAME_TITLE = 0.9  # ab dieser Ähnlichkeit gilt ein vorhandenes Rezept als Dublette
PARSER = "openai"  # "nlp" ist auf englische Zutaten trainiert und trennt deutsche schlecht
# Mealie meldet die Tokens seiner OpenAI-Anfragen nicht: Schätzung in USD je Aufruf
# (Erfahrung Bücher 1-3: Import ca. 1 Cent pro Rezept, davon der Großteil für die Bilder)
EST_CREATE = 0.008
EST_PARSE = 0.002


class Mealie:
    def __init__(self, base_url: str, api_key: str):
        if not base_url or not api_key:
            raise SystemExit("MEALIE_URL und MEALIE_API_KEY fehlen (siehe .env.example)")
        self._http = httpx.Client(
            base_url=f"{base_url}/api",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=60,
            event_hooks=activity.http_hooks("mealie"),
        )
        self._tags: dict[str, dict] | None = None
        self.created_tags: list[str] = []  # in dieser Sitzung angelegt - nur die darf rollback löschen
        self.created_foods: list[dict] = []  # {"id", "name"}
        self.created_units: list[dict] = []
        self._organizers: dict[str, dict[str, dict]] = {}
        self.parse_cache = None  # ingredients.ParseCache: gleiche Zeile -> gleiche Parser-Antwort
        self.noun_forms = None  # name -> (Singular, Plural) für neue Lebensmittel, siehe names.NounForms  # kind -> Name/Plural/Alias (casefold) -> Eintrag

    def create_from_images(self, images: list[Path], hint: str) -> str:
        """Legt das Rezept per KI aus den Textseiten an und gibt den Slug zurück."""
        files = [("images", (p.name, p.read_bytes(), "image/jpeg")) for p in images]
        with activity.active("mealie-openai", "Rezept aus Bildern"):
            response = self._http.post(
                "/recipes/create/ai",
                data={"content": hint, "createNewOrganizers": "false"},
                files=files,
                timeout=AI_TIMEOUT,
            )
        response.raise_for_status()
        activity.spend(EST_CREATE, "Rezept aus Bildern (Mealie)", estimated=True)
        return response.json()

    def set_name(self, slug: str, name: str) -> str:
        """Benennt ein Rezept um; Mealie kann dabei den Slug ändern - der neue wird zurückgegeben."""
        response = self._http.patch(f"/recipes/{slug}", json={"name": name})
        response.raise_for_status()
        return response.json().get("slug") or slug

    def recipe(self, slug: str) -> dict:
        response = self._http.get(f"/recipes/{slug}")
        response.raise_for_status()
        return response.json()

    def exists(self, slug: str) -> bool:
        return self._http.get(f"/recipes/{slug}").status_code == 200

    def set_image(self, slug: str, image: Path) -> None:
        response = self._http.put(
            f"/recipes/{slug}/image",
            data={"extension": image.suffix.lstrip(".") or "jpg"},
            files={
                "image": (image.name, image.read_bytes(), "image/webp" if image.suffix == ".webp" else "image/jpeg")
            },
        )
        response.raise_for_status()

    def image_bytes(self, recipe_id: str) -> bytes | None:
        """Bisheriges Bild (Original) fürs Backup; None, wenn das Rezept keins hat."""
        response = self._http.get(f"/media/recipes/{recipe_id}/images/original.webp")
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.content

    def tag_ids(self) -> set[str]:
        """IDs aller Tags, die es in Mealie gibt (frisch gelesen)."""
        response = self._http.get("/organizers/tags", params={"perPage": -1})
        response.raise_for_status()
        return {t["id"] for t in response.json()["items"]}

    def tag(self, name: str) -> dict:
        """Vorhandenen Tag holen (ohne Rücksicht auf Groß-/Kleinschreibung) oder anlegen."""
        if self._tags is None:
            response = self._http.get("/organizers/tags", params={"perPage": -1})
            response.raise_for_status()
            self._tags = {t["name"].casefold(): t for t in response.json()["items"]}
        if name.casefold() not in self._tags:
            response = self._http.post("/organizers/tags", json={"name": name})
            response.raise_for_status()
            self._tags[name.casefold()] = response.json()
            self.created_tags.append(name)
        return self._tags[name.casefold()]

    def parse_ingredients(self, lines: list[str]) -> list[dict]:
        """Mealies Zutaten-Parser: je Zeile {"input", "confidence", "ingredient"}; legt nichts an."""
        with activity.active("mealie-openai", "Zutaten zerlegen"):
            response = self._http.post(
                "/parser/ingredients", json={"parser": PARSER, "ingredients": lines}, timeout=AI_TIMEOUT
            )
        response.raise_for_status()
        activity.spend(EST_PARSE, "Zutaten zerlegen (Mealie)", estimated=True)
        return response.json()

    def _index(self, kind: str) -> dict[str, dict]:
        """Alle Lebensmittel bzw. Einheiten, einmal komplett geladen - eine Suche liefert nur die
        ersten Treffer, und "Salz" steht bei "salz" nicht unbedingt darunter (Meersalz, Salzbutter ...)."""
        if kind not in self._organizers:
            response = self._http.get(f"/{kind}", params={"perPage": -1})
            response.raise_for_status()
            index: dict[str, dict] = {}
            items = response.json()["items"]
            # Namen mit Leerzeichen am Rand (" Butter") gibt es in Mealie doppelt - der saubere gewinnt
            for item in sorted(items, key=lambda i: (i.get("name") or "") != (i.get("name") or "").strip()):
                names = [item.get("name"), item.get("pluralName")] + [a.get("name") for a in item.get("aliases") or []]
                if kind == "units":  # "EL" findet Esslöffel - sonst legte der Import "EL" wieder an
                    names += [item.get("abbreviation"), item.get("pluralAbbreviation")]
                for name in filter(None, names):
                    index.setdefault(name_key(name), item)
                    index.setdefault(squeezed(name), item)
            self._organizers[kind] = index
        return self._organizers[kind]

    def all_recipes(self) -> list[dict]:
        """Alle Rezepte (Kurzform mit slug)."""
        response = self._http.get("/recipes", params={"perPage": -1})
        response.raise_for_status()
        return response.json()["items"]

    def organizers(self, kind: str) -> list[dict]:
        """Alle Lebensmittel bzw. Einheiten (kind: foods|units), frisch geladen."""
        response = self._http.get(f"/{kind}", params={"perPage": -1})
        response.raise_for_status()
        return response.json()["items"]

    def organizer_by_id(self, kind: str, item_id: str) -> dict | None:
        response = self._http.get(f"/{kind}/{item_id}")
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    def merge_organizer(self, kind: str, from_id: str, to_id: str) -> None:
        """Mealies Zusammenführen: Rezepte von from auf to umhängen, from löschen."""
        key = {"foods": ("fromFood", "toFood"), "units": ("fromUnit", "toUnit")}[kind]
        response = self._http.put(f"/{kind}/merge", json={key[0]: from_id, key[1]: to_id})
        response.raise_for_status()
        self._organizers.pop(kind, None)

    def create_unit(self, body: dict) -> dict:
        """Einheit aus der Prüfliste anlegen (Stammdaten, gehört zu keinem Import)."""
        response = self._http.post("/units", json=body)
        response.raise_for_status()
        self._organizers.pop("units", None)
        return response.json()

    def update_organizer(self, kind: str, item_id: str, fields: dict) -> dict:
        """Einzelne Felder eines Lebensmittels/einer Einheit ändern (Mealie will den ganzen Eintrag)."""
        item = self.organizer_by_id(kind, item_id)
        response = self._http.put(f"/{kind}/{item_id}", json={**item, **fields})
        response.raise_for_status()
        self._organizers.pop(kind, None)  # Nachschlage-Index neu aufbauen
        return response.json()

    def find_organizer(self, kind: str, name: str) -> dict | None:
        """Vorhandenes Lebensmittel/vorhandene Einheit mit genau diesem Namen, Plural oder Alias."""
        index = self._index(kind)
        return index.get(name_key(name)) or index.get(squeezed(name))

    def organizer(self, kind: str, item: dict | None, line: str = "") -> dict | None:
        """Lebensmittel/Einheit aus dem Parser: vorhandenes nehmen, sonst anlegen (kind: foods|units)."""
        if not item or not (item.get("name") or "").strip():
            return None
        if item.get("id"):
            return item
        name = item["name"].strip()
        existing = self.find_organizer(kind, name)
        if existing:
            return existing
        body = {"name": name}
        if kind == "foods" and self.noun_forms:  # "Minzeblätter" -> Minzeblatt / Minzeblätter
            singular, plural = self.noun_forms(name, line)
            existing = self.find_organizer(kind, singular) or self.find_organizer(kind, plural)
            if existing:
                return existing
            name, body = singular, {"name": singular, "pluralName": plural}
        response = self._http.post(f"/{kind}", json=body)
        response.raise_for_status()
        created = response.json()
        for key in filter(None, (created.get("name"), created.get("pluralName"))):
            self._index(kind)[name_key(key)] = created
            self._index(kind)[squeezed(key)] = created  # "Zupfsalatmischung" findet "Zupfsalat-Mischung"
        (self.created_foods if kind == "foods" else self.created_units).append({"id": created["id"], "name": name})
        return created

    def ingredient_lines(self, slug: str) -> list[dict]:
        return self.recipe(slug).get("recipeIngredient") or []

    def set_ingredients(self, slug: str, ingredients: list[dict]) -> None:
        self._http.patch(f"/recipes/{slug}", json={"recipeIngredient": ingredients}).raise_for_status()

    def instructions(self, slug: str) -> list[dict]:
        return self.recipe(slug).get("recipeInstructions") or []

    def set_instructions(self, slug: str, steps: list[dict]) -> None:
        self._http.patch(f"/recipes/{slug}", json={"recipeInstructions": steps}).raise_for_status()

    def set_details(
        self, slug: str, servings: float | None, yield_quantity: float | None = None, yield_text: str | None = None
    ) -> None:
        """Portionen und Ergibt setzen; Zeitangaben bleiben leer, auch wenn die KI welche gelesen hat."""
        fields = {"totalTime": None, "prepTime": None, "performTime": None, "cookTime": None}
        if servings:
            fields["recipeServings"] = servings
        if yield_quantity is not None or yield_text:
            fields["recipeYieldQuantity"] = yield_quantity or 0
            fields["recipeYield"] = yield_text or ""
            if not servings:  # „Ergibt 15 Cookies“: keine Personenzahl, auch keine von Mealies KI
                fields["recipeServings"] = 0
        self._http.patch(f"/recipes/{slug}", json=fields).raise_for_status()

    def patch_recipe(self, slug: str, fields: dict) -> None:
        self._http.patch(f"/recipes/{slug}", json=fields).raise_for_status()

    def self_rating(self, recipe_id: str) -> dict | None:
        """Bewertung und Favorit des Nutzers mit dem API-Schlüssel (in Mealie pro Nutzer)."""
        response = self._http.get("/users/self/ratings")
        response.raise_for_status()
        return next((r for r in response.json()["ratings"] if r["recipeId"] == recipe_id), None)

    def set_self_rating(self, slug: str, rating: float | None, favorite: bool) -> None:
        me = self._http.get("/users/self")
        me.raise_for_status()
        body = {"rating": rating, "isFavorite": favorite}
        self._http.post(f"/users/{me.json()['id']}/ratings/{slug}", json=body).raise_for_status()

    def mealplan_entries(self, recipe_id: str) -> list[dict]:
        params = {"perPage": -1, "start_date": "2000-01-01", "end_date": "2100-01-01"}
        response = self._http.get("/households/mealplans", params=params)
        response.raise_for_status()
        return [e for e in response.json()["items"] if e.get("recipeId") == recipe_id]

    def set_mealplan_recipe(self, entry: dict, recipe_id: str) -> None:
        body = {k: v for k, v in entry.items() if k != "recipe"} | {"recipeId": recipe_id}
        self._http.put(f"/households/mealplans/{entry['id']}", json=body).raise_for_status()

    def set_description(self, slug: str, text: str) -> None:
        self._http.patch(f"/recipes/{slug}", json={"description": text}).raise_for_status()

    def usage(self, kind: str, item_id: str) -> int:
        """Anzahl Rezepte, die dieses Lebensmittel bzw. diese Einheit verwenden."""
        params = {"foods": item_id} if kind == "foods" else {"queryFilter": f'recipeIngredient.unit.id = "{item_id}"'}
        response = self._http.get("/recipes", params={**params, "perPage": 1})
        response.raise_for_status()
        return response.json()["total"]

    def delete_organizer(self, kind: str, item_id: str) -> bool:
        """False, wenn es den Eintrag schon nicht mehr gibt (z. B. von Hand gelöscht)."""
        response = self._http.delete(f"/{kind}/{item_id}")
        if response.status_code == 404:
            return False
        response.raise_for_status()
        return True

    def tag_names(self, slug: str) -> list[str]:
        return [t["name"] for t in self.recipe(slug).get("tags") or []]

    def delete_recipe(self, slug: str) -> None:
        self._http.delete(f"/recipes/{slug}").raise_for_status()

    def empty_tags(self) -> list[dict]:
        response = self._http.get("/organizers/tags/empty")
        response.raise_for_status()
        return response.json()

    def delete_tag(self, tag_id: str) -> None:
        self._http.delete(f"/organizers/tags/{tag_id}").raise_for_status()

    def add_tags_and_notes(self, slug: str, tag_names: list[str], notes: list[dict]) -> list[str]:
        """Ergänzt Tags und Notizen, Vorhandenes bleibt; gibt die neu ans Rezept gehängten Tags zurück."""
        current = self.recipe(slug)
        tags = list(current.get("tags") or [])
        known = {t["id"] for t in tags}
        added = []
        for name in tag_names:
            tag = self.tag(name)
            if tag["id"] not in known:
                tags.append({k: tag[k] for k in ("id", "groupId", "name", "slug")})
                known.add(tag["id"])
                added.append(name)
        response = self._http.patch(
            f"/recipes/{slug}", json={"tags": tags, "notes": list(current.get("notes") or []) + notes}
        )
        response.raise_for_status()
        return added

    def set_tags_and_notes(self, slug: str, tags: list[dict], notes: list[dict]) -> None:
        """Setzt Tags und Notizen exakt auf den übergebenen Stand (Rollback aus dem Schnappschuss)."""
        self._http.patch(f"/recipes/{slug}", json={"tags": tags, "notes": notes}).raise_for_status()

    def inventory(self) -> dict:
        """IDs aller Rezepte, Tags, Lebensmittel und Einheiten - Ausgangszustand für den Rollback."""
        result = {}
        for key, path, field in (
            ("recipes", "/recipes", "slug"),
            ("tags", "/organizers/tags", "id"),
            ("foods", "/foods", "id"),
            ("units", "/units", "id"),
        ):
            response = self._http.get(path, params={"perPage": -1})
            response.raise_for_status()
            result[key] = {item[field]: item["name"] for item in response.json()["items"]}
        return result

    def remove_tags_and_notes(self, slug: str, tag_names: list[str], notes: list[dict]) -> None:
        """Nimmt genau diese Tags und Notizen wieder vom Rezept; alles andere bleibt."""
        current = self.recipe(slug)
        names = {n.casefold() for n in tag_names}
        ours = [(n["title"], n["text"]) for n in notes]
        kept_notes = []
        for note in current.get("notes") or []:
            key = (note.get("title"), note.get("text"))
            if key in ours:
                ours.remove(key)  # nur je einmal entfernen, falls jemand dieselbe Notiz selbst hat
            else:
                kept_notes.append(note)
        response = self._http.patch(
            f"/recipes/{slug}",
            json={
                "tags": [t for t in current.get("tags") or [] if t["name"].casefold() not in names],
                "notes": kept_notes,
            },
        )
        response.raise_for_status()

    def find_existing(self, title: str, exclude: set[str]) -> dict | None:
        """Vorhandenes Rezept mit (fast) gleichem Namen, z. B. früher von der Webseite importiert."""
        wanted = _comparable(title)
        response = self._http.get("/recipes", params={"search": title, "perPage": 20})
        response.raise_for_status()
        best = None
        for recipe in response.json()["items"]:
            if recipe["slug"] in exclude:
                continue
            ratio = SequenceMatcher(None, wanted, _comparable(recipe["name"])).ratio()
            if ratio >= SAME_TITLE and (best is None or ratio > best[0]):
                best = (ratio, recipe)
        return best[1] if best else None


def _comparable(name: str) -> str:
    """Für den Namensvergleich: ohne Mealies Zähler "(1)", Groß-/Kleinschreibung und Satzzeichen."""
    name = re.sub(r"\s*\(\d+\)\s*$", "", name).casefold()
    return re.sub(r"[^\w]+", " ", name).strip()
