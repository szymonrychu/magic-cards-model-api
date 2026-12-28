"""A blocker's own ability stays usable after blocks are declared (CR 509.1, CR 117.1b).

Walking Ballista blocks, then its controller has priority in the declare
blockers step: the engine offers the counter ping, and the board click must
reach it instead of drafting another block.
"""

from __future__ import annotations

from conftest import add_card, find, state
from test_legal_actions_endpoint import legal_actions
from test_sneak_cast import seats_for
from test_ui_app import run_app
from ui_node import requires_node


def block_with_ballista(client, game) -> tuple[dict, str]:
    add_card(client, game, "Grizzly Bears", "alice", "battlefield")
    add_card(client, game, "Walking Ballista", "bob", "battlefield")
    board = state(client, game)["battlefield"]
    bears, ballista = find(board, "Grizzly Bears")["id"], find(board, "Walking Ballista")["id"]
    client.patch(f"/api/games/{game}/cards/{ballista}", json={"counters": {"+1/+1": 2}})
    client.patch(f"/api/games/{game}/cards/{bears}", json={"summoning_sick": False})
    uids = seats_for(game)

    def post(path: str, seat: str, body: dict) -> dict:
        response = client.post(f"/api/games/{game}/{path}", params={"uid": uids[seat]}, json=body)
        assert response.status_code == 200, response.text
        return response.json()

    client.put(f"/api/games/{game}/step", json={"step": "beginning_of_combat"})
    post("advance", "alice", {"player": "alice"})
    post("actions/attack", "alice", {"attackers": [{"card_id": bears, "defender": "bob"}]})
    post("advance", "alice", {"player": "alice"})
    blocks = {"player": "bob", "blocks": [{"blocker": ballista, "blocked": bears}]}
    post("actions/declare-blockers", "bob", blocks)
    post("actions/pass-priority", "alice", {"player": "alice"})
    return state(client, game), ballista


def test_the_blocker_may_ping_after_blocks_are_declared(client, game):
    board, ballista = block_with_ballista(client, game)

    assert (board["step"], board["priority_holder"]) == ("declare_blockers", "bob")
    rows = legal_actions(client, game, "bob")
    assert any(r["kind"] == "activate" and r.get("card_id") == ballista for r in rows), rows
    assert board["combat"]["blockers_declared"] is True


@requires_node
def test_clicking_the_blocker_after_blocks_offers_its_abilities(client, game):
    board, ballista = block_with_ballista(client, game)
    card = next(c for c in board["battlefield"] if c["id"] == ballista)

    plan = run_app(
        "m.planPermanentClick(card, app, state)",
        card=card,
        app={"action": None, "combatDraft": {}},
        state={**board, "you": "bob"},
    )

    assert plan["kind"] == "menu", plan


@requires_node
def test_clicking_an_attacker_after_attacks_offers_its_abilities(client, game):
    board, ballista = block_with_ballista(client, game)
    card = next(c for c in board["battlefield"] if c["id"] == ballista)

    plan = run_app(
        "m.planPermanentClick(card, app, state)",
        card={**card, "controller": "alice"},
        app={"action": None, "combatDraft": {}},
        state={**board, "you": "alice", "priority_holder": "alice", "step": "declare_attackers"},
    )

    assert plan["kind"] == "menu", plan
