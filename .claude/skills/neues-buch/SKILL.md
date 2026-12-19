---
name: neues-buch
description: Ein weiteres abfotografiertes Kochbuch aus Immich nach Mealie importieren, vom Album bis zur Freigabe (Phase 4). Verwenden, wenn der Nutzer ein neues Buch/Album nennt oder ein begonnenes Buch fortgesetzt wird.
---

# Neues Buch importieren

Steuert den Ablauf über mehrere Sitzungen. Die Befehle und Einzelheiten stehen in
`docs/ablauf.md`, Abschnitt „Kurzablauf für ein neues Buch“ (Schritte 0-12) - **diesen Abschnitt
zuerst lesen** und ihm folgen; hier stehen nur Haltepunkte und Arbeitsweise. Stand der fertigen
Bücher: `CLAUDE.md`, Abschnitt Stand.

## Bevor etwas läuft

Vom Nutzer brauchst du (fehlt etwas, in einem ganzen Satz nachfragen; **eine Frage nach der
anderen**, Nutzerwunsch 13.12.2026):

1. Albumname in Immich (genau so, wie er in Immich steht), und ob der Upload vom Handy fertig ist
   samt ungefährer Seitenzahl. Buch 5: beim ersten Laden waren erst 133 von 273 Fotos da.
   `fetch` warnt bei frischem Upload oder fehlenden Vorschaubildern - die Warnung ernst nehmen und
   die Fotozahl mit der Seitenzahl vergleichen,
2. Standard-Portionen des Buchs (`--portionen N` schon bei `run`, gemerkt in `book.json` - sonst
   meldet `notizen.html` Fehlalarme; gedruckte Angaben haben Vorrang),
3. OK fürs OpenAI-Guthaben - nur der Nutzer sieht es. Kosten vorher schätzen
   (`docs/ablauf.md`, Abschnitt Kosten),
4. ob etwas anders ist als bei den bisherigen Büchern (Nutzerwunsch 03.12.2026) - konkret
   nachfragen: Layout (Sammelseiten mit Nummern, Bildseiten mit mehreren Tellern, Randspalten,
   zwei Rezepte pro Seite, Rezepte über mehrere Seiten), bewusst nicht fotografierte Seiten,
   abweichende Portionen, Notizen/Post-its, gedruckte Zierschrift, Fotos auf Vor-/Folgeseiten mit
   Hinweis „Abbildung siehe …“, Fotos, die Immich auf dem Kopf zeigt (`analyze` dreht Textseiten
   selbst; Bildseiten am Rand eines verdrehten Bereichs prüfen). Bei Buch 4 kam das erst nach
   dem ersten Lauf heraus und kostete Nacharbeit.

Fortsetzung eines Buchs: Stand aus `data/<ordner>/` ablesen (`recipes.csv`, `imported.json`,
`audit.json`) statt raten, dann beim nächsten offenen Schritt weitermachen.

## Haltepunkte - hier auf den Nutzer warten

| nach Schritt | was der Nutzer tut |
| --- | --- |
| 1-1c (`run`, Kapitel, Autor, `descriptions`) | erst `review.html`, danach `notizen.html` (nur wenn es sie gibt): jeweils „Fertig“, ich übernehme mit `freigabe` |
| 3 (`check-units`) | fehlende Einheiten freigeben, erst dann `--apply` |
| 5-6 (Beispielimport, Prüfseite) | `pruefung.html` durchgehen, `pruefung-freigabe.csv` herunterladen, ich übernehme mit `freigabe` - Prüfseite mit dem Skill `pruefseite` vorbereiten |
| 9 | OK für den Rest des Buchs (Guthaben!) |
| nach dem Import | gemeldete Dubletten (`dubletten`): Liste vorlegen, dann `dublette` (destruktiv, Backup) |
| 12 | Stichprobe in Mealie; passt sie, `freigeben` |
| nach `freigeben` | Fotos in Immich löschen? Nur auf Wunsch; Vorschaubilder zählen und `backup-data` + `check` übernehme ich, löschen tut der Nutzer (Reihenfolge: `docs/ablauf.md`, „Fotos nach Abschluss eines Buchs löschen“) |

Erst nach der Antwort weiter. „Passt“ gilt nur für das, was gezeigt wurde.

## Arbeitsweise

Allgemeine Regeln (mise, Ressource und Endzeit nennen, destruktive Schritte, Korrekturen nur über
die Dateien): `CLAUDE.md`. Dazu bei einem Buch:

- Immer erst `--dry-run`, dann schreiben; lange Läufe im Hintergrund mit Monitor.
- Neues Problem im Code? Test schreiben, beheben, `refresh --dry-run` zeigt die Wirkung.
- Nach jedem Batch die Ausgabe lesen: neue Einheiten, „Zutaten aus Zubereitung“ (dann
  `zutaten-lesen`), und vor Aussagen wie „unbenutzt“ in Mealie nachsehen (Buch 5: die Einheit
  „Knoblauchzehen“ hing noch an 12 Rezepten).
- Nach Code-Änderungen an `group` erst `group` laufen lassen und übernehmbare Änderungen
  (`--vorschlag-uebernehmen`) klären, dann `review.html` zeigen - sie zeigt `recipes.csv`.
- Nach jedem abgeschlossenen Schritt `CLAUDE.md` (Stand) nachführen; Lehren nach
  `docs/strategie.md`, Phase 4. Commits nur auf Wunsch.
- `data/` sichern (`mise run backup-data`) nach jedem Schritt mit Korrekturen und am Ende des
  Buchs - nur, wenn kein Lauf aktiv ist.

## Am Ende

Buch in die Tabelle in `CLAUDE.md` (Album, Ordner, Portionen, `skip`, bewusst gelassen) und in
den Verlauf in `docs/strategie.md` eintragen.
