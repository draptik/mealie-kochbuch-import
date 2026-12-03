"""Offline-Tests für das Nachschlagen in Mealie (HTTP-Mock, keine API-Aufrufe)."""

import httpx

from kochbuch_import.mealie import Mealie


def test_food_index_prefers_clean_name():
    foods = [{"id": "padded", "name": " Butter"}, {"id": "clean", "name": "Butter", "pluralName": "Butter"}]
    mealie = Mealie("http://mealie.invalid", "key")
    mealie._http = httpx.Client(
        base_url="http://mealie.invalid/api",
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"items": foods})),
    )
    assert mealie.find_organizer("foods", "Butter")["id"] == "clean"


def test_unit_found_by_abbreviation():
    units = [{"id": "u-el", "name": "Esslöffel", "pluralName": "Esslöffel", "abbreviation": "EL"}]
    mealie = Mealie("http://mealie.invalid", "key")
    mealie._http = httpx.Client(
        base_url="http://mealie.invalid/api",
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"items": units})),
    )
    assert mealie.organizer("units", {"id": None, "name": "EL"})["id"] == "u-el"  # nicht neu angelegt


def test_lookup_ignores_unicode_form_and_soft_hyphens():
    foods = [
        {"id": "nfd", "name": "stückige Tomaten"},  # zerlegtes ü aus einem alten Web-Rezept
        {"id": "shy", "name": "Ama­rant"},
    ]
    mealie = Mealie("http://mealie.invalid", "key")
    mealie._http = httpx.Client(
        base_url="http://mealie.invalid/api",
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"items": foods})),
    )
    assert mealie.find_organizer("foods", "stückige Tomaten")["id"] == "nfd"  # kein zweites anlegen
    assert mealie.find_organizer("foods", "Amarant")["id"] == "shy"
