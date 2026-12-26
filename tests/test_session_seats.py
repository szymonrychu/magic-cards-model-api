"""Session seats against a fake operator: start, nudge, give up, stop, sweep."""

from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from magic_cards_model_api import session_seats
from magic_cards_model_api.agent_operator import OperatorClient
from magic_cards_model_api.agent_settings import AgentSettings
from magic_cards_model_api.seat_brief import build
from magic_cards_model_api.store import store

POOL = "play-magic-seat"
AGENT = AgentSettings(model="claude-opus-5-5", effort="low")


class FakeOperator:
    def __init__(self) -> None:
        self.posts: list[dict] = []
        self.sessions: list[dict] = []
        self.stopped: list[str] = []
        self.token = "old"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.headers["authorization"] != f"Bearer {self.token}":
            return httpx.Response(404)
        path = request.url.path
        if path == "/v1/messages":
            body = json.loads(request.content)
            self.posts.append(body)
            if any(s["key"] == body["key"] for s in self.sessions):
                return httpx.Response(202, json={"session": "s", "state": "pending"})
            name = f"session-{len(self.posts)}"
            self.sessions.append(
                {"name": name, "uid": f"u-{name}", "key": body["key"], "phase": "Running"}
            )
            return httpx.Response(202, json={"session": "", "item": "i", "state": "queued"})
        if path == "/v1/sessions":
            return httpx.Response(200, json={"sessions": self.sessions})
        if path.endswith("/stop"):
            name = path.split("/")[-2]
            self.stopped.append(name)
            self.sessions = [s for s in self.sessions if s["name"] != name]
            return httpx.Response(202)
        return httpx.Response(404)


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
