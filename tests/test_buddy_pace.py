"""The buddy must not slow its human down: its own advice is no board move, and a
bare step or priority change wakes nobody."""

from __future__ import annotations

import json
from contextvars import copy_context

import httpx
import pytest
from conftest import add_card, force_turn_position
from fastapi.testclient import TestClient
from magic_cards_model.machines import Step
from test_advise_mode import (
    advisor_uid,
    mcp_server,
    seats_for,
    stock_a_bolt,
    tool_text,
)
from test_buddy_drafts import capture_a_pass_draft
from test_playscript_runtime import land_script, register

from magic_cards_model_api import audit, records, seatkit
from magic_cards_model_api.main import app
from magic_cards_model_api.mcp import build_server
from magic_cards_model_api.store import store


@pytest.fixture()
def wired(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(httpx, "Client", lambda *a, **k: TestClient(app))


def hand_priority_to(game_id: str, player: str) -> None:
    game = store.get(game_id)
    game.priority.holder_index = game.turn.players.index(player)


def wait(server, uid: str) -> dict:
    return json.loads(tool_text(server, "wait_for_priority", {"player_uid": uid}))


def test_an_advice_row_does_not_make_the_humans_board_stale(client: TestClient, game: str) -> None:
    add_card(client, game, "Mountain", "alice", "battlefield")
    seen = audit.last_seq(game)
    audit.record(game, audit.ADVICE_ACTION, player="alice", reasoning="hold")

    # Its own context: outside a request the call's ContextVar would outlive this test.
    copy_context().run(records.require_current_board, game, "pass_priority", seen, player="alice")


def test_an_advisor_is_not_woken_by_a_bare_step_change(
    client: TestClient, game: str, wired: None
) -> None:
    uid = advisor_uid(game)
    server = mcp_server(game)
    force_turn_position(game, Step.UPKEEP, "alice")
    wait(server, uid)

    force_turn_position(game, Step.DRAW, "alice")

    assert wait(server, uid)["wake_reason"] == seatkit.NOTHING_NEW_YET


def test_an_advisor_is_woken_for_its_humans_main_phase(
    client: TestClient, game: str, wired: None
) -> None:
    uid = advisor_uid(game)
    server = mcp_server(game)
    force_turn_position(game, Step.DRAW, "alice")
    wait(server, uid)

    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")

    assert wait(server, uid)["wake_reason"] != seatkit.NOTHING_NEW_YET


def test_an_advisor_is_woken_for_the_opponents_end_step(
    client: TestClient, game: str, wired: None
) -> None:
    uid = advisor_uid(game)
    server = mcp_server(game)
    force_turn_position(game, Step.DECLARE_BLOCKERS, "bob")
    hand_priority_to(game, "alice")
    wait(server, uid)

    force_turn_position(game, Step.END_STEP, "bob")
    hand_priority_to(game, "alice")

    assert wait(server, uid)["wake_reason"] != seatkit.NOTHING_NEW_YET


def test_a_staged_draft_is_posted_when_only_the_step_reaches_its_window(
    client: TestClient, game: str, wired: None
) -> None:
    uid = advisor_uid(game)
    seats = seats_for(game)
    server = build_server(seats)
    wait(server, uid)
    seat = seats.seat_for(uid)
    seat.stage_advice("end_step", "mine")
    capture_a_pass_draft(seat, game)
    wait(server, uid)

    force_turn_position(game, Step.END_STEP, "alice")
    answer = wait(server, uid)

    assert answer["wake_reason"] != seatkit.NOTHING_NEW_YET
    assert answer["draft"]["status"] == "posted"


def test_an_armed_script_wakes_the_buddy_when_only_the_step_makes_it_apply(
    client: TestClient, game: str, wired: None
) -> None:
    uid = advisor_uid(game)
    when = {"whose_turn": "mine", "steps": ["end_step"], "stack": "empty"}
    register(client, game, uid, land_script("drop", when=when))
    add_card(client, game, "Island", "alice", "hand")
    server = mcp_server(game)
    armed = {"player_uid": uid, "arm": ["drop"], "arm_reasoning": "drop it late"}
    wait(server, uid)

    force_turn_position(game, Step.END_STEP, "alice")
    answer = json.loads(tool_text(server, "wait_for_priority", armed))

    assert answer["wake_reason"] != seatkit.NOTHING_NEW_YET
    assert answer["armed_applying"] == ["drop"]


def test_a_stopped_wait_does_not_wake(client: TestClient, game: str, wired: None) -> None:
    uid = advisor_uid(game)
    seat = seats_for(game).seat_for(uid)

    woken = seatkit.block_until_wake(seat, None, should_stop=lambda: True)

    assert woken["wake_reason"] == seatkit.WAIT_INTERRUPTED


def test_an_armed_script_is_judged_once_for_a_board(
    client: TestClient, game: str, wired: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = advisor_uid(game)
    server = mcp_server(game)
    force_turn_position(game, Step.UPKEEP, "alice")
    wait(server, uid)
    force_turn_position(game, Step.DRAW, "alice")
    judged: list = []
    monkeypatch.setattr(seatkit, "_judge_armed_scripts", lambda *a, **k: judged.append(1))

    tool_text(
        server,
        "wait_for_priority",
        {"player_uid": uid, "max_seconds": 2.5, "arm": ["drop"], "arm_reasoning": "late"},
    )

    assert len(judged) == 1


def draft_wait(server, uid: str) -> str:
    answer = tool_text(server, "wait_for_priority", {"player_uid": uid, "wake_to_draft": True})
    return json.loads(answer)["wake_reason"]


def test_a_drafting_advisor_is_woken_when_a_spell_is_passed_to_its_human(
    client: TestClient, game: str, wired: None
) -> None:
    uid = advisor_uid(game, player="bob")
    server = mcp_server(game)
    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")
    bolt, mountain = stock_a_bolt(client, game)
    draft_wait(server, uid)
    cast = {"player": "alice", "card_id": bolt, "targets": ["bob"], "mana_sources": [mountain]}
    assert client.post(f"/api/games/{game}/actions/cast", json=cast).status_code == 200
    assert draft_wait(server, uid) == seatkit.DRAFT_TIME_WAKE_REASON

    passed = client.post(f"/api/games/{game}/actions/pass-priority", json={"player": "alice"})
    assert passed.status_code == 200, passed.text

    assert draft_wait(server, uid) != seatkit.NOTHING_NEW_YET


def test_a_drafting_advisor_is_woken_for_priority_in_the_opponents_end_step(
    client: TestClient, game: str, wired: None
) -> None:
    uid = advisor_uid(game, player="bob")
    server = mcp_server(game)
    force_turn_position(game, Step.END_STEP, "alice")
    draft_wait(server, uid)
    add_card(client, game, "Island", "alice", "battlefield")
    assert draft_wait(server, uid) == seatkit.DRAFT_TIME_WAKE_REASON

    hand_priority_to(game, "bob")

    assert draft_wait(server, uid) != seatkit.NOTHING_NEW_YET
    assert draft_wait(server, uid) == seatkit.NOTHING_NEW_YET
