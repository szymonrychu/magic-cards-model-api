"""`ai_seat.py`: the registry's two modes and the lobby routes over it."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from magic_cards_model_api import ai_seat, seat_cli
from magic_cards_model_api.agent_settings import AgentSettings

AGENT = AgentSettings(model="claude-opus-5-5", effort="low")


def test_ai_seat_status_before_start_is_not_started(client: TestClient) -> None:
    response = client.get("/api/lobby/games/no-such-game/ai-seat/status", params={"uid": "nobody"})
    assert response.status_code == 200
    assert response.json()["state"] == "not_started"


def test_ai_seat_start_refuses_an_unknown_uid(client: TestClient, game: str) -> None:
    response = client.post(f"/api/lobby/games/{game}/ai-seat/start", json={"uid": "not-a-real-uid"})
    assert response.status_code == 404


def test_the_old_ui_prefixed_ai_seat_routes_are_gone(client: TestClient, game: str) -> None:
    """2b's T8 moved `ai_seat_api.py`'s router off `/api/ui` onto
    `/api/lobby` - proves the move happened rather than the routes being
    merely duplicated at the new path. The same T5 precedent
    (`test_the_old_ui_prefixed_deck_routes_are_gone`): 404 for a GET, since
    the catch-all static mount at `/` finds no matching file there; 405 for
    a POST, since that mount only serves GET/HEAD."""
    assert (
        client.get(f"/api/ui/games/{game}/ai-seat/status", params={"uid": "nobody"}).status_code
        == 404
    )
    assert (
        client.post(f"/api/ui/games/{game}/ai-seat/start", json={"uid": "nobody"}).status_code
        == 405
    )
    assert (
        client.post(f"/api/ui/games/{game}/ai-seat/stop", json={"uid": "nobody"}).status_code == 405
    )


def test_off_mode_answers_a_fallback_that_stays_pollable(game: str) -> None:
    registry = ai_seat.AiSeatRegistry()
    started = registry.start(uid="u", game_id=game, player="alice", agent=AGENT)
    assert started["mechanism"] == "fallback" and "off" in started["reason"]
    assert registry.status("u") == started
    assert registry.activity("u") == ai_seat.GONE
    registry.release("u")
    assert registry.status("u") is None


def test_an_unknown_mode_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_SEAT_MODE", "kubernetes")
    with pytest.raises(ValueError, match="session, off"):
        ai_seat.ai_seat_mode()


def test_a_seat_another_player_is_deciding_for_is_not_stalled(monkeypatch) -> None:
    """CR 723.5: while the human makes the AI seat's decisions (Emrakul, the Promised
    End), the seat has nothing to play, and the panel must not paint it `stalled`."""
    from magic_cards_model_api import store as store_module

    class ControlledGame:
        class turn:
            player_control: dict[str, Any] = {"claude": "you"}

    monkeypatch.setattr(type(store_module.store), "get", lambda self, game_id: ControlledGame())
    status = ai_seat._not_stalled_while_controlled(
        {"state": "stalled", "game_id": "g", "player": "claude"}
    )
    assert status["state"] == "idle", status
    assert "you is making claude's decisions this turn (CR 723.5)" in status["reason"]


def test_mcp_seat_run_is_the_console_scripts_entry_point() -> None:
    assert callable(seat_cli.run)
