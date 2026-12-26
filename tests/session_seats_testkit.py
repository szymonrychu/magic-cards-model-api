"""A fake session operator, and session-seat mode over it."""

from __future__ import annotations

import json
from typing import Any

import httpx

from magic_cards_model_api import session_seats
from magic_cards_model_api.agent_operator import OperatorClient

POOL = "play-magic-seat"


class FakeOperator:
    def __init__(self) -> None:
        self.posts: list[dict[str, Any]] = []
        self.sessions: list[dict[str, Any]] = []
        self.stopped: list[str] = []
        self.token = "old"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.headers["authorization"] != f"Bearer {self.token}":
            return httpx.Response(404)
        path = request.url.path
        if path == "/v1/messages":
            body = json.loads(request.content)
            self.posts.append(body)
            if any(s["key"] == body["key"] for s in self.sessions):
                return httpx.Response(202, json={"session": "s", "state": "pending"})
            name = f"session-{len(self.posts)}"
            self.sessions.append(
                {
                    "name": name,
                    "uid": f"u-{name}",
                    "key": body["key"],
                    "phase": "Running",
                    "pool": body["pool"],
                }
            )
            return httpx.Response(202, json={"session": "", "item": "i", "state": "queued"})
        if path == "/v1/sessions":
            pool = request.url.params["pool"]
            listed = [s for s in self.sessions if s.get("pool", POOL) == pool]
            return httpx.Response(200, json={"sessions": listed})
        if path.endswith("/stop"):
            name = path.split("/")[-2]
            self.stopped.append(name)
            self.sessions = [s for s in self.sessions if s["name"] != name]
            return httpx.Response(202)
        return httpx.Response(404)


def fake_seats(operator: FakeOperator, **kwargs: Any) -> session_seats.SessionSeats:
    """A manager over `operator` that knows the pool of the deployment default and of
    every other pair the tests start seats with."""
    from magic_cards_model_api.seat_brief import build

    pools = session_seats.pools_from_env(
        {
            "SEAT_POOLS": f"claude-opus-5-5/low={POOL},claude-sonnet-5/high={POOL}-sonnet,"
            f"claude-opus-5/medium={POOL}-opus"
        }
    )
    return session_seats.SessionSeats(
        OperatorClient(
            "http://operator", "ai", lambda pool: operator.token, httpx.MockTransport(operator)
        ),
        pools,
        brief=build,
        probe=session_seats.probe_game,
        uid_of=session_seats.seat_uid,
        **kwargs,
    )
