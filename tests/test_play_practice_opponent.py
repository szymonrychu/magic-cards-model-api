"""The practice opponent (`scripts/play`) declares its plan, so an agent seat's gate lets it act."""

from __future__ import annotations

from conftest import add_card, force_turn_position
from fastapi.testclient import TestClient
from magic_cards_model.machines import Step

from magic_cards_model_api.api_client import HttpSeatApiClient
from magic_cards_model_api.store import store
from scripts.play.opponent import PracticeSeat


def test_an_agent_seat_plays_on_its_own_turn(client: TestClient):
    info = client.post(
        "/api/games",
        json={"players": [{"username": "alice"}, {"username": "bot", "is_agent": True}]},
    ).json()
    game_id = info["game_id"]
    uid = next(uid for uid, name in store.seat_uids(game_id).items() if name == "bot")
    add_card(client, game_id, "Forest", "bot", "hand")
    force_turn_position(game_id, Step.PRECOMBAT_MAIN, "bot")
    seat = PracticeSeat(
        client=HttpSeatApiClient(http=client), game_id=game_id, player="bot", uid=uid
    )

    move = seat.step()

    assert move is not None and move.label == "play_land"
    assert seat.advanced
    client.delete(f"/api/games/{game_id}", params={"key": info["admin_key"]})
