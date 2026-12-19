"""Gemeinsame Bausteine für Fake-Mealies in den Tests (ohne Netz)."""

import copy


class FakeOrganizers:
    """Lebensmittel und Einheiten wie in Mealie: Rückgaben sind Kopien, damit ein Test nur über die
    Methoden des Fakes etwas ändern kann - wie bei der echten API."""

    def __init__(self, foods=(), units=()):
        self.items = {"foods": list(foods), "units": list(units)}

    def organizers(self, kind):
        return copy.deepcopy(self.items[kind])

    def organizer_by_id(self, kind, item_id):
        return copy.deepcopy(next((i for i in self.items[kind] if i["id"] == item_id), None))


class FakeMealie:
    """Hält Rezepte und Tags wie Mealie; Tags gibt es global, Rezepte verweisen per Name."""

    def __init__(self, existing_tags=(), existing_foods=("Salz",)):
        self.recipes = {}
        self.tags = {name: f"id-{name}" for name in existing_tags}
        self.created_tags = []
        self.created = 0
        self.foods = {name: f"food-{name}" for name in existing_foods}
        self.created_foods, self.created_units = [], []
        self.ai_tags = []
        self.ratings, self.mealplans = {}, []

    def exists(self, slug):
        return slug in self.recipes

    def create_from_images(self, images, hint):
        self.created += 1
        slug = f"rezept-{self.created}"
        lines = [{"title": "Teig", "note": "300 g Mehl"}, {"title": None, "note": "Salz"}]
        steps = [{"title": "Zubereitung", "text": "Kneten"}, {"title": "", "text": "Backen"}]
        self.recipes[slug] = {
            "images": images,
            "photo": None,
            "tags": list(self.ai_tags),  # Mealies KI wählt aus vorhandenen Tags
            "notes": [],
            "ingredients": lines,
            "steps": steps,
        }
        return slug

    def ingredient_lines(self, slug):
        return self.recipes[slug]["ingredients"]

    def instructions(self, slug):
        return self.recipes[slug]["steps"]

    def set_instructions(self, slug, steps):
        self.recipes[slug]["steps"] = steps

    def parse_ingredients(self, lines):
        def parse(line):
            *amount, food = line.split()
            known = self.foods.get(food)
            unit = {"id": "unit-g", "name": "Gramm"} if amount else None
            return {"quantity": float(amount[0]) if amount else 0, "unit": unit, "food": {"id": known, "name": food}}

        return [{"input": line, "ingredient": parse(line)} for line in lines]

    def organizer(self, kind, item, line=""):
        if not item or item.get("id"):
            return item
        if kind == "units":
            self.created_units.append({"id": f"unit-{item['name']}", "name": item["name"]})
            return {"id": f"unit-{item['name']}", "name": item["name"]}
        self.foods[item["name"]] = f"food-{item['name']}"
        self.created_foods.append({"id": self.foods[item["name"]], "name": item["name"]})
        return {"id": self.foods[item["name"]], "name": item["name"]}

    def set_details(self, slug, servings, yield_quantity=None, yield_text=None):
        if servings:
            self.recipes[slug]["servings"] = servings
        if yield_quantity is not None or yield_text:
            self.recipes[slug]["yield"] = (yield_quantity or 0, yield_text or "")
            if not servings:
                self.recipes[slug]["servings"] = None

    def set_ingredients(self, slug, ingredients):
        self.recipes[slug]["ingredients"] = ingredients

    def usage(self, kind, item_id):
        return sum(
            1
            for r in self.recipes.values()
            for i in r["ingredients"]
            if isinstance(i.get("food"), dict) and i["food"]["id"] == item_id
        )

    def delete_organizer(self, kind, item_id):
        existed = item_id in self.foods.values()
        self.foods = {n: i for n, i in self.foods.items() if i != item_id}
        return existed

    def set_image(self, slug, image):
        self.recipes[slug]["photo"] = image

    def add_tags_and_notes(self, slug, tags, notes):
        added = []
        for name in tags:
            if name not in self.tags:
                self.tags[name] = f"id-{name}"
                self.created_tags.append(name)
            if name not in self.recipes[slug]["tags"]:
                self.recipes[slug]["tags"].append(name)
                added.append(name)
        self.recipes[slug]["notes"] += notes
        return added

    def remove_tags_and_notes(self, slug, tags, notes):
        recipe = self.recipes[slug]
        recipe["tags"] = [t for t in recipe["tags"] if t not in tags]
        recipe["notes"] = [n for n in recipe["notes"] if n not in notes]

    def recipe(self, slug):
        r = self.recipes[slug]
        return copy.deepcopy(
            {
                "id": f"id-{slug}",
                "image": "img" if r["photo"] else None,
                "recipeServings": r.get("servings"),
                "recipeYieldQuantity": r.get("yield", (0, ""))[0],
                "recipeYield": r.get("yield", (0, ""))[1],
                "tags": [{"id": self.tags[n], "name": n} for n in r["tags"]],
                "notes": r["notes"],
                "description": r.get("description", ""),
                "name": r.get("name", slug),
                "orgURL": r.get("orgURL"),
                "recipeCategory": r.get("categories", []),
                "nutrition": r.get("nutrition", {}),
            }
        )

    def patch_recipe(self, slug, fields):
        r = self.recipes[slug]
        if "tags" in fields:
            for tag in fields["tags"]:
                self.tags.setdefault(tag["name"], tag["id"])
            r["tags"] = [tag["name"] for tag in fields["tags"]]
        if "notes" in fields:
            r["notes"] = fields["notes"]
        if "recipeCategory" in fields:
            r["categories"] = fields["recipeCategory"]
        for key, field in (("orgURL", "orgURL"), ("nutrition", "nutrition")):
            if key in fields:
                r[field] = fields[key]

    def self_rating(self, recipe_id):
        return self.ratings.get(recipe_id)

    def set_self_rating(self, slug, rating, favorite):
        self.ratings[f"id-{slug}"] = {"recipeId": f"id-{slug}", "rating": rating, "isFavorite": favorite}

    def mealplan_entries(self, recipe_id):
        return [e for e in self.mealplans if e["recipeId"] == recipe_id]

    def set_mealplan_recipe(self, entry, recipe_id):
        entry["recipeId"] = recipe_id

    def set_description(self, slug, text):
        self.recipes[slug]["description"] = text

    def image_bytes(self, recipe_id):
        return b"altes-bild"

    def set_tags_and_notes(self, slug, tags, notes):
        self.recipes[slug]["tags"] = [t["name"] for t in tags]
        self.recipes[slug]["notes"] = copy.deepcopy(notes)

    def inventory(self):
        return copy.deepcopy(
            {
                "recipes": {slug: r.get("name", slug) for slug, r in self.recipes.items()},
                "tags": {i: n for n, i in self.tags.items()},
                "foods": {i: n for n, i in self.foods.items()},
                "units": {},
            }
        )

    def find_organizer(self, kind, name):
        food_id = self.foods.get(name) if kind == "foods" else None
        return {"id": food_id, "name": name} if food_id else None

    def set_name(self, slug, name):
        self.recipes[slug]["name"] = name
        return slug

    def find_existing(self, title, exclude):
        for slug, recipe in self.recipes.items():
            if slug not in exclude and recipe.get("name", "").casefold() == title.casefold():
                return {"slug": slug, "name": recipe["name"]}
        return None

    def tag_names(self, slug):
        return self.recipes[slug]["tags"]

    def delete_recipe(self, slug):
        del self.recipes[slug]

    def empty_tags(self):
        used = {name for r in self.recipes.values() for name in r["tags"]}
        return [{"id": tag_id, "name": name} for name, tag_id in self.tags.items() if name not in used]

    def delete_tag(self, tag_id):
        self.tags = {n: i for n, i in self.tags.items() if i != tag_id}

    def tag_ids(self):
        return set(self.tags.values())
