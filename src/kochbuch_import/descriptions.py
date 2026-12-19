"""Einleitungstexte: vom Bildmodell gelesen, mit Mealies Beschreibung verglichen, zur Prüfung.

Ergebnis: descriptions.csv (recipe_id, description) für import und sync, dazu die Seite
beschreibungen.html. Rezepte ohne gelesenen Text stehen nicht in der CSV - ihre Beschreibung
in Mealie bleibt, wie sie ist."""

import csv
import html
import re
from difflib import SequenceMatcher
from pathlib import Path

from . import pruefseite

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


HINTS_FILE = "description_hints.csv"  # Claudes offene Fragen nach dem Abgleich am Foto: recipe_id,reason
FILE = pruefseite.FILES["beschreibungen"]
COLUMNS = ["recipe_id", "choice", "description"]
EXAMPLES = 4


def load_hints(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as f:
        return {r["recipe_id"].strip().upper(): r["reason"].strip() for r in csv.DictReader(f)}


def questions(item: dict, hints: dict[str, str]) -> list[str]:
    """Warum ein Text eine Entscheidung braucht: fremde Zeichen (Lesefehler) oder Claudes Frage."""
    asked = []
    odd = foreign_chars(item["intro"])
    if odd:
        asked.append(f"Fremde Zeichen im gelesenen Text ({odd}) – Lesefehler?")
    if item["id"] in hints:
        asked.append(hints[item["id"]])
    return asked


def _paragraphs(text: str) -> str:
    if not (text or "").strip():
        return '<p class="empty">(leer)</p>'
    return "".join(f"<p>{html.escape(p.strip())}</p>" for p in text.split("\n\n") if p.strip())


def _figures(item: dict) -> str:
    return "".join(pruefseite.figure(p, f"S. {item['page']}") for p in item["pages"])


def _card(item: dict, asked: list[str]) -> str:
    esc = pruefseite.esc
    choices = [("intro", "Gelesenen Text übernehmen – hier korrigierbar:")]
    if (item["current"] or "").strip():
        choices.append(("keep", "Mealie-Text behalten"))
    field = f"<textarea data-field='description' rows='16'>{esc(item['intro'] or '')}</textarea>"
    current = (
        f"<details><summary>Jetzt in Mealie</summary>{_paragraphs(item['current'])}</details>"
        if (item["current"] or "").strip()
        else "<p class='muted'>In Mealie bisher leer.</p>"
    )
    return pruefseite.decision_card(
        key=item["id"],
        fixed={"recipe_id": item["id"]},
        default={"choice": "intro", "description": item["intro"] or ""},
        head=pruefseite.card_head(item["id"], item["title"], f"S. {item['page']}"),
        body="".join(pruefseite.question(q) for q in asked)
        + current
        + pruefseite.options("choice", choices, "intro", {"intro": field}),
        figures=_figures(item),
    )


STYLE = """
.decision { grid-template-columns:1fr 1fr; } .decision figure img { height:560px; }
.decision textarea { width:100%; font:inherit; padding:6px 8px; border-radius:6px; border:1px solid var(--line);
  background:var(--bg); color:var(--fg); }
.decision details summary { cursor:pointer; color:var(--muted); } .empty { color:var(--muted); font-style:italic; }
.example p { margin:4px 0; }
"""


def _short(text: str, limit: int = 220) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + " …"


def write_page(path: Path, title: str, items: list[dict], hints: dict[str, str] | None = None) -> int:
    """Prüfseite der Einleitungstexte (Bausteine aus pruefseite): oben nur Texte mit offener Frage
    (fremde Zeichen, Claudes Frage aus description_hints.csv), Empfehlung „übernehmen“ mit
    korrigierbarem Text; darunter wenige Beispiele, alle Texte eingeklappt. Ohne offene Frage keine
    Seite (eine alte wird entfernt). Gibt die Zahl der Entscheidungen zurück."""
    esc = pruefseite.esc
    hints = hints or {}
    asked = {i["id"]: questions(i, hints) for i in items}
    decisions = [i for i in items if asked[i["id"]]]
    if not decisions:
        path.unlink(missing_ok=True)
        return 0
    calm = [i for i in items if not asked[i["id"]] and i["intro"]]
    step = max(len(calm) // EXAMPLES, 1)
    examples = [
        pruefseite.example_card(
            f"<b>{esc(i['id'])} {esc(i['title'])}</b> · {esc(STATUS_TEXT[i['status']].split(':')[0])}"
            f"<p>{esc(_short(i['intro']))}</p>",
            i["pages"][0] if i["pages"] else None,
        )
        for i in calm[::step][:EXAMPLES]
    ]
    rows = "".join(
        f"<tr><td>{esc(i['id'])}</td><td>{esc(i['title'])}</td><td>{esc(STATUS_TEXT[i['status']].split(':')[0])}</td>"
        f"<td>{esc(i['intro'] or '–')}</td></tr>"
        for i in items
    )
    path.write_text(
        pruefseite.page_head(
            "Beschreibungen prüfen", kind="beschreibungen", album=title, file=FILE, columns=COLUMNS, extra_style=STYLE
        )
        + pruefseite.status_box(len(decisions), "Text", "Texte")
        + pruefseite.heading("Deine Entscheidung", f"({len(decisions)})")
        + "".join(_card(i, asked[i["id"]]) for i in decisions)
        + pruefseite.examples(examples)
        + pruefseite.rest(
            f"Alle {len(items)} Texte, so wie sie nach Mealie gehen", f"<table class='all'>{rows}</table>"
        )
        + pruefseite.page_end(FILE),
        encoding="utf-8",
    )
    return len(decisions)


def apply_decisions(path: Path, decisions: Path) -> list[str]:
    """Freigabe von beschreibungen.html in descriptions.csv: übernommener (ggf. korrigierter) Text,
    oder Zeile entfernen („Mealie-Text behalten“: sync lässt die Beschreibung dann, wie sie ist)."""
    with path.open(newline="", encoding="utf-8") as f:
        texts = {r["recipe_id"]: r["description"] for r in csv.DictReader(f)}
    log = []
    with decisions.open(newline="", encoding="utf-8") as f:
        for d in csv.DictReader(f):
            rid = d["recipe_id"]
            if d["choice"] == "keep":
                log.append(f"{rid}: Mealie-Text bleibt" + (" (aus descriptions.csv entfernt)" if rid in texts else ""))
                texts.pop(rid, None)
                continue
            text = (d.get("description") or "").strip()
            log.append(
                f"{rid}: " + ("passt" if text == texts.get(rid) else "Text korrigiert" if text else "leer - entfernt")
            )
            texts[rid] = text or None
    write_csv(path, texts)
    return log
