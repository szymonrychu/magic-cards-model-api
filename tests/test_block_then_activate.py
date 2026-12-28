"""A blocker's own ability stays usable after blocks are declared (CR 509.1, CR 117.1b).

Walking Ballista blocks, then its controller has priority in the declare
blockers step: the engine offers the counter ping, and the board click must
reach it instead of drafting another block.
"""

from __future__ import annotations

from conftest import add_card, state
from test_legal_actions_endpoint import legal_actions
from test_sneak_cast import seats_for
from test_ui_app import run_app
from ui_node import requires_node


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


def click_plan(board: dict, card_id: str, seat: str) -> dict:
    return run_app(
        "m.planPermanentClick(card, app, state)",
        card=next(c for c in board["battlefield"] if c["id"] == card_id),
        app={"action": None, "combatDraft": {}},
        state={**board, "you": seat},
    )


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


@requires_node
def test_clicking_the_blocker_after_blocks_offers_its_abilities(client, game):
    board, ballista = block_with_ballista(client, game)

    plan = click_plan(board, ballista, "bob")

    assert plan["kind"] == "menu", plan


@requires_node
def test_clicking_the_attacker_after_attacks_offers_its_abilities(client, game):
    ballista, _ = attack_with(client, game, "Walking Ballista")
    board = state(client, game)

    assert (board["step"], board["priority_holder"]) == ("declare_attackers", "alice")
    plan = click_plan(board, ballista, "alice")

    assert plan["kind"] == "menu", plan
