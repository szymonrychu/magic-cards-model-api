"""The post-game review, written by one agent session that reads the finished game record.

The session's only tools are `game_record` and `post_review`, at `/seat/review/mcp`. Its
`player_uid` is a ticket signed with `SEAT_MCP_TOKEN` for one game, so it reads that game
only and survives an API restart.
"""

from __future__ import annotations

import hashlib
import hmac
import importlib.resources
import os
from typing import Any

from mcp.server.mcpserver import MCPServer

from . import audit
from .sim import gamelog

#: What one `game_record` answer may hold; the newest part of a longer game is kept.
RECORD_MAX_CHARS = 120_000
_TICKET_PREFIX = "review"


def _signature(game_id: str) -> str:
    key = (os.environ.get("SEAT_MCP_TOKEN") or "").encode()
    return hmac.new(key, f"review/{game_id}".encode(), hashlib.sha256).hexdigest()[:32]


def ticket(game_id: str) -> str:
    return f"{_TICKET_PREFIX}:{game_id}:{_signature(game_id)}"


def game_of(value: str) -> str | None:
    """The game a ticket opens, or `None` for anything this server did not sign."""
    prefix, _, rest = value.partition(":")
    game_id, _, signature = rest.rpartition(":")
    if prefix != _TICKET_PREFIX or not game_id or not os.environ.get("SEAT_MCP_TOKEN"):
        return None
    return game_id if hmac.compare_digest(signature, _signature(game_id)) else None


def reviewed(game_id: str) -> bool:
    from .repository import RECENT_RECORDS_WINDOW
    from .store import store

    rows = store.recent_records(game_id, RECENT_RECORDS_WINDOW)
    return any(row["payload"].get("action") == audit.AI_REVIEW_ACTION for row in rows)


def brief(game_id: str) -> str:
    text = (
        importlib.resources.files("magic_cards_model_api")
        .joinpath("docs", "review_session_brief.md")
        .read_text()
    )
    return text.format(uid=ticket(game_id), game_id=game_id)


def record_text(game_id: str) -> str:
    from .sim.claude import ClaudeMatchManager
    from .store import store

    ledger = ClaudeMatchManager._read_ledger(game_id)
    if ledger is None:
        return "The game record cannot be read."
    rows, _, names = ledger
    archived = store.archived(game_id)
    secrets = [*(archived.seat_uids if archived is not None else {}), store.admin_key(game_id)]

    def scrub(text: str) -> str:
        for secret in secrets:
            if secret:
                text = text.replace(secret, "<redacted>")
        return text

    flt = gamelog.LogFilter(kinds="all", board="changes")
    body = "\n".join(line.text for line in gamelog.project(rows, names, flt, scrub=scrub))
    if len(body) > RECORD_MAX_CHARS:
        body = "[earlier part cut]\n" + body[-RECORD_MAX_CHARS:]
    ending = next(
        (r["payload"] for r in reversed(rows) if r["payload"]["action"] == audit.GAME_OVER_ACTION),
        None,
    )
    players = sorted(set(archived.seat_uids.values())) if archived is not None else []
    head = [
        f"players: {', '.join(players)}",
        f"result: {ending['detail'].get('note') if ending else 'not recorded'}",
    ]
    for player, decklist in (store.decklists(game_id) or {}).items():
        head.append(f"\ndecklist of {player}:\n{decklist.strip()}")
    return scrub("\n".join(head)) + "\n\n" + body


def post(game_id: str, player: str, text: str, turning_points: dict[str, Any]) -> str:
    from .store import store

    archived = store.archived(game_id)
    if archived is None or player not in archived.seat_uids.values():
        return f"refused: {player!r} did not play in this game"
    if not text.strip():
        return "refused: the review is empty"
    audit.record(
        game_id,
        audit.AI_REVIEW_ACTION,
        player=player,
        text=text,
        turning_points=turning_points,
    )
    return "filed"


def build_server() -> MCPServer:
    server = MCPServer(name="mtg-review")
    always = {"anthropic/alwaysLoad": True, "anthropic/maxResultSizeChars": 200_000}

    @server.tool(meta=always)
    def game_record(player_uid: str) -> str:
        """The finished game: result, both decklists and every action with its reason."""
        game_id = game_of(player_uid)
        return record_text(game_id) if game_id else "refused: unknown player_uid"

    @server.tool(meta=always)
    def post_review(
        player_uid: str,
        player: str,
        text: str,
        turning_points: dict[str, list[dict[str, Any]]] | None = None,
    ) -> str:
        """File your review of one player's play, once per player. `turning_points` is
        `{<player>: [{"turn": 3, "action": "...", "why": "..."}]}`."""
        game_id = game_of(player_uid)
        if game_id is None:
            return "refused: unknown player_uid"
        return post(game_id, player, text, turning_points or {})

    return server
