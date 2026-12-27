"""An action that gives up priority answers at the seat's next real decision.

It used to answer "nothing new yet", and the model spent a whole reply only to
call a wait (`seatkit.wait_after_action`, `mcp.build_server`'s `_wait_on`).
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx
import pytest
from conftest import _ADMIN_KEYS, add_card, find, state
from fastapi.testclient import TestClient
from test_autopass import stage_an_attack_on_bob
from test_idle_wait_reissue import IdleOpponentSeat, fake_clock
from test_mcp_input_required import call_tool, wired

from magic_cards_model_api import mcp, seatkit
from magic_cards_model_api.seatkit import GAME_GONE, NOTHING_NEW_YET, WAIT_INTERRUPTED

LANDED = {"allowed": True}
REFUSED = {"allowed": False}


def acted(**fields: Any) -> dict[str, Any]:
    """What `run_action` answers once bob has priority."""
    return {
        "outcome": LANDED,
        "pass_outcome": LANDED,
        "held_priority": False,
        "wake_reason": NOTHING_NEW_YET,
        "state": {"priority_holder": "bob"},
        "available_actions": {},
        **fields,
    }


@pytest.mark.parametrize(
    ("acts_at", "stop_at", "reason", "returns_at"),
    [
        (90.0, 1e9, "you have priority and the board has changed", 90.0),
        (1e9, 1e9, NOTHING_NEW_YET, 100.0),
        (1e9, 30.0, WAIT_INTERRUPTED, 30.0),
    ],
)
def test_the_wait_ends_at_a_wake_its_bound_or_a_stop(
    monkeypatch, acts_at, stop_at, reason, returns_at
):
    clock = fake_clock(monkeypatch)
    listed: list[Any] = []
    monkeypatch.setattr(seatkit, "available_actions", lambda _seat, board: listed.append(board))
    answer = seatkit.wait_after_action(
        IdleOpponentSeat(clock, acts_at=acts_at),
        acted(),
        reissue_seconds=100.0,
        should_stop=lambda: clock.now >= stop_at,
    )
    assert answer["wake_reason"] == reason
    assert returns_at <= clock.now <= returns_at + 2
    assert answer["outcome"] == answer["pass_outcome"] == LANDED
    assert answer["held_priority"] is (acts_at == 90.0)
    assert listed == [answer["state"]], "the legal actions are read once, for the final board"


@pytest.mark.parametrize(
    ("fields", "bound", "advise"),
    [
        ({}, 0.0, False),
        ({}, 100.0, True),
        ({"outcome": REFUSED}, 100.0, False),
        ({"pass_outcome": {**REFUSED, "unknown_outcome": True}}, 100.0, False),
        (
            {
                "in_flight_action": True,
                "state": {"priority_holder": "bob", "pending_decision": {"player": "alice"}},
            },
            100.0,
            False,
        ),
        ({"state": {"priority_holder": "alice"}}, 100.0, False),
    ],
)
def test_nothing_to_wait_for_leaves_the_answer_alone(monkeypatch, fields, bound, advise):
    seat = IdleOpponentSeat(fake_clock(monkeypatch))
    seat.advise = advise
    answer = seatkit.wait_after_action(seat, acted(**fields), reissue_seconds=bound)
    assert answer == acted(**fields)
    assert seat.fetches == 0


def test_a_game_paused_on_the_opponents_decision_is_no_move(monkeypatch):
    """The board may name alice as holder meanwhile; a pass by her would be
    stored over the question bob is answering."""
    clock = fake_clock(monkeypatch)
    paused = {"priority_holder": "alice", "pending_decision": {"player": "bob"}}

    class PausedSeat(IdleOpponentSeat):
        def fetch_state(self) -> dict[str, Any]:
            return paused if clock.now < self.acts_at else super().fetch_state()

    monkeypatch.setattr(seatkit, "available_actions", lambda _seat, _board: {})
    for bound, reason, held in ((50.0, NOTHING_NEW_YET, False), (100.0, "you have", True)):
        answer = seatkit.wait_after_action(
            PausedSeat(clock), acted(state=paused), reissue_seconds=bound
        )
        assert answer["wake_reason"].startswith(reason)
        assert answer["held_priority"] is held
    assert 90.0 <= clock.now <= 92.0


def test_losing_the_api_mid_wait_keeps_the_actions_outcome(monkeypatch):
    seat = IdleOpponentSeat(fake_clock(monkeypatch))

    def gone() -> dict[str, Any]:
        raise httpx.ConnectError("restarting")

    seat.fetch_state = gone  # type: ignore[method-assign]
    assert seatkit.wait_after_action(seat, acted(), reissue_seconds=100.0) == acted()


def other_moves(client: TestClient, game: str, move: str, player: str = "bob") -> None:
    def post(action: str, **body: Any) -> None:
        answer = client.post(f"/api/games/{game}/actions/{action}", json={"player": player, **body})
        assert answer.status_code == 200, answer.text

    if move == "delete":
        client.delete(f"/api/games/{game}", params={"key": _ADMIN_KEYS[game]})
    elif move == "respond":
        board = state(client, game)
        mountain = next(c for c in board["battlefield"] if c["controller"] == "bob")
        bolt = find(board["hands"]["bob"], "Lightning Bolt")
        post("cast", card_id=bolt["id"], targets=["alice"], mana_sources=[mountain["id"]])
        post("pass-priority")
    elif move:
        post(move)


def act(client, game, monkeypatch, *, move="", tool="cast", player="alice", baton=False, **extra):
    """One MCP action by `player`, the other seat making `move` once the
    wait's first look came back idle: the answer's text, and those looks."""
    monkeypatch.setattr(seatkit, "MAX_WAIT_SECONDS", 0.2)
    monkeypatch.setattr(seatkit, "WAIT_POLL_SECONDS", 0.05)
    seats, uids = wired(client, monkeypatch, game)
    looks: list[str] = []
    real = seatkit.block_until_wake

    def look(*args: Any, **kwargs: Any) -> dict[str, Any]:
        woken = real(*args, **kwargs)
        if "max_seconds" in kwargs:  # the added wait, not `run_action`'s own check
            looks.append(woken["wake_reason"])
            if len(looks) == 1:
                other_moves(client, game, move, "bob" if player == "alice" else "alice")
        return woken

    monkeypatch.setattr(seatkit, "block_until_wake", look)
    arguments = {"player_uid": uids[player], "reasoning": "r", **extra}
    if tool == "cast":
        for who in ("alice", "bob"):
            add_card(client, game, "Mountain", who, "battlefield")
            add_card(client, game, "Lightning Bolt", who, "hand")
        add_card(client, game, "Grizzly Bears", "bob", "hand")
        arguments |= {"card": "Lightning Bolt", "targets": "bob"}
    if baton:
        arguments["baton"] = seats.baton.issue(uids[player])
    server = mcp.build_server(seats, idle_reissue_seconds=10.0)
    return call_tool(server, tool, arguments).content[0].text, looks


@pytest.mark.parametrize(
    ("move", "reason", "stack"),
    [
        ("pass-priority", "you have priority", 0),
        ("respond", "the stack is non-empty and you have priority", 2),
        ("concede", "game over", None),
        ("delete", GAME_GONE, None),
    ],
)
def test_a_cast_answers_at_the_seats_next_decision(
    client, game, monkeypatch, caplog, move, reason, stack
):
    with caplog.at_level(logging.INFO, logger="mcm.mcp"):
        text, looks = act(client, game, monkeypatch, move=move)
    answer = json.loads(text)
    assert answer["wake_reason"].startswith(reason)
    assert answer["outcome"]["allowed"] is True
    assert looks == [NOTHING_NEW_YET, answer["wake_reason"]]
    waited = re.search(r"waited_ms=(\d+)$", caplog.text, re.MULTILINE)
    assert waited and int(waited[1]) >= 200
    if stack is not None:
        assert len(answer["board"]["stack"]) == stack, "the wait never passes for the seat"
        assert "Grizzly Bears" not in text, "the opponent's hand stays hidden"


def test_a_cancelled_call_stops_waiting(client, game, monkeypatch):
    monkeypatch.setattr(mcp, "cancel_probe", lambda _ctx: lambda: True)
    text, looks = act(client, game, monkeypatch)
    assert json.loads(text)["wake_reason"] == WAIT_INTERRUPTED
    assert looks == [WAIT_INTERRUPTED]


@pytest.mark.parametrize(
    "case",
    [{"hold_priority": True}, {"baton": True}],
    ids=["hold_priority", "baton"],
)
def test_the_tool_does_not_wait(client, game, monkeypatch, case):
    text, looks = act(client, game, monkeypatch, **case)
    assert json.loads(text)["outcome"]["allowed"] is True
    assert looks == []


def test_hold_priority_with_then_pass_waits_after_the_pass(client, game, monkeypatch):
    text, looks = act(
        client, game, monkeypatch, move="pass-priority", hold_priority=True, then_pass=True
    )
    answer = json.loads(text)
    assert answer["first"]["outcome"]["allowed"] is True
    assert answer["wake_reason"].startswith("you have priority")
    assert len(looks) == 2


@pytest.mark.parametrize("tool", ["pass", "decide"])
def test_declaring_no_blocker_waits_for_the_next_decision(client, game, monkeypatch, tool):
    """bob passes into his declare-blockers step. With no creature the server
    answers it for him inside `pass`; with one, `decide` blocks nothing.
    Alice then has priority, and bob's call lasts until she passes."""
    stage_an_attack_on_bob(client, game)
    other_moves(client, game, "pass-priority", "alice")
    if tool == "decide":
        add_card(client, game, "Grizzly Bears", "bob", "battlefield")
        other_moves(client, game, "pass-priority", "bob")
        assert state(client, game)["pending_decision"]["kind"] == "declare_blockers"
    text, looks = act(client, game, monkeypatch, tool=tool, player="bob", move="pass-priority")
    answer = json.loads(text)
    forced = [entry["kind"] for entry in answer.get("auto_answered") or []]
    assert forced == (["declare_blockers"] if tool == "pass" else [])
    assert "in_flight_action" not in answer
    assert answer["wake_reason"].startswith("you have priority")
    assert looks == [NOTHING_NEW_YET, answer["wake_reason"]]
