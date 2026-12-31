"""The seat tools over HTTP, mounted at `/seat` (endpoint `/seat/mcp`) for session seats and
buddies, and the post-game session's own tools at `/seat/review/mcp` (`session_review`).

While the lobby's seats are Sessions (`AI_SEAT_MODE=session`) the seats also get the play
script tools, `post_reflection` and, for a match, `post_sideboarding`, and
`GET /seat/scripts/export` (`session_scripts`) answers without a bearer: the public route denies
`/seat`.

The same tools as `mcp.py`, behind their own bearer token (`SEAT_MCP_TOKEN`). Only the MCP
gateway of the session operator holds it, and names the calling Session in
`X-Aaso-Session-Uid`: a seat uid is bound to the first Session that uses it, so a seat that
learns another's uid still cannot read its hand.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import logging
import os
import re
import threading
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp_types import CallToolResult, TextContent
from starlette.responses import JSONResponse

from . import compact_answer, session_review, session_seats
from .mcp import build_server
from .seatkit import MAX_WAIT_SECONDS, Seats
from .sim.server import SimAuth
from .visibility import SIM_OWNER

logger = logging.getLogger(__name__)

SESSION_UID_HEADER = "x-aaso-session-uid"
#: Tools no session has: the seat pair and the play scripts.
REMOVED_TOOLS = (
    "pass_baton",
    "await_baton",
    "stage_script",
    "run_script",
    "list_scripts",
    "prepare",
)
#: The play script tools a lobby seat Session has on top.
SCRIPT_TOOLS = ("run_script", "list_scripts", "prepare")
#: A session seat's waits keep waiting when the call leaves `max_seconds` out.
WAIT_TOOLS = ("wait_for_priority", "pass_until")
GUIDES_REFRESH_SECONDS = 3600.0
#: How often a long wait tells the client it is alive; the gateway and Claude Code both end a
#: call that sends nothing for long.
HEARTBEAT_SECONDS = 15.0


def _lobby_sessions() -> bool:
    from .ai_seat import ai_seat_mode

    return ai_seat_mode() == session_seats.MECHANISM


def _token() -> str | None:
    return os.environ.get("SEAT_MCP_TOKEN") or None


def _is_seat_uid(uid: str) -> bool:
    from .app import find_seat

    try:
        find_seat(uid)
    except KeyError:
        return False
    return True


def _is_advisor(uid: str) -> bool:
    from .app import find_seat

    return find_seat(uid)["role"] == "advisor"


def _refused(reason: str) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=reason)], is_error=True)


async def _beat(context: Any, every: float) -> None:
    for count in itertools.count(1):
        await asyncio.sleep(every)
        await context.report_progress(count, message="waiting")


#: The tool arguments that may name a player as a target or a defender.
_PLAYER_ARGUMENTS = ("targets", "target", "attackers", "usernames")
_PLAYER_WORD = re.compile(r"(?<![\w-])(me|opponent)(?![\w-])")


def _spell_players(uid: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """In a simulator match, whose player names are neutral, `me` and `opponent` in a target or
    defender mean the calling seat and the other one."""
    from .app import find_seat
    from .store import store

    try:
        seat = find_seat(uid)
    except KeyError:
        return arguments
    game_id, me = seat["game_id"], seat["player"]
    if store.owner_user_id(game_id) != SIM_OWNER:
        return arguments
    other = next(name for name in store.seat_uids(game_id).values() if name != me)
    words = {"me": me, "opponent": other}
    return {
        key: _PLAYER_WORD.sub(lambda m: words[m[1]], value)
        if key in _PLAYER_ARGUMENTS and isinstance(value, str)
        else value
        for key, value in arguments.items()
    }


#: What a guard answers for a call: the refusal text, or what to run when the call ends.
Guard = Callable[[str, Any], Awaitable[str | Callable[[], None]]]


async def _session_guard(
    uid: str, context: Any, known: Callable[[str], bool] = _is_seat_uid
) -> str | Callable[[], None]:
    """A session seat: the uid, or a ticket, is bound to the first Session that uses it."""
    session_uid = (context.headers or {}).get(SESSION_UID_HEADER)
    if not session_uid:
        return "refused: this server answers agent sessions only"
    manager = session_seats.manager()
    if not manager.is_bound(uid, session_uid):
        if not await asyncio.to_thread(known, uid):
            return "refused: unknown player_uid"
        if not manager.bind(uid, session_uid):
            return "refused: that player_uid does not belong to this session"
    manager.call_started(uid)
    return lambda: manager.call_ended(uid)


def _compact(name: str, uid: str, result: Any) -> Any:
    """The answer's JSON as short text. An `InputRequiredResult` has no content and passes.
    The call's action has landed by now, so a failure here gives back the answer as it was."""
    if not isinstance(result, CallToolResult):
        return result
    try:
        content = [
            TextContent(type="text", text=compact_answer.render(name, uid, c.text))
            if isinstance(c, TextContent)
            else c
            for c in result.content
        ]
    except Exception as exc:
        # The type only: a message or traceback could carry the uid or the answer.
        logger.error("compact answer failed name=%s error=%s", name, type(exc).__name__)
        return result
    return result.model_copy(update={"content": content})


def _log_answer(name: str, uid: str, result: Any) -> None:
    """The size of what the model gets back; never the whole uid. The call's action has
    landed by now, so this never fails it."""
    from .app import find_seat

    try:
        game_id = find_seat(uid)["game_id"]
        content = getattr(result, "content", ())  # an `input_required` answer has none
        chars = sum(len(c.text) for c in content if isinstance(c, TextContent))
        logger.info("answer name=%s game=%s seat=%s chars=%d", name, game_id, uid[:8], chars)
    except KeyError:
        return
    except Exception as exc:
        logger.error("answer log failed name=%s error=%s", name, type(exc).__name__)


def post_reflection_note(uid: str, answers: dict[str, str]) -> str:
    """A session seat's one look back at its finished game."""
    from fastapi import HTTPException

    from .app import find_seat, record_reflection

    seat = find_seat(uid)
    game_id, player = seat["game_id"], seat["player"]
    if not session_seats.takes_note(game_id):
        return "refused: only a lobby game or a match that counts for scores takes a note"
    if seat["role"] != "seat":
        return "refused: the note is the seat's own"
    if not session_seats.note_pending(game_id, player):
        return "refused: this seat already filed its note"
    answers = {key: value.replace(uid, "<redacted>").strip() for key, value in answers.items()}
    if not all(answers.values()):
        return "refused: answer all four"
    try:
        record_reflection(game_id, player, uid, **answers)
    except HTTPException as exc:
        return f"refused: {exc.detail}"
    return "filed"


def post_sideboarding_answer(
    uid: str, cards_out: str, cards_in: str, play_first: bool | None
) -> str:
    """A match's AI seat answering how it goes into the next game."""
    from . import match_ai
    from .app import find_seat

    seat = find_seat(uid)
    if seat["role"] != "seat":
        return "refused: the answer is the seat's own"
    return match_ai.answer(seat["game_id"], seat["player"], cards_out, cards_in, play_first)


def _add_after_game_tools(server: MCPServer) -> None:
    @server.tool()
    def post_sideboarding(
        player_uid: str, cards_out: str = "", cards_in: str = "", play_first: bool | None = None
    ) -> str:
        """Only when asked between the games of a match, once: the swaps, one `2 Card Name`
        per line, and whether you play first."""
        return post_sideboarding_answer(player_uid, cards_out, cards_in, play_first)

    @server.tool()
    def post_reflection(
        player_uid: str, decided: str, worst_decision: str, surprised: str, differently: str
    ) -> str:
        """Once, after the game is over: your look back. What decided the game, your worst
        decision, what surprised you, and what you would do differently."""
        answers = {"decided": decided, "worst_decision": worst_decision}
        answers |= {"surprised": surprised, "differently": differently}
        return post_reflection_note(player_uid, answers)


def build_seat_server(
    seats: Seats,
    *,
    wait_seconds: float,
    guard: Guard = _session_guard,
    removed: tuple[str, ...] = (*REMOVED_TOOLS, "stage_advice"),
    extra: Callable[[MCPServer], None] | None = None,
) -> MCPServer:
    """The seat tools, every call admitted by `guard` on its `player_uid`; a tool added later
    with no `player_uid` argument is open."""
    server = build_server(seats, idle_reissue_seconds=wait_seconds, with_prepare=True)
    for name in removed:
        server.remove_tool(name)
    if extra is not None:
        extra(server)
    tools = server._tool_manager.list_tools()
    for tool in tools:
        # A str answer would otherwise come a second time, wrapped as structured content.
        tool.fn_metadata.output_schema = None
        # No session holds a baton (`pass_baton` is removed above).
        tool.parameters["properties"].pop("baton", None)
        if tool.name in WAIT_TOOLS:
            tool.parameters["properties"]["max_seconds"]["default"] = MAX_WAIT_SECONDS
    seat_tools = {tool.name for tool in tools}
    call = server.call_tool

    async def guarded(name: str, arguments: dict[str, Any], context: Any = None) -> Any:
        if name not in seat_tools:
            return await call(name, arguments, context)
        uid = str(arguments.get("player_uid") or "").strip()
        admitted = await guard(uid, context)
        if isinstance(admitted, str):
            return _refused(admitted)
        beat = asyncio.create_task(_beat(context, HEARTBEAT_SECONDS))
        try:
            # A buddy shares the seats' server, and an inline script would file a proposal.
            if name in SCRIPT_TOOLS and await asyncio.to_thread(_is_advisor, uid):
                return _refused("refused: play scripts are for seats, not buddies")
            arguments = await asyncio.to_thread(_spell_players, uid, arguments)
            if name in WAIT_TOOLS:
                arguments = {"max_seconds": MAX_WAIT_SECONDS, **arguments}
            result = await call(name, {**arguments, "player_uid": uid}, context)
            result = await asyncio.to_thread(_compact, name, uid, result)
            await asyncio.to_thread(_log_answer, name, uid, result)
            return result
        finally:
            beat.cancel()
            admitted()

    server.call_tool = guarded  # type: ignore[method-assign]
    return server


def _ticketed(server: MCPServer, known: Callable[[str], bool]) -> MCPServer:
    """Every call of `server` names a ticket `known` to this server, bound to one Session."""
    call = server.call_tool

    async def guarded(name: str, arguments: dict[str, Any], context: Any = None) -> Any:
        ticket = str(arguments.get("ticket") or "").strip()
        admitted = await _session_guard(ticket, context, known)
        if isinstance(admitted, str):
            return _refused(admitted.replace("player_uid", "ticket"))
        try:
            return await call(name, {**arguments, "ticket": ticket}, context)
        finally:
            admitted()

    server.call_tool = guarded  # type: ignore[method-assign]
    return server


def wait_seconds() -> float:
    return float(os.environ.get("SEAT_WAIT_SECONDS") or 270)


def seats_client() -> Seats:
    api = os.environ.get("SEAT_MCP_API_URL") or "http://127.0.0.1:8000"
    return Seats(api, None, resolve_by_uid=True)


class ToolMount:
    """ASGI app for a mounted seat-tool server, built per lifespan entry like `SimMount`."""

    def __init__(
        self,
        token: Callable[[], str | None],
        disabled: str,
        build: Callable[[], MCPServer],
    ) -> None:
        self._token = token
        self._disabled = disabled
        self._build = build
        self._current: Any = None

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if self._current is not None:
            await self._current(scope, receive, send)
        elif scope["type"] == "http":
            await SimAuth._reply(send, 503, {"error": self._disabled})

    def lifespan(self, inner: Callable[[Any], Any]) -> Callable[[Any], Any]:
        """`inner`'s lifespan, plus this mount when its token is set."""

        @asynccontextmanager
        async def run(app: Any) -> AsyncIterator[None]:
            async with inner(app):
                if self._token() is None:
                    yield
                    return
                async with self._serving():
                    yield

        return run

    def _servers(self) -> dict[str, MCPServer]:
        """The servers of this mount by endpoint path; `/mcp` also answers any other path."""
        return {"/mcp": self._build()}

    @contextlib.asynccontextmanager
    async def _serving(self) -> AsyncIterator[None]:
        apps = {
            path: server.streamable_http_app(
                stateless_http=True,
                json_response=False,
                streamable_http_path=path,
                transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
            )
            for path, server in self._servers().items()
        }

        async def route(scope: Any, receive: Any, send: Any) -> None:
            path = scope.get("path", "").removeprefix(scope.get("root_path", ""))
            await apps.get(path, apps["/mcp"])(scope, receive, send)

        async with contextlib.AsyncExitStack() as stack:
            for app in apps.values():
                await stack.enter_async_context(app.router.lifespan_context(app))
            self._current = SimAuth(route, self._token, self._disabled)
            try:
                yield
            finally:
                self._current = None


def _keep_guides(closing: threading.Event, refresh: bool) -> None:
    from . import seat_brief

    seat_brief.clone_guides()
    while refresh and not closing.wait(GUIDES_REFRESH_SECONDS):
        seat_brief.clone_guides()


class SeatMount(ToolMount):
    """`/seat`: the session seats' tools, plus the seat monitor wherever Sessions can be seats
    (session mode, or a simulator match in any lobby mode)."""

    def __init__(self) -> None:
        super().__init__(_token, "seat tools are not configured", self._server)

    @staticmethod
    def _server() -> MCPServer:
        lobby = _lobby_sessions()
        removed = tuple(t for t in REMOVED_TOOLS if not (lobby and t in SCRIPT_TOOLS))
        server = build_seat_server(
            seats_client(),
            wait_seconds=wait_seconds(),
            removed=removed,
            extra=_add_after_game_tools,
        )
        for tool in server._tool_manager.list_tools():
            tool.meta = {**(tool.meta or {}), "anthropic/alwaysLoad": True}
        return server

    def _servers(self) -> dict[str, MCPServer]:
        review = _ticketed(
            session_review.build_server(), lambda t: session_review.game_of(t) is not None
        )
        return {**super()._servers(), "/review/mcp": review}

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        path = scope.get("path", "").removeprefix(scope.get("root_path", ""))
        export = scope["type"] == "http" and path == "/scripts/export"
        if export and scope.get("method") == "GET" and _lobby_sessions():
            from . import session_scripts

            sets = await asyncio.to_thread(session_scripts.export_sets)
            await JSONResponse(sets)(scope, receive, send)
            return
        await super().__call__(scope, receive, send)

    @contextlib.asynccontextmanager
    async def _serving(self) -> AsyncIterator[None]:
        from . import lobby, player_upload

        monitor = None
        closing = threading.Event()
        session_mode = _lobby_sessions()
        if session_mode or os.environ.get("SESSION_OPERATOR_URL"):
            threading.Thread(target=_keep_guides, args=(closing, session_mode), daemon=True).start()
            monitor = session_seats.manager()
            monitor.run(float(os.environ.get("SEAT_MONITOR_SECONDS") or 10))
            lobby.resume_after_game()
            settings = player_upload.Settings.from_env(os.environ)
            uploader = None
            if settings:
                seats = monitor
                uploader = player_upload.Uploader(
                    settings, lambda game: seats.after_pending(game) or seats.holds(game)
                )
            threading.Thread(
                target=player_upload.run, args=(closing, uploader), daemon=True
            ).start()
        try:
            async with super()._serving():
                yield
        finally:
            closing.set()
            if monitor is not None:
                monitor.close()


mount = SeatMount()
