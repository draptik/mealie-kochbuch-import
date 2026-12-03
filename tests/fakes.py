"""Gemeinsame Bausteine für Fake-Mealies in den Tests (ohne Netz)."""

import copy


class FakeOrganizers:
    """Lebensmittel und Einheiten wie in Mealie: Rückgaben sind Kopien, damit ein Test nur über die
    Methoden des Fakes etwas ändern kann - wie bei der echten API."""

    def __init__(self, foods=(), units=()):
        self.items = {"foods": list(foods), "units": list(units)}

    def organizers(self, kind):
        return copy.deepcopy(self.items[kind])

    def organizer_by_id(self, kind, item_id):
        return copy.deepcopy(next((i for i in self.items[kind] if i["id"] == item_id), None))
