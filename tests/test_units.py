from kochbuch_import import units


class FakeMealie:
    def __init__(self):
        self.units = [{"id": "u1", "name": "Knolle", "pluralName": "Knollen"}, {"id": "u2", "name": "Stück"}]
        self.created, self.updated = [], []

    def find_organizer(self, kind, name):
        return next((u for u in self.units if name in (u["name"], u.get("pluralName"))), None)

    def create_unit(self, body):
        self.created.append(body)

    def update_organizer(self, kind, item_id, fields):
        self.updated.append((item_id, fields))


def test_check_and_apply():
    wanted = [
        {"name": "Knolle", "pluralName": "Knollen", "abbreviation": ""},
        {"name": "Rolle", "pluralName": "Rollen", "abbreviation": ""},
        {"name": "Stück", "pluralName": "Stück", "abbreviation": ""},
        {"name": "Zentiliter", "pluralName": "Zentiliter", "abbreviation": "cl"},
    ]
    mealie = FakeMealie()
    missing, without_plural = units.check(mealie, wanted)
    assert [u["name"] for u in missing] == ["Rolle", "Zentiliter"]
    assert [f["name"] for f, _ in without_plural] == ["Stück"]
    units.apply(mealie, missing, without_plural)
    assert mealie.created == [
        {"name": "Rolle", "pluralName": "Rollen"},
        {"name": "Zentiliter", "pluralName": "Zentiliter", "abbreviation": "cl"},
    ]
    assert mealie.updated == [("u2", {"pluralName": "Stück"})]


def test_units_file_has_no_duplicates():
    names = [u["name"].casefold() for u in units.load_units()]
    assert len(names) == len(set(names))
