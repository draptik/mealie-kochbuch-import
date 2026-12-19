from kochbuch_import import descriptions


def test_status_compares_like_sync_ignoring_only_spaces():
    assert descriptions.status("", "Curry gehört in ...") == descriptions.NEW
    assert descriptions.status("Ein  „Klassiker“\n", "Ein „Klassiker“") == descriptions.SAME
    assert descriptions.status("OrangenVinaigrette", "Orangenvinaigrette") == descriptions.REPLACE  # wie sync
    assert descriptions.status("Einfach und schnell.", "Curry gehört in ...") == descriptions.REPLACE
    assert descriptions.status("Von der KI", None) == descriptions.NONE


def test_write_csv_leaves_out_recipes_without_text(tmp_path):
    path = tmp_path / "descriptions.csv"
    descriptions.write_csv(path, {"R002": None, "R001": "Absatz 1\n\nAbsatz 2"})
    assert path.read_text() == 'recipe_id,description\nR001,"Absatz 1\n\nAbsatz 2"\n'


def test_write_page_lists_changes_first(tmp_path):
    item = {"pages": ["previews/a.jpg"], "page": "143", "similarity": 0.2}
    items = [
        {**item, "id": "R001", "title": "Gleich", "current": "A", "intro": "A", "status": descriptions.SAME},
        {**item, "id": "R056", "title": "Curry", "current": "", "intro": "Curry <gehört>", "status": descriptions.NEW},
    ]
    path = tmp_path / "b.html"
    descriptions.write_page(path, "Buch", items)
    text = path.read_text()
    assert text.index("R056") < text.index("R001") and "Curry &lt;gehört&gt;" in text


def test_foreign_chars_flags_other_scripts_only():
    assert descriptions.foreign_chars("Reiskrครäckern") == "คร"
    assert descriptions.foreign_chars("„Karé“ – ½ Tasse, 70 °C … Padrón") == ""


def test_photo_reference_is_split_off_the_intro():
    cases = {
        "Ein feines Essen.\nsiehe S. 94": ("Ein feines Essen.", "siehe S. 94"),
        "Zu beidem passt Toast, siehe folgende Doppelseite": ("Zu beidem passt Toast.", "siehe folgende Doppelseite"),
        "Für die ganze Familie. s. a. folgende Doppelseite": ("Für die ganze Familie.", "s. a. folgende Doppelseite"),
        "Auf cremiger Polenta (s. S. 220).": ("Auf cremiger Polenta (s. S. 220).", None),
        "Siehe da, ein Kuchen.": ("Siehe da, ein Kuchen.", None),
    }
    for text, expected in cases.items():
        assert descriptions.split_photo_reference(text) == expected
