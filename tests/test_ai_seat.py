"""`ai_seat.py` and its routes. Seats that run are Sessions
(`tests/test_session_wiring.py`); here, the answers for a seat that does not."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from magic_cards_model_api import ai_seat
from magic_cards_model_api.agent_settings import AgentSettings


@pytest.fixture(autouse=True)
def fresh_registry(monkeypatch: pytest.MonkeyPatch) -> ai_seat.AiSeatRegistry:
    registry = ai_seat.AiSeatRegistry()
    monkeypatch.setattr(ai_seat, "registry", registry)
    return registry


@pytest.mark.parametrize("mode", [None, "off", "kubernetes", "subprocess"])
def test_any_mode_but_session_leaves_the_seat_off_and_pollable(
    fresh_registry: ai_seat.AiSeatRegistry,
    monkeypatch: pytest.MonkeyPatch,
    game: str,
    mode: str | None,
) -> None:
    if mode is None:
        monkeypatch.delenv("AI_SEAT_MODE", raising=False)
    else:
        monkeypatch.setenv("AI_SEAT_MODE", mode)

    status = fresh_registry.start(
        uid="u-off", game_id=game, player="bob", agent=AgentSettings(model="sonnet")
    )

    assert (status["mechanism"], status["state"]) == ("fallback", "not_started")
    assert fresh_registry.status("u-off") == status
    assert fresh_registry.activity("u-off") == ai_seat.GONE
    assert fresh_registry.why_gone("u-off") == status["reason"]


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
