#!/usr/bin/env python3
"""Statuszeile für Claude Code: welche Ressource das Tool kochbuch gerade nutzt.

Liest data/activity.json (schreibt kochbuch_import.activity). Läuft kein kochbuch-Prozess,
steht da „frei“. Bewusst ohne Abhängigkeiten, damit es schnell startet.
"""

import json
import os
import sys
import time
from pathlib import Path


def main() -> None:
    try:
        session = json.load(sys.stdin)
    except ValueError:
        session = {}
    root = Path((session.get("workspace") or {}).get("project_dir") or Path(__file__).resolve().parents[1])
    path = root / os.environ.get("DATA_DIR", "data") / "activity.json"
    try:
        state = json.loads(path.read_text())
        os.kill(state["pid"], 0)  # Prozess noch da?
    except (OSError, ValueError, KeyError):
        print("💤 kochbuch: frei")
        return
    seconds = int(time.time() - state.get("since", time.time()))
    what = f" · {state['what']}" if state.get("what") else ""
    print(f"{state['label']}{what} · {seconds // 60}:{seconds % 60:02d} │ kochbuch {state.get('command', '')}")


if __name__ == "__main__":
    main()
