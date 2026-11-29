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
