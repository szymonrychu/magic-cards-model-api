from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from mcp.client import Client
from test_game_agent_settings import create

from magic_cards_model_api import audit, session_scripts
from magic_cards_model_api.sim.claude import SIM_OWNER
from magic_cards_model_api.store import store

GUIDES = Path(__file__).parent / "fixtures" / "guides"
PLAYS = GUIDES / "decks" / "dimir-frog" / "plays"


@pytest.fixture(autouse=True)
def _token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SEAT_MCP_TOKEN", "seat-test-token")


@pytest.fixture(autouse=True)
def _own_games_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """The export reads every game, and the ended games of earlier tests stay in the store."""
    earlier = set(store.ids_since(None))
    ids_since = store.ids_since
    monkeypatch.setattr(
        store, "ids_since", lambda since: [g for g in ids_since(since) if g not in earlier]
    )


def _game(client: TestClient, *, ai: bool = True, over: bool = True) -> dict[str, Any]:
    created = create(client, ai=ai)
    store.register_decklists(
        created["game_id"],
        {"bot": (GUIDES / "decks" / "dimir-frog" / "decklist.txt").read_text()},
    )
    if over:
        conceded = client.post(
            f"/api/games/{created['game_id']}/actions/concede",
            params={"uid": created["seat_uids"]["you"]},
            json={"player": "you"},
        )
        assert conceded.status_code == 200, conceded.text
    return created


def _call(tool: str, **arguments: Any) -> str:
    async def run() -> str:
        async with Client(session_scripts.build_server(GUIDES)) as client:
            return (await client.call_tool(tool, arguments)).content[0].text

    return asyncio.run(run())


def _scripts(**drafts: dict[str, Any]) -> list[dict[str, str]]:
    return [{"name": name, "content": json.dumps(doc)} for name, doc in drafts.items()]


def _check(ticket: str, **drafts: dict[str, Any]) -> dict[str, dict[str, Any]]:
    scripts = _scripts(**drafts)
    answer = json.loads(_call("check_scripts", ticket=ticket, deck="dimir-frog", scripts=scripts))
    return {entry["name"]: entry for entry in answer["scripts"]}


def test_interactive_is_a_lobby_game_with_an_ai_and_a_human_seat(client: TestClient) -> None:
    mixed = _game(client, over=False)["game_id"]
    humans = _game(client, ai=False, over=False)["game_id"]
    ai_only = _game(client, over=False)["game_id"]
    store.register_ai_players(ai_only, ["you", "bot"])

    assert session_scripts.interactive(mixed)
    assert not session_scripts.interactive(humans)
    assert not session_scripts.interactive(ai_only)
    assert not session_scripts.interactive("0" * 32)


def test_a_simulator_game_gets_no_ticket(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    game_id = _game(client)["game_id"]
    monkeypatch.setattr(store, "owner_user_id", lambda _: SIM_OWNER)

    assert session_scripts.ticket_for(game_id) is None
    assert session_scripts.brief(game_id) is None


def test_the_ticket_opens_its_own_finished_game_and_shows_no_uid(client: TestClient) -> None:
    created = _game(client)
    other = _game(client)["game_id"]
    running = _game(client, over=False)["game_id"]
    ticket = session_scripts.ticket_for(created["game_id"])
    assert ticket is not None
    audit.record(
        created["game_id"],
        "report_problem",
        player="bot",
        reasoning=f"my uid is {created['seat_uids']['bot']}",
    )

    record = _call("game_record", ticket=ticket)
    candidates = json.loads(_call("script_candidates", ticket=ticket))

    assert "result:" in record
    seen = record + json.dumps(candidates) + session_scripts.brief(created["game_id"])
    assert not any(uid in seen for uid in created["seat_uids"].values())
    bot = next(entry for entry in candidates["players"] if entry["player"] == "bot")
    assert bot["deck"] == "dimir-frog" and bot["scripts"]
    for refused in (
        ticket.replace(created["game_id"], other),
        session_scripts.ticket_for(running),
    ):
        assert _call("game_record", ticket=refused).startswith("refused")


FINE = {
    "schema_version": 1,
    "id": "hold-up",
    "name": "Hold mana up",
    "priority": 10,
    "opposing_archetypes": ["*"],
    "when": {"whose_turn": "theirs", "steps": ["end_step"], "stack": "empty"},
}


def test_check_refuses_card_names_conflicts_and_priority_changes(client: TestClient) -> None:
    ticket = session_scripts.ticket_for(_game(client)["game_id"])
    present = json.loads((PLAYS / "fetch-surveil-land.json").read_text())
    fine = FINE
    named = {**fine, "id": "named", "true": [_hand_holds("Psychic Frog")]}

    first = _check(ticket, **{"hold-up": fine, "named": named})
    second = _check(
        ticket,
        **{
            "copy": {**present, "id": "copy"},
            "fetch-surveil-land": {**present, "priority": present["priority"] + 1},
        },
    )

    assert first["hold-up"] == {"name": "hold-up", "ok": True, "reasons": []}
    assert any("card-name-in-field" in reason for reason in first["named"]["reasons"])
    assert any("play-conflict" in reason for reason in second["copy"]["reasons"])
    assert any("priority" in reason for reason in second["fetch-surveil-land"]["reasons"])


def _hand_holds(subtype: str) -> dict[str, Any]:
    return {
        "kind": "count",
        "zone": "hand",
        "side": "me",
        "op": ">=",
        "n": 1,
        "select": {"subtypes_any": [subtype]},
    }


def test_a_submit_that_fails_the_check_stores_nothing(client: TestClient) -> None:
    ticket = session_scripts.ticket_for(_game(client)["game_id"])
    named = {**FINE, "id": "named", "true": [_hand_holds("Psychic Frog")]}

    answer = _call(
        "submit_scripts",
        ticket=ticket,
        deck="dimir-frog",
        scripts=_scripts(**{"hold-up": FINE, "named": named}),
        reasons="both",
    )

    assert answer.startswith("refused") and "card-name-in-field" in answer
    assert session_scripts.export_sets() == []


def test_the_export_holds_one_set_without_uids_or_player_names(client: TestClient) -> None:
    created = _game(client)
    game_id = created["game_id"]
    ticket = session_scripts.ticket_for(game_id)
    uid = created["seat_uids"]["bot"]
    submitted = {
        "ticket": ticket,
        "deck": "dimir-frog",
        "scripts": _scripts(**{"hold-up": {**FINE, "intent": "Bot waited here."}}),
        "reasons": f"bot ({uid}) wasted a turn",
    }

    first = _call("submit_scripts", **submitted)
    again = _call("submit_scripts", **submitted)
    sets = session_scripts.export_sets()

    assert first == "recorded" and again.startswith("refused")
    assert [(s["game"], s["deck"]) for s in sets] == [(game_id, "dimir-frog")]
    assert json.loads(sets[0]["scripts"][0]["content"])["intent"] == "a player waited here."
    text = json.dumps(sets).lower()
    assert "bot" not in text and not any(u in text for u in created["seat_uids"].values())


def test_an_empty_submit_is_recorded_after_end_game_and_not_exported(client: TestClient) -> None:
    created = _game(client)
    game_id = created["game_id"]
    ticket = session_scripts.ticket_for(game_id)
    client.delete(f"/api/lobby/games/{game_id}", params={"uid": created["seat_uids"]["you"]})

    answer = _call(
        "submit_scripts", ticket=ticket, deck="", scripts=[], reasons="nothing worth writing"
    )

    assert answer == "recorded"
    assert session_scripts.reported(game_id)
    assert session_scripts.export_sets() == []


def test_oversized_and_deeply_nested_drafts_are_refused(client: TestClient) -> None:
    ticket = session_scripts.ticket_for(_game(client)["game_id"])
    scripts = [
        *_scripts(**{"wordy": {**FINE, "id": "wordy", "intent": "x" * 9000}}),
        {"name": "deep", "content": "[" * 100_000},
    ]

    answer = json.loads(_call("check_scripts", ticket=ticket, deck="dimir-frog", scripts=scripts))

    reasons = {entry["name"]: entry["reasons"] for entry in answer["scripts"]}
    assert reasons["wordy"] == ["intent is over 8000 characters"]
    assert reasons["deep"] == ["content is nested too deeply"]


def test_the_export_stops_before_its_size_limit(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    games = [_game(client)["game_id"] for _ in range(2)]
    for game_id in games:
        session_scripts.record_outcome(
            game_id, deck="dimir-frog", scripts=[{"name": "a", "content": "x" * 1000}]
        )
    monkeypatch.setattr(session_scripts, "MAX_EXPORT_BYTES", 2000)

    assert [s["game"] for s in session_scripts.export_sets()] == games[:1]


def test_two_submits_at_once_record_once(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    game_id = _game(client)["game_id"]
    records = store.records

    def slow(game: str) -> list[dict[str, Any]]:
        found = records(game)
        time.sleep(0.05)
        return found

    monkeypatch.setattr(store, "records", slow)
    answers: list[str] = []
    threads = [
        threading.Thread(
            target=lambda: answers.append(
                session_scripts.record_outcome(game_id, reasons="nothing")
            )
        )
        for _ in range(2)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(a.split(":")[0] for a in answers) == ["recorded", "refused"]


def test_a_submit_with_a_nul_character_is_refused(client: TestClient) -> None:
    game_id = _game(client)["game_id"]
    ticket = session_scripts.ticket_for(game_id)
    escaped = [{"name": "a", "content": '{"note": "a\\u0000b"}'}]

    for scripts, reasons in ((escaped, "why"), ([], "why\x00")):
        answer = _call(
            "submit_scripts", ticket=ticket, deck="dimir-frog", scripts=scripts, reasons=reasons
        )
        assert answer.startswith("refused") and "NUL" in answer
    assert not session_scripts.reported(game_id)
