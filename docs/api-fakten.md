# Geprüfte API-Fakten

Im echten Betrieb (Homelab) geprüft; bei neuen Versionen nachprüfen.

## Immich v3.4.2

- Album-Assets über `POST /api/search/metadata` mit `filter.albumIds.any`,
  `filter.type.eq: IMAGE` (das alte `type` auf oberster Ebene ergibt zusammen mit
  filter/orderBy 400) und Cursor-Paginierung. `AlbumResponseDto` hat in v3 keine Asset-Liste;
  `albumIds` auf oberster Ebene ist veraltet.
- Vorschau: `GET /api/assets/{id}/thumbnail?size=preview`.
- Key-Rechte: `album.read`, `asset.read`, `asset.view` (nur lesen: Fotos zu Alben hinzufügen
  kann das Tool nicht). Header `x-api-key`.

## Mealie v3.31.0

- `POST /api/recipes/create/ai` nimmt mehrere Bilder (`/create/image` ist veraltet). Multipart
  (`images[]`, `content` als Hinweistext, `createNewOrganizers`, Default false), gibt den Slug
  als String zurück. Die KI vergibt vorhandene Tags/Kategorien (z. B. `Vegan`, `Dessert`), legt
  aber keine Lebensmittel/Einheiten an - Zutaten sind reiner Text. Infokästen aus dem Buch landen
  als Notiz ohne Titel.
- Den Bildzuschnitt gibt es nur im KI-Import-Dialog (erstes Bild = Titelbild); das Bild eines
  bestehenden Rezepts lässt sich nur per Upload/URL ersetzen: `PUT /api/recipes/{slug}/image`
  (multipart `image` + `extension`).
- Portionen und Ergibt sind getrennte Felder: `recipeServings` (Zahl, 0 = leer) und
  `recipeYieldQuantity` (Zahl) + `recipeYield` (Text, z. B. „Brownie-Cookies“), beide per
  `PATCH /api/recipes/{slug}` setzbar (Buch 6). Die KI setzte bei Gebäck mit „Ergibt …“ keine
  Portionen.
- Jeder PATCH vergibt neue Schritt-IDs und `dateUpdated` (deshalb vom Rollback-Vergleich
  ausgenommen).
- Lebensmittel/Einheiten haben `name`, `pluralName`, `abbreviation`, `useAbbreviation`,
  `aliases`. `PUT /api/{foods|units}/{id}` braucht das ganze Objekt.
  Zusammenführen: `PUT /api/units/merge` (`fromUnit`, `toUnit`), `PUT /api/foods/merge`
  (`fromFood`, `toFood`).
- Rezepte nach Schlagwort in der Oberfläche: `/g/home?tags=<Tag-ID>` (mehrere: `tags` mehrfach;
  eine Seite `/g/home/recipes/tags/<slug>` gibt es in v3 nicht). Die Oberfläche lädt die Liste
  aller Schlagwörter **einmal pro Browser-Sitzung** (`use-tag-store.ts`, Flag `initialized`) und
  wählt die Tags aus der URL nur aus dieser Liste aus: Ein per API neu angelegtes Schlagwort
  erscheint erst nach einem vollständigen Neuladen der Seite (F5) im Filter, vorher wird der Link
  stillschweigend ohne Filter angezeigt. Kein Index auf dem Server, keine Wartezeit.
- `GET /api/recipes?perPage=-1` liefert alle Rezepte. Leere Tags:
  `GET /api/organizers/tags/empty`. Rezept-URL: `/g/home/r/<slug>`.

## OpenAI

- Modell `gpt-6-luna` ($0.10/$0.50 pro 1 Mio. Tokens), Projekt `mealie`, $5 Prepaid,
  Auto-Recharge aus. Ein UI-Import mit zwei Bildern kostete ca. 8 Anfragen / 25k Tokens / ~$0.01.
- Guthaben sieht nur der Nutzer (platform.openai.com), vor großen Läufen nachfragen.

## Einrichtung

Mealies KI-Funktionen (Rezept aus Bildern, Zutaten-Parser) brauchen einen in Mealie eingerichteten
OpenAI-Zugang; das ist Teil der Mealie-Installation, nicht dieses Repos.
