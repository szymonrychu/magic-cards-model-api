"""Defects of the first simulator match: what the log tells after the end, a pass that raised the
opponent's decision, a stale wake reason, a keep that read as a failure."""

from __future__ import annotations

from typing import Any

from magic_cards_model.models import Zone
from sim_claude_kit import GREEN, RED, _end_game, _game_id, _manager, _start, fake_registry

from magic_cards_model_api import audit, opening, seatkit, visibility
from magic_cards_model_api.store import store

__all__ = ["fake_registry"]


def _live_match(manager) -> tuple[str, str]:
    match_id = _start(manager, RED, GREEN, on_the_play="me", seed=1)["match_id"]
    return match_id, _game_id(manager, match_id)


def _log(manager, match_id: str) -> str:
    return manager.log(match_id)["lines"]


def test_after_the_end_the_log_tells_plans_reports_and_refused_moves(fake_registry):
    manager = _manager()
    match_id, game_id = _live_match(manager)
    audit.record(
        game_id,
        audit.PLAN_ACTION,
        player="rival",
        plan="hold-the-bolt",
        my_role="control",
        prediction={"expecting": "a-land-drop", "because": "curve"},
    )
    audit.record(game_id, "report_problem", player="rival", text="engine-oddity")
    audit.record(
        game_id, "cast", player="rival", card="Nope", allowed=False, reason="nothing-to-pay"
    )
    hidden = ("hold-the-bolt", "a-land-drop", "engine-oddity", "Nope", "nothing-to-pay")

    live = _log(manager, match_id)
    assert not any(secret in live for secret in hidden), live

    _end_game(game_id, "opponent")
    manager.reap()
    after = _log(manager, match_id)
    assert all(secret in after for secret in hidden), after
    assert "REFUSED: nothing-to-pay" in after


def test_a_card_that_left_the_game_keeps_its_name_in_the_final_log(fake_registry):
    manager = _manager()
    match_id, game_id = _live_match(manager)
    game = store.get(game_id)
    card = game.player("rival").library.pop(0)
    card.move_to(Zone.EXILE)
    game.shared_zones.setdefault(Zone.EXILE, []).append(card)
    store.replace(game_id, game)
    audit.record(game_id, "play_land", player="rival", card=str(card.id), allowed=True)
    row = store.records(game_id)[-1]["payload"]
    assert "card_names" not in visibility.redact_blind_log_entry(row, "caller")

    _end_game(game_id, "opponent")  # CR 800.4a: the loser's cards leave the game
    manager.reap()

    assert f'land "{card.name}"' in _log(manager, match_id)


class _Seat:
    """alice's seat; `boards` are handed out in order, the last one for good."""

    advise = False
    uid = "alice-uid"
    player = "alice"
    last_seq = 0
    last_state_status = None

    def __init__(self, *boards: dict[str, Any]) -> None:
        self.boards = list(boards)
        self._wake_signatures: dict[str, Any] = {}

    def fetch_state(self) -> dict[str, Any]:
        return self.boards.pop(0) if len(self.boards) > 1 else self.boards[0]

    def recent_log(self) -> list[Any]:
        return []

    def send_expected_seq_once(self, _seq: int) -> None:
        pass


def test_pass_until_does_not_claim_the_opponents_decision(monkeypatch):
    asked = {"player": "bob", "kind": "choose_cards", "prompt": "bob is deciding"}
    mine = {"priority_holder": "alice", "step": "upkeep", "active_player": "bob"}
    theirs = {**mine, "pending_decision": asked}
    paused = {"allowed": None, "paused": True, "pending_decision": asked}
    seat = _Seat(mine)

    def the_pass(*_a: Any, **_k: Any) -> tuple[Any, None]:
        seat.boards = [theirs]
        return paused, None

    monkeypatch.setattr(seatkit, "_call_watching_for_self_decision", the_pass)
    monkeypatch.setattr(seatkit, "available_actions", lambda *_a: {})

    answer = seatkit.pass_until(seat, until_step="end", stop_on_stack=False)

    assert answer["finished"] is False
    assert "only you" not in answer["stopped_because"]


def test_the_wake_reason_names_the_question_open_now(monkeypatch):
    earlier = {"player": "alice", "prompt": "order your triggered abilities"}
    now = {"priority_holder": None, "pending_decision": {"player": "alice", "prompt": "choose"}}
    monkeypatch.setattr(
        seatkit, "_call_watching_for_self_decision", lambda *a, **k: ({"allowed": True}, earlier)
    )

    answer = seatkit.run_action(_Seat({}, now), dict, include_actions=False)

    assert answer["wake_reason"].endswith("choose - answer it with decide() now")


def test_an_accepted_keep_answers_declared(fake_registry):
    manager = _manager()
    match_id, game_id = _live_match(manager)
    with store.locked(game_id) as game:
        answer = opening.declare_mulligan(game_id, game, "caller", take=False)
    assert answer["declared"] is True
    manager.cancel(match_id)


def test_the_log_tail_leaves_out_a_row_still_being_written():
    rows = [{"seq": 4, "action": "cast"}, {"seq": 5, "action": audit.UNRECORDED_ACTION}]

    class Response:
        status_code = 200

        def json(self) -> dict[str, Any]:
            return {"log": rows, "last_seq": 5}

    seat = seatkit.Seat.__new__(seatkit.Seat)
    seat.uid, seat.last_seq = "alice-uid", 0
    seat.http = type("Http", (), {"get": lambda *a, **k: Response()})()
    seat.game_id = lambda: "game"

    tail = seat.recent_log()

    assert [entry["action"] for entry in tail["entries"]] == ["cast"]
    assert tail["last_seq"] == seat.last_seq == 4  # read it again once it is written
