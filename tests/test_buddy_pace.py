"""The buddy must not slow its human down: its own advice is no board move, a bare
step or priority change wakes nobody, and a turn's later waits carry only changes."""

from __future__ import annotations

import json
import threading
import time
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

from magic_cards_model_api import audit, mcp, records, seatkit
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


def test_a_later_wait_in_the_same_turn_carries_only_what_changed(
    client: TestClient, game: str, wired: None
) -> None:
    uid = advisor_uid(game)
    server = mcp_server(game)
    stock_a_bolt(client, game)
    add_card(client, game, "Island", "bob", "hand")
    first = wait(server, uid)
    add_card(client, game, "Forest", "alice", "battlefield")

    later = wait(server, uid)

    assert first["board_form"] == "full" and "battlefield" in first
    assert later["board_form"] == "changes"
    assert [card["name"] for card in later["battlefield_changed"]] == ["Forest"]
    assert "battlefield" not in later and "graveyards" not in later
    assert "stack" in later and "hands" in later and "available_actions" in later
    assert "Island" not in json.dumps(later), "the opponent's hand reached the advisor"


def test_the_first_wait_of_a_new_turn_is_the_whole_board_again(
    client: TestClient, game: str, wired: None
) -> None:
    uid = advisor_uid(game)
    server = mcp_server(game)
    add_card(client, game, "Mountain", "alice", "battlefield")
    wait(server, uid)
    store.get(game).turn.turns_taken += 1

    later = wait(server, uid)

    assert later["board_form"] == "full" and "battlefield" in later


def test_a_permanent_that_left_is_named_in_battlefield_removed() -> None:
    sent: dict = {}
    board = {"turns_taken": 1, "battlefield": [{"id": "a"}, {"id": "b"}]}
    seatkit.advisor_view(board, sent, "uid")

    later = seatkit.advisor_view({**board, "battlefield": [{"id": "a"}]}, sent, "uid")

    assert later["battlefield_removed"] == ["b"]
    assert "battlefield_changed" not in later


def test_a_log_row_filled_after_a_later_one_still_reaches_the_buddy() -> None:
    sent: dict = {}

    def answer(*seqs: int) -> dict:
        entries = [{"seq": seq} for seq in seqs]
        return {"turns_taken": 1, "recent_log": {"entries": entries, "last_seq": max(seqs)}}

    seatkit.advisor_view(answer(1, 3), sent, "uid")

    later = seatkit.advisor_view(answer(1, 2, 3, 4), sent, "uid")

    assert [entry["seq"] for entry in later["recent_log"]["entries"]] == [2, 4]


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


def test_reading_the_whole_board_makes_the_next_wait_full_and_awake(
    client: TestClient, game: str, wired: None
) -> None:
    uid = advisor_uid(game)
    server = mcp_server(game)
    wait(server, uid)
    tool_text(server, "battlefield_state", {"player_uid": uid})

    later = wait(server, uid)

    assert later["board_form"] == "full"
    assert later["wake_reason"] != seatkit.NOTHING_NEW_YET


def test_an_interrupted_wait_does_not_move_what_the_buddy_was_sent(
    client: TestClient, game: str, wired: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = advisor_uid(game)
    server = mcp_server(game)
    wait(server, uid)
    hand_priority_to(game, "bob")
    add_card(client, game, "Forest", "alice", "battlefield")
    with monkeypatch.context() as interrupted:
        interrupted.setattr(mcp, "_stop_probe", lambda ctx: lambda: True)
        cut = json.loads(
            tool_text(server, "wait_for_priority", {"player_uid": uid, "max_seconds": 5})
        )
    assert cut["wake_reason"] == seatkit.WAIT_INTERRUPTED

    hand_priority_to(game, "alice")
    later = wait(server, uid)

    assert [card["name"] for card in later["battlefield_changed"]] == ["Forest"]


def start_wait(server, uid: str, seats) -> tuple[threading.Thread, list]:
    """A wait left in flight, returned once it holds the uid's lock."""
    answers: list = []
    arguments = {"player_uid": uid, "max_seconds": 20}
    thread = threading.Thread(
        target=lambda: answers.append(
            json.loads(tool_text(server, "wait_for_priority", arguments))
        ),
        daemon=True,
    )
    thread.start()
    deadline = time.monotonic() + 10
    while seats.baton.in_flight(uid) is None and time.monotonic() < deadline:
        time.sleep(0.01)
    return thread, answers


@pytest.mark.parametrize("loses_board", ["new_wait", "new_session"])
def test_a_wait_nobody_reads_ends_and_takes_nothing_with_it(
    client: TestClient, game: str, wired: None, loses_board: str
) -> None:
    uid = advisor_uid(game)
    seats = seats_for(game)
    server = build_server(seats)
    wait(server, uid)
    thread, answers = start_wait(server, uid, seats)

    if loses_board == "new_wait":
        assert wait(server, uid)["wake_reason"] == seatkit.NOTHING_NEW_YET
    else:
        seats.forget_board(uid)
    thread.join(10)

    assert answers == [{"wake_reason": seatkit.WAIT_INTERRUPTED}]


def test_a_wait_superseded_after_it_woke_keeps_the_change_for_the_next(
    client: TestClient, game: str, wired: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = advisor_uid(game)
    seats = seats_for(game)
    server = build_server(seats)
    wait(server, uid)
    add_card(client, game, "Forest", "alice", "battlefield")
    with monkeypatch.context() as late:
        read = seatkit.available_actions

        def superseded(seat, state):
            seats.begin_wait(seats.seat_for(uid))
            return read(seat, state)

        late.setattr(seatkit, "available_actions", superseded)
        assert wait(server, uid) == {"wake_reason": seatkit.WAIT_INTERRUPTED}

    later = wait(server, uid)

    assert [card["name"] for card in later["battlefield_changed"]] == ["Forest"]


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
