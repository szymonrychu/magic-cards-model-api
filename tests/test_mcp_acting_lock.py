"""The per-uid acting lock of the seat MCP server (`Seats.begin_acting`): two calls never act
for one seat at once, and a read-only tool stays unlocked."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from typing import Any

from conftest import force_turn_position
from magic_cards_model.machines.turn import Step
from test_autopass import stock_libraries, wired

from magic_cards_model_api import mcp
from magic_cards_model_api.store import store


def call(server: Any, name: str, arguments: dict[str, Any]) -> str:
    return asyncio.run(server.call_tool(name, arguments)).content[0].text


def log_len(client, game: str, uid: str) -> int:
    return len(client.get(f"/api/games/{game}/log", params={"uid": uid}).json()["log"])


def served(monkeypatch, game: str):
    seats, uids = wired(monkeypatch, game)
    return seats, uids, mcp.build_server(seats)


def test_a_second_acting_call_is_busy_and_touches_nothing(client, game, monkeypatch):
    """Bob's upkeep, bob holding priority: alice's pass_until passes nothing and leaves a
    background run going. A call refused as busy neither stops it nor moves the game."""
    seats, uids, server = served(monkeypatch, game)
    stock_libraries(client, game)
    force_turn_position(game, Step.UPKEEP, "bob")
    uid = uids["alice"]
    first = call(
        server,
        "pass_until",
        {
            "player_uid": uid,
            "step": "upkeep",
            "whose_turn": "mine",
            "stop_when_attacked": False,
            "reasoning": "nothing to do on their turn",
        },
    )
    assert json.loads(first)["finished"] is False
    assert seats.background.status(uid) == "running"
    assert seats.begin_acting(uid, "cast") is None
    before = log_len(client, game, uid)

    busy = call(server, "pass", {"player_uid": uid, "reasoning": "x"})

    assert busy == "BATON_BUSY: cast in flight"
    assert seats.background.status(uid) == "running"
    assert log_len(client, game, uid) == before
    assert '"you": "alice"' in call(server, "battlefield_state", {"player_uid": uid})
    seats.end_acting(uid)
    seats.background.stop(uid)


def test_the_acting_lock_holds_across_threads_and_is_released(client, game, monkeypatch):
    seats, uids, server = served(monkeypatch, game)
    uid = uids["alice"]
    call(server, "pass", {"player_uid": uid, "reasoning": "over to bob"})
    out: list[str] = []
    thread = threading.Thread(
        target=lambda: out.append(
            call(server, "wait_for_priority", {"player_uid": uid, "max_seconds": 2})
        )
    )
    thread.start()
    give_up = time.monotonic() + 5
    while uid not in seats._acting:
        assert time.monotonic() < give_up
        time.sleep(0.01)
    busy = call(server, "pass", {"player_uid": uid, "reasoning": "x"})
    thread.join(5)
    assert busy == "BATON_BUSY: wait_for_priority in flight"
    assert out and not out[0].startswith("BATON_")
    assert uid not in seats._acting


def test_an_advisor_lookup_never_reveals_the_seat_uid(client, game):
    """The seat uid is a separate credential the advisor lookup does not hand out."""
    from magic_cards_model_api.repository import Advisor

    store.register_advisors(game, {"buddy-uid": Advisor(player="alice")})
    seat = next(uid for uid, name in store.seat_uids(game).items() if name == "alice")
    answer = client.get("/api/seats/buddy-uid")
    assert answer.status_code == 200
    assert answer.json()["role"] == "advisor"
    assert seat not in answer.text
