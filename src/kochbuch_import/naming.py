"""Schlüssel zum Vergleichen von Namen (Lebensmittel, Einheiten, Aliase) - an einer Stelle, damit
alle Module gleich vergleichen.

Mealie enthält Namen in verschiedenen Unicode-Formen: zerlegtes "ü" (u + Trema) und weiche
Trennstriche aus kopierten Web-Rezepten. Ein Vergleich ohne Normalisierung fand die saubere
Schreibweise nicht, so entstand "stückige Tomaten" doppelt.
"""

import re
import unicodedata

SOFT_HYPHEN = "­"


def name_key(name: str) -> str:
    """Vergleichsschlüssel: NFC, ohne weiche Trennstriche und Leerzeichen am Rand, Groß/klein egal."""
    return unicodedata.normalize("NFC", name).replace(SOFT_HYPHEN, "").strip().casefold()


def squeezed(name: str) -> str:
    """Wie name_key, dazu ohne Leerzeichen und Bindestriche: "Dijon-Senf" = "Dijonsenf"."""
    return re.sub(r"[\s-]+", "", name_key(name))


def accentless(text: str) -> str:
    """Kleinbuchstaben ohne Umlautpunkte/Akzente und Bindestriche, Leerzeichen bleiben
    ("Crème fraîche" -> "creme fraiche") - für unscharfe Vergleiche."""
    decomposed = unicodedata.normalize("NFKD", text.casefold().replace("-", "").replace(SOFT_HYPHEN, ""))
    return "".join(c for c in decomposed if not unicodedata.combining(c))
