"""An AI seat's thinking is kept, without credentials, before its Session is stopped."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator

import httpx
import pytest
from fastapi.testclient import TestClient

from magic_cards_model_api import session_seats
from magic_cards_model_api.agent_operator import OperatorClient
from magic_cards_model_api.seat_thoughts import extract
from magic_cards_model_api.store import store

POOL_TOKEN = "fake-pool-token-for-test"
MCP_TOKEN = "fake-mcp-token-for-test"
FAKE_KEY = "sk-ant-fake-key-for-testing-only"


def _stop(events_status: int, events: list[dict], game_id: str) -> list[str]:
    """Stop a seat Session of `game_id` against a fake operator; answers what it was asked."""
    asked: list[str] = []

    def operator(request: httpx.Request) -> httpx.Response:
        asked.append(f"{request.method} {request.url.path}")
        if request.url.path == "/v1/events":
            assert dict(request.url.params) == {
                "namespace": "ai",
                "session": "s1",
                "follow": "false",
                "agent": "main",
            }
            body = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
            return httpx.Response(events_status, text=body)
        return httpx.Response(202)

    seats = session_seats.SessionSeats(
        OperatorClient(
            "http://operator", "ai", lambda _: POOL_TOKEN, httpx.MockTransport(operator)
        ),
        {},
        brief=lambda *_: "",
        probe=session_seats.probe_game,
        uid_of=session_seats.seat_uid,
    )
    session = {"name": "s1", "uid": "u1", "key": f"seat/{game_id}/alice"}
    seats._stop_session("pool", session)
    return asked


def _event(kind: str, second: int, **fields: object) -> dict:
    return {"type": kind, "time": f"2026-01-01T00:00:{second:02}Z", "turn_id": "t1", **fields}


def test_only_thinking_is_kept_and_keys_are_removed(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SEAT_MCP_TOKEN", MCP_TOKEN)
    game_id = client.post(
        "/api/games", json={"players": [{"username": "alice"}, {"username": "bob"}]}
    ).json()["game_id"]
    uid = session_seats.seat_uid(game_id, "alice")
    thought = f"attack now; uid {uid} key {FAKE_KEY} {MCP_TOKEN} {POOL_TOKEN}"
    events = [
        _event("user.message", 1, text=f"prompt with {uid}"),
        _event("agent.thinking", 2, text=thought),
        _event("agent.message", 3, text="an answer"),
        # Carries no turn, and does not end the one it sits in.
        {"type": "usage.reported", "time": "2026-01-01T00:00:03Z"},
        _event("agent.tool_use", 4, tool_use_id="c1", name="attack", input={"uid": uid}),
        _event("agent.tool_result", 5, tool_use_id="c1", text="a result"),
        _event("agent.thinking", 6, text="nothing to do"),
        _event("agent.tool_use", 7, turn_id="t2", tool_use_id="c2", name="wait"),
    ]

    assert _stop(200, events, game_id) == ["GET /v1/events", "POST /v1/sessions/ai/s1/stop"]

    first, second = store.seat_thoughts(game_id, "alice")
    assert first == {
        "time": "2026-01-01T00:00:02Z",
        "thinking": "attack now; uid <redacted> key <redacted> <redacted> <redacted>",
        "tool": {"id": "c1", "name": "attack", "time": "2026-01-01T00:00:04Z"},
    }
    # A tool call of a later turn is not what this thought led to.
    assert (second["thinking"], second["tool"]) == ("nothing to do", None)
    stored = json.dumps([first, second])
    for absent in (uid, FAKE_KEY, MCP_TOKEN, POOL_TOKEN, "prompt", "an answer", "a result"):
        assert absent not in stored


def test_a_failed_fetch_still_stops_and_logs_no_content(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    events = [_event("agent.thinking", 1, text="private thought")]
    with caplog.at_level(logging.WARNING):
        asked = _stop(503, events, "gone")

    assert asked[-1] == "POST /v1/sessions/ai/s1/stop"
    assert "seat thoughts not kept (HTTPStatusError)" in caplog.text
    assert "private thought" not in caplog.text
    assert store.seat_thoughts("gone", "alice") == []


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        ("key sk-placeholder\x00-not-a-real-key", "key <redacted>"),
        ("a task-placeholder-not-a-key", "a task-placeholder-not-a-key"),
        ("authorization: bearer placeholder-token", "authorization: bearer <redacted>"),
    ],
)
def test_credential_shapes(text: str, kept: str) -> None:
    (thought,) = extract([_event("agent.thinking", 1, text=text)], ())

    assert thought["thinking"] == kept


class _Broken(httpx.SyncByteStream):
    def __init__(self, first: bytes) -> None:
        self.first = first

    def __iter__(self) -> Iterator[bytes]:
        yield self.first
        raise httpx.ReadTimeout("fake")


def test_what_arrived_before_a_read_error_is_kept() -> None:
    kept = _event("agent.thinking", 1, text="one\u2028line")
    body = "".join(
        f"data: {json.dumps(e, ensure_ascii=False)}\n\n"
        for e in (_event("agent.tool_result", 0, text="agent.thinking"), kept)
    )
    operator = httpx.MockTransport(
        lambda _: httpx.Response(200, stream=_Broken(f"{body}data: {{".encode()))
    )
    client = OperatorClient("http://operator", "ai", lambda _: POOL_TOKEN, operator)

    assert client.events("pool", "s1") == [kept]


def test_the_document_is_noted_after_the_thinking_was_kept(client: TestClient) -> None:
    """Also when the thinking could not be read; never for a buddy."""
    steps: list[str] = []

    class Operator:
        def events(self, pool: str, name: str) -> list[dict]:
            steps.append("events")
            raise httpx.ConnectError("down")

        def stop(self, pool: str, name: str) -> None:
            steps.append("stop")

    seats = session_seats.SessionSeats(
        Operator(),  # type: ignore[arg-type]
        {},
        brief=lambda *_: "",
        probe=session_seats.probe_game,
        uid_of=session_seats.seat_uid,
        game_left=lambda game_id, player: steps.append(f"{game_id} {player}"),
    )
    seats._stop_session("pool", {"name": "s1", "uid": "u1", "key": "seat/g1/alice"})
    seats._stop_session("pool", {"name": "s2", "uid": "u2", "key": "buddy/g1/bob"})
    assert steps == ["events", "g1 alice", "stop", "stop"]


def test_a_document_that_could_not_be_noted_is_noted_on_the_next_tick() -> None:
    told: list[str] = []

    def game_left(game_id: str, player: str) -> None:
        told.append(player)
        if len(told) == 1:
            raise OSError("down")

    seats = session_seats.SessionSeats(
        None,  # type: ignore[arg-type]
        {},
        brief=lambda *_: "",
        probe=session_seats.probe_game,
        uid_of=session_seats.seat_uid,
        game_left=game_left,
    )
    seats._tell_left("g1", "alice")
    seats.tick()
    seats.tick()
    assert told == ["alice", "alice"]
