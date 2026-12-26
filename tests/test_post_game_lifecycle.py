"""A game that ends on its own stops its pregame watcher and nothing else.

`lobby.retire_game` (from `app._record_game_over`) leaves every seat and advisor uid valid,
so the post-game writes still go through; the seat monitor stops the sessions on its own.
End game (`lobby.reset_game`) stays the hard stop.
"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
from session_seats_testkit import FakeOperator

from magic_cards_model_api import ai_pregame, ai_seat, audit, lobby

LEGAL_DECK = "52 Mountain\n4 Grizzly Bears\n4 Lightning Bolt"
LEGAL_DECK_B = "52 Forest\n4 Grizzly Bears\n4 Lightning Bolt"


def boot(client: TestClient, *, buddy: bool = False, seed: int = 21) -> dict[str, Any]:
    alice: dict[str, Any] = {"username": "alice", "decklist_text": LEGAL_DECK, "ai": False}
    if buddy:
        alice["buddy"] = True
    response = client.post(
        "/api/lobby/games",
        json={
            "players": [alice, {"username": "bob", "decklist_text": LEGAL_DECK_B, "ai": True}],
            "seed": seed,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def concede(client: TestClient, booted: dict[str, Any]) -> None:
    response = client.post(
        f"/api/games/{booted['game_id']}/actions/concede",
        params={"uid": booted["seat_uids"]["alice"]},
        json={"player": "alice"},
    )
    assert response.status_code == 200, response.text


def retirements(game_id: str) -> list[dict[str, Any]]:
    return [e["detail"] for e in audit.entries(game_id) if e["action"] == lobby.RETIRE_ACTION]


def test_a_natural_game_over_releases_no_seat(
    client: TestClient, session_operator: FakeOperator
) -> None:
    booted = boot(client)
    bob = booted["seat_uids"]["bob"]

    concede(client, booted)

    assert not ai_pregame.is_watching(booted["game_id"])
    assert ai_seat.registry.status(bob) is not None
    assert session_operator.stopped == []
    [retired] = retirements(booted["game_id"])
    assert retired["ai_seats_released"] == []
    assert set(retired) >= {
        "reason",
        "note",
        "seats_invalidated",
        "advisors_invalidated",
        "watcher_stopped",
        "ai_seats_released",
    }


def test_the_seat_uids_stay_valid_after_a_natural_game_over(client: TestClient) -> None:
    booted = boot(client)
    concede(client, booted)
    bob = booted["seat_uids"]["bob"]
    board = client.get(f"/api/games/{booted['game_id']}", params={"uid": bob})
    assert board.status_code == 200, board.text


def test_reflection_and_ai_review_with_the_seat_uid_are_accepted_after_game_over(
    client: TestClient,
) -> None:
    booted = boot(client)
    game_id, bob = booted["game_id"], booted["seat_uids"]["bob"]
    concede(client, booted)

    reflected = client.post(
        f"/api/games/{game_id}/reflection",
        json={"player": "bob", "uid": bob, "text": "I won on a concession."},
    )
    assert reflected.status_code == 200, reflected.text
    reviewed = client.post(
        f"/api/games/{game_id}/ai-review",
        json={"player": "bob", "uid": bob, "text": "Bob kept a fine seven."},
    )
    assert reviewed.status_code == 200, reviewed.text


def test_end_game_after_game_over_still_releases_and_deletes(
    client: TestClient, session_operator: FakeOperator
) -> None:
    booted = boot(client)
    concede(client, booted)

    ended = client.delete(
        f"/api/lobby/games/{booted['game_id']}", params={"uid": booted["seat_uids"]["alice"]}
    )

    assert ended.status_code == 200, ended.text
    assert ended.json()["deleted"] is True
    assert session_operator.stopped == ["session-1"]
    assert ai_seat.registry.status(booted["seat_uids"]["bob"]) is None
