"""The review agent's record says which cards each player could see, and when that changed."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from conftest import add_card
from fastapi.testclient import TestClient
from magic_cards_model.models import Zone

from magic_cards_model_api import audit, session_review
from magic_cards_model_api.sim import gamelog
from magic_cards_model_api.sim.claude import ClaudeMatchManager
from magic_cards_model_api.store import store


@pytest.fixture
def finished(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict]:
    monkeypatch.setenv("SEAT_MCP_TOKEN", "seat-test-token")
    created = client.post(
        "/api/games", json={"players": [{"username": "alice"}, {"username": "bob"}]}
    ).json()
    game_id = created["game_id"]
    add_card(client, game_id, "Forest", "alice", "hand")
    add_card(client, game_id, "Forest", "alice", "hand")
    add_card(client, game_id, "Shock", "bob", "hand")
    add_card(client, game_id, "Witch Enchanter // Witch-Blessed Meadow", "bob", "battlefield")
    add_card(client, game_id, "Island", "bob", "library")
    add_card(client, game_id, "Lightning Bolt", "alice", "exile", face_up=False)

    game = store.get(game_id)
    game.look(game.player("bob").hand[0], "alice")
    game.look(next(c for c in game.shared_zones[Zone.EXILE]), "bob")
    store.replace(game_id, game)
    audit.record(game_id, "report_problem", player="alice", text="looked")
    audit.record(game_id, "report_problem", player="alice", text="nothing changed")
    add_card(client, game_id, "Mountain", "alice", "hand")
    client.post(
        f"/api/games/{game_id}/actions/concede",
        json={"player": "bob"},
        params={"key": created["admin_key"]},
    ).raise_for_status()
    yield created
    store.delete(game_id)


def _after(text: str, marker: str) -> list[str]:
    """The lines a row printed below its own, up to the next row or turn header."""
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if marker in line) + 1
    rest = lines[start:]
    end = next((i for i, line in enumerate(rest) if line.startswith(("#", "=="))), len(rest))
    return [line.strip() for line in rest[:end]]


def test_the_record_says_what_each_player_saw_and_when_it_changed(finished: dict) -> None:
    text = session_review.record_text(finished["game_id"])
    seen = [line.strip() for line in text.splitlines() if " sees: " in line]
    alice = [line for line in seen if line.startswith("alice sees: ")]
    bob = [line for line in seen if line.startswith("bob sees: ")]

    assert "alice sees: own hand: Forest x2" in alice
    assert "bob sees: own hand: Shock" in bob
    assert not any("own hand" in line and "Shock" in line for line in alice)
    assert not any("own hand" in line and "Forest" in line for line in bob)
    assert "alice sees: known in bob's hand: Shock" in alice
    assert "bob sees: face-down: Lightning Bolt (exile, alice's)" in bob
    assert "alice sees: face-down: unknown card (exile, alice's)" in alice
    assert not any("Lightning Bolt" in line for line in alice)
    public = [line for line in text.splitlines() if "public: " in line]
    assert not any("Island" in line for line in seen + public)
    assert "   public: battlefield bob: Witch Enchanter 2/2" in public

    assert "alice sees: known in bob's hand: Shock" in _after(text, "report: looked")
    quiet = text.split("report: nothing changed")[1].split("\n#")[0]
    assert "sees:" not in quiet
    drawn = _after(text, 'add_card "Mountain"')
    assert drawn == ["alice sees: own hand: Forest x2, Mountain"]


def test_a_game_without_recorded_states_reads_as_before(
    finished: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    game_id = finished["game_id"]
    monkeypatch.setattr(type(store), "record_states_for_seqs", lambda *_: iter(()))
    rows, _, names = ClaudeMatchManager._read_ledger(game_id)
    flt = gamelog.LogFilter(kinds="all", board="changes")
    lines = "\n".join(line.text for line in gamelog.project(rows, names, flt))

    text = session_review.record_text(game_id)

    assert text.endswith("\n\n" + lines) and "sees:" not in text
