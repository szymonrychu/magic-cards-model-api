from datetime import date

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
