"""A blocker's own ability stays usable after blocks are declared (CR 509.1, CR 117.1b).

Walking Ballista blocks, then its controller has priority in the declare
blockers step: the engine offers the counter ping.
"""

from __future__ import annotations

from conftest import add_card, state
from test_legal_actions_endpoint import legal_actions
from test_sneak_cast import seats_for


def post(client, game, path: str, seat: str, body: dict) -> dict:
    uid = seats_for(game)[seat]
    response = client.post(f"/api/games/{game}/{path}", params={"uid": uid}, json=body)
    assert response.status_code == 200, response.text
    return response.json()


def attack_with(client, game, attacker: str) -> tuple[str, str]:
    """`attacker` (alice's) attacks bob, who also has a Walking Ballista."""
    add_card(client, game, attacker, "alice", "battlefield")
    add_card(client, game, "Walking Ballista", "bob", "battlefield")
    board = state(client, game)["battlefield"]
    mine, theirs = (card["id"] for card in board)
    for card_id in (mine, theirs):
        client.patch(
            f"/api/games/{game}/cards/{card_id}",
            json={"counters": {"+1/+1": 2}, "summoning_sick": False},
        )
    client.put(f"/api/games/{game}/step", json={"step": "beginning_of_combat"})
    post(client, game, "advance", "alice", {"player": "alice"})
    attackers = [{"card_id": mine, "defender": "bob"}]
    post(client, game, "actions/attack", "alice", {"attackers": attackers})
    return mine, theirs


def block_with_ballista(client, game) -> tuple[dict, str]:
    bears, ballista = attack_with(client, game, "Grizzly Bears")
    post(client, game, "advance", "alice", {"player": "alice"})
    blocks = {"player": "bob", "blocks": [{"blocker": ballista, "blocked": bears}]}
    post(client, game, "actions/declare-blockers", "bob", blocks)
    post(client, game, "actions/pass-priority", "alice", {"player": "alice"})
    return state(client, game), ballista


def test_the_blocker_may_ping_after_blocks_are_declared(client, game):
    board, ballista = block_with_ballista(client, game)

    assert (board["step"], board["priority_holder"]) == ("declare_blockers", "bob")
    rows = legal_actions(client, game, "bob")
    own = [r for r in rows if r["kind"] == "activate" and r["card_id"] == ballista]
    (ping,) = [r for r in own if r["affordable"] != "no"]
    body = {"player": "bob", "card_id": ballista, "targets": ["alice"]}
    body["ability_index"] = ping["ability_index"]
    outcome = post(client, game, "actions/activate", "bob", body)
    assert outcome["allowed"] is True, outcome


def test_the_attacker_keeps_priority_after_attacks_are_declared(client, game):
    attack_with(client, game, "Walking Ballista")
    board = state(client, game)

    assert (board["step"], board["priority_holder"]) == ("declare_attackers", "alice")
