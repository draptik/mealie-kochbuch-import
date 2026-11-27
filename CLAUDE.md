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

## Stand (2026-11-27)

- Pipeline bis zur Prüfseite läuft gegen echtes Immich/OpenAI. Pilot: Album `Kochbuch-Test`
  (44 Fotos, S. 28-73): 22 Rezepte, alle Fotos richtig zugeordnet, ca. 3 Cent gesamt.
- `analyze`: Seitentyp, Seitenzahl, Titel, Zutaten, handschriftliche Notizen, Rahmen von Gericht
  und gedrucktem Foto. Analysen ohne aktuelle Felder werden automatisch neu erstellt.
- `group`: Rezepte + Foto-Zuordnung, erschlossene Seitenzahlen der Bildseiten (nur echte Lücken
  werden gemeldet), Notizen nachgelesen mit Rezept als Lesehilfe und nach Art getrennt
  (Bewertung/Zutaten/Zubereitung/Notiz), Zuschnitt des Rezeptfotos nach `crops/`.
- Post-its des Nutzers: Bewertung nur Smiley oder Grumpy, bei zwei Meinungen je ein Gesicht mit
  Initialen/Namen. Wird zum Tag `lecker` / `nicht unser Geschmack` / `umstritten`.
- `import` gebaut (`importer.py`, `mealie.py`): `recipes.csv` als Eingabe, KI-Import aus den
  Textseiten (`createNewOrganizers=false`), Zuschnitt als Bild, Tags `Buch: <album>` +
  `ungeprüft` + Bewertung, Notizen „Quelle“ + Post-its. Zustand in `imported.json`
  (`recipes` + `created_tags`). `rollback` löscht nur Rezepte mit Tag `ungeprüft` (sonst
  `--force`) und nur leere Tags, die der Import selbst angelegt hat.
- **Rollback muss immer exakt den Zustand vor dem Import herstellen**, auch bei Dubletten
  (Nutzeranforderung). Umsetzung: `baseline.json` (IDs aller Rezepte/Tags/Lebensmittel/Einheiten
  vor dem ersten Import), Schnappschuss jedes ergänzten Rezepts *vor* der Änderung, Vollvergleich
  nach dem Rollback (`importer.comparable`). Mealie vergibt bei jedem PATCH neue Schritt-IDs und
  `dateUpdated` - das ist nicht vermeidbar und vom Vergleich ausgenommen.
- Import: Zutaten werden mit Mealies Parser (`openai`) strukturiert, unscharfe Treffer auf
  vorhandene Lebensmittel verworfen (`_names_food`), Portionen: `recipes.csv` > gedruckt auf der Seite (Analysefeld
  `servings`) > `--portionen` als Standard des Buchs (Kochbuch-Test: 2, nichts gedruckt),
  keine Zeitangaben. Dubletten (z. B. Effilee-Webimporte) werden nur ergänzt: Bild, Zutaten,
  Text bleiben, kein `ungeprüft`.
- Stand 2026-11-27: mehrere echte Zyklen Import -> Rollback mit R006/R012 (Dubletten) und R013;
  Mealie danach jeweils exakt im Ausgangszustand. Aktuell ist nichts aus dem Album importiert.
- Offen: Perspektivkorrektur schräg fotografierter Fotos; Zuschnitt aus Originalen statt
  Vorschaubildern (bräuchte Immich-Recht `asset.download`).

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
