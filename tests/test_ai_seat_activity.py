"""What `AiSeatRegistry.status` restates about a session seat."""

from __future__ import annotations

from types import SimpleNamespace

from magic_cards_model_api import ai_seat
from magic_cards_model_api import store as store_module


def test_a_seat_another_player_is_deciding_for_is_not_stalled(monkeypatch):
    """CR 723.5: while the human makes the AI seat's decisions (Emrakul, the
    Promised End), the seat has nothing to play - its agent sitting idle is
    the right thing, and the panel must not paint it `stalled`."""
    stalled = {"state": "stalled", "game_id": "g", "player": "claude", "reason": "quiet"}
    registry = ai_seat.AiSeatRegistry()
    monkeypatch.setattr(registry, "_session", lambda uid: SimpleNamespace(status=lambda u: stalled))

    class ControlledGame:
        class turn:
            player_control = {"claude": "you"}

    # On the class, never the shared instance: undoing an instance patch leaves
    # a bound copy of the real method behind, shadowing every later class patch.
    monkeypatch.setattr(type(store_module.store), "get", lambda self, game_id: ControlledGame())
    status = registry.status("u")
    assert status["state"] == "idle", status
    assert "you is making claude's decisions this turn (CR 723.5)" in status["reason"]
