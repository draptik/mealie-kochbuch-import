"""Rezeptfoto aus dem Seitenfoto zuschneiden.

Rahmen ums Gericht (vom Bildmodell) plus Rand, auf 4:3 gebracht und innerhalb des gedruckten
Fotos gehalten, damit Buchrand, Nachbarseite und Tisch nicht mit hineinrutschen.
"""

from pathlib import Path

from PIL import Image, ImageOps

MARGIN = 0.12  # Rand um das Gericht, Anteil an dessen Breite/Höhe
ASPECT = 4 / 3  # Breite/Höhe; Mealie zeigt Rezeptbilder im Querformat
QUALITY = 90


def _pixels(box: dict, width: int, height: int) -> tuple[float, float, float, float]:
    x0, x1 = sorted(min(max(box[k], 0.0), 1.0) * width for k in ("x0", "x1"))
    y0, y1 = sorted(min(max(box[k], 0.0), 1.0) * height for k in ("y0", "y1"))
    return x0, y0, x1, y1


def crop_box(dish: dict, width: int, height: int, photo: dict | None = None) -> tuple[int, int, int, int]:
    """Pixel-Box: Gericht (Anteile 0..1) mit Rand, im Format ASPECT, innerhalb des Fotos (sonst Bild)."""
    x0, y0, x1, y1 = _pixels(dish, width, height)
    bx0, by0, bx1, by1 = _pixels(photo, width, height) if photo else (0, 0, width, height)
    if bx1 - bx0 < (x1 - x0) or by1 - by0 < (y1 - y0):  # unplausibles Foto-Rechteck
        bx0, by0, bx1, by1 = 0, 0, width, height
    w, h = (x1 - x0) * (1 + 2 * MARGIN), (y1 - y0) * (1 + 2 * MARGIN)
    if w / max(h, 1) < ASPECT:
        w = h * ASPECT
    else:
        h = w / ASPECT
    if w > bx1 - bx0:  # zu breit für das Foto: schmaler, Format bleibt
        w = bx1 - bx0
        h = w / ASPECT
    if h > by1 - by0:
        h = by1 - by0
        w = h * ASPECT
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    left = min(max(cx - w / 2, bx0), bx1 - w)
    top = min(max(cy - h / 2, by0), by1 - h)
    return round(left), round(top), round(left + w), round(top + h)


def crop_dish(source: Path, dish: dict, target: Path, photo: dict | None = None) -> Path:
    with Image.open(source) as image:
        image = ImageOps.exif_transpose(image)
        cropped = image.crop(crop_box(dish, *image.size, photo))
        target.parent.mkdir(parents=True, exist_ok=True)
        cropped.convert("RGB").save(target, "JPEG", quality=QUALITY)
    return target
