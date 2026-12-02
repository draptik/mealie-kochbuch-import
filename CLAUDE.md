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

## Stand (2026-12-02) - hier weitermachen

**Plan** (`docs/strategie.md`, Abschnitt Vorgehen): Phase 1 Testlauf -> Phase 2 Rückbau ->
Phase 2b Stammdaten aufräumen -> Phase 3 erstes ganzes Buch -> **Phase 4 weitere Bücher**.
Phasen 1, 2, 2b, 3 erledigt; Werkzeuge für Phase 4 gebaut (29.11.2026).

**Phase 3 (fertig):** Album `Kochbuch Schneller Teller`, Ordner
`data/kochbuch-schneller-teller/`, `--portionen 2`. 190 Rezepte importiert und nachbearbeitet
(R001–R191, R126 `skip`; 7 Dubletten nur ergänzt; Schlagwort `Batch 1`–`Batch 8`). Bewusst
gelassene Audit-Funde: „oder“-Essige R152/R165 (Nutzer behält sie als Lebensmittel), „kleine“
beim Staudensellerie. R172-Druckfehler steht in `line_fixes.csv`; R185 „roter Apfel“ -> Apfel
über `food_aliases.csv`.

**Phase 4, Buch 2 (fertig):** Album `Kochbuch Japanische Küche`, Ordner
`data/kochbuch-japanische-kueche/`, `--portionen 2` (R004/R026/R045: 4 laut Notiz). 60 Rezepte
(Batch 0–2), `skip`: R001, R002, R031, R052. Korrekturen in `line_fixes.csv` (lokal); Notizen
R004/R008/R043/R045/R046 und Fotos R036/R037 von Hand nach Nutzerangabe korrigiert (auch in
`recipes.csv`). Bewusst gelassen: „Salat – Mischung“, „oder“-Essige
R014/R022/R025/R049.

**Beide Bücher abgeschlossen (30.11.2026):** Nutzer hat stichprobenartig geprüft; `ungeprüft`
bei allen 243 importierten Rezepten entfernt (Tags vorher in `data/<buch>/ungeprueft-backup.json`).
Folge: `refresh` und `rollback` (ohne `--force`) lassen diese Rezepte jetzt in Ruhe.
Seit 30.11.: Notizen gleicher Überschrift werden beim Import zu einer Notiz zusammengefasst.

**Neu für Buch 3 (30.11.2026, Lehren aus Buch 2):** `group` schreibt zusätzlich `notizen.html`
(Notizen neben dem Zettel-Foto, Hinweise auf typische Lesefehler und Portionen aus Notizen) -
in Schritt 2 mit dem Nutzer durchgehen, Korrekturen vor dem Import in `recipes.csv`. Nach dem
Import korrigierte Notizen/Portionen/Fotos nur über `recipes.csv` + `sync` nachtragen (keine
Einmal-Skripte mehr), siehe `docs/ablauf.md` Abschnitt 6. Erster echter `sync`-Lauf: R021,
R022, R029, R030 (Fotoseite in der Quelle ergänzt), Buch 2 passt danach vollständig.

**Phase 4, Buch 3 (importiert 02.12.2026):** Album `Kochbuch Meine Grüne Japanische Küche`,
Ordner `data/kochbuch-meine-gruene-japanische-kueche/`, `--portionen 2` (gedruckte Angabe hat
Vorrang). 80 Rezepte (Batch 0–3) + Shabu Shabu/Sukiyaki als Dubletten ergänzt; `skip`: R005,
R022, R042. Pluralform „Weißer Rettich“ auf Nutzerwunsch korrigiert (02.12., `name_fixes.csv`:
zeigt jetzt „300 Gramm Weißer Rettich“). Bewusst gelassen: R020 „1
Teelöffelspitze“ im Hinweis, R056 Druckfehler „Shitake“. **Abgeschlossen 02.12.2026:** Stichprobe
passt, `ungeprüft` mit `freigeben` entfernt (Tags in `ungeprueft-backup.json`). Danach bei allen
drei Büchern die Tags `Batch N` entfernt und gelöscht (`freigeben`, nach Mealie-Backup).

**Neu seit 01.12.2026 (alle drei Bücher nachgetragen):** Tags `Kapitel: …` (`chapters.csv`) und
`Autor: Stevan Paul` (`authors.txt`); Beschreibung = gedruckter Einleitungstext
(`descriptions`, `descriptions.csv`, `sync --nur-buchdaten`), siehe `docs/ablauf.md`. Prüfseite
`pruefung.html` mit Claudes vorausgewählten Empfehlungen (`finding_hints.csv`,
`food_hints.csv`) - der Nutzer will fertige Empfehlungen statt offener Fragen; Ersatzzeilen
vorher im Probelauf testen. Gelesene Einleitungen haben Lesefehler (bei Buch 1 öfter als
Mealies KI): Wortunterschiede immer gegen das Seitenfoto prüfen.

**Dubletten Buch 1 (02.12.2026):** Nutzer will die Buchfassung statt der Web-Fassung (Effilee).
R170, R015, R178 (übersehene Dubletten) mit `dublette` ersetzt (Web gelöscht, Sicherung
`dubletten-backup.json`). Die 7 früher nur ergänzten (R006, R012, R067, R099, R138, R182, R188)
sind als Buchfassung neu angelegt (`ungeprüft`, Einleitung und 2 Portionen gesetzt) - **offen:
Nutzer prüft, dann je `dublette "Kochbuch Schneller Teller" <R> <web-slug>` (Schritt 2) nach
Mealie-Backup, danach `freigeben`.** Web-Slugs = alter `merged`-Eintrag (in
`dubletten-backup`/Probelauf sichtbar; aktuell gleich dem Namen ohne „-1“). Web-Bild wird Hauptbild (Nutzer),
bei den 3 schon nachgetragen. Shabu Shabu/Sukiyaki (Buch 3 an Buch 2 ergänzt) nicht angefasst.

**Weiter mit:** Dubletten oben abschließen, dann nächstes Buch (unten). Vom Nutzer: Albumname, Portionen, OK fürs Guthaben.

**Offen (Code):** Ein `refresh` über Buch 1 hätte ~68 Rezepte geändert, teils schlechter
(z. B. „½ Pckg. Vanillezucker“ -> Lebensmittel „Pckg“) - Zerlegung bei neuen Büchern im Blick
behalten. Zwei Fotoseiten hintereinander (R036/R037) ordnet `group.py` falsch zu.
`notizen.html` kennt den Buch-Standard nicht (Fehlalarm bei „2 Personen“). Bild-Backup von
`sync --foto` (`Mealie.image_bytes`) ist gegen das echte Mealie noch ungetestet - beim ersten
Einsatz prüfen. Werden nach dem Fotografieren Seiten neu aufgenommen, übernimmt `group` sie nicht
in eine vorhandene `recipes.csv` (nur `recipes.suggested.csv`) - von Hand abgleichen.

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
