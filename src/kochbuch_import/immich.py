"""Read-only access to Immich (API v3): albums, their assets and preview images."""

from pathlib import Path

import httpx

PAGE_SIZE = 500
PREVIEW_EXTENSIONS = {"image/jpeg": ".jpg", "image/webp": ".webp", "image/png": ".png"}


class Immich:
    def __init__(self, base_url: str, api_key: str):
        self._http = httpx.Client(
            base_url=f"{base_url}/api",
            headers={"x-api-key": api_key, "Accept": "application/json"},
            timeout=60,
        )

    def albums(self) -> list[dict]:
        response = self._http.get("/albums")
        response.raise_for_status()
        return response.json()

    def find_album(self, name: str) -> dict:
        matches = [a for a in self.albums() if a["albumName"] == name]
        if len(matches) != 1:
            raise SystemExit(f"Expected exactly one album named {name!r}, found {len(matches)}")
        return matches[0]

    def album_assets(self, album_id: str) -> list[dict]:
        """All images of the album, oldest first."""
        assets: list[dict] = []
        body: dict = {
            "filter": {"albumIds": {"any": [album_id]}},
            "orderBy": {"field": "localDateTime", "direction": "asc"},
            "size": PAGE_SIZE,
            "type": "IMAGE",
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
        """Save Immich's preview rendition (about 1440 px, already rotated upright)."""
        response = self._http.get(f"/assets/{asset_id}/thumbnail", params={"size": "preview"})
        response.raise_for_status()
        content_type = response.headers.get("content-type", "image/jpeg").split(";")[0]
        target = target_stem.with_suffix(PREVIEW_EXTENSIONS.get(content_type, ".jpg"))
        target.write_bytes(response.content)
        return target
