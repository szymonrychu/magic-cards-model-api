"""A simulator match that counts for scores takes the opponent's look back; others do not."""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from sim_claude_kit import (
    GREEN,
    RED,
    Clock,
    _end_game,
    _game_id,
    _manager,
    _start,
)
from sim_claude_kit import fake_registry as fixture_registry

from magic_cards_model_api import seat_brief, session_seats
from magic_cards_model_api.app import record_reflection
from magic_cards_model_api.seat_mcp import post_reflection_note
from magic_cards_model_api.store import store

fake_registry = fixture_registry
ANSWERS = {
    "decided": "speed",
    "worst_decision": "kept a slow hand",
    "surprised": "the burn",
    "differently": "mulligan",
}


def _over(counts: bool, clock: Clock):
    manager = _manager(clock)
    match_id = _start(manager, RED, GREEN, seed=1, counts_for_scores=counts)["match_id"]
    game_id = _game_id(manager, match_id)
    uid = next(uid for uid, player in store.seat_uids(game_id).items() if player == "rival")
    brief = seat_brief.build(uid, game_id, "rival")
    assert ("post_reflection" in brief) is counts
    _end_game(game_id, "me")
    return manager, match_id, game_id, uid


@pytest.mark.usefixtures("fake_registry")
def test_a_marked_match_stores_the_four_answers_before_it_is_cleaned_up() -> None:
    manager, match_id, game_id, uid = _over(True, Clock())
    manager.reap()
    assert manager.status(match_id)["status"] == "running"

    assert post_reflection_note(uid, {**ANSWERS, "surprised": " "}).startswith("refused")
    assert post_reflection_note(uid, ANSWERS) == "filed"

    (detail,) = [
        row["payload"]["detail"]
        for row in store.records(game_id)
        if row["payload"].get("action") == "game_reflection"
    ]
    assert detail == {"player": "rival", **ANSWERS}
    manager.reap()
    assert manager.status(match_id)["status"] == "done"
    manager.flush_persist()
    assert store.get_sim_claude_match(match_id)["counts_for_scores"] is True


@pytest.mark.usefixtures("fake_registry")
def test_an_unmarked_match_refuses_the_look_back() -> None:
    manager, match_id, game_id, uid = _over(False, Clock())

    assert post_reflection_note(uid, ANSWERS).startswith("refused")
    with pytest.raises(HTTPException, match="does not count"):
        record_reflection(game_id, "rival", uid, text="free")
    assert not [
        r for r in store.records(game_id) if r["payload"].get("action") == "game_reflection"
    ]
    manager.reap()
    assert manager.status(match_id)["status"] == "done"


@pytest.mark.usefixtures("fake_registry")
def test_a_marked_match_stops_waiting_for_the_look_back_after_three_minutes() -> None:
    clock = Clock()
    manager, match_id, _, _ = _over(True, clock)
    manager.reap()
    clock.now += 181
    manager.reap()
    assert manager.status(match_id)["status"] == "done"


def test_a_released_seat_is_not_waited_for(fake_registry) -> None:
    manager, match_id, _, uid = _over(True, Clock())
    fake_registry.released.add(uid)
    manager.reap()
    assert manager.status(match_id)["status"] == "done"


@pytest.mark.usefixtures("fake_registry")
def test_the_result_is_stored_while_waiting_and_a_cancel_finishes_done() -> None:
    manager, match_id, _, _ = _over(True, Clock())
    manager.reap()
    manager.flush_persist()
    row = store.get_sim_claude_match(match_id)
    assert row["status"] == "running" and row["result"]["winner"] == "opponent"
    assert manager.status(match_id)["to_move"] is None

    assert manager.cancel(match_id)["status"] == "done"


@pytest.mark.usefixtures("fake_registry")
def test_a_failing_note_read_does_not_keep_the_match_open(monkeypatch) -> None:
    def broken(game_id: str, player: str) -> bool:
        raise RuntimeError("store down")

    monkeypatch.setattr(session_seats, "note_pending", broken)
    clock = Clock()
    manager, match_id, _, _ = _over(True, clock)
    manager.reap()
    clock.now += 181
    manager.reap()
    assert manager.status(match_id)["status"] == "done"
