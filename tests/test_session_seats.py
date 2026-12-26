"""Session seats against a fake operator: start, nudge, give up, stop, sweep."""

from __future__ import annotations

import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from session_seats_testkit import POOL, FakeOperator

from magic_cards_model_api import session_review, session_seats
from magic_cards_model_api.agent_operator import OperatorClient
from magic_cards_model_api.agent_settings import AgentSettings
from magic_cards_model_api.seat_brief import build
from magic_cards_model_api.store import store

AGENT = AgentSettings(model="claude-opus-5-5", effort="low")


def wait_until(predicate) -> None:
    deadline = time.monotonic() + 5
    while not predicate() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert predicate()


def test_start_nudge_give_up_stop_and_sweep(client: TestClient) -> None:
    game_id = client.post(
        "/api/games", json={"players": [{"username": "alice"}, {"username": "bob"}]}
    ).json()["game_id"]
    uids = {name: uid for uid, name in store.seat_uids(game_id).items()}
    holder = client.get(f"/api/games/{game_id}").json()["priority_holder"]
    uid = uids[holder]
    operator = FakeOperator()
    now = [0.0]
    seats = session_seats.SessionSeats(
        OperatorClient(
            "http://operator", "ai", lambda pool: operator.token, httpx.MockTransport(operator)
        ),
        {("claude-opus-5-5", "low"): POOL},
        brief=build,
        probe=session_seats.probe_game,
        uid_of=session_seats.seat_uid,
        stall_seconds=180,
        max_nudges=2,
        clock=lambda: now[0],
    )

    refused = seats.start(
        uid=uid, game_id=game_id, player=holder, agent=AgentSettings(model="x", effort="high")
    )
    assert refused["mechanism"] == "fallback" and "claude-opus-5-5 at low" in refused["reason"]

    started = seats.start(uid=uid, game_id=game_id, player=holder, agent=AGENT)
    assert started["mechanism"] == "session" and started["state"] == "pending"
    post = operator.posts[0]
    assert post["key"] == f"seat/{game_id}/{holder}" and post["pool"] == POOL
    assert uid in post["text"] and uid not in json.dumps({**post, "text": ""})

    # The operator's Secret was replaced: the token is read again, and the silent seat nudged.
    operator.token = "new"
    now[0] = 179
    seats.tick()
    assert len(operator.posts) == 1
    now[0] = 181
    seats.tick()
    assert operator.posts[1]["followupText"] == session_seats.FOLLOWUP

    # A tool call alone resets nothing: one more silent spell nudges, the next gives up.
    seats.call_started(uid)
    seats.call_ended(uid)
    assert seats.status(uid)["state"] == "thinking"
    for at in (400, 600, 800):
        now[0] = at
        seats.tick()
    assert len(operator.posts) == 3
    assert operator.stopped == ["session-1"]
    assert seats.status(uid)["state"] == "stalled"

    # After a restart: a live game's session is adopted, one with no game is stopped.
    operator.sessions = [
        {"name": "orphan", "uid": "u-o", "key": "seat/nope/a", "phase": "Running"},
        {"name": "live", "uid": "u-l", "key": f"seat/{game_id}/{holder}", "phase": "Running"},
    ]
    seats.stop(uid)
    operator.sessions.append(
        {"name": "live2", "uid": "u-l2", "key": f"seat/{game_id}/{holder}", "phase": "Running"}
    )
    seats.tick()
    assert "orphan" in operator.stopped and seats.has(uid)

    # The game ends: its session is stopped and the seat forgotten.
    client.post(f"/api/games/{game_id}/actions/concede", json={"player": holder})
    seats.tick()
    assert "live2" in operator.stopped and not seats.has(uid)


@pytest.mark.parametrize(("moves", "nudges"), [(False, 3), (True, 10)])
def test_a_seat_that_calls_once_per_nudge_is_nudged_a_bounded_number_of_times(
    client: TestClient, moves: bool, nudges: int
) -> None:
    """Over eight hours: without moving the game the seat gets three nudges, and even one
    that moves it after each nudge gets ten."""
    game_id = client.post(
        "/api/games", json={"players": [{"username": "alice"}, {"username": "bob"}]}
    ).json()["game_id"]
    holder = client.get(f"/api/games/{game_id}").json()["priority_holder"]
    uid = session_seats.seat_uid(game_id, holder)
    operator = FakeOperator()
    now = [0.0]
    seats = session_seats.SessionSeats(
        OperatorClient(
            "http://operator", "ai", lambda pool: operator.token, httpx.MockTransport(operator)
        ),
        {("claude-opus-5-5", "low"): POOL},
        brief=build,
        probe=session_seats.probe_game,
        uid_of=session_seats.seat_uid,
        progress=lambda *_: len(operator.posts) if moves else 0,
        abort_seconds=10**9,  # the other cap, tested below
        clock=lambda: now[0],
    )
    seats.start(uid=uid, game_id=game_id, player=holder, agent=AGENT)

    for _ in range(8 * 360):
        sent = len(operator.posts)
        now[0] += 10
        seats.tick()
        if len(operator.posts) > sent:
            seats.call_started(uid)
            seats.call_ended(uid)

    assert len(operator.posts) == 1 + nudges
    assert seats.status(uid)["state"] == "stalled"
    assert operator.stopped == ["session-1"] and operator.sessions == []


def test_a_seat_that_only_makes_refused_calls_is_stalled_after_twenty_minutes(
    client: TestClient,
) -> None:
    """The clock runs from the game's last stored move, or from adoption after a restart;
    two sweeps have to agree, and a stop that fails is tried again."""
    game_id = client.post(
        "/api/games", json={"players": [{"username": "alice"}, {"username": "bob"}]}
    ).json()["game_id"]
    holder = client.get(f"/api/games/{game_id}").json()["priority_holder"]
    operator = FakeOperator()
    operator.sessions = [
        {"name": "s1", "uid": "u1", "key": f"seat/{game_id}/{holder}", "phase": "Running"}
    ]
    moved = session_seats.moved_at_of(game_id)
    now = [moved + 5000]  # adopted after a long outage
    seats = session_seats.SessionSeats(
        OperatorClient(
            "http://operator", "ai", lambda pool: operator.token, httpx.MockTransport(operator)
        ),
        {("claude-opus-5-5", "low"): POOL},
        brief=build,
        probe=session_seats.probe_game,
        uid_of=session_seats.seat_uid,
        wall=lambda: now[0],
    )
    uid = session_seats.seat_uid(game_id, holder)
    seats.call_started(uid)  # a call in flight does not save it
    seats.tick()
    assert seats.status(uid)["state"] == "thinking"

    now[0] = moved + 6201
    seats.tick()  # the first sweep to find it overdue stops nothing
    assert seats.status(uid)["state"] == "thinking"
    stop = seats.client.stop
    seats.client.stop = lambda *_: (_ for _ in ()).throw(httpx.ConnectError("down"))
    seats.tick()
    assert seats.status(uid)["state"] == "stalled" and operator.stopped == []
    seats.client.stop = stop
    seats.tick()
    assert operator.stopped == ["s1"] and operator.posts == []


def test_a_buddy_and_the_review_play_in_their_own_pools(
    client: TestClient, session_operator: FakeOperator, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SEAT_MCP_TOKEN", "t")
    deck = "52 Mountain\n4 Grizzly Bears\n4 Lightning Bolt"
    booted = client.post(
        "/api/lobby/games",
        json={
            "players": [
                {"username": "you", "decklist_text": deck, "buddy": True},
                {"username": "bot", "decklist_text": deck, "ai": True},
            ]
        },
    ).json()
    game_id, buddy = booted["game_id"], booted["advisor_uids"]["you"]
    posts = {post["key"].split("/")[0]: post for post in session_operator.posts}
    assert posts["buddy"]["pool"] == "play-magic-buddy"
    assert buddy in posts["buddy"]["text"] and "propose" in posts["buddy"]["text"]

    client.post(
        f"/api/games/{game_id}/actions/concede",
        json={"player": "you"},
        params={"uid": booted["seat_uids"]["you"]},
    ).raise_for_status()
    wait_until(lambda: any(p["pool"] == "play-magic-review" for p in session_operator.posts))
    manager = session_seats.manager()
    assert manager.review_pending(game_id)

    # Game over: the sweep stops the players' sessions; the review runs until it is filed.
    manager.tick()
    assert len(session_operator.stopped) == 2
    assert session_review.post(game_id, "bot", "Good game.", {}) == "filed"
    assert not manager.review_pending(game_id)
    session_operator.sessions[0]["phase"] = "Finished"
    manager.tick()
    assert len(session_operator.stopped) == 3 and session_operator.sessions == []
