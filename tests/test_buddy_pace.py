"""The buddy must not slow its human down: its own advice is no board move, a bare
step or priority change wakes nobody, and a turn's later waits carry only changes."""

from __future__ import annotations

import json
from contextvars import copy_context

import httpx
import pytest
from conftest import add_card, force_turn_position
from fastapi.testclient import TestClient
from magic_cards_model.machines import Step
from test_advise_mode import (
    advisor_uid,
    mcp_server,
    stock_a_bolt,
    tool_text,
)

from magic_cards_model_api import audit, records, seatkit
from magic_cards_model_api.main import app


@pytest.fixture()
def wired(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(httpx, "Client", lambda *a, **k: TestClient(app))


def wait(server, uid: str) -> dict:
    return json.loads(tool_text(server, "wait_for_priority", {"player_uid": uid}))


def test_an_advice_row_does_not_make_the_humans_board_stale(client: TestClient, game: str) -> None:
    add_card(client, game, "Mountain", "alice", "battlefield")
    seen = audit.last_seq(game)
    audit.record(game, audit.ADVICE_ACTION, player="alice", reasoning="hold")

    # Its own context: outside a request the call's ContextVar would outlive this test.
    copy_context().run(records.require_current_board, game, "pass_priority", seen, player="alice")


def test_an_advisor_is_not_woken_by_a_bare_step_change(
    client: TestClient, game: str, wired: None
) -> None:
    uid = advisor_uid(game)
    server = mcp_server(game)
    force_turn_position(game, Step.UPKEEP, "alice")
    wait(server, uid)

    force_turn_position(game, Step.DRAW, "alice")

    assert wait(server, uid)["wake_reason"] == seatkit.NOTHING_NEW_YET


def test_an_advisor_is_woken_for_its_humans_main_phase(
    client: TestClient, game: str, wired: None
) -> None:
    uid = advisor_uid(game)
    server = mcp_server(game)
    force_turn_position(game, Step.DRAW, "alice")
    wait(server, uid)

    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")

    assert wait(server, uid)["wake_reason"] != seatkit.NOTHING_NEW_YET


def test_a_later_wait_in_the_same_turn_carries_only_what_changed(
    client: TestClient, game: str, wired: None
) -> None:
    uid = advisor_uid(game)
    server = mcp_server(game)
    stock_a_bolt(client, game)
    add_card(client, game, "Island", "bob", "hand")
    first = wait(server, uid)
    add_card(client, game, "Forest", "alice", "battlefield")

    later = wait(server, uid)

    assert first["board_form"] == "full" and "battlefield" in first
    assert later["board_form"] == "changes"
    assert [card["name"] for card in later["battlefield_changed"]] == ["Forest"]
    assert "battlefield" not in later and "graveyards" not in later
    assert "stack" in later and "hands" in later and "available_actions" in later
    assert "Island" not in json.dumps(later), "the opponent's hand reached the advisor"
