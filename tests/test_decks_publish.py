import json

from scripts import decks_publish


def test_banned_old_list_is_marked_and_nothing_is_dropped(monkeypatch):
    monkeypatch.setattr(decks_publish, "illegal_cards", lambda names: names & {"Fury"})
    old = {
        "a.txt": "4 Fury\n",
        "gone.txt": "1 Island\n",
        "report.json": json.dumps({"refreshed": ["a.txt"]}),
    }
    bundled = {"a.txt": "4 Island\n", "b.txt": "4 Forest\n"}

    data = decks_publish.publish(old, bundled, {"b.txt": "4 Swamp\n"}, "md")

    assert data["a.txt"] == "# NOT LEGAL in Modern: Fury\n4 Fury\n"
    assert (data["b.txt"], data["gone.txt"]) == ("4 Swamp\n", "1 Island\n")
    report = json.loads(data["report.json"])
    assert report["illegal"] == {"a.txt": ["Fury"]}
    assert report["refreshed"] == ["a.txt", "b.txt"]
    again = decks_publish.publish(data, bundled, {}, "md")
    assert again["a.txt"] == data["a.txt"]


def test_new_and_blocked_cards_are_recorded_and_a_seed_keeps_them(monkeypatch):
    monkeypatch.setattr(decks_publish, "illegal_cards", lambda names: set())
    old = {"a.txt": "4 Island\n\n1 Duress\n1 Wear/Tear\n"}
    bundled = {"a.txt": "4 Island\n", "b.txt": "4 Forest\n"}
    fetched = {"c.txt": "4 Swamp\n4 Island\n\n1 Duress\n1 Abrade\n1 Wear // Tear\n"}
    blocked = {"Ghost": {"status": "silent", "decks": ["c"]}}

    data = decks_publish.publish(old, bundled, fetched, "md", blocked)

    report = json.loads(data["report.json"])
    assert report["new_cards"] == ["Abrade", "Swamp"]
    assert report["blocked_cards"] == blocked
    assert (
        json.loads(decks_publish.publish(old, bundled, {}, "md")["report.json"])["blocked_cards"]
        == {}
    )
    seeded = json.loads(decks_publish.publish(data, bundled, {}, None)["report.json"])
    assert (seeded["new_cards"], seeded["blocked_cards"]) == (["Abrade", "Swamp"], blocked)
