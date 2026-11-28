# mealie-kochbuch-import

Abfotografierte Kochbücher aus Immich als Rezepte nach Mealie bringen.

Die Fotos liegen in Immich mit Handy-Zeitstempeln, ungefähr, aber nicht verlässlich in
Seitenreihenfolge. Bildseiten haben oft keine gedruckte Seitenzahl. Das Tool ordnet Text-
und Bildseiten deshalb über mehrere Hinweise zu (gedruckte Seitenzahl, Titel auf der Bildseite,
Bildmodell-Abgleich Foto ↔ Zutaten, zeitliche Nähe, Lücken in den Seitenzahlen) und erzeugt eine
Prüfseite, auf der nur die unsicheren Fälle von Hand geklärt werden.

Stand: Laden, Analyse, Zuordnung, Prüfseite und Import nach Mealie.

## Einrichtung

1. In Immich ein Album pro Buch anlegen (Fotos auf der Zeitleiste markieren -> "Zum Album
   hinzufügen"). Der Albumname wird später der Buch-Tag in Mealie.
2. Immich-API-Key (Kontoeinstellungen -> API-Schlüssel) mit den Rechten `album.read`,
   `asset.read`, `asset.view`.
3. OpenAI-API-Key, am besten ein eigener im Projekt `mealie`.
4. `cp .env.example .env` und ausfüllen.
5. `mise run setup` installiert Python, uv und die Abhängigkeiten (`mise tasks` zeigt alle
   Befehle, `mise run check` führt Tests und Lint aus).

## Ablauf

Alles läuft über mise-Tasks (`mise tasks` zeigt alle); mise gibt dabei jeden ausgeführten
Befehl mit aus. Argumente für das Tool stehen hinter `--`.

```sh
mise run kochbuch -- albums                       # Albumnamen prüfen
mise run kochbuch -- fetch "Kochbuch: Pilot"      # Vorschaubilder nach data/<album>/previews
mise run kochbuch -- analyze "Kochbuch: Pilot" --limit 10   # erst ein paar Seiten testen
mise run kochbuch -- analyze "Kochbuch: Pilot"    # Rest (bereits analysierte werden übersprungen)
mise run kochbuch -- group "Kochbuch: Pilot"      # Zuordnung + data/<album>/review.html
```

`review.html` im Browser öffnen. Orange umrandete Rezepte prüfen (unsichere Foto-Zuordnung,
mehrere Rezepte auf einer Seite, unscharfe Textseite - dann am besten neu fotografieren), Korrekturen in
`data/<album>/recipes.csv`:

- `photo_page`: Foto ändern (Labels wie `P017` aus der Prüfseite)
- `verdict`: Bewertungs-Tag (`lecker`, `nicht unser Geschmack`, `umstritten` oder leer)
- `notes`: Notizen als `Art (Person): Text`, mehrere mit ` | ` getrennt
- `servings`: Portionen - vorbelegt, wenn sie auf der Seite stehen („Für 4 Personen“); leer =
  Standard des Buchs (`--portionen` beim Import)
- `status`: `skip` lässt das Rezept beim Import aus

Danach importieren (Mealie-Token in `.env`, siehe `.env.example`):

```sh
mise run kochbuch -- import "Kochbuch: Pilot" --dry-run       # zeigt, was angelegt würde (inkl. Portionen)
mise run kochbuch -- import "Kochbuch: Pilot" --only R001     # erst ein Rezept testen
mise run kochbuch -- import "Kochbuch: Pilot"                 # Rest (Importiertes wird übersprungen)
```

Große Bücher in Batches importieren (`--limit 25`, dann erneut aufrufen). Lange Läufe brechen
nicht ab, wenn das Claude-Kontingent während des Laufs voll wird: Der Import ist ein eigener
Prozess und spricht nur mit Mealie und OpenAI, Claude antwortet dann nur nicht, bis das Kontingent
erneuert ist. Das Terminal mit Claude Code dabei offen lassen. Bricht ein Lauf trotzdem ab, macht
der nächste Aufruf dort weiter (`imported.json`); nur ein Rezept, das gerade angelegt wurde,
kurz in Mealie prüfen.

Portionen pro Rezept: Wert in `recipes.csv` vor Angabe auf der Seite vor `--portionen N`
(Standard des Buchs, z. B. wenn ein Buch durchgehend für 2 Personen rechnet). Ohne alles bleibt,
was Mealies KI gelesen hat; der Probelauf zeigt solche Rezepte als „ohne Portionen“.

Am Ende listet der Import die neu angelegten Lebensmittel und Einheiten - die kurz ansehen,
bevor das ganze Buch importiert wird. Soll ein neues Lebensmittel stattdessen auf ein vorhandenes
zeigen, eine Zeile in `src/kochbuch_import/food_aliases.csv` ergänzen (`name,food,note`, z. B.
`getrocknetes Bohnenkraut,Bohnenkraut,getrocknetes` -> Lebensmittel Bohnenkraut, Hinweis
„getrocknetes“). Sorten, die ein eigenes Produkt sind, stehen mit gleichem Namen in beiden Spalten
(`süßer Senf,süßer Senf,`): Dann wird daraus nie Senf + Hinweis „süßer“, egal wie der Parser
die Zeile zerlegt.

Jedes Rezept bekommt die Tags `Buch: <album>` und `ungeprüft` (plus Bewertung), eine Notiz
„Quelle“ mit Seitenzahl, die Post-it-Notizen und das zugeschnittene Foto als Bild. Was schon
importiert ist, steht in `data/<album>/imported.json`.

Rückgängig machen (vorher am besten ein Backup in Mealie: Admin → Backups):

```sh
mise run kochbuch -- rollback "Kochbuch: Pilot" --dry-run    # zeigt, was gelöscht würde
mise run kochbuch -- rollback "Kochbuch: Pilot" --only R001
mise run kochbuch -- rollback "Kochbuch: Pilot"              # alle Rezepte dieses Albums
```

Ziel ist immer exakt der Zustand vor dem ersten Import des Albums:

- Neu angelegte Rezepte werden gelöscht - aber nur, solange sie den Tag `ungeprüft` tragen
  (wer ein Rezept geprüft und den Tag entfernt hat, behält es; `--force` löscht trotzdem).
- Dubletten (Rezept gab es schon, z. B. von der Webseite) wurden nur um Buch-Tag, Bewertung und
  Notizen ergänzt. Der Rollback setzt Tags und Notizen auf den Schnappschuss von vorher zurück
  und vergleicht danach alle Felder. Wurden Tags/Notizen seit dem Import von Hand geändert,
  bleibt das Rezept unangetastet (`--force` setzt trotzdem zurück).
- Vom Import angelegte Tags, Lebensmittel und Einheiten werden entfernt, sobald sie nichts mehr
  verwendet; was es vorher schon gab, bleibt.
- Zum Schluss vergleicht der Rollback alle Rezepte, Tags, Lebensmittel und Einheiten mit dem
  Stand vor dem ersten Import (`baseline.json`) und meldet jede Abweichung.

Nicht wiederherstellbar sind nur Mealies eigene Buchhaltung bei ergänzten Rezepten: der
Zeitpunkt „zuletzt geändert“ und die internen IDs der Zubereitungsschritte (Mealie vergibt sie
bei jedem Speichern neu, Text und Reihenfolge bleiben gleich).

### Zutaten prüfen

Läuft nach jedem Import automatisch, einzeln mit:

```sh
mise run kochbuch -- audit "Kochbuch Schneller Teller"            # alle neu angelegten Rezepte
mise run kochbuch -- audit "Kochbuch Schneller Teller" --only R013
```

Vergleicht jede Originalzeile mit dem, was in Mealie daraus wurde: kein Lebensmittel, Text
verloren, Alternative oder Spanne fehlt, Menge fehlt, Einheit doppelt im Hinweis, mehrere
Zutaten in einem Namen, zweifelhafter Pluralname. Ergebnis: `data/<album>/zutaten.html`
(nach Fund filterbar, mit Links zu Mealie, dazu die neu angelegten Lebensmittel) und
`audit.json`. Nur lesend.

### Namen in Mealie korrigieren

Mealie zeigt bei Mengen über 1 den Pluralnamen eines Lebensmittels bzw. einer Einheit. Viele
vorhandene Einträge haben falsche („orange juices“, „Sonnenblumenöle“) oder nur Pluralnamen
(„1 Zweige“). Freigegebene Korrekturen stehen in `src/kochbuch_import/name_fixes.csv`
(`kind,name,field,value`, eine Zeile pro Feld; zum Aufteilen einer Einheit erst `name`
umbenennen, dann `pluralName` des neuen Namens setzen):

```sh
mise run kochbuch -- fix-names --dry-run   # zeigen, was sich ändert
mise run kochbuch -- fix-names             # ändern, alte Werte in data/name-fixes-backup.json
mise run kochbuch -- fix-names --undo      # alte Werte exakt wiederherstellen
```

Das ist unabhängig vom Rollback eines Albums: Die Namen sind Stammdaten, der Rollback vergleicht
Zutaten nur über die IDs von Lebensmittel und Einheit.

## Kosten (gpt-6-luna)

- Analyse: eine Anfrage pro Foto mit hoher Bilddetailstufe, ca. 0,1-0,2 Cent.
- Foto-Zuordnung: eine Anfrage pro Bildseite mit niedriger Detailstufe, deutlich weniger.
- Der spätere Mealie-Import: ca. 1 Cent pro Rezept.
- Ergebnisse werden in `data/` zwischengespeichert; Wiederholungen kosten nichts.

## Daten

`data/` ist in `.gitignore` - Buchseiten und Analysen bleiben lokal. An OpenAI gehen nur die
Vorschaubilder (Immich-Preview, ohne EXIF/GPS).
