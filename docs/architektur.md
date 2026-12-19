# Architektur: wer macht was, wann wird mit wem gesprochen

Überblick über Datenfluss und Beteiligte. Bedienung steht in [ablauf.md](ablauf.md), Regeln für
Zutaten in [zutaten-regeln.md](zutaten-regeln.md), Stammdaten in [stammdaten.md](stammdaten.md).

## Beteiligte

Legende: 🏠 **intern** = Heimnetz (Rechner des Nutzers, Homeserver), 🌐 **extern** = Internet.
Alles, was das Heimnetz verlässt, ist extern markiert.

| Wer | Was | Netz |
| --- | --- | --- |
| **Nutzer** | fotografiert, prüft Prüfseiten, gibt frei, prüft Rezepte in Mealie | 🏠 intern (Browser, Handy) |
| **Claude Code** | schreibt und ändert das Python-Tool, startet Befehle über `mise`, liest Protokolle, fasst Funde zusammen, fragt nach | 🏠 Programm im Terminal des Nutzers; 🌐 **extern**: das Sprachmodell bei Anthropic sieht alles, was Claude liest |
| **Tool `kochbuch`** (Python, `src/kochbuch_import/`) | alle Schritte vom Foto bis zum Rezept; deterministische Regeln plus Anfragen an KI-Dienste | 🏠 intern, über `mise run kochbuch -- …` |
| **Immich** | Fotoablage, Quelle der Seitenfotos (nur Vorschaubilder) | 🏠 intern (Homeserver) |
| **Mealie** | Ziel: Rezepte, Lebensmittel, Einheiten, Tags; ruft selbst OpenAI für KI-Import und Zutaten-Parser | 🏠 intern (Homeserver) |
| **OpenAI direkt** | Bild- und Sprachmodell für das Tool (`gpt-6-luna`, `OPENAI_MODEL`) | 🌐 **extern** |
| **OpenAI über Mealie** | Mealies eigene KI-Funktionen (Rezept aus Bildern, Zutaten-Parser), mit Mealies eigener Einrichtung | 🌐 **extern** |

```mermaid
flowchart LR
    subgraph intern["🏠 Heimnetz (intern)"]
        direction LR
        user([Nutzer])
        claude(["Claude Code<br/>(Programm im Terminal)"])
        tool["Tool kochbuch<br/>(Python, lokal)"]
        data[("data/&lt;buch&gt;/<br/>Fotos, Analysen, Caches,<br/>Prüfseiten, imported.json")]
        tables[("Repo-Tabellen<br/>food_aliases.csv, approved_foods.csv,<br/>name_fixes.csv, units.csv")]
        immich[(Immich)]
        mealie[(Mealie)]
    end
    subgraph extern["🌐 Internet (extern)"]
        oai["OpenAI<br/>(direkt vom Tool)"]
        oaiM["OpenAI<br/>(über Mealie)"]
        anth["Anthropic<br/>(Sprachmodell von Claude)"]
    end

    user -- "Fotos" --> immich
    user -- "Aufträge, Freigaben" --> claude
    claude -- "mise run kochbuch -- …<br/>Code, Tests, Commits" --> tool
    claude == "alles, was Claude liest" ==> anth
    tool -- "Vorschaubilder holen" --> immich
    tool == "Bild + Text / nur Text" ==> oai
    tool -- "Rezept anlegen, Zutaten zerlegen,<br/>lesen, ändern, löschen" --> mealie
    mealie == "Textseiten-Bilder,<br/>Zutatenzeilen" ==> oaiM
    tool <--> data
    tool <--> tables
    data -- "Prüfseiten (HTML)" --> user
    user -- "*-freigabe.csv" --> tool
    user -- "Stichprobe:<br/>Rezepte prüfen" --> mealie

    classDef ext fill:#fde2c8,stroke:#c2410c,stroke-width:2px,stroke-dasharray:5 3,color:#7c2d12
    class oai,oaiM,anth ext
    style extern fill:none,stroke:#c2410c,stroke-width:2px,stroke-dasharray:6 4
    style intern fill:none,stroke:#15803d,stroke-width:2px
```

Dicke Pfeile (⇒) verlassen das Heimnetz.

## Live-Anzeige der aktiven Ressource

Das Tool schreibt laufend nach `data/activity.json`, was gerade arbeitet
(`kochbuch_import/activity.py`): Anfragen an Mealie und Immich werden über httpx-Ereignisse
gezählt, Mealies KI-Endpunkte (`/recipes/create/ai`, `/parser/ingredients`) und direkte
OpenAI-Aufrufe sind eigens markiert. Angezeigt wird das, was nach außen geht, zuerst:
🌐 OpenAI über Mealie > 🌐 OpenAI > 🏠 Immich > 🏠 Mealie > 🏠 lokal (Python). Die
Statuszeile von Claude Code (`.claude/settings.json` -> `scripts/statusline.py`, alle 2 s)
zeigt zuerst die globale Statuszeile des Nutzers (`statusLine.command` aus
`~/.claude/settings.json`: Modell, Kontext, Plan, Git) und hängt mit ` | ` das Kochbuch-Segment
an, z. B. `🌐 OpenAI über Mealie · Zutaten zerlegen · 0:42 (kochbuch import <album>)`; extern rot,
intern grün, ohne laufenden Prozess gedimmt `kochbuch: frei`. Jeder Wechsel nach extern steht zusätzlich in der
Ausgabe (`[🌐 OpenAI: Seite einordnen (Bild)]`).

## Ablauf eines Buchs

```mermaid
flowchart TD
    A["fetch<br/>Vorschaubilder aus Immich"] --> B["analyze<br/>jede Seite einordnen<br/>🌐 OpenAI Bild"]
    B --> C["group<br/>Rezepte bilden, Fotos zuordnen,<br/>Zuschnitt, Notizen<br/>🌐 OpenAI Bild"]
    C --> D{{"Nutzer prüft review.html,<br/>korrigiert recipes.csv"}}
    D --> U["check-units<br/>fehlende Einheiten anlegen"]
    U --> E["import<br/>(Beispielrezepte, dann --batch-size)<br/>🌐 OpenAI über Mealie: Bild + Text<br/>🌐 OpenAI direkt: Text"]
    E --> F["audit (automatisch)<br/>Zutaten-Prüfung"]
    F --> G["review-foods<br/>pruefung.html<br/>🌐 OpenAI Text"]
    G --> H{{"Nutzer: Lebensmittel behalten/zuordnen,<br/>Zeilen korrigieren"}}
    H --> I["review-foods --apply<br/>Tabellen schreiben + refresh<br/>🌐 OpenAI über Mealie: Text (nur neue Zeilen)"]
    I --> F
    F -->|keine offenen Funde| J{{"Nutzer: Stichprobe in Mealie,<br/>dann freigeben"}}
    E -. "jederzeit" .-> R["rollback<br/>exakt zurück"]

    classDef ext fill:#fde2c8,stroke:#c2410c,stroke-width:2px,stroke-dasharray:5 3,color:#7c2d12
    class B,C,E,G,I ext
```

Orange gestrichelt: Schritt schickt Daten nach extern (🌐). Alle anderen bleiben im Heimnetz.

## Welcher Befehl spricht mit wem

| Befehl | Immich 🏠 | OpenAI direkt 🌐 | Mealie 🏠 (und darüber OpenAI 🌐) | schreibt lokal 🏠 | Kosten |
| --- | --- | --- | --- | --- | --- |
| `albums`, `fetch` | Album lesen, Vorschaubilder laden | – | – | `previews/`, `assets.json` | – |
| `run` | wie `fetch` | wie `analyze` und `group` | – | wie die drei Einzelbefehle | wie `analyze` + `group` |
| `analyze` | – | 🌐 **Bild** (detail high): Seite einordnen | – | `analysis/*.json` | ca. 0,06 Cent/Foto |
| `group` | – | 🌐 **Bild**: Foto zu Rezept (detail low), Post-it-Notizen lesen (high) | – | `pages.json`, `groups.json`, `matches.json`, `crops/`, `review.html`, `notizen.html`, `recipes.suggested.csv`, `answers/` | wenige Cent/Buch |
| `import` | – | 🌐 **Text**: Singular/Plural neuer Lebensmittel | Rezept aus Textseiten-Bildern (🌐 **Mealie → OpenAI Bild**), Zutaten-Parser (🌐 **Mealie → OpenAI Text**), Zuschnitt hochladen, Tags, Notizen, Lebensmittel/Einheiten anlegen | `imported.json`, `baseline.json`, `parser-cache.json`, `noun-forms.json` | ca. 1 Cent/Rezept |
| `freigabe` | – | – | je nach Seite | Freigabe einer Prüfseite übernehmen (Seite am Dateinamen: `review-`, `pruefung-` …) | – |
| `review-freigabe` | – | – | – | `recipes.csv` (Klick-Entscheidungen aus `review.html`) | – |
| `audit` | – | – | nur lesen | `audit.json` (Funde auch in der Konsole) | – |
| `review-foods` | – | 🌐 **Text**: Vorschlag behalten/zuordnen | lesen (Lebensmittel, Rezepte) | `new-foods.json`, `pruefung.html`, `answers/` | ca. 1 Cent |
| `review-foods --apply` | – | ggf. 🌐 **Text** (Singular/Plural) | `refresh` der betroffenen Rezepte | Repo-Tabellen, `line_fixes.csv` | wenige Cent |
| `refresh` | – | ggf. 🌐 **Text** (Singular/Plural) | Zutaten lesen, Parser nur für neue Zeilen (🌐 **Mealie → OpenAI Text**), Zutaten schreiben, Unbenutztes löschen | `refresh-backup.json`, `parser-cache.json` | fast nichts |
| `descriptions` | – | 🌐 **Bild**: Einleitungstext der Textseiten lesen | Beschreibungen lesen | `intros/*.json`, `descriptions.csv`, `beschreibungen.html` (nur bei offenen Fragen) | ca. 0,05 $ pro 100 Rezepte |
| `sync` | – | – | Notizen, Portionen, Buchdaten (Kapitel, Autor, Beschreibung), mit `--foto` Bild schreiben | `sync-backup.json`, `sync-backup/` | – |
| `quelle-web` | – | – | Schlagwort `Quelle: Web` an Rezepte ohne Buch mit Quell-Link | `quelle-web-backup.json` | – |
| `dubletten` | – | – | nur lesen: Buchrezepte mit Rezepten ohne Buch vergleichen (Titel, Lebensmittel) | – | – |
| `freigeben` | – | – | Tags `ungeprüft` und `Batch N` entfernen, leere Batch-Tags löschen | `ungeprueft-backup.json` | – |
| `dublette` | – | ggf. 🌐 **Text** (Singular/Plural) | Web-Fassung zurücksetzen und Buchfassung anlegen (🌐 **Mealie → OpenAI Bild**), später Daten, Bewertung, Bild übernehmen und Web-Fassung löschen | `dubletten-backup.json`, Bilder daneben | ca. 1 Cent pro Rezept (nur Schritt 1) |
| `rollback` | – | – | Rezepte löschen, Dubletten zurücksetzen, Unbenutztes löschen, mit `baseline.json` vergleichen | `imported.json` | – |
| `check-units` | – | – | Einheiten lesen, mit `--apply` anlegen | – | – |
| `fix-names`, `merge` | – | – | Namen ändern, zusammenführen | `name-fixes-backup.json` | – |
| `review-names`, `reparse` | – | 🌐 **Text** (Stammdaten-Vorschläge) | lesen, mit `--apply` schreiben | `stammdaten/` | wenige Cent |

`--dry-run` gibt es bei `import`, `rollback`, `refresh`, `sync`, `freigeben`, `dublette`, `quelle-web`, `fix-names`, `merge`: dann wird in
Mealie nichts geändert (`refresh --dry-run` fragt den Parser trotzdem, legt aber nichts an).

## Ein Rezept beim Import

```mermaid
sequenceDiagram
    autonumber
    box rgba(21,128,61,0.12) 🏠 Heimnetz (intern)
    participant F as data/
    participant T as Tool (import)
    participant M as Mealie
    end
    box rgba(194,65,12,0.15) 🌐 Internet (extern)
    participant O as OpenAI (über Mealie)
    participant D as OpenAI (direkt)
    end

    T->>M: POST /recipes/create/ai (Bilder der Textseiten, Titel als Hinweis)
    M->>O: Bilder lesen (Bildmodell)
    O-->>M: Titel, Zutatenzeilen, Schritte
    M-->>T: Slug (Rezept angelegt)
    T->>F: imported.json (sofort, damit Abbruch rückbaubar bleibt)
    T->>M: Zutatenzeilen lesen
    T->>F: parser-cache.json: Zeile schon bekannt?
    alt neue Zeile
        T->>M: POST /parser/ingredients
        M->>O: Zeilen zerlegen (Sprachmodell)
        O-->>M: Menge, Einheit, Lebensmittel, Hinweis
        M-->>T: Antwort
        T->>F: Antwort speichern
    end
    Note over T: eigene Regeln: Zuordnungen, Spannen,<br/>Alternativen, Beiwörter, Zeilenkorrekturen
    opt neues Lebensmittel
        T->>D: Singular/Plural (nur Text)
        T->>M: Lebensmittel anlegen
    end
    T->>M: Zutaten, Schritte, Portionen, Bild (Zuschnitt), Tags, Notizen
    T->>M: Zutaten-Prüfung (lesen)
```

## Was nach extern geht (OpenAI 🌐)

| Aufruf | Art | Inhalt | Cache |
| --- | --- | --- | --- |
| Seite einordnen (`analyze`) | Bild, detail high | Vorschaubild einer Seite | `analysis/` |
| Foto zuordnen (`group`) | Bild, detail low | Foto + Titel/Zutaten der Kandidaten | `answers/` |
| Notizen lesen (`group`) | Bild, detail high | Seite mit Post-it + Entwurf | `answers/` |
| Rezept aus Bildern (`import`, **über Mealie**) | Bild | Textseiten des Rezepts | – (Rezept liegt dann in Mealie) |
| Zutaten-Parser (`import`, `refresh`, **über Mealie**) | Text | Zutatenzeilen | `parser-cache.json` |
| Singular/Plural (`import`, `refresh`) | Text | neuer Lebensmittelname + Zeile | `noun-forms.json` |
| neue Lebensmittel (`review-foods`) | Text | Name, Zeilen, ähnliche Einträge | `answers/` |
| Stammdaten (`review-names`) | Text | Lebensmittel-/Einheitennamen | `stammdaten/answers/` |

Alle Zeilen dieser Tabelle verlassen das Heimnetz. Nur Immich-Vorschaubilder (ohne EXIF/GPS) gehen
an OpenAI, keine Originale. Der Zuschnitt
(`crop.py`, OpenCV) läuft lokal; der zugeschnittene Ausschnitt geht nur an Mealie.

## Was Claude macht und was nicht

- **Macht:** Code und Tests schreiben, Befehle über `mise` starten, Protokolle und Prüfseiten
  auswerten, Ursachen suchen (Testfall zuerst), Freigaben des Nutzers in Dateien übernehmen,
  Doku und Commits.
- **Spricht selbst nicht** mit Immich, Mealie oder OpenAI; das tut nur das Tool. Ausnahme:
  kleine Hilfsskripte (z. B. `probe.py`: Parser fragen ohne anzulegen; `show.py`: Zutaten eines
  Rezepts lesen), die das Tool als Bibliothek benutzen und im Scratchpad liegen, nicht im Repo.
  Rezepte ändert nur das Tool (`line_fixes.csv` + `refresh`, `recipes.csv` + `sync`).
- **Was Claude sieht, geht an Anthropic (🌐 extern):** Protokolle, Code, Auszüge aus Prüfseiten und
  gelegentlich ein Vorschaubild (z. B. Seite von R172, um einen Druckfehler zu prüfen). `.env`
  liest Claude nie.
- **Entscheidet nicht:** Freigaben (Lebensmittel, Einheiten, Löschen in Mealie, Kosten) trifft
  der Nutzer; Claude fragt vorher und nennt bei langen Läufen die Endzeit.

## Wo die Daten liegen

| Ort 🏠 | Inhalt | in Git |
| --- | --- | --- |
| `src/kochbuch_import/*.csv` | freigegebene Tabellen, gelten für alle Bücher | ja |
| `data/<buch>/` | Vorschaubilder, Analysen, Zuordnung, Zuschnitte, `recipes.csv`, `imported.json`, `line_fixes.csv`, Prüfseiten, Sicherungen | nein |
| `data/parser-cache.json`, `data/noun-forms.json` | Antworten für alle Bücher | nein |
| Mealie | Rezepte (Tag `ungeprüft`, `Buch: …`, `Batch N`), Lebensmittel, Einheiten | – |
