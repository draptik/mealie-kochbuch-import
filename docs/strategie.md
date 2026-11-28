# Strategie: Kochbücher aus Fotos nach Mealie importieren

Stand: 28.11.2026. Ziel: ganze, bereits abfotografierte Kochbücher mit möglichst wenig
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

- Tags pro Rezept: `Buch: <Titel>` und `ungeprüft`. Seitenzahl in die Notizen.
- Nach der Durchsicht in Mealie den Tag `ungeprüft` entfernen.
- Rezeptbild: Mealie kann Bilder nur im Import-Dialog zuschneiden, nicht nachträglich. Das
  Skript schneidet deshalb vor dem Upload lokal zu (bei festem Layout reicht oft ein fester
  Ausschnitt pro Buch). GPS-Metadaten gehen nicht mit (es werden nur Immich-Vorschaubilder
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

| Schritt | Kosten (gpt-6-luna) |
|---|---|
| Analyse | ca. 0,1-0,2 Cent pro Foto |
| Foto-Zuordnung | deutlich weniger, nur Bildseiten, niedrige Detailstufe |
| Import nach Mealie | ca. 1 Cent pro Rezept |

Ein Buch mit 150 Rezepten: grob 1,50-2 $. Zwischenergebnisse werden gespeichert,
Wiederholungen kosten nichts. Guthaben erst nach dem Pilotbuch aufstocken (Auto-Recharge ist
aus, das Guthaben ist das harte Limit).

## Für künftige Bücher

**Doppelseiten fotografieren** (Foto- und Rezeptseite auf einem Bild). Dann entfällt die
Zuordnung komplett; das Rezeptbild wird beim Import aus der Doppelseite ausgeschnitten.

## Vorgehen

### Phase 1: Testlauf `Kochbuch-Test` (läuft)

Ausschnitt des ersten Buchs (46 Fotos, S. 28-73, 22 Rezepte), komplett importiert. Zweck: das
Verfahren abnehmen, nicht die Rezepte behalten.

- Der Nutzer prüft jedes Rezept in Mealie. Jeder Fund wird an der Ursache behoben (Code, Test,
  ggf. `food_aliases.csv` / `name_fixes.csv`), betroffene Rezepte werden neu importiert.
- Abgenommen, wenn der Nutzer alle 22 Rezepte ohne weitere Funde durchgesehen hat.

### Phase 2: Testlauf zurückbauen

- `rollback "Kochbuch-Test" --force` (`--force`, weil geprüfte Rezepte das Tag `ungeprüft`
  nicht mehr tragen), danach meldet der Rollback den exakten Ausgangszustand (`baseline.json`).
- Bleibt: Code, `food_aliases.csv`, `name_fixes.csv` und die Freigabeliste neuer Lebensmittel
  (der echte Import legt sie wieder an, ohne erneute Freigabe).
- Die mit `fix-names` korrigierten Pluralnamen bleiben in Mealie (Nutzerentscheidung), kein
  `fix-names --undo`.

### Phase 2b: Stammdaten in Mealie aufräumen (Nutzerwunsch)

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
4. Import in Portionen von ca. 25 Rezepten (`--limit`): nach jeder Portion Zutaten-Prüfung und
   Liste neuer Lebensmittel; Nutzer gibt frei bzw. ergänzt `food_aliases.csv` (Synonyme,
   eigene Sorten) und `name_fixes.csv`, betroffene Rezepte neu. Der Import ist fortsetzbar
   (`imported.json`), Abbrüche kosten nichts doppelt.
5. Nutzer prüft die Rezepte stichprobenartig und entfernt `ungeprüft`; der Rollback bleibt bis
   dahin exakt möglich.

### Phase 4: weitere Bücher

Pro Buch ein Album und ein eigener Ordner unter `data/`, gleicher Ablauf wie Phase 3. Tabellen
(`food_aliases.csv`, `name_fixes.csv`) wachsen mit und gelten für alle Bücher. Buchspezifisch
nur `--portionen` (Standard des Buchs) und ggf. Layout-Eigenheiten. Für Bücher, die noch nicht
fotografiert sind: Doppelseiten fotografieren (siehe oben).

## Offene Punkte

- Umfang: Anzahl Bücher und Fotos (bestimmt das Budget).
- Mehrere Rezepte auf einer Seite: Beim Import muss dem Modell gesagt werden, welches Rezept
  gemeint ist (Titel als Hinweis mitgeben).
- Ob ein festes Zuschnitt-Rechteck pro Buch reicht oder das Modell den Bildausschnitt liefern soll.
