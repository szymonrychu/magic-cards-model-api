"""Best of three: who starts, between games, one next game, leave, rematch, what stays closed."""

from __future__ import annotations

import json
import threading
from contextlib import nullcontext
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from oidc_testkit import ISSUER, bearer_header, generate_keypair, jwks, token
from postgres_store_testkit import postgres_store

from magic_cards_model_api import audit, decks_api, matches_api, user_decks
from magic_cards_model_api.app import app
from magic_cards_model_api.store import store

MINE = "40 Mountain\n12 Forest\n4 Grizzly Bears\n4 Lightning Bolt\n\nSideboard\n15 Forest"
BOARDED = (
    "38 Mountain\n14 Forest\n4 Grizzly Bears\n4 Lightning Bolt\n\nSideboard\n13 Forest\n2 Mountain"
)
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
        return bearer_header(token(private_key, sub=f"{sub}-{RUN}"))

    return headers


PLAYERS = [
    {"username": "me", "decklist_text": MINE},
    {"username": "bot", "decklist_text": THEIRS, "ai": True},
]


@pytest.fixture(autouse=True)
def _drawn_first_player(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(decks_api, "RANDOM_FIRST_PLAYER", True)


def _ok(response) -> dict:
    assert response.status_code == 200, response.text
    return response.json()


def _create(client: TestClient, headers: dict[str, str]) -> dict:
    return _ok(client.post("/api/matches", json={"players": PLAYERS}, headers=headers))


def _uid(game_id: str, player: str) -> str:
    return next(u for u, name in store.seat_uids(game_id).items() if name == player)


def _concede(client: TestClient, game_id: str, player: str) -> None:
    params = {"uid": _uid(game_id, player)}
    if player == "bot":  # an AI seat acts only after it declared a plan
        prediction = {"expecting": "nothing", "because": "a test"}
        plan = {"my_role": "test", "plan": "concede", "prediction": prediction}
        body = {"player": player, **params, **plan}
        _ok(client.post(f"/api/games/{game_id}/plan", json=body, params=params))
    url = f"/api/games/{game_id}/actions/concede"
    _ok(client.post(url, json={"player": player, "reasoning": "a test"}, params=params))


def _draw(game_id: str) -> None:
    with store.locked(game_id) as game:
        game.drawn = True


def _next(client: TestClient, match: dict, headers: dict[str, str]) -> dict:
    url = f"/api/matches/{match['match_id']}/next"
    return _ok(client.post(url, json={"game_number": match["next_game_number"]}, headers=headers))


def _read(client: TestClient, match: dict, headers: dict[str, str]) -> dict:
    return _ok(client.get(f"/api/matches/{match['match_id']}", headers=headers))


def _first_player(game_id: str) -> str:
    create = next(e for e in audit.entries(game_id) if e["action"] == "create_game")
    return create["detail"]["first_player"]


def _on_turn(game_id: str) -> str:
    return store.get(game_id).players[0].username


def test_a_match_from_game_one_to_a_rematch(client: TestClient, login):
    me = login("flow")
    match = _create(client, me)
    url = f"/api/matches/{match['match_id']}"
    first = match["game_id"]
    assert (match["status"], match["opponent"], match["ai"]) == ("playing", "bot", True)
    assert match["seat_uid"] == _uid(first, "me") and _first_player(first) == _on_turn(first)

    _concede(client, first, "me")
    match = _read(client, match, me)
    assert (match["status"], match["chooser"], match["next_game_number"]) == ("between", "me", 2)
    assert match["decklist"] == MINE and match["losses"] == 1

    for bad in (BOARDED.replace("13 Forest", "12 Forest"), "60 Mountain"):
        body = {"game_number": 2, "decklist": bad}
        assert client.put(f"{url}/sideboarding", json=body, headers=me).status_code == 422
    body = {"game_number": 2, "decklist": BOARDED}
    stored = _ok(client.put(f"{url}/sideboarding", json=body, headers=me))
    assert (stored["decklist"], stored["registered_decklist"]) == (BOARDED, MINE)
    body = {"game_number": 2, "on_the_play": False}
    assert _ok(client.put(f"{url}/play-or-draw", json=body, headers=me))["on_the_play"] is False

    started = _next(client, match, me)
    second = started["game_id"]
    assert _next(client, match, me)["game_id"] == second
    assert [n for n, _ in store.match_games(match["match_id"])] == [1, 2]
    assert _first_player(second) == "bot" == _on_turn(second)
    assert store.decklists(second) == {"me": BOARDED, "bot": THEIRS}
    assert store.agent_settings(second).keys() == {"bot"}
    assert store.seat_decks(second) == store.seat_decks(first)
    body = {"game_number": 2, "decklist": MINE}
    assert client.put(f"{url}/sideboarding", json=body, headers=me).status_code == 409

    audit.record(second, audit.AI_REVIEW_ACTION, player="me", text="keep fewer lands")
    _concede(client, second, "bot")
    match = _read(client, match, me)
    assert (match["chooser"], match["opponent_on_the_play"]) == ("bot", None)
    third = _next(client, match, me)["game_id"]
    assert _first_player(third) == "bot"  # no answer of the AI: it plays first
    assert store.decklists(third) == {"me": BOARDED, "bot": THEIRS}

    _concede(client, third, "bot")
    match = _read(client, match, me)
    assert (match["status"], match["wins"], match["losses"]) == ("won", 2, 1)
    stats = _ok(client.get("/api/me/statistics", headers=me))
    assert stats["matches"] == {"matches": 1, "wins": 1}
    assert stats["on_the_play"]["games"] + stats["on_the_draw"]["games"] == 3
    # Sideboarding does not split a deck: all three games are the registered one.
    for key, text in (("by_deck", MINE), ("by_opponent_deck", THEIRS)):
        assert [(d["deck"], d["games"]) for d in stats[key]] == [(user_decks.fingerprint(text), 3)]
    rows = _ok(client.get("/api/me/results", headers=me))["results"]
    finished = {"best_of": 3, "status": "finished", "wins": 2, "losses": 1}
    assert [row["match"] for row in rows] == [finished] * 3
    listed = _ok(client.get("/api/me/matches", headers=me))["matches"]
    assert [(m["status"], len(m["games"])) for m in listed] == [("won", 3)]

    again = _ok(client.post(f"{url}/rematch", headers=me))
    assert again["match_id"] != match["match_id"] and again["status"] == "playing"
    assert store.decklists(again["game_id"]) == {"me": MINE, "bot": THEIRS}
    assert _ok(client.post(f"{url}/rematch", headers=me))["match_id"] == again["match_id"]


def test_a_drawn_game_leaves_the_choice_and_does_not_count(client: TestClient, login):
    me = login("draws")
    match = _create(client, me)
    _draw(match["game_id"])
    match = _read(client, match, me)
    assert (match["status"], match["chooser"], match["draws"]) == ("between", None, 1)

    match = _next(client, match, me)
    _concede(client, match["game_id"], "me")
    match = _next(client, _read(client, match, me), me)
    _draw(match["game_id"])
    match = _read(client, match, me)
    assert (match["chooser"], match["losses"], match["draws"]) == ("me", 1, 2)
    match = _next(client, match, me)
    _concede(client, match["game_id"], "bot")
    match = _read(client, match, me)
    assert (match["status"], match["next_game_number"]) == ("between", 5)


def test_the_login_keeps_its_seat_when_the_practice_opponent_starts_game_two(
    client: TestClient, login
):
    me = login("practice")
    players = [PLAYERS[0], {"username": "practice-opponent", "decklist_text": THEIRS}]
    match = _ok(client.post("/api/matches", json={"players": players}, headers=me))
    _concede(client, match["game_id"], "me")
    url = f"/api/matches/{match['match_id']}"
    body = {"game_number": 2, "on_the_play": False}
    match = _ok(client.put(f"{url}/play-or-draw", json=body, headers=me))
    match = _next(client, match, me)
    assert _first_player(match["game_id"]) == "practice-opponent"
    _concede(client, match["game_id"], "practice-opponent")

    match = _read(client, match, me)
    assert (match["player"], match["wins"], match["losses"]) == ("me", 1, 1)
    rows = _ok(client.get("/api/me/results", headers=me))["results"]
    assert (rows[0]["player"], rows[0]["outcome"], rows[0]["on_the_play"]) == ("me", "won", False)
    assert rows[0]["match"] == {"best_of": 3, "status": "running", "wins": 1, "losses": 1}

    _ok(client.post(f"{url}/leave", headers=me))
    again = _ok(client.post(f"{url}/rematch", headers=me))
    create = next(e for e in audit.entries(again["game_id"]) if e["action"] == "create_game")
    assert create["detail"]["login_player"] == "me" == again["player"]


def test_single_games_start_with_either_player(client: TestClient):
    first = set()
    for seed in range(12):
        body = {"players": PLAYERS, "seed": seed}
        game_id = _ok(client.post("/api/lobby/games", json=body))["game_id"]
        assert _first_player(game_id) == _on_turn(game_id)
        first.add(_first_player(game_id))
        store.delete(game_id)
    assert first == {"me", "bot"}


def test_leaving_abandons_the_match_and_keeps_finished_games(client: TestClient, login):
    me = login("leave")
    match = _create(client, me)
    _concede(client, match["game_id"], "me")
    match = _next(client, _read(client, match, me), me)
    uid = match["seat_uid"]
    left = _ok(client.post(f"/api/matches/{match['match_id']}/leave", params={"uid": uid}))
    assert (left["status"], left["losses"]) == ("abandoned", 1)
    assert [g["outcome"] for g in left["games"]] == ["lost", "abandoned"]
    rows = _ok(client.get("/api/me/results", headers=me))["results"]
    assert {row["match"]["status"] for row in rows} == {"abandoned"}
    assert store.get(match["game_id"]) is None
    assert _ok(client.get("/api/me/statistics", headers=me))["matches"]["matches"] == 0


def test_only_the_human_of_the_match_reaches_it(client: TestClient, login):
    match = _create(client, login("mine"))
    url = f"/api/matches/{match['match_id']}"
    bot = _uid(match["game_id"], "bot")
    for response in (
        client.get(url),
        client.get(url, headers=login("other")),
        client.post(f"{url}/leave", params={"uid": bot}),
    ):
        assert response.status_code == 404
    assert client.get(url, params={"uid": match["seat_uid"]}).status_code == 200


# -- closed while the match runs ----------------------------------------------


@pytest.fixture()
def closed(client: TestClient, login):
    """A running match between its games 1 and 2, with the opponent's post-game words."""
    me = login(f"closed-{threading.get_ident()}-{datetime.now(UTC).timestamp()}")
    match = _create(client, me)
    game_id = match["game_id"]
    mine, bot = match["seat_uid"], _uid(game_id, "bot")
    _concede(client, game_id, "me")
    audit.record(game_id, audit.AI_REVIEW_ACTION, player="bot", text="I held Grizzly Bears")

    class Closed:
        headers, uid, opponent = me, mine, bot
        url = f"/api/games/{game_id}"

        def over(self) -> None:
            _ok(client.post(f"/api/matches/{match['match_id']}/leave", headers=me))

    Closed.game_id, Closed.match = game_id, match
    return Closed()


def test_the_replay_and_its_frames_open_only_after_the_match(client: TestClient, closed):
    seq = audit.entries(closed.game_id)[-1]["seq"]
    for path in ("review", f"review/frames/{seq}"):
        for asked in ({"params": {"uid": closed.uid}}, {"headers": closed.headers}):
            assert client.get(f"{closed.url}/{path}", **asked).status_code == 409
    # The AI's own post-game work goes on.
    _ok(client.get(f"{closed.url}/review", params={"uid": closed.opponent}))
    closed.over()
    _ok(client.get(f"{closed.url}/review", headers=closed.headers))


def test_the_log_shows_neither_the_opponents_hand_nor_its_words(client: TestClient, closed):
    for asked in ({"params": {"uid": closed.uid}}, {"headers": closed.headers}):
        log = _ok(client.get(f"{closed.url}/log", **asked))["log"]
        hands = [row["snapshot"]["hands"]["bot"] for row in log if row.get("snapshot")]
        assert hands and all(set(hand) <= {"<hidden>"} for hand in hands)
        assert "I held" not in json.dumps(log)


def test_the_board_of_a_finished_game_keeps_the_hand_and_list(client: TestClient, closed):
    for asked in ({"params": {"uid": closed.uid}}, {"headers": closed.headers}):
        params = {**asked.get("params", {}), "include": "decklist"}
        view = _ok(client.get(closed.url, params=params, headers=asked.get("headers", {})))
        assert view["hands"]["bot"] == [] and "bot" not in view.get("decklists", {})


def test_the_seats_keep_the_opponents_list(client: TestClient, closed):
    url = f"/api/lobby/games/{closed.game_id}/seats"

    def lists() -> dict:
        seats = _ok(client.get(url, params={"uid": closed.uid}))["seats"]
        return {seat["player"]: seat.get("decklist") for seat in seats}

    assert lists() == {"me": MINE, "bot": None}
    closed.over()
    assert lists() == {"me": MINE, "bot": THEIRS}


def test_the_ai_seat_is_not_handed_out_during_a_game(client: TestClient, login):
    me = login("live")
    match = _create(client, me)
    games = _ok(client.get("/api/lobby/games", headers=me))["games"]
    row = next(g for g in games if g["game_id"] == match["game_id"])
    assert row["seats"] == {"me": match["seat_uid"]}
    url = f"/api/games/{match['game_id']}/seats"
    assert client.post(url, json={"player": "bot"}, headers=me).status_code == 409


def test_ending_a_finished_game_keeps_the_boarding(client: TestClient, login):
    me = login("forget")
    match = _create(client, me)
    _concede(client, match["game_id"], "me")
    url = f"/api/matches/{match['match_id']}"
    body = {"game_number": 2, "decklist": BOARDED}
    _ok(client.put(f"{url}/sideboarding", json=body, headers=me))
    match = _next(client, _read(client, match, me), me)
    _concede(client, match["game_id"], "bot")
    second, uid = match["game_id"], match["seat_uid"]
    _ok(client.delete(f"/api/games/{second}", params={"uid": uid}))
    match = _read(client, match, me)
    assert match["decklist"] == BOARDED
    assert store.decklists(_next(client, match, me)["game_id"])["me"] == BOARDED


def test_the_opponents_seat_is_not_handed_out(client: TestClient, closed):
    games = _ok(client.get("/api/lobby/games", headers=closed.headers))["games"]
    row = next(g for g in games if g["game_id"] == closed.game_id)
    assert row["seats"] == {"me": closed.uid}
    body = {"player": "bot"}
    assert client.post(f"{closed.url}/seats", json=body, headers=closed.headers).status_code == 409


def test_history_and_match_answers_carry_no_opponent_list(client: TestClient, closed):
    match_url = f"/api/matches/{closed.match['match_id']}"
    for path in ("/api/me/results", "/api/me/matches", "/api/me/statistics", match_url):
        response = client.get(path, headers=closed.headers)
        assert response.status_code == 200
        assert THEIRS.split("\n")[0] not in response.text
        assert closed.opponent not in response.text


def test_the_review_text_is_the_humans_own(client: TestClient, closed):
    url = f"/api/matches/{closed.match['match_id']}/games/1/review"
    assert _ok(client.get(url, headers=closed.headers))["text"] is None
    audit.record(closed.game_id, audit.AI_REVIEW_ACTION, player="me", text="mulligan that")
    assert _ok(client.get(url, params={"uid": closed.uid}))["text"] == "mulligan that"


# -- two workers ---------------------------------------------------------------


def test_two_requests_at_once_start_one_next_game_on_postgres(monkeypatch, login):
    with postgres_store(monkeypatch) as repo, TestClient(app) as client:
        me = login("pg")
        match = _create(client, me)
        _concede(client, match["game_id"], "me")
        match = _read(client, match, me)

        # As two processes would: no shared lock, and both past the "is it there" check.
        monkeypatch.setattr(matches_api, "_locks", {match["match_id"]: nullcontext()})
        both = threading.Barrier(2, timeout=30)
        claim = type(repo).set_game_match

        def together(self, game_id: str, match_id: str, number: int) -> bool:
            both.wait()
            return claim(self, game_id, match_id, number)

        monkeypatch.setattr(type(repo), "set_game_match", together)
        url = f"/api/matches/{match['match_id']}/next"
        answers: list = []
        threads = [
            threading.Thread(
                target=lambda: answers.append(client.post(url, json={"game_number": 2}, headers=me))
            )
            for _ in range(2)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)

        ids = [_ok(answer)["game_id"] for answer in answers]
        assert len(ids) == 2 and len(set(ids)) == 1
        assert [n for n, _ in repo.match_games(match["match_id"])] == [1, 2]
        assert repo.live_ui_games() == ids[:1]  # the other boot left nothing live


def test_a_rematch_keeps_the_ai_model_and_effort(client: TestClient, login):
    me = login("again")
    players = [PLAYERS[0], {**PLAYERS[1], "model": "claude-opus-5-5", "effort": "low"}]
    match = _ok(client.post("/api/matches", json={"players": players}, headers=me))
    url = f"/api/matches/{match['match_id']}"
    _ok(client.post(f"{url}/leave", headers=me))
    again = _ok(client.post(f"{url}/rematch", headers=me))
    agent = store.agent_settings(again["game_id"])["bot"]
    assert (agent.model, agent.effort) == ("claude-opus-5-5", "low")
