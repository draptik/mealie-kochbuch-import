import json

from kochbuch_import import activity


def test_external_wins_and_is_printed(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(activity, "_counts", {})
    monkeypatch.setattr(activity, "_shown", "")
    path = tmp_path / "activity.json"
    activity.start(path, "import Buch")
    assert json.loads(path.read_text())["label"] == activity.LOCAL
    with activity.active("mealie"):
        assert json.loads(path.read_text())["label"] == "🏠 Mealie"
        with activity.active("mealie-openai", "Zutaten zerlegen"):
            state = json.loads(path.read_text())
            assert (state["label"], state["what"]) == ("🌐 OpenAI über Mealie", "Zutaten zerlegen")
    assert json.loads(path.read_text())["label"] == activity.LOCAL
    assert "[🌐 OpenAI über Mealie: Zutaten zerlegen]" in capsys.readouterr().out
    activity._finish()
    assert not path.exists()
    monkeypatch.setattr(activity, "_file", None)


def test_display_error_never_stops_the_run(tmp_path, monkeypatch):
    monkeypatch.setattr(activity, "_counts", {})
    monkeypatch.setattr(activity, "_shown", "")
    path = tmp_path / "activity.json"
    activity.start(path, "refresh Buch")
    (tmp_path / "activity.json").unlink()
    tmp_path.chmod(0o500)  # Ordner schreibgeschützt: Anzeige kann nicht geschrieben werden
    try:
        with activity.active("mealie"):
            pass
    finally:
        tmp_path.chmod(0o700)
        monkeypatch.setattr(activity, "_file", None)


def _statusline():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("statusline", Path(__file__).parents[1] / "scripts" / "statusline.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_costs_are_logged_and_summed_per_day(tmp_path, monkeypatch):
    monkeypatch.setattr(activity, "_counts", {})
    monkeypatch.setattr(activity, "_shown", "")
    activity.spend(0.5, "ohne start")  # ohne start(): nichts
    activity.start(tmp_path / "activity.json", "analyze Buch")
    activity.spend(0.0012, "Seitenanalyse")
    activity.spend(0.0, "Cache-Treffer")  # nichts gekostet: keine Zeile
    costs = tmp_path / activity.COSTS_FILE
    lines = [json.loads(line) for line in costs.read_text().splitlines()]
    assert [(e["what"], e["command"], "estimated" in e) for e in lines] == [("Seitenanalyse", "analyze Buch", False)]
    today_costs = _statusline().today_costs
    assert today_costs(costs) == "heute 0,1 ct"
    activity.spend(0.52, "Rezept aus Bildern (Mealie)", estimated=True)
    with costs.open("a") as f:
        f.write(json.dumps({"ts": 0, "usd": 9}) + "\nkaputt\n")  # anderer Tag, kaputte Zeile
    assert today_costs(costs) == "heute ~52 ct"
    assert today_costs(tmp_path / "fehlt.jsonl") == ""
    activity._finish()
    monkeypatch.setattr(activity, "_file", None)
