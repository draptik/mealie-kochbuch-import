"""Einleitungstexte: vom Bildmodell gelesen, mit Mealies Beschreibung verglichen, zur Prüfung.

Ergebnis: descriptions.csv (recipe_id, description) für import und sync, dazu die Seite
beschreibungen.html. Rezepte ohne gelesenen Text stehen nicht in der CSV - ihre Beschreibung
in Mealie bleibt, wie sie ist."""

import csv
import html
import re
from difflib import SequenceMatcher
from pathlib import Path

PAGE = "beschreibungen.html"

NEW, SAME, REPLACE, NONE = "neu", "gleich", "ersetzen", "kein Text"
STATUS_TEXT = {
    REPLACE: "Wird ersetzt: Mealie hat einen anderen Text (oft von der KI selbst formuliert)",
    NEW: "Wird ergänzt: in Mealie bisher leer",
    NONE: "Kein Einleitungstext im Buch gefunden: Mealie bleibt, wie es ist",
    SAME: "Schon richtig: bleibt",
}


def _norm(text: str) -> str:
    """Nur Leerraum vereinheitlichen - so vergleicht auch sync; jede andere Abweichung wird ersetzt."""
    return " ".join((text or "").split())


def status(current: str, intro: str | None) -> str:
    if not intro:
        return NONE
    if not (current or "").strip():
        return NEW
    return SAME if _norm(current) == _norm(intro) else REPLACE


def similarity(current: str, intro: str | None) -> float:
    return SequenceMatcher(None, _norm(current).casefold(), _norm(intro or "").casefold()).ratio()


# Bildverweis am Ende der Einleitung („siehe S. 95“, „s. a. folgende Doppelseite“): Hinweis
# aufs Foto, kein Teil der Beschreibung (Ottolenghi Comfort).
PHOTO_REFERENCE = re.compile(
    r"\s*\b((?:siehe|s\.\s?a\.|abbildung)\s+(?:(?:auf\s+)?(?:der\s+)?(?:folgende|vorige|vorherige|nächste)n?\s+"
    r"(?:Doppel)?[Ss]eite|S\.\s?\d+(?:\s?[/–-]\s?\d+)?))\s*\.?\s*$",
    re.IGNORECASE,
)


def split_photo_reference(text: str | None) -> tuple[str | None, str | None]:
    """Einleitung ohne den Bildverweis am Ende und der Verweis selbst (oder None)."""
    if not text:
        return text, None
    match = PHOTO_REFERENCE.search(text)
    if not match:
        return text, None
    rest = text[: match.start()].rstrip(" ,;\n")
    if rest and rest[-1] not in '.!?…)»«“"':
        rest += "."  # „…oder Toast, siehe folgende Doppelseite“: Satz endet jetzt hier
    return rest or None, match.group(1)


def foreign_chars(text: str | None) -> str:
    """Zeichen außerhalb lateinischer Schrift und üblicher Satzzeichen - Lesefehler des Modells ("Reiskrครäckern")."""
    return "".join(sorted({c for c in text or "" if ord(c) > 0x24F and not 0x2000 <= ord(c) <= 0x215F}))


def write_csv(path: Path, intros: dict[str, str | None]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["recipe_id", "description"])
        writer.writerows([rid, text] for rid, text in sorted(intros.items()) if text)


def _paragraphs(text: str) -> str:
    if not (text or "").strip():
        return '<p class="empty">(leer)</p>'
    return "".join(f"<p>{html.escape(p.strip())}</p>" for p in text.split("\n\n") if p.strip())


def _card(item: dict) -> str:
    pages = "".join(
        f'<a href="{html.escape(p)}" target="_blank"><img src="{html.escape(p)}" alt="Seite"></a>'
        for p in item["pages"]
    )
    share = f" · {item['similarity']:.0%} gleich" if item["status"] == REPLACE else ""
    odd = foreign_chars(item["intro"])
    if odd:
        share += f' · <b class="odd">Lesefehler? fremde Zeichen: {html.escape(odd)}</b>'

    return (
        f'<div class="card {item["status"].replace(" ", "-")}"><h3>{html.escape(item["id"])} '
        f"{html.escape(item['title'])} <small>S. {html.escape(item['page'])}{share}</small></h3>"
        f'<div class="row"><div class="pages">{pages}</div>'
        f'<div class="col"><h4>Jetzt in Mealie</h4>{_paragraphs(item["current"])}</div>'
        f'<div class="col"><h4>Aus dem Buch gelesen</h4>{_paragraphs(item["intro"] or "")}</div></div></div>'
    )


STYLE = """
body { font-family: system-ui, sans-serif; margin: 0 auto; max-width: 1400px; padding: 16px; color: #222; }
.steps { background: #f3f6fb; border-radius: 8px; padding: 10px 16px; }
.card { border: 1px solid #ccc; border-left: 6px solid #999; border-radius: 6px; margin: 12px 0; padding: 8px 12px; }
.card.ersetzen { border-left-color: #d08a00; } .card.neu { border-left-color: #2b8a3e; }
.card.kein-Text { border-left-color: #888; } .card.gleich { border-left-color: #2b8a3e; }
.row { display: flex; gap: 16px; } .col { flex: 1; } .pages { flex: 0 0 220px; }
.pages img { width: 220px; border: 1px solid #ddd; margin-bottom: 4px; }
h3 { margin: 4px 0; } h3 small { color: #666; font-weight: normal; } h4 { margin: 4px 0; color: #555; }
.empty { color: #999; font-style: italic; } .odd { color: #c00; }
"""


def write_page(path: Path, title: str, items: list[dict]) -> None:
    order = [REPLACE, NEW, NONE, SAME]
    counts = {s: sum(1 for i in items if i["status"] == s) for s in order}
    sections = []
    for s in order:
        cards = "".join(_card(i) for i in items if i["status"] == s)
        if not cards:
            continue
        head = f"{STATUS_TEXT[s]} ({counts[s]})"
        if s == SAME:
            sections.append(f"<details><summary><h2 style='display:inline'>{head}</h2></summary>{cards}</details>")
        else:
            sections.append(f"<h2>{head}</h2>{cards}")
    path.write_text(
        f"<!DOCTYPE html><html lang='de'><head><meta charset='utf-8'><title>Beschreibungen: {html.escape(title)}"
        f"</title><style>{STYLE}</style></head><body><h1>Beschreibungen: {html.escape(title)}</h1>"
        "<div class='steps'><p>Links die Seite (anklicken zum Vergrößern), daneben die Beschreibung in Mealie "
        "und der aus dem Buch gelesene Einleitungstext. Noch ist nichts in Mealie geändert.</p>"
        "<p><b>Was du tun musst:</b> die gelesenen Texte überfliegen. Ist einer falsch gelesen oder fehlt einer, "
        "sag mir die Rezeptnummer - sonst einfach „passt“. Danach übernehme ich die Texte nach Mealie "
        "(die alten Beschreibungen werden vorher gesichert).</p></div>" + "".join(sections) + "</body></html>",
        encoding="utf-8",
    )
