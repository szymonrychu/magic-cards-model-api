"""The `play_*` tools of `/sim/mcp` (`sim/games.py`): finished games only, no seat uid."""

from __future__ import annotations

import asyncio
import json
from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient

from magic_cards_model_api import audit, lobby
from magic_cards_model_api.sim import gamelog, games
from magic_cards_model_api.sim.config import SimLimits
from magic_cards_model_api.sim.manager import SandboxManager
from magic_cards_model_api.sim.server import build_sim_server
from magic_cards_model_api.store import store

DECK = "52 Mountain\n4 Grizzly Bears\n4 Lightning Bolt"


def _call(tool: str, **args: Any) -> dict[str, Any]:
    limits = SimLimits.from_env()
    server = build_sim_server(SandboxManager(limits), limits)
    result = asyncio.run(server.call_tool(tool, args))
    text = result.request_state if hasattr(result, "request_state") else result.content[0].text
    return json.loads(str(text))


def _boot(client: TestClient) -> tuple[str, list[str]]:
    players = [{"username": name, "decklist_text": DECK, "ai": False} for name in ("alice", "bob")]
    response = client.post("/api/lobby/games", json={"players": players, "seed": 7})
    assert response.status_code == 200, response.text
    game_id = response.json()["game_id"]
    return game_id, list(store.seat_uids(game_id))


def test_a_running_game_is_neither_listed_nor_readable(client: TestClient) -> None:
    game_id, _ = _boot(client)
    audit.record(game_id, audit.PROBLEM_ACTION, player="alice", text="stuck")
    try:
        assert game_id not in [g["game_id"] for g in _call("play_game_list")["games"]]
        refused = _call("play_game_log", game_id=game_id)
        assert "in progress" in refused["error"] and "lines" not in refused
        assert game_id not in json.dumps(_call("play_problem_list"))
    finally:
        lobby.reset_game(game_id, reason="test cleanup")


def test_a_finished_game_is_read_without_uids_or_script_rows(client: TestClient) -> None:
    game_id, uids = _boot(client)
    advisor = uuid4().hex  # an advisor uid: no longer answered by the store once ended
    leak = f"mine is {uids[0]}, theirs adhoc-1-{uids[1]}, buddy {advisor}"
    long_reason = "x" * 100 + uids[0]  # straddles the cut of a refused reason
    audit.record(game_id, audit.PROBLEM_ACTION, player="alice", text=leak, category="ux")
    audit.record(game_id, audit.ADVICE_ACTION, player="bob", summary=f"hold {leak}")
    audit.record(game_id, "cast", player="bob", allowed=False, reason=long_reason)
    audit.record(game_id, audit.SCRIPT_RUN_ACTION, player="alice", reasoning="secretrun")
    lobby.reset_game(game_id, reason="test over")

    (listed,) = [g for g in _call("play_game_list")["games"] if g["game_id"] == game_id]
    assert listed["players"] == ["alice", "bob"] and listed["decks"]["alice"] == DECK
    assert listed["ended_at"] and "turns" in listed and "winner" in listed
    log = _call("play_game_log", game_id=game_id, board="full", limit=10)
    reports = _call("play_problem_list")
    (report,) = [r for r in reports["reports"] if r["game_id"] == game_id]
    assert report["category"] == "ux" and report["player"] == "alice"
    assert "report: mine is <redacted>" in log["lines"] and "advice: hold" in log["lines"]
    assert "script_run" not in log["lines"] and "secretrun" not in log["lines"]
    everything = json.dumps([listed, log, reports])
    for secret in (*uids, advisor, uids[0][:12]):
        assert secret not in everything


def test_a_won_game_that_is_not_ended_is_listed_and_readable(client: TestClient) -> None:
    game_id, uids = _boot(client)
    alice = next(u for u, name in store.seat_uids(game_id).items() if name == "alice")
    conceded = client.post(
        f"/api/games/{game_id}/actions/concede", params={"uid": alice}, json={"player": "alice"}
    )
    assert conceded.status_code == 200, conceded.text
    try:
        (listed,) = [g for g in _call("play_game_list")["games"] if g["game_id"] == game_id]
        assert listed["winner"] == "bob" and listed["ended_at"] is None
        log = _call("play_game_log", game_id=game_id)
        assert "concede" in log["lines"]
        assert not any(uid in json.dumps([listed, log]) for uid in uids)
    finally:
        lobby.reset_game(game_id, reason="test cleanup")


def test_long_texts_are_read_whole_but_the_answers_stay_bounded(client: TestClient) -> None:
    game_id, uids = _boot(client)
    plan = "p" * 1000 + "-planend"
    audit.record(game_id, audit.ADVICE_ACTION, player="bob", summary=plan)
    audit.record(game_id, audit.PROBLEM_ACTION, player="alice", text="r" * 100_000 + uids[0])
    lobby.reset_game(game_id, reason="test over")

    log = _call("play_game_log", game_id=game_id)
    (report,) = [r for r in _call("play_problem_list")["reports"] if r["game_id"] == game_id]
    assert "-planend" in log["lines"] and len(log["lines"]) <= gamelog.LOG_ANSWER_MAX_CHARS
    assert len(report["text"]) == games.REPORT_TEXT_MAX + len(gamelog.CUT_MARK)


def test_a_simulator_match_is_not_a_play_game(client: TestClient) -> None:
    game_id, _ = _boot(client)
    game = store.get(game_id)
    assert game is not None
    sim_id = store.create(game.model_copy(deep=True), owner_user_id="sim:claude")
    lobby.reset_game(game_id, reason="test cleanup")
    store.delete(sim_id)
    assert sim_id not in [g["game_id"] for g in _call("play_game_list")["games"]]
    assert "error" in _call("play_game_log", game_id=sim_id)
