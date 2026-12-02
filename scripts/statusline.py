#!/usr/bin/env python3
"""Statuszeile für Claude Code in diesem Projekt, zweizeilig (bleibt im tmux-Split lesbar):
Zeile 1 die globale Statuszeile des Nutzers (statusLine.command aus ~/.claude/settings.json),
Zeile 2 welche Ressource das Tool kochbuch gerade nutzt.

Liest data/activity.json (schreibt kochbuch_import.activity). Läuft kein kochbuch-Prozess,
steht da „kochbuch: frei“. Dahinter die OpenAI-Kosten des Tages aus data/costs.jsonl, mit „~“,
wenn geschätzte Anteile (Anfragen über Mealie) dabei sind. Bewusst ohne Abhängigkeiten, damit es schnell startet.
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


def today_costs(path: Path, now: float | None = None) -> str:
    """„heute 52 ct“ aus dem Kostenbuch; „~“ bei geschätzten Anteilen, "" ohne Kosten heute."""
    day = time.localtime(now if now is not None else time.time())[:3]
    total, estimated = 0.0, False
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if time.localtime(entry.get("ts", 0))[:3] == day:
            total += entry.get("usd", 0)
            estimated = estimated or bool(entry.get("estimated"))
    if total <= 0:
        return ""
    cents = total * 100
    amount = f"{cents:.1f}".replace(".", ",") if cents < 10 else f"{cents:.0f}"
    return f"heute {'~' if estimated else ''}{amount} ct"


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
    command = (state.get("command") or "").split(" ", 1)[0]  # nur der Befehl, Album ist lang
    return (
        f"{color}{BOLD}{state['label']}{RESET}{color}{what} · {seconds // 60}:{seconds % 60:02d}{RESET}"
        f" {IDLE}({command}){RESET}"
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
    costs = today_costs(project / os.environ.get("DATA_DIR", "data") / "costs.jsonl")
    if costs:
        segment += f" {IDLE}·{RESET} {costs}"
    print(f"{base}{RESET}\n{segment}" if base else segment)


if __name__ == "__main__":
    main()
