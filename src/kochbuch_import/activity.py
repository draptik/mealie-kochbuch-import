"""Welche Ressource gerade arbeitet: OpenAI (extern), Mealie, Immich oder lokales Python.

Das Tool schreibt den Zustand nach data/activity.json; die Statuszeile von Claude Code
(scripts/statusline.py) zeigt ihn live an. Wechsel nach extern stehen zusätzlich in der Ausgabe.
Ohne start() (z. B. in Tests) passiert nichts.
"""

import atexit
import json
import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path

# Reihenfolge = Vorrang in der Anzeige: was nach extern geht, zuerst
LABELS = {
    "mealie-openai": "🌐 OpenAI über Mealie",
    "openai": "🌐 OpenAI",
    "immich": "🏠 Immich",
    "mealie": "🏠 Mealie",
}
LOCAL = "🏠 lokal (Python)"

_lock = threading.Lock()
_file: Path | None = None
_command = ""
_counts: dict[str, int] = {}
_what: dict[str, str] = {}
_shown = ""
_since = 0.0


def start(path: Path, command: str) -> None:
    global _file, _command
    _file, _command = path, command
    path.parent.mkdir(parents=True, exist_ok=True)
    _write()
    atexit.register(_finish)


def _top() -> tuple[str, str]:
    for key, label in LABELS.items():
        if _counts.get(key):
            return label, _what.get(key, "")
    return LOCAL, ""


def _write() -> None:
    global _shown, _since
    if not _file:
        return
    label, what = _top()
    if label != _shown:
        _since = time.time()
        if label.startswith("🌐") and what:
            print(f"    [{label}: {what}]", flush=True)
        _shown = label
    state = {"pid": os.getpid(), "command": _command, "label": label, "what": what, "since": _since}
    tmp = _file.with_suffix(f".{os.getpid()}.tmp")  # eigene Datei je Prozess: zwei Läufe gleichzeitig
    try:
        tmp.write_text(json.dumps(state, ensure_ascii=False))
        tmp.replace(_file)
    except OSError:
        pass  # Anzeige ist Beiwerk - darf den eigentlichen Lauf nie abbrechen


def enter(resource: str, what: str = "") -> None:
    with _lock:
        _counts[resource] = _counts.get(resource, 0) + 1
        if what:
            _what[resource] = what
        _write()


def leave(resource: str) -> None:
    with _lock:
        _counts[resource] = max(0, _counts.get(resource, 0) - 1)
        _write()


@contextmanager
def active(resource: str, what: str = ""):
    enter(resource, what)
    try:
        yield
    finally:
        leave(resource)


def http_hooks(resource: str) -> dict:
    """httpx-Ereignisse: jede Anfrage zählt als aktiv, bis die Antwort da ist."""
    return {"request": [lambda _request: enter(resource)], "response": [lambda _response: leave(resource)]}


def _finish() -> None:
    if _file and _file.exists():
        _file.unlink()
