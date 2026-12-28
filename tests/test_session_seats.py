"""Session seats against a fake operator: start, nudge, give up, stop, sweep."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Iterator

import httpx
import pytest
from fastapi.testclient import TestClient

from magic_cards_model_api import lobby, session_seats
from magic_cards_model_api.agent_operator import OperatorClient
from magic_cards_model_api.agent_settings import AgentSettings
from magic_cards_model_api.decks_api import boot_decklist_game
from magic_cards_model_api.seat_brief import build
from magic_cards_model_api.store import store
from magic_cards_model_api.visibility import SIM_OWNER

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
            session = {"name": name, "uid": f"u-{name}", "key": body["key"], "phase": "Running"}
            self.sessions.append({**session, "pool": body["pool"]})
            return httpx.Response(202, json={"session": "", "item": "i", "state": "queued"})
        if path == "/v1/sessions":
            pool = request.url.params["pool"]
            listed = [s for s in self.sessions if s.get("pool", pool) == pool]
            return httpx.Response(200, json={"sessions": listed})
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


DECK = "52 Mountain\n4 Grizzly Bears\n4 Lightning Bolt"


def _lobby_game(client: TestClient, **you) -> dict:
    return client.post(
        "/api/lobby/games",
        json={
            "players": [
                {"username": "you", "decklist_text": DECK, **you},
                {"username": "bot", "decklist_text": DECK, "ai": True},
            ]
        },
    ).json()


def _concede(client: TestClient, booted: dict) -> None:
    client.post(
        f"/api/games/{booted['game_id']}/actions/concede",
        json={"player": "you"},
        params={"uid": booted["seat_uids"]["you"]},
    ).raise_for_status()


def _rows(game_id: str, action: str) -> list[dict]:
    return [
        row["payload"]["detail"]
        for row in store.records(game_id)
        if row["payload"].get("action") == action
    ]


@pytest.fixture()
def lobby_sessions(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple]:
    """The lobby in session mode, its manager built as production builds it."""
    monkeypatch.setenv("AI_SEAT_MODE", "session")
    monkeypatch.setenv("SEAT_MCP_TOKEN", "t")
    monkeypatch.setenv("SESSION_OPERATOR_URL", "http://operator")
    monkeypatch.setenv("SEAT_POOLS", "opus/low=play-magic-opus-low")
    monkeypatch.setenv("SEAT_SIM_POOL", "play-magic-sim")
    operator = FakeOperator()
    now = [time.time()]
    seats = session_seats.from_env(os.environ)
    seats.client = OperatorClient(
        "http://operator", "ai", lambda pool: operator.token, httpx.MockTransport(operator)
    )
    seats._wall = seats._clock = lambda: now[0]
    session_seats.configure(seats)
    yield operator, seats, now
    session_seats.configure(None)


def _wait_until(predicate) -> None:
    deadline = time.monotonic() + 5
    while not predicate() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert predicate()


def test_a_test_match_takes_its_seat_from_its_own_pool(
    client: TestClient, lobby_sessions: tuple
) -> None:
    operator, seats, _ = lobby_sessions
    lobby_game = _lobby_game(client)["game_id"]
    game_id, uids, _ = boot_decklist_game(
        [("caller", DECK, False), ("rival", DECK, True)], seed=1, owner_user_id=SIM_OWNER
    )
    seats.start(
        uid=uids["rival"],
        game_id=game_id,
        player="rival",
        agent=AgentSettings(model="opus", effort="low"),
    )
    assert [p["pool"] for p in operator.posts] == ["play-magic-opus-low", "play-magic-sim"]
    assert seats.games_in("play-magic-opus-low") == [lobby_game]  # no player's place is taken

    client.post(
        f"/api/games/{game_id}/actions/concede",
        json={"player": "caller"},
        params={"uid": uids["caller"]},
    ).raise_for_status()
    seats.tick()
    assert operator.stopped == ["session-2"] and not seats.has(uids["rival"])


def test_a_seat_starts_although_the_game_owner_cannot_be_read(
    client: TestClient, lobby_sessions: tuple, monkeypatch: pytest.MonkeyPatch
) -> None:
    operator, seats, _ = lobby_sessions

    def down(_game_id: str) -> str:
        raise OSError("database down")

    monkeypatch.setattr(store, "owner_user_id", down)
    started = seats.start(
        uid="u", game_id="g", player="bot", agent=AgentSettings(model="opus", effort="low")
    )
    assert started["mechanism"] == "session"
    assert operator.posts[0]["pool"] == "play-magic-opus-low"


def test_a_buddy_session_tells_its_human_when_it_waits_and_when_it_runs(
    client: TestClient, lobby_sessions: tuple
) -> None:
    operator, seats, now = lobby_sessions
    booted = _lobby_game(client, buddy=True)
    game_id, buddy = booted["game_id"], booted["advisor_uids"]["you"]
    post = next(p for p in operator.posts if p["key"] == f"buddy/{game_id}/you")
    assert post["pool"] == "play-magic-buddy"
    assert buddy in post["text"] and booted["seat_uids"]["you"] not in post["text"]

    queued, operator.sessions = operator.sessions, []
    seats.client.item_state = lambda *_: "queued"
    now[0] += 61
    seats.tick()
    seats.tick()
    notes = [d["note"] for d in _rows(game_id, "ai_seat") if d.get("role") == "advisor"]
    assert notes[-1] == "NOT STARTED - it is waiting for a free buddy slot" and len(notes) == 2

    operator.sessions = queued
    seats.tick()
    assert _rows(game_id, "ai_seat")[-1]["note"].startswith("started")

    for _ in range(5):  # its human owes the mulligan and the buddy stays silent
        now[0] += 181
        seats.tick()
    notes = [d["note"] for d in _rows(game_id, "ai_seat") if d.get("role") == "advisor"]
    assert notes[-1].startswith("NOT STARTED - the buddy did not move the game")

    _concede(client, booted)
    seats.tick()
    assert [s["key"] for s in operator.sessions] == [f"review/{game_id}"]
    store.delete(game_id)


def test_a_review_that_dies_gives_each_player_a_failure_row_even_after_a_restart(
    client: TestClient, lobby_sessions: tuple
) -> None:
    operator, seats, now = lobby_sessions
    booted = _lobby_game(client)
    game_id = booted["game_id"]
    _concede(client, booted)
    _wait_until(lambda: any(p["pool"] == "play-magic-review" for p in operator.posts))
    assert seats.after_pending(game_id) and lobby.post_game_work(game_id)

    # A restart: the next process learns of the review from the Sessions list.
    seats._jobs.clear()
    seats.tick()
    assert seats.after_pending(game_id)
    next(s for s in operator.sessions if s["key"].startswith("review/"))["phase"] = "Failed"
    seats.tick()
    failures = _rows(game_id, "ai_review_failed")
    assert sorted(f["player"] for f in failures) == ["bot", "you"]
    assert not seats.after_pending(game_id) and not lobby.post_game_work(game_id)
    assert not any(s["key"].startswith("review/") for s in operator.sessions)
    store.delete(game_id)


@pytest.mark.parametrize("refused", [True, False])
def test_a_review_that_never_starts_gives_a_failure_row(
    client: TestClient, lobby_sessions: tuple, refused: bool
) -> None:
    operator, seats, now = lobby_sessions
    booted = _lobby_game(client)
    game_id = booted["game_id"]
    if refused:
        seats.client.send = lambda **_: (_ for _ in ()).throw(httpx.ConnectError("down"))
    _concede(client, booted)
    if not refused:  # queued for ever: no Session ever lists it
        _wait_until(lambda: any(p["pool"] == "play-magic-review" for p in operator.posts))
        operator.sessions = []
        now[0] += 1800
        seats.tick()
    _wait_until(lambda: len(_rows(game_id, "ai_review_failed")) == 2)
    assert not seats.after_pending(game_id)
    store.delete(game_id)


def test_a_review_lost_before_it_was_sent_is_sent_at_the_next_startup(
    client: TestClient, lobby_sessions: tuple
) -> None:
    operator, seats, _ = lobby_sessions
    booted = _lobby_game(client)
    game_id = booted["game_id"]
    send, seats._send_after = seats._send_after, lambda *_: None
    _concede(client, booted)
    seats._send_after = send
    seats._jobs.clear()  # the restart

    lobby.resume_after_game()
    _wait_until(lambda: any(p["key"] == f"review/{game_id}" for p in operator.posts))
    store.delete(game_id)


@pytest.mark.parametrize("action", ["script_run", "script_staged"])
def test_a_script_row_does_not_move_the_game(action: str) -> None:
    assert not session_seats._moves_the_game({"action": action, "detail": {}})
