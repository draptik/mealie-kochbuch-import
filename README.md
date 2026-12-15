Dies ist mein erstes 100% AI Projekt: Ich schau bei diesem Projekt nicht auf den generierten Code.

# mealie-kochbuch-import

Abfotografierte Kochbücher aus Immich als Rezepte nach Mealie bringen.

Die Fotos liegen in Immich mit Handy-Zeitstempeln, ungefähr, aber nicht verlässlich in
Seitenreihenfolge. Bildseiten haben oft keine gedruckte Seitenzahl. Das Tool ordnet Text-
und Bildseiten deshalb über mehrere Hinweise zu (gedruckte Seitenzahl, Titel auf der Bildseite,
Bildmodell-Abgleich Foto ↔ Zutaten, zeitliche Nähe, Lücken in den Seitenzahlen) und erzeugt eine
Prüfseite, auf der nur die unsicheren Fälle von Hand geklärt werden.

## Einrichtung

1. In Immich ein Album pro Buch anlegen (Fotos auf der Zeitleiste markieren -> "Zum Album
   hinzufügen"). Der Albumname wird später der Buch-Tag in Mealie.
2. Immich-API-Key (Kontoeinstellungen -> API-Schlüssel) mit den Rechten `album.read`,
   `asset.read`, `asset.view`.
3. OpenAI-API-Key, am besten ein eigener im Projekt `mealie`.
4. `cp .env.example .env` und ausfüllen (Immich, OpenAI, Mealie-Token).
5. `mise run setup` installiert Python, uv und die Abhängigkeiten (`mise tasks` zeigt alle
   Befehle, `mise run check` führt Tests und Lint aus).

## Ein Buch importieren (Kurzfassung)

```sh
mise run kochbuch -- run    "Kochbuch: Pilot"     # Vorschaubilder laden, Seiten lesen, Rezepte + Fotos zuordnen
# review.html und notizen.html prüfen, unscharfe Seiten neu fotografieren, Korrekturen in recipes.csv
mise run kochbuch -- import "Kochbuch: Pilot" --portionen 2 --dry-run
mise run kochbuch -- import "Kochbuch: Pilot" --portionen 2 --only R003,R017 --batch 0   # Beispielrezepte
mise run kochbuch -- review-foods "Kochbuch: Pilot"                       # Funde + neue Lebensmittel freigeben
mise run kochbuch -- import "Kochbuch: Pilot" --portionen 2 --batch-size 25 --batch 1    # Rest in Batches
mise run kochbuch -- freigeben "Kochbuch: Pilot"                          # nach der Stichprobe
mise run kochbuch -- rollback "Kochbuch: Pilot" --dry-run                 # falls nötig: alles zurück
```

## Doku

- [docs/ablauf.md](docs/ablauf.md) - alle Schritte im Detail: `recipes.csv`, Zuschnitt,
  Import, Batches, Zutaten-Prüfung, Rollback, Kosten, Daten
- [docs/stammdaten.md](docs/stammdaten.md) - Lebensmittel und Einheiten in Mealie:
  `food_aliases.csv`, `name_fixes.csv`, `fix-names`, `review-names`, `merge`, `reparse`
- [docs/zutaten-regeln.md](docs/zutaten-regeln.md) - wie Zutatenzeilen zerlegt werden,
  Singular/Plural
- [docs/strategie.md](docs/strategie.md) - warum so, Phasen des Vorhabens, offene Punkte
- [docs/architektur.md](docs/architektur.md) - Datenfluss mit Diagrammen: wer mit wem spricht,
  was an OpenAI geht (Bild/Text, direkt/über Mealie), Rolle von Claude
- [docs/api-fakten.md](docs/api-fakten.md) - geprüftes Verhalten von Immich, Mealie, OpenAI

`data/` ist in `.gitignore` - Buchseiten und Analysen bleiben lokal. An OpenAI gehen nur die
Vorschaubilder (Immich-Preview, ohne EXIF/GPS).
