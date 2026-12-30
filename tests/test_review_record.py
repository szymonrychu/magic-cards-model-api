"""The review agent's record says which cards each player could see, and when that changed."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from conftest import add_card
from fastapi.testclient import TestClient
from magic_cards_model.models import Zone

from magic_cards_model_api import audit, review_zones, session_review
from magic_cards_model_api.sim import gamelog
from magic_cards_model_api.sim.claude import ClaudeMatchManager
from magic_cards_model_api.store import store


@pytest.fixture
def finished(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict]:
    monkeypatch.setenv("SEAT_MCP_TOKEN", "seat-test-token")
    created = client.post(
        "/api/games", json={"players": [{"username": name} for name in ("alice", "bob", "carol")]}
    ).json()
    game_id = created["game_id"]
    add_card(client, game_id, "Forest", "alice", "hand")
    add_card(client, game_id, "Forest", "alice", "hand")
    add_card(client, game_id, "Shock", "bob", "hand")
    add_card(client, game_id, "Witch Enchanter // Witch-Blessed Meadow", "bob", "battlefield")
    add_card(client, game_id, "Island", "bob", "library")
    add_card(client, game_id, "Grizzly Bears", "bob", "battlefield", face_up=False)
    add_card(client, game_id, "Lightning Bolt", "alice", "exile", face_up=False)

    game = store.get(game_id)
    game.look(game.player("bob").hand[0], "alice")
    game.look(next(c for c in game.shared_zones[Zone.EXILE]), "bob")
    store.replace(game_id, game)
    audit.record(game_id, "report_problem", player="alice", text="looked")
    audit.record(game_id, "report_problem", player="alice", text="nothing changed")
    add_card(client, game_id, "Mountain", "alice", "hand")
    game = store.get(game_id)
    game.turn.turn_number += 1
    game.turn.player_control["bob"] = "alice"
    store.replace(game_id, game)
    audit.record(game_id, "report_problem", player="alice", text="control")
    _bounce_a_target(client, game_id)
    for player in ("bob", "carol"):
        client.post(
            f"/api/games/{game_id}/actions/concede",
            json={"player": player},
            params={"key": created["admin_key"]},
        ).raise_for_status()
    yield created
    store.delete(game_id)


def _bounce_a_target(client: TestClient, game_id: str) -> None:
    """Giant Growth on the stack, its target back in bob's hand: a name the table may not read."""
    lions = add_card(client, game_id, "Savannah Lions", "bob", "battlefield")["added"]["card_id"]
    forest = add_card(client, game_id, "Forest", "alice", "battlefield")["added"]["card_id"]
    growth = add_card(client, game_id, "Giant Growth", "alice", "hand")["added"]["card_id"]
    cast = client.post(
        f"/api/games/{game_id}/actions/cast",
        json={
            "player": "alice",
            "card_id": growth,
            "targets": [lions],
            "mana_sources": [forest],
        },
    )
    assert cast.json()["allowed"] is True, cast.json()
    client.post(
        f"/api/games/{game_id}/cards/{lions}/move", json={"to_zone": "hand", "player": "bob"}
    ).raise_for_status()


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
    #: once she controls bob, she sees what he sees (CR 723.4)
    before = [line.strip() for line in text.split("report: control")[0].splitlines()]
    hers = [line for line in before if line.startswith("alice sees: ")]
    assert not any("Lightning Bolt" in line or "Grizzly Bears" in line for line in hers)
    public = [line for line in text.splitlines() if "public: " in line]
    assert not any("Island" in line for line in seen + public)
    assert "   public: battlefield bob: Witch Enchanter 2/2, face-down card 2/2" in public
    assert "bob sees: face-down: Grizzly Bears (battlefield, bob's)" in bob
    assert not any("Grizzly Bears" in line for line in public)
    assert not any("public: exile" in line for line in public)
    assert "   public: stack, top first: Giant Growth (alice) -> a hidden card" in public

    turn = _after(text, "report: control")
    assert "alice sees: own hand: Forest x2, Mountain" in turn
    assert "carol sees: own hand: none" in turn
    assert "alice sees: bob's hand (under your control): Shock" in turn
    assert not any(line.startswith("carol sees: ") and "Shock" in line for line in seen)
    assert not any(line.startswith("bob sees: alice's hand") for line in seen)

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


def test_a_failure_building_the_zones_still_gives_the_log(
    finished: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_view: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(review_zones, "zones", broken)

    text = session_review.record_text(finished["game_id"])

    assert 'add_card "Mountain"' in text and "sees:" not in text
