# mealie-kochbuch-import

Massenimport abfotografierter Kochbücher aus Immich nach Mealie. Kurzüberblick: `README.md`.

Doku (bei Bedarf gezielt lesen, Inhalt steht jeweils nur an einer Stelle):
- `docs/strategie.md` - warum so, Phasen, Ergebnis Phase 2b, offene Punkte
- `docs/ablauf.md` - Bedienung und was jeder Schritt tut (group, Zuschnitt, import, audit,
  rollback, Kosten)
- `docs/zutaten-regeln.md` - Zutaten-Zerlegung, Singular/Plural, Nutzerentscheidungen
- `docs/stammdaten.md` - `food_aliases.csv`, `name_fixes.csv`, fix-names, merge, reparse
- `docs/api-fakten.md` - geprüftes Verhalten von Immich, Mealie, OpenAI
- `docs/architektur.md` - Datenfluss: wer mit wem spricht, was an OpenAI geht, Rolle von Claude

## Sprache

- Projektsprache ist Deutsch: Dokus, Kommentare, Docstrings, CLI-Ausgaben, Fehlermeldungen,
  Prüfseite, mise-Task-Beschreibungen, Commit-Betreffe.
- Englisch bleiben: Bezeichner im Code (Funktionen, Variablen, Klassen), JSON-/CSV-Feldnamen
  (Datenformat in `data/`) und die Prompts an das Bildmodell in `vision.py`.

## Konventionen

- Commits: siehe "Commit-Nachrichten" unten.
- `.env` niemals lesen, schreiben oder ausgeben - die API-Keys trägt der Nutzer selbst ein.
- `data/` (Seitenfotos, Analysen) ist in `.gitignore` und bleibt lokal; nur die
  Immich-Vorschaubilder gehen an OpenAI.
- Tooling über mise (`mise.toml`: Python, uv, Tasks). Einrichtung: `mise run setup`.
- **Alles über mise ausführen**, damit es nachvollziehbar bleibt (Nutzerwunsch): das Tool mit
  `mise run kochbuch -- <befehl> ...`, Prüfungen mit `mise run check`. Nicht `uv run ...` direkt.
- Prüfen: `mise run check` (pytest + ruff check + ruff format --check); `mise run fmt` behebt.
- `tests/test_group.py` testet die Zuordnungslogik offline mit einem Fake-Bildmodell - bei
  Änderungen an `group.py` erweitern, keine API-Aufrufe in Tests.

## Commit-Nachrichten

Format: `<gitmoji> <type>(<scope>): <Betreff im Imperativ>`, Scope optional
(z. B. `✨ feat(group): Layout pro Buch berücksichtigen`). Keine KI/Claude-Attribution, kein
Co-Authored-By-Trailer, kein Claude-Session-Link.

Nur diese Paare verwenden - keine exotischen Gitmojis aus der offiziellen Liste:

| Emoji + Typ | Wofür |
| --- | --- |
| `✨ feat` | neue Funktion |
| `🐛 fix` | Fehler beheben |
| `📝 docs` | Doku, Kommentare, Texte (auch Übersetzungen) |
| `🔧 chore` | Konfiguration, Tooling |
| `⬆️ chore` | Abhängigkeit aktualisieren |
| `♻️ refactor` | Umbau ohne Verhaltensänderung |
| `✅ test` | Tests hinzufügen oder ändern |
| `💄 style` | rein optische Änderung (Prüfseite) |
| `🔒 fix` | Sicherheitsfix |
| `🔥 chore` / `🗑️ chore` | Code oder Dateien entfernen |
| `🚚 chore` | Dateien verschieben/umbenennen |
| `🙈 chore` | `.gitignore` |
| `⚡️ perf` | Performance |
| `👷 ci` | CI |

Betreff höchstens 72 Zeichen, ohne Punkt am Ende. Der `commit-msg`-Hook
(`scripts/check-commit-msg.py`, über pre-commit) prüft das Format und lehnt KI-Attribution ab.
Wenn nichts passt: fragen statt raten.

## Stand (2026-11-30) - hier weitermachen

**Plan** (`docs/strategie.md`, Abschnitt Vorgehen): Phase 1 Testlauf -> Phase 2 Rückbau ->
Phase 2b Stammdaten aufräumen -> Phase 3 erstes ganzes Buch -> **Phase 4 weitere Bücher**.
Phasen 1, 2, 2b, 3 erledigt; Werkzeuge für Phase 4 gebaut (29.11.2026).

**Phase 3 (fertig bis auf Nutzerprüfung):** Album `Kochbuch Schneller Teller`, Ordner
`data/kochbuch-schneller-teller/`, `--portionen 2`. 190 Rezepte importiert und nachbearbeitet
(R001–R191, R126 `skip`; 7 Dubletten nur ergänzt; Schlagwort `Batch 1`–`Batch 8`). Offen nur:
Nutzer prüft stichprobenartig und entfernt `ungeprüft` (bis dahin exakt rückbaubar). Bewusst
gelassene Audit-Funde: „oder“-Essige R152/R165 (Nutzer behält sie als Lebensmittel), „kleine“
beim Staudensellerie. R172-Druckfehler steht in `line_fixes.csv`; R185 „roter Apfel“ -> Apfel
über `food_aliases.csv`.

**Phase 4, Buch 2 importiert:** Album `Kochbuch Japanische Küche`, Ordner
`data/kochbuch-japanische-kueche/`, `--portionen 2` (gedruckte Angabe hat Vorrang). 60 Rezepte
in Mealie (Batch 0: 15, Batch 1: 25, Batch 2: 20); `skip`: R001, R002, R031, R052. Freigaben
für Batch 0 und 1 sind übernommen und committet. Korrekturen in `line_fixes.csv` (lokal):
„Reis- oder Weißweinessig“-Zeilen (R010/R012/R017/R037/R057), R030 Knoblauch, R043 Rindfleisch.

**Weiter mit:**
1. Nutzer prüft `pruefung.html` für Batch 2 (13 neue Lebensmittel, u. a. Gomasio,
   Nori-Blätter, Hackfleisch vom Schwein, „schwarzer oder heller Sesam“, „Yakisoba- oder
   Mie-Bratnudeln“) und lädt die Freigabe herunter - neueste `~/Downloads/freigabe*.csv` nehmen
   (`freigabe.csv` und `freigabe(1).csv` sind die alten von Batch 0/1).
2. `review-foods "Kochbuch Japanische Küche" --apply <datei>`, Funde prüfen, committen
   (`🔧 chore: Lebensmittel aus Batch 2 der Japanischen Küche freigegeben`), pushen.
3. Schlussprüfung (Schritt 11/12), R046 (unscharfe Seite) gezielt ansehen; Nutzer prüft
   stichprobenartig und entfernt `ungeprüft`.
Bewusst gelassen: Plural bei Weißer Rettich, „Salat – Mischung“, „oder“-Essige R014/R022/R025/R049.

**Achtung Buch 1:** Ein `refresh` über ganz Buch 1 würde ~68 Rezepte ändern, teils schlechter
(z. B. „½ Pckg. Vanillezucker“ -> Lebensmittel „Pckg“). Nur mit `--only` und `--dry-run`
vorher, nie ungeprüft komplett.

**Nächstes Buch:** Checkliste `docs/ablauf.md`, Abschnitt „Kurzablauf für ein neues Buch“
(Beispielimport 10-20 Rezepte -> `review-foods`/`pruefung.html` -> `--apply` mit `refresh` ->
Rest mit `--batch-size 25`). Vorher vom Nutzer: Albumname, Portionen des Buchs, OK fürs
OpenAI-Guthaben. Lehren aus Phase 3 und Begründung: `docs/strategie.md`, Phase 4. Wer mit wem
spricht (intern/extern): `docs/architektur.md`.

Wichtig: Rezeptzeilen nur über `line_fixes.csv` + `refresh` korrigieren, nie von Hand in Mealie
und nicht per Rückbau + Neuimport. Nach neuer Einheit `refresh --neu-fragen`. Plural als Name
bei Mengenwaren ist Regel (`docs/zutaten-regeln.md`).

### Arbeitsweise mit dem Nutzer

- Destruktive Schritte in Mealie nur nach Freigabeliste und mit Backup (Nutzer macht
  Backup der Mealie-Instanz); vorher genau ansagen, was passiert, und sich daran halten.
- Teilmengen eines Laufs heißen „Batch“, „Portionen“ nur für Rezept-Portionen.
- Bei längeren Jobs die geschätzte Endzeit als Uhrzeit nennen.
- Immer anzeigen, welche Ressource gerade aktiv ist (Nutzerwunsch): Statuszeile in Claude Code
  (`scripts/statusline.py`: globale Statuszeile des Nutzers + Segment aus `data/activity.json`; 🌐 OpenAI / 🌐 OpenAI über Mealie /
  🏠 Mealie / 🏠 Immich / 🏠 lokal) und in jeder Nachricht über laufende Jobs nennen.
- OpenAI-Guthaben kann nur der Nutzer sehen: vor großen Läufen nachfragen.

### Offen / später

- Perspektivkorrektur schräg fotografierter Fotos (R004 im Testlauf wirkt leicht oval); ein
  Versuch mit geraden Kanten scheiterte an gewölbten Seiten.
- Zuschnitt aus Originalen statt Vorschaubildern (bräuchte Immich-Recht `asset.download`).
- Kantensuche im Zuschnitt beschleunigen (ca. 785.000 `median`-Aufrufe pro Foto); lohnt erst bei
  vielen Büchern.
- Infokästen aus dem Buch kommen als Notiz ohne Überschrift (ggf. „Aus dem Buch“).
- Dubletten auf der Prüfseite als „schon in Mealie“ anzeigen (bisher nur im `--dry-run`).
- Stammdaten: 79 kaputte Lebensmittel stecken noch in nicht freigegebenen alten Zeilen; 33
  englische/ungewöhnliche Einträge geblieben.
- Pluralnamen: vor Phase 2b galt „nur die ~15 aus den neuen Rezepten“; mit Phase 2b sind alle
  vom Nutzer freigegebenen Korrekturen (~2800 Zeilen in `name_fixes.csv`) angewendet.
