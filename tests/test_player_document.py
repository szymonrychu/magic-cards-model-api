"""The game document of an AI player: its own view, no names, no keys."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from magic_cards_model_api import audit, player_document, visibility
from magic_cards_model_api.seat_thoughts import extract
from magic_cards_model_api.sim.redact import REDACTED
from magic_cards_model_api.store import store

PLAYERS = ("Zelda", "Morgan")  # both AI


def _thought(text: str, tool: str | None = "play_land") -> dict[str, Any]:
    now = datetime.now(UTC).isoformat()
    return {"time": now, "thinking": text, "tool": tool and {"id": "c", "name": tool, "time": now}}


def _event(text: str) -> dict[str, Any]:
    return {"type": "agent.thinking", "time": None, "turn_id": "t", "text": text}


def _game(client: TestClient, thinking: str) -> dict[str, Any]:
    """Zelda plays a land after `thinking`, Morgan concedes."""
    info = client.post(
        "/api/games",
        json={
            "players": [{"username": name, "is_agent": True} for name in PLAYERS],
            "active_player": "Zelda",
        },
    ).json()
    game_id = info["game_id"]
    plan = {
        "board_read": "empty",
        "my_role": "beatdown",
        "plan": "play a land",
        "prediction": {"expecting": "nothing", "because": "no cards", "confidence": "high"},
    }
    body = {"player": "Zelda", "uid": info["seat_uids"]["Zelda"], **plan}
    assert client.post(f"/api/games/{game_id}/plan", json=body).status_code == 200
    client.post(
        f"/api/games/{game_id}/cards",
        json={"card": "Mountain", "player": "Zelda", "zone": "hand"},
    )
    store.save_seat_thoughts(game_id, "Zelda", "s1", [_thought(thinking)])
    store.save_seat_thoughts(game_id, "Morgan", "s2", [_thought("MORGAN-THOUGHT", None)])
    for path, player, why in (
        ("play-land", "Zelda", "land first, Morgan has no blockers"),
        ("concede", "Morgan", "MORGAN-REASON"),
    ):
        body = {"player": player, "reasoning": why}
        if path == "play-land":
            body["card"] = "Mountain"
        response = client.post(f"/api/games/{game_id}/actions/{path}", json=body)
        assert response.status_code == 200, response.text
    store.save_seat_thoughts(game_id, "Zelda", "s3", [_thought("z" * 2000, None)])
    return info


def test_a_document_is_the_players_own_view_without_names(client: TestClient) -> None:
    info = _game(client, "zelda holds the ground; MORGAN is stuck\n## not a heading")
    game_id = info["game_id"]
    for name in PLAYERS:
        audit.record(
            game_id,
            audit.REFLECTION_ACTION,
            player=name,
            decided=f"{name}-DECIDED",
            worst_decision="none",
            surprised="Morgan gave up",
            differently="nothing",
        )
        audit.record(
            game_id,
            audit.AI_REVIEW_ACTION,
            player=name,
            text=f"{name}-REVIEW",
            turning_points={name: [{"turn": 1, "action": "land", "why": f"{name}-POINT"}]},
        )

    text = player_document.build(game_id, "Zelda")

    assert text is not None
    assert "Kind: game against an AI player" in text and "Result: won" in text
    assert "(seat-1.md)" in text  # Morgan sorts first
    assert player_document.path(game_id, "Zelda") == f"games/{game_id}/seat-2.md"
    assert "why: land first, opponent has no blockers\n  > me holds the ground" in text
    assert "> ## not a heading" in text
    for own in ("me-DECIDED", "me-REVIEW", "me-POINT", "What surprised me"):
        assert own in text
    for other in (
        "zelda",
        "morgan",
        "MORGAN-REASON",
        "-THOUGHT",
        "opponent-DECIDED",
        "opponent-REVIEW",
    ):
        assert other.casefold() not in text.casefold(), other
    assert "z" * (player_document.THINKING_MAX - 3) + "..." in text
    assert "z" * (player_document.THINKING_MAX - 2) not in text


@pytest.mark.parametrize("where", ["thinking", "reasoning", "look back"])
def test_a_document_with_a_key_is_refused(client: TestClient, where: str) -> None:
    info = _game(client, "nothing of note")
    game_id, key = info["game_id"], info["seat_uids"]["Morgan"]
    if where == "thinking":
        store.save_seat_thoughts(game_id, "Zelda", "s4", [_thought(f"the key is {key}")])
    elif where == "reasoning":
        audit.record(game_id, "decide", reasoning=f"{key}", player="Zelda")
    else:
        audit.record(game_id, audit.REFLECTION_ACTION, player="Zelda", text=f"key {key}")

    with pytest.raises(player_document.Refused) as refused:
        player_document.build(game_id, "Zelda")

    assert key not in str(refused.value)


def test_a_simulator_match_is_kept_only_when_it_counts_for_scores(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    game_id = _game(client, "nothing of note")["game_id"]
    archived = dataclasses.replace(store.archived(game_id), owner_user_id=visibility.SIM_OWNER)
    monkeypatch.setattr(store, "archived", lambda _: archived)

    assert player_document.build(game_id, "Zelda") is None
    monkeypatch.setattr(visibility, "SCORED_GAMES", {game_id})
    assert "simulator match that counts" in (player_document.build(game_id, "Zelda") or "")


def test_no_document_while_the_game_runs(client: TestClient) -> None:
    info = client.post(
        "/api/games", json={"players": [{"username": n, "is_agent": True} for n in PLAYERS]}
    ).json()

    with pytest.raises(player_document.StillRunning):
        player_document.build(info["game_id"], "Zelda")
    client.delete(f"/api/games/{info['game_id']}", params={"key": info["admin_key"]})


def test_the_other_seats_refused_moves_and_reports_are_left_out(client: TestClient) -> None:
    game_id = _game(client, "nothing of note")["game_id"]
    audit.record(game_id, "cast", player="Morgan", card="SECRET-CARD", allowed=False)
    audit.record(game_id, audit.PROBLEM_ACTION, player="Morgan", text="SECRET-REPORT")

    assert "SECRET" not in (player_document.build(game_id, "Zelda") or "")


def test_the_ascii_form_of_a_name_is_removed(client: TestClient) -> None:
    players = ("Zelda", "Micha\u0142")
    info = client.post(
        "/api/games", json={"players": [{"username": n, "is_agent": True} for n in players]}
    ).json()
    game_id = info["game_id"]
    body = {"player": players[1], "reasoning": "enough"}
    assert client.post(f"/api/games/{game_id}/actions/concede", json=body).status_code == 200

    text = player_document.build(game_id, "Zelda") or ""

    assert "opponent concede" in text and "Micha" not in text


def test_bearer_needs_a_token_after_it(client: TestClient) -> None:
    game_id = _game(client, "Ring-bearer attacking, the bearer survives")["game_id"]
    assert "Ring-bearer attacking" in (player_document.build(game_id, "Zelda") or "")
    token = "Bearer placeholder-0000"
    assert extract([_event(token)], [])[0]["thinking"] == f"Bearer {REDACTED}"
    store.save_seat_thoughts(game_id, "Zelda", "s5", [_thought(token)])
    with pytest.raises(player_document.Refused):
        player_document.build(game_id, "Zelda")


def test_a_card_is_named_only_when_the_player_saw_it(client: TestClient) -> None:
    info = _game(client, "nothing of note")
    game_id = info["game_id"]

    def add(player: str, card: str, zone: str) -> str:
        body = {"card": card, "player": player, "zone": zone}
        assert client.post(f"/api/games/{game_id}/cards", json=body).status_code == 200
        hand = store.archived(game_id).game.players
        owner = next(p for p in hand if p.username == player)
        return str(getattr(owner, zone)[-1].id)

    held = add("Morgan", "Island", "hand")
    audit.record(game_id, "reveal_nothing", player="Morgan", card=held)
    text = player_document.build(game_id, "Zelda") or ""
    assert "Island" not in text and '"card"' in text

    # Recorded in every game, for the reader whose cards left it; no seat reads the map itself.
    mine = add("Zelda", "Swamp", "graveyard")
    audit.record(game_id, "discard", player="Zelda", card=mine)
    row = store.records(game_id)[-1]["payload"]
    assert row["card_names"] == {mine: "Swamp"}
    assert "card_names" not in visibility.redact_log_entry(row, "Morgan")
    assert 'discard "Swamp"' in (player_document.build(game_id, "Zelda") or "")
    seat = {"uid": info["seat_uids"]["Morgan"]}
    assert "card_names" not in client.get(f"/api/games/{game_id}/review", params=seat).text
