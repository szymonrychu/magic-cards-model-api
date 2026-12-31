"""`/seat/mcp` over a real socket: the mounted app, its bearer and the binding of a seat uid
to the first agent Session that uses it."""

from __future__ import annotations

import asyncio
import logging
import socket
import threading
import time
from collections.abc import Iterator

import httpx
import httpx2
import pytest
import uvicorn
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client

from magic_cards_model_api import seat_mcp, session_review, session_seats
from magic_cards_model_api.main import app
from magic_cards_model_api.store import store

TOKEN = "seat-test-token"


@pytest.fixture()
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    monkeypatch.setenv("SEAT_MCP_TOKEN", TOKEN)
    monkeypatch.setenv("SEAT_MCP_API_URL", url)
    monkeypatch.setenv("SEAT_WAIT_SECONDS", "2")
    monkeypatch.setattr(seat_mcp, "HEARTBEAT_SECONDS", 0.05)
    session_seats.configure(
        session_seats.SessionSeats(
            None,  # type: ignore[arg-type] - no operator call in this test
            {},
            brief=lambda *_: "",
            probe=lambda *_: session_seats.WAITS,
            uid_of=lambda *_: None,
        )
    )
    uv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=uv.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not uv.started and time.monotonic() < deadline:
        time.sleep(0.02)
    assert uv.started
    try:
        yield url
    finally:
        uv.should_exit = True
        thread.join(timeout=10)
        session_seats.configure(None)


def _call(
    url: str,
    session: str,
    name: str,
    arguments: dict,
    progress: list | None = None,
    path: str = "/seat/mcp",
):
    async def drive():
        headers = {"Authorization": f"Bearer {TOKEN}", "X-Aaso-Session-Uid": session}

        async def on_progress(value, total, message) -> None:
            progress.append(message)

        async with (
            httpx2.AsyncClient(headers=headers, timeout=30) as http,
            Client(streamable_http_client(f"{url}{path}", http_client=http)) as mcp_client,
        ):
            if name == "tools/list":
                return (await mcp_client.list_tools()).tools
            return await mcp_client.call_tool(
                name, arguments, progress_callback=on_progress if progress is not None else None
            )

    return asyncio.run(drive())


def test_a_seats_wait_lasts_270_seconds_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SEAT_WAIT_SECONDS", raising=False)
    assert seat_mcp.wait_seconds() == 270


def test_seat_tools_answer_over_http_and_only_for_the_uids_own_session(
    server: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=seat_mcp.__name__)
    created = httpx.post(
        f"{server}/api/games", json={"players": [{"username": "alice"}, {"username": "bob"}]}
    ).json()
    uids = {name: uid for uid, name in store.seat_uids(created["game_id"]).items()}

    assert httpx.post(f"{server}/seat/mcp", json={}).status_code == 401

    tools = {t.name: t for t in _call(server, "s-alice", "tools/list", {})}
    assert tools["wait_for_priority"].meta["anthropic/alwaysLoad"] is True
    assert not set(seat_mcp.REMOVED_TOOLS) & set(tools)
    assert not [name for name, tool in tools.items() if tool.output_schema is not None]

    first = _call(server, "s-alice", "battlefield_state", {"player_uid": uids["alice"]})
    assert not first.is_error and "alice" in first.content[0].text
    assert session_seats.manager().last_call(uids["alice"]) is not None
    assert first.structured_content is None
    assert (
        f"answer name=battlefield_state game={created['game_id']} seat={uids['alice'][:8]} "
        f"chars={len(first.content[0].text)}"
    ) in caplog.messages
    assert uids["alice"] not in "".join(
        r.getMessage() for r in caplog.records if r.name == seat_mcp.__name__
    )

    foreign = _call(server, "s-bob", "battlefield_state", {"player_uid": uids["alice"]})
    assert foreign.is_error and "does not belong" in foreign.content[0].text
    # A session holds one seat: alice's cannot read bob's either, padded or not.
    for uid in (uids["bob"], f"{uids['bob']}?x=1"):
        other = _call(server, "s-alice", "battlefield_state", {"player_uid": uid})
        assert other.is_error
    assert not _call(server, "s-bob", "battlefield_state", {"player_uid": uids["bob"]}).is_error

    # A wait that lasts keeps telling the client it is alive.
    beats: list = []
    waiting = next(
        name
        for name in ("alice", "bob")
        if _call(server, f"s-{name}", "battlefield_state", {"player_uid": uids[name]})
        .content[0]
        .text.find(f" priority {name}")
        < 0
    )
    _call(
        server,
        f"s-{waiting}",
        "wait_for_priority",
        {"player_uid": uids[waiting], "max_seconds": 1},
        progress=beats,
    )
    assert beats
    store.delete(created["game_id"])


DECK = "52 Mountain\n4 Grizzly Bears\n4 Lightning Bolt"


def test_a_buddy_reads_only_its_players_side_and_cannot_act(server: str) -> None:
    created = httpx.post(
        f"{server}/api/lobby/games",
        json={
            "players": [
                {"username": "alice", "decklist_text": DECK, "buddy": True},
                {"username": "bob", "decklist_text": DECK},
            ]
        },
    ).json()
    game_id, buddy = created["game_id"], created["advisor_uids"]["alice"]
    assert "stage_advice" in {t.name for t in _call(server, "s-buddy", "tools/list", {})}

    seen = _call(server, "s-buddy", "battlefield_state", {"player_uid": buddy})
    lines = seen.content[0].text.splitlines()
    assert "hand alice:" in lines and "hand bob:" not in lines
    for theirs in created["seat_uids"].values():
        assert _call(server, "s-buddy", "battlefield_state", {"player_uid": theirs}).is_error

    keep = _call(server, "s-buddy", "mulligan", {"player_uid": buddy, "take": False})
    assert not keep.is_error, keep.content[0].text
    after = httpx.get(f"{server}/api/games/{game_id}/log", params={"key": created["admin_key"]})
    assert "mulligan_declared" not in after.text, keep.content[0].text
    store.delete(game_id)


def test_a_review_ticket_opens_only_its_own_finished_game(server: str) -> None:
    games = [
        httpx.post(
            f"{server}/api/games", json={"players": [{"username": "alice"}, {"username": "bob"}]}
        ).json()
        for _ in range(2)
    ]
    game_id, running = games[0]["game_id"], games[1]["game_id"]
    httpx.post(
        f"{server}/api/games/{game_id}/actions/concede",
        json={"player": "bob"},
        params={"key": games[0]["admin_key"]},
    ).raise_for_status()
    ticket = session_review.ticket(game_id)
    review = {"path": "/seat/review/mcp"}

    tools = {t.name for t in _call(server, "s-review", "tools/list", {}, **review)}
    assert tools == {
        "game_record",
        "post_review",
        "script_candidates",
        "script_format",
        "check_scripts",
        "submit_scripts",
    }
    record = _call(server, "s-review", "game_record", {"ticket": ticket}, **review)
    text = record.content[0].text
    assert text.startswith("part 1 of 1") and "alice wins" in text and "concede" in text
    assert not any(uid in text for uid in store.seat_uids(game_id))

    forged = ticket.replace(game_id, running)
    assert _call(server, "s-x", "game_record", {"ticket": forged}, **review).is_error
    other = _call(server, "s-other", "game_record", {"ticket": ticket}, **review)
    assert other.is_error and "does not belong" in other.content[0].text
    early = _call(
        server, "s-y", "game_record", {"ticket": session_review.ticket(running)}, **review
    )
    assert early.content[0].text.startswith("refused")

    arguments = {"ticket": ticket, "player": "bob", "text": "Bob conceded a winnable game."}
    filed = _call(server, "s-review", "post_review", arguments, **review)
    assert filed.content[0].text == "filed" and not session_review.done(game_id)
    log = httpx.get(f"{server}/api/games/{game_id}/review", params={"key": games[0]["admin_key"]})
    assert "Bob conceded a winnable game." in log.text
    for created in games:
        store.delete(created["game_id"])


def test_a_buddy_is_woken_once_per_decision(server: str) -> None:
    created = httpx.post(
        f"{server}/api/lobby/games",
        json={
            "players": [
                {"username": "alice", "decklist_text": DECK, "buddy": True},
                {"username": "bob", "decklist_text": DECK},
            ]
        },
    ).json()
    buddy, uids = created["advisor_uids"]["alice"], created["seat_uids"]

    def wait() -> str:
        arguments = {"player_uid": buddy, "max_seconds": 1}
        answer = _call(server, "s-buddy", "wait_for_priority", arguments)
        lines = answer.content[0].text.splitlines()
        return next(x for x in lines if x.startswith("wake_reason: ")).split(": ", 1)[1]

    assert "mulligan" in wait()
    _call(server, "s-buddy", "mulligan", {"player_uid": buddy, "take": False})
    assert wait().startswith("nothing new yet")

    for name, take in (("alice", True), ("bob", False)):
        arguments = {"player_uid": uids[name], "take": take}
        assert not _call(server, f"s-{name}", "mulligan", arguments).is_error
    assert "mulligan" in wait()
    store.delete(created["game_id"])


def test_a_seats_waits_default_to_25_seconds_and_no_tool_takes_a_baton() -> None:
    server = seat_mcp.build_seat_server(seat_mcp.seats_client(), wait_seconds=1)
    schemas = {tool.name: tool.input_schema for tool in asyncio.run(server.list_tools())}
    for name in seat_mcp.WAIT_TOOLS:
        assert schemas[name]["properties"]["max_seconds"]["default"] == 25.0
    assert not [name for name, schema in schemas.items() if "baton" in schema["properties"]]
