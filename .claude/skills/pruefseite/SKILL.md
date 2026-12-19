---
name: pruefseite
description: Die Prüfseite pruefung.html eines Buchs vorbereiten - Zutaten-Funde und neue Lebensmittel mit fertigen, vorab getesteten Empfehlungen vorbelegen (finding_hints.csv, food_hints.csv), dazu gelesene Einleitungstexte prüfen. Verwenden nach einem Import (Schritt 6 im Kurzablauf) oder wenn der Nutzer Funde/Lebensmittel freigeben soll.
---

# Prüfseite vorbereiten

Ziel: Der Nutzer muss auf `data/<ordner>/pruefung.html` nur noch „passt“ sagen oder einzelne
Zeilen ändern. Er will **fertige, vorausgewählte Empfehlungen mit kurzer Begründung**, keine
offenen Fragen und keine leeren Felder. Dateiformate und Befehle: `docs/ablauf.md`, Schritte 6-8
im Kurzablauf und Abschnitt 4.

## Vorgehen

1. `mise run kochbuch -- review-foods "<album>"` erzeugt die Seite (🌐 OpenAI: Vorschläge zu
   neuen Lebensmitteln).
2. Jeden Fund einordnen: Steckt die Ursache im Code (tritt sie bei mehreren Rezepten auf)?
   Dann Test + Fix, `refresh --dry-run` zeigt die Wirkung - das ist besser als viele
   Einzelkorrekturen.
3. Empfehlung je verbleibendem Fund in `data/<ordner>/finding_hints.csv` (`ok` mit Grund oder
   `fix` mit Ersatzzeile) und **zu jedem** neuen Lebensmittel in `food_hints.csv`, auch wenn du dem
   Modell zustimmst. Nur was dort steht, gilt als geklärt: die Seite zeigt es eingeklappt und an
   wenigen Beispielen; alles ohne Eintrag landet oben unter „Deine Entscheidung“. Bist du dir
   unsicher, trotzdem eine Empfehlung eintragen und Spalte `ask` = `ja` setzen - dann fragt die
   Seite den Nutzer, mit deiner Empfehlung vorausgewählt. Ziel: oben nur echte Fragen.
4. **Jede Ersatzzeile vorher im Probelauf testen**: in `line_fixes.csv` eintragen,
   `refresh --only R… --dry-run`, Ergebnis ansehen, ggf. wieder austragen. Nichts empfehlen, was
   du nicht gesehen hast.
5. `review-foods` erneut: Bleibt kein Fall offen, schreibt es **keine Seite** (Nutzerwunsch
   03.12.2026: „Wenn es nichts zu prüfen gibt, braucht es auch keine Prüfseite“) - dann
   `review-foods "<album>" --apply empfehlungen` und dem Nutzer kurz berichten, was übernommen
   wurde (Beispiele, Auffälliges). Sonst die Seite öffnen und in einem Satz sagen, was zu
   entscheiden ist.

## Regeln für die Empfehlungen

- **Kommas in Ersatzzeilen nur in Klammern**: „Salat, gemischt (…)“ wurde zum Lebensmittel
  „Salat, gemischt“; richtig „Salat (gemischt; …)“.
- **Sorten sind eigene Lebensmittel**: süßer Senf, getrocknete Tomaten nie auf Senf/Tomaten +
  Hinweis abbilden. Auf Vorhandenes zuordnen nur reine Schreibvarianten (Gruyère-Käse ->
  Gruyère) und Zubereitungszustände (gerieben, gehackt). Im Zweifel fragen.
- **„Plural zweifelhaft“ heißt Pluralform prüfen**, nicht „so lassen“: Abgewogene Ware bekommt
  auch im Plural die Einzahlform (`name_fixes.csv`, z. B. Weißer Rettich). Plural als Name bei
  Mengenwaren ist dagegen Regel (`docs/zutaten-regeln.md`) - vor dem Urteil „Fehler“ dort
  nachsehen.
- Was in früheren Büchern bewusst gelassen wurde (Tabelle in `CLAUDE.md`), wieder gleich
  behandeln, z. B. „oder“-Essige als eigenes Lebensmittel.

## Gelesene Texte (Einleitungen, Notizen)

Bildmodell und Mealies KI verlesen sich beide. Jeden Wortunterschied zwischen den Lesungen
**gegen das Seitenfoto** prüfen (Vorschaubild lesen), Korrektur in `descriptions.csv`. Was ich am
Foto klären konnte, ist keine Frage. Nur echte Zweifel als `recipe_id,reason` in
`description_hints.csv`; dann `descriptions` erneut (liest aus dem Zwischenspeicher, kostet nichts)
und `beschreibungen.html` öffnen. Fremde Zeichen fragt die Seite von selbst ab - vorher beheben. Auf
Sammelseiten verwechselt das Modell gern Einleitung und Zubereitung; gedruckte Herkunftsangaben
gehören dazu, typografische Apostrophe (’) wie im Buch.

## Wenn der Nutzer etwas „falsch“ nennt

Ohne Zielbild und mit mehreren plausiblen Lösungen: nicht raten, sondern 2-3 konkrete Varianten
mit Vorschau vorlegen (Empfehlung zuerst), dann umsetzen.
