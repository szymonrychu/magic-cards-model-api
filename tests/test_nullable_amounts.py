"""Numbers a printing does not fix, or an ability it does not print, must not break
the board or the affordances."""

from __future__ import annotations

import pytest
from conftest import _ADMIN_KEYS, add_card, find, state


@pytest.mark.parametrize(
    "name",
    [
        "Ashiok, Nightmare Weaver",
        "Kasmina, Enigma Sage",
        "Tamiyo, Compleated Sage",
        "Huatli, Warrior Poet",
        "Tezzeret the Seeker",
        "Sorin, Grim Nemesis",
        "Sorin, Vengeful Bloodlord",
        "Chandra, Chill of Compliance",
    ],
)
def test_a_minus_x_loyalty_ability_asks_for_x_and_pays_it(client, game, name):
    add_card(client, game, name, "alice", "battlefield")
    add_card(client, game, "Grizzly Bears", "alice", "battlefield")
    add_card(client, game, "Grizzly Bears", "alice", "graveyard")
    add_card(client, game, "Grizzly Bears", "bob", "battlefield")
    board = state(client, game)
    walker = find(board["battlefield"], name)
    [(index, ability)] = [
        (i, a)
        for i, a in enumerate(walker["abilities"])
        if (a.get("loyalty") or {}).get("label") == "-X"
    ]
    assert ability["needs_x"] is True
    assert ability["loyalty"] == {"amount": None, "label": "-X", "amount_from": "x"}

    offered = client.get(
        f"/api/games/{game}/affordances/{walker['id']}",
        params={"player": "alice", "uid": _ADMIN_KEYS[game], "ability_index": index, "x_value": 2},
    ).json()
    body = {"player": "alice", "card_id": walker["id"], "ability_index": index, "x_value": 2}
    if offered["targets_anything"]:
        body["targets"] = [offered["candidates"][0]["id"]]
    answer = client.post(f"/api/games/{game}/actions/activate", json=body).json()
    assert answer["allowed"] is True, answer
    left = [c for c in state(client, game)["battlefield"] if c["id"] == walker["id"]]
    # Down by X, or gone at zero loyalty (CR 704.5i).
    assert (left[0]["counters"]["loyalty"] if left else 0) == walker["counters"]["loyalty"] - 2


@pytest.mark.parametrize("name", ["Honeymoon Hearse", "Dermotaxi"])
def test_a_vehicle_without_crew_offers_no_crew(client, game, name):
    add_card(client, game, name, "alice", "battlefield")
    vehicle = find(state(client, game)["battlefield"], name)

    response = client.get(
        f"/api/games/{game}/affordances/{vehicle['id']}", params={"player": "alice"}
    )
    assert response.status_code == 200, response.text
    assert "crew" not in response.json().get("object_costs", {})
