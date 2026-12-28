"""The place check before an AI game starts, against a fake operator and fake pools."""

from __future__ import annotations

import time
from collections.abc import Iterator
from datetime import UTC, datetime

import httpx
import pytest
from fastapi.testclient import TestClient
from test_decks_api import LEGAL_DECK
from test_session_seats import FakeOperator

from magic_cards_model_api import places, session_seats
from magic_cards_model_api.agent_operator import OperatorClient
from magic_cards_model_api.store import store

SEAT, BUDDY = "play-magic-seat", "play-magic-buddy"


def _pool(limit: int = 1, *, spent: str | None = None) -> dict:
    condition = {"type": "WithinUsageLimit", "status": "False" if spent else "True"}
    condition["message"] = spent or ""
    return {"spec": {"maxSessions": limit}, "status": {"running": 0, "conditions": [condition]}}


@pytest.fixture
def pools(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> Iterator[tuple[session_seats.SessionSeats, dict]]:
    monkeypatch.setenv("AI_SEAT_MODE", "session")
    monkeypatch.setenv("SEAT_POOLS", f"claude-opus-5-5/low={SEAT}")
    found = {SEAT: _pool(), BUDDY: _pool()}
    operator = FakeOperator()
    seats = session_seats.SessionSeats(
        OperatorClient(
            "http://operator", "ai", lambda _: operator.token, httpx.MockTransport(operator)
        ),
        {("claude-opus-5-5", "low"): SEAT},
        brief=lambda uid, game_id, player: "play",
        probe=session_seats.probe_game,
        uid_of=session_seats.seat_uid,
        read_pool=lambda pool: found[pool],
    )
    session_seats.configure(seats)
    games: list[str] = []
    create = store.create
    monkeypatch.setattr(store, "create", lambda *a, **k: games.append(create(*a, **k)) or games[-1])
    yield seats, found
    session_seats.configure(None)
    for game_id in games:
        store.delete(game_id)


def _start(client: TestClient, *, ai: bool = True, buddy: bool = False) -> httpx.Response:
    players = [
        {"username": "Ann", "decklist_text": LEGAL_DECK, "buddy": buddy},
        {"username": "Bot", "decklist_text": LEGAL_DECK, "ai": ai},
    ]
    return client.post("/api/lobby/games", json={"players": players})


def test_the_last_place_goes_to_one_start_only(client: TestClient, pools) -> None:
    seats, _ = pools
    # A start that has claimed the place and has no seat yet: the pool still says free.
    with places.hold([SEAT], 0) as held:
        assert held.reason is None
        before = store.ids()
        refused = _start(client)
        assert refused.status_code == 409 and store.ids() == before
        unknown = dict.fromkeys(["turn", "minutes", "resets_at"])
        assert refused.json()["detail"] == unknown | {"reason": "full", "running": 1, "places": 1}
    assert _start(client).status_code == 200  # released, and then taken by the seat itself
    assert _start(client).status_code == 409
    assert client.get("/api/lobby/places").json()["reason"] == "full"
    assert len(seats.games_in(SEAT)) == 1 and not +seats._claims


def test_a_starting_game_counts_once(
    client: TestClient, pools, monkeypatch: pytest.MonkeyPatch
) -> None:
    seats, found = pools
    found[SEAT], found[BUDDY] = _pool(2), _pool(2)
    send, seen = seats.client.send, []

    def look(**kwargs: object) -> dict:  # the seat is registered, its start not yet over
        pool = str(kwargs["pool"])
        seen.append(seats.claim(pool, 2, 0, keep=False))
        return send(**kwargs)

    monkeypatch.setattr(seats.client, "send", look)
    assert _start(client, buddy=True).status_code == 200
    assert seen == [(1, True), (1, True)] and not +seats._claims
    # A claim counts on top of what the pool reports: the other start may not be in it yet.
    with places.hold([SEAT], 0):
        assert seats.claim(SEAT, 2, 1, keep=False) == (2, False)
    monkeypatch.setattr(store, "create", lambda *a, **k: int("no game"))
    assert _start(client, buddy=True).status_code == 400 and not +seats._claims  # given back


def test_a_full_buddy_pool_refuses_the_buddy_only(client: TestClient, pools) -> None:
    seats, found = pools
    found[BUDDY] = _pool(0)
    assert _start(client, buddy=True).json()["detail"]["reason"] == "no_buddy"
    assert not +seats._claims  # the seat place claimed first is given back
    assert client.get("/api/lobby/places?buddy=true").json()["reason"] == "no_buddy"
    assert _start(client).status_code == 200
    found[BUDDY] = _pool()  # the seat pool is full now, and two humans need no seat in it
    assert client.get("/api/lobby/places?buddy=true&seats=0").json()["reason"] is None


def test_a_spent_limit_refuses_and_an_unreadable_pool_does_not(client: TestClient, pools) -> None:
    pools[1][SEAT] = _pool(spent="weekly 83%, limit 80%, resets 2026-12-26T11:00:00Z")
    detail = _start(client).json()["detail"]
    assert detail["reason"] == "weekly_limit" and detail["resets_at"] == "2026-12-26T11:00:00Z"
    pools[1].clear()
    assert _start(client).status_code == 200
    assert client.get("/api/lobby/places").json()["places"] is None


@pytest.mark.parametrize(
    ("turn", "age", "quiet", "over", "past", "expected"),
    [
        (5, 30, False, False, [], (5, 20)),  # 3 turns at the own pace of 6 minutes, 18 rounded up
        (5, 100, False, False, [], (5, 60)),  # 3 turns at the own pace of 20 minutes
        (2, 100, False, False, [], (2, 40)),  # before turn 3: 6 turns at 6 minutes
        (11, 33, False, False, [], (11, 10)),  # past the typical length: 2 more turns
        (5, 100, True, False, [], (None, None)),  # no move for 10 minutes
        (5, 100, True, True, [], (5, 5)),  # over, its note is being written
        # median 14 of the finished games: 9 turns at 6 minutes, 54 rounded up
        (5, 30, False, False, [10, 12, 14, 16, 40], (5, 55)),
    ],
)
def test_the_estimate(
    client: TestClient,
    pools,
    monkeypatch: pytest.MonkeyPatch,
    turn: int,
    age: int,
    quiet: bool,
    over: bool,
    past: list[int],
    expected: tuple[int | None, int | None],
) -> None:
    game_id = _start(client).json()["game_id"]
    with store.locked(game_id) as game:
        game.turn.turn_number = turn
        if over:
            game.drawn = True
    now = time.time()
    created = datetime.fromtimestamp(now - age * 60, UTC).isoformat()
    monkeypatch.setattr(time, "time", lambda: now)
    monkeypatch.setattr(store, "created_at", lambda _: created)
    monkeypatch.setattr(session_seats, "moved_at_of", lambda _: now - (601 if quiet else 1))
    monkeypatch.setattr(store, "finished_ai_turns", lambda _: past)
    answer = client.get("/api/lobby/places").json()
    assert (answer["turn"], answer["minutes"]) == expected


def test_an_unreadable_history_does_not_fail_the_estimate(
    client: TestClient, pools, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_: int) -> list[int]:
        raise RuntimeError("database gone")

    _start(client)
    monkeypatch.setattr(store, "finished_ai_turns", broken)
    answer = client.get("/api/lobby/places")
    assert answer.status_code == 200
    assert answer.json()["minutes"] is not None
