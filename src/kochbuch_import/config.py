"""Einstellungen aus Umgebungsvariablen, optional aus einer .env im Arbeitsverzeichnis."""

import os
import re
from dataclasses import dataclass
from pathlib import Path


def _load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


# USD pro 1 Mio. Tokens, nur für die Kostenschätzung (Listenpreis gpt-6-luna)
PRICE_IN = float(os.environ.get("PRICE_INPUT_PER_M", "0.10"))
PRICE_OUT = float(os.environ.get("PRICE_OUTPUT_PER_M", "0.50"))


def usd(usage: dict) -> float:
    """Kosten einer direkten OpenAI-Anfrage aus den gemeldeten Tokens."""
    return usage.get("input_tokens", 0) / 1e6 * PRICE_IN + usage.get("output_tokens", 0) / 1e6 * PRICE_OUT


@dataclass(frozen=True)
class Settings:
    immich_url: str
    immich_api_key: str
    openai_model: str
    data_dir: Path
    mealie_url: str  # nur für "import" nötig
    mealie_api_key: str


def load_settings() -> Settings:
    _load_dotenv(Path(".env"))
    missing = [k for k in ("IMMICH_URL", "IMMICH_API_KEY") if not os.environ.get(k)]
    if missing:
        raise SystemExit(f"Fehlende Einstellungen: {', '.join(missing)} (siehe .env.example)")
    return Settings(
        immich_url=os.environ["IMMICH_URL"].rstrip("/"),
        immich_api_key=os.environ["IMMICH_API_KEY"],
        openai_model=os.environ.get("OPENAI_MODEL", "gpt-6-luna"),
        data_dir=Path(os.environ.get("DATA_DIR", "data")),
        mealie_url=os.environ.get("MEALIE_URL", "").rstrip("/"),
        mealie_api_key=os.environ.get("MEALIE_API_KEY", ""),
    )


def slugify(name: str) -> str:
    replacements = {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}
    name = "".join(replacements.get(c, c) for c in name.lower())
    return re.sub(r"[^a-z0-9]+", "-", name).strip("-") or "album"
