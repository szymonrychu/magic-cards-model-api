"""The seat tools over HTTP, mounted at `/seat` (endpoint `/seat/mcp`) for session seats.

The same tools as `mcp.py`, behind their own bearer token (`SEAT_MCP_TOKEN`). Only the MCP
gateway of the session operator holds it, and names the calling Session in
`X-Aaso-Session-Uid`: a seat uid is bound to the first Session that uses it, so a seat that
learns another's uid still cannot read its hand.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import os
import threading
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp_types import CallToolResult, TextContent

from . import session_review, session_seats
from .mcp import build_server
from .seatkit import Seats
from .sim.server import SimAuth

SESSION_UID_HEADER = "x-aaso-session-uid"
#: Tools no session has: the play scripts. `stage_advice` is the buddy's; the seat Agents
#: deny it.
REMOVED_TOOLS = (
    "stage_script",
    "run_script",
    "list_scripts",
)
#: How often a long wait tells the client it is alive; the gateway and Claude Code both end a
#: call that sends nothing for long.
HEARTBEAT_SECONDS = 15.0


def _token() -> str | None:
    return os.environ.get("SEAT_MCP_TOKEN") or None


def _is_seat_uid(uid: str) -> bool:
    from .app import find_seat

    try:
        find_seat(uid)
    except KeyError:
        return False
    return True


def _is_review_ticket(uid: str) -> bool:
    return session_review.game_of(uid) is not None


def _refused(reason: str) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=reason)], is_error=True)


async def _beat(context: Any, every: float) -> None:
    for count in itertools.count(1):
        await asyncio.sleep(every)
        await context.report_progress(count, message="waiting")


def build_seat_server(seats: Seats, *, wait_seconds: float) -> MCPServer:
    server = build_server(seats, idle_reissue_seconds=wait_seconds)
    for name in REMOVED_TOOLS:
        server.remove_tool(name)
    for tool in server._tool_manager.list_tools():
        tool.meta = {**(tool.meta or {}), "anthropic/alwaysLoad": True}
    return _bound_to_session(server, _is_seat_uid)


def _bound_to_session(server: MCPServer, known: Callable[[str], bool]) -> MCPServer:
    """Every tool call names its Session, and a uid stays with the first one that used it."""
    call = server.call_tool

    async def guarded(name: str, arguments: dict[str, Any], context: Any = None) -> Any:
        session_uid = (context.headers or {}).get(SESSION_UID_HEADER)
        uid = str(arguments.get("player_uid") or "").strip()
        if not session_uid:
            return _refused("refused: this server answers agent sessions only")
        manager = session_seats.manager()
        if not manager.is_bound(uid, session_uid):
            if not await asyncio.to_thread(known, uid):
                return _refused("refused: unknown player_uid")
            if not manager.bind(uid, session_uid):
                return _refused("refused: that player_uid does not belong to this session")
        manager.call_started(uid)
        beat = asyncio.create_task(_beat(context, HEARTBEAT_SECONDS))
        try:
            return await call(name, {**arguments, "player_uid": uid}, context)
        finally:
            beat.cancel()
            manager.call_ended(uid)

    server.call_tool = guarded  # type: ignore[method-assign]
    return server


class SeatMount:
    """ASGI app for `app.mount("/seat", ...)`, built per lifespan entry like `SimMount`."""

    def __init__(self) -> None:
        self._current: Any = None

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if self._current is not None:
            await self._current(scope, receive, send)
        elif scope["type"] == "http":
            await SimAuth._reply(send, 503, {"error": "seat tools are not configured"})

    def lifespan(self, inner: Callable[[Any], Any]) -> Callable[[Any], Any]:
        """`inner`'s lifespan, plus this mount and the seat monitor in session mode."""

        @asynccontextmanager
        async def run(app: Any) -> AsyncIterator[None]:
            async with inner(app):
                if _token() is None:
                    yield
                    return
                async with self._serving():
                    yield

        return run

    @contextlib.asynccontextmanager
    async def _serving(self) -> AsyncIterator[None]:
        from . import ai_seat, seat_brief

        api = os.environ.get("SEAT_MCP_API_URL") or "http://127.0.0.1:8000"
        server = build_seat_server(
            Seats(api, None, resolve_by_uid=True),
            wait_seconds=float(os.environ.get("SEAT_WAIT_SECONDS") or 600),
        )
        review = _bound_to_session(session_review.build_server(), _is_review_ticket)
        starlette_app, review_app = (
            mounted.streamable_http_app(
                stateless_http=True,
                json_response=False,
                streamable_http_path=path,
                transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
            )
            for mounted, path in ((server, "/mcp"), (review, "/review/mcp"))
        )
        monitor = None
        if ai_seat.ai_seat_mode() == session_seats.MECHANISM:
            threading.Thread(target=seat_brief.clone_guides, daemon=True).start()
            monitor = session_seats.manager()
            monitor.run(float(os.environ.get("SEAT_MONITOR_SECONDS") or 10))
        async def route(scope: Any, receive: Any, send: Any) -> None:
            path = scope.get("path", "").removeprefix(scope.get("root_path", ""))
            target = review_app if path.startswith("/review/") else starlette_app
            await target(scope, receive, send)

        async with (
            starlette_app.router.lifespan_context(starlette_app),
            review_app.router.lifespan_context(review_app),
        ):
            self._current = SimAuth(route, _token, "seat tools disabled")
            try:
                yield
            finally:
                self._current = None
                if monitor is not None:
                    monitor.close()


mount = SeatMount()
