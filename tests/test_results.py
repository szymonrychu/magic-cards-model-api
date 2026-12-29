"""Result rows of finished and abandoned games, past matches, statistics, the owner's replay."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from conftest import force_turn_position, state
from fastapi.testclient import TestClient
from magic_cards_model.machines import Step
from oidc_testkit import ISSUER, bearer_header, generate_keypair, jwks, token
from test_seat_runs import QUIET, act, bolt, passing, server_passes

from magic_cards_model_api import audit, decks_api, results, seat_runs, user_decks
from magic_cards_model_api.play_records import GameResult, SeatDeck
from magic_cards_model_api.store import store

MINE = "52 Mountain\n4 Grizzly Bears\n4 Lightning Bolt"
THEIRS = "52 Forest\n4 Grizzly Bears\n4 Lightning Bolt"
RUN = datetime.now(UTC).strftime("%H%M%S%f")


@pytest.fixture(scope="module")
def private_key():
    return generate_keypair()


@pytest.fixture()
def login(monkeypatch: pytest.MonkeyPatch, private_key):
    monkeypatch.setenv("OIDC_ISSUER", ISSUER)
    monkeypatch.setenv("OIDC_JWKS_STATIC", json.dumps(jwks(private_key)))
    monkeypatch.delenv("OIDC_AUDIENCE", raising=False)
    monkeypatch.delenv("OIDC_JWKS_URL", raising=False)

    def headers(sub: str) -> dict[str, str]:
        return bearer_header(token(private_key, sub=sub))

    return headers


def _start(client: TestClient, headers: dict[str, str]) -> tuple[str, str]:
    """A lobby game of "me" against an AI seat; the id and my seat uid."""
    response = client.post(
        "/api/lobby/games",
        json={
            "players": [
                {"username": "me", "decklist_text": MINE},
                {"username": "bot", "decklist_text": THEIRS, "ai": True},
            ]
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()["game_id"], response.json()["seat_uids"]["me"]


def _concede(client: TestClient, game_id: str, uid: str) -> None:
    response = client.post(
        f"/api/games/{game_id}/actions/concede", json={"player": "me"}, params={"uid": uid}
    )
    assert response.status_code == 200, response.text


def _history(client: TestClient, headers: dict[str, str]) -> list[dict]:
    return client.get("/api/me/results", headers=headers).json()["results"]


def test_a_concession_and_an_abandoned_game_are_listed_and_stay(client: TestClient, login):
    me = login(f"results-a-{RUN}")
    lost, lost_uid = _start(client, me)
    left, left_uid = _start(client, me)
    assert _history(client, me) == []
    _concede(client, lost, lost_uid)
    for game_id, uid in ((left, left_uid), (lost, lost_uid)):
        assert client.delete(f"/api/games/{game_id}", params={"uid": uid}).status_code == 200

    history = {row["game_id"]: row for row in _history(client, me)}
    assert {k: v["outcome"] for k, v in history.items()} == {lost: "lost", left: "abandoned"}
    row = history[lost]
    assert (row["player"], row["opponent"], row["on_the_play"]) == ("me", "bot", None)
    assert row["ai_model"] and row["deck"]["deck"] != row["opponent_deck"]["deck"]
    stats = client.get("/api/me/statistics", headers=me).json()
    assert (stats["overall"]["games"], stats["overall"]["wins"]) == (1, 0)


def test_the_fill_writes_old_games_once_and_leaves_running_ones(
    client: TestClient, login, monkeypatch: pytest.MonkeyPatch
):
    me = login(f"results-b-{RUN}")
    monkeypatch.setattr(results, "record", lambda game_id: None)
    over, over_uid = _start(client, me)
    ended, ended_uid = _start(client, me)
    running, _ = _start(client, me)
    _concede(client, over, over_uid)
    client.delete(f"/api/games/{ended}", params={"uid": ended_uid})
    monkeypatch.undo()
    try:
        results.fill()
        results.fill()
        rows = store.list_game_results(f"results-b-{RUN}")
        assert {r.game_id: r.abandoned for r in rows} == {over: False, ended: True}
    finally:
        store.delete(running)


def test_the_owner_replays_without_a_seat_uid(client: TestClient, login):
    me, other = login(f"results-c-{RUN}"), login(f"results-d-{RUN}")
    game_id, uid = _start(client, me)
    url = f"/api/games/{game_id}/review"
    try:
        assert client.get(url, headers=me).status_code == 409
        _concede(client, game_id, uid)
        for _ in ("live", "ended"):
            review = client.get(url, headers=me)
            assert review.status_code == 200, review.text
            seqs = review.json()["exact_frames"]
            assert client.get(f"{url}/frames/{seqs[-1]}", headers=me).status_code == 200
            for headers in (other, {}):
                assert client.get(url, headers=headers).status_code == 404
                assert client.get(f"{url}/frames/{seqs[-1]}", headers=headers).status_code == 404
            store.delete(game_id)
    finally:
        store.delete(game_id)


def test_the_lists_of_a_past_game_go_to_its_own_login_only(client: TestClient, login):
    me, other = login(f"results-g-{RUN}"), login(f"results-h-{RUN}")
    pasted = f"  # pasted\n{MINE}\n\nSideboard\n2 Mountain\n"
    started = client.post(
        "/api/lobby/games",
        json={
            "players": [
                {"username": "me", "decklist_text": pasted, "buddy": True},
                {"username": "bot", "decklist_text": THEIRS, "ai": True},
            ]
        },
        headers=me,
    ).json()
    game_id = started["game_id"]
    url = f"/api/me/results/{game_id}"
    _concede(client, game_id, started["seat_uids"]["me"])
    store.delete(game_id)

    setup = client.get(url, headers=me).json()
    assert (setup["decklist"], setup["opponent_decklist"]) == (pasted, THEIRS)
    assert (setup["player"], setup["opponent"], setup["opponent_ai"]) == ("me", "bot", True)
    assert (setup["buddy"], setup["closed"]) == (True, None)
    unknown = client.get("/api/me/results/nothing", headers=other)
    refused = client.get(url, headers=other)
    assert (refused.status_code, unknown.status_code) == (404, 404)
    assert refused.json()["detail"].replace(game_id, "nothing") == unknown.json()["detail"]


def test_a_running_match_keeps_the_opponents_list(client: TestClient, login):
    me = login(f"results-i-{RUN}")
    players = [
        {"username": "me", "decklist_text": MINE},
        {"username": "bot", "decklist_text": THEIRS, "ai": True},
    ]
    match = client.post("/api/matches", json={"players": players}, headers=me).json()
    game_id = match["game_id"]
    _concede(client, game_id, match["seat_uid"])

    setup = client.get(f"/api/me/results/{game_id}", headers=me).json()
    assert (setup["decklist"], setup["opponent_decklist"]) == (MINE, None)
    assert "match runs" in setup["closed"]
    client.post(f"/api/matches/{match['match_id']}/leave", headers=me)
    assert (
        client.get(f"/api/me/results/{game_id}", headers=me).json()["opponent_decklist"] == THEIRS
    )


def _row(n: int, **changes) -> GameResult:
    a, b, x = SeatDeck(None, "A", "a"), SeatDeck(None, "B", "b"), SeatDeck(None, None, "x")
    at = datetime.now(UTC) - timedelta(days=n) + timedelta(hours=1)
    values = {
        "game_id": str(n),
        "player": "me",
        "opponent": "bot",
        "finished_at": at,
        "started_at": at - timedelta(minutes=10),
        "winner": "me",
        "deck": {"a": a, "b": b}[changes.pop("mine", "a")],
        "opponent_deck": x,
        "ai_model": "sonnet",
        "ai_effort": "high",
        "turns": 8,
    }
    return GameResult(**{**values, **changes})


def test_statistics_of_a_seeded_set_match_hand_counts():
    rows = [
        _row(1, on_the_play="me"),
        _row(2, winner="bot", on_the_play="bot", turns=12),
        _row(3, winner=None, drawn=True),
        _row(4, mine="b", ai_model=None, turns=None, started_at=None),
        _row(40, mine="b", winner="bot"),
        _row(5, winner=None, abandoned=True),
    ]
    stats = results.statistics(rows)
    overall = stats["overall"]
    assert (overall["games"], overall["wins"], overall["draws"]) == (5, 2, 1)
    # Wilson 95% of 2 in 5: 11.8% to 76.9%.
    assert (round(overall["low"], 3), round(overall["high"], 3)) == (0.118, 0.769)
    assert [(d["name"], d["games"], d["wins"]) for d in stats["by_deck"]] == [
        ("A", 3, 1),
        ("B", 2, 1),
    ]
    assert [(d["deck"], d["games"]) for d in stats["by_opponent_deck"]] == [("x", 5)]
    assert [(m["deck"], m["opponent_deck"], m["wins"]) for m in stats["matchups"]] == [
        ("a", "x", 1),
        ("b", "x", 1),
    ]
    assert [(m["model"], m["games"], m["wins"]) for m in stats["by_model"]] == [("sonnet", 4, 1)]
    assert stats["on_the_play"] == {"games": 1, "wins": 1}
    assert stats["on_the_draw"] == {"games": 1, "wins": 0}
    assert stats["turns"] == {"games": 4, "average": 9.0}
    assert stats["minutes"] == {"games": 4, "average": pytest.approx(10.0)}
    assert sum(b["games"] for b in stats["over_time"]) == 5
    week = results.statistics(results.select(rows, days=7, deck="a"), days=7)
    assert week["overall"]["games"] == 3
    assert [b["games"] for b in week["over_time"]] == [0, 0, 0, 0, 1, 1, 1]


def test_the_login_keeps_its_seat_when_the_practice_opponent_starts(
    client: TestClient, login, monkeypatch: pytest.MonkeyPatch
):
    me = login(f"results-e-{RUN}")
    boot, record = decks_api.load_deck_into_game, audit.record

    def record_start(game_id, action, /, **detail):
        if action == "create_game":
            detail["first_player"] = "practice"
        return record(game_id, action, **detail)

    monkeypatch.setattr(
        decks_api, "load_deck_into_game", lambda decks, **kw: boot(decks[::-1], **kw)
    )
    monkeypatch.setattr(audit, "record", record_start)
    started = client.post(
        "/api/lobby/games",
        json={
            "players": [
                {"username": "me", "decklist_text": MINE},
                {"username": "practice", "decklist_text": THEIRS},
            ]
        },
        headers=me,
    ).json()
    game_id, uids = started["game_id"], started["seat_uids"]
    try:
        assert [p.username for p in store.get(game_id).players] == ["practice", "me"]
        response = client.post(
            f"/api/games/{game_id}/actions/concede",
            json={"player": "practice"},
            params={"uid": uids["practice"]},
        )
        assert response.status_code == 200, response.text

        (row,) = _history(client, me)
        assert (row["player"], row["outcome"], row["on_the_play"]) == ("me", "won", False)
        assert row["deck"]["deck"] == user_decks.fingerprint(MINE)
        url = f"/api/games/{game_id}/review"
        seq = client.get(url, headers=me).json()["exact_frames"][-1]
        assert client.get(f"{url}/frames/{seq}", headers=me).json()["you"] == "me"
    finally:
        store.delete(game_id)


def test_a_renamed_deck_keeps_its_record_and_an_edited_one_does_not(client: TestClient, login):
    me = login(f"results-r-{RUN}")
    deck = client.post("/api/me/decks", json={"name": "Old", "text": MINE}, headers=me).json()
    started = client.post(
        "/api/lobby/games",
        json={
            "players": [
                {"username": "me", "deck_id": deck["id"]},
                {"username": "bot", "decklist_text": THEIRS, "ai": True},
            ]
        },
        headers=me,
    ).json()
    game_id, uid = started["game_id"], started["seat_uids"]["me"]
    url = f"/api/me/decks/{deck['id']}"
    try:
        _concede(client, game_id, uid)
        change = {"name": "New", "text": MINE, "updated_at": deck["updated_at"]}
        renamed = client.put(url, json=change, headers=me).json()
        by_deck = client.get("/api/me/statistics", headers=me).json()["by_deck"]
        assert [d["deck"] for d in by_deck] == [renamed["fingerprint"]]
        change = {"name": "New", "text": THEIRS, "updated_at": renamed["updated_at"]}
        edited = client.put(url, json=change, headers=me).json()
        assert edited["fingerprint"] != renamed["fingerprint"]
    finally:
        client.delete(url, headers=me)
        store.delete(game_id)


def test_a_server_pass_that_ends_the_game_writes_its_events_and_result(client: TestClient, login):
    seat_runs.driver.stop()
    sub = f"results-f-{RUN}"
    started = client.post(
        "/api/lobby/games",
        json={
            "players": [
                {"username": "alice", "decklist_text": MINE},
                {"username": "bob", "decklist_text": THEIRS},
            ]
        },
        headers=login(sub),
    )
    assert started.status_code == 200, started.text
    game_id = started.json()["game_id"]
    try:
        force_turn_position(game_id, Step.UPKEEP, "bob")
        with store.locked(game_id) as live:
            next(p for p in live.players if p.username == "alice").life = 3
        card = bolt(client, game_id, "bob")
        act(client, game_id, "actions/cast", "bob", card_id=card, targets=["alice"])
        obj = state(client, game_id, uid=started.json()["seat_uids"]["bob"])["stack"][0]
        wanted = {key: obj.get(key) for key in ("controller", "name", "text")}
        passing(client, game_id, "PUT", yields=[wanted], **QUIET)
        before = store.max_event_number(game_id)
        act(client, game_id, "actions/pass-priority", "bob")

        assert server_passes(game_id) == 1
        ending = [e.payload for e in store.events_since(game_id, before, 100)]
        assert {"type": "game_over", "winner": "bob", "drawn": False} in ending
        (row,) = store.list_game_results(sub)
        assert (row.game_id, row.player, row.winner) == (game_id, "alice", "bob")
    finally:
        store.delete(game_id)
