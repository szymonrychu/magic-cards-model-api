import json
from datetime import date
from types import SimpleNamespace

from scripts import decks_refresh


def test_fields_the_statistics_service_omits_do_not_stop_the_report():
    # a Videre deck: no source_url and no finish; no pilot either
    videre = {
        "id": "a",
        "source_deck_id": "videre-1",
        "archetype_name": "boros ponza",
        "tournament_date": "2026-09-22T00:00:00Z",
        "main_json": [{"name": "Mountain", "count": 60}],
        "side_json": [{"name": "Plains", "count": 15}],
    }
    bare = {k: v for k, v in videre.items() if k not in ("archetype_name", "side_json")}

    best = decks_refresh.best_lists([videre, bare | {"id": "b"}])
    report, _ = decks_refresh.build_report(date(2026, 9, 28), {}, best, {}, {})

    assert list(best) == ["boros_ponza"]
    assert "- boros_ponza: new archetype - unknown, 2026-09-22, videre-1\n" in report
    head = "# Boros ponza - pilot unknown, 2026-09-22, source "
    for deck_id, source in (("videre-1", "videre-1"), ("892275", "mtgtop8-892275")):
        text = decks_refresh.render("boros_ponza", videre | {"source_deck_id": deck_id})
        assert text.splitlines()[0] == head + source


def test_cards_the_engine_does_not_handle_are_written_for_the_publisher(monkeypatch, tmp_path):
    deck = {
        "id": "a",
        "source_deck_id": "videre-1",
        "archetype_name": "boros ponza",
        "tournament_date": "2026-09-22T00:00:00Z",
        "main_json": [{"name": n, "count": 20} for n in ("Ghost", "Banned", "Odd")],
        "side_json": [{"name": "Odd", "count": 15}],
    }
    raws = {n: {"name": n, "legal": n != "Banned"} for n in ("Banned", "Odd")}
    monkeypatch.setattr(decks_refresh, "DECKS_DIR", tmp_path / "bundled")
    monkeypatch.setattr(decks_refresh, "fetch_field", lambda today: [deck])
    monkeypatch.setattr(decks_refresh, "scryfall_cards", lambda names: raws)
    monkeypatch.setattr(
        decks_refresh.scryfall, "modern_status", lambda c: "legal" if c["legal"] else "banned"
    )
    monkeypatch.setattr(decks_refresh.scryfall, "load_pooled", lambda name: None)
    monkeypatch.setattr(decks_refresh, "Card", SimpleNamespace(model_validate=lambda raw: raw))
    monkeypatch.setattr(
        decks_refresh,
        "card_support",
        lambda c: SimpleNamespace(status="silent" if c["name"] == "Odd" else "handled"),
    )
    monkeypatch.setattr("sys.argv", ["decks_refresh", "--out", str(tmp_path)])

    assert decks_refresh.main() == 0

    assert json.loads((tmp_path / "blocked_cards.json").read_text()) == {
        "Ghost": {"status": "not found on Scryfall", "decks": ["boros_ponza"]},
        "Odd": {"status": "silent", "decks": ["boros_ponza"]},
    }
