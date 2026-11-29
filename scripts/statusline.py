#!/usr/bin/env python3
"""Statuszeile für Claude Code in diesem Projekt: die globale Statuszeile des Nutzers
(statusLine.command aus ~/.claude/settings.json) plus ein Segment, welche Ressource das Tool
kochbuch gerade nutzt - im selben Stil, mit " | " angehängt.

Liest data/activity.json (schreibt kochbuch_import.activity). Läuft kein kochbuch-Prozess,
steht da „kochbuch: frei“. Bewusst ohne Abhängigkeiten, damit es schnell startet.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

RESET, BOLD = "\033[0m", "\033[1m"
EXTERN, INTERN, IDLE = "\033[1;31m", "\033[1;32m", "\033[2m"  # rot = verlässt das Heimnetz


def global_line(raw: str) -> str:
    """Ausgabe der globalen Statuszeile des Nutzers (ohne diese hier, falls sie dort stünde)."""
    try:
        settings = json.loads((Path.home() / ".claude" / "settings.json").read_text())
        command = (settings.get("statusLine") or {}).get("command") or ""
    except (OSError, ValueError):
        return ""
    if not command or "statusline.py" in command:
        return ""
    try:
        result = subprocess.run(command, check=False, shell=True, input=raw, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout.rstrip("\n")


def running_kochbuch() -> str:
    """Befehl eines laufenden kochbuch-Prozesses (Linux /proc), sonst ""."""
    for cmdline in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            args = cmdline.read_bytes().split(b"\0")
        except OSError:
            continue
        if len(args) > 2 and args[1].endswith(b"/bin/kochbuch"):
            return " ".join(a.decode(errors="replace") for a in args[2:] if a)
    return ""


def kochbuch_segment(project: Path) -> str:
    path = project / os.environ.get("DATA_DIR", "data") / "activity.json"
    try:
        state = json.loads(path.read_text())
        os.kill(state["pid"], 0)  # Prozess noch da?
    except (OSError, ValueError, KeyError):
        running = running_kochbuch()
        if running:  # Prozess ohne Anzeige (z. B. vor Einbau der Anzeige gestartet)
            return f"{BOLD}⚙ kochbuch läuft, Ressource unbekannt{RESET} {IDLE}({running}){RESET}"
        return f"{IDLE}kochbuch: frei{RESET}"
    seconds = int(time.time() - state.get("since", time.time()))
    color = EXTERN if state["label"].startswith("🌐") else INTERN
    what = f" · {state['what']}" if state.get("what") else ""
    return (
        f"{color}{BOLD}{state['label']}{RESET}{color}{what} · {seconds // 60}:{seconds % 60:02d}{RESET}"
        f" {IDLE}(kochbuch {state.get('command', '')}){RESET}"
    )


def main() -> None:
    raw = sys.stdin.read()
    try:
        session = json.loads(raw)
    except ValueError:
        session = {}
    project = Path((session.get("workspace") or {}).get("project_dir") or Path(__file__).resolve().parents[1])
    base = global_line(raw)
    segment = kochbuch_segment(project)
    print(f"{base}{RESET} | {segment}" if base else segment)


if __name__ == "__main__":
    main()
