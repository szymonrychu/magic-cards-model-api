"""Natural game over: the sessions are left to finish, with a bounded backstop.

A game that ends on its own (`lobby.retire_game`, from `app._record_game_over`) stops its
pregame watcher and releases nothing: every seat and advisor uid stays valid, so a seat's
reflection and review run against a live credential.

The backstop is bounded: `lobby.POSTGAME_RELEASE_SECONDS` after the game ended, whatever is
still held is hard-released once, by a daemon timer armed at retire. End game (`reset_game`)
stays the hard stop.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_session_seats import lobby_sessions  # noqa: F401 - fixture

from magic_cards_model_api import ai_pregame, audit, lobby

LEGAL_DECK = "52 Mountain\n4 Grizzly Bears\n4 Lightning Bolt"
LEGAL_DECK_B = "52 Forest\n4 Grizzly Bears\n4 Lightning Bolt"


def wait_until(predicate: Callable[[], bool], *, max_seconds: float = 10.0) -> None:
    deadline = time.monotonic() + max_seconds
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    assert predicate(), "condition never became true within the bound"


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


# ---------------------------------------------------------------------------
# (a) retire_game stops the watcher and releases nothing
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("buddy", [False, True])
def test_a_natural_game_over_releases_no_session(
    client: TestClient,
    lobby_sessions: tuple,  # noqa: F811
    buddy: bool,
) -> None:
    _, seats, _ = lobby_sessions
    booted = boot(client, buddy=buddy)
    uids = [booted["seat_uids"]["bob"], *booted.get("advisor_uids", {}).values()]
    assert all(seats.has(uid) for uid in uids)

    concede(client, booted)

    assert not ai_pregame.is_watching(booted["game_id"])
    assert all(seats.has(uid) for uid in uids)
    for retired in retirements(booted["game_id"]):
        assert retired["ai_seats_released"] == []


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


# ---------------------------------------------------------------------------
# (b) End game is still the hard stop
# ---------------------------------------------------------------------------


def test_end_game_after_game_over_still_releases_and_deletes(
    client: TestClient,
    lobby_sessions: tuple,  # noqa: F811
) -> None:
    _, seats, _ = lobby_sessions
    booted = boot(client)
    concede(client, booted)
    timer = lobby._release_timers[booted["game_id"]]

    ended = client.delete(
        f"/api/lobby/games/{booted['game_id']}", params={"uid": booted["seat_uids"]["alice"]}
    )

    assert ended.status_code == 200, ended.text
    assert ended.json()["deleted"] is True
    assert not seats.has(booted["seat_uids"]["bob"])
    assert booted["game_id"] not in lobby._release_timers
    assert timer.finished.is_set(), "the pending backstop is cancelled"


# ---------------------------------------------------------------------------
# (c) the bounded backstop
# ---------------------------------------------------------------------------


def overran(game_id: str) -> list[dict[str, Any]]:
    return [r for r in retirements(game_id) if r["reason"].startswith("post-game work overran")]


def test_retire_arms_a_daemon_timer_for_the_bound(
    client: TestClient,
    lobby_sessions: tuple,  # noqa: F811
) -> None:
    booted = boot(client)

    concede(client, booted)

    timer = lobby._release_timers[booted["game_id"]]
    assert isinstance(timer, threading.Timer)
    assert timer.daemon
    assert timer.interval == lobby.POSTGAME_RELEASE_SECONDS == 7900


def test_a_game_with_no_session_arms_no_timer(client: TestClient) -> None:
    booted = boot(client)
    concede(client, booted)
    assert booted["game_id"] not in lobby._release_timers


def test_the_timer_releases_what_is_still_held_once(
    client: TestClient,
    lobby_sessions: tuple,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, seats, _ = lobby_sessions
    # Long enough that the timer is still pending when the test reads it back
    # on a loaded runner; the test waits for it.
    monkeypatch.setattr(lobby, "POSTGAME_RELEASE_SECONDS", 5.0)
    booted = boot(client)
    game_id = booted["game_id"]

    concede(client, booted)
    assert game_id in lobby._release_timers

    wait_until(lambda: game_id not in lobby._release_timers)
    assert not seats.has(booted["seat_uids"]["bob"])
    lobby.release_overdue(game_id)

    [row] = overran(game_id)
    assert row["reason"] == "post-game work overran 5s"
    assert [entry["player"] for entry in row["ai_seats_released"]] == ["bob"]
