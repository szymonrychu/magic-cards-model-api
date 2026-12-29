"""Boards for the question kinds no test of ours stages, played on the engine.
Run with the capture plugin, see `scripts/capture_question_payloads.py`."""

from __future__ import annotations

from fastapi.testclient import TestClient

from magic_cards_model_api.main import app
from magic_cards_model_api.store import store
from scripts.generate_payload_fixtures import _add_card, _new_bare_game, _state

client = TestClient(app)


def _post(game_id: str, path: str, uid: str, **body):
    response = client.post(f"/api/games/{game_id}/{path}", params={"uid": uid}, json=body)
    assert response.status_code == 200, response.text
    return response.json()


def _find(game_id: str, admin: str, name: str) -> str:
    board = _state(client, game_id, admin)
    cards = [*board["battlefield"], *(c for hand in board["hands"].values() for c in hand)]
    return next(c["id"] for c in cards if c["name"] == name)


def _pending(body: dict) -> dict:
    assert body.get("pending_decision"), body
    return body["pending_decision"]


def test_declare_attackers():
    game_id, uids, admin = _new_bare_game(client)
    for name in ["Grizzly Bears", "Elvish Mystic"]:
        _add_card(client, game_id, name, "alice", "battlefield")
        card = _find(game_id, admin, name)
        client.patch(
            f"/api/games/{game_id}/cards/{card}",
            params={"key": admin},
            json={"summoning_sick": False},
        )
    client.put(
        f"/api/games/{game_id}/step",
        params={"key": admin},
        json={"step": "beginning_of_combat", "player": "alice"},
    )
    _pending(_post(game_id, "advance", uids["alice"], player="alice"))


def test_put_into_hand_or_graveyard():
    game_id, uids, admin = _new_bare_game(client)
    for name in ["Swamp", "Forest", "Swamp"]:
        _add_card(client, game_id, name, "alice", "battlefield")
    _add_card(client, game_id, "Dina's Guidance", "alice", "hand")
    _add_card(client, game_id, "Grizzly Bears", "alice", "library")
    _add_card(client, game_id, "Forest", "alice", "library")
    _post(game_id, "actions/cast", uids["alice"], player="alice", card="Dina's Guidance")
    pending = _pending(_post(game_id, "resolve-top", uids["alice"]))
    body = _post(
        game_id,
        "decide",
        uids["alice"],
        player="alice",
        card_ids=pending["cards"][:1],
    )
    assert _pending(body)["kind"] == "put_into_hand_or_graveyard"


def test_choose_pile():
    game_id, uids, admin = _new_bare_game(client)
    _add_card(client, game_id, "Liliana of the Veil", "alice", "battlefield")
    for name in ["Grizzly Bears", "Savannah Lions", "Mountain"]:
        _add_card(client, game_id, name, "bob", "battlefield")
    liliana = _find(game_id, admin, "Liliana of the Veil")
    with store.locked(game_id) as game:
        card = next(c for c in game.battlefield if c.card.name == "Liliana of the Veil")
        card.counters.counts["loyalty"] = 9
    _post(
        game_id,
        "actions/activate",
        uids["alice"],
        player="alice",
        card_id=liliana,
        ability_index=2,
        targets=["bob"],
    )
    pending = _pending(_post(game_id, "resolve-top", uids["alice"]))
    body = _post(game_id, "decide", uids["alice"], player="alice", card_ids=pending["cards"][:2])
    assert _pending(body)["kind"] == "choose_pile"


def test_choose_players():
    game_id, uids, admin = _new_bare_game(client)
    for name in ["Island", "Island", "Island", "Island", "Grizzly Bears"]:
        _add_card(client, game_id, name, "alice", "battlefield")
    _add_card(client, game_id, "Fuel for the Cause", "alice", "hand")
    _add_card(client, game_id, "Lightning Bolt", "bob", "hand")
    _add_card(client, game_id, "Mountain", "bob", "battlefield")
    for name in ["Island", "Island"]:
        _add_card(client, game_id, name, "alice", "library")
    with store.locked(game_id) as game:
        game.add_player_counters(game.player("bob"), "poison", 2)
        game.add_player_counters(game.player("alice"), "energy", 1)
    _post(game_id, "actions/pass-priority", uids["alice"], player="alice")
    bolt = _post(
        game_id, "actions/cast", uids["bob"], player="bob", card="Lightning Bolt", targets=["alice"]
    )
    assert bolt["allowed"], bolt
    _post(game_id, "actions/pass-priority", uids["bob"], player="bob")
    stack = _state(client, game_id, uids["alice"])["stack"]
    _post(
        game_id,
        "actions/cast",
        uids["alice"],
        player="alice",
        card="Fuel for the Cause",
        targets=[stack[0]["id"]],
    )
    body = _post(game_id, "resolve-top", uids["alice"])
    while _pending(body)["kind"] != "choose_players":
        body = _post(game_id, "decide", uids["alice"], player="alice", card_ids=[])


def test_opening_hand_action():
    deck = "4 Leyline of the Void\n56 Swamp"
    for seed in range(1, 40):
        created = client.post(
            "/api/lobby/games",
            json={
                "players": [
                    {"username": name, "decklist_text": deck, "ai": False}
                    for name in ("alice", "bob")
                ],
                "seed": seed,
            },
        ).json()
        game_id, uids = created["game_id"], created["seat_uids"]
        hand = _state(client, game_id, uids["alice"])["hands"]["alice"]
        if any(c["name"] == "Leyline of the Void" for c in hand):
            break
    body = client.post(
        f"/api/games/{game_id}/pregame/settle", params={"uid": created["admin_key"]}
    ).json()
    while _pending(body)["kind"] == "mulligan":
        player = body["pending_decision"]["player"]
        body = _post(game_id, "decide", uids[player], player=player, accept=False)
    assert body["pending_decision"]["kind"] == "opening_hand_action", body
