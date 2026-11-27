"""Rezeptfoto aus dem Seitenfoto zuschneiden.

1. Grenzen des gedruckten Fotos lokal finden: vom Gericht aus Zeile für Zeile nach außen bis zum
   ersten dauerhaften Sprung - heller (weißes Papier) oder gelber (Post-it). Pro Seite zählt die
   innerste Grenze, damit trotz schräg fotografierter, gewölbter Seiten kein Papier im Bild ist.
   Findet sich keine Kante, gilt der Rahmen des Bildmodells (photo_bbox), sonst der Bildrand.
2. Rahmen ums Gericht (vom Bildmodell) plus Rand, möglichst 4:3, innerhalb dieser Grenzen.
   Das Gericht selbst wird nie angeschnitten.
"""

from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

MARGIN = 0.12  # Rand um das Gericht, Anteil an dessen Breite/Höhe
ASPECT = 4 / 3  # Breite/Höhe; Mealie zeigt Rezeptbilder im Querformat
QUALITY = 90

STEP_L = 6  # Papier ist mindestens so viel heller als der Fotohintergrund (Lab-L)
PAPER_TOL = 12  # nach dem Sprung höchstens so viel dunkler als das Papier (sonst: Essen -> Hintergrund)
STEP_B = 10  # Post-it: mindestens so viel gelber (Lab-b)
PLATEAU = 12  # so viele Pixel muss der neue Wert halten (kein Krümel, keine Kante im Essen)
STRIDE = 6  # jede wievielte Zeile/Spalte geprüft wird
MIN_HITS = 0.3  # Anteil der Zeilen, die eine Kante finden müssen, sonst gilt die Seite als offen
INSET = 4  # Pixel Sicherheitsabstand zur gefundenen Kante


def _pixels(box: dict, width: int, height: int) -> tuple[float, float, float, float]:
    x0, x1 = sorted(min(max(box[k], 0.0), 1.0) * width for k in ("x0", "x1"))
    y0, y1 = sorted(min(max(box[k], 0.0), 1.0) * height for k in ("y0", "y1"))
    return x0, y0, x1, y1


def _first_step(prof_l: np.ndarray, prof_b: np.ndarray, paper: float) -> int | None:
    """Index des ersten dauerhaften Sprungs auf Papier (heller, fast papierweiß) oder Post-it (gelber)."""
    for i in range(4, len(prof_l) - PLATEAU):
        before, after = slice(max(0, i - 8), i), slice(i + 2, i + PLATEAU)
        after_l = np.median(prof_l[after])
        if after_l - np.median(prof_l[before]) >= STEP_L and after_l >= paper - PAPER_TOL:
            return i
        if np.median(prof_b[after]) - np.median(prof_b[before]) >= STEP_B:
            return i
    return None


def photo_bounds(rgb: np.ndarray, dish: dict, photo: dict | None = None) -> tuple[int, int, int, int]:
    """Pixelgrenzen (links, oben, rechts, unten) des gedruckten Fotos rund ums Gericht."""
    height, width = rgb.shape[:2]
    lab = cv2.GaussianBlur(cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB), (5, 5), 0).astype(np.float32)
    lum, yellow = lab[:, :, 0], lab[:, :, 2]
    x0, y0, x1, y1 = (int(v) for v in _pixels(dish, width, height))
    fallback = _pixels(photo, width, height) if photo else (0, 0, width, height)
    paper = float(np.percentile(lum, 95))  # Papier ist das Hellste auf dem Bild (Tisch, Druck dunkler)

    def side(name: str) -> float:
        hits, tried = [], 0
        if name in ("left", "right"):
            for y in range(y0, y1, STRIDE):
                tried += 1
                if name == "left":
                    i = _first_step(lum[y, x0::-1], yellow[y, x0::-1], paper)
                    hits += [] if i is None else [x0 - i + INSET]
                else:
                    i = _first_step(lum[y, x1:], yellow[y, x1:], paper)
                    hits += [] if i is None else [x1 + i - INSET]
        else:
            for x in range(x0, x1, STRIDE):
                tried += 1
                if name == "top":
                    i = _first_step(lum[y0::-1, x], yellow[y0::-1, x], paper)
                    hits += [] if i is None else [y0 - i + INSET]
                else:
                    i = _first_step(lum[y1:, x], yellow[y1:, x], paper)
                    hits += [] if i is None else [y1 + i - INSET]
        index = {"left": 0, "top": 1, "right": 2, "bottom": 3}[name]
        if not tried or len(hits) < MIN_HITS * tried:
            return fallback[index]
        # innerste Grenze; das Perzentil lässt einzelne Ausreißer (Tellerrand, Krümel) weg
        return float(np.percentile(hits, 90 if name in ("left", "top") else 10))

    return (side("left"), side("top"), side("right"), side("bottom"))


def crop_box(dish: dict, width: int, height: int, bounds: tuple | None = None) -> tuple[int, int, int, int]:
    """Pixel-Box: Gericht (Anteile 0..1) mit Rand, möglichst ASPECT, innerhalb bounds (Pixel)."""
    x0, y0, x1, y1 = _pixels(dish, width, height)
    bx0, by0, bx1, by1 = bounds or (0, 0, width, height)
    # das Gericht hat Vorrang vor den Grenzen (unplausible Grenze oder Gericht ragt hinaus)
    bx0, by0, bx1, by1 = min(bx0, x0), min(by0, y0), max(bx1, x1), max(by1, y1)
    w, h = (x1 - x0) * (1 + 2 * MARGIN), (y1 - y0) * (1 + 2 * MARGIN)
    if w / max(h, 1) < ASPECT:
        w = h * ASPECT
    else:
        h = w / ASPECT
    # passt 4:3 nicht hinein, wird nur die Erweiterung gekappt - das Gericht bleibt ganz
    if w > bx1 - bx0:
        w = bx1 - bx0
        h = max(w / ASPECT, y1 - y0)
    if h > by1 - by0:
        h = by1 - by0
        w = min(max(h * ASPECT, x1 - x0), bx1 - bx0)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    left = min(max(cx - w / 2, bx0), bx1 - w)
    top = min(max(cy - h / 2, by0), by1 - h)
    return round(left), round(top), round(left + w), round(top + h)


def crop_dish(source: Path, dish: dict, target: Path, photo: dict | None = None) -> Path:
    with Image.open(source) as image:
        image = ImageOps.exif_transpose(image).convert("RGB")
        bounds = photo_bounds(np.asarray(image), dish, photo)
        cropped = image.crop(crop_box(dish, *image.size, bounds))
        target.parent.mkdir(parents=True, exist_ok=True)
        cropped.save(target, "JPEG", quality=QUALITY)
    return target
