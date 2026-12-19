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
- Korrekturen nur über Dateien, nie von Hand in Mealie und nicht per Rückbau + Neuimport:
  Rezeptzeilen über `line_fixes.csv` + `refresh` (nach neuer Einheit `refresh --neu-fragen`);
  Notizen, Portionen, Foto, Buchdaten über `recipes.csv` bzw. `descriptions.csv` + `sync`.
  Plural als Name bei Mengenwaren ist Regel (`docs/zutaten-regeln.md`).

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

## Stand (19.12.2026) - hier weitermachen

Phasen 1-3 erledigt, **Phase 4 (weitere Bücher)** läuft; Verlauf und Lehren: `docs/strategie.md`,
Phase 4. Alle sechs Bücher sind fertig und freigegeben (ohne `ungeprüft`, ohne `Batch N`), mit
Kapitel-Tags, `Autor: …` (Buch 1-4 Stevan Paul, Buch 5/6 Yotam Ottolenghi) und gedrucktem
Einleitungstext als Beschreibung.

| Buch (Album) | Ordner `data/…` | Portionen | Rezepte, `skip` | bewusst gelassen |
| --- | --- | --- | --- | --- |
| Kochbuch Schneller Teller | `kochbuch-schneller-teller` | 2 | 190, R126; 10 Web-Dubletten durch Buchfassung ersetzt (`dublette`) | „oder“-Essige R152/R165, „kleine“ beim Staudensellerie |
| Kochbuch Japanische Küche | `kochbuch-japanische-kueche` | 2 (R004/R026/R045: 4 laut Notiz) | 60, R001 R002 R031 R052 | „Salat – Mischung“, „oder“-Essige R014/R022/R025/R049 |
| Kochbuch Meine Grüne Japanische Küche | `kochbuch-meine-gruene-japanische-kueche` | 2 (gedruckte Angabe hat Vorrang) | 80 + Shabu Shabu/Sukiyaki an Buch 2 ergänzt, R005 R022 R042 | R020 „1 Teelöffelspitze“, R056 Druckfehler „Shitake“ |
| Kochbuch Simple & Clever Cooking | `kochbuch-simple-clever-cooking` | 2 (gedruckt 4/6 hat Vorrang; R094/R098: 2, R100 Pizza: 4) | 116, R099 (Pizza als ein Rezept R100) | „Text verloren“ R089/R111/R117, Fehlalarm „Plural zweifelhaft“ R013/R014 |
| Kochbuch Simple Ottolenghi | `kochbuch-simple-ottolenghi` | 4 (gedruckt bei jedem Rezept, hat Vorrang) | 138, R004 R099 R102 | Fehlalarm „Spanne fehlt“ R058/R110, R121 „geräuchert“ als Hinweis |
| Ottolenghi Comfort | `ottolenghi-comfort` | 4 (gedruckt hat Vorrang; Spannen: kleinere Zahl; 10× „Ergibt …“ statt Portionen) | 116, kein `skip` | Fehlalarm „Plural zweifelhaft“ Senfsamen, R079 Rinderhack, R095 Menge im Hinweis |

Korrekturen stecken in `data/<buch>/line_fixes.csv`, `recipes.csv`, `descriptions.csv`; Sicherungen
(`*-backup.json`) liegen im jeweiligen Ordner.

**Fotos in Immich:** Buch 1-3 gelöscht (02.12.2026), Buch 4-6 gelöscht (19.12.2026, vorher
Vorschaubilder vollständig, Sicherung geprüft); `fetch` geht für diese Bücher nicht mehr, die
Vorschaubilder liegen lokal in `data/` (`mise run backup-data`). Fehlt etwas, fotografiert der
Nutzer die Seite neu. Künftige Bücher: Löschreihenfolge in `docs/ablauf.md`, nur auf Wunsch.

**Handarbeit in Buch 4** (bei erneutem `group` beachten): Bildanalysen P011/P015/P028/P044 von
Hand (Original in `analysis-backup/`); in `recipes.csv` Fotos R037-R040, R093/R094, Teller auf
Doppelseiten-Fotos R047-R063, Randspalte R005-R008. Bewusst nicht fotografiert: S. 42/43, 46/47,
58-75, 154/155, 167, 210/211.

**Handarbeit in Buch 5:** `rotate.csv` (P200-P273); Teller in den Analysen P067/P093 (Original in
`analysis-backup/`); in `recipes.csv` R036 R038 R039 R049 R081 R031 und Spalte `number` geleert
(rundes „10“-Symbol). Zutatenlisten R041 R074 R088 R098 R100 R116 R124 R135 R138 selbst gelesen
(`zutatenlisten/`). Einheit „Knoblauchzehen“ (vom Parser
angelegt) nach Neuzerlegen von 12 Rezepten entfernt.

**Handarbeit in Buch 6:** in `recipes.csv` Fotos R005 R006 R007 R010 R018 R019 R021 R026 R030/R031
(P062 Teller 1/2) R058 R074 R079 R086 R087 R089 R093 R096 R097 R099 R108 R112, Notizen/Bewertung
R025 R026 R058 R086 R087 (Post-its wanderten mit falschen Fotos); `yields.csv`, 13 Personen-Spannen.
Zeilen in `line_fixes.csv` (u. a. Kardamom-/Vanillemark, Zesten, Nester); R093 per `zutaten-lesen`.
Sicherung vor der Seitenzahl-Korrektur: `vor-seitenzahl-fix/`.

**Weiter mit:** nächstes Buch - Skill `neues-buch` (`.claude/skills/`; Ablauf, Haltepunkte),
Prüfseite mit Skill `pruefseite`. Vorher vom Nutzer: Albumname, Portionen, OK fürs
OpenAI-Guthaben, Besonderheiten des Layouts.

**Offen (Code):**

- Fotohinweis (`photo_reference`) findet nur Bildseiten vom Typ `dish_photo`; Fotos auf Folgeseiten
  (Buch 5: P067, P093) und deren Teller fehlen dann (`dishes` leer) - von Hand nachgetragen.
- Fotos auf der Fortsetzungsseite eines Rezepts (Seitentyp `continuation`, Buch 6: P011, P166, P196, P202)
  bleiben unbeachtet - von Hand in `recipes.csv` gesetzt.
- Bildverweise im Einleitungstext („siehe S. 95“) übersieht `analyze` oft; `descriptions` liest
  sie mit, `group` nutzt sie noch nicht (Buch 6: zwei vertauschte Paare).
- Runde Symbole unter dem Titel (Buch 5: „10“) liest das Bildmodell als Rezeptnummer.

- **Prüfseiten überarbeiten - läuft** (Zielbild mit dem Nutzer abgestimmt 19.12.2026): nur die vier
  Buchseiten `review.html`, `notizen.html`, `pruefung.html`, `beschreibungen.html` bekommen
  gemeinsame Bausteine; Aussehen Variante B (große Karten wie `review.html`: Statuskasten,
  Entscheidungskarten mit vorausgewählter Empfehlung und großen Fotos, gestrichelte Beispiele, Rest
  eingeklappt, feste Leiste unten mit Stand und „Fertig – Freigabe herunterladen“); Rückweg überall
  Download `<seite>-freigabe.csv` + ein Befehl `freigabe "<album>" <datei>`. Schritte (je ein
  Commit, Seiten mit echten Daten im Scratchpad erzeugen, per Screenshot prüfen, dem Nutzer im
  Browser öffnen): 1. Bausteine `pruefseite.py` + Befehl `freigabe`, 2. `review.html`,
  3. `pruefung.html` (Format `freigabe.csv` bleibt), 4. `notizen.html` mit Klick-Entscheidungen
  (Portionen, Lesevorschlag; Fehlalarm beim Buch-Standard beheben), 5. `beschreibungen.html` (oben
  nur auffällige Texte mit Vorschlag), 6. `zutaten.html` entfällt (`audit` nur noch `audit.json` +
  Konsole), `data/stammdaten/merge-review.html` löschen, Doku/Skills anpassen. Stammdaten-Seiten
  bleiben, wie sie sind.
- Ein `refresh` über Buch 1 hätte ~68 Rezepte geändert, teils schlechter („½ Pckg.
  Vanillezucker“ -> Lebensmittel „Pckg“) - Zerlegung bei neuen Büchern im Blick behalten.
- Zwei Fotoseiten hintereinander (Buch 2, R036/R037) ordnet `group.py` falsch zu. Buch 6: Muster
  „zwei Rezeptseiten, dann zwei Fotoseiten“ - ein Foto bleibt liegen, eins wird doppelt oder
  dem Nachbarn vergeben (R021, R026, R058, R086/R087, R099, R112, R006/R007, R097); Post-its auf
  dem Foto wandern mit. Nach `group` unbenutzte Fotoseiten und doppelte Fotos prüfen.
- Rezeptseite mit kleinem Schrittfoto (`recipe_with_photo`) bekommt dieses statt des
  ganzseitigen Fotos auf der Nachbarseite (Buch 6: R074, R089, R097) - Nutzer will das große.
- `notizen.html` kennt den Buch-Standard nicht (Fehlalarm bei „2 Personen“).
- Neu aufgenommene Seiten mittendrin verschieben die Rezept-IDs; dann gleicht `group` den
  Vorschlag nicht ab (`--vorschlag-uebernehmen` nur ohne Verschiebung) - von Hand abgleichen.

**Später:**

- Perspektivkorrektur schräg fotografierter Fotos (ein Versuch mit geraden Kanten scheiterte an
  gewölbten Seiten).
- Zuschnitt aus Originalen statt Vorschaubildern (bräuchte Immich-Recht `asset.download`).
- Kantensuche im Zuschnitt beschleunigen (ca. 785.000 `median`-Aufrufe pro Foto).
- Infokästen aus dem Buch kommen als Notiz ohne Überschrift (ggf. „Aus dem Buch“).
- Dubletten auf der Prüfseite als „schon in Mealie“ anzeigen (bisher nur im `--dry-run`).
- Stammdaten: 79 kaputte Lebensmittel stecken noch in nicht freigegebenen alten Zeilen; 33
  englische/ungewöhnliche Einträge geblieben.

## Arbeitsweise mit dem Nutzer

- Destruktive Schritte in Mealie nur nach Freigabeliste und mit Backup (der Nutzer sichert die
  Mealie-Instanz selbst); vorher genau ansagen, was passiert, und sich daran halten.
- Teilmengen eines Laufs heißen „Batch“, „Portionen“ nur für Rezept-Portionen.
- Bei längeren Jobs die geschätzte Endzeit als Uhrzeit nennen.
- Immer nennen, welche Ressource gerade arbeitet (🌐 OpenAI / 🌐 OpenAI über Mealie / 🏠 Mealie /
  🏠 Immich / 🏠 lokal), auch in jeder Nachricht über laufende Jobs; die Statuszeile zeigt es
  ebenfalls (`docs/architektur.md`, „Live-Anzeige“).
- OpenAI-Guthaben kann nur der Nutzer sehen: vor großen Läufen nachfragen.
- Das Repo ist öffentlich: keine persönlichen Angaben, Namen privater Repos, lokalen Pfade oder
  Details der Heim-Infrastruktur in Dateien oder Commit-Nachrichten.
