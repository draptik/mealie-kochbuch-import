# Strategie: Kochbücher aus Fotos nach Mealie importieren

Stand: 26.11.2026. Ziel: ganze, bereits abfotografierte Kochbücher mit möglichst wenig
Handarbeit als Rezepte in Mealie haben - inklusive Rezeptbild.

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

1. Pilotbuch: nur Analyse und Prüfseite, kein Import. Kennzahlen: Wie zuverlässig werden
   Seitenzahlen und Seitentypen erkannt? Wie viele Bildseiten werden automatisch richtig
   zugeordnet?
2. Je nach Ergebnis Heuristik nachschärfen (z. B. festes Layout pro Buch berücksichtigen).
3. Import-Schritt bauen (Mealie-API, Tags, Zuschnitt), am Pilotbuch testen.
4. Restliche Bücher.

## Offene Punkte

- Umfang: Anzahl Bücher und Fotos (bestimmt das Budget).
- Mehrere Rezepte auf einer Seite: Beim Import muss dem Modell gesagt werden, welches Rezept
  gemeint ist (Titel als Hinweis mitgeben).
- Ob ein festes Zuschnitt-Rechteck pro Buch reicht oder das Modell den Bildausschnitt liefern soll.
