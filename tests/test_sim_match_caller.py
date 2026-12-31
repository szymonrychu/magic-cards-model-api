"""One opponent Session, the caller plays the other seat: what a live match tells, and who is
stalled."""

from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import httpx
import httpx2
import pytest
import uvicorn
from magic_cards_model.models import Zone
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from sim_claude_kit import GREEN, RED, Clock, _manager, _start

from magic_cards_model_api import ai_seat, k8s_seats, lobby, seat_mcp, session_seats
from magic_cards_model_api.agent_operator import OperatorClient
from magic_cards_model_api.agent_settings import AgentSettings
from magic_cards_model_api.decks_api import boot_decklist_game
from magic_cards_model_api.main import app
from magic_cards_model_api.mcp import SERVER_INSTRUCTIONS, build_server
from magic_cards_model_api.seatkit import Seats
from magic_cards_model_api.sim import claude
from magic_cards_model_api.sim import server as sim_server
from magic_cards_model_api.sim.play import play_guide_text
from magic_cards_model_api.store import store

TOKEN = "sim-test-token"
WHY = "secretwhy-opponent"
MINE = "secretwhy-caller"
SEED = 1234567891
UNSEEN = "no card you can see has that id"


class _FixedSeed:
    def randrange(self, _stop: int) -> int:
        return SEED


def _without_support_notes(text: str) -> str:
    """Card-support warnings name cards of the lists the caller itself passed."""
    try:
        body = json.loads(text)
    except ValueError:
        return text
    if not isinstance(body, dict):
        return text
    return json.dumps({k: v for k, v in body.items() if not k.startswith("support_")})


class Operator:
    def __init__(self) -> None:
        self.posts: list[dict] = []
        self.sessions: list[dict] = []
        self.stopped: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/v1/messages":
            body = json.loads(request.content)
            self.posts.append(body)
            if not any(s["key"] == body["key"] for s in self.sessions):
                name = f"session-{len(self.posts)}"
                self.sessions.append(
                    {"name": name, "uid": f"u-{name}", "key": body["key"], "phase": "Running"}
                )
            return httpx.Response(202, json={"session": "", "item": "i", "state": "queued"})
        if path == "/v1/sessions":
            return httpx.Response(200, json={"sessions": self.sessions})
        if path.endswith("/stop"):
            self.stopped.append(path.split("/")[-2])
            self.sessions = [s for s in self.sessions if s["name"] != self.stopped[-1]]
            return httpx.Response(202)
        return httpx.Response(204 if request.method == "DELETE" else 404)


@pytest.fixture
def operator(monkeypatch) -> Iterator[Operator]:
    monkeypatch.setenv("AI_SEAT_MODE", "kubernetes")
    monkeypatch.setenv("SESSION_OPERATOR_URL", "http://operator")
    monkeypatch.setenv("SEAT_MCP_TOKEN", "seat-test-token")
    monkeypatch.setenv("SEAT_MONITOR_SECONDS", "3600")
    fake = Operator()
    seats = session_seats.SessionSeats(
        OperatorClient("http://operator", "ai", lambda pool: "t", httpx.MockTransport(fake)),
        session_seats.pools_from_env({}),
        brief=lambda uid, game_id, player: f"play {uid}",
        probe=session_seats.probe_game,
        uid_of=session_seats.seat_uid,
    )
    session_seats.configure(seats)
    yield fake
    session_seats.configure(None)


@pytest.fixture
def url(monkeypatch, operator) -> Iterator[str]:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    monkeypatch.setenv("MTG_SIM_TOKEN", TOKEN)
    monkeypatch.setenv("SEAT_MCP_API_URL", base)
    # These tests play both seats in turn: a `pass` must not wait for the other one.
    monkeypatch.setattr(sim_server, "limits", replace(sim_server.limits, play_wait_s=0.0))
    uv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=uv.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not uv.started and time.monotonic() < deadline:
        time.sleep(0.02)
    assert uv.started
    try:
        yield base
    finally:
        uv.should_exit = True
        thread.join(timeout=10)
        sim_server.claude._matches.clear()


def _mcp(url: str, path: str, name: str, arguments: dict[str, Any] | None = None) -> str:
    """One tool call over HTTP, or the tool list: the answer as text."""

    async def drive() -> str:
        headers = {"Authorization": f"Bearer {TOKEN}"}
        async with (
            httpx2.AsyncClient(headers=headers, timeout=60) as http,
            Client(streamable_http_client(f"{url}{path}", http_client=http)) as client,
        ):
            if name == "tools/list":
                return " ".join(t.name for t in (await client.list_tools()).tools)
            result = await client.call_tool(name, arguments or {})
            return "\n".join(block.text for block in result.content)

    return asyncio.run(drive())


def test_a_live_match_tells_only_what_the_callers_seat_sees(
    url: str, operator: Operator, monkeypatch
) -> None:
    monkeypatch.setattr(claude.random, "SystemRandom", _FixedSeed)
    seen: list[str] = []

    def sim(name: str, **arguments: Any) -> str:
        seen.append(_without_support_notes(_mcp(url, "/sim/mcp", name, arguments)))
        return seen[-1]

    def play(name: str, **arguments: Any) -> str:
        seen.append(_without_support_notes(_mcp(url, "/sim/play/mcp", name, arguments)))
        return seen[-1]

    start = json.loads(
        sim("sim_match_claude_start", deck=RED, opponent_deck=GREEN, on_the_play="opponent")
    )
    match_id, me = start["match_id"], start["player_uid"]
    manager = sim_server.claude
    manager._matches[match_id].booting.join(timeout=30)
    game_id = manager._matches[match_id].game_id
    seed = str(SEED)
    their_uid = next(u for u, p in store.seat_uids(game_id).items() if p == "rival")
    assert seat_mcp._spell_players(me, {"targets": "opponent,me"}) == {"targets": "rival,caller"}
    assert seat_mcp._spell_players(their_uid, {"targets": "opponent"}) == {"targets": "caller"}

    def put(card: str, zone: str) -> str:
        answer = httpx.post(
            f"{url}/api/games/{game_id}/cards",
            params={"uid": store.admin_key(game_id)},
            json={"card": card, "player": "rival", "zone": zone},
        )
        assert answer.status_code == 200, answer.text
        return answer.json()["added"]["card_id"]

    assert len(operator.posts) == 1 and their_uid in operator.posts[0]["text"]
    land = "Forest"

    stub = build_server(Seats(url, None, resolve_by_uid=True))

    def opponent(name: str, **arguments: Any) -> str:
        result = asyncio.run(stub.call_tool(name, {"player_uid": their_uid, **arguments}))
        return result.content[0].text

    opponent("mulligan", take=False, reasoning=WHY)
    play("mulligan", player_uid=me, take=False, reasoning=MINE)
    opponent("opening_hand_action", reasoning=WHY)
    play("opening_hand_action", player_uid=me, reasoning=MINE)
    put(land, "hand")
    foretold = "Lupine Harbingers"
    put(foretold, "hand")
    for _ in range(2):
        put(land, "battlefield")
    morph_id = put("Thought-Knot Seer", "hand")
    game = store.get(game_id)
    morph = next(c for c in game.player("rival").hand if str(c.id) == morph_id)
    game.player("rival").hand.remove(morph)
    morph.move_to(Zone.BATTLEFIELD)
    morph.controller = "rival"
    morph.turn_face_down()
    game.shared_zones[Zone.BATTLEFIELD].append(morph)
    store.replace(game_id, game)
    hand = [c.name for c in store.get(game_id).player("rival").hand]
    opponent(
        "declare_plan",
        board_read=WHY,
        my_role="beatdown",
        plan=f"{WHY} {hand}",
        expecting=WHY,
        because=WHY,
    )
    spell = next(name for name in hand if name not in (land, foretold))
    opponent("cast", card=spell, reasoning=WHY)  # refused: nothing to pay with yet
    opponent("report_problem", text=f"{WHY} {hand}", category="engine")
    for _ in range(4):  # upkeep and draw: both pass until the opponent's main phase
        if store.get(game_id).turn.step.value == "precombat_main":
            break
        opponent("pass", reasoning=WHY)
        play("pass", player_uid=me, reasoning=MINE)
    opponent("foretell", card=foretold, reasoning=WHY)
    exiled = store.get(game_id).exile
    assert [c.name for c in exiled] == [foretold] and not exiled[0].face_up
    foretold_id = str(exiled[0].id)
    opponent("play_land", card=land, reasoning=WHY)
    for tool, arguments in (
        ("cast", {"card": foretold_id}),
        ("activate", {"card_id": foretold_id, "ability_index": 0}),
        ("turn_face_up", {"card_id": morph_id}),
        ("cycle", {"card": foretold_id}),
    ):
        assert UNSEEN in play(tool, player_uid=me, **arguments), tool
    board = store.records(game_id)[-1]["payload"]["snapshot"]["battlefield"]
    assert any(line.startswith(f"rival: {land}") for line in board)
    manager.reap()

    sim("sim_match_claude_status", match_id=match_id)
    sim("sim_match_claude_wait", match_id=match_id, max_wait_s=0.1)
    sim("sim_match_log", match_id=match_id, kinds="all", board="full", limit=10)
    sim("sim_match_claude_export", match_id=match_id)
    sim("sim_match_claude_list")
    for fmt in ("md", "jsonl"):
        answer = httpx.get(
            f"{url}/sim/matches/{match_id}/export.{fmt}",
            headers={"Authorization": f"Bearer {TOKEN}"},
        )
        assert answer.status_code == 200
        seen.append(answer.text)
    for name in ("play_guide",):
        play(name)
    for name in ("wait_for_priority", "battlefield_state", "game_log"):
        play(name, player_uid=me)
    assert "refused" in play("battlefield_state", player_uid=their_uid)

    live = "\n".join(seen)
    hidden = {name for name in hand if name != land} | {foretold, "Thought-Knot Seer"}
    for secret in (*hidden, WHY, their_uid, their_uid[:8], seed):
        assert secret not in live, secret
    assert "a face-down card" in live
    assert MINE in live and land in live

    cancelled = sim("sim_match_claude_cancel", match_id=match_id)
    assert seed in cancelled
    after = "\n".join(
        [
            sim("sim_match_log", match_id=match_id, kinds="all"),
            httpx.get(
                f"{url}/sim/matches/{match_id}/export.md",
                headers={"Authorization": f"Bearer {TOKEN}"},
            ).text,
        ]
    )
    for opened in (WHY, MINE, seed, foretold, spell, "Thought-Knot Seer"):
        assert opened in after, opened
    assert their_uid not in after
    assert "refused" in play("wait_for_priority", player_uid=me)
    assert operator.stopped


def test_a_caller_that_makes_no_move_fails_the_match(operator: Operator) -> None:
    clock = Clock()
    manager = _manager(clock, MTG_SIM_CALLER_ABORT_S=1200)
    match_id = _start(manager, RED, GREEN, on_the_play="me", seed=1)["match_id"]
    manager.reap()
    assert manager.status(match_id)["to_move"] == "me"
    clock.now += 1199
    manager.reap()
    assert manager.status(match_id)["status"] == "running"  # slow is not stalled
    session_seats.manager().tick()
    assert len(operator.posts) == 1  # the waiting opponent is not nudged
    clock.now += 2
    manager.reap()
    out = manager.status(match_id)
    assert out["status"] == "failed" and "owed a move" in out["error"]
    assert operator.stopped == ["session-1"]
    again = _start(manager, RED, GREEN, seed=2)  # the slot is free
    manager.cancel(again["match_id"])


class Jobs:
    """`k8s_seats.get()`: the lobby's seats in kubernetes mode."""

    def __init__(self) -> None:
        self.started: list[str] = []
        self.stopped: list[str] = []

    def start(self, *, uid: str, **_kw: Any) -> dict[str, Any]:
        self.started.append(uid)
        return {"uid": uid, "mechanism": "kubernetes", "state": "pending", "job": "seat"}

    def status(self, uid: str) -> dict[str, Any]:
        return {"uid": uid, "mechanism": "kubernetes", "state": "thinking"}

    def stop(self, uid: str) -> bool:
        self.stopped.append(uid)
        return True


def test_in_kubernetes_mode_the_opponent_is_a_session_and_a_lobby_seat_a_job(
    operator: Operator, monkeypatch
) -> None:
    jobs = Jobs()
    monkeypatch.setattr(k8s_seats, "get", lambda: jobs)
    manager = _manager()
    match_id = _start(manager, RED, GREEN, seed=1)["match_id"]
    assert len(operator.posts) == 1 and jobs.started == []
    assert lobby._start_human_seat_reviews(manager._matches[match_id].game_id) == []

    game_id, uids, _ = boot_decklist_game([("a", RED, True), ("b", GREEN, False)], 1, None)
    agent = AgentSettings(model="claude-opus-5-5", effort="low")
    try:
        started = ai_seat.registry.start(
            uid=uids["a"], game_id=game_id, player="a", api_base="http://api", agent=agent
        )
        assert started["mechanism"] == "kubernetes"
        assert jobs.started == [uids["a"]] and len(operator.posts) == 1
        session_seats.manager().tick()
        assert operator.stopped == [] and jobs.stopped == []

        manager.cancel(match_id)
        assert operator.stopped == ["session-1"] and jobs.stopped == []
        assert ai_seat.registry.stop(uids["a"]) is True
        assert jobs.stopped == [uids["a"]] and operator.stopped == ["session-1"]
    finally:
        store.delete(game_id)


def test_the_play_guide_states_the_seat_servers_rules() -> None:
    assert SERVER_INSTRUCTIONS in play_guide_text(10)
