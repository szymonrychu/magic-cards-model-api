"""`/seat/mcp` over a real socket: the mounted app, its bearer and the binding of a seat uid
to the first agent Session that uses it."""

from __future__ import annotations

import asyncio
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


def test_seat_tools_answer_over_http_and_only_for_the_uids_own_session(server: str) -> None:
    created = httpx.post(
        f"{server}/api/games", json={"players": [{"username": "alice"}, {"username": "bob"}]}
    ).json()
    uids = {name: uid for uid, name in store.seat_uids(created["game_id"]).items()}

    assert httpx.post(f"{server}/seat/mcp", json={}).status_code == 401

    tools = {t.name: t for t in _call(server, "s-alice", "tools/list", {})}
    assert tools["wait_for_priority"].meta["anthropic/alwaysLoad"] is True
    assert not set(seat_mcp.REMOVED_TOOLS) & set(tools)

    first = _call(server, "s-alice", "battlefield_state", {"player_uid": uids["alice"]})
    assert not first.is_error and "alice" in first.content[0].text
    assert session_seats.manager().last_call(uids["alice"]) is not None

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
        .text.find(f'"priority_holder": "{name}"')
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


def test_a_review_session_reads_one_finished_game_and_files_its_review(server: str) -> None:
    created = httpx.post(
        f"{server}/api/games", json={"players": [{"username": "alice"}, {"username": "bob"}]}
    ).json()
    game_id = created["game_id"]
    httpx.post(
        f"{server}/api/games/{game_id}/actions/concede",
        json={"player": "bob"},
        params={"key": created["admin_key"]},
    ).raise_for_status()
    ticket = session_review.ticket(game_id)
    review = {"path": "/seat/review/mcp"}

    tools = {t.name for t in _call(server, "s-review", "tools/list", {}, **review)}
    assert tools == {"game_record", "post_review"}
    record = _call(server, "s-review", "game_record", {"player_uid": ticket}, **review)
    text = record.content[0].text
    assert "alice wins" in text and "concede" in text
    assert not any(uid in text for uid in store.seat_uids(game_id))

    forged = _call(server, "s-x", "game_record", {"player_uid": ticket[:-1] + "0"}, **review)
    assert forged.is_error
    other = _call(server, "s-other", "game_record", {"player_uid": ticket}, **review)
    assert other.is_error and "does not belong" in other.content[0].text

    filed = _call(
        server,
        "s-review",
        "post_review",
        {"player_uid": ticket, "player": "bob", "text": "Bob conceded a winnable game."},
        **review,
    )
    assert filed.content[0].text == "filed" and session_review.reviewed(game_id)
    log = httpx.get(f"{server}/api/games/{game_id}/review", params={"key": created["admin_key"]})
    assert "Bob conceded a winnable game." in log.text
    store.delete(game_id)
