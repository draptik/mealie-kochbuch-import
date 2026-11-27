"""Zugriff auf Mealie (API v3): Rezept per KI aus Seitenfotos anlegen, Bild, Tags, Notizen."""

from pathlib import Path

import httpx

AI_TIMEOUT = 300  # der KI-Import liest mehrere Bilder, das dauert


class Mealie:
    def __init__(self, base_url: str, api_key: str):
        if not base_url or not api_key:
            raise SystemExit("MEALIE_URL und MEALIE_API_KEY fehlen (siehe .env.example)")
        self._http = httpx.Client(
            base_url=f"{base_url}/api", headers={"Authorization": f"Bearer {api_key}"}, timeout=60
        )
        self._tags: dict[str, dict] | None = None
        self.created_tags: list[str] = []  # in dieser Sitzung angelegt - nur die darf rollback löschen

    def create_from_images(self, images: list[Path], hint: str) -> str:
        """Legt das Rezept per KI aus den Textseiten an und gibt den Slug zurück."""
        files = [("images", (p.name, p.read_bytes(), "image/jpeg")) for p in images]
        response = self._http.post(
            "/recipes/create/ai",
            data={"content": hint, "createNewOrganizers": "false"},
            files=files,
            timeout=AI_TIMEOUT,
        )
        response.raise_for_status()
        return response.json()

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
            files={"image": (image.name, image.read_bytes(), "image/jpeg")},
        )
        response.raise_for_status()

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

    def add_tags_and_notes(self, slug: str, tag_names: list[str], notes: list[dict]) -> None:
        """Ergänzt Tags und Notizen; was die KI schon angelegt hat, bleibt erhalten."""
        current = self.recipe(slug)
        tags = list(current.get("tags") or [])
        known = {t["id"] for t in tags}
        for name in tag_names:
            tag = self.tag(name)
            if tag["id"] not in known:
                tags.append({k: tag[k] for k in ("id", "groupId", "name", "slug")})
                known.add(tag["id"])
        response = self._http.patch(
            f"/recipes/{slug}", json={"tags": tags, "notes": list(current.get("notes") or []) + notes}
        )
        response.raise_for_status()
