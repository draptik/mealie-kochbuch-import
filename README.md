# mealie-kochbuch-import

Abfotografierte Kochbücher aus Immich als Rezepte nach Mealie bringen.

Die Fotos liegen in Immich mit Handy-Zeitstempeln, ungefähr, aber nicht verlässlich in
Seitenreihenfolge. Bildseiten haben oft keine gedruckte Seitenzahl. Das Tool ordnet Text-
und Bildseiten deshalb über mehrere Hinweise zu (gedruckte Seitenzahl, Titel auf der Bildseite,
Bildmodell-Abgleich Foto ↔ Zutaten, zeitliche Nähe, Lücken in den Seitenzahlen) und erzeugt eine
Prüfseite, auf der nur die unsicheren Fälle von Hand geklärt werden.

Stand: Pilot - Laden, Analyse, Zuordnung, Prüfseite. Der Import nach Mealie folgt danach.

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
`data/<album>/recipes.csv` (Spalte `photo_page`, Labels wie `P017` aus der Prüfseite).

## Kosten (gpt-6-luna)

- Analyse: eine Anfrage pro Foto mit hoher Bilddetailstufe, ca. 0,1-0,2 Cent.
- Foto-Zuordnung: eine Anfrage pro Bildseite mit niedriger Detailstufe, deutlich weniger.
- Der spätere Mealie-Import: ca. 1 Cent pro Rezept.
- Ergebnisse werden in `data/` zwischengespeichert; Wiederholungen kosten nichts.

## Daten

`data/` ist in `.gitignore` - Buchseiten und Analysen bleiben lokal. An OpenAI gehen nur die
Vorschaubilder (Immich-Preview, ohne EXIF/GPS).
