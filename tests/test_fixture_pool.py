"""The engine's scenario-test card pool as a read-only first-tier card source.

Why this file exists: with only `cache_dir()` in front of Scryfall, validating
a decklist nobody had loaded before cost one HTTP round trip per distinct card
- 35 seconds for `decks/grixis_reanimator.txt` against an empty cache, which
in the browser is a "validating" spinner that never seems to finish. The pool
next door already holds those printings, so what these tests pin is that it is
actually being read: a cold cache that stays *empty* is the whole proof.

No mocks anywhere: the real `data/printings/*.json` corpus shipped inside the
installed engine package, the real `decks/*.txt`, and a real (empty) cache
directory.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from conftest import add_card, find, state
from magic_cards_model.models import Card

from magic_cards_model_api import scryfall
from magic_cards_model_api.api_decks import validate_decklist_text
from magic_cards_model_api.decks import parse_decklist

DECKS_DIR = Path(__file__).resolve().parents[1] / "decks"

#: The three decks a first-run user could not start: newest cards, so nothing
#: in the shipped cache, so every name went to the network.
SLOW_DECKS = ["grixis_reanimator", "dimir_frog", "esper_goryo"]


@pytest.fixture()
def pool() -> Path:
    """The pool ships inside the installed engine package now, so it is
    always present - no skip. A missing pool here is a real regression
    (`scryfall.fixture_pool_dir` failing to resolve the packaged corpus),
    not an absent optional checkout, so it fails loudly instead of skipping."""
    directory = scryfall.fixture_pool_dir()
    assert directory is not None, "the engine's packaged printing corpus did not resolve"
    return directory


@pytest.fixture()
def cold_cache(tmp_path, monkeypatch) -> Path:
    """An empty cache directory, in place of the one `conftest` shares."""
    cache = tmp_path / "cold-cache"
    cache.mkdir()
    monkeypatch.setenv("MCM_CACHE_DIR", str(cache))
    return cache


def test_fixture_pool_dir_resolves_the_packaged_corpus():
    """The corpus ships inside the installed `magic_cards_model` package
    itself now (`data/printings/*.json`), not a sibling engine checkout's
    `tests/fixtures/cards`. It must resolve with no override at all, in an
    editable install, a wheel install, or the container image alike - and
    hold close to the 747 printings the engine ships."""
    directory = scryfall.fixture_pool_dir()
    assert directory is not None, "the packaged printing corpus did not resolve"
    files = list(directory.glob("*.json"))
    assert len(files) > 700, f"expected roughly 747 printings, found {len(files)}"


def test_fixture_slug_follows_the_engines_own_rule():
    """The pool's filenames come from the engine's `scripts/add_card.py`
    `slugify`, which is not this module's `slug`: it keeps only the front
    face, gives every non-alphanumeric character its own underscore, and
    counts an accented letter as alphanumeric. Get any of the three wrong and
    every lookup misses silently, which is exactly how the six "missing"
    cards in this pool were first miscounted."""
    assert scryfall.fixture_slug("Otawara, Soaring City") == "otawara__soaring_city"
    assert scryfall.fixture_slug("Lórien Revealed") == "lórien_revealed"
    assert scryfall.fixture_slug("Wear // Tear") == "wear"
    assert scryfall.fixture_slug("Wear/Tear") == "wear"
    assert (
        scryfall.fixture_slug("Tamiyo, Inquisitive Student // Tamiyo, Seasoned Scholar")
        == "tamiyo__inquisitive_student"
    )
    # `slug` stays what it was - the cache's filenames must not move.
    assert scryfall.slug("Otawara, Soaring City") == "otawara_soaring_city"


def test_pool_serves_a_whole_scryfall_printing(pool, cold_cache):
    """A pooled card must answer everything the network answer does: the
    engine `Card`, the image links `serialize.py` reads, and the Modern
    legality `api_decks` reports as a warning."""
    raw = scryfall.fetch_card("Otawara, Soaring City")

    assert raw["name"] == "Otawara, Soaring City"
    assert Card.model_validate(raw).name == "Otawara, Soaring City"
    assert scryfall.image_uris(raw)["normal"].startswith("https://")
    assert scryfall.modern_status(raw) == "legal"
    assert list(cold_cache.iterdir()) == [], "a pooled card must not be written to the cache"


def test_pool_is_never_written_to(pool, cold_cache):
    """Read-only means read-only: the engine repo is a different repo with
    its own agents in it, and a fetch here must not change what its scenario
    tests see."""
    before = {path.name: path.stat().st_mtime_ns for path in pool.glob("*.json")}
    for name in ["Murktide Regent", "Psychic Frog", "Counterspell"]:
        scryfall.fetch_card(name)
    after = {path.name: path.stat().st_mtime_ns for path in pool.glob("*.json")}
    assert after == before


def test_double_faced_and_split_names_both_resolve(pool):
    """The pool files a multi-face card under its front face alone. Requests
    arrive in all three shapes - Scryfall's "A // B", MTGO's "A/B", and the
    front face on its own - and all three must find it."""
    full = "Tamiyo, Inquisitive Student // Tamiyo, Seasoned Scholar"
    for requested in [full, "Tamiyo, Inquisitive Student"]:
        assert (scryfall.load_pooled(requested) or {}).get("name") == full
    for requested in ["Wear // Tear", "Wear/Tear", "Wear"]:
        assert (scryfall.load_pooled(requested) or {}).get("name") == "Wear // Tear"


def test_every_multi_faced_pool_card_resolves_from_any_spelling(pool):
    """The property that actually matters is not "Wear // Tear resolves" -
    it is that *every* multi-faced printing in the pool resolves the same
    way, with no per-card knowledge anywhere in the reader. Derived straight
    from each printing's own name (the `//` separator and its faces, exactly
    what `scryfall.name_faces`/`fixture_slug`/`_pool_names_match` already key
    off): the full Scryfall name, the front face alone, and both slash-only
    spellings a real decklist export uses ("A/B", "A//B") must all find it,
    and must all agree on which printing they found. A split, transform, or
    modal-DFC card added to the pool tomorrow needs no further code change to
    pass this - that is the point of the test."""
    multi_faced = [
        data["name"]
        for path in sorted(pool.glob("*.json"))
        for data in [json.loads(path.read_text())]
        if "//" in data.get("name", "")
    ]
    # Sanity: this is exercising a real handful of cards, not an empty loop.
    assert len(multi_faced) >= 20, f"expected many multi-faced printings, found {len(multi_faced)}"

    for full in multi_faced:
        front = full.split("//")[0].strip()
        spellings = {full, front, full.replace(" // ", "/"), full.replace(" // ", "//")}
        for spelling in spellings:
            found = scryfall.load_pooled(spelling)
            assert found is not None, f"{spelling!r} (for {full!r}) did not resolve"
            assert found["name"] == full, (
                f"{spelling!r} resolved to {found['name']!r} instead of {full!r}"
            )


def test_a_pool_file_holding_a_different_card_is_refused(pool, tmp_path, monkeypatch):
    """The front-face filing rule means a slug can collide with an unrelated
    card's name. The reader compares names before believing the file, so a
    collision falls through to Scryfall instead of quietly serving the wrong
    printing. Staged with a real printing under a real slug - the card data is
    the engine's own `wear.json`, only the filename is chosen."""
    fake_pool = tmp_path / "pool"
    fake_pool.mkdir()
    (fake_pool / "lightning_bolt.json").write_text((pool / "wear.json").read_text())
    monkeypatch.setenv("MCM_FIXTURE_CARDS_DIR", str(fake_pool))

    assert scryfall.load_pooled("Lightning Bolt") is None
    # And the card that *is* in there is not found either, because it is not
    # filed under its own slug - a miss, never a wrong answer.
    assert scryfall.load_pooled("Wear // Tear") is None


def test_missing_or_disabled_pool_degrades_quietly(tmp_path, monkeypatch):
    """The pool is an optimisation, not a dependency: `MCM_FIXTURE_CARDS_DIR`
    pointed at nothing, or the packaged corpus otherwise unavailable, must
    still work, just slowly."""
    monkeypatch.setenv("MCM_FIXTURE_CARDS_DIR", str(tmp_path / "nowhere"))
    assert scryfall.fixture_pool_dir() is None
    assert scryfall.load_pooled("Otawara, Soaring City") is None

    monkeypatch.setenv("MCM_FIXTURE_CARDS_DIR", "")
    assert scryfall.fixture_pool_dir() is None
    assert scryfall.load_pooled("Otawara, Soaring City") is None


def test_a_bad_pool_file_is_ignored_rather_than_raising(pool, tmp_path, monkeypatch):
    fake_pool = tmp_path / "pool"
    fake_pool.mkdir()
    (fake_pool / "lightning_bolt.json").write_text("{ not json")
    (fake_pool / "counterspell.json").write_text(json.dumps([1, 2, 3]))
    monkeypatch.setenv("MCM_FIXTURE_CARDS_DIR", str(fake_pool))

    assert scryfall.load_pooled("Lightning Bolt") is None
    assert scryfall.load_pooled("Counterspell") is None


@pytest.mark.parametrize("deck", SLOW_DECKS)
def test_the_slow_decks_validate_off_the_pool_alone(deck, pool, cold_cache):
    """The regression this whole change exists for. Every distinct card in
    these three lists is in the pool, so a cold cache must end the validation
    still empty - an empty cache directory is a proof that not one network
    request was made. If a deck later gains a card the pool lacks, this fails
    loudly here rather than as a 35-second spinner in someone's browser."""
    text = (Path(__file__).parent / "fixtures" / "decklists" / f"{deck}.txt").read_text()

    start = time.monotonic()
    result = validate_decklist_text(text)
    elapsed = time.monotonic() - start

    assert result["valid"], result["errors"]
    assert result["mainboard_size"] == 60
    assert result["sideboard_size"] == 15
    assert list(cold_cache.iterdir()) == [], "these decks must resolve entirely from the pool"
    assert elapsed < 5, f"{deck} took {elapsed:.1f}s off a pool that should be disk-speed"


def test_every_bundled_deck_is_almost_entirely_pooled(pool):
    """A sweep of `decks/*.txt`, so a deck added later that would be slow is
    visible. `Fire Magic` used to be the one printing the pool lacked (added
    via `scripts/add_card.py` in the engine repo); every bundled deck's
    every card must now be pooled, with no exception listed or tolerated
    silently."""
    unpooled = {
        name
        for path in sorted(DECKS_DIR.glob("*.txt"))
        for count_and_name in [parse_decklist(path.read_text())]
        for name in {n for _, n in [*count_and_name[0], *count_and_name[1]]}
        if scryfall.load_pooled(name) is None
    }
    assert unpooled == set()


def test_the_board_view_shows_art_for_a_pooled_card_on_a_cold_cache(pool, cold_cache, client, game):
    """The bug this pins: card art vanished on any deploy with a fresh cache
    volume, while a long-warm dev box looked fine.

    `serialize._images_for` read `load_cached` and nothing else. But a pooled
    card is deliberately never written into the cache - `fetch_card` returns
    the pool copy as-is so the cache cannot go stale against a moving engine
    checkout - so for every card the pool serves, the cache is permanently
    empty and the view carried `{}`. The UI has no art to draw and falls back
    to a bare name plate.

    A cold cache that STAYS empty is again the whole proof: the links have to
    come out of the pool, not out of a cache this test quietly warmed, and not
    off the network.
    """
    add_card(client, game, "Lightning Bolt", "alice", "hand")

    card = find(state(client, game)["hands"]["alice"], "Lightning Bolt")

    # This api's own asset proxy, never Scryfall directly (see
    # tests/test_asset_proxy.py) - the pool-vs-cache distinction this test
    # exists to pin is unaffected: a link is present at all only because it
    # was read out of the pool, cold cache and all.
    assert card["image"].startswith("/api/card-art?name=")
    assert card["small_image"].startswith("/api/card-art?name=")
    assert list(cold_cache.iterdir()) == [], "the links must come from the pool, not a warmed cache"
