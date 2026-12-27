from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from test_game_agent_settings import create

from magic_cards_model_api import seat_scripts
from magic_cards_model_api.store import store

GUIDES = Path(__file__).parent / "fixtures" / "guides"


def test_a_scripted_deck_registers_its_set_and_an_unguided_one_nothing(client: TestClient) -> None:
    created = create(client)
    game_id = created["game_id"]
    guided, unguided = created["seat_uids"]["bot"], created["seat_uids"]["you"]
    decklist = (GUIDES / "decks" / "dimir-frog" / "decklist.txt").read_text()

    count = seat_scripts.register(game_id, guided, decklist, root=GUIDES, repo=GUIDES)
    nothing = seat_scripts.register(game_id, unguided, "60 Mountain", root=GUIDES, repo=GUIDES)

    corpus = store.scripts(game_id, guided)
    assert corpus is not None and corpus["deck_slug"] == "dimir-frog"
    assert count == len(corpus["scripts"]) > 0
    assert nothing == 0
    assert store.scripts(game_id, unguided) is None
