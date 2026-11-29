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

## Stand (2026-11-28) - hier weitermachen

**Plan** (`docs/strategie.md`, Abschnitt Vorgehen): Phase 1 Testlauf -> Phase 2 Rückbau ->
Phase 2b Stammdaten aufräumen -> **Phase 3 erstes ganzes Buch (läuft)** -> Phase 4 weitere
Bücher. Phasen 1, 2, 2b sind erledigt (28.11.2026).

Phase 3: Album `Kochbuch Schneller Teller` (421 Fotos inkl. Nachaufnahmen), Ordner
`data/kochbuch-schneller-teller/`, `--portionen 2`, Tag `Buch: Kochbuch Schneller Teller`.
`recipes.csv` steht: 190 Rezepte (R126 `skip`, Dublette von R191), 7 Dubletten bestehender
Mealie-Rezepte (werden nur ergänzt), 5 Fotos von Hand zugeordnet (R034, R036, R070, R167,
R189). Import in Batches von 25 (`--limit 25`); nach jedem Batch `zutaten.html` und neue
Lebensmittel mit dem Nutzer durchgehen, Funde an der Ursache beheben (Test dazu).
**Stand 29.11.2026, 03:50:** Buch komplett importiert und nachbearbeitet (Batches 1–8,
R001–R191, Schlagwort `Batch N`). Von Hand in Mealie gesetzt (bei erneutem Anlegen wiederholen):
R172 „150 Kohlrabi“/„150 dicke Möhren“ -> 150 g (Druckfehler im Buch), R185 roter Apfel -> Apfel
(„rot“). Werkzeuge für Phase 4 gebaut (`refresh`, `line_fixes.csv` - R172 steht drin -,
Parser-Zwischenspeicher, `import --batch-size`, `check-units`); `check-units --apply` ausgeführt
(ohne Würfel und Päckchen - Nutzerentscheidung: Nebenwirkung bzw. Dublette von „Pck“). Nächster Schritt: Nutzer prüft stichprobenartig und
entfernt `ungeprüft`; dann Phase 4 (`docs/strategie.md`). Plural als Name bei Mengenwaren ist Regel (`docs/zutaten-regeln.md`).

### Arbeitsweise mit dem Nutzer

- Destruktive Schritte in Mealie nur nach Freigabeliste und mit Backup (Nutzer macht
  Backup der Mealie-Instanz); vorher genau ansagen, was passiert, und sich daran halten.
- Teilmengen eines Laufs heißen „Batch“, „Portionen“ nur für Rezept-Portionen.
- Bei längeren Jobs die geschätzte Endzeit als Uhrzeit nennen.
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
