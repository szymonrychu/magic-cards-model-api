import json

from scripts import decks_publish


def test_unplayable_list_keeps_the_old_one_and_nothing_is_dropped(monkeypatch):
    monkeypatch.setattr(decks_publish, "blockers", lambda t: ["Gap"] if "Gap" in t else [])
    old = {
        "a.txt": "old a",
        "gone.txt": "kept",
        "report.json": json.dumps({"refreshed": ["a.txt"]}),
    }
    bundled = {"a.txt": "image a", "b.txt": "image b"}

    data = decks_publish.merge(old, bundled, {"a.txt": "4 Gap", "b.txt": "new b"})

    assert (data["a.txt"], data["b.txt"], data["gone.txt"]) == ("old a", "new b", "kept")
    report = json.loads(data["report.json"])
    assert report["missing"] == {"a.txt": ["Gap"]}
    assert report["refreshed"] == ["a.txt", "b.txt"]
