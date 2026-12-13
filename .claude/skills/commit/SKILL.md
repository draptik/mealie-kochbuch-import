---
name: commit
description: Änderungen in diesem Repo committen - aufteilen, Gitmoji/Typ nach Wirkung wählen, Nachricht vorher mit dem Hook-Skript prüfen. Verwenden, sobald der Nutzer „committe“, „commit“ o. Ä. sagt.
---

# Committen

Format und erlaubte Emoji/Typ-Paare: `CLAUDE.md`, Abschnitt „Commit-Nachrichten“. Committen nur
auf Wunsch des Nutzers; pushen nur, wenn er es sagt.

Anlass (03.12.2026): Betreff zweimal über 72 Zeichen (erst der Hook merkte es, einmal rutschte
dadurch ein Commit an die falsche Stelle), `💄 style` für eine Änderung mit neuem Befehl, Docs und
Code nachträglich getrennt.

## Ablauf

1. **Ansehen:** `git status --short` und `git diff --stat`; bei Unklarheit den Diff lesen.
2. **Aufteilen** - je Typ ein Commit, Reihenfolge Code vor Docs (auch bei einer kleinen
   Doku-Ergänzung zum neuen Code: eigener `📝 docs`-Commit danach):
   - Code mit seinen Tests zusammen (`src/` + `tests/`),
   - Doku (`CLAUDE.md`, `docs/`, `README.md`) getrennt als `📝 docs`,
   - Konfiguration/Tooling (`mise.toml`, `.claude/`, `scripts/`) getrennt als `🔧 chore`.
   Nur das gewünschte stagen (`git add <pfade>`), nie `git add -A` - `data/` und `.env` bleiben draußen.
3. **Typ nach Wirkung** (nicht danach, wo man es sieht):
   - neues Verhalten, neuer Befehl, neue Option, neue Seite/Funktion → `✨ feat` (auch wenn es
     „nur“ eine Prüfseite betrifft),
   - falsches Verhalten korrigiert → `🐛 fix`,
   - rein optisch, Verhalten gleich (CSS, Texte auf der Seite) → `💄 style`,
   - Umbau ohne Verhaltensänderung → `♻️ refactor`; nur Tests → `✅ test`.
   Mischt ein Commit feat und style, gilt der stärkere Typ (`feat`).
4. **Betreff:** Imperativ, Deutsch, ohne Punkt, Scope = Modul (`group`, `review`, `import` …),
   höchstens 72 Zeichen *einschließlich* Emoji und Typ. Kurz halten: lieber ein Stichwort
   weniger als ein Nachbessern.
5. **Vorher prüfen** - dieselbe Prüfung wie der Hook, aber vor dem Commit:
   ```sh
   printf '%s\n' "✨ feat(review): …" > "$SCRATCH/msg.txt"
   python3 scripts/check-commit-msg.py "$SCRATCH/msg.txt"   # Exit 0 = ok
   ```
   (`$SCRATCH` = Scratchpad der Sitzung.) Erst bei Exit 0: `git commit -F "$SCRATCH/msg.txt"`.
   **Ein Commit pro Bash-Aufruf**, keine Ketten mit `;` über mehrere Commits: Bei Buch 5 schlug
   die Prüfung an, die Kette lief weiter und die noch gestagten Dateien rutschten in den nächsten
   Commit. Vor dem Commit `git diff --cached --stat` ansehen - nur das Gewollte ist gestagt.
6. **Danach:** `git log --oneline -3` und `git status --short` zeigen; dem Nutzer Hash + Betreff
   nennen und sagen, was noch offen/ungepusht ist.

## Wenn doch etwas falsch ist

- Nur bei **ungepushten** Commits korrigieren: letzter Commit `git commit --amend -F …`; liegt
  schon ein weiterer darauf, `git reset --soft <basis>` und beide neu committen (Änderungen bleiben
  erhalten). Vorher sagen, was passiert.
- Gepushte Commits nicht umschreiben.
- Hook schlägt fehl: Meldung lesen, Nachricht korrigieren, erneut prüfen (Schritt 5) - nicht
  `--no-verify`.
