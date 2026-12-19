# Stammdaten: Lebensmittel und Einheiten in Mealie

Mealie verknüpft jede Zutatenzeile mit einem Lebensmittel und einer Einheit. Die Namen dieser
Einträge (Singular/Plural) bestimmen, wie Rezepte angezeigt werden. Alle Änderungen hier laufen
über Tabellen im Repo, die der Nutzer freigibt, und sind gesichert bzw. protokolliert.

## Tabellen im Repo (`src/kochbuch_import/`)

| Datei | Wofür | Spalten |
| --- | --- | --- |
| `food_aliases.csv` | neue Namen auf vorhandene Lebensmittel abbilden; `name` = `food` heißt eigenes Lebensmittel | `name,food,note` |
| `name_fixes.csv` | freigegebene Korrekturen an Namen/Pluralnamen | `kind,name,field,value` |
| `units.csv` | Prüfliste typischer Kochbuch-Einheiten (`check-units`) | `name,pluralName,abbreviation` |
| `noun_forms.csv` | Korrekturen für Singular/Plural neuer Lebensmittel (Vorrang vor dem Sprachmodell) | `name,singular,plural` |
| `approved_foods.csv` | neue Lebensmittel, die der Nutzer behalten hat (erscheinen nicht mehr zur Freigabe) | `name` |
| `merges.csv` | freigegebene Dubletten, die zusammengeführt werden (Namen ungetrimmt, „ Butter“) | `kind,from,to` |

Sie gelten für alle Bücher und wachsen mit.

**`food_aliases.csv`** - z. B. `getrocknetes Bohnenkraut,Bohnenkraut,getrocknetes` ->
Lebensmittel Bohnenkraut, Hinweis „getrocknetes“. Sorten, die ein eigenes Produkt sind, stehen
mit gleichem Namen in beiden Spalten (`süßer Senf,süßer Senf,`): Dann wird daraus nie Senf +
Hinweis „süßer“, egal wie der Parser die Zeile zerlegt. Lieber hier als Aliase in Mealie
(Mealie bleibt unverändert, Rollback unberührt).

## Neue Lebensmittel nach einem Batch freigeben (`review-foods`)

```sh
mise run kochbuch -- review-foods "Kochbuch: Pilot"                 # Prüfseite pruefung.html
mise run kochbuch -- freigabe "Kochbuch: Pilot"   # jüngste pruefung-freigabe.csv im Downloadordner
mise run kochbuch -- review-foods "Kochbuch: Pilot" --apply empfehlungen   # ohne Seite: Claudes Empfehlungen
```

Ist alles mit einer geprüften Empfehlung geklärt (`finding_hints.csv`, `food_hints.csv`, siehe
Skill `pruefseite`), schreibt `review-foods` keine Seite; dann übernimmt `--apply empfehlungen`.

Gemeinsame Prüfseite `data/<album>/pruefung.html` mit zwei Teilen und einer Freigabedatei:

- **Zutaten mit Funden** (Zutaten-Prüfung über alle Rezepte des Albums): pro Zeile ein Feld für
  die korrigierte Zeile (z. B. Druckfehler „150 Kohlrabi“ -> „150 g Kohlrabi“). `--apply`
  schreibt sie nach `data/<album>/line_fixes.csv`. Leer lassen, wenn es so passt.
- **Neue Lebensmittel**: behalten oder zuordnen, siehe unten.

Listet die neu angelegten Lebensmittel des Albums, die weder in `approved_foods.csv` noch in
`food_aliases.csv` stehen, mit ihren Rezeptzeilen und ähnlichen vorhandenen Einträgen (Reste
alter Importe wie „Gemüsezwiebel (n)“ ausgenommen). Das Sprachmodell schlägt „behalten“ oder
„zuordnen zu … mit Hinweis …“ vor (gecacht, ca. 1 Cent), der Nutzer ändert auf der Seite und lädt
die Freigabe herunter. `--apply` schreibt `approved_foods.csv`, `food_aliases.csv` bzw. `line_fixes.csv` und zerlegt
die Zutaten der betroffenen Rezepte gleich neu (`refresh`, siehe `docs/ablauf.md`), statt sie neu
anzulegen.

## Einheiten vorab prüfen (`check-units`)

```sh
mise run kochbuch -- check-units           # fehlende Einheiten und fehlende Plurale zeigen
mise run kochbuch -- check-units --apply   # anlegen bzw. Plural setzen
```

`units.csv` ist die Prüfliste typischer Kochbuch-Einheiten (`name,pluralName,abbreviation`).
Fehlt eine Einheit in Mealie, weicht der Parser auf eine ähnlich klingende aus („1 Rolle
Blätterteig“ -> Knolle). Bewusst nicht in der Liste (Nutzer): Würfel („in Würfel geschnitten“) und
Päckchen (gibt es als Packung, Abkürzung „Pck“). Vor dem ersten Import eines Buchs laufen lassen; danach betroffene
Zeilen mit `refresh --neu-fragen` neu zerlegen.

## Namen korrigieren (`fix-names`)

Mealie zeigt bei Mengen über 1 den Pluralnamen eines Lebensmittels bzw. einer Einheit. Viele
ältere Einträge hatten falsche („orange juices“, „Sonnenblumenöle“) oder nur Pluralnamen
(„1 Zweige“). Eine Zeile pro Feld; zum Aufteilen einer Einheit erst `name` umbenennen, dann
`pluralName` des neuen Namens setzen.

```sh
mise run kochbuch -- fix-names --dry-run   # zeigen, was sich ändert
mise run kochbuch -- fix-names             # ändern, alte Werte in data/name-fixes-backup.json
mise run kochbuch -- fix-names --undo      # alte Werte exakt wiederherstellen
mise run kochbuch -- fix-names --add <freigabe.csv>   # Freigabe von der Prüfseite übernehmen
```

Idempotent; der Import wendet `name_fixes.csv` am Ende jedes Laufs automatisch an (auch auf neu
angelegte Einträge).

## Alle Namen prüfen lassen (`review-names`)

```sh
mise run kochbuch -- review-names
```

Liest alle Lebensmittel/Einheiten mit Verwendung und Beispielzeilen (`stammdaten.py`), das
Sprachmodell schlägt Korrekturen vor (Plural, Übersetzung englischer Namen, Schreibweise;
Antworten gecacht in `data/stammdaten/answers/`, kostet wenige Cent). Prüfseite
`data/stammdaten/review.html`: pro Zeile übernehmen/verwerfen, Freigabe als CSV herunterladen ->
`fix-names --add`. Eigennamen und im Deutschen übliche Fremdwörter bleiben (Worcestershire-Sauce,
Sambal Oelek, Miso, Tahini ...). Konflikte (Name existiert schon) und kaputte Einträge sind dort
nur gelistet, dafür sind `merge` und `reparse` da.

## Dubletten zusammenführen (`merge`)

```sh
mise run kochbuch -- merge --dry-run   # zeigen, welche Rezeptzeilen umgehängt würden
mise run kochbuch -- merge             # vorher Mealie-Backup!
```

Nutzt Mealies `units/merge` bzw. `foods/merge` (hängt Rezepte um, löscht den doppelten
Eintrag). Vorher wird jede betroffene Rezeptzeile in `data/stammdaten/merge-log.json`
protokolliert, damit sich der Inhalt notfalls wiederherstellen lässt (nur die interne ID des
gelöschten Eintrags wäre neu). Nicht über `--undo` umkehrbar - deshalb erst Backup.

## Alte Rezeptzeilen neu zerlegen (`reparse`)

Ältere Rezepte (vor diesem Tool importiert) haben Zeilen, bei denen Mealies Parser die ganze
Zeile zum Lebensmittel gemacht hat („EL Butter“, „Salz und Pfeffer“) oder ein Adjektiv zur
Einheit („kleine“).

```sh
mise run kochbuch -- reparse                     # Plan + Prüfseite, schreibt nichts
mise run kochbuch -- reparse --apply <freigabe>  # genau die freigegebenen Zeilen schreiben
```

Der Plan legt nichts an (neue Lebensmittel werden nur vorgemerkt) und markiert Zeilen, bei denen
Text verloren ginge. `--apply` sichert vorher die komplette Zutatenliste jedes Rezepts
(`data/stammdaten/reparse-log.json`) und ist idempotent: ein zweiter Aufruf schreibt nichts
doppelt.
