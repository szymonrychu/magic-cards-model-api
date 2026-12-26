"""The practice opponent: `BaselineSeat` (no model) in a lobby game.

The lobby marks the second seat as an agent, and the api refuses an agent's actions until it has
declared a plan for the turn (`records.require_plan`), which the baseline policy never does.

usage: python -m scripts.play.opponent BASE_URL GAME_ID PLAYER UID
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass
from typing import Any

from magic_cards_model_api.api_client import HttpSeatApiClient
from magic_cards_model_api.baseline_seat import BaselineSeat, Move

from .server import RUN

PLAN = {
    "my_role": "scripted practice opponent",
    "plan": "land drop, the most expensive spell I can pay for, attack when safe",
    "prediction": {"expecting": "anything", "because": "a scripted opponent reads nothing"},
}


@dataclass
class PracticeSeat(BaselineSeat):
    planned: tuple[Any, ...] | None = None

    def step(self, state: dict[str, Any] | None = None) -> Move | None:
        if state is None:
            state = self.client.game_state(self.game_id, self.uid)
        if state.get("active_player") == self.player and not state.get("pregame"):
            me = next(p for p in state["players"] if p["username"] == self.player)
            turn = (state.get("turn_number"), me.get("own_turns_taken"))
            if turn != self.planned:
                body = {"player": self.player, "uid": self.uid, **PLAN}
                answer = self.client.act(self.game_id, "plan", body, self.uid)
                if answer.get("allowed") is not False:
                    self.planned = turn
        return super().step(state)


def main(argv: list[str]) -> None:
    try:
        _play(argv)
    finally:
        (RUN / "opponent.pid").unlink(missing_ok=True)


def _play(argv: list[str]) -> None:
    base, game_id, player, uid = argv
    seat = PracticeSeat(client=HttpSeatApiClient(base), game_id=game_id, player=player, uid=uid)
    while True:
        try:
            state = seat.client.game_state(game_id, uid)
            if state.get("winner") or state.get("drawn"):
                return
            move = seat.step(state)
        except Exception as exc:  # keep playing through one failed read
            print("error:", repr(exc)[:300], flush=True)
            time.sleep(2)
            continue
        if move:
            print(move.path, "ok" if seat.advanced else "NOT ADVANCED", flush=True)
        time.sleep(0.3 if move else 1.5)


if __name__ == "__main__":
    main(sys.argv[1:])
