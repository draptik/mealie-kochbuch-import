"""Rezeptfoto aus dem Seitenfoto zuschneiden und aufhellen.

1. Kanten des gedruckten Fotos lokal finden: Zeile für Zeile (bzw. Spalte für Spalte) über die
   ganze Höhe (Breite) des Fotos nach außen bis zum ersten dauerhaften Sprung - heller (weißes
   Papier) oder gelber (Post-it). Durch die Treffer wird pro Seite robust eine leicht gekrümmte
   Linie gelegt (Ausreißer wie Tellerränder fallen weg), denn die Seiten sind schräg fotografiert
   und gewölbt. Findet sich keine Kante, gilt der Rahmen des Bildmodells (photo_bbox), sonst der
   Bildrand.
2. Rahmen ums Gericht (vom Bildmodell) plus Rand, immer 4:3 (Mealie zeigt Rezeptbilder quer und
   schnitte ein Hochformat sonst selbst mittig zu); reicht der Platz nicht, wird oben/unten bzw.
   links/rechts gleichmäßig um die Mitte des Gerichts gekürzt. Der Zuschnitt bleibt über seine
   ganze Länge innerhalb der Kanten. Eine gefundene Kante schlägt den Gerichtsrahmen des
   Bildmodells (der oft etwas zu groß ist), außer sie würde mehr als MAX_CUT davon abschneiden -
   dann ist sie vermutlich ein Fehltreffer im Bild.
3. Weißabgleich am Papier (Raumlicht ist gelblich, das Papier ist weiß) und leichte
   Kontrastspreizung.
"""

import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

MARGIN = 0.12  # Rand um das Gericht, Anteil an dessen Breite/Höhe
ASPECT = 4 / 3  # Breite/Höhe; Mealie zeigt Rezeptbilder im Querformat
QUALITY = 90

STEP_L = 6  # Papier ist mindestens so viel heller als der Fotohintergrund (Lab-L)
FLAT = 3.0  # Streuung (Lab-L), bis zu der eine Fläche als gleichmäßig gilt (Hintergrund, Papier)
SHARP = 0.6  # Anteil des Sprungs, der innerhalb von 5 Pixeln passieren muss (gedruckte Kante)
STEP_B = 10  # Post-it: mindestens so viel gelber (Lab-b)
PLATEAU = 12  # so viele Pixel muss der neue Wert halten (kein Krümel, keine Kante im Essen)
STRIDE = 6  # jede wievielte Zeile/Spalte geprüft wird
START_INSIDE = 0.1  # Suche beginnt so weit (Anteil der Gerichtsgröße) innerhalb des Gerichtsrahmens
MIN_INLIERS = 0.25  # Anteil der geprüften Zeilen, die auf der Kantenlinie liegen müssen
MIN_SPREAD = 0.5  # die Treffer müssen sich über mindestens diesen Anteil der Kantenlänge verteilen
MAX_SAG = 12  # Pixel Wölbung, die eine Kante höchstens haben darf (gewölbte Seite, kein Tellerrand)
FIT_TOL = 6  # Pixel Abstand zur Linie, der noch als Treffer zählt
NOTE_MIN_HITS = 5  # so viele Zeilen/Spalten muss ein Post-it mindestens abdecken
NOTE_MAX_SLOPE = 0.15  # Post-it-Kante: höchstens so schräg (Pixel quer pro Pixel entlang)
MAX_CUT = 0.15  # so viel des Gerichtsrahmens darf eine Kante höchstens abschneiden
INSET = 4  # Pixel Sicherheitsabstand zur gefundenen Kante
SIDES = ("left", "top", "right", "bottom")

PAPER_WHITE = 240  # Zielhelligkeit des Papiers nach dem Weißabgleich
MAX_GAIN = 1.7  # gemessen: Papier unter Raumlicht braucht im Blaukanal bis ~1,5
BLACK_POINT = 0.5  # Perzentil, das nach dem Weißabgleich (abgeschwächt) auf Schwarz gesetzt wird
MAX_BLACK = 40


def _pixels(box: dict, width: int, height: int) -> tuple[float, float, float, float]:
    x0, x1 = sorted(min(max(box[k], 0.0), 1.0) * width for k in ("x0", "x1"))
    y0, y1 = sorted(min(max(box[k], 0.0), 1.0) * height for k in ("y0", "y1"))
    return x0, y0, x1, y1


def _first_step(prof_l: np.ndarray, prof_b: np.ndarray) -> tuple[int, str] | None:
    """Erster dauerhafter Sprung auf Papier (heller) oder Post-it (gelber): (Index, "paper"|"note").

    Papier: scharfer Sprung nach oben, davor und danach eine gleichmäßige Fläche (Fotohintergrund,
    Papier). Am Buchfalz liegt das Papier im Schatten und ist kaum heller als der Fotohintergrund -
    deshalb zählt die scharfe gedruckte Kante, nicht wie hell es danach wird. Der Übergang vom Essen
    zum Hintergrund fällt durch, weil das Essen keine gleichmäßige Fläche ist. Post-it: deutlich
    gelber und heller, davor und danach gleichmäßig.
    """
    for i in range(8, len(prof_l) - PLATEAU):
        before, after = prof_l[i - 8 : i], prof_l[i + 2 : i + PLATEAU]
        step = np.median(after) - np.median(before)
        sharp = prof_l[min(i + 3, len(prof_l) - 1)] - prof_l[i - 2] >= SHARP * step
        yellower = np.median(prof_b[i + 2 : i + PLATEAU]) - np.median(prof_b[i - 8 : i]) >= STEP_B
        if yellower and step > 0 and before.std() <= FLAT and after.std() <= FLAT:
            return i, "note"  # vor Papier prüfen: ein Post-it ist meist auch heller
        if step >= STEP_L and sharp and before.std() <= FLAT and after.std() <= FLAT:
            return i, "paper"
    return None


def _ransac(along: np.ndarray, pos: np.ndarray, min_count: int, min_spread: float) -> np.ndarray | None:
    """Treffer auf der besten Geraden (deterministisch), die genug Treffer weit genug verteilt hat."""
    rng = np.random.default_rng(0)
    best = None
    for _ in range(300):
        i, j = rng.choice(len(along), 2, replace=False)
        if along[i] == along[j]:
            continue
        slope = (pos[j] - pos[i]) / (along[j] - along[i])
        inliers = np.abs(pos - (pos[i] + slope * (along - along[i]))) <= FIT_TOL
        if inliers.sum() < min_count or np.ptp(along[inliers]) < min_spread:
            continue
        if best is None or inliers.sum() > best.sum():
            best = inliers
    return best


def _fit(points: list[tuple[float, float]], scanned: range) -> np.poly1d | None:
    """Robuste Fotokante (Lage abhängig von der Position entlang der Kante) oder None.

    Gerade per RANSAC, dann leicht gekrümmt über die Treffer nachgeführt. Eine Fotokante ist fast
    gerade und zieht sich übers ganze Foto - ein Tellerrand ist ein Bogen und nur kurz flach, er
    fällt an MIN_SPREAD oder MAX_SAG durch.
    """
    tried = len(scanned)
    min_count = max(6, int(MIN_INLIERS * tried))
    if len(points) < min_count:
        return None
    pts = np.array(points, dtype=float)
    along, pos = pts[:, 0], pts[:, 1]
    length = scanned[-1] - scanned[0] if tried > 1 else 0
    best = _ransac(along, pos, min_count, MIN_SPREAD * length)
    if best is None:
        return None
    line = np.poly1d(np.polyfit(along[best], pos[best], 1))
    curved = np.poly1d(np.polyfit(along[best], pos[best], 2))
    a, b = along[best].min(), along[best].max()
    sag = np.abs(curved(np.linspace(a, b, 20)) - line(np.linspace(a, b, 20))).max()
    return curved if sag <= MAX_SAG else line


Segment = tuple[np.poly1d, float, float]  # Linie, gültig von bis (entlang der Kante)


def _note_segment(points: list[tuple[float, float]], edge: np.poly1d | None, outward: int) -> Segment | None:
    """Unterkante (bzw. Seitenkante) eines Post-its: Gerade nur über den Bereich, wo es klebt.

    Ein Post-it klebt auf dem Foto: Treffer jenseits der Fotokante (gelblicher Holztisch hinter dem
    Papier) zählen nicht. Die Kante ist annähernd gerade ausgerichtet, nicht quer durchs Bild.
    """
    if edge is not None:
        points = [(a, p) for a, p in points if (edge(a) - p) * outward > FIT_TOL]
    if len(points) < NOTE_MIN_HITS:
        return None
    pts = np.array(points, dtype=float)
    best = _ransac(pts[:, 0], pts[:, 1], NOTE_MIN_HITS, 0)
    if best is None:
        return None
    line = np.poly1d(np.polyfit(pts[best, 0], pts[best, 1], 1))
    if abs(line.coeffs[0]) > NOTE_MAX_SLOPE:
        return None
    return line, float(pts[best, 0].min() - STRIDE), float(pts[best, 0].max() + STRIDE)


def photo_edges(rgb: np.ndarray, dish: dict, photo: dict | None = None) -> dict[str, list[Segment]]:
    """Kanten des gedruckten Fotos und von Post-its darauf: left/right als x(y), top/bottom als
    y(x), in Pixeln. Pro Seite höchstens eine Fotokante (überall gültig) und ein Post-it-Stück."""
    height, width = rgb.shape[:2]
    lab = cv2.GaussianBlur(cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB), (5, 5), 0).astype(np.float32)
    lum, yellow = lab[:, :, 0], lab[:, :, 2]
    x0, y0, x1, y1 = _pixels(dish, width, height)
    fx0, fy0, fx1, fy1 = _pixels(photo, width, height) if photo else (0, 0, width, height)
    dx, dy = START_INSIDE * (x1 - x0), START_INSIDE * (y1 - y0)
    starts = {"left": int(x0 + dx), "right": int(x1 - dx), "top": int(y0 + dy), "bottom": int(y1 - dy)}
    # entlang der Kante: über das ganze Foto (Modellrahmen), mindestens aber über das Gericht
    rows = range(int(max(0, min(fy0, y0))), int(min(height, max(fy1, y1))), STRIDE)
    cols = range(int(max(0, min(fx0, x0))), int(min(width, max(fx1, x1))), STRIDE)

    def scan(name: str) -> list[Segment]:
        start, found = starts[name], {"paper": [], "note": []}
        outward = -1 if name in ("left", "top") else 1
        for a in rows if name in ("left", "right") else cols:
            line = (lum[a], yellow[a]) if name in ("left", "right") else (lum[:, a], yellow[:, a])
            prof_l, prof_b = (p[start::-1] if outward < 0 else p[start:] for p in line)
            hit = _first_step(prof_l, prof_b)
            if hit:
                found[hit[1]].append((a, start + outward * hit[0]))
        segments = []
        edge = _fit(found["paper"], rows if name in ("left", "right") else cols)
        if edge is not None:
            segments.append((edge, -np.inf, np.inf))
        # Post-it liegt neben dem Gericht, nicht darauf (gelbe Soße, Käse sind keine Post-its)
        dish_edge = {"left": x0, "top": y0, "right": x1, "bottom": y1}[name]
        notes = [(a, p) for a, p in found["note"] if (p - dish_edge) * outward > 0]
        note = _note_segment(notes, edge, outward)
        if note:
            segments.append(note)
        return segments

    return {name: scan(name) for name in SIDES}


def _bounds_along(edges: dict, box: tuple, fallback: tuple) -> tuple[float, float, float, float]:
    """Innerste Lage jeder Kante über die Länge der Box (gewölbte, schräge Seiten), mit Abstand.
    Ohne gefundene Fotokante gilt auf dieser Seite der Rahmen des Bildmodells bzw. der Bildrand."""
    left, top, right, bottom = box
    result = list(fallback)
    for index, name in enumerate(SIDES):
        if not edges[name]:
            continue
        lo, hi = (top, bottom) if name in ("left", "right") else (left, right)
        inner = max if name in ("left", "top") else min
        values = []
        for line, start, end in edges[name]:
            a, b = max(lo, start), min(hi, end)
            if a <= b:
                values.append(inner(line(np.linspace(a, b, 25))))
        if not any(np.isinf(s) for _, s, _ in edges[name]):
            values.append(fallback[index])  # nur ein Post-it-Stück: der Rest der Seite wie bisher
        if values:
            result[index] = float(inner(values)) + (INSET if name in ("left", "top") else -INSET)
    return tuple(result)


def photo_bounds(rgb: np.ndarray, dish: dict, photo: dict | None = None) -> tuple[float, float, float, float]:
    """Pixelgrenzen (links, oben, rechts, unten) des gedruckten Fotos auf Höhe des Gerichts."""
    height, width = rgb.shape[:2]
    fallback = _pixels(photo, width, height) if photo else (0, 0, width, height)
    return _bounds_along(photo_edges(rgb, dish, photo), _pixels(dish, width, height), fallback)


def crop_box(dish: dict, width: int, height: int, bounds: tuple | None = None) -> tuple[int, int, int, int]:
    """Pixel-Box: Gericht (Anteile 0..1) mit Rand, genau ASPECT, innerhalb bounds (Pixel)."""
    x0, y0, x1, y1 = _pixels(dish, width, height)
    bx0, by0, bx1, by1 = bounds or (0, 0, width, height)
    bx0, by0, bx1, by1 = max(bx0, 0), max(by0, 0), min(bx1, width), min(by1, height)
    # Kante schneidet den Gerichtsrahmen nur ein wenig an: Rahmen des Modells war zu groß, Kante gilt.
    # Schneidet sie mehr ab, ist sie unplausibel - dann hat das Gericht Vorrang.
    cut_x, cut_y = MAX_CUT * (x1 - x0), MAX_CUT * (y1 - y0)
    x0, x1 = (max(x0, bx0) if bx0 - x0 <= cut_x else x0), (min(x1, bx1) if x1 - bx1 <= cut_x else x1)
    y0, y1 = (max(y0, by0) if by0 - y0 <= cut_y else y0), (min(y1, by1) if y1 - by1 <= cut_y else y1)
    bx0, by0, bx1, by1 = min(bx0, x0), min(by0, y0), max(bx1, x1), max(by1, y1)
    w, h = (x1 - x0) * (1 + 2 * MARGIN), (y1 - y0) * (1 + 2 * MARGIN)
    if w / max(h, 1) < ASPECT:
        w = h * ASPECT
    else:
        h = w / ASPECT
    # passt es nicht hinein, bleibt 4:3 und das Gericht wird gleichmäßig um seine Mitte gekürzt
    if w > bx1 - bx0:
        w = bx1 - bx0
        h = w / ASPECT
    if h > by1 - by0:
        h = by1 - by0
        w = h * ASPECT
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    left = min(max(cx - w / 2, bx0), bx1 - w)
    top = min(max(cy - h / 2, by0), by1 - h)
    return round(left), round(top), round(left + w), round(top + h)


def fitted_box(rgb: np.ndarray, dish: dict, photo: dict | None = None) -> tuple[int, int, int, int]:
    """Zuschnitt, der über seine ganze Länge innerhalb der (schrägen) Fotokanten bleibt."""
    height, width = rgb.shape[:2]
    edges = photo_edges(rgb, dish, photo)
    fallback = _pixels(photo, width, height) if photo else (0, 0, width, height)
    box = tuple(round(v) for v in _pixels(dish, width, height))
    for _ in range(5):  # Grenzen hängen von der Box ab und umgekehrt
        new = crop_box(dish, width, height, _bounds_along(edges, box, fallback))
        if new == box:
            break
        box = new
    # zum Schluss sicherstellen, dass die Box an keiner Stelle über eine Kante ragt
    bx0, by0, bx1, by1 = _bounds_along(edges, box, fallback)
    left, top, right, bottom = box
    dish_px = _pixels(dish, width, height)
    left = max(left, round(bx0)) if bx0 - dish_px[0] <= MAX_CUT * (dish_px[2] - dish_px[0]) else left
    right = min(right, round(bx1)) if dish_px[2] - bx1 <= MAX_CUT * (dish_px[2] - dish_px[0]) else right
    top = max(top, round(by0)) if by0 - dish_px[1] <= MAX_CUT * (dish_px[3] - dish_px[1]) else top
    bottom = min(bottom, round(by1)) if dish_px[3] - by1 <= MAX_CUT * (dish_px[3] - dish_px[1]) else bottom
    return _to_aspect(left, top, right, bottom, ((dish_px[0] + dish_px[2]) / 2, (dish_px[1] + dish_px[3]) / 2))


def _to_aspect(left: int, top: int, right: int, bottom: int, center: tuple) -> tuple[int, int, int, int]:
    """Box auf genau ASPECT verkleinern, möglichst um die Mitte des Gerichts."""
    w, h = right - left, bottom - top
    if w / max(h, 1) < ASPECT:
        new_h = w / ASPECT
        top = min(max(center[1] - new_h / 2, top), bottom - new_h)
        return left, round(top), right, round(top + new_h)
    new_w = h * ASPECT
    left = min(max(center[0] - new_w / 2, left), right - new_w)
    return round(left), top, round(left + new_w), bottom


def enhance(image: Image.Image, page: np.ndarray) -> Image.Image:
    """Weißabgleich am Papier der ganzen Seite (Raumlicht ist gelblich), dann den Schwarzpunkt
    etwas absenken - die hellen Töne bleiben, damit weiße Teller nicht ausfressen."""
    lum = cv2.cvtColor(page, cv2.COLOR_RGB2LAB)[:, :, 0]
    paper = page[lum >= np.percentile(lum, 95)].reshape(-1, 3).astype(np.float32)
    gains = np.clip(PAPER_WHITE / np.maximum(np.median(paper, axis=0), 1), 1.0, MAX_GAIN)
    rgb = np.clip(np.asarray(image, dtype=np.float32) * gains, 0, 255)
    # nur echte Schatten vertiefen - bei hellen, blassen Bildern (Dessert) würde es alles abdunkeln
    black = min(float(np.percentile(rgb.mean(axis=2), BLACK_POINT)) * 0.7, MAX_BLACK)
    rgb = np.clip((rgb - black) * 255 / (255 - black), 0, 255)
    return Image.fromarray(rgb.astype(np.uint8))


def dish_box(analysis: dict, dish: int | None) -> dict | None:
    """Rahmen des Gerichts: der eigene Teller (Position in dishes, ab 1) oder das ganze Gericht."""
    dishes = analysis.get("dishes") or []
    if dish and 0 < dish <= len(dishes) and dishes[dish - 1].get("bbox"):
        return dishes[dish - 1]["bbox"]
    return analysis.get("dish_bbox")


def crop_path(folder: Path, asset_id: str, dish: int | None) -> Path:
    return folder / "crops" / (f"{asset_id}-{dish}.jpg" if dish else f"{asset_id}.jpg")


def _cache_key(source: Path, dish: dict, photo: dict | None) -> str:
    """Ändert sich, wenn sich Seitenfoto, Rahmen des Bildmodells oder dieser Code ändern."""
    digest = hashlib.sha256(Path(__file__).read_bytes())
    digest.update(source.read_bytes())
    digest.update(json.dumps([dish, photo], sort_keys=True).encode())
    return digest.hexdigest()


def crop_dish(source: Path, dish: dict, target: Path, photo: dict | None = None) -> Path:
    """Zuschnitt nach target; ein vorhandener Zuschnitt mit gleichem Schlüssel (target.key)
    wird wiederverwendet - die Kantensuche kostet einige Sekunden pro Foto."""
    key_file = target.with_suffix(".key")
    key = _cache_key(source, dish, photo)
    if target.exists() and key_file.exists() and key_file.read_text() == key:
        return target
    with Image.open(source) as image:
        image = ImageOps.exif_transpose(image).convert("RGB")
        page = np.asarray(image)
        cropped = enhance(image.crop(fitted_box(page, dish, photo)), page)
        target.parent.mkdir(parents=True, exist_ok=True)
        cropped.save(target, "JPEG", quality=QUALITY)
    key_file.write_text(key)
    return target
