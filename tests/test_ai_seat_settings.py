"""The AI seat routes dispatch with the settings the game recorded."""

from __future__ import annotations

from fastapi.testclient import TestClient

from magic_cards_model_api import ai_seat
from magic_cards_model_api.agent_settings import AgentSettings

# 52 Mountain/Forest (unlimited, basic) + 4 Grizzly Bears + 4 Lightning Bolt =
# 60, legal under CR 100.2a's four-copy limit - same shape `test_decks_api.py`
# already uses, kept local here to stay self-contained.
LEGAL_DECK = "52 Mountain\n4 Grizzly Bears\n4 Lightning Bolt"
LEGAL_DECK_B = "52 Forest\n4 Grizzly Bears\n4 Lightning Bolt"


def test_api_service_url_reads_env_with_an_in_cluster_default(monkeypatch) -> None:
    monkeypatch.delenv("API_SERVICE_URL", raising=False)
    assert ai_seat.api_service_url() == "http://mtg-stack.mtg-engine.svc.cluster.local:8000"
    monkeypatch.setenv("API_SERVICE_URL", "http://configured-service:9000")
    assert ai_seat.api_service_url() == "http://configured-service:9000"


def test_resolving_a_seat_uses_the_stored_settings_and_the_default_without_a_record(
    client: TestClient,
) -> None:
    """T-156 (2026-11-12) reversed the 2026-09-19 rule: `ai_seat_api._resolve`
    dispatches an AI seat with the settings the game recorded for it (a lobby
    seat may name its own model and effort and a restart must keep them), and
    with the current deployment default only for a seat with no record."""
    from magic_cards_model_api.ai_seat_api import StartAiSeat, _resolve
    from magic_cards_model_api.store import store

    response = client.post(
        "/api/lobby/games",
        json={
            "players": [
                {"username": "alice", "decklist_text": LEGAL_DECK},
                {"username": "bob", "decklist_text": LEGAL_DECK_B, "ai": True},
            ]
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    game_id, bot_uid = body["game_id"], body["seat_uids"]["bob"]

    store.register_agent_settings(game_id, {"bob": AgentSettings(model="opus", effort="max")})
    _uid, _role, player, agent = _resolve(game_id, StartAiSeat(uid=bot_uid))
    assert player == "bob"
    assert (agent.model, agent.effort) == ("opus", "max")

    store.register_agent_settings(game_id, {})
    _uid, _role, _player, agent = _resolve(game_id, StartAiSeat(uid=bot_uid))
    assert agent.model == "claude-sonnet-5"
    assert agent.effort == "high"


def test_resolving_a_buddy_also_uses_the_current_default_not_the_stored_one(
    client: TestClient,
) -> None:
    from magic_cards_model_api.ai_seat import ROLE_ADVISOR
    from magic_cards_model_api.ai_seat_api import StartAiSeat, _resolve
    from magic_cards_model_api.store import store

    response = client.post(
        "/api/lobby/games",
        json={
            "players": [
                {"username": "alice", "decklist_text": LEGAL_DECK, "buddy": True},
                {"username": "bob", "decklist_text": LEGAL_DECK_B, "ai": True},
            ]
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    game_id, advisor_uid = body["game_id"], body["advisor_uids"]["alice"]

    # An old advisor entry, the way it would have looked before 2026-09-19.
    from dataclasses import replace

    old_advisor = store.advisor_uids(game_id)[advisor_uid]
    store.register_advisors(
        game_id,
        {advisor_uid: replace(old_advisor, agent=AgentSettings(model="opus", effort="max"))},
    )

    _uid, role, player, agent = _resolve(game_id, StartAiSeat(advisor_uid=advisor_uid))
    assert role == ROLE_ADVISOR
    assert player == "alice"
    assert agent.model == "claude-opus-5"
    assert agent.effort == "high"
