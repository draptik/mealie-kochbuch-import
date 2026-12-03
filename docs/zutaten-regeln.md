# Zutaten-Regeln

Wie aus einer gedruckten Zutatenzeile Menge, Einheit, Lebensmittel und Hinweis in Mealie werden.
Grundlage ist Mealies Parser (`openai`), danach repariert `importer.structured_ingredients`.
Alle Regeln sind im echten Lauf bestätigt, die mit „Nutzer“ markierten sind Entscheidungen des
Nutzers. Prüfung nach jedem Import: `audit` (siehe [ablauf.md](ablauf.md)).

## Lebensmittel finden

- Lebensmittel/Einheiten werden einmal komplett geladen (Mealies Suche liefert nur die ersten
  Treffer). Nachschlagen ohne Bindestriche („Dijon-Senf“ = „Dijonsenf“), Plural -> vorhandener
  Singular, Einheiten auch über ihre Abkürzung.
- Gebeugte Formen werden auf Vorhandenes zurückgeführt (`uninflected`, seit Buch 4): „schwarzem
  Pfeffer“ -> schwarzer Pfeffer, „saurer Sahne“ -> saure Sahne, „Kräutern der Provence“ ->
  Kräuter der Provence, auch über `food_aliases.csv` („edelsüßem Paprikapulver“). Nur wenn die
  Grundform als Lebensmittel oder Alias schon existiert; das letzte Wort behält sein Ende
  („Fenchelgrün“). Sorten bleiben eigene Lebensmittel, weil alle Wörter erhalten bleiben.
- Vor dem Parser umgestellt (`for_parser`), weil Mealie sonst kein Lebensmittel findet:
  „wenige/ein paar/einige Tropfen X (…)“ -> „X (…; wenige Tropfen)“, „Spritzern“ -> „Spritzer“.
  `originalText` bleibt wie im Buch.
- Unscharfe Treffer des Parsers werden verworfen (`_names_food`).
- `food_aliases.csv` gilt auch, wenn der Parser schon verknüpft hat (Chiliflocke ->
  Chiliflocken); siehe [stammdaten.md](stammdaten.md).
- Mealie hatte Lebensmittel mit Leerzeichen am Rand doppelt („ Butter“/„Butter“); der saubere
  Name gewinnt (inzwischen zusammengeführt).
- Der Parser ist nicht deterministisch: Jeder Lauf kann andere neue Lebensmittel liefern -
  Liste nach jedem Import ansehen, ggf. `food_aliases.csv` ergänzen.

## Beiwörter und Hinweise

- Beiwörter werden abgetrennt (`split_descriptors`: „superfrische Eier“ -> Eier + Hinweis),
  nicht doppelt (Wortstamm-Vergleich). Zubereitung (gerieben, gehackt, gewürfelt, geschält)
  ist Beiwort.
- **Sorten sind eigene Lebensmittel** (Nutzer): „getrocknet“ ist bewusst kein Beiwort;
  getrocknete Tomaten, süßer Senf usw. nie auf das Grundlebensmittel abbilden.
- „jung“ ist Beiwort wie „frisch“ (junge Möhren -> Möhre + Hinweis, Nutzer); Sorten wie junger
  Gouda oder Junge Jackfrucht stehen mit gleichem Namen in beiden Spalten von `food_aliases.csv`.
- „etwas Öl“ -> Öl; „optional“ / „nach Geschmack“ / „nach Belieben“ -> Hinweis.
- „oder …“-Alternativen, die der Parser verschluckt, kommen in den Hinweis - einmal, nie in den
  Namen („Bittersalat, z. B. Rauke oder Frisèe“ -> Bittersalat + Hinweis).
- Spannen („1–2“, auch mit „ca.“ und im Hinweis wie „à 80–100 g“): kleinere Zahl als Menge,
  Spanne in den Hinweis.
- „ca.“ vor einer einzelnen Menge („ca. 400 g Pimientos de Padrón“) fällt weg: Mealie kann nichts
  vor die Menge setzen, „ca. 400“ im Hinweis wirkte doppelt (Nutzer, 02.12.2026).
- Gemeinsames Beiwort bei aufgeteilten Zeilen in Grundform („Minze/Basilikum – kleinblättrig“,
  Nutzer). Erklärung in Klammern, die schon im Namen steckt, ist keine zweite Zutat.

## Mehrere Zutaten in einer Zeile

- Zweite Zutat im Parser-Hinweis („Salz“ + „Pfeffer“, „und getrockneter Majoran“) -> eigene
  Zeile, wenn jeder Teil ein vorhandenes Lebensmittel ist und keine Zahl/kein „oder“ vorkommt.
  „Salz, Pfeffer“ wird ebenso aufgeteilt. Ein Beiwort davor bleibt bei der ersten Zutat
  („etwas; und Zitronenschalenabrieb“), freigegebene Zuordnungen gelten auch hier.
- Aufzählungen ohne „je“: Menge nur an der ersten Zutat; mit „je“ bekommt jede Zeile die Menge.

## Einheiten

- „Stück“ statt Mealies „Stückchen“.
- Einheit statt Lebensmittel („1 Lorbeerblatt“), Einheit im Namen („Scheibe ... Kochschinken“).
- Einheit, die im Lebensmittel steckt, fällt weg („1 Knoblauchzehe“ statt „1 Zehe
  Knoblauchzehe“, „2 Salatblätter“); zerlegt der Parser ein Wort in Einheit + Lebensmittel
  („Lorbeer“ + „Blatt“) oder macht er aus einem Wortanfang eine Einheit („Bundmöhren“ -> „Bund“
  + Möhre), gilt das ganze Wort. Steht die Einheit hinter einem Bindestrich, ist sie ein eigenes
  Wort („2 Yufkateig-Platten“ -> 2 Platte Yufka).
- Keine Einheit doppelt im Hinweis; eine Einheit direkt nach einer Zahl im Hinweis bleibt
  („à 125 g“).

## Abschnitte und Text

- Allgemeine Abschnittstitel der Mealie-KI („Zutaten“, „Zubereitung“) werden entfernt, Mealie
  zeigt sie ohnehin als Überschrift; echte Abschnitte („Teig“) bleiben.
- Worcestersauce Dresdner Art -> Worcestershire-Sauce + Hinweis (Nutzer bestätigt).

## Singular und Plural

Mealie zeigt den Singular bei Menge ≤ 1, sonst den Plural - auch nach Einheiten („2 EL
Pinienkerne“ zeigt den Plural).

**Neue Lebensmittel** (`names.NounForms`): Das Sprachmodell bestimmt Singular/Plural anhand der
Rezeptzeile (Cache `data/noun-forms.json`, Vorrang hat `noun_forms.csv`). Die Zeile entscheidet:

- ohne Einheit gezählt (auch mit „Stück“) -> normal (Minzeblatt/Minzeblätter)
- zählbar mit Einheit/Gewicht oder Kleinteiliges -> beidemal Plural (Zwetschgen, Pinienkerne,
  Beeren)
- Masse/Geschnittenes -> beidemal Singular (Zunge, Sandwichtoast)

Geänderte Schreibweise wird verworfen (`same_spelling`: höchstens die letzten 3 Zeichen dürfen
abweichen). Gezählte Blätter sind eigene Lebensmittel (Minzeblatt, Salatblatt).

**Vorhandene Lebensmittel** mit Einheit: Name selbst in Pluralform (Pinienkerne, Blaubeeren) per
`name_fixes.csv`. Einheiten mit Singular/Plural (Zweig/Zweige, Scheibe/Scheiben, Blatt/Blätter,
Kugel, Kapsel, Korn usw.).

**Fund „Plural zweifelhaft“:** nicht als „so lassen“ empfehlen, sondern die Pluralform des
Lebensmittels prüfen und falls nötig über `name_fixes.csv` + `fix-names` korrigieren. Beispiel:
„300 g weißer Rettich“ zeigte „300 Gramm Weiße Rettiche“; abgewogene Ware bekommt auch im Plural
die Einzahlform (`foods,Weißer Rettich,pluralName,Weißer Rettich`, Nutzer 02.12.2026).

## Freigegebene neue Lebensmittel aus dem Testlauf

Werden beim Import ohne erneute Freigabe angelegt (30): Ananasringe, Bandnudeln, Beeren,
Cornichons, Erdbeermarmelade, Estragonessig, Himbeer-Baisers, Ingwermarmelade, Kalbsschnitzel,
Kochschinken, Kokosnussflocken, Lachsfiletschnitte, Lollo bianco, Mini-Zwieback, Ouzo,
Pflaumensaft, Rhabarber-Erdbeer-Marmelade, Rührkuchen, Salatblätter, Sandwichtoast, Wiener
Boden, Zunge, Zwetschgen, eingelegte Pflaumen, getrocknete Tomaten, luftgetrockneter Schinken,
rote Langpaprika, süßer Senf, süßes Popcorn, süßes Zopfbrot; Einheiten Blätter, Stück,
Schälchen.
