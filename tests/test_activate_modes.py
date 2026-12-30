"""A modal activated ability through the API (CR 700.2a), with Insidious
Fungus: "{2}, Sacrifice this creature: Choose one - destroy target artifact,
destroy target enchantment, or draw a card"."""

from __future__ import annotations

from typing import Any

from conftest import add_card, find, state


def _board(client, game_id: str) -> dict[str, Any]:
    add_card(client, game_id, "Insidious Fungus", "alice", "battlefield")
    add_card(client, game_id, "Sol Ring", "bob", "battlefield")
    for _ in range(2):
        add_card(client, game_id, "Forest", "alice", "battlefield")
    board = state(client, game_id)["battlefield"]
    return {"fungus": find(board, "Insidious Fungus"), "ring": find(board, "Sol Ring")}


def _activate(client, game_id: str, board: dict[str, Any], **body: Any) -> dict[str, Any]:
    response = client.post(
        f"/api/games/{game_id}/actions/activate",
        json={"player": "alice", "card_id": board["fungus"]["id"], "ability_index": 0, **body},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_the_ability_publishes_its_modes_and_no_targeting_of_its_own(client, game):
    ability = _board(client, game)["fungus"]["abilities"][0]

    assert [mode["number"] for mode in ability["modes"]["options"]] == [1, 2, 3]
    assert ability["targeting"]["understood"] is False
    assert ability["targeting"]["requirements"] == []


def test_a_named_mode_and_its_target_are_played(client, game):
    board = _board(client, game)

    answer = _activate(client, game, board, modes=[1], targets=[board["ring"]["id"]])
    assert answer["allowed"] is True, answer
    client.post(f"/api/games/{game}/resolve-top", json={})

    after = state(client, game)
    assert [card["name"] for card in after["battlefield"]].count("Sol Ring") == 0


def test_a_mode_with_no_legal_target_is_refused_before_anything_is_paid(client, game):
    board = _board(client, game)

    answer = _activate(client, game, board, modes=[2])

    assert answer["allowed"] is False
    assert "mode 2 cannot be chosen" in answer["reason"]
    assert find(state(client, game)["battlefield"], "Insidious Fungus")


def test_the_target_check_reads_each_mode_on_its_own(client, game):
    board = _board(client, game)

    def check(target: str) -> bool:
        response = client.post(
            f"/api/games/{game}/actions/target",
            json={"source_id": board["fungus"]["id"], "ability_index": 0, "target": target},
        )
        assert response.status_code == 200, response.text
        return response.json()["allowed"]

    assert check(board["ring"]["id"]) is True
    assert check(board["fungus"]["id"]) is False


def test_targets_for_a_targetless_mode_are_refused_before_anything_is_paid(client, game):
    board = _board(client, game)

    answer = _activate(client, game, board, modes=[3], targets=[board["ring"]["id"]])

    assert answer["allowed"] is False
    assert "take no targets" in answer["reason"]
    after = state(client, game)["battlefield"]
    assert find(after, "Insidious Fungus")
    assert not any(card["tapped"] for card in after)
