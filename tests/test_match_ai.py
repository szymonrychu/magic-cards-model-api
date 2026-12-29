"""A match against an AI seat Session, on a fake operator: the one question between games,
its answer and its fallbacks, and the places the match holds."""

from __future__ import annotations

from collections.abc import Iterator

import httpx
import pytest
from fastapi.testclient import TestClient
from test_matches import MINE, _concede, _first_player, _ok, _uid
from test_session_seats import FakeOperator

from magic_cards_model_api import audit, decks_api, match_ai, matches, seat_mcp, session_seats
from magic_cards_model_api.agent_operator import OperatorClient
from magic_cards_model_api.store import store

SEAT, BUDDY = "play-magic-seat", "play-magic-buddy"
BOTS = "52 Forest\n4 Grizzly Bears\n4 Lightning Bolt\n\nSideboard\n15 Mountain"
PLAYERS = [
    {"username": "me", "decklist_text": MINE},
    {"username": "bot", "decklist_text": BOTS, "ai": True},
]


@pytest.fixture
def table(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> Iterator[tuple[session_seats.SessionSeats, FakeOperator]]:
    monkeypatch.setenv("AI_SEAT_MODE", "session")
    monkeypatch.setenv("SEAT_POOLS", f"claude-opus-5-5/low={SEAT}")
    monkeypatch.setattr(decks_api, "RANDOM_FIRST_PLAYER", True)
    operator = FakeOperator()
    pool = {"spec": {"maxSessions": 1}, "status": {"running": 0}}
    seats = session_seats.SessionSeats(
        OperatorClient(
            "http://operator", "ai", lambda _: operator.token, httpx.MockTransport(operator)
        ),
        {("claude-opus-5-5", "low"): SEAT},
        brief=lambda uid, game_id, player: "play",
        probe=session_seats.probe_game,
        uid_of=session_seats.seat_uid,
        read_pool=lambda _: pool,
        question=match_ai.question,
        unasked=match_ai.give_up,
    )
    session_seats.configure(seats)
    games: list[str] = []
    create = store.create
    monkeypatch.setattr(store, "create", lambda *a, **k: games.append(create(*a, **k)) or games[-1])
    yield seats, operator
    session_seats.configure(None)
    for game_id in games:
        store.delete(game_id)
    for match in store.matches_holding_places():  # a match between games keeps its place
        store.update_match(match.id, held_pool=None)


def _create(client: TestClient, players: list[dict] = PLAYERS) -> dict:
    return _ok(client.post("/api/matches", json={"players": players}))


def _view(client: TestClient, match: dict) -> dict:
    """The match as the holder of its latest seat uid reads it."""
    url = f"/api/matches/{match['match_id']}?uid={match['seat_uid']}"
    return _ok(client.get(url))


def _start_next(client: TestClient, match: dict) -> httpx.Response:
    url = f"/api/matches/{match['match_id']}/next?uid={match['seat_uid']}"
    return client.post(url, json={"game_number": match["next_game_number"]})


def _answer(game_id: str, *args: object) -> str:
    return seat_mcp.post_sideboarding_answer(_uid(game_id, "bot"), *args)


def _questions(operator: FakeOperator) -> list[dict]:
    return [p for p in operator.posts if p["id"].startswith("sideboard-")]


def _full(client: TestClient) -> bool:
    return client.get("/api/lobby/places").json()["reason"] == "full"


def test_the_seat_is_asked_once_and_its_answer_boards_the_next_game(
    client: TestClient, table
) -> None:
    seats, operator = table
    match = _create(client)
    first = match["game_id"]
    assert _full(client)  # one pool of one: the match's own seat, counted once
    _concede(client, first, "bot")
    match = _view(client, match)
    assert (match["chooser"], match["ai_answer"]) == ("bot", "awaited")

    seats.tick()
    seats.tick()
    [asked] = _questions(operator)
    assert asked["key"] == f"seat/{first}/bot" and not operator.stopped
    text = asked["followupText"]
    assert "post_sideboarding" in text and "play_first" in text and len(text) < 700
    assert not any(card in text for card in ("Mountain", "Bears", "Bolt"))
    audit.record(first, audit.AI_REVIEW_ACTION, player="me", text="keep fewer lands")
    url = f"/api/matches/{match['match_id']}/games/1/review?uid={match['seat_uid']}"
    assert _ok(client.get(url))["text"] == "keep fewer lands"

    assert _answer(first, "3 forest", "3 Mountain", False).startswith("filed")
    assert _answer(first, "", "", True).startswith("refused")  # one question, one answer
    match = _view(client, match)
    assert (match["ai_answer"], match["opponent_on_the_play"]) == ("arrived", False)
    seats.tick()
    assert operator.stopped == ["session-1"] and _full(client)  # held with no seat there

    second = _ok(_start_next(client, match))["game_id"]
    assert _first_player(second) == "me"  # it chose to draw
    main = "49 Forest\n4 Grizzly Bears\n4 Lightning Bolt\n3 Mountain"
    assert store.decklists(second)["bot"] == f"{main}\n\nSideboard\n12 Mountain\n3 Forest"
    assert _full(client) and len(seats.games_in(SEAT)) == 1


@pytest.mark.parametrize("bad", ["illegal", "unreadable", "late", "nobody to ask"])
def test_no_usable_answer_keeps_the_deck_and_plays_first(
    client: TestClient, table, monkeypatch: pytest.MonkeyPatch, bad: str
) -> None:
    seats, operator = table
    match = _create(client)
    first = match["game_id"]
    _concede(client, first, "bot")
    if bad == "nobody to ask":
        operator.sessions.clear()
        seats.tick()
        assert not _questions(operator)
    else:
        if bad == "late":
            monkeypatch.setattr(match_ai, "ANSWER_SECONDS", 0)
        swaps = {"illegal": ("9 Lightning Bolt", ""), "unreadable": ("the lands", "")}
        assert _answer(first, *swaps.get(bad, ("", "")), False).startswith("refused")

    match = _view(client, match)
    assert match["ai_answer"] == "fallback"
    second = _ok(_start_next(client, match))["game_id"]
    assert _first_player(second) == "bot"
    assert store.decklists(second)["bot"] == BOTS


def test_the_places_of_a_match_are_freed_and_asked_for_again(
    client: TestClient, table, monkeypatch: pytest.MonkeyPatch
) -> None:
    seats, operator = table
    match = _create(client, [{**PLAYERS[0], "buddy": True}, PLAYERS[1]])
    assert store.get_match(match["match_id"]).held_pool == f"{SEAT},{BUDDY}"
    _concede(client, match["game_id"], "me")
    seats.stop(_uid(match["game_id"], "bot"))
    seats.tick()  # the finished game's buddy goes too
    assert _answer(match["game_id"], "", "", None).startswith("filed")
    seen = store.get_match(match["match_id"]).seen_at
    match = _view(client, match)
    assert store.get_match(match["match_id"]).seen_at == seen  # reading is no sign of life
    assert _full(client)

    monkeypatch.setattr(matches, "IDLE_SECONDS", 0)
    assert not _full(client)
    assert store.get_match(match["match_id"]).held_pool is None
    monkeypatch.setattr(matches, "IDLE_SECONDS", 1800)

    other = _create(client)
    refused = _start_next(client, match)
    assert refused.status_code == 409 and refused.json()["detail"]["reason"] == "full"
    _ok(client.post(f"/api/matches/{other['match_id']}/leave?uid={other['seat_uid']}"))
    assert store.get_match(other["match_id"]).held_pool is None

    second = _ok(_start_next(client, match))
    assert store.get_match(match["match_id"]).held_pool == f"{SEAT},{BUDDY}"
    _concede(client, second["game_id"], "me")  # two losses: the match is over
    assert _view(client, second)["status"] == "lost"
    assert store.get_match(match["match_id"]).held_pool is None


def test_the_question_never_starts_a_new_session(
    client: TestClient, table, monkeypatch: pytest.MonkeyPatch
) -> None:
    seats, operator = table
    match = _create(client)
    _concede(client, match["game_id"], "bot")
    send = seats.client.send

    def ended_meanwhile(**kwargs: object) -> dict:  # after the list was read
        operator.sessions.clear()
        return send(**kwargs)

    monkeypatch.setattr(seats.client, "send", ended_meanwhile)
    seats.tick()
    assert operator.stopped == ["session-2"] and not operator.sessions
    assert _view(client, match)["ai_answer"] == "fallback"


def test_neither_side_reads_the_others_words_while_the_match_runs(
    client: TestClient, table
) -> None:
    match = _create(client)
    first = match["game_id"]
    _concede(client, first, "bot")
    for player in ("me", "bot"):
        audit.record(first, audit.AI_REVIEW_ACTION, player=player, text=f"review of {player}")
        audit.record(first, audit.PROBLEM_ACTION, player=player, text=f"report of {player}")
    for reader, other in (("bot", "me"), ("me", "bot")):
        log = client.get(f"/api/games/{first}/log?uid={_uid(first, reader)}").text
        assert f"review of {reader}" in log and f"report of {reader}" in log
        assert f"review of {other}" not in log and f"report of {other}" not in log


def test_next_waits_for_the_awaited_answer(client: TestClient, table) -> None:
    match = _create(client)
    first = match["game_id"]
    _concede(client, first, "bot")
    match = _view(client, match)

    refused = _start_next(client, match)
    assert refused.status_code == 409
    assert refused.json()["detail"]["reason"] == "ai_answer_awaited"
    assert _answer(first, "", "", True).startswith("filed")
    assert _start_next(client, match).status_code == 200


def test_ending_the_finished_game_gives_the_question_up(client: TestClient, table) -> None:
    match = _create(client)
    first = match["game_id"]
    _concede(client, first, "bot")
    match = _view(client, match)

    _ok(client.delete(f"/api/lobby/games/{first}?uid={match['seat_uid']}"))
    match = _view(client, match)
    assert match["ai_answer"] == "fallback"
    assert _start_next(client, match).status_code == 200
