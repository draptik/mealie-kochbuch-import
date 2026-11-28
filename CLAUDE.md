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

**In Mealie sind die 6 Testrezepte R002, R004, R008, R009, R020, R021 importiert** (`imported.json`;
Rezepte noch nicht vom Nutzer geprüft); Ausgangszustand vor dem Import: 158 Rezepte, 363 Tags,
3276 Lebensmittel, 54 Einheiten (`baseline.json`). Backup in Mealie wurde vor den ersten
Importen angelegt.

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
- Mealie hat Lebensmittel mit Leerzeichen am Rand doppelt („ Butter“/„Butter“); der saubere
  Name gewinnt. Bereinigen nur auf Wunsch des Nutzers.
- Der Parser (`openai`) ist nicht deterministisch: jeder Lauf kann andere neue Lebensmittel
  liefern - Liste nach jedem Import ansehen, ggf. `food_aliases.csv` ergänzen.

Freigegeben neu angelegt: Lollo bianco, Sandwichtoast, Rührkuchen, Himbeer-Baisers,
Salatblätter, Cornichons, Kalbsschnitzel, Kochschinken, Zunge, süßer Senf; Einheiten Blätter,
Stück.

### Nächste Schritte

1. R010/R014 sind neu fotografiert (P045/P046 ersetzen die verwackelten P019/P027; `group` setzt
   eine Neuaufnahme an den Platz der alten), `recipes.csv` auf `ok`.
2. Die 6 Testrezepte in Mealie haben noch die alten Bilder: zurückrollen und neu importieren,
   dann übrige Rezepte importieren (`mise run kochbuch -- import "Kochbuch-Test" --portionen 2`),
   neue Lebensmittel zeigen, danach jedes Rezept prüfen.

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
