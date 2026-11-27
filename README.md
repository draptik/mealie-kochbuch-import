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

```sh
uv run kochbuch albums                       # Albumnamen prüfen
uv run kochbuch fetch "Kochbuch: Pilot"      # Vorschaubilder nach data/<album>/previews
uv run kochbuch analyze "Kochbuch: Pilot" --limit 10   # erst ein paar Seiten testen
uv run kochbuch analyze "Kochbuch: Pilot"    # Rest (bereits analysierte werden übersprungen)
uv run kochbuch group "Kochbuch: Pilot"      # Zuordnung + data/<album>/review.html
```

`review.html` im Browser öffnen. Orange umrandete Rezepte prüfen, Korrekturen in
`data/<album>/recipes.csv`:

- `photo_page`: Foto ändern (Labels wie `P017` aus der Prüfseite)
- `verdict`: Bewertungs-Tag (`lecker`, `nicht unser Geschmack`, `umstritten` oder leer)
- `notes`: Notizen als `Art (Person): Text`, mehrere mit ` | ` getrennt
- `status`: `skip` lässt das Rezept beim Import aus

Danach importieren (Mealie-Token in `.env`, siehe `.env.example`):

```sh
uv run kochbuch import "Kochbuch: Pilot" --dry-run       # zeigt, was angelegt würde
uv run kochbuch import "Kochbuch: Pilot" --only R001     # erst ein Rezept testen
uv run kochbuch import "Kochbuch: Pilot"                 # Rest (Importiertes wird übersprungen)
```

Jedes Rezept bekommt die Tags `Buch: <album>` und `ungeprüft` (plus Bewertung), eine Notiz
„Quelle“ mit Seitenzahl, die Post-it-Notizen und das zugeschnittene Foto als Bild. Was schon
importiert ist, steht in `data/<album>/imported.json`.

Rückgängig machen (vorher am besten ein Backup in Mealie: Admin → Backups):

```sh
uv run kochbuch rollback "Kochbuch: Pilot" --dry-run    # zeigt, was gelöscht würde
uv run kochbuch rollback "Kochbuch: Pilot" --only R001
uv run kochbuch rollback "Kochbuch: Pilot"              # alle Rezepte dieses Albums
```

Gelöscht werden nur Rezepte, die noch den Tag `ungeprüft` tragen - wer ein Rezept geprüft
und den Tag entfernt hat, behält es (`--force` löscht trotzdem). Tags, die der Import angelegt
hat und die danach an keinem Rezept mehr hängen, werden mit entfernt; Tags, die es vorher schon
gab, bleiben.

## Kosten (gpt-6-luna)

- Analyse: eine Anfrage pro Foto mit hoher Bilddetailstufe, ca. 0,1-0,2 Cent.
- Foto-Zuordnung: eine Anfrage pro Bildseite mit niedriger Detailstufe, deutlich weniger.
- Der spätere Mealie-Import: ca. 1 Cent pro Rezept.
- Ergebnisse werden in `data/` zwischengespeichert; Wiederholungen kosten nichts.

## Daten

`data/` ist in `.gitignore` - Buchseiten und Analysen bleiben lokal. An OpenAI gehen nur die
Vorschaubilder (Immich-Preview, ohne EXIF/GPS).
