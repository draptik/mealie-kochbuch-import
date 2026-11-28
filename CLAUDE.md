# mealie-kochbuch-import

Massenimport abfotografierter Kochbücher aus Immich nach Mealie. Warum und wie:
`docs/strategie.md`. Bedienung: `README.md`.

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

**Plan** (Details: `docs/strategie.md`, Abschnitt Vorgehen): Phase 1 Testlauf `Kochbuch-Test`
abnehmen -> Phase 2 Testlauf komplett zurückrollen -> Phase 2b Stammdaten (Lebensmittel,
Einheiten, Plural) aufräumen -> Phase 3 erstes ganzes Buch (ca. 400 Seiten)
in Portionen importieren -> Phase 4 weitere Bücher. **Wir sind in Phase 2b.**

Phase 1 (Testlauf `Kochbuch-Test`) vom Nutzer abgenommen am 28.11.2026, Phase 2 erledigt:
`rollback --force`, Mealie exakt im Ausgangszustand (158 Rezepte, 363 Tags, 3276 Lebensmittel,
54 Einheiten). Die `fix-names`-Korrekturen sind geblieben (Nutzerentscheidung), Sicherung in
`data/name-fixes-backup.json`.

Phase 2b läuft: `review-names` (`stammdaten.py`) liest alle Lebensmittel/Einheiten mit
Verwendung und Beispielzeilen, das Modell schlägt Korrekturen vor (Antworten gecacht in
`data/stammdaten/answers/`), Prüfseite `data/stammdaten/review.html`; der Nutzer lädt die
Freigabe als CSV herunter -> `fix-names --add <csv>`. Konflikte (Name existiert schon),
kaputte Einträge und gleichnamige Gruppen sind dort nur gelistet: Zusammenführen ist der
nächste Schritt, erst mit frischem Mealie-Backup.

### Was fertig ist

- Pipeline: `albums` / `fetch` / `analyze` / `group` / `import` / `rollback`, alles über
  `mise run kochbuch -- ...`. Pilot `Kochbuch-Test` (44 Fotos, S. 28-73): 22 Rezepte, alle Fotos
  richtig zugeordnet. Bisher ca. 5-10 Cent OpenAI für Analysen + Testimporte.
- `analyze` (Bildmodell, `vision.py`): Seitentyp, Seitenzahl, Titel, Zutaten, handschriftliche
  Notizen, Rahmen von Gericht und gedrucktem Foto, gedruckte Portionen (`servings`),
  Lesbarkeit (`text_legible`). Analysen ohne aktuelle Felder werden automatisch neu erstellt.
- `group`: Rezepte + Foto-Zuordnung, erschlossene Seitenzahlen der Bildseiten (nur echte Lücken
  werden gemeldet, hier S. 34-35), Notizen nachgelesen und nach Art getrennt
  (Bewertung/Zutaten/Zubereitung/Notiz), Zuschnitt nach `crops/`, unscharfe Textseiten ->
  Rezept orange markiert.
- Zuschnitt (`crop.py`, seit 2026-11-28): Fotokante über die ganze Fotohöhe verfolgt (scharfe
  gedruckte Kante, auch vor verschattetem Papier am Falz), robuste, fast gerade Linie pro Seite,
  Zuschnitt bleibt über seine ganze Länge innerhalb. Kante schlägt den (oft zu großen)
  Gerichtsrahmen des Modells bis MAX_CUT 15 %. **Immer 4:3** (Nutzerentscheidung: lieber Gericht
  oben/unten kürzen als Hochformat, das Mealie selbst mittig zuschnitte). Post-its nur außerhalb
  des Gerichts und innerhalb der Fotokante. Weißabgleich am Papier + leicht tieferer Schwarzpunkt.
  Prüfen: Kontaktbogen mit eingezeichneten Kanten, Randstreifen mit verstärktem Kontrast.
- Post-its des Nutzers: Bewertung nur Smiley oder Grumpy, bei zwei Meinungen je ein Gesicht mit
  Initialen/Namen -> Tag `lecker` / `nicht unser Geschmack` / `umstritten`.
- `import` (`importer.py`, `mealie.py`): `recipes.csv` als Eingabe (Korrekturen gewinnen,
  `status=skip` lässt aus). KI-Import aus den Textseiten (`createNewOrganizers=false`), Zuschnitt
  als Bild, Tags `Buch: <album>` + `ungeprüft` + Bewertung, Notizen „Quelle“ + Post-its,
  Portionen `recipes.csv` > gedruckt > `--portionen` (Kochbuch-Test: 2), keine Zeitangaben.
  Abkürzungen im Titel korrigiert („Blt“ -> „BLT“). Am Ende listet der Import neu angelegte
  Lebensmittel/Einheiten zur Freigabe.
- Zutaten: Mealies Parser (`openai`), danach eigene Reparaturen in `structured_ingredients`:
  unscharfe Treffer verworfen (`_names_food`), Beiwörter abgetrennt (`split_descriptors`:
  „superfrische Eier“ -> Eier + Hinweis; „getrocknete Tomaten“ bleibt), „etwas Öl“ -> Öl,
  Einheit statt Lebensmittel („1 Lorbeerblatt“), Einheit im Namen („Scheibe ... Kochschinken“),
  „Salz, Pfeffer“ aufgeteilt, Plural -> vorhandener Singular, Nachschlagen ohne Bindestriche
  („Dijon-Senf“ = „Dijonsenf“). Lebensmittel/Einheiten werden einmal komplett geladen (Suche
  liefert nur die ersten Treffer).
- Dubletten (z. B. Effilee-Webimporte R006, R012): nur Buch-Tag, Bewertung und Notizen ergänzt,
  Bild/Zutaten/Text bleiben, kein `ungeprüft`.
- **Rollback muss immer exakt den Zustand vor dem Import herstellen**, auch bei Dubletten
  (Nutzeranforderung). `baseline.json` (IDs aller Rezepte/Tags/Lebensmittel/Einheiten vor dem
  ersten Import), Schnappschuss jedes ergänzten Rezepts *vor* der Änderung, Vollvergleich danach
  (`importer.comparable`), angelegte Tags/Lebensmittel/Einheiten nur gelöscht, wenn unbenutzt.
  Mealie vergibt bei jedem PATCH neue Schritt-IDs und `dateUpdated` - nicht vermeidbar, vom
  Vergleich ausgenommen. Mehrfach echt getestet, zuletzt mit 6 Rezepten.

### Zutaten-Regeln (seit 2026-11-28, alle im echten Lauf bestätigt)

- Zweite Zutat im Parser-Hinweis („Salz“ + „Pfeffer“, „und getrockneter Majoran“) -> eigene
  Zeile, wenn jeder Teil ein vorhandenes Lebensmittel ist und keine Zahl/kein „oder“ vorkommt.
- „oder …“-Alternativen, die der Parser verschluckt, kommen in den Hinweis; Spannen („1–2“):
  kleinere Zahl als Menge, Spanne in den Hinweis; „Stück“ statt Mealies „Stückchen“.
- Beiwörter nicht doppelt (Wortstamm-Vergleich); Zubereitung (gerieben, gehackt, gewürfelt,
  geschält) ist Beiwort, „getrocknet“ bewusst **nicht** (Nutzer: getrocknete Tomaten und süßer Senf
  sind eigene Lebensmittel, nie auf das Grundlebensmittel abbilden). „optional“/„nach
  Geschmack“/„nach Belieben“ -> Hinweis.
- `src/kochbuch_import/food_aliases.csv`: vom Nutzer freigegebene Zuordnungen neuer Namen zu
  vorhandenen Lebensmitteln (Gruyère-Käse -> Gruyère usw.); name = food heißt eigenes
  Lebensmittel (süßer Senf), auch wenn der Parser Senf + „süßer“ liefert. Lieber hier als
  Aliase in Mealie (Mealie bleibt unverändert, Rollback unberührt).
- Allgemeine Abschnittstitel der Mealie-KI („Zutaten“, „Zubereitung“) werden entfernt, Mealie
  zeigt sie ohnehin als Überschrift; echte Abschnitte („Teig“) bleiben. Worcestersauce Dresdner
  Art -> Worcestershire-Sauce + Hinweis ist vom Nutzer bestätigt.
- Gemeinsames Beiwort bei aufgeteilten Zeilen in Grundform („Minze/Basilikum – kleinblättrig“),
  Nutzerentscheidung. Erklärung in Klammern, die schon im Namen steckt, ist keine zweite Zutat.
- **Pluralnamen in Mealie** (Stammdaten): Mealie zeigt bei Menge > 1 den Pluralnamen; viele
  vorhandene sind falsch (englisch, Stoffnamen im Plural). `fix-names` (`names.py`,
  `name_fixes.csv`) korrigiert nur freigegebene Einträge, sichert vorher, `--undo` stellt exakt
  wieder her (echt getestet). Nutzerentscheidung 2026-11-28: nur die ~15 aus den neuen Rezepten,
  nicht alle 1955 (vorerst). Einheiten nur im Plural aufgeteilt (Zweig/Zweige, Scheibe/Scheiben,
  Blatt/Blätter, Kugel, Kapsel, Korn). Noch ohne Plural (nicht freigegeben): Flasche, Knolle,
  Paket, Glas, Messerspitze; Müll-Einheiten wie „kleine“, „g slices“, „tablespoon“, „tl“.
- **Neue Lebensmittel mit Singular/Plural** (`names.NounForms`, Sprachmodell mit Rezeptzeile,
  Cache `data/noun-forms.json`, Vorrang hat `noun_forms.csv` mit Nutzerkorrekturen): Mealie zeigt
  den Singular bei Menge ≤ 1, sonst den Plural - auch nach Einheiten. Die Zeile entscheidet:
  ohne Einheit gezählt -> normal (Minzeblatt/Minzeblätter); zählbar mit Einheit/Gewicht oder
  Kleinteiliges -> beidemal Plural (Zwetschgen, Pinienkerne, Beeren); Masse/Geschnittenes ->
  beidemal Singular (Zunge, Sandwichtoast). Geänderte Schreibweise wird verworfen
  (`same_spelling`). Gezählte Blätter sind eigene Lebensmittel (Minzeblatt, Salatblatt).
  Vorhandene Lebensmittel mit Einheit: Name selbst in Pluralform (Pinienkerne, Blaubeeren) per
  `name_fixes.csv`; der Import wendet `name_fixes.csv` am Ende jedes Laufs automatisch an.
- Einheit, die im Lebensmittel steckt, fällt weg („1 Knoblauchzehe“ statt „1 Zehe
  Knoblauchzehe“, „2 Salatblätter“); zerlegt der Parser ein Wort in Einheit + Lebensmittel
  („Lorbeer“ + „Blatt“), gilt das ganze Wort. Aufzählungen ohne „je“: Menge nur an der ersten
  Zutat. `food_aliases.csv` gilt auch, wenn der Parser schon verknüpft hat (Chiliflocke ->
  Chiliflocken). Spannen auch mit „ca.“ und im Hinweis („à 80–100 g“).
- Mealie hat Lebensmittel mit Leerzeichen am Rand doppelt („ Butter“/„Butter“); der saubere
  Name gewinnt. Bereinigen nur auf Wunsch des Nutzers.
- Der Parser (`openai`) ist nicht deterministisch: jeder Lauf kann andere neue Lebensmittel
  liefern - Liste nach jedem Import ansehen, ggf. `food_aliases.csv` ergänzen.

Vom Nutzer freigegeben, neu angelegt (30): Ananasringe, Bandnudeln, Beeren, Cornichons,
Erdbeermarmelade, Estragonessig, Himbeer-Baisers, Ingwermarmelade, Kalbsschnitzel, Kochschinken,
Kokosnussflocken, Lachsfiletschnitte, Lollo bianco, Mini-Zwieback, Ouzo, Pflaumensaft,
Rhabarber-Erdbeer-Marmelade, Rührkuchen, Salatblätter, Sandwichtoast, Wiener Boden, Zunge,
Zwetschgen, eingelegte Pflaumen, getrocknete Tomaten, luftgetrockneter Schinken, rote
Langpaprika, süßer Senf, süßes Popcorn, süßes Zopfbrot; Einheiten Blätter, Stück, Schälchen.

### Nächste Schritte

1. Phase 1: Nutzer prüft die 22 Testrezepte weiter; Funde an der Ursache beheben (Test dazu),
   betroffene Rezepte mit `rollback --only` / `import --only` neu.
2. Phase 2 nach Abnahme: `rollback "Kochbuch-Test" --force`. Die `fix-names`-Korrekturen
   bleiben (Nutzerentscheidung).
3. Phase 2b: Stammdaten aufräumen (alle Pluralnamen/Einheiten per Bildmodell prüfen, Nutzer
   gibt auf Prüfseite frei, `fix-names`). Umfang klären: Übersetzen englischer Namen?
   Zusammenführen von Dubletten nur als eigener Schritt mit frischem Backup.
4. Vorbereitung Phase 3: Zutaten-Prüfung als Befehl ins Tool (heute Skript im Scratchpad:
   fehlendes Lebensmittel, verlorene Alternative, Einheit im Hinweis, mehrere Zutaten im Namen,
   fehlende Spanne; dazu zweifelhafte Pluralnamen), automatisch nach jedem Import; Prüfseite
   filterbar; OpenAI-Guthaben prüfen. Das Buch-Album enthält die Testfotos: `fetch`/`analyze`
   übernehmen deren Vorschaubilder/Analysen aus anderen Album-Ordnern (`from_other_album`).
   Ganzes Buch: Album `Kochbuch Schneller Teller` (395 Fotos), `--portionen 2`.

### Offen / später

- Perspektivkorrektur schräg fotografierter Fotos (R004 wirkt leicht oval); ein Versuch mit
  geraden Kanten scheiterte an gewölbten Seiten.
- Zuschnitt aus Originalen statt Vorschaubildern (bräuchte Immich-Recht `asset.download`).
- Einheiten in Mealie doppelt („EL“/„Esslöffel“, „TL“/„Teelöffel“); der Parser nimmt die
  langen. Zusammenführen nur auf ausdrücklichen Wunsch des Nutzers.
- Infokästen aus dem Buch kommen als Notiz ohne Überschrift (ggf. „Aus dem Buch“).
- Dubletten auf der Prüfseite als „schon in Mealie“ anzeigen (bisher nur im `--dry-run`).

## Geprüfte API-Fakten

- Immich v3.4.2 (Homelab): Album-Assets über `POST /api/search/metadata` mit
  `filter.albumIds.any`, `filter.type.eq: IMAGE` (das alte `type` auf oberster Ebene ergibt
  zusammen mit filter/orderBy 400) und Cursor-Paginierung (`AlbumResponseDto` hat in v3 keine Asset-Liste;
  `albumIds` auf oberster Ebene ist veraltet). Vorschau:
  `GET /api/assets/{id}/thumbnail?size=preview`. Key-Rechte: `album.read`, `asset.read`,
  `asset.view`. Header `x-api-key`.
- Mealie v3.31.0 (Homelab): `POST /api/recipes/create/ai` nimmt mehrere Bilder
  (`/create/image` ist veraltet). Den Bildzuschnitt gibt es nur im KI-Import-Dialog (erstes Bild =
  Titelbild); das Bild eines bestehenden Rezepts lässt sich nur per Upload/URL ersetzen.
- Mealie-Import (geprüft): `create/ai` ist multipart (`images[]`, `content` als Hinweistext,
  `createNewOrganizers`, Default false) und gibt den Slug als String zurück. Die KI vergibt
  vorhandene Tags/Kategorien (z. B. `Vegan`, `Dessert`), legt aber keine Lebensmittel/Einheiten
  an - Zutaten sind reiner Text. Infokästen aus dem Buch landen als Notiz ohne Titel. Bild:
  `PUT /api/recipes/{slug}/image` (multipart `image` + `extension`). Leere Tags:
  `GET /api/organizers/tags/empty`. Rezept-URL: `/g/home/r/<slug>`.
- OpenAI: Modell `gpt-6-luna` ($0.10/$0.50 pro 1 Mio. Tokens), Projekt `mealie`, $5 Prepaid,
  Auto-Recharge aus. Ein UI-Import mit zwei Bildern kostete ca. 8 Anfragen / 25k Tokens / ~$0.01.
- Mealies KI-Funktionen brauchen einen in Mealie eingerichteten OpenAI-Zugang (Teil der Mealie-Installation).
