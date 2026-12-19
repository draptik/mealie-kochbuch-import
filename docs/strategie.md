# Strategie: Kochbücher aus Fotos nach Mealie importieren

Ziel: ganze, bereits abfotografierte Kochbücher mit möglichst wenig
Handarbeit als Rezepte in Mealie haben - inklusive Rezeptbild. Erst ein Buch (ca. 400 Seiten),
danach weitere.

## Ausgangslage

- Einzelimport über die Mealie-Oberfläche ("Mit KI importieren", zwei Bilder: Fotoseite +
  Rezeptseite) funktioniert gut: Zutaten und Arbeitsschritte wurden sehr gut erkannt.
  Kosten ca. 1 Cent pro Rezept (gpt-6-luna).
- Die Fotos liegen in Immich, Dateinamen sind nur Handy-Zeitstempel.
- Beim Fotografieren wurde der Seitenreihenfolge nach geblättert - das ist aber nicht garantiert.
- Bildseiten haben oft keine gedruckte Seitenzahl.

Das eigentliche Problem ist also nicht die Texterkennung, sondern die **Zuordnung**: welche
Fotos gehören zu welchem Rezept?

## Grundidee

Für jeden Schritt das günstigste Werkzeug: Ordnung aus den Seiten selbst gewinnen statt aus
Dateinamen, das Bildmodell nur dort einsetzen, wo es Information liefert, und den Menschen nur
für die unsicheren Fälle.

1. **Ein Immich-Album pro Buch** (einziger Handgriff in Immich). Die Fotos eines Buchs liegen
   zeitlich beieinander, auch wenn sie innerhalb des Buchs durcheinander sind.
2. **Analyse jeder Seite** mit einem günstigen Bildmodell: Seitentyp (Rezept, Rezept mit Foto,
   Bildseite, Fortsetzung, sonstiges), gedruckte Seitenzahl, Titel, Hauptzutaten.
3. **Zuordnung** über mehrere Hinweise (siehe unten).
4. **Prüfseite** (HTML mit Vorschaubildern) und eine CSV, in der nur Ausnahmen korrigiert werden.
5. **Import über die Mealie-API** (`POST /api/recipes/create/ai`, mehrere Bilder pro Rezept -
   derselbe Weg wie der KI-Import in der Oberfläche).

## Zuordnung der Seiten

Sortiert wird nach der **gedruckten Seitenzahl**, nicht nach dem Zeitstempel. Textseiten tragen
fast immer eine Seitenzahl; damit sind Rezeptseiten, Fortsetzungen und Doppelaufnahmen
eindeutig.

Für **Bildseiten ohne Seitenzahl** werden mehrere Hinweise kombiniert, der stärkste zuerst:

| Hinweis | Aussagekraft |
|---|---|
| Titel auf der Bildseite | eindeutig, wenn vorhanden |
| Bildmodell: Foto gegen Zutatenlisten der Kandidaten | sehr gut bei verschiedenen Gerichten, unsicher bei ähnlichen (zwei Kuchen hintereinander) |
| Zeitliche Nähe der Aufnahme | grenzt auf 2-3 Kandidaten ein (Bildseite meist direkt vor/nach der Rezeptseite fotografiert) |
| Lücke in den Seitenzahlen | Fehlt S. 45 zwischen 44 und 46, ist 45 vermutlich eine Bildseite; bei festem Buchlayout (z. B. Foto immer links) ist klar, zu welchem Rezept |

Ergebnis pro Bildseite: ein Vorschlag mit Konfidenz.

- Alle Hinweise stimmen überein → automatisch übernommen.
- Widerspruch oder geringe Konfidenz → auf der Prüfseite markiert, mit Vorschlag.
- Nicht zuordenbar → Liste "Fotos ohne Rezept". Das Rezept wird trotzdem importiert, das Bild
  lässt sich später in Mealie hochladen. Kein Rezept bleibt hängen.

Nebeneffekt: Lücken in den Seitenzahlen, die keine Bildseite erklärt, zeigen **nicht
fotografierte Seiten**.

## Import nach Mealie

- Tags pro Rezept: `Buch: <Titel>` und `ungeprüft`, Seitenzahl in der Notiz „Quelle“.
- Nach der Stichprobe nimmt `freigeben` den Tag `ungeprüft` von allen Rezepten des Buchs.
- Rezeptbild: Mealie kann Bilder nur im Import-Dialog zuschneiden, nicht nachträglich. Das
  Tool schneidet deshalb vor dem Upload lokal zu (Fotokante plus Gerichtsrahmen des Bildmodells,
  `crop.py`). GPS-Metadaten gehen nicht mit (es werden nur Immich-Vorschaubilder
  verwendet).

## Das Mealie-Kochbuch-Feature

Ein "Kochbuch" in Mealie ist **kein Behälter** für importierte Rezepte, sondern eine
gespeicherte, gefilterte Ansicht (nach Tags, Kategorien, Werkzeugen ...), die als eigene Seite
in der Seitenleiste erscheint.

Verwendung hier:

- Pro echtem Buch ein Mealie-Kochbuch mit Filter auf den Tag `Buch: <Titel>` → jedes Buch
  erscheint als eigene Seite.
- Zusätzlich thematische Kochbücher quer über alle Bücher ("Unter der Woche", "Backen") - dafür
  ist das Feature eigentlich gedacht.

## Kosten

Grob 1,50-2 $ für ein Buch mit 150 Rezepten; Einzelheiten in [ablauf.md](ablauf.md), Abschnitt
Kosten. Zwischenergebnisse werden gespeichert, Wiederholungen kosten nichts. Das Guthaben ist
prepaid ohne Auto-Recharge - das harte Limit.

## Für künftige Bücher

**Doppelseiten fotografieren** (Foto- und Rezeptseite auf einem Bild). Dann entfällt die
Zuordnung komplett; das Rezeptbild wird beim Import aus der Doppelseite ausgeschnitten.

## Vorgehen

### Phase 1: Testlauf `Kochbuch-Test` (abgenommen 28.11.2026)

Ausschnitt des ersten Buchs (46 Fotos, S. 28-73, 22 Rezepte), komplett importiert. Zweck: das
Verfahren abnehmen, nicht die Rezepte behalten.

- Der Nutzer prüft jedes Rezept in Mealie. Jeder Fund wird an der Ursache behoben (Code, Test,
  ggf. `food_aliases.csv` / `name_fixes.csv`), betroffene Rezepte werden neu importiert.
- Abgenommen, wenn der Nutzer alle 22 Rezepte ohne weitere Funde durchgesehen hat.

### Phase 2: Testlauf zurückbauen (erledigt 28.11.2026)

- `rollback "Kochbuch-Test" --force` (`--force`, weil geprüfte Rezepte das Tag `ungeprüft`
  nicht mehr tragen), danach meldet der Rollback den exakten Ausgangszustand (`baseline.json`).
- Bleibt: Code, `food_aliases.csv`, `name_fixes.csv` und die Freigabeliste neuer Lebensmittel
  (der echte Import legt sie wieder an, ohne erneute Freigabe).
- Die mit `fix-names` korrigierten Pluralnamen bleiben in Mealie (Nutzerentscheidung), kein
  `fix-names --undo`.

### Phase 2b: Stammdaten in Mealie aufräumen (erledigt 28.11.2026)

Nach dem Rückbau, vor dem ganzen Buch: Dann sind beim Buch-Import nur echte Neuheiten zu prüfen.

1. Alle Lebensmittel (ca. 3300) und Einheiten mit Name, Plural, Abkürzung, Aliassen und
   Verwendung erfassen.
2. Bildmodell schlägt in Paketen Korrekturen vor (reiner Text, ca. 5 Cent): falscher/englischer
   Plural, Stoffnamen ohne Plural, Einheiten ohne Singular.
3. Nutzer gibt auf einer Prüfseite frei (gruppiert, pro Zeile übernehmen/verwerfen).
4. Anwenden mit `fix-names` (gesichert, `--undo` exakt).

Umfang (mit dem Nutzer abgestimmt, 28.11.2026):
- Pluralnamen, Singular/Plural der Einheiten (rücknehmbar mit `fix-names --undo`).
- Englische Namen übersetzen (Umbenennung, rücknehmbar). **Eigennamen und im Deutschen übliche
  Fremdwörter bleiben** (Worcestershire-Sauce, Aceto Balsamico di Modena, Sambal Oelek,
  Sriracha, Pul biber, Miso, Tahini, Gin, Popcorn ...). Jeder Vorschlag mit Begründung,
  Nutzer entscheidet pro Zeile.
- Leerzeichen am Rand entfernen, wo es keinen gleichnamigen sauberen Eintrag gibt (8 Stück,
  z. B. „Cornflakes “, „ Butterschmalz“): reine Umbenennung.
- Dubletten zusammenführen mit Mealies `units/merge` bzw. `foods/merge` (hängt Rezepte um,
  löscht den doppelten Eintrag): EL -> Esslöffel, TL/tl -> Teelöffel, „ Butter“ -> Butter,
  weitere nach Prüfung. Vorher frisches Mealie-Backup; das Tool notiert, welche Rezeptzeilen
  umgehängt wurden, damit sich der Inhalt notfalls wiederherstellen lässt (nur die interne ID
  des gelöschten Eintrags wäre neu).
- Anzeige der Einheiten: Mealie-Schalter „Abkürzung verwenden“ pro Einheit („2 EL“ statt
  „2 Esslöffel“) - Nutzer entscheidet, jederzeit umschaltbar.
- Müll-Einheiten („kleine“, „g slices“, „tablespoon“, „tl“): betroffene Rezepte umhängen bzw.
  korrigieren, dann löschen.

Ergebnis (vorher Backup der Mealie-Instanz, jeder Schritt mit Prüfseite und Freigabe-Datei):
- `fix-names`: freigegebene Plural-/Namenskorrekturen (`name_fixes.csv`, ca. 2800 Zeilen),
  Sicherung `data/name-fixes-backup.json`.
- `merge`: 4 Einheiten (EL -> Esslöffel, TL/tl -> Teelöffel, tablespoon -> Esslöffel) und
  39 Lebensmittel-Dubletten (`merges.csv`), umgehängte Zeilen in
  `data/stammdaten/merge-log.json`.
- `reparse`: 145 alte Rezeptzeilen mit kaputten Lebensmitteln neu zerlegt, nur freigegebene
  Zeilen, Schnappschuss pro Rezept in `data/stammdaten/reparse-log.json`.
- Unbenutzte kaputte Einträge gelöscht: 154 Lebensmittel, 5 Müll-Einheiten, vollständig in
  `data/stammdaten/delete-log.json` (17 davon über die Freigabe hinaus; der Nutzer hat am
  28.11.2026 entschieden, keins zurückzuholen, saubere Gegenstücke existieren).
- Stand danach: 158 Rezepte, 3083 Lebensmittel, 45 Einheiten. Offen (später): 79 kaputte
  Lebensmittel stecken noch in nicht freigegebenen alten Zeilen; 33 brauchbare englische oder
  ungewöhnliche Einträge sind geblieben.

### Phase 3: erstes ganzes Buch (ca. 400 Seiten)

Vorbereitung, weil die Menge die Handprüfung jedes Details nicht mehr zulässt:

- Zutaten-Prüfung als Befehl ins Tool (bisher Skript): fehlendes Lebensmittel, verlorene
  Alternative, Einheit im Hinweis, mehrere Zutaten in einem Namen, fehlende Spanne,
  zweifelhafte Pluralnamen. Läuft nach jedem Import automatisch.
- Prüfseite für ca. 150-200 Rezepte: nach „zu prüfen“ filterbar, Zuschnitte groß ansehbar.
- Kosten vorab: Analyse ca. 400 Fotos ≈ 0,3-0,8 $, Import ≈ 2 $; Guthaben ($5 prepaid, harte
  Grenze) vorher prüfen.

Ablauf:

1. Album in Immich: **`Kochbuch Schneller Teller`** (395 Fotos am 28.11.2026), enthält die Fotos
   von `Kochbuch-Test`. Datenordner `data/kochbuch-schneller-teller/`. Jedes Rezept bekommt das
   Schlagwort `Buch: Kochbuch Schneller Teller` (Präfix + Albumname, vom Nutzer bestätigt).
   `fetch`/`analyze` übernehmen Vorschaubilder und Analysen derselben Fotos aus
   `data/kochbuch-test/` (kostenlos).
2. `fetch` / `analyze` / `group`, Prüfseite: Seitenzahlen, Lücken, Foto-Zuordnung, unscharfe
   Seiten. Unscharfe Seiten neu fotografieren (Neuaufnahme ersetzt die alte an ihrem Platz).
3. `recipes.csv` korrigieren, Probelauf (`import --dry-run`: Dubletten, Portionen).
   Das ganze Buch rechnet mit 2 Portionen: `--portionen 2`.
4. Import in Batches von ca. 25 Rezepten (`--limit`): nach jedem Batch Zutaten-Prüfung und
   Liste neuer Lebensmittel; Nutzer gibt frei bzw. ergänzt `food_aliases.csv` (Synonyme,
   eigene Sorten) und `name_fixes.csv`, betroffene Rezepte neu. Der Import ist fortsetzbar
   (`imported.json`), Abbrüche kosten nichts doppelt.
5. Nutzer prüft die Rezepte stichprobenartig und entfernt `ungeprüft`; der Rollback bleibt bis
   dahin exakt möglich.

### Phase 4: weitere Bücher

Pro Buch ein Album und ein eigener Ordner unter `data/`. Tabellen (`food_aliases.csv`,
`name_fixes.csv`, `approved_foods.csv`) und die Regeln im Code wachsen mit und gelten für alle
Bücher. Buchspezifisch nur `--portionen` (Standard des Buchs) und ggf. Layout-Eigenheiten. Für
Bücher, die noch nicht fotografiert sind: Doppelseiten fotografieren (siehe oben).

Ziel (Nutzerwunsch 29.11.2026): weniger Feedbackrunden bis zur Freigabe, danach Batches
automatisch. In Phase 3 kostete vor allem Zurückbauen und Neuanlegen nach jeder Runde Zeit, und
fast jedes Problem trat zum ersten Mal auf.

Ablauf (Befehle als Checkliste: `docs/ablauf.md`, „Kurzablauf für ein neues Buch“):

1. `fetch` / `analyze` / `group` und `recipes.csv` wie in Phase 3; `check-units`.
2. **Beispielimport** von 10-20 Rezepten (Doppelseiten aus verschiedenen Kapiteln, `--only`),
   danach `review-foods` (`pruefung.html`: Funde + neue Lebensmittel mit Vorschlag des Modells).
3. **Eine, höchstens zwei Freigaberunden**: Nutzer gibt Lebensmittel, Zuordnungen und Einheiten
   in einer Datei frei; `--apply` zerlegt die betroffenen Rezepte neu (`refresh`, kein Rückbau).
   Zerlegungsfehler werden mit Test behoben, `refresh --dry-run` zeigt die Wirkung vorher.
4. **Automatischer Import** aller Batches nacheinander (`--batch-size 25`). Neue Lebensmittel
   werden gesammelt und **einmal am Ende** auf `pruefung.html` freigegeben; `--apply` zerlegt
   betroffene Rezepte neu (`refresh`). Haltepunkt: Hat ein Batch zu viele Rezepte mit Funden
   (`--halt`, Standard ein Viertel des Batches), hält der Lauf an.
5. Stichprobe durch den Nutzer, danach nimmt `freigeben` `ungeprüft` und `Batch N` von allen
   Rezepten.

Werkzeuge (Stand 29.11.2026; Bedienung in `docs/ablauf.md` und `docs/stammdaten.md`):

- Erledigt: `refresh` (Zutaten an Ort und Stelle neu zerlegen, `--dry-run` legt nichts an),
  `review-foods --apply` ruft es für die betroffenen Rezepte auf; Zeilenkorrekturen
  `data/<buch>/line_fixes.csv`; Parser-Zwischenspeicher `data/parser-cache.json` (für alle
  Bücher); `import --batch-size 25 --halt`; Einheiten-Prüfliste `check-units` (`units.csv`).
- Probelauf: Ein echter Probelauf ohne Anlegen geht nicht, weil Mealies KI-Import aus Fotos das
  Rezept immer anlegt. Stattdessen werden die 10-20 Beispielrezepte normal importiert (Tag
  `ungeprüft`, jederzeit zurückbaubar), Freigaberunden laufen danach nur noch über `refresh`.
- Erledigt: gemeinsame Prüfseite `pruefung.html` (`review-foods`): Zutaten mit Funden mit Feld
  für die Zeilenkorrektur und neue Lebensmittel, eine Freigabedatei für beides.

Lehren aus Phase 3 (Batches 7 und 8, 29.11.2026):

- **Nach einer Freigabe nur die Zutatenzeilen neu zerlegen, nicht das Rezept neu anlegen.**
  Rückbau und Neuimport lesen das Foto neu: Das Bildmodell liest jedes Mal etwas anders (R172
  „150 Kohlrabi“ beim zweiten Mal ohne „g“), zwischen Löschen und Neuanlegen fehlen die Rezepte
  (ein Abbruch ließ 6 Rezepte verschwinden), Handkorrekturen gehen verloren. Stattdessen die
  Zeilen der betroffenen Rezepte in Mealie neu zerlegen (gebaut: `refresh`): schneller, fast
  kostenlos, Rezepttext und Bild bleiben.
- **Nichts in Mealie an der Buchhaltung des Tools vorbei ändern.** Ein von Hand gelöschtes
  Lebensmittel ließ den Rückbau abbrechen (inzwischen abgefangen). Stattdessen Korrekturen pro
  Zeile als Datei (z. B. `line_fixes.csv`: Rezept, Originalzeile, Ersatz - R172 „150 Kohlrabi“ ->
  „150 g Kohlrabi“), die der Import jedes Mal anwendet; so bleiben auch Druckfehler im Buch
  dauerhaft korrigiert.
- **Einheiten vorab anlegen.** Rolle, Platte, Bogen und Paar kosteten je eine eigene Runde,
  weil der Parser auf eine ähnlich klingende Einheit auswich (Rolle -> Knolle). Vor dem ersten
  Import eines Buchs eine Liste typischer Kochbuch-Einheiten gegen Mealie prüfen; der Probelauf
  zeigt fehlende Einheiten zusätzlich vorher.

Verlauf der Bücher (Details je Buch: `CLAUDE.md`, Abschnitt Stand):

- **Buch 1, Schneller Teller** (Phase 3, 28.-30.11.2026): 190 Rezepte in 8 Batches.
- **Buch 2, Japanische Küche** (30.11.2026): 60 Rezepte, erstes Buch mit dem Phase-4-Ablauf.
  Notizen und Fotos mussten nach dem Import korrigiert werden - daraus `notizen.html` (Notizen
  neben dem Zettel-Foto vor dem Import) und `sync` (Notizen, Portionen, Foto aus `recipes.csv`
  nachtragen statt Einmal-Skripten).
- **Buch 3, Meine Grüne Japanische Küche** (01.-02.12.2026): 80 Rezepte. Dazu für alle drei
  Bücher nachgetragen: Kapitel-Tags, Autor-Tag, gedruckter Einleitungstext als Beschreibung
  (`descriptions`, `sync --nur-buchdaten`); `freigeben` ersetzt das Entfernen von Hand.
- **Dubletten Buch 1** (02.12.2026): 10 Rezepte gab es schon als Web-Fassung (Effilee). Der
  Import hatte 7 nur ergänzt und 3 übersehen; der Nutzer will die Buchfassung, `dublette`
  ersetzt die Web-Fassung (übernimmt Bewertung, Tags, Link, Bild).
- **Buch 4, Simple & Clever Cooking** (03.12.2026): 116 Rezepte an einem Abend, neues Layout.
- **Buch 5, Simple Ottolenghi** (13.12.2026): 135 Rezepte an einem Tag; Fotos teils auf dem
  Kopf, Rezepte über mehrere Seiten, Fotos auf Vor-/Folgeseiten.
- **Buch 6, Ottolenghi Comfort** (18./19.12.2026): 116 Rezepte; Einzelseiten mit Seitenzahl,
  Bildverweise im Einleitungstext, Post-its, Gebäck mit „Ergibt …“.

Lehren aus Buch 2 und 3 und den Dubletten (Regeln stehen in `docs/ablauf.md` und
`docs/zutaten-regeln.md`):

- **Prüfseiten mit fertigen Empfehlungen** (`finding_hints.csv`, `food_hints.csv`): Offene
  Fragen verstand der Nutzer nicht; Ersatzzeilen vorher im Probelauf testen („Salat, gemischt“
  legte ein kaputtes Lebensmittel an).
- **Gelesene Texte gegen das Seitenfoto prüfen:** Bildmodell und Mealies KI verlesen sich beide
  (bei Buch 1 unser Modell öfter); bei Sammelseiten verwechselt das Modell Einleitung und
  Zubereitung.
- **Mealies KI vergibt Tags aus den vorhandenen**, auch fremde Kapitel - der Import entfernt
  Kapitel-/Autor-Tags, die nicht zum Rezept gehören.
- **Dublettensuche nur über den Titel ist zu schwach:** Akzente („sò“/„Sô“) und längere
  Online-Titel fielen durch. Und „nur ergänzen“ war die falsche Voreinstellung, weil die
  Web-Fassung 4 Portionen und schlechter zerlegte Zutaten hat.
- **„Plural zweifelhaft“ heißt Pluralform prüfen**, nicht „so lassen“ (Weißer Rettich).

Lehren aus Buch 4 - neues Layout mit Sammelseiten (nummerierte Kurzrezepte ohne eigene
Zutatenliste), nummerierten Tellern auf Bildseiten und Randspalten:

- **Nummern und Teller:** Bildmodell liest Rezeptnummern und Teller (`recipe_numbers`, `dishes`),
  Zuordnung erst über die Bildbeschreibung, dann das Modell; Notizen mit Nummer („③ auch lecker“)
  gehören nur zu diesem Rezept.
- **Gedruckte Zierschrift ist keine Notiz** („Kiss the Cook“, „ALL IN“) - beim Notizen-Prüfen
  am Foto aussortieren.
- **Prüfseiten nur bei echten Entscheidungen:** Die alten Seiten waren zu unübersichtlich;
  jetzt oben nur offene Fragen mit vorausgewählter Empfehlung, und ohne offene Frage keine Seite
  (`review-foods --apply empfehlungen`). Konzept aller Seiten noch überarbeiten (TODO CLAUDE.md).
- **Gebeugte Formen** („schwarzem Pfeffer“, „saurer Sahne“, „Spritzern“) machten viele neue
  Lebensmittel und verwirrten Mealies Parser; „wenige/ein paar Tropfen X“ ergab gar kein
  Lebensmittel. Inzwischen Regeln im Code (`uninflected`, `for_parser`).
- **„Pkg.“ las Mealie als Kilogramm** - jetzt gilt die Buch-Schreibweise hinter der Menge.
- **Dubletten-Prüfung** am neuen Buch: 2 Fehlalarme im Probelauf (kurzer Titel in langem
  Web-Titel), beim Import 0.

Lehren aus Buch 5 - Rezepte über mehrere Seiten, Fotos mit gedrucktem Hinweis „Abbildung
siehe …“, ein Teil der Aufnahmen auf dem Kopf:

- **Drehliste** (`rotate.csv`): Immich zeigte 74 Aufnahmen auf dem Kopf; gedreht wird lokal,
  das Original bleibt erhalten.
- **Gedruckter Fotohinweis** (`photo_reference`) schlägt Zeit und Modell; Seitenzahlen der
  Bildseiten werden aus den Nachbaraufnahmen geschätzt.
- **Mealies KI sammelt manchmal die Zutaten aus der Zubereitung** (9 von 135 Rezepten, entdeckt
  an „alles mit Kardamom“): Fund „Zutaten aus Zubereitung?“, Reparatur mit `zutaten-lesen`
  (gedruckte Liste selbst lesen). Diese Rezepte halten den Batch nicht an.
- **Zusammengeschriebene Mengen** („10g Basilikumblätter“) landeten im Lebensmittelnamen, ohne
  dass die Prüfung es meldete; Mealie legte „Knoblauchzehen“ als Einheit an - beides im Code.
- **`review.html` zeigt `recipes.csv`**, nicht den neuen Vorschlag: nach Änderungen an `group`
  `recipes.csv` vor der Prüfung neu erzeugen.

Lehren aus Buch 6 (Ottolenghi Comfort) - Einzelseiten, Bildseiten mit eigener Seitenzahl,
Bildverweis im Einleitungstext:

- **Verlesene Seitenzahlen verschluckten Rezepte:** Blasse Eckzahlen („29“ statt „22“) machten
  aus einer Rezeptseite scheinbar eine Neuaufnahme einer anderen; 3 Rezepte fehlten. Jetzt prüft
  `group` jede Zahl gegen die Nachbaraufnahmen, und eine Neuaufnahme braucht denselben Titel.
- **„Beide Nachbarseiten sind Textseiten“** zählte fotografierte Bildseiten mit Seitenzahl als
  Textseiten: 49 Fehlalarme. Jetzt zählen nur echte Textseiten.
- **Bildverweise stehen im Einleitungstext** („siehe S. 95“); `analyze` übersah sie oft,
  `descriptions` liest sie mit und entfernt sie aus der Beschreibung. Abgleich mit der
  Zuordnung fand zwei vertauschte Paare.
- **Gebäck und Spannen** bekamen den Buch-Standard (23 von 116): neuer Befehl `ergibt`.
- **Fotozuordnung war die größte Fehlerquelle** (21 Rezepte von Hand): zwei Rezeptseiten gefolgt
  von zwei Fotoseiten, kleine Schrittfotos statt ganzseitiger, Fotos auf Fortsetzungsseiten.
  Post-its auf dem Foto wanderten mit; `sync` gleicht jetzt auch den Bewertungs-Tag ab. Vor der
  Stichprobe unbenutzte Fotoseiten und doppelt vergebene Fotos prüfen.
- **Parser legt Einheiten aus „Samen aus 8 Kardamomkapseln“, „Mark von 1 Vanilleschote“,
  „Nester“, „Rezeptmengen“ an**: Zeilenkorrektur, das Wort im Hinweis kann erneut als Einheit
  gelesen werden - Probelauf zeigt es.

## Offene Punkte

Stehen in `CLAUDE.md`, Abschnitt Stand.
