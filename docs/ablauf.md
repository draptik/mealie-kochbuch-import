# Ablauf: ein Buch importieren

Alles läuft über mise-Tasks (`mise tasks` zeigt alle); mise gibt dabei jeden ausgeführten
Befehl mit aus. Argumente für das Tool stehen hinter `--`. Beispiel-Album: `Kochbuch: Pilot`.

## Kurzablauf für ein neues Buch (ab Phase 4)

Checkliste; Details in den Abschnitten unten. `<album>` = Albumname in Immich, z. B.
`"Kochbuch Pasta"`; `N` = Standard-Portionen des Buchs. 🌐 = schickt Daten nach extern (OpenAI).

| # | Wer | Schritt | Befehl |
| --- | --- | --- | --- |
| 0 | Nutzer | Doppelseiten fotografieren, Album in Immich anlegen; Albumname, Portionen und OpenAI-Guthaben nennen | – |
| 1 | Claude | Fotos laden, Seiten einordnen 🌐, Rezepte bilden 🌐 (Endzeit nennen) | `mise run kochbuch -- run "<album>"` |
| 1b | Claude | `data/<album>/chapters.csv` aus den Kapitel-Kopfzeilen anlegen (Vorschaubilder ansehen, kostenlos), `authors.txt` mit dem Autor | – |
| 1c | Claude | Einleitungstexte lesen 🌐 (ca. 0,05 $ pro 100 Rezepte), jeden Text am Seitenfoto prüfen, Lesefehler in `descriptions.csv` korrigieren; nur echte Zweifel als Frage in `description_hints.csv` - dann gibt es `beschreibungen.html` für den Nutzer, sonst keine Seite | `mise run kochbuch -- descriptions "<album>"` |
| 1d | Claude | Rezepte ohne Personenzahl: Ergibt-Zeile („Ergibt 15 Cookies“) und Personen-Spannen („Für 6–8 Personen“) lesen 🌐 (unter 1 Cent); schreibt `yields.csv`, Spannen als kleinere Zahl von Hand in `recipes.csv` (Spalte `servings`) | `mise run kochbuch -- ergibt "<album>"` |
| 2 | Nutzer | `data/<album>/review.html` prüfen, Fehler in `recipes.csv` melden (Lücken, unscharfe Seiten, falsche Fotos); `notizen.html`: Notizen am Foto gegenlesen, Portionen aus Notizen | – |
| 3 | Claude | Einheiten prüfen; fehlende dem Nutzer vorlegen, erst nach Freigabe `--apply` | `mise run kochbuch -- check-units` |
| 4 | Claude | Probelauf: mögliche Dubletten (Titel), Portionen. Nach jedem Import meldet die Dubletten-Prüfung Rezepte, die es schon gibt: dem Nutzer vorlegen, mit `dublette` auf die Buchfassung umstellen (Abschnitt 3) | `mise run kochbuch -- import "<album>" --portionen N --dry-run` |
| 5 | Claude | **Beispielimport** 10-20 Rezepte aus verschiedenen Kapiteln 🌐 | `… import "<album>" --portionen N --only R003,R017,… --batch 0` |
| 6 | Claude | Prüfseite erzeugen 🌐, Funde vorsortieren (Ursache im Code? -> Test + Fix, `refresh --dry-run`); Empfehlung je Zeile in `data/<album>/finding_hints.csv` (`recipe,line,decision,replacement,reason`, decision `ok`/`fix`; Ersatzzeile vorher im Probelauf prüfen - Kommas nur in Klammern, „Salat, gemischt (…)“ wurde zum Lebensmittel „Salat, gemischt“, richtig: „Salat (gemischt; …)“), zu jedem neuen Lebensmittel in `food_hints.csv` (`name,decision,target,note,reason`, decision `keep`/`map`/`rename`); optionale Spalte `ask` = `ja`: Empfehlung steht, Nutzer soll entscheiden. Was ohne Eintrag bleibt, fragt die Seite oben ab. Dann Seite neu erzeugen | `mise run kochbuch -- review-foods "<album>"` |
| 7 | Nutzer | Nur wenn `review-foods` Fälle ohne geprüfte Empfehlung meldet: `data/<album>/pruefung.html` (oben nur diese Fälle, Empfehlung vorausgewählt, Geklärtes eingeklappt), unten `pruefung-freigabe.csv` herunterladen. Ist alles geklärt, gibt es keine Seite (Nutzerwunsch 03.12.2026) | – |
| 8 | Claude | Freigabe übernehmen bzw. ohne Seite die Empfehlungen; zerlegt betroffene Rezepte selbst neu (`refresh`) | `… freigabe "<album>"` (jüngste Freigabe im Downloadordner) oder `… review-foods "<album>" --apply empfehlungen` |
| 9 | beide | Schritte 6-8 höchstens noch einmal; dann Nutzer-OK für den Rest (Guthaben!) | – |
| 10 | Claude | **Rest automatisch** in Batches, hält bei zu vielen Rezepten mit Funden (ein Viertel des Batches) 🌐 | `… import "<album>" --portionen N --batch-size 25 --batch 1` |
| 11 | beide | einmal am Ende: Schritte 6-8 für alle neuen Lebensmittel und Funde | – |
| 12 | beide | Nutzer: Stichprobe in Mealie. Passt sie, nimmt Claude `ungeprüft` und `Batch N` von allen Rezepten (Abschnitt „Rückgängig machen“) | `mise run kochbuch -- freigeben "<album>" --dry-run`, dann ohne |

Regeln dabei:

- Korrekturen an Rezeptzeilen nur über `line_fixes.csv` (Prüfseite) und `refresh`, nie von Hand
  in Mealie und nicht per Rückbau + Neuimport (liest das Foto neu, Ergebnis weicht ab).
- Notizen, Portionen oder Foto nach dem Import korrigiert? In `recipes.csv` ändern und mit `sync`
  nachtragen, nicht von Hand in Mealie.
- Neue Einheit angelegt? Betroffene Rezepte mit `refresh --only … --neu-fragen`, sonst bleibt die
  gespeicherte Parser-Antwort (z. B. „Knolle“ statt „Rolle“).
- Erst `--dry-run`, dann schreiben; destruktive Schritte (`rollback`) nur nach Freigabeliste.

## 1. Fotos laden und analysieren

```sh
mise run kochbuch -- albums                       # Albumnamen prüfen
mise run kochbuch -- fetch "Kochbuch: Pilot"      # Vorschaubilder nach data/<album>/previews
mise run kochbuch -- analyze "Kochbuch: Pilot" --limit 10   # erst ein paar Seiten testen
mise run kochbuch -- analyze "Kochbuch: Pilot"    # Rest (bereits analysierte werden übersprungen)
```

Verkehrt herum gespeicherte Fotos (Immich zeigt sie auf dem Kopf) vor `analyze` in die
Drehliste `data/<album>/rotate.csv` eintragen (`pages,degrees`, z. B. `P200-P273,180`; Grad gegen
den Uhrzeigersinn, leer = 180) und `fetch` erneut aufrufen: Es dreht die Vorschaubilder, das
Original bleibt in `previews-original/` (Zeile streichen + `fetch` stellt es wieder her). Labels
wie auf der Prüfseite (Aufnahmereihenfolge) - kommen ältere Fotos dazu, verschieben sie sich.
`analyze` erkennt Seiten auf dem Kopf selbst (`upside_down`), trägt sie in die Drehliste ein,
dreht sie und analysiert sie neu. Reine Bildseiten zeigen keine Schrift: Sie werden nur gedreht,
wenn die nächsten Textseiten davor und danach beide auf dem Kopf stehen - eine Bildseite am Rand
eines verdrehten Bereichs von Hand prüfen.

`analyze` (Bildmodell, `vision.py`) liest pro Foto: Seitentyp, Seitenzahl, Titel, Zutaten,
handschriftliche Notizen, Rahmen von Gericht und gedrucktem Foto, gedruckte Portionen
(`servings`), Lesbarkeit (`text_legible`), gedruckter Fotohinweis wie „Abbildung siehe
folgende Doppelseite“ (`photo_reference`; `group` setzt damit das Foto, Seitenzahl der Bildseite
aus den Nachbaraufnahmen geschätzt). Analysen ohne aktuelle Felder werden automatisch neu
erstellt. Fotos, die schon in einem anderen Album analysiert wurden (z. B. ein Testlauf), werden
kostenlos übernommen (`from_other_album`). Läuft mit 4 Anfragen parallel, ca. 55 Fotos/min.

## 2. Zuordnen und prüfen

```sh
mise run kochbuch -- group "Kochbuch: Pilot" --portionen 2   # Zuordnung + review.html, notizen.html
```

`group` bildet die Rezepte und ordnet die Gerichtsfotos zu (gedruckte Seitenzahl, Titel auf der
Bildseite, Bildmodell-Abgleich Foto ↔ Zutaten, zeitliche Nähe), erschließt die Seitenzahlen der
Bildseiten und meldet nur echte Lücken. Außerdem:

- Neu fotografierte Seiten (gleiche Seitenzahl, bei unlesbarer Seitenzahl gleicher Titel)
  ersetzen die alte Aufnahme an ihrem Platz; Doppelauslösungen (gleicher Typ in derselben
  Sekunde) zählen einmal.
- Notizen werden nachgelesen und nach Art getrennt (Bewertung/Zutaten/Zubereitung/Notiz).
  Post-its: Bewertung nur Smiley oder Grumpy, bei zwei Meinungen je ein Gesicht mit
  Initialen/Namen -> Tag `lecker` / `nicht unser Geschmack` / `umstritten`.
- Unscharfe Textseiten -> Rezept orange markiert, Seite neu fotografieren und ins selbe Album.
- Zuschnitt des Gerichts nach `crops/` (siehe unten).

`review.html` gibt es nur, wenn etwas zu entscheiden ist. Aufbau wie alle Prüfseiten
(`pruefseite.py`): oben die Rezepte mit offener Frage (unsichere Foto-Zuordnung, mehrere Rezepte auf
einer Seite, unscharfe Textseite), Empfehlung vorausgewählt (Passt/Auslassen, Foto, Teller), große
Bilder (Klick vergrößert); darunter wenige Beispiele, der Rest eingeklappt. Unten „Fertig“ lädt
`review-freigabe.csv` herunter; `mise run kochbuch -- freigabe "<album>"` übernimmt die jüngste
Freigabe aus dem Downloadordner (Seite am Dateinamen erkannt; gleichwertig
`review-freigabe "<album>" <datei>`) und schreibt sie in
`data/<album>/recipes.csv`. Von Hand lässt sich dort ändern:

- `photo_page`: Foto ändern (Labels wie `P017` aus der Prüfseite)
- `verdict`: Bewertungs-Tag (`lecker`, `nicht unser Geschmack`, `umstritten` oder leer)
- `notes`: Notizen als `Art (Person): Text`, mehrere mit ` | ` getrennt
- `servings`: Portionen - vorbelegt, wenn sie auf der Seite stehen („Für 4 Personen“); leer =
  Standard des Buchs (`--portionen` bei `group`/`run` oder beim Import, gemerkt in `book.json`)
- `status`: `skip` lässt das Rezept beim Import aus

Existiert `recipes.csv` schon, schreibt `group` den neuen Vorschlag nach
`recipes.suggested.csv`; Korrekturen von Hand gehen so nicht verloren. `group` gleicht zu dritt
ab: `recipes.base.csv` ist der Vorschlag, aus dem `recipes.csv` entstand. Felder, die nur der neue
Vorschlag geändert hat (nicht du), und neue Rezepte (neu fotografierte Seiten) nennt `group` als
„übernehmbar“; `group --vorschlag-uebernehmen` schreibt sie in `recipes.csv`. Von beiden
geänderte Felder sind Konflikte und bleiben. Verschieben sich die Rezept-IDs (neue Seite
mittendrin), gleicht `group` nicht ab - dann von Hand. Die Prüfseite zeigt dann
den Stand von `recipes.csv` (ausgelassene Rezepte grau, getauschte Fotos „per Hand“); nach einer
Korrektur also `group` erneut laufen lassen (kostet dank Zwischenspeicher nichts). Passt der
Titel einer Zeile nicht mehr zum Vorschlag, wird sie mit Warnung nicht angezeigt.

**Notizen gegenlesen (`notizen.html`):** Handschrift liest das Bildmodell oft falsch (Buch 2:
„Seelachs-“ statt „Seehasenrogen“, „Hlg.“ statt „Allg.“, „8“ statt „4 Pers.“). Die Seite zeigt
die Notizen jedes Rezepts so, wie sie nach Mealie gehen, neben den Fotos von Text- und
Bildseite, und markiert typische Lesefehler: unleserliche Stellen, Personenzahl (gehört in
`servings`), unbekannte Abkürzungen, Zahl vor einem Symbol (oft nur ein Strich). Inhaltliche
Lesefehler findet keine Regel - deshalb jede Notiz kurz am Foto vergleichen. Die Seite gibt es nur
bei offenen Hinweisen; pro Rezept eine Portionen-Auswahl (gedruckte oder eingetragene Portionen
haben Vorrang, die Notiz ist dann meist ein Tipp; nur beim Standard des Buchs wird die Zahl aus
der Notiz empfohlen) und die Notizen als Textfeld, eine pro Zeile. Den Standard kennt die Seite,
wenn `group`/`run` mit `--portionen N` lief (gemerkt in `book.json`, `import` nimmt ihn dann ohne
erneute Angabe). Unten „Fertig“ lädt `notizen-freigabe.csv` herunter; `freigabe "<album>"` schreibt
Portionen und Notizen in `recipes.csv`, vermerkt „Notizen geprüft“ und schreibt die Seiten neu.

### Zuschnitt (`crop.py`)

Fotokante über die ganze Fotohöhe verfolgt (scharfe gedruckte Kante, auch vor verschattetem
Papier am Falz), robuste, fast gerade Linie pro Seite; der Zuschnitt bleibt über seine ganze
Länge innerhalb. Die Kante schlägt den (oft zu großen) Gerichtsrahmen des Modells bis MAX_CUT
15 %. **Immer 4:3** (Nutzerentscheidung: lieber Gericht oben/unten kürzen als Hochformat, das
Mealie selbst mittig zuschnitte). Post-its nur außerhalb des Gerichts und innerhalb der
Fotokante. Weißabgleich am Papier + leicht tieferer Schwarzpunkt.

Zuschnitte werden gemerkt (`crops/*.key`: Seitenfoto, Rahmen, Code von `crop.py`). Die
Kantensuche kostet ca. 4 s pro Foto (erstes `group` eines Buchs ca. 15 min), ein erneutes
`group` dauert 1 s.

## 3. Importieren

Mealie-Token in `.env` (siehe `.env.example`).

```sh
mise run kochbuch -- import "Kochbuch: Pilot" --dry-run       # zeigt, was angelegt würde (inkl. Portionen)
mise run kochbuch -- import "Kochbuch: Pilot" --only R001     # erst ein Rezept testen
mise run kochbuch -- import "Kochbuch: Pilot" --limit 50 --batch 2   # Batch 2 (die ersten 25 sind schon importiert)
mise run kochbuch -- import "Kochbuch: Pilot"                 # Rest (Importiertes wird übersprungen)
mise run kochbuch -- import "Kochbuch: Pilot" --batch-size 25 --batch 2   # alle übrigen, Batch 2, 3, ...
```

Was der Import macht (`importer.py`, Plan aus `recipes.csv` in `planning.py`, Zutaten in
`ingredients.py`, Dubletten in `web_copy.py`, API in `mealie.py`):

- KI-Import in Mealie aus den Textseiten (`createNewOrganizers=false`), Zuschnitt als Bild,
  keine Zeitangaben. Abkürzungen im Titel korrigiert („Blt“ -> „BLT“).
- Tags `Buch: <album>` und `ungeprüft` (plus Bewertung, mit `--batch N` auch `Batch N` zum
  Filtern in Mealie), Notiz „Quelle“ mit Seitenzahl, die Post-it-Notizen (Notizen gleicher
  Überschrift werden zu einer zusammengefasst).
- Portionen: Wert in `recipes.csv` vor Angabe auf der Seite vor `--portionen N` (Standard des
  Buchs). Ohne alles bleibt, was Mealies KI gelesen hat; der Probelauf zeigt solche Rezepte als
  „ohne Portionen“.
- Zutaten: Mealies Parser plus eigene Reparaturen, siehe [zutaten-regeln.md](zutaten-regeln.md).
- Dubletten (Rezept gibt es schon in Mealie, z. B. von einer Webseite): Der Import legt trotzdem
  die Buchfassung an (Nutzer, 02.12.2026: Web-Fassungen haben 4 Portionen und schlechter
  zerlegte Zutaten). Am Ende sucht die **Dubletten-Prüfung** (`duplicates.py`) jedes neue Rezept
  unter den übrigen Rezepten in Mealie: Titel ab 0,9 ähnlich (ohne Akzente; Titelanfang vor „–“
  oder alle Wörter im längeren Online-Titel zählen) **und** mindestens die Hälfte der
  Lebensmittel gleich (ohne Salz, Pfeffer, Öl, Zucker, Butter, Wasser). Rezepte anderer Bücher
  zählen nicht (eigene Buchrezepte, beide bleiben). Jeder Fund kommt mit dem `dublette`-Befehl;
  dem Nutzer vorlegen, dann umstellen (unten). Der Probelauf zeigt vorher Titeltreffer als
  „mögliche Dublette“; nachträglich: `mise run kochbuch -- dubletten "<album>"` (nur lesen).
  Geprüft am Bestand: die 10 Dubletten aus Buch 1 erkannt (Lebensmittel 0,57-1,00), kein
  Fehlalarm (ähnliche Titel, andere Rezepte: höchstens 0,27).
- **Dubletten ersetzen (`dublette`):** Buchfassung bleibt; sie übernimmt von der Web-Fassung
  Tags, Kategorien, Quell-Link, Nährwerte, eigene Notizen, Bewertung/Favorit des Nutzers und
  Essensplan-Einträge und das Bild (Nutzer: dasselbe Foto, online schärfer; Buchfoto in
  `dubletten-backup-<slug>-buchfoto.webp`, zurück mit `sync --foto`), dann wird die Web-Fassung
  gesichert (`dubletten-backup.json`, Bild daneben) und gelöscht; der Zähler „(1)“ im Namen fällt
  weg. Erneuter Aufruf nach dem Ersetzen trägt nur das Web-Bild nach. Ohne Quell-Link bleibt das
  Buchfoto (dann war die „Web-Fassung“ ein früherer Foto-Import der Buchseite, z. B. R188). Destruktiv: vorher Mealie sichern.
  War das Rezept nur ergänzt (`merged`), zwei Aufrufe: der erste setzt die Web-Fassung exakt
  zurück und legt die Buchfassung an (🌐, `ungeprüft`; danach Einleitung über `descriptions
  --only`, `descriptions.csv`, `sync --nur-buchdaten`), der zweite ersetzt nach der Prüfung.
  ```sh
  mise run kochbuch -- dublette "<album>" R170 <slug-der-web-fassung> --dry-run
  mise run kochbuch -- dublette "<album>" R006 <slug-der-web-fassung> --portionen 2   # Schritt 1 bei merged
  ```
  Rollback eines so ersetzten Rezepts warnt: die Web-Fassung kommt nur aus der Sicherung bzw.
  dem Mealie-Backup zurück. Bewertungen anderer Nutzer kann der API-Schlüssel nicht lesen (403).
- Am Ende: neu angelegte Lebensmittel/Einheiten auflisten, freigegebene Namenskorrekturen
  anwenden (`name_fixes.csv`, siehe [stammdaten.md](stammdaten.md)) und die Zutaten prüfen
  (unten). Neue Lebensmittel ansehen; soll eins auf ein vorhandenes zeigen, `food_aliases.csv`
  ergänzen.

Was schon importiert ist, steht in `data/<album>/imported.json`.

**Batches und lange Läufe:** Große Bücher in Batches von ca. 25 Rezepten importieren. Mit
`--batch-size 25` laufen alle übrigen Rezepte in Batches nacheinander (Schlagwort `Batch N` ab
`--batch`, Standard 1); nach jedem Batch prüft der Import dessen Zutaten und hält an, wenn mehr
als `--halt` Rezepte Funde haben (Standard: ein Viertel des Batches, mindestens 3; nach dem
letzten Batch nie - Funde werden ohnehin mit `review-foods` geklärt, Anhalten nur bei
systematischen Fehlern). Neue Lebensmittel danach einmal gesammelt mit `review-foods` freigeben.
Lange Läufe brechen nicht ab, wenn das Claude-Kontingent während des Laufs voll wird: Der Import ist
ein eigener Prozess und spricht nur mit Mealie und OpenAI, Claude antwortet dann nur nicht, bis
das Kontingent erneuert ist. Das Terminal mit Claude Code dabei offen lassen. Bricht ein Lauf
trotzdem ab, macht der nächste Aufruf dort weiter (`imported.json`); nur ein Rezept, das gerade
angelegt wurde, kurz in Mealie prüfen.

## 4. Zutaten prüfen

Läuft nach jedem Import automatisch, einzeln mit:

```sh
mise run kochbuch -- audit "Kochbuch: Pilot"            # alle neu angelegten Rezepte
mise run kochbuch -- audit "Kochbuch: Pilot" --only R013
```

Vergleicht jede Originalzeile mit dem, was in Mealie daraus wurde: kein Lebensmittel, Text
verloren, Alternative oder Spanne fehlt, Menge fehlt, Einheit doppelt im Hinweis, mehrere
Zutaten in einem Namen, zweifelhafter Pluralname. Ergebnis: `audit.json` und die Funde einzeln in
der Konsole (bei vielen gekürzt). Eine eigene Seite gibt es nicht mehr (19.12.2026): Was der
Nutzer entscheiden soll, kommt mit Empfehlung auf `pruefung.html` (`review-foods`). Nur lesend.

## 5. Zutaten neu zerlegen (`refresh`)

Nach einer Freigabe (neue Lebensmittel, Zuordnungen, Einheiten) oder einer Zeilenkorrektur
werden nur die Zutaten der betroffenen Rezepte neu zerlegt - das Rezept bleibt, das Foto wird
nicht neu gelesen. `review-foods --apply` macht das für die betroffenen Rezepte selbst.

```sh
mise run kochbuch -- refresh "Kochbuch: Pilot" --only R172 --dry-run   # zeigt Änderungen, legt nichts an
mise run kochbuch -- refresh "Kochbuch: Pilot" --only R172
mise run kochbuch -- refresh "Kochbuch: Pilot" --only R166 --neu-fragen # Parser neu fragen (neue Einheit)
```

- Nur Rezepte mit Tag `ungeprüft`; geprüfte (evtl. von Hand geänderte) bleiben unangetastet.
  `--force` zerlegt auch geprüfte neu, nur mit `--only`: vorher `--dry-run` - die Regeln haben
  sich seit Buch 1 geändert, auch andere Zeilen können sich ändern (Verschlechterungen mit einer
  Zeilenkorrektur auf dem alten Stand halten, z. B. R077 „frischer Ingwer“).
- Die alten Zutaten stehen vorher in `data/<album>/refresh-backup.json`; danach entfernt es
  vom Import angelegte Lebensmittel, die nichts mehr verwendet.
- **Zeilenkorrekturen** (z. B. Druckfehler im Buch) in `data/<album>/line_fixes.csv`
  (`recipe,line,replacement`, z. B. `R172,150 Kohlrabi,150 g Kohlrabi`). Import und `refresh`
  zerlegen den Ersatz, `originalText` zeigt weiter den Buchtext. Nicht von Hand in Mealie
  ändern: Das ginge beim nächsten `refresh` oder Neuanlegen verloren.
- **Parser-Zwischenspeicher** `data/parser-cache.json` (alle Bücher): Mealies Parser antwortet
  nicht immer gleich; mit dem Speicher bekommt dieselbe Zeile immer dieselbe Antwort, und ein
  `refresh` ändert nur, was die Freigabe betrifft. Gespeicherte IDs werden über den Namen neu
  nachgeschlagen. Nach einer neuen Einheit `--neu-fragen` (sonst bleibt z. B. „Knolle“ statt
  „Rolle“).


### Zutatenliste selbst lesen (`zutaten-lesen`)

Manchmal liest Mealies KI die gedruckte Zutatenliste nicht und sammelt die Zutaten aus der
Zubereitung (Buch 5: „Kardamomkapseln“, „etwa ½ TL Kardamomsamen“, „1 Prise Kardamom“ statt „8
Kardamomkapseln (oder ½ TL gemahlener Kardamom)“; kleine Schrift auf weit fotografierten
Doppelseiten). Die Zutatenprüfung meldet das als „Zutaten aus Zubereitung?“ (mindestens die
Hälfte der Zeilen ohne Menge). Dann liest das Bildmodell die gedruckte Liste selbst (hohe
Detailstufe, ca. 1 Cent pro Rezept, gespeichert in `data/<album>/zutatenlisten/`) und `refresh`
zerlegt sie statt der Zeilen in Mealie - Rezept, Notizen, Foto, Tags bleiben.

Der Import liest die gedruckte Liste solcher Rezepte nach jedem Batch gleich selbst. Stehen
Mealies Zeilen wörtlich darin oder hat das Rezept gar keine gedruckte Liste (Kurzrezepte), ist
es ein Fehlalarm und die Meldung entfällt (Buch 4 druckt oft Zutaten ohne Menge). Für die
übrigen nennt der Import den Befehl zum Ersetzen:

```sh
mise run kochbuch -- zutaten-lesen "Kochbuch: Pilot" --only R088,R116 --dry-run  # gelesene Liste + Änderungen
mise run kochbuch -- zutaten-lesen "Kochbuch: Pilot" --only R088,R116
```

## Kapitel (`chapters.csv`)

Steht oben auf den Rezeptseiten das Kapitel („Snacks, Salate, Starter“), bekommt jedes Rezept
den Tag `Kapitel: <Name>`. Die Seitenbereiche stehen in `data/<album>/chapters.csv`:

```csv
first_page,chapter
16,"Snacks, Salate, Starter"
76,Sushi & Rice Dishes
```

Ein Kapitel gilt ab `first_page` bis zum nächsten; maßgeblich ist die Spalte `page` in
`recipes.csv` (Rezepte ohne Seitenzahl bekommen keins). Anlegen: Kopfzeilen der Textseiten
ansehen (Claude liest die Vorschaubilder, kostet nichts). Ohne Datei: kein Kapitel-Tag.
Buch 1 (Schneller Teller) hat keine Kapitel-Kopfzeilen, ist aber nach Zubereitungszeit sortiert
(„15 Minuten · Fisch, Snack“ über jedem Rezept): dort sind die Kapitel `15 Minuten` … `35 Minuten`.

## Autor und Beschreibung (`authors.txt`, `descriptions.csv`)

`data/<album>/authors.txt` (ein Name pro Zeile) gibt jedem Rezept den Tag `Autor: <Name>`.
Die Beschreibung in Mealie ist der gedruckte Einleitungstext, wörtlich:
`descriptions` lässt ihn vom Bildmodell von den Textseiten lesen (gespeichert in
`data/<album>/intros/`, `--neu-lesen` fragt neu) und schreibt `descriptions.csv`
(`recipe_id,description`; ist die Datei schon da, nach `descriptions.suggested.csv`) und
`beschreibungen.html` gibt es nur bei offenen Fragen: Texte mit fremden Zeichen (Lesefehler) und
Claudes Fragen aus `description_hints.csv` (`recipe_id,reason`). Pro Text großes Seitenfoto neben
dem gelesenen Text im Textfeld; Empfehlung „übernehmen“, sonst „Mealie-Text behalten“. Darunter
wenige Beispiele, alle Texte eingeklappt. „Fertig“ lädt `beschreibungen-freigabe.csv` herunter;
`freigabe "<album>"` schreibt sie in `descriptions.csv` (behalten: Zeile entfernt), `sync
--nur-buchdaten` bringt sie nach Mealie.

- Lesefehler kommen vor (Thai-Zeichen, „wegöffeln“, „sonnengegriffenen“), auch Mealies KI
  liest manchmal besser: Wortunterschiede gegen das Seitenfoto prüfen und in `descriptions.csv`
  korrigieren. Die Seite zeigt den Inhalt von `descriptions.csv`, also das, was `sync` schreibt.
- Sammelseiten („Dreierlei Edamame“): jedes Unterrezept bekommt die gemeinsame Einleitung.
- Rezepte ohne Einleitung stehen nicht in der CSV; ihre Beschreibung bleibt.
- Beim Import wird die Beschreibung aus `descriptions.csv` gesetzt; fehlt sie, soll Mealies KI
  nur den gedruckten Text übernehmen (Hinweis im Prompt).

## Ergibt und Personen-Spannen (`yields.csv`)

Das Bildmodell liest bei `analyze` nur feste Personenzahlen („Für 4 Personen“). Ohne Zahl gälte
der Buch-Standard - bei Gebäck („Ergibt 15 Brownie-Cookies“) und Spannen („Für 6–8 Personen“)
falsch. `ergibt` liest für alle Rezepte ohne Personenzahl die Zeile nach (Zwischenspeicher
`yields/`, `--neu-lesen` fragt neu):

- Ergibt-Angaben kommen nach `data/<album>/yields.csv` (`recipe_id,quantity,text`; ist die Datei
  schon da, nach `yields.suggested.csv`). Import und `sync` setzen in Mealie „Ergibt“
  (`recipeYieldQuantity`, `recipeYield`) und keine Portionen; der Buch-Standard gilt für diese
  Rezepte nicht.
- Personen-Spannen nennt der Befehl nur: die kleinere Zahl von Hand in `recipes.csv`, Spalte
  `servings` (wie bei Zutaten-Spannen: Menge ist die kleinere Zahl).

## 6. Notizen, Portionen, Buchdaten, Foto nachtragen (`sync`)

Für Korrekturen nach dem Import (falsch gelesene Notiz, Portionen aus einer Notiz, vertauschtes
Foto, Kapitel): erst `recipes.csv` bzw. `chapters.csv` ändern, dann nachtragen - kein Rückbau,
die Zutaten bleiben.

```sh
mise run kochbuch -- sync "Kochbuch: Pilot" --portionen 2 --dry-run            # zeigt Unterschiede
mise run kochbuch -- sync "Kochbuch: Pilot" --portionen 2 --only R008
mise run kochbuch -- sync "Kochbuch: Pilot" --portionen 2 --only R036,R037 --foto  # Bild neu setzen
```

- Ersetzt die Notizen ab der letzten „Quelle“ (Quelle + handschriftliche Notizen); was Mealie
  davor aus dem Buch übernommen hat (Infokasten, Tipp), bleibt. Gleiche Überschriften werden
  eine Notiz mit Aufzählung.
- Portionen wie beim Import (`servings` vor Seite vor `--portionen`). Bild nur mit `--foto` und
  `--only`. Bei geändertem Foto wird die Fotoseitenzahl der Quelle aus den Nachbarseiten
  erschlossen.
- Bewertungs-Tag (`verdict`: lecker, nicht unser Geschmack, umstritten) wie in `recipes.csv`,
  z. B. wenn ein Post-it mit dem Foto einem anderen Rezept gehört; nicht mit `--nur-buchdaten`.
- Buchdaten: Kapitel-Tag (fehlender kommt dazu; jedes andere Kapitel geht - auch eins, das
  Mealies KI beim Import aus den vorhandenen Tags gewählt hat -, außer Kapiteln von Büchern, die
  das Rezept als Dublette ergänzt haben; bei einer ergänzten Dublette gehen nur andere Kapitel
  des eigenen Buchs), Autor-Tags (nur ergänzt, nie entfernt) und Beschreibung aus
  `descriptions.csv`. Ohne die Dateien bleibt alles. Der Import entfernt von der KI gewählte
  Kapitel-/Autor-Tags gleich selbst.
- Nur Rezepte mit Tag `ungeprüft`; geprüfte nur mit `--force`. Ausnahme `--nur-buchdaten`
  (alter Name `--nur-kapitel`): ändert nur Buchdaten, auch bei geprüften Rezepten; bei ergänzten
  Dubletten nur die Tags, nicht ihre Beschreibung (Rollback bleibt exakt, neue Tags räumt
  `rollback` mit ab).
- Alter Stand (Notizen, Tags, Beschreibung) vorher in `data/<album>/sync-backup.json`, ein
  ersetztes Bild in `sync-backup/`.

## Rezepte ohne Buch (`quelle-web`)

Jedes Rezept ohne `Buch: …` mit Quell-Link bekommt das Schlagwort `Quelle: Web` (Nutzer,
02.12.2026: 148 Rezepte, v. a. Effilee/Spiegel, Chefkoch). Rezepte ohne Buch und ohne Link
meldet der Befehl nur. Nach neuen Web-Importen in Mealie wiederholen; Tags vorher in
`data/quelle-web-backup.json`.

```sh
mise run kochbuch -- quelle-web --dry-run
mise run kochbuch -- quelle-web
```

## Rückgängig machen

Vorher am besten ein Backup in Mealie (Admin → Backups).

```sh
mise run kochbuch -- rollback "Kochbuch: Pilot" --dry-run    # zeigt, was gelöscht würde
mise run kochbuch -- rollback "Kochbuch: Pilot" --only R001
mise run kochbuch -- rollback "Kochbuch: Pilot"              # alle Rezepte dieses Albums
```

Ziel ist immer **exakt** der Zustand vor dem ersten Import des Albums (Nutzeranforderung):

- Neu angelegte Rezepte werden gelöscht - aber nur, solange sie den Tag `ungeprüft` tragen
  (wer ein Rezept geprüft und den Tag entfernt hat, behält es; `--force` löscht trotzdem).
- Dubletten wurden nur um Buch-Tag, Bewertung und Notizen ergänzt. Der Import speichert vorher
  einen Schnappschuss; der Rollback setzt Tags und Notizen darauf zurück und vergleicht danach
  alle Felder (`importer.comparable`). Wurden Tags/Notizen seit dem Import von Hand geändert,
  bleibt das Rezept unangetastet (`--force` setzt trotzdem zurück).
- Vom Import angelegte Tags, Lebensmittel und Einheiten werden entfernt, sobald sie nichts mehr
  verwendet; was es vorher schon gab, bleibt.
- Zum Schluss vergleicht der Rollback alle Rezepte, Tags, Lebensmittel und Einheiten mit dem
  Stand vor dem ersten Import (`baseline.json`) und meldet jede Abweichung.

**Freigeben** (`freigeben`, nach der Stichprobe des Nutzers): nimmt `ungeprüft` und `Batch N`
von allen Rezepten des Buchs, auch `Batch N` von ergänzten Dubletten; die Tags stehen vorher in
`ungeprueft-backup.json`. Leere Batch-Tags werden gelöscht und die Rollback-Fingerabdrücke der
Dubletten nachgeführt, damit der Rollback sie weiter als unverändert erkennt. Danach lassen
`refresh`, `sync` und `rollback` die Rezepte ohne `--force` in Ruhe. Mit `dublette` ersetzte
Web-Fassungen holt der Rollback nicht zurück (er warnt; Inhalt in `dubletten-backup.json`).

Nicht wiederherstellbar ist nur Mealies eigene Buchhaltung bei ergänzten Rezepten: der
Zeitpunkt „zuletzt geändert“ und die internen IDs der Zubereitungsschritte (Mealie vergibt sie
bei jedem Speichern neu, Text und Reihenfolge bleiben gleich). Namenskorrekturen in den
Stammdaten sind unabhängig vom Rollback (der vergleicht Zutaten nur über die IDs).

## Kosten (gpt-6-luna)

- Analyse: eine Anfrage pro Foto mit hoher Bilddetailstufe, ca. 0,06 Cent (Buch mit 400 Fotos:
  ca. 0,25 $).
- Foto-Zuordnung und Notizen: deutlich weniger (Buch: ca. 2-3 Cent).
- Import: ca. 1 Cent pro Rezept.
- Ergebnisse werden in `data/` zwischengespeichert; Wiederholungen kosten nichts.
- Die Statuszeile zeigt die OpenAI-Kosten des Tages („heute 52 ct“) aus `data/costs.jsonl`: eine
  Zeile je Anfrage, direkte Anfragen nach Tokens, Anfragen über Mealie geschätzt (Mealie meldet keine
  Tokens; `EST_CREATE`/`EST_PARSE` in `mealie.py`) - dann mit „~“. Das echte Guthaben sieht nur der Nutzer.

## Daten

`data/` ist in `.gitignore` - Buchseiten und Analysen bleiben lokal. An OpenAI gehen nur die
Vorschaubilder (Immich-Preview, ohne EXIF/GPS).

**Sicherung:** `data/` ist die einzige Kopie der Korrekturen (`line_fixes.csv`, `recipes.csv`,
`descriptions.csv`, `chapters.csv`), der Zustandsdateien (`imported.json`, Sicherungen) und der
Vorschaubilder - die Fotos in Immich dürfen danach weg (Nutzer, 02.12.2026: Bücher sind da,
Fotos jederzeit neu machbar). `mise run backup-data` sichert `data/` mit restic verschlüsselt in
`<KOCHBUCH_BACKUP_DIR>/restic` (Pfad in `mise.local.toml`, nicht im Repo; z. B. ein mit einem
Cloud-Speicher synchronisierter Ordner - deshalb verschlüsselt). Passwort: Zeile
`RESTIC_PASSWORD=…` in `.env` (trägt der Nutzer ein, Kopie im Passwortmanager; das Skript liest
nur diese Zeile). Danach dünnt es alte Schnappschüsse aus: die letzten 10, dazu je der letzte von
14 Tagen, 8 Wochen, 24 Monaten und 5 Jahren (gezählt werden nur Zeiträume mit Sicherung, Pausen
kosten nichts). Nur an ruhigen Punkten aufrufen, nie während eines Laufs: Mitten im Import sind die Zustandsdateien halb geschrieben.

```sh
mise run backup-data -- init            # einmalig: Repository anlegen
mise run backup-data -- --dry-run       # Probelauf
mise run backup-data                    # Schnappschuss
mise run backup-data -- snapshots       # Schnappschüsse ansehen; "check" prüft das Repository
mise run backup-data -- restore /tmp/wiederherstellung   # letzten Stand zurückholen (nie direkt nach data/)
mise run backup-data -- restore /tmp/w --include data/<buch>/recipes.csv   # nur eine Datei
```

**Fotos nach Abschluss eines Buchs löschen** (macht der Nutzer selbst; der Immich-Key des Tools
darf nur lesen). Danach geht `fetch` für das Buch nicht mehr; fehlt später eine Seite, wird sie neu
fotografiert. Reihenfolge:

1. Voraussetzung: Buch freigegeben (kein `ungeprüft`), keine offene Handarbeit, die neue
   Vorschaubilder bräuchte.
2. Vollständigkeit prüfen: Zahl der Dateien in `data/<buch>/previews/` = Zahl der Einträge in
   `assets.json`.
3. `mise run backup-data`, dann `mise run backup-data -- check`.
4. Warten, bis der synchronisierte Sicherungsordner hochgeladen ist.
5. Immich im Browser: Album öffnen, alle Fotos auswählen (erstes anklicken, Shift + letztes),
   löschen (Papierkorb). Danach das leere Album löschen - Album allein löschen lässt die Fotos
   stehen.
6. Handy: Ist in der Immich-App das Löschen auf dem Server gelöschter Fotos auch auf dem Gerät
   eingeschaltet, sind sie schon weg; sonst dort vom Gerät löschen. Erst Server, dann Handy, damit
   bis zuletzt eine Kopie bleibt.
7. Papierkorb in Immich leert sich nach 30 Tagen von selbst (bis dahin wiederherstellbar).
8. In `CLAUDE.md` (Stand) eintragen, welche Bücher an welchem Tag gelöscht wurden.
