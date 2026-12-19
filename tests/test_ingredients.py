"""Offline-Tests fürs Zerlegen der Zutaten (Fake-Mealie, keine API-Aufrufe)."""

import pytest
from fakes import FakeMealie

from kochbuch_import import ingredients


def test_parse_cache_gives_same_answer_and_current_ids(tmp_path):
    mealie = FakeMealie(existing_foods=("Salz", "Mehl"))
    answers = iter(["Salz", "Zucker"])  # zweite Antwort wäre anders - darf nicht gefragt werden
    calls = []

    def parse(lines):
        calls.append(lines)
        return [{"input": x, "ingredient": {"food": {"id": "food-Salz", "name": next(answers)}}} for x in lines]

    mealie.parse_ingredients = parse
    mealie.parse_cache = ingredients.ParseCache(tmp_path / "cache.json")
    first = ingredients._parse(mealie, ["etwas Salz", "etwas Salz"])
    assert calls == [["etwas Salz"]] and first[1]["ingredient"]["food"]["name"] == "Salz"
    del mealie.foods["Salz"]  # Lebensmittel inzwischen entfernt: gespeicherte ID gilt nicht mehr
    again = ingredients.ParseCache(tmp_path / "cache.json")  # neuer Lauf liest die Datei
    mealie.parse_cache = again
    assert ingredients._parse(mealie, ["etwas Salz"])[0]["ingredient"]["food"] == {"id": None, "name": "Salz"}
    assert len(calls) == 1
    mealie.parse_cache = ingredients.ParseCache(tmp_path / "cache.json", fresh=True)
    assert ingredients._parse(mealie, ["etwas Salz"])[0]["ingredient"]["food"]["name"] == "Zucker"
    assert len(calls) == 2


def test_range_not_twice_when_parser_writes_upper_bound():
    # Batch 8, R183: Parser schreibt "bis 300 ml" in den Hinweis
    assert ingredients._with_range("bis 300 ml", "200–300 ml Gemüsebrühe") == "200–300"
    assert ingredients._with_range("bis 300 ml, heiß", "200–300 ml Gemüsebrühe") == "heiß, 200–300"
    assert ingredients._with_range("", "200–300 ml Gemüsebrühe") == "200–300"


def test_fuzzy_food_match_is_rejected():
    gram = {"name": "Gramm", "abbreviation": "g"}
    spaghetti = {"quantity": 175, "unit": gram, "food": {"id": "f1", "name": "Spaghetti"}, "note": ""}
    assert ingredients._food(spaghetti, "175 g Spaghettini") == {"id": None, "name": "Spaghettini"}
    ml = {"name": "Milliliter", "abbreviation": "ml"}
    water = {"quantity": 75, "unit": ml, "food": {"id": "f2", "name": "EL Nudelkochwasser"}, "note": ""}
    assert ingredients._food(water, "75 ml Nudelkochwasser") == {"id": None, "name": "Nudelkochwasser"}
    # Plural und Hinweis: vorhandenes Lebensmittel bleibt verknüpft
    onion = {"food": {"id": "f3", "name": "Perlzwiebel"}, "note": "aus dem Glas", "unit": None}
    assert ingredients._food(onion, "4 EL Perlzwiebeln aus dem Glas")["id"] == "f3"
    tofu = {"food": {"id": "f4", "name": "Seidentofu"}, "note": "firm", "unit": gram}
    assert ingredients._food(tofu, "300 g Seidentofu „firm“")["id"] == "f4"


def test_split_descriptors():
    assert ingredients.split_descriptors("superfrische Eier") == ("Eier", "superfrische")
    assert ingredients.split_descriptors("kalte Gemüsebrühe") == ("Gemüsebrühe", "kalte")
    assert ingredients.split_descriptors("eine Handvoll Beeren") == ("Beeren", "eine Handvoll")
    assert ingredients.split_descriptors("etwas Öl") == ("Öl", "etwas")
    assert ingredients.split_descriptors("getrocknete Tomaten") == ("getrocknete Tomaten", "")  # eigenes Lebensmittel
    assert ingredients.split_descriptors("frisch") == ("frisch", "")  # nie alles wegnehmen


def test_descriptors_link_existing_food():
    mealie = FakeMealie(existing_foods=("Eier", "Öl", "Tomaten"))
    parsed = {
        "2 superfrische Eier": {"quantity": 2, "unit": None, "food": {"id": None, "name": "superfrische Eier"}},
        "etwas Öl": {"quantity": 0, "unit": None, "food": None, "note": "etwas Öl"},
        "50 g getrocknete Tomaten": {
            "quantity": 50,
            "unit": {"id": "unit-g", "name": "Gramm"},
            "food": {"id": None, "name": "getrocknete Tomaten"},
        },
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    result = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    eggs, oil, tomatoes = result
    assert (eggs["food"]["id"], eggs["note"]) == ("food-Eier", "superfrische")
    assert (oil["food"]["id"], oil["note"]) == ("food-Öl", "etwas")
    assert tomatoes["food"]["name"] == "getrocknete Tomaten"  # neu angelegt, nicht mit Tomaten verknüpft
    assert [f["name"] for f in mealie.created_foods] == ["getrocknete Tomaten"]


def test_parser_quirks_are_repaired():
    mealie = FakeMealie(existing_foods=("Salz", "Pfeffer", "Lorbeerblatt", "Bratwurst", "Dijonsenf"))
    scheiben = {"id": "unit-sch", "name": "Scheiben"}
    parsed = {
        "1 Lorbeerblatt": {"quantity": 1, "unit": {"id": None, "name": "Lorbeerblatt"}, "food": None},
        "1 Scheibe echter Kochschinken": {
            "quantity": 1,
            "unit": scheiben,
            "food": {"id": None, "name": "Scheibe echter Kochschinken"},
        },
        "Salz, Pfeffer": {"quantity": 0, "unit": None, "food": {"id": None, "name": "Salz, Pfeffer"}},
        "2 lange Lieblingsbratwürste": {
            "quantity": 2,
            "unit": None,
            "food": {"id": None, "name": "lange Lieblingsbratwürste"},
        },
        "1 EL scharfer Dijonsenf": {"quantity": 1, "unit": None, "food": {"id": None, "name": "scharfer Dijonsenf"}},
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    current = [{"note": line, "referenceId": f"ref{i}"} for i, line in enumerate(parsed)]
    bay, ham, salt, pepper, sausage, mustard = ingredients.structured_ingredients(mealie, current)
    assert (bay["food"]["id"], bay["unit"]) == ("food-Lorbeerblatt", None)
    assert (ham["unit"], ham["food"]["name"], ham["note"]) == (scheiben, "Kochschinken", "echter")
    assert (salt["food"]["id"], pepper["food"]["id"]) == ("food-Salz", "food-Pfeffer")
    assert (salt["referenceId"], pepper["referenceId"]) == ("ref2", None)
    assert salt["originalText"] == pepper["originalText"] == "Salz, Pfeffer"
    assert (sausage["food"]["id"], sausage["note"]) == ("food-Bratwurst", "lange")
    assert (mustard["food"]["id"], mustard["note"]) == ("food-Dijonsenf", "scharfer")
    assert [f["name"] for f in mealie.created_foods] == ["Kochschinken"]
    assert mealie.created_units == []  # "Lorbeerblatt" wurde keine Einheit


def test_second_food_in_note_gets_own_row():
    mealie = FakeMealie(existing_foods=("Salz", "Pfeffer", "Kümmelsaat", "Kümmel", "Majoran", "Zucker"))
    tl = {"id": "unit-tl", "name": "Teelöffel"}
    parsed = {
        "Salz, Pfeffer": {"quantity": 0, "unit": None, "food": {"id": "food-Salz", "name": "Salz"}, "note": "Pfeffer"},
        "1 TL Kümmelsaat und getrockneter Majoran": {
            "quantity": 1,
            "unit": tl,
            "food": {"id": "food-Kümmelsaat", "name": "Kümmelsaat"},
            "note": "und getrockneter Majoran",
        },
        "Pfeffer aus der Mühle": {
            "quantity": 0,
            "unit": None,
            "food": {"id": "food-Pfeffer", "name": "Pfeffer"},
            "note": "aus der Mühle",
        },
        "Zucker, 2 EL Salz": {
            "quantity": 0,
            "unit": None,
            "food": {"id": "food-Zucker", "name": "Zucker"},
            "note": "2 EL Salz",
        },
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    current = [
        {"note": line, "referenceId": f"ref{i}", "title": "Teig" if i == 1 else None} for i, line in enumerate(parsed)
    ]
    salt, pepper, caraway, marjoram, mill, sugar = ingredients.structured_ingredients(mealie, current)
    assert (salt["food"]["id"], salt["note"], pepper["food"]["id"]) == ("food-Salz", "", "food-Pfeffer")
    assert (salt["referenceId"], pepper["referenceId"]) == ("ref0", None)
    assert (caraway["quantity"], caraway["unit"], caraway["note"], caraway["title"]) == (1, tl, "", "Teig")
    assert (marjoram["food"]["id"], marjoram["note"], marjoram["quantity"]) == ("food-Majoran", "getrockneter", 0)
    assert (marjoram["referenceId"], marjoram["title"]) == (None, None)
    assert marjoram["originalText"] == "1 TL Kümmelsaat und getrockneter Majoran"
    assert mill["note"] == "aus der Mühle"  # kein Lebensmittel -> Hinweis bleibt
    assert sugar["note"] == "2 EL Salz"  # Menge im Hinweis -> nicht aufteilen
    assert mealie.created_foods == []


def test_descriptor_not_repeated_and_alternative_kept():
    mealie = FakeMealie(existing_foods=("Kochschinken", "Rinderbrühe", "Gemüsebrühe"))
    scheiben, el = {"id": "unit-sch", "name": "Scheiben"}, {"id": "unit-el", "name": "Esslöffel"}
    parsed = {
        "1 Scheibe echter Kochschinken (ca. 125 g)": {
            "quantity": 1,
            "unit": scheiben,
            "food": {"id": None, "name": "echter Kochschinken"},
            "note": "echt; ca. 125 g",
        },
        "4 EL Rinderbrühe (oder Gemüsebrühe)": {
            "quantity": 4,
            "unit": el,
            "food": {"id": "food-Rinderbrühe", "name": "Rinderbrühe"},
            "note": None,
        },
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    ham, broth = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])  # keine 3. Zeile
    assert (ham["food"]["id"], ham["note"]) == ("food-Kochschinken", "echt, ca. 125 g")  # ";" vereinheitlicht
    assert broth["note"] == "oder Gemüsebrühe"
    assert ingredients.merge_note("superfrische", "superfrische, M") == "superfrische, M"
    assert ingredients.merge_note("lange", "") == "lange"


def test_aliases_ranges_and_piece_unit():
    mealie = FakeMealie(existing_foods=("Gruyère", "Bohnenkraut", "Senf", "Tomate", "Rührkuchen"))
    parsed = {
        "60 g Gruyère-Käse, gerieben": {
            "quantity": 60,
            "unit": {"id": "unit-g", "name": "Gramm"},
            "food": {"id": None, "name": "Gruyère-Käse"},
            "note": "gerieben",
        },
        "getrocknetes Bohnenkraut": {
            "quantity": 0,
            "unit": None,
            "food": {"id": None, "name": "getrocknetes Bohnenkraut"},
        },
        "süßer Senf": {"quantity": 0, "unit": None, "food": {"id": None, "name": "süßer Senf"}},
        "1–2 kleine Tomaten": {
            "quantity": 1,
            "unit": None,
            "food": {"id": "food-Tomate", "name": "Tomate"},
            "note": "kleine",
        },
        "1 Stück Rührkuchen": {
            "quantity": 1,
            "unit": {"id": "unit-st", "name": "Stückchen"},
            "food": {"id": "food-Rührkuchen", "name": "Rührkuchen"},
        },
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    cheese, savory, mustard, tomato, cake = ingredients.structured_ingredients(
        mealie, [{"note": line} for line in parsed]
    )
    assert (cheese["food"]["id"], cheese["note"]) == ("food-Gruyère", "gerieben")
    assert (savory["food"]["id"], savory["note"]) == ("food-Bohnenkraut", "getrocknetes")
    assert (mustard["food"]["name"], mustard["note"]) == ("süßer Senf", "")  # eigenes Lebensmittel, nicht Senf
    assert (tomato["quantity"], tomato["note"]) == (1, "kleine, 1–2")
    assert cake["unit"]["name"] == "Stück"
    assert [f["name"] for f in mealie.created_foods] == ["süßer Senf"]
    assert [u["name"] for u in mealie.created_units] == ["Stück"]


def test_food_aliases_file_is_valid():
    aliases = ingredients.load_food_aliases()
    assert aliases["getrocknetes Bohnenkraut".casefold()] == ("Bohnenkraut", "getrocknetes")
    assert aliases["süßer Senf".casefold()] == ("süßer Senf", "")  # Nutzer: eigenes Lebensmittel
    assert all(food for food, _ in aliases.values())


def test_whole_line_in_note_is_split_into_food_and_hint():
    mealie = FakeMealie(existing_foods=("Meerrettich",))
    line = "optional: frisch geriebene Meerrettichwurzel nach Geschmack"
    mealie.parse_ingredients = lambda lines: [
        {"input": line, "ingredient": {"quantity": 0, "unit": None, "food": None, "note": line}}
    ]
    (horseradish,) = ingredients.structured_ingredients(mealie, [{"note": line}])
    assert horseradish["food"]["id"] == "food-Meerrettich"
    assert horseradish["note"] == "frisch geriebene, optional, nach Geschmack"


def test_own_food_is_not_mapped_to_base_food():
    mealie = FakeMealie(existing_foods=("Senf",))
    parsed = {
        "süßer Senf": {"quantity": 0, "unit": None, "food": {"id": "food-Senf", "name": "Senf"}, "note": "süßer"},
        "1 EL Senf": {"quantity": 1, "unit": None, "food": {"id": "food-Senf", "name": "Senf"}},
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    sweet, plain = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    assert (sweet["food"]["name"], sweet["note"]) == ("süßer Senf", "")
    assert plain["food"]["id"] == "food-Senf"
    assert [f["name"] for f in mealie.created_foods] == ["süßer Senf"]


def test_generic_section_titles_are_dropped():
    mealie = FakeMealie(existing_foods=("Mehl", "Zucker"))
    current = [
        {"title": "Zutaten", "note": "300 g Mehl"},
        {"title": "Teig:", "note": ""},  # echte Zwischenüberschrift ohne Zeile bleibt
        {"title": "Zutaten", "note": ""},  # allgemeine Überschrift ohne Zeile fällt weg
        {"title": None, "note": "Zucker"},
    ]
    result = ingredients.structured_ingredients(mealie, current)
    assert [(row["title"], row.get("originalText")) for row in result] == [
        (None, "300 g Mehl"),
        ("Teig:", None),
        (None, "Zucker"),
    ]
    assert ingredients.without_generic_titles([{"title": "Füllung", "text": "x"}]) is None


def test_each_splits_with_quantity_and_plural_lookup():
    mealie = FakeMealie(existing_foods=("Minze", "Basilikum", "Minigurken"))
    zweige = {"id": "unit-zw", "name": "Zweige"}
    parsed = {
        "je 2 Zweiglein kleinblättrige Minze und Basilikum": {
            "quantity": 2,
            "unit": zweige,
            "food": {"id": None, "name": "kleinblättrige Minze und Basilikum"},
            "note": "je",
        },
        "½ Minigurke": {"quantity": 0.5, "unit": None, "food": {"id": None, "name": "Minigurke"}},
        "2 EL Minze und Basilikum": {"quantity": 2, "unit": None, "food": {"id": None, "name": "Minze und Basilikum"}},
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    mint, basil, cucumber, mixed_mint, mixed_basil = ingredients.structured_ingredients(
        mealie, [{"note": line} for line in parsed]
    )
    assert (mint["food"]["id"], mint["quantity"], mint["unit"], mint["note"]) == (
        "food-Minze",
        2,
        zweige,
        "kleinblättrig",
    )
    assert (basil["food"]["id"], basil["quantity"], basil["unit"]) == ("food-Basilikum", 2, zweige)
    assert basil["note"] == "kleinblättrig"  # ungebeugt, passt zu die Minze und der Basilikum
    assert cucumber["food"]["id"] == "food-Minigurken"
    # ohne "je": Menge nur an der ersten Zutat, die ganze Zeile steht in originalText
    assert (mixed_mint["food"]["id"], mixed_mint["quantity"]) == ("food-Minze", 2)
    assert (mixed_basil["food"]["id"], mixed_basil["quantity"], mixed_basil["unit"]) == ("food-Basilikum", 0, None)


def test_compound_word_taken_for_existing_unit_is_the_food():
    mealie = FakeMealie(existing_foods=("Minze", "Lollo bianco"))
    blaetter = {"id": "unit-bl", "name": "Blätter"}
    parsed = {
        "12 kleine Minzeblätter": {"quantity": 12, "unit": blaetter, "food": None, "note": "kleine"},
        "2 Blätter Lollo bianco": {
            "quantity": 2,
            "unit": blaetter,
            "food": {"id": "food-Lollo bianco", "name": "Lollo bianco"},
        },
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    mint, lettuce = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    # gezählte Blätter sind ein eigenes Lebensmittel (Nutzer: "12 Minzeblätter", nicht "12 Minze")
    assert (mint["food"]["name"], mint["unit"], mint["quantity"], mint["note"]) == ("Minzeblätter", None, 12, "kleine")
    assert lettuce["unit"] == blaetter  # echte Einheit bleibt


def test_unit_that_is_an_existing_food_becomes_the_food():
    mealie = FakeMealie(existing_foods=("Knoblauchzehe",))
    zehen = {"id": "unit-kz", "name": "Knoblauchzehen"}  # vom Parser angelegte Einheit
    parsed = {
        "3 große Knoblauchzehen, zerdrückt": {"quantity": 3, "unit": zehen, "food": None, "note": "große, zerdrückt"}
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    (garlic,) = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    assert (garlic["food"]["id"], garlic["unit"], garlic["quantity"]) == ("food-Knoblauchzehe", None, 3)
    assert "große" in garlic["note"]


def test_plural_unit_doubling_the_food_is_dropped():
    mealie = FakeMealie(existing_foods=("Knoblauchzehe",))
    zehen = {"id": "unit-kz", "name": "Knoblauchzehen"}
    food = {"id": "food-Knoblauchzehe", "name": "Knoblauchzehe"}
    parsed = {"3 Knoblauchzehen, zerdrückt": {"quantity": 3, "unit": zehen, "food": food, "note": "zerdrückt"}}
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    (garlic,) = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    assert (garlic["food"]["id"], garlic["unit"], garlic["quantity"]) == ("food-Knoblauchzehe", None, 3)


def test_optional_alternative_and_unit_not_repeated():
    mealie = FakeMealie(existing_foods=("Orangenlikör", "Beeren"))
    handvoll = {"id": "unit-hv", "name": "Handvoll"}
    parsed = {
        "1 EL Orangenlikör (wahlweise Orangensaft)": {
            "quantity": 1,
            "unit": {"id": "unit-el", "name": "Esslöffel"},
            "food": {"id": "food-Orangenlikör", "name": "Orangenlikör"},
        },
        "eine Handvoll Beeren nach Marktlage": {
            "quantity": 1,
            "unit": handvoll,
            "food": {"id": "food-Beeren", "name": "Beeren"},
            "note": "eine Handvoll, nach Marktlage",
        },
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    liqueur, berries = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    assert liqueur["note"] == "wahlweise Orangensaft"
    assert (berries["unit"], berries["note"]) == (handvoll, "nach Marktlage")


def test_explanation_in_parentheses_is_no_second_ingredient():
    mealie = FakeMealie(existing_foods=("Chiliflocken (Pulbiber)", "Chiliflocken"))
    line = "Pul biber (Chiliflocken)"
    mealie.parse_ingredients = lambda lines: [
        {
            "input": line,
            "ingredient": {
                "quantity": 0,
                "unit": None,
                "food": {"id": None, "name": "Pul biber"},
                "note": "Chiliflocken",
            },
        }
    ]
    rows = ingredients.structured_ingredients(mealie, [{"note": line}])
    assert [r["food"]["name"] for r in rows] == ["Chiliflocken (Pulbiber)"]


def test_unit_in_food_ranges_lists_and_linked_alias():
    mealie = FakeMealie(
        existing_foods=("Knoblauchzehe", "Limette", "Salz", "Weißfischfilet", "Chiliflocke", "Chiliflocken")
    )
    zehe = {"id": "unit-z", "name": "Zehe", "pluralName": "Zehen"}
    parsed = {
        "1 Knoblauchzehe": {"quantity": 1, "unit": zehe, "food": {"id": "food-Knoblauchzehe", "name": "Knoblauchzehe"}},
        "ca. 3–4 Limetten (für 50 ml frischen Limettensaft)": {
            "quantity": 3,
            "unit": None,
            "food": {"id": "food-Limette", "name": "Limette"},
            "note": "ca.; für 50 ml frischen Limettensaft",
        },
        "2 Weißfischfilets à 80–100 g (küchenfertig, ohne Gräten)": {
            "quantity": 2,
            "unit": None,
            "food": {"id": "food-Weißfischfilet", "name": "Weißfischfilet"},
            "note": "à 80 g, küchenfertig, ohne Gräten",
        },
        "schwarze Sesamsaat, Salz": {
            "quantity": 0,
            "unit": None,
            "food": {"id": None, "name": "schwarze Sesamsaat, Salz"},
        },
        "geröstete, gesalzene Erdnüsse": {
            "quantity": 0,
            "unit": None,
            "food": {"id": None, "name": "geröstete, gesalzene Erdnüsse"},
        },
        "1 Msp. Chiliflocken": {"quantity": 1, "unit": None, "food": {"id": "food-Chiliflocke", "name": "Chiliflocke"}},
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    garlic, limes, fish, sesame, salt, peanuts, chili = ingredients.structured_ingredients(
        mealie, [{"note": line} for line in parsed]
    )
    assert garlic["unit"] is None  # nicht "1 Zehe Knoblauchzehe"
    assert limes["note"] == "für 50 ml frischen Limettensaft, ca. 3–4"
    assert fish["note"] == "à 80–100 g, küchenfertig, ohne Gräten"
    assert (sesame["food"]["name"], salt["food"]["id"]) == ("schwarze Sesamsaat", "food-Salz")
    assert peanuts["food"]["name"] == "geröstete, gesalzene Erdnüsse"  # Beiwörter, keine zwei Zutaten
    assert chili["food"]["id"] == "food-Chiliflocken"  # Tabelle, obwohl der Parser schon verknüpft hatte


def test_list_with_quantity_and_compound_unit_word():
    mealie = FakeMealie(existing_foods=("Kümmel", "Majoran", "Lorbeerblatt", "Olivenöl"))
    tl, blatt = {"id": "unit-tl", "name": "Teelöffel"}, {"id": "unit-bl", "name": "Blatt", "pluralName": "Blätter"}
    parsed = {
        "1 TL Kümmelsaat und getrockneter Majoran": {
            "quantity": 1,
            "unit": tl,
            "food": {"id": None, "name": "Kümmelsaat und getrockneter Majoran"},
        },
        "1 Lorbeerblatt": {"quantity": 1, "unit": blatt, "food": {"id": None, "name": "Lorbeer"}},
        "bestes Olivenöl": {"quantity": 0, "unit": None, "food": {"id": None, "name": "bestes Olivenöl"}},
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    caraway, marjoram, bay, oil = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    assert (caraway["food"]["id"], caraway["quantity"], caraway["unit"]) == ("food-Kümmel", 1, tl)  # Tabelle
    assert (marjoram["food"]["id"], marjoram["quantity"], marjoram["note"]) == ("food-Majoran", 0, "getrockneter")
    assert (bay["food"]["id"], bay["unit"]) == ("food-Lorbeerblatt", None)  # nicht "1 Blatt Lorbeer"
    assert (oil["food"]["id"], oil["note"]) == ("food-Olivenöl", "bestes")
    assert mealie.created_foods == []


def test_unit_after_number_stays_in_note():
    gramm = {"id": "unit-g", "name": "Gramm", "abbreviation": "g"}
    kopf = {"id": "unit-k", "name": "Kopf", "pluralName": "Köpfe"}
    assert ingredients._without_unit("davon 30 g für die Sauce", gramm) == "davon 30 g für die Sauce"
    assert ingredients._without_unit("oder ½ Kopf Spitzkohl", kopf) == "oder ½ Kopf Spitzkohl"
    assert ingredients._without_unit("TL", {"name": "Teelöffel", "abbreviation": "TL"}) == ""
    assert ingredients._without_unit("eine Handvoll, nach Marktlage", {"name": "Handvoll"}) == "nach Marktlage"


def test_new_unit_compound_unit_in_food_name_and_lost_descriptor():
    """Batch 1 „Kochbuch Schneller Teller“: Einheit noch nicht in Mealie, Einheit im Namen,
    verschlucktes Beiwort, „ersatzweise“."""
    mealie = FakeMealie(existing_foods=("Lorbeerblatt", "Dill", "Bulgur", "Marmelade"))
    zweig = {"id": "unit-zw", "name": "Zweig", "pluralName": "Zweige"}
    mealie.find_organizer = lambda kind, name: (
        zweig if kind == "units" and name in ("Zweig", "Zweige") else FakeMealie.find_organizer(mealie, kind, name)
    )
    gramm = {"id": "unit-g", "name": "Gramm"}
    parsed = {
        "1 Lorbeerblatt": {
            "quantity": 1,
            "unit": {"id": None, "name": "Blatt"},
            "food": {"id": None, "name": "Lorbeer"},
        },
        "2 Rotbarschfilets à 125–150 g": {
            "quantity": 2,
            "unit": {"id": None, "name": "Filets"},
            "food": {"id": None, "name": "Rotbarsch"},
            "note": "à 125 g",
        },
        "einige Zweige Dill": {
            "quantity": 0,
            "unit": None,
            "food": {"id": None, "name": "Zweige Dill"},
            "note": "einige",
        },
        "ein paar Zweige Dill": {"quantity": 0, "unit": None, "food": {"id": None, "name": "ein paar Zweige Dill"}},
        "100 g grober Bulgur": {"quantity": 100, "unit": gramm, "food": {"id": "food-Bulgur", "name": "Bulgur"}},
        "60 g Marmelade (ersatzweise jede Beerenmarmelade)": {
            "quantity": 60,
            "unit": gramm,
            "food": {"id": "food-Marmelade", "name": "Marmelade"},
        },
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    bay, fish, dill, dill2, bulgur, jam = ingredients.structured_ingredients(
        mealie, [{"note": line} for line in parsed]
    )
    assert (bay["food"]["id"], bay["unit"]) == ("food-Lorbeerblatt", None)  # nicht „1 Blatt Lorbeer“
    assert (fish["food"]["name"], fish["unit"], fish["note"]) == ("Rotbarschfilets", None, "à 125–150 g")
    assert (dill["food"]["id"], dill["unit"], dill["note"]) == ("food-Dill", zweig, "einige")
    assert (dill2["food"]["id"], dill2["unit"], dill2["note"]) == ("food-Dill", zweig, "ein paar")
    assert (bulgur["food"]["id"], bulgur["note"]) == ("food-Bulgur", "grober")
    assert jam["note"] == "ersatzweise jede Beerenmarmelade"
    assert mealie.created_units == []


def test_batch2_alternatives_explanations_adjectives_and_parts():
    """Batch 2 „Kochbuch Schneller Teller“: ganze Alternative, Erklärung in Klammern, gebeugte
    Adjektive, „Schale einer …“, Wortrest „er“ vorn."""
    mealie = FakeMealie(
        existing_foods=("Saiblingsfilets", "Pasta", "Butter", "Maisgrieß", "Polenta", "Zitrone", "Feta")
    )
    gramm = {"id": "unit-g", "name": "Gramm"}
    cm = {"id": "unit-cm", "name": "cm"}
    parsed = {
        "200 g Saiblingsfilets, grätenfrei (stattdessen auch Forellenfilet, Felchen oder Eglifilet)": {
            "quantity": 200,
            "unit": gramm,
            "food": {"id": "food-Saiblingsfilets", "name": "Saiblingsfilets"},
            "note": "grätenfrei",
        },
        "50 g Pasta, empfehlenswert z. B. Lasagne-Platten oder Cannelloni": {
            "quantity": 50,
            "unit": gramm,
            "food": {"id": "food-Pasta", "name": "Pasta"},
            "note": "empfehlenswert z. B.",
        },
        "40 g gesalzene Butter": {
            "quantity": 40,
            "unit": gramm,
            "food": {"id": "food-Butter", "name": "Butter"},
            "note": "gesalzen",
        },
        "75 g Maisgrieß (Polenta)": {
            "quantity": 75,
            "unit": gramm,
            "food": {"id": "food-Maisgrieß", "name": "Maisgrieß"},
            "note": "Polenta",
        },
        "2 cm Schale einer unbehandelten Zitrone": {
            "quantity": 2,
            "unit": cm,
            "food": {"id": None, "name": "Schale einer unbehandelten Zitrone"},
        },
        "60 g eingelegter Feta": {
            "quantity": 60,
            "unit": gramm,
            "food": {"id": None, "name": "er Feta"},
            "note": "eingelegt",
        },
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    rows = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    fish, pasta, butter, grits, zest, feta = rows  # keine zweite Zeile „Polenta“
    assert fish["note"] == "grätenfrei, stattdessen auch Forellenfilet, Felchen oder Eglifilet"
    assert pasta["note"] == "empfehlenswert z. B. Lasagne-Platten oder Cannelloni"
    assert butter["note"] == "gesalzen"  # nicht „gesalzene, gesalzen“
    assert (grits["food"]["id"], grits["note"]) == ("food-Maisgrieß", "Polenta")
    assert (zest["food"]["id"], zest["unit"], zest["note"]) == ("food-Zitrone", cm, "unbehandelten, Schale")
    assert (feta["food"]["id"], feta["note"]) == ("food-Feta", "eingelegt")
    assert mealie.created_foods == []


def test_approved_new_unit_is_created_from_food_name():
    mealie = FakeMealie(existing_foods=("Schnittlauch",))
    parsed = {
        "einige Halme Schnittlauch": {
            "quantity": 0,
            "unit": None,
            "food": {"id": None, "name": "Halme Schnittlauch"},
            "note": "einige",  # so liefert es Mealies Parser
        }
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    (row,) = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    assert (row["food"]["id"], row["unit"]["name"], row["note"]) == ("food-Schnittlauch", "Halm", "einige")
    assert mealie.created_units == [{"id": "unit-Halm", "name": "Halm"}] and mealie.created_foods == []


def test_ligature_and_partial_alternative_replaced():
    mealie = FakeMealie(existing_foods=("Tacofladen",))
    line = "8–10 kleine Taco\ufb02aden (oder 4–6 große Taco\ufb02aden)"
    clean = line.replace("\ufb02", "fl")
    parsed = {
        clean: {
            "quantity": 8,
            "unit": None,
            "food": {"id": "food-Tacofladen", "name": "Tacofladen"},
            "note": "kleine, alternativ 4–6",
        }
    }
    mealie.parse_ingredients = lambda lines: [{"input": x, "ingredient": parsed[x]} for x in lines]
    (row,) = ingredients.structured_ingredients(mealie, [{"note": line}])
    assert row["originalText"] == clean
    assert row["note"] == "kleine, oder 4–6 große Tacofladen, 8–10"


def test_unit_equal_to_food_and_alias_variants(tmp_path):
    mealie = FakeMealie(existing_foods=("Knoblauchzehe", "Zupfsalat", "Lammkotelett"))
    parsed = {
        "½ Knoblauchzehe": {
            "quantity": 0.5,
            "unit": {"id": None, "name": "Knoblauchzehe"},
            "food": {"id": "food-Knoblauchzehe", "name": "Knoblauchzehe"},
        },
        "20 g bunte Zupfsalatmischung": {
            "quantity": 20,
            "unit": {"id": "unit-g", "name": "Gramm"},
            "food": {"id": None, "name": "bunte Zupfsalatmischung"},
        },
        "6 Lammstielkoteletts": {"quantity": 6, "unit": None, "food": {"id": None, "name": "Lammstielkoteletts"}},
    }
    aliases = tmp_path / "aliases.csv"
    aliases.write_text(
        "name,food,note\nbunte Zupfsalat-mischung,Zupfsalat,bunt\nLammstielkotelett,Lammkotelett,Stiel\n"
    )
    mealie.parse_ingredients = lambda lines: [{"input": x, "ingredient": parsed[x]} for x in lines]
    original = ingredients.FOOD_ALIASES_FILE
    ingredients.load_food_aliases.__defaults__ = (aliases,)
    try:
        garlic, salad, lamb = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    finally:
        ingredients.load_food_aliases.__defaults__ = (original,)
    assert (garlic["food"]["id"], garlic["unit"]) == ("food-Knoblauchzehe", None)
    assert (salad["food"]["id"], salad["note"]) == ("food-Zupfsalat", "bunt")
    assert (lamb["food"]["id"], lamb["note"]) == ("food-Lammkotelett", "Stiel")
    assert mealie.created_units == [] and mealie.created_foods == []


def test_alias_with_split_adjective_and_hyphen_enumeration(tmp_path):
    mealie = FakeMealie(existing_foods=("Bio-Zitrone",))
    parsed = {
        "1 TL abgeriebene Bio-Zitronenschale": {
            "quantity": 1,
            "unit": {"id": "unit-TL", "name": "Teelöffel"},
            "food": {"id": None, "name": "Bio-Zitronenschale"},
            "note": "abgeriebene",  # so liefert es Mealies Parser
        },
        "75–100 g Somen-, Ramen- oder Udon-Nudeln": {
            "quantity": 75,
            "unit": {"id": "unit-g", "name": "Gramm"},
            "food": {"id": None, "name": "Somen-, Ramen- oder Udon-Nudeln"},
            "note": "Ramen- oder Udon-Nudeln",
        },
    }
    aliases = tmp_path / "aliases.csv"
    aliases.write_text(
        "name,food,note\nabgeriebene Bio-Zitronenschale,Bio-Zitrone,abgeriebene Schale\n"
        '"Somen-, Ramen- oder Udon-Nudeln",Somen-Nudeln,oder Ramen- oder Udon-Nudeln\n'
    )
    mealie.parse_ingredients = lambda lines: [{"input": x, "ingredient": parsed[x]} for x in lines]
    original = ingredients.FOOD_ALIASES_FILE
    ingredients.load_food_aliases.__defaults__ = (aliases,)
    try:
        lemon, noodles = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    finally:
        ingredients.load_food_aliases.__defaults__ = (original,)
    assert (lemon["food"]["id"], lemon["note"]) == ("food-Bio-Zitrone", "abgeriebene Schale")
    assert noodles["food"]["name"].startswith("Somen-Nudel")
    assert noodles["note"] == "oder Ramen- oder Udon-Nudeln, 75–100"


def test_existing_food_finds_plural_name():
    mealie = FakeMealie(existing_foods=("Hokkaidokürbisse", "Cranberrys", "Röstzwiebeln"))
    for name, found in (
        ("Hokkaidokürbis", "Hokkaidokürbisse"),
        ("Cranberry", "Cranberrys"),
        ("Röstzwiebel", "Röstzwiebeln"),
    ):
        assert ingredients.existing_food(mealie, name)["name"] == found


def test_batch5_singular_alias_ground_descriptor_own_food(tmp_path):
    mealie = FakeMealie(existing_foods=("Ingwer", "Kardamom", "eingelegter Sushi-Ingwer"))
    parsed = {
        "20 g Ingwerknolle": {
            "quantity": 20,
            "unit": {"id": "unit-g", "name": "Gramm"},
            "food": {"id": None, "name": "Ingwerknolle"},
        },
        "1 Msp. gemahlener Kardamom": {
            "quantity": 1,
            "unit": {"id": "unit-Msp", "name": "Msp"},
            "food": {"id": None, "name": "gemahlener Kardamom"},
        },
        "250 ml dunkles Malzbier": {
            "quantity": 250,
            "unit": {"id": "unit-ml", "name": "Milliliter"},
            "food": {"id": None, "name": "Malzbier"},
            "note": "dunkles",  # so liefert es Mealies Parser
        },
        "50 g eingelegter Sushi-Ingwer": {
            "quantity": 50,
            "unit": {"id": "unit-g", "name": "Gramm"},
            "food": {"id": "food-eingelegter Sushi-Ingwer", "name": "eingelegter Sushi-Ingwer"},
        },
    }
    aliases, approved = tmp_path / "aliases.csv", tmp_path / "approved.csv"
    aliases.write_text("name,food,note\nIngwerknollen,Ingwer,Knolle\n")
    approved.write_text("name\ndunkles Malzbier\nPorree\n")
    mealie.parse_ingredients = lambda lines: [{"input": x, "ingredient": parsed[x]} for x in lines]
    originals = ingredients.load_food_aliases.__defaults__, ingredients.load_own_foods.__defaults__
    ingredients.load_food_aliases.__defaults__, ingredients.load_own_foods.__defaults__ = (aliases,), (approved,)
    try:
        ginger, cardamom, beer, sushi = ingredients.structured_ingredients(mealie, [{"note": x} for x in parsed])
    finally:
        ingredients.load_food_aliases.__defaults__, ingredients.load_own_foods.__defaults__ = originals
    assert (ginger["food"]["id"], ginger["note"]) == ("food-Ingwer", "Knolle")
    assert (cardamom["food"]["id"], cardamom["note"]) == ("food-Kardamom", "gemahlener")
    assert (beer["food"]["name"], beer["note"]) == ("dunkles Malzbier", "")
    assert sushi["note"] == ""


def test_garbled_parse_retried_name_words_and_range_not_repeated():
    mealie = FakeMealie(existing_foods=("eingelegter Sushi-Ingwer", "Schlagsahne"))
    good = {
        "50 g eingelegter Sushi-Ingwer": {
            "quantity": 50,
            "unit": {"id": "unit-g", "name": "Gramm"},
            "food": {"id": "food-eingelegter Sushi-Ingwer", "name": "eingelegter Sushi-Ingwer"},
            "note": "eingelegter",  # so liefert es Mealies Parser
        },
        "25–50 ml Schlagsahne": {
            "quantity": 25,
            "unit": {"id": "unit-ml", "name": "Milliliter"},
            "food": {"id": "food-Schlagsahne", "name": "Schlagsahne"},
            "note": "25–50 ml",
        },
    }
    garbled = {**good, "25–50 ml Schlagsahne": {**good["25–50 ml Schlagsahne"], "food": {"id": None, "name": "\r6l"}}}
    answers = iter([garbled, good])
    mealie.parse_ingredients = lambda lines: [{"input": x, "ingredient": a[x]} for a in [next(answers)] for x in lines]
    sushi, cream = ingredients.structured_ingredients(mealie, [{"note": x} for x in good])
    assert sushi["note"] == ""
    assert (cream["food"]["id"], cream["note"]) == ("food-Schlagsahne", "25–50 ml")
    mealie.parse_ingredients = lambda lines: [{"input": x, "ingredient": garbled[x]} for x in lines]
    with pytest.raises(RuntimeError):
        ingredients.structured_ingredients(mealie, [{"note": x} for x in good])


def test_unit_at_start_of_compound_word():
    # Batch 6, R141: Parser zerlegt "Bundmöhren" in Einheit "Bund" + Möhre; das ganze Wort gilt,
    # food_aliases.csv ordnet es dann zu (Bundmöhren -> Möhre)
    mealie = FakeMealie(existing_foods=("Möhre",))
    parsed = {
        "2 junge Bundmöhren": {
            "quantity": 2,
            "unit": {"id": "unit-bund", "name": "Bund"},
            "food": {"id": "food-Möhre", "name": "Möhre"},
            "note": "junge",
        },
        "1 Bund Möhren": {
            "quantity": 1,
            "unit": {"id": "unit-bund", "name": "Bund"},
            "food": {"id": "food-Möhre", "name": "Möhre"},
        },
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    young, bunch = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    assert (young["quantity"], young["unit"], young["food"]["name"], young["note"]) == (2, None, "Möhre", "junge")
    assert (bunch["unit"]["name"], bunch["food"]["name"]) == ("Bund", "Möhre")  # Einheit steht als Wort da
    assert mealie.created_foods == []


def test_unit_after_hyphen_is_its_own_word():
    # Batch 6, R139: "Yufkateig-Platten" - Einheit Platte steht hinter dem Bindestrich als eigenes Wort,
    # also kein zusammengesetztes Lebensmittel "Yufkateig-Platten"
    mealie = FakeMealie(existing_foods=("Yufka",))  # food_aliases.csv: Yufkateig -> Yufka
    line = "2 Yufkateig-Platten »für Börek«"
    parsed = {
        "quantity": 2,
        "unit": {"id": "unit-platte", "name": "Platte", "pluralName": "Platten"},
        "food": {"id": None, "name": "Yufkateig"},
        "note": "für Börek",
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed}]
    (row,) = ingredients.structured_ingredients(mealie, [{"note": line}])
    assert (row["quantity"], row["unit"]["name"], row["food"]["name"]) == (2, "Platte", "Yufka")
    assert "für Börek" in row["note"]


def test_count_times_piece_weight():
    # Batch 8, R183: Parser liefert ein falsches Lebensmittel (Fischfilet), der Name aus der Zeile
    # darf nicht "x 80 g Hirschfilet" heißen
    mealie = FakeMealie(existing_foods=("Fischfilet",))
    line = "2 x 80 g Hirschfilet"
    parsed = {"quantity": 2, "unit": None, "food": {"id": "food-Fischfilet", "name": "Fischfilet"}, "note": "je 80 g"}
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed}]
    (row,) = ingredients.structured_ingredients(mealie, [{"note": line}])
    assert (row["quantity"], row["food"]["name"], row["note"]) == (2, "Hirschfilet", "je 80 g")


def test_second_food_in_note_after_descriptor_and_alias():
    # Batch 6, R133: Hinweis "etwas; und Zitronenschalenabrieb" - "etwas" gehört zum Zitronensaft,
    # Zitronenschalenabrieb ist per food_aliases.csv Zitrone
    mealie = FakeMealie(existing_foods=("Zitronensaft", "Zitrone"))
    line = "etwas Zitronensaft und Zitronenschalenabrieb"
    parsed = {
        line: {
            "quantity": 0,
            "unit": None,
            "food": {"id": "food-Zitronensaft", "name": "Zitronensaft"},
            "note": "etwas; und Zitronenschalenabrieb",
        }
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    juice, zest = ingredients.structured_ingredients(mealie, [{"note": line}])
    assert (juice["food"]["name"], juice["note"]) == ("Zitronensaft", "etwas")
    assert zest["food"]["name"] == "Zitrone"
    assert mealie.created_foods == []


def test_alternative_clause_not_in_name_or_twice_in_note():
    # Batch 6, R130: "z. B. …" einmal im Hinweis, nicht im Namen des neuen Lebensmittels
    mealie = FakeMealie(existing_foods=())
    line = "einige Zweige Bittersalat, z. B. Rauke oder Frisèe"
    zweig = {"id": "unit-zweig", "name": "Zweig", "pluralName": "Zweige"}
    for food_name, note in (("Bittersalat", "einige; z. B."), ("Bittersalat, z. B. Rauke oder Frisèe", "einige")):
        parsed = {"quantity": 0, "unit": zweig, "food": {"id": None, "name": food_name}, "note": note}
        mealie.parse_ingredients = lambda lines, parsed=parsed: [{"input": x, "ingredient": parsed} for x in lines]
        (row,) = ingredients.structured_ingredients(mealie, [{"note": line}])
        assert (row["food"]["name"], row["note"]) == ("Bittersalat", "einige, z. B. Rauke oder Frisèe")
    mealie.find_organizer = lambda kind, name: zweig if kind == "units" and name == "Zweige" else None
    whole = {"quantity": 0, "unit": None, "food": None, "note": line}  # ganze Zeile im Hinweis
    mealie.parse_ingredients = lambda lines: [{"input": x, "ingredient": whole} for x in lines]
    (row,) = ingredients.structured_ingredients(mealie, [{"note": line}])
    assert (row["unit"]["name"], row["food"]["name"]) == ("Zweig", "Bittersalat")
    assert row["note"] == "einige, z. B. Rauke oder Frisèe"
    assert ingredients._without_alternative("Somen-, Ramen- oder Udon-Nudeln") == (
        "Somen-, Ramen- oder Udon-Nudeln",
        "",
    )
    assert ingredients._without_alternative("Wasabi-Salat oder Mizuna-Salat") == ("Wasabi-Salat", "oder Mizuna-Salat")
    assert ingredients._without_alternative("Yakisoba- oder Mie-Bratnudeln") == ("Yakisoba- oder Mie-Bratnudeln", "")


def test_young_is_descriptor_but_young_cheese_is_a_variety():
    # Nutzer: bei Möhren ist "jung" wie "frisch", junger Gouda ist eine Sorte (food_aliases.csv)
    assert ingredients.split_descriptors("junge Bundmöhren") == ("Bundmöhren", "junge")
    mealie = FakeMealie(existing_foods=("Möhre", "Gouda"))
    parsed = {
        "2 junge Bundmöhren": {"quantity": 2, "unit": None, "food": {"id": None, "name": "junge Bundmöhren"}},
        "100 g junger Gouda": {
            "quantity": 100,
            "unit": {"id": "unit-g", "name": "Gramm"},
            "food": {"id": None, "name": "junger Gouda"},
        },
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    carrots, cheese = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    assert (carrots["food"]["name"], carrots["note"]) == ("Möhre", "junge")
    assert (cheese["food"]["name"], cheese["note"]) == ("junger Gouda", "")


def test_book_spellings_of_units_are_not_part_of_the_food():
    pack = {"name": "Packung", "pluralName": "Packungen", "abbreviation": "Pck"}
    drop = {"name": "Tropfen", "pluralName": "Tropfen", "abbreviation": ""}
    assert ingredients._food_text("1 Pk. Gyoza-Teigblätter (TK, siehe Tipp)", {"unit": pack}) == "Gyoza-Teigblätter"
    assert ingredients._drop_unit_word("Pk. Gyoza-Teigblätter", pack) == "Gyoza-Teigblätter"
    assert ingredients._drop_unit_word("Tröpfchen Reisessig", drop) == "Reisessig"
    assert ingredients._drop_unit_word("Pk. Gyoza-Teigblätter", drop) == "Pk. Gyoza-Teigblätter"
    pck = {"name": "Pck", "pluralName": "Pck", "abbreviation": ""}  # so heißt die Einheit in Mealie
    assert ingredients._food_text("1 Pk. Gyoza-Teigblätter", {"unit": pck}) == "Gyoza-Teigblätter"


def test_alias_note_with_alternative_is_kept_whole():
    assert ingredients._with_alias_note("oder Reisessig", "oder Weißweinessig") == "oder Reisessig"
    assert ingredients._with_alias_note("oder rote", "oder rote Miso-Paste, 80–100") == "oder rote, 80–100"
    assert ingredients._with_alias_note("mild", "hell") == "mild, hell"  # ohne Alternative wie bisher
    assert ingredients._with_alias_note("oder Erdnussbutter", "oder Erdnussbutter nach Belieben, 1–2") == (
        "oder Erdnussbutter, nach Belieben, 1–2"
    )


def test_note_phrase_and_scattered_note_stay_out_of_the_food():
    # Plural auf -er und Bindestriche: Parser-Lebensmittel steht doch in der Zeile
    assert ingredients._names_food("Soja-Ei", "2–4 Soja-Eier, nach Belieben (s. S. 120)")
    assert ingredients._names_food("Wasabipaste", "Wasabi-Paste (s. S. 11) nach Belieben")
    assert ingredients._names_food("Minuten-Schnitzel vom Schwein", "4 kleine Minutenschnitzel vom Schwein, à ca. 50 g")
    assert not ingredients._names_food("Reisweinessig", "2 EL Reis- oder 1–2 EL Weißweinessig")
    assert ingredients._names_food("Nori", "½ Nori-Blatt")  # Wortteil vor dem Bindestrich
    # Hinweis steht nicht am Stück in der Zeile
    line = "4 kleine Minutenschnitzel vom Schwein, à ca. 50 g"
    assert ingredients._food_text(line, {"note": "kleine, à ca. 50 g"}) == "Minutenschnitzel vom Schwein"
    assert ingredients._food_text("Wasabi-Paste (s. S. 11) nach Belieben", {"note": "s. S. 11; nach Belieben"}) == (
        "Wasabi-Paste"
    )
    # "nach Belieben" ist nie eine zweite Zutat, auch wenn es versehentlich als Lebensmittel existiert
    mealie = FakeMealie(existing_foods=("Salz", "nach Belieben"))
    assert ingredients._note_foods("nach Belieben", mealie) is None


def test_suspended_hyphen_is_written_out_for_the_parser():
    assert ingredients.expand_suspended_hyphen("Daikon- und Shiso-Kresse") == "Daikon-Kresse und Shiso-Kresse"
    assert ingredients.expand_suspended_hyphen("Somen-, Ramen- oder Udon-Nudeln") == "Somen-, Ramen- oder Udon-Nudeln"
    assert ingredients.expand_suspended_hyphen("einige Zweige Wasabi- oder Mizuna-Salat") == (
        "einige Zweige Wasabi-Salat oder Mizuna-Salat"
    )
    mealie = FakeMealie(existing_foods=("Daikon-Kresse", "Shiso-Kresse"))
    seen = []

    def parse(lines):
        seen.extend(lines)
        food = {"id": "food-Daikon-Kresse", "name": "Daikon-Kresse"}
        return [
            {"input": lines[0], "ingredient": {"quantity": 0, "unit": None, "food": food, "note": "und Shiso-Kresse"}}
        ]

    mealie.parse_ingredients = parse
    rows = ingredients.structured_ingredients(mealie, [{"note": "Daikon- und Shiso-Kresse"}])
    assert seen == ["Daikon-Kresse und Shiso-Kresse"]
    assert [r["food"]["name"] for r in rows] == ["Daikon-Kresse", "Shiso-Kresse"]
    assert {r["originalText"] for r in rows} == {"Daikon- und Shiso-Kresse"}  # Buchtext bleibt


def test_optional_range_and_leftover_hyphen_of_lieblings():
    mealie = FakeMealie(existing_foods=())
    parsed = {
        "optional: 2–3 Tropfen Knoblauchöl": {
            "quantity": 2,
            "unit": {"id": "unit-tr", "name": "Tropfen"},
            "food": {"id": None, "name": "Knoblauchöl"},
            "note": "optional",
        },
        "Lieblings-Tsukemono (z. B. Menma)": {
            "quantity": 0,
            "unit": None,
            "food": {"id": None, "name": "-Tsukemono"},
            "note": "z. B. Menma",
        },
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    oil, pickles = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    assert (oil["quantity"], oil["note"]) == (2, "optional, 2–3")
    assert pickles["food"]["name"] == "Tsukemono"
    parsed["Lieblings-Tsukemono (z. B. Menma)"]["food"] = {"id": "food--Tsukemono", "name": "-Tsukemono"}
    _, pickles = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    assert pickles["food"]["name"] == "Tsukemono"  # kaputter Name aus einem früheren Lauf gilt nicht


def test_shared_noun_alternative_and_leading_colon():
    mealie = FakeMealie(existing_foods=("Miso-Paste",))
    parsed = {
        "100 g helle oder hellbraune Miso-Paste": {
            "quantity": 100,
            "unit": {"id": "unit-g", "name": "Gramm"},
            "food": {"id": None, "name": "helle oder hellbraune Miso-Paste"},  # so liefert es der Parser
        },
        "optional: Mayu-Testöl (s. S. 103)": {
            "quantity": 0,
            "unit": None,
            "food": {"id": None, "name": ": Mayu-Testöl"},
            "note": "optional, Mayu, s. S. 103",
        },
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    miso, oil = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    assert (miso["food"]["name"], miso["note"]) == ("Miso-Paste", "helle oder hellbraune")
    assert ingredients._without_alternative("rote oder braune Miso-Paste") == ("Miso-Paste", "rote oder braune")
    assert oil["food"]["name"] == "Mayu-Testöl"  # Name nicht in food_aliases.csv


def test_approximate_single_amount_drops_ca():
    line = "ca. 400 g Pimientos de Padrón (Bratpaprika)"
    assert ingredients._with_range("ca., Bratpaprika", line) == "Bratpaprika"
    assert ingredients._with_range("ca. 400 g, Bratpaprika", line) == "Bratpaprika"
    assert ingredients._with_range("ca.", "ca. 150 g Bayonne-Schinken") == ""
    assert ingredients._with_range("ca. 400, Bratpaprika", line) == "Bratpaprika"
    assert ingredients._with_range("ca. 3–4", "ca. 3–4 Limetten") == "ca. 3–4"  # Spanne wie bisher


def test_written_package_unit_wins_over_parser():
    mealie = FakeMealie(existing_foods=("Vanillezucker", "Hefe"))
    parsed = {
        "1 Pkg. Vanillezucker": {  # Mealies Parser las "kg" heraus (Buch 4, R116)
            "quantity": 1,
            "unit": {"id": "unit-kg", "name": "Kilogramm", "abbreviation": "kg"},
            "food": {"id": "food-Vanillezucker", "name": "Vanillezucker"},
        },
        "½ Pckg. Hefe": {"quantity": 0.5, "unit": None, "food": {"id": "food-Hefe", "name": "Hefe"}},
        "1 kg Vanillezucker": {
            "quantity": 1,
            "unit": {"id": "unit-kg", "name": "Kilogramm", "abbreviation": "kg"},
            "food": {"id": "food-Vanillezucker", "name": "Vanillezucker"},
        },
        "1 Pck. Vanillezucker": {
            "quantity": 1,
            "unit": {"id": "unit-pck", "name": "Packung", "abbreviation": "Pck"},
            "food": {"id": "food-Vanillezucker", "name": "Vanillezucker"},
        },
    }
    mealie.parse_ingredients = lambda lines: [{"input": line, "ingredient": parsed[line]} for line in lines]
    pkg, pckg, kilo, pck = ingredients.structured_ingredients(mealie, [{"note": line} for line in parsed])
    assert pkg["unit"]["name"] == "Packung" and pckg["unit"]["name"] == "Packung"
    assert kilo["unit"]["id"] == "unit-kg"  # echte Kilogramm bleiben
    assert pck["unit"]["id"] == "unit-pck"  # schon richtig: vorhandene Einheit bleibt
    assert pkg["food"]["id"] == "food-Vanillezucker"


def test_for_parser_moves_vague_drops_behind_the_food():
    assert ingredients.for_parser("wenige Tropfen Rapsöl (oder Olivenöl)") == "Rapsöl (oder Olivenöl; wenige Tropfen)"
    assert ingredients.for_parser("ein paar Spritzern Zitronensaft") == "Zitronensaft (ein paar Spritzer)"
    assert ingredients.for_parser("1–2 Spritzern Weißweinessig") == "1–2 Spritzer Weißweinessig"
    assert ingredients.for_parser("2 Tropfen Vanilleextrakt") == "2 Tropfen Vanilleextrakt"  # Zahl versteht der Parser


def test_for_parser_separates_glued_unit():
    assert ingredients.for_parser("10g Basilikumblätter") == "10 g Basilikumblätter"
    assert ingredients.for_parser("800g kleine, junge Möhren") == "800 g kleine, junge Möhren"
    assert ingredients.for_parser("1,5l Brühe") == "1,5 l Brühe"
    assert ingredients.for_parser("2 Lorbeerblätter") == "2 Lorbeerblätter"
    assert ingredients.for_parser("3 große Gurken") == "3 große Gurken"


def test_inflected_names_find_existing_foods():
    mealie = FakeMealie(
        existing_foods=(
            "schwarzer Pfeffer",
            "saure Sahne",
            "Kräuter der Provence",
            "flüssiger Honig",
            "Paprikapulver",
            "Fenchelgrü",
        )
    )
    aliases = {"edelsüßes Paprikapulver".casefold(): ("Paprikapulver", "edelsüß")}  # wie load_food_aliases
    found = {
        name: ingredients.uninflected(name, mealie, aliases)
        for name in (
            "schwarzem Pfeffer",
            "Schwarzen Pfeffer",
            "em schwarzem Pfeffer",  # Rest von "frisch gemahlenem schwarzem Pfeffer"
            "saurer Sahne",
            "Kräutern der Provence",
            "flüssigen Honig",
            "edelsüßem Paprikapulver",
            "schnittfesten Joghurt",  # Grundform gibt es nicht: unverändert
            "Paprikapulver",
            "Fenchelgrün",  # letztes Wort: kein Dativ-n abschneiden
        )
    }
    assert found == {
        "schwarzem Pfeffer": ("schwarzer Pfeffer", None),
        "Schwarzen Pfeffer": ("schwarzer Pfeffer", None),
        "em schwarzem Pfeffer": ("schwarzer Pfeffer", None),
        "saurer Sahne": ("saure Sahne", None),
        "Kräutern der Provence": ("Kräuter der Provence", None),
        "flüssigen Honig": ("flüssiger Honig", None),
        "edelsüßem Paprikapulver": ("edelsüßes Paprikapulver", ("Paprikapulver", "edelsüß")),
        "schnittfesten Joghurt": ("schnittfesten Joghurt", None),
        "Paprikapulver": ("Paprikapulver", None),
        "Fenchelgrün": ("Fenchelgrün", None),
    }


def test_inflected_food_in_a_line_uses_the_existing_food():
    mealie = FakeMealie(existing_foods=("schwarzer Pfeffer",))
    line = "etwas schwarzem Pfeffer aus der Mühle"
    mealie.parse_ingredients = lambda lines: [
        {
            "input": x,
            "ingredient": {
                "quantity": 0,
                "unit": None,
                "food": {"id": None, "name": "schwarzem Pfeffer"},
                "note": "aus der Mühle",
            },
        }
        for x in lines
    ]
    (pepper,) = ingredients.structured_ingredients(mealie, [{"note": line}])
    assert pepper["food"]["id"] == "food-schwarzer Pfeffer"
    assert mealie.created_foods == []


def test_decimal_comma_survives_alternative():
    # Ottolenghi Comfort R096: „in 1,5 cm große Würfel“ wurde zu „in 1, 5 cm …“
    line = "200 g weiße Rübchen (oder ¼ Steckrübe), geschält und in 1,5 cm große Würfel geschnitten (200 g)"
    note = "geschält und in 1,5 cm große Würfel geschnitten (200 g)"
    assert ingredients._with_alternative(note, line) == (
        "geschält und in 1,5 cm große Würfel geschnitten (200 g), oder ¼ Steckrübe"
    )
