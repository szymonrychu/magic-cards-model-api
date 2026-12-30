"""A modal activated ability through the API (CR 700.2a), with Insidious
Fungus: "{2}, Sacrifice this creature: Choose one - destroy target artifact,
destroy target enchantment, or draw a card"."""

from __future__ import annotations

from typing import Any

import pytest
from conftest import add_card, find, state

from magic_cards_model_api.store import store


def _board(client, game_id: str, lands: int = 2) -> dict[str, Any]:
    add_card(client, game_id, "Insidious Fungus", "alice", "battlefield")
    add_card(client, game_id, "Sol Ring", "bob", "battlefield")
    for _ in range(lands):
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


def _uid(game_id: str) -> str:
    return next(u for u, seat in store.seat_uids(game_id).items() if seat == "alice")


def _decide(client, game_id: str, **body: Any) -> dict[str, Any]:
    response = client.post(
        f"/api/games/{game_id}/decide",
        params={"uid": _uid(game_id)},
        json={"player": "alice", **body},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _cancel(client, game_id: str) -> dict[str, Any]:
    return client.post(f"/api/games/{game_id}/actions/cancel-cast", json={"player": "alice"}).json()


def _names(client, game_id: str) -> list[str]:
    return [card["name"] for card in state(client, game_id)["battlefield"]]


def test_a_named_mode_is_asked_for_its_target_and_resolves(client, game):
    board = _board(client, game)

    asked = _activate(client, game, board, modes=[1])
    assert asked["pending_decision"]["kind"] == "choose_targets", asked

    assert _decide(client, game, targets=[board["ring"]["id"]])["accepted"] is True
    client.post(f"/api/games/{game}/resolve-top", json={})
    assert "Sol Ring" not in _names(client, game)


def test_the_sacrifice_trigger_asks_after_a_named_mode_and_target(client, game):
    board = _board(client, game)
    add_card(client, game, "Blood Artist", "alice", "battlefield")

    asked = _activate(client, game, board, modes=[1], targets=[board["ring"]["id"]])
    assert asked["pending_decision"]["kind"] == "choose_targets", asked
    refused = _cancel(client, game)
    assert refused["allowed"] is False and "already activated" in refused["reason"], refused

    assert _decide(client, game, targets=["bob"])["accepted"] is True
    for _ in range(2):
        client.post(f"/api/games/{game}/resolve-top", json={})
    assert "Sol Ring" not in _names(client, game)
    assert state(client, game)["stack"] == []


def test_the_mode_question_is_cancelled_with_nothing_paid(client, game):
    board = _board(client, game)
    before = state(client, game)["battlefield"]

    asked = _activate(client, game, board)
    assert asked["pending_decision"]["kind"] == "choose_a_mode", asked
    assert state(client, game)["undo"]["alice"]["cancel"] is True

    assert _cancel(client, game)["allowed"] is True
    after = state(client, game)
    assert after["pending_decision"] is None
    assert after["battlefield"] == before
    row = client.get(f"/api/games/{game}/log").json()["log"][-1]
    assert row["action"] == "cancel_cast" and row["detail"]["takes_back"], row


def test_a_mode_that_can_not_be_paid_for_is_answered_with_the_refusal(client, game):
    board = _board(client, game, lands=1)
    asked = _activate(client, game, board)

    answer = _decide(client, game, choice=asked["pending_decision"]["options"][0])
    if answer.get("paused"):
        answer = _decide(client, game, targets=[board["ring"]["id"]])
    assert answer["accepted"] is False, answer
    assert answer["reason"]
    assert find(state(client, game)["battlefield"], "Insidious Fungus")


@pytest.mark.parametrize("lands", [4, 1], ids=["finished", "refused at its last answer"])
def test_a_cancel_takes_back_only_the_standing_activation(client, game, lands):
    board = _board(client, game, lands=lands)
    add_card(client, game, "Insidious Fungus", "alice", "battlefield")
    second = next(
        card
        for card in state(client, game)["battlefield"]
        if card["name"] == "Insidious Fungus" and card["id"] != board["fungus"]["id"]
    )
    _activate(client, game, board, modes=[1])
    assert _decide(client, game, targets=[board["ring"]["id"]])["accepted"] is (lands == 4)
    _activate(client, game, {"fungus": second})

    assert _cancel(client, game)["allowed"] is True

    *_, asked, cancelled = client.get(f"/api/games/{game}/log").json()["log"]
    assert cancelled["detail"]["takes_back"] == [asked["seq"]]


@pytest.mark.parametrize("answered", [False, True])
def test_a_cancel_takes_back_a_resent_activation_whole(client, game, answered):
    board = _board(client, game)

    def log() -> list[dict[str, Any]]:
        return client.get(f"/api/games/{game}/log").json()["log"]

    before = len(log())
    mode = _activate(client, game, board)["pending_decision"]["options"][0]
    if answered:
        assert _decide(client, game, choice=mode)["paused"] is True
    _activate(client, game, board)

    assert _cancel(client, game)["allowed"] is True

    *rows, cancelled = log()[before:]
    assert cancelled["detail"]["takes_back"] == [row["seq"] for row in rows]
