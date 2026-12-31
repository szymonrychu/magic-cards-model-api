"""The compact form of a seat tool's answer (`compact_answer`), on boards played in process."""

from __future__ import annotations

import importlib
import json
import re
from collections.abc import Callable
from typing import Any

import pytest
from conftest import add_card, force_turn_position, state
from fastapi.testclient import TestClient
from magic_cards_model.machines import Step
from mcp_types import CallToolResult, InputRequiredResult, TextContent
from test_action_answer_size import busy_board, stage_card
from test_cast_cost_choices import text_of
from test_mcp_input_required import call_tool, wired
from test_playscript_runtime import register
from test_script_hint import fetch_shock, strand_board

from magic_cards_model_api import compact_answer, seat_mcp
from magic_cards_model_api.mcp import build_server
from magic_cards_model_api.store import store

UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")

#: A board is (tool name, seat uid, raw JSON answer).
Board = tuple[str, str, str]


class Table:
    def __init__(self, client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch) -> None:
        self.client, self.game = client, game
        seats, _ = wired(client, monkeypatch, game)
        self.server = build_server(seats, with_prepare=True)
        self.uids = {name: uid for uid, name in store.seat_uids(game).items()}

    def put(self, player: str, zone: str, *names: str) -> None:
        for name in names:
            add_card(self.client, self.game, name, player, zone)

    def at(self, step: Step, active: str = "alice") -> None:
        force_turn_position(self.game, step, active)

    def http(self, method: str, path: str, uid_of: str = "", **body: Any) -> None:
        url = f"/api/games/{self.game}/{path}"
        params = {"uid": self.uids[uid_of]} if uid_of else None  # none: the harness's own key
        response = getattr(self.client, method)(url, params=params, json=body)
        assert response.status_code == 200, response.text

    def ids(self, zone: str, name: str, player: str = "alice") -> str:
        board = state(self.client, self.game)
        cards = board["battlefield"] if zone == "battlefield" else board[zone][player]
        return next(c["id"] for c in cards if c["name"] == name and c["controller"] == player)

    def call(self, tool: str, player: str = "alice", **arguments: Any) -> Board:
        uid = self.uids[player]
        result = call_tool(self.server, tool, {"player_uid": uid, **arguments})
        return tool, uid, text_of(result)


def _skirmish(table: Table) -> None:
    table.put("alice", "battlefield", *["Mountain"] * 3, "Goblin Guide", "Sol Ring")
    table.put("alice", "battlefield", "Grizzly Bears", "Karn, the Great Creator")
    table.put("alice", "battlefield", "Goblin Bombardment")
    table.put("bob", "battlefield", "Grizzly Bears", "Elder Gargaroth", "Plains", "Island")
    table.put("alice", "hand", "Lightning Bolt", "Shock", "Solitude", "Fire", "Mountain")
    table.put("bob", "hand", "Counterspell", "Snapcaster Mage")
    table.put("alice", "graveyard", "Preordain", "Abrade")


def main_phase(table: Table) -> Board:
    _skirmish(table)
    table.at(Step.PRECOMBAT_MAIN)
    return table.call("wait_for_priority")


def spell_on_the_stack(table: Table) -> Board:
    _skirmish(table)
    table.at(Step.PRECOMBAT_MAIN)
    bears = table.ids("battlefield", "Grizzly Bears", "bob")
    return table.call(
        "cast", card="Lightning Bolt", targets=bears, hold_priority=True, reasoning="burn"
    )


def stack_board(table: Table) -> Board:
    spell_on_the_stack(table)
    return table.call("battlefield_state")


def attack(table: Table) -> Board:
    _skirmish(table)
    table.put("bob", "battlefield", "Savannah Lions")
    table.put("alice", "battlefield", "Sol Ring")
    table.http("put", "step", step="beginning_of_combat")
    table.http("post", "advance", "alice", player="alice")
    attacker = table.ids("battlefield", "Goblin Guide")
    declared = json.dumps([{"card": attacker, "defender": "bob"}])
    return table.call("declare_attackers", attackers=declared, hold_priority=True)


def block(table: Table) -> Board:
    attack(table)
    table.http("post", "resolve-top")  # Goblin Guide's trigger
    table.http("post", "advance", "alice", player="alice")
    blocker = table.ids("battlefield", "Elder Gargaroth", "bob")
    attacker = table.ids("battlefield", "Goblin Guide")
    blocks = json.dumps([{"blocker": blocker, "blocked": attacker}])
    name, uid, raw = table.call("declare_blockers", "bob", blocks=blocks, hold_priority=True)
    assert json.loads(raw)["outcome"]["allowed"], raw
    return name, uid, raw


def pending_decision(table: Table) -> Board:
    _skirmish(table)
    table.put("alice", "hand", "Sacred Foundry")
    table.at(Step.PRECOMBAT_MAIN)
    table.call("play_land", card="Sacred Foundry")
    return table.call("battlefield_state")


def script_offered(table: Table) -> Board:
    table.at(Step.PRECOMBAT_MAIN)
    register(table.client, table.game, table.uids["alice"], fetch_shock())
    strand_board(table.client, table.game)
    return table.call("wait_for_priority")


def script_run(table: Table) -> Board:
    script_offered(table)
    return table.call("run_script", script=fetch_shock()["id"], reasoning="fetch and shock")


def large_late_board(table: Table) -> Board:
    busy_board(table.client, table.game)
    for name in ["Forest", "Island", "Mountain", "Swamp", "Plains"] * 3:
        stage_card(table.game, name, "bob", "battlefield")
        stage_card(table.game, name, "alice", "battlefield")
    table.at(Step.PRECOMBAT_MAIN)
    return table.call("battlefield_state")


def large_late_action(table: Table) -> Board:
    large_late_board(table)
    return table.call("pass", reasoning="nothing to do")


BOARDS: dict[str, Callable[[Table], Board]] = {
    f.__name__: f
    for f in (
        main_phase,
        spell_on_the_stack,
        stack_board,
        attack,
        block,
        pending_decision,
        script_offered,
        script_run,
        large_late_board,
        large_late_action,
    )
}


#: The targets are 35% of the old size for an action answer and 20% for a whole board. These
#: boards stay above them: on a small one the rules texts, the log tail and the full ids are
#: most of the answer, `script_exit` goes verbatim, and a large board's action answer is ids
#: (permanents, targets, mana sources) and one line per legal action.
ABOVE_TARGET = {
    "main_phase": 0.26,
    "stack_board": 0.26,
    "pending_decision": 0.26,
    "script_offered": 0.33,
    "script_run": 0.48,
    "block": 0.37,
    "large_late_action": 0.41,
}


@pytest.fixture
def table(client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch) -> Table:
    return Table(client, game, monkeypatch)


@pytest.mark.parametrize("scenario", BOARDS)
def test_the_compact_answer_keeps_what_the_seat_acts_on(table: Table, scenario: str) -> None:
    name, uid, raw = BOARDS[scenario](table)
    short = compact_answer.render(name, uid, raw)
    payload = json.loads(raw)
    board = payload.get("board", payload)
    lines = short.splitlines()

    ids = [c["id"] for c in board.get("battlefield", [])]
    ids += [
        line.split()[0] for side in board.get("battlefield_digest", {}).values() for line in side
    ]
    ids += [c["id"] for cards in board.get("hands", {}).values() for c in cards if "id" in c]
    ids += [c["id"] for c in board.get("stack", [])]
    for card_id in ids:
        assert any(card_id in line for line in lines), card_id

    available = payload.get("available_actions") or {}
    for row in available.get("actions", []):
        if row["kind"] == "cast" and row["affordable"] == "no":
            assert any(line.startswith("cannot pay: ") for line in lines)
            continue
        found = [
            line
            for line in lines
            if line.startswith(row["kind"] + " ") or line == row["kind"]
            if row.get("card_id", "") in line
        ]
        assert found, row
        wanted = []
        for slot in row.get("target_slots") or []:
            wanted += slot.get("candidates", []) + slot.get("player_candidates", [])
        assert any(all(target in line for target in wanted) for line in found), (row, found)

    pending = payload.get("pending_decision") or board.get("pending_decision")
    if pending:
        assert f"answer_with: {pending['answer_with']}" in lines
    for entry in (payload.get("scripts") or {}).get("applicable", []):
        assert f"call: {entry['call']}" in lines

    # Card texts are on top: an action's JSON never had them.
    ratio = len("\n".join(x for x in lines if not x.startswith("card_text "))) / len(raw)
    print(f"RATIO {scenario} {len(raw)} -> {len(short)} = {ratio:.0%}")
    assert ratio <= ABOVE_TARGET.get(scenario, 0.35 if "board" in payload else 0.20), ratio
    assert set(UUID.findall(short)) <= set(UUID.findall(raw))


def test_an_unknown_key_is_printed_and_other_text_is_left_alone() -> None:
    answer = {"board": {"step": "upkeep", "new_board_key": [1]}, "new_key": {"a": "b"}}
    short = compact_answer.render("pass", "nobody", "HTTP 409\n" + json.dumps(answer))
    assert short.splitlines()[0] == "HTTP 409"
    assert "new_board_key=[1]" in short and 'new_key={"a":"b"}' in short
    for text in ("refused: no", "HTTP 500\nboom", "[1]", "{broken"):
        assert compact_answer.render("pass", "nobody", text) == text


def test_an_answer_without_a_board_is_printed_key_by_key() -> None:
    answer = {"scripts": [{"id": "a", "usable": False}], "finished": False}
    short = compact_answer.render("list_scripts", "nobody", json.dumps(answer))
    assert short.splitlines() == ['scripts=[{"id":"a","usable":false}]', "finished=false"]


def test_resume_stays_verbatim() -> None:
    resume = {"known_stack_ids": [], "until": "end_step", "left": None}
    short = compact_answer.render("pass_until", "nobody", json.dumps({"resume": resume}))
    assert f"resume: {json.dumps(resume, separators=(',', ':'))}" in short


def test_the_seat_server_sends_the_compact_form_and_passes_a_decision(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def admit(uid: str, context: Any) -> Callable[[], None]:
        return lambda: None

    table = Table(client, game, monkeypatch)
    seats, _ = wired(client, monkeypatch, game)
    server = seat_mcp.build_seat_server(seats, wait_seconds=0, guard=admit)
    _skirmish(table)
    table.put("alice", "hand", "Sacred Foundry")
    table.at(Step.PRECOMBAT_MAIN)
    uid = table.uids["alice"]
    caplog.set_level("INFO", logger=seat_mcp.__name__)

    board = call_tool(server, "battlefield_state", {"player_uid": uid}).content[0].text
    asked = call_tool(server, "play_land", {"player_uid": uid, "card": "Sacred Foundry"})

    assert board.startswith("turn ") and "legal actions" not in board
    assert f"chars={len(board)}" in caplog.text
    assert isinstance(asked, InputRequiredResult)
    assert json.loads(asked.request_state)["pending_decision"]["answer_with"]


def test_a_log_entry_and_a_card_text_are_said_once(table: Table) -> None:
    _skirmish(table)
    table.at(Step.PRECOMBAT_MAIN)

    def told(tool: str, player: str = "alice", **arguments: Any) -> str:
        return compact_answer.render(*table.call(tool, player, **arguments))

    first = told("play_land", card="Mountain", reasoning="x")
    again = told("wait_for_priority")
    everything = told("battlefield_state")

    bolt = "Lightning Bolt deals 3 damage"
    assert first.count(bolt) == 1 and "#" in first
    assert bolt not in again and "\n#" not in again
    assert everything.count(bolt) == 1 and "\n#" in everything
    assert "Counter target spell" not in first + again + everything  # bob's hand
    assert "Counter target spell" in told("wait_for_priority", "bob")  # seats do not share
    compact_answer.forget(table.uids["alice"])
    assert bolt in told("wait_for_priority")


def test_a_gap_in_the_log_is_named_and_a_changed_text_is_said_again() -> None:
    def told(seqs: range, omitted: int, text: str) -> str:
        entries = [{"seq": n, "action": "pass"} for n in seqs]
        answer = {
            "step": "upkeep",
            "exile": [{"id": "c", "name": "Card", "oracle_text": text}],
            "recent_log": {"entries": entries, "omitted": omitted, "last_seq": seqs[-1]},
        }
        return compact_answer.render("pass", "gap", json.dumps(answer))

    assert "| Draw." in told(range(1, 4), 0, "Draw.")
    later = told(range(10, 25), 9, "Draw two.")
    assert "6 earlier: game_log since=3 limit=21" in later and "| Draw two." in later
    overlap = told(range(11, 26), 10, "Draw two.")
    assert "#25 " in overlap and "#24 " not in overlap
    assert "earlier" not in overlap and "Draw" not in overlap


def test_owner_sick_and_split_faces_are_printed_where_they_hold() -> None:
    sick = {"summoning_sick": True, "power": 2, "toughness": 2}
    cast = {"spell_faces": [{"spell_face": None}, {"spell_face": "Ice", "mana_cost": "{1}{U}"}]}
    answer = {
        "step": "upkeep",
        "exile": [{"id": "x", "zone": "exile", "owner": "bob"}],
        "hands": {"alice": [{"id": "h", "zone": "hand", "owner": "alice", "cast": cast, **sick}]},
        "battlefield": [
            {"id": "slow", "zone": "battlefield", "controller": "alice", **sick},
            {"id": "fast", "zone": "battlefield", "controller": "alice", "keywords": ["haste"]}
            | sick,
        ],
    }
    short = compact_answer.render("pass", "nobody", json.dumps(answer))
    lines = {line.split()[0]: line for line in short.splitlines()}
    assert "owner bob" in lines["x"] and "owner" not in lines["h"]
    assert "sick" in lines["slow"].split()
    assert "sick" not in lines["fast"].split() + lines["h"].split()
    assert "face Ice {1}{U}" in lines["h"] and "face None" not in short


def test_a_failing_renderer_keeps_the_landed_answer(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fail(uid: str) -> None:
        raise RuntimeError(f"no store for {uid}")

    monkeypatch.setattr(compact_answer, "_visible_names", fail)
    result = CallToolResult(content=[TextContent(type="text", text='{"step":"upkeep"}')])

    assert seat_mcp._compact("pass", "secret-uid", result) is result
    assert "error=RuntimeError" in caplog.text and "secret-uid" not in caplog.text


def test_a_failing_size_log_does_not_fail_the_call(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fail(uid: str) -> None:
        raise RuntimeError(f"no store for {uid}")

    monkeypatch.setattr(importlib.import_module("magic_cards_model_api.app"), "find_seat", fail)
    seat_mcp._log_answer("pass", "secret-uid", CallToolResult(content=[]))

    assert "error=RuntimeError" in caplog.text and "secret-uid" not in caplog.text


def test_a_pending_decisions_card_texts_are_said_once() -> None:
    card = {"id": "c", "name": "Card", "oracle_text": "Draw.", "mana_cost": "{U}"}
    pending = {"kind": "choose_cards", "card_details": [card]}
    answer = json.dumps({"step": "upkeep", "pending_decision": pending})

    first, again = (compact_answer.render("decide", "asked", answer) for _ in range(2))

    assert first.count("Draw.") == 1 and "card_text Card | Draw." in first
    assert "Draw." not in again and "{U}" in again


def test_a_failed_render_marks_nothing_as_said(monkeypatch: pytest.MonkeyPatch) -> None:
    answer = {
        "step": "upkeep",
        "exile": [{"id": "c", "name": "Card", "oracle_text": "Draw."}],
        "recent_log": {"entries": [{"seq": 1, "action": "pass"}]},
    }

    def fail(*_: Any) -> None:
        raise RuntimeError("late")

    with monkeypatch.context() as patch:
        patch.setattr(compact_answer._Answer, "card_texts", fail)
        with pytest.raises(RuntimeError):
            compact_answer.render("pass", "failed", json.dumps(answer))
    short = compact_answer.render("pass", "failed", json.dumps(answer))

    assert "| Draw." in short and "#1 pass" in short
