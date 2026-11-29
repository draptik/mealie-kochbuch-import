"""Lesezugriff auf Immich (API v3): Alben, ihre Assets und Vorschaubilder."""

from pathlib import Path

import httpx

from . import activity

PAGE_SIZE = 500
PREVIEW_EXTENSIONS = {"image/jpeg": ".jpg", "image/webp": ".webp", "image/png": ".png"}


class Immich:
    def __init__(self, base_url: str, api_key: str):
        self._http = httpx.Client(
            base_url=f"{base_url}/api",
            headers={"x-api-key": api_key, "Accept": "application/json"},
            timeout=60,
            event_hooks=activity.http_hooks("immich"),
        )

    def albums(self) -> list[dict]:
        response = self._http.get("/albums")
        response.raise_for_status()
        return response.json()

    def find_album(self, name: str) -> dict:
        matches = [a for a in self.albums() if a["albumName"] == name]
        if len(matches) != 1:
            raise SystemExit(f"Genau ein Album {name!r} erwartet, gefunden: {len(matches)}")
        return matches[0]

    def album_assets(self, album_id: str) -> list[dict]:
        """Alle Bilder des Albums, älteste zuerst."""
        assets: list[dict] = []
        body: dict = {
            # v3: der Typ gehört in filter; das alte Feld "type" auf oberster Ebene ist mit
            # filter/orderBy nicht kombinierbar (400 "Deprecated field type ...").
            "filter": {"albumIds": {"any": [album_id]}, "type": {"eq": "IMAGE"}},
            "orderBy": {"field": "localDateTime", "direction": "asc"},
            "size": PAGE_SIZE,
        }
        while True:
            response = self._http.post("/search/metadata", json=body)
            response.raise_for_status()
            page = response.json()["assets"]
            assets.extend(page["items"])
            if not page.get("nextCursor"):
                return assets
            body["cursor"] = page["nextCursor"]

    def download_preview(self, asset_id: str, target_stem: Path) -> Path:
        """Speichert Immichs Vorschaubild (ca. 1440 px, bereits richtig gedreht)."""
        response = self._http.get(f"/assets/{asset_id}/thumbnail", params={"size": "preview"})
        response.raise_for_status()
        content_type = response.headers.get("content-type", "image/jpeg").split(";")[0]
        target = target_stem.with_suffix(PREVIEW_EXTENSIONS.get(content_type, ".jpg"))
        target.write_bytes(response.content)
        return target
