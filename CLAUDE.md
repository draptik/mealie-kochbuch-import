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

- Pilot-Pipeline fertig: `fetch` (Immich-Album -> Vorschaubilder), `analyze` (Bildmodell pro
  Seite, zwischengespeichert in `data/<album>/analysis/`), `group` (Rezepte + Foto-Zuordnung ->
  `review.html`, `recipes.csv`).
- **Noch nicht gegen echtes Immich oder OpenAI gelaufen.** Erster echter Lauf: Nutzer legt Album
  und Keys an, führt `fetch` + `analyze --limit 10` aus; dann die Analyse-JSONs prüfen
  (Seitenzahlen, Seitentypen), bevor das ganze Album analysiert wird.
- Danach: Heuristiken anhand der Pilot-Ergebnisse nachschärfen (z. B. festes Layout pro Buch
  "Foto immer links"), dann der Import-Schritt: Mealie-API, Tags `Buch: <album>` + `ungeprüft`,
  Seitenzahl in den Notizen, lokaler Zuschnitt des Rezeptbilds, `recipes.csv` als Eingabe
  (Korrekturen des Nutzers haben Vorrang). Dafür kommen `MEALIE_URL` und `MEALIE_API_KEY` in
  `.env.example`.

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
- OpenAI: Modell `gpt-6-luna` ($0.10/$0.50 pro 1 Mio. Tokens), Projekt `mealie`, $5 Prepaid,
  Auto-Recharge aus. Ein UI-Import mit zwei Bildern kostete ca. 8 Anfragen / 25k Tokens / ~$0.01.
- Mealies KI-Funktionen brauchen einen in Mealie eingerichteten OpenAI-Zugang (Teil der Mealie-Installation).
