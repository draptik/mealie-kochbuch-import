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

- Commits: siehe "Commit-Nachrichten" unten; Ablauf im Skill `commit` (aufteilen, Typ, Nachricht vorher prüfen).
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

Phasen 1-3 erledigt, **Phase 4 (weitere Bücher)** läuft; Verlauf und Lehren: `docs/strategie.md`,
Phase 4. Alle drei Bücher sind fertig und freigegeben (ohne `ungeprüft`, ohne `Batch N`), mit
Kapitel-Tags, `Autor: Stevan Paul` und gedrucktem Einleitungstext als Beschreibung.

| Buch (Album) | Ordner `data/…` | Portionen | Rezepte, `skip` | bewusst gelassen |
| --- | --- | --- | --- | --- |
| Kochbuch Schneller Teller | `kochbuch-schneller-teller` | 2 | 190, R126; 10 Web-Dubletten durch Buchfassung ersetzt (`dublette`) | „oder“-Essige R152/R165, „kleine“ beim Staudensellerie |
| Kochbuch Japanische Küche | `kochbuch-japanische-kueche` | 2 (R004/R026/R045: 4 laut Notiz) | 60, R001 R002 R031 R052 | „Salat – Mischung“, „oder“-Essige R014/R022/R025/R049 |
| Kochbuch Meine Grüne Japanische Küche | `kochbuch-meine-gruene-japanische-kueche` | 2 (gedruckte Angabe hat Vorrang) | 80 + Shabu Shabu/Sukiyaki an Buch 2 ergänzt, R005 R022 R042 | R020 „1 Teelöffelspitze“, R056 Druckfehler „Shitake“ |

Korrekturen stecken in `data/<buch>/line_fixes.csv`, `recipes.csv`, `descriptions.csv`; Sicherungen
(`*-backup.json`) liegen im jeweiligen Ordner.

**Fotos der drei Bücher in Immich gelöscht** (02.12.2026, Alben weg): `fetch`
geht für diese Bücher nicht mehr; lokal bleiben die Vorschaubilder in `data/` (restic-Sicherung,
`mise run backup-data`). Fehlt etwas, fotografiert der Nutzer die Seite neu (Bücher vorhanden).

**Buch 4 in Arbeit:** „Kochbuch Simple & Clever Cooking“ (`kochbuch-simple-clever-cooking`, 2 Portionen,
Autor Stevan Paul). Schritte 1-2 erledigt (03.12.2026: review.html mit Empfehlungen freigegeben,
Notizen geprüft - gedruckte Zierschrift wie „Kiss the Cook“, „ALL IN“ ist keine Notiz), Schritt 3
(`check-units`) ohne Befund, Schritt 4 (Probelauf) erledigt: 116 Rezepte, 16 mit gedruckter
Portionsangabe; 2 „mögliche Dubletten“ sind Fehlalarm (R020 Wok-Spargel ≠ Beef-Wok, R059
Kräuterseitlinge ≠ Web-Fassung mit Paste) - nicht ersetzen. `pruefung.html` nach neuem Muster
umgebaut (03.12.2026). Schritte 5-8 erledigt: Batch 0 (16 Rezepte: R006 R020 R037 R039 R050
R058 R059 R075 R082 R091 R094 R100 R107 R112 R115 R116), Freigabe übernommen, 0 Funde; „Pkg.“ als
Kilogramm im Code behoben. Schritte 9-11 erledigt: Batch 1-4 (R001-R117) importiert, Funde und
neue Lebensmittel mit Empfehlungen übernommen (R102 „Belag“ und R034 direkt in `line_fixes.csv`,
„Spritzer“ wieder aus `approved_foods.csv`). Bewusst gelassen: „Text verloren“ bei R089 (Jalapeños),
R111 (Gewürzliste im Text), R117; R013/R014 „Plural zweifelhaft“ ist Fehlalarm. „Frisée“ neu,
vorhandenes „Frisèes“ später zusammenführen. Weiter: Schritt 12 (Stichprobe des Nutzers, `freigeben`). Bildanalysen P011/P015/P028/P044 von Hand korrigiert (Original in
`analysis-backup/`). Neues Layout: Sammelseiten mit nummerierten Kurzrezepten, Bildseite
mit nummerierten Tellern (Spalten `number`/`dish` in `recipes.csv`), Randspalten als Notiz. Von Hand
in `recipes.csv`: Fotos R037-R040, R093/R094, Teller auf Doppelseiten-Fotos (R047-R063), Pizza als
ein Rezept R100 (R099 skip), Randspalte Kartoffeln R005-R008, Seiten R044-R049 und R058-R060.
Bewusst nicht fotografiert (keine Rezepte zum Import): S. 42/43, 46/47, 58-75, 154/155, 167, 210/211.

**Weiter mit:** nächstes Buch - Skill `neues-buch` (`.claude/skills/`; Ablauf, Haltepunkte),
Prüfseite mit Skill `pruefseite`. Vorher vom Nutzer: Albumname, Portionen, OK fürs
OpenAI-Guthaben. Wer mit wem spricht (intern/extern): `docs/architektur.md`.

**Offen (Code):**

- **WICHTIG - Konzept der Prüf-/Review-Seiten überarbeiten** (Nutzerwunsch 03.12.2026, eigene
  Sitzung, vor den nächsten Büchern): Die Seiten werden mit jedem Buch wichtiger. Heute sind es sieben
  einzeln gewachsene Seiten mit je eigenem Stil, Skript, Download und Übernahme-Befehl
  (`review.html`, `notizen.html`, `pruefung.html`, `beschreibungen.html`, `zutaten.html`,
  `reparse-review.html`, `merge-review.html`). Am 03.12. wurden nur `review`, `notizen` und `pruefung`
  auf das Muster „oben nur Entscheidungen mit vorausgewählter Empfehlung, wenige Beispiele, Rest
  eingeklappt“ umgestellt, die übrigen sind noch unübersichtlich. Ziel: ein gemeinsames Konzept
  (Bausteine für Status, Entscheidungskarte, Beispiel, Download/Übernahme), alle Seiten danach,
  vorher mit dem Nutzer Zielbild und Varianten abstimmen.
- Dubletten-Prüfung (seit 02.12.2026: Import legt immer die Buchfassung an, Prüfung nach Titel
  und Lebensmitteln): im Probelauf von Buch 4 (03.12.2026) 2 Titel-Treffer, beide Fehlalarm
  (kurzer Buchtitel ist Teil eines längeren Web-Titels) - nach dem echten Import erneut ansehen.
- Ein `refresh` über Buch 1 hätte ~68 Rezepte geändert, teils schlechter („½ Pckg.
  Vanillezucker“ -> Lebensmittel „Pckg“) - Zerlegung bei neuen Büchern im Blick behalten.
- Zwei Fotoseiten hintereinander (Buch 2, R036/R037) ordnet `group.py` falsch zu.
- `notizen.html` kennt den Buch-Standard nicht (Fehlalarm bei „2 Personen“).
- Nach dem Fotografieren neu aufgenommene Seiten übernimmt `group` nicht in eine vorhandene
  `recipes.csv` (nur `recipes.suggested.csv`) - von Hand abgleichen.

Wichtig: Rezeptzeilen nur über `line_fixes.csv` + `refresh` korrigieren, nie von Hand in Mealie
und nicht per Rückbau + Neuimport; Notizen, Portionen, Foto, Buchdaten über `recipes.csv` bzw.
`descriptions.csv` + `sync`. Nach neuer Einheit `refresh --neu-fragen`. Plural als Name bei
Mengenwaren ist Regel (`docs/zutaten-regeln.md`).

### Arbeitsweise mit dem Nutzer

- Destruktive Schritte in Mealie nur nach Freigabeliste und mit Backup (Nutzer macht
  Backup der Mealie-Instanz); vorher genau ansagen, was passiert, und sich daran halten.
- Teilmengen eines Laufs heißen „Batch“, „Portionen“ nur für Rezept-Portionen.
- Bei längeren Jobs die geschätzte Endzeit als Uhrzeit nennen.
- Immer anzeigen, welche Ressource gerade aktiv ist (Nutzerwunsch): Statuszeile in Claude Code
  (`scripts/statusline.py`: globale Statuszeile des Nutzers + Segment aus `data/activity.json`; 🌐 OpenAI / 🌐 OpenAI über Mealie /
  🏠 Mealie / 🏠 Immich / 🏠 lokal, dahinter OpenAI-Kosten des Tages) und in jeder Nachricht über laufende Jobs nennen.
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
