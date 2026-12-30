"""The post-game review, written by one agent session that reads the finished game record.

The session's only tools are `game_record` and `post_review`, at `/seat/review/mcp`. Both take a
ticket signed with `SEAT_MCP_TOKEN` for one game, so it opens that game only, once it is over,
and survives an API restart.
"""

from __future__ import annotations

import hashlib
import hmac
import importlib.resources
import logging
import os
from collections import OrderedDict
from typing import Any

from mcp.server.mcpserver import MCPServer

from . import audit, review_zones
from .repository import RECENT_RECORDS_WINDOW, ArchivedGame
from .session_seats import AfterGame
from .sim import gamelog
from .store import store

logger = logging.getLogger(__name__)

KIND = "review"
POOL = "play-magic-review"
#: What one `game_record` answer holds; a longer game has more parts.
RECORD_PART_CHARS = 120_000
_REFUSED = "refused: unknown ticket, or its game is not over"


def _signature(game_id: str) -> str:
    key = (os.environ.get("SEAT_MCP_TOKEN") or "").encode()
    return hmac.new(key, f"{KIND}/{game_id}".encode(), hashlib.sha256).hexdigest()[:32]


def ticket(game_id: str) -> str:
    return f"{KIND}:{game_id}:{_signature(game_id)}"


def game_of(value: str) -> str | None:
    """The game a ticket was signed for, or `None` for anything this server did not sign."""
    prefix, _, rest = value.partition(":")
    game_id, _, signature = rest.rpartition(":")
    if prefix != KIND or not game_id or not os.environ.get("SEAT_MCP_TOKEN"):
        return None
    same = hmac.compare_digest(signature.encode(), _signature(game_id).encode())
    return game_id if same else None


def _finished(game_id: str) -> ArchivedGame | None:
    archived = store.archived(game_id)
    if archived is None or archived.game is None or not archived.game.is_over:
        return None
    return archived


def _players_with(game_id: str, *actions: str) -> set[str]:
    return {
        row["payload"]["detail"].get("player")
        for row in store.recent_records(game_id, RECENT_RECORDS_WINDOW)
        if row["payload"].get("action") in actions
    }


def done(game_id: str) -> bool:
    """Every player has a review or a failure row."""
    archived = store.archived(game_id)
    if archived is None:
        return True
    answered = _players_with(game_id, audit.AI_REVIEW_ACTION, audit.AI_REVIEW_FAILED_ACTION)
    return set(archived.seat_uids.values()) <= answered


def failed(game_id: str, reason: str, invoked: bool) -> None:
    """A failure row, which the replay shows, for each player left without a review."""
    archived = store.archived(game_id)
    if archived is None:
        return
    answered = _players_with(game_id, audit.AI_REVIEW_ACTION, audit.AI_REVIEW_FAILED_ACTION)
    for player in sorted(set(archived.seat_uids.values()) - answered):
        audit.record(
            game_id,
            audit.AI_REVIEW_FAILED_ACTION,
            player=player,
            stage="generate",
            reason=reason,
            invoked=invoked,
        )


def brief(game_id: str) -> str:
    text = (
        importlib.resources.files("magic_cards_model_api")
        .joinpath("docs", "review_session_brief.md")
        .read_text()
    )
    return text.format(ticket=ticket(game_id), game_id=game_id)


_ZONES: OrderedDict[str, dict[int, review_zones.Zones]] = OrderedDict()
_ZONES_GAMES = 4


def _zones_by_seq(game_id: str, seqs: list[int]) -> dict[int, review_zones.Zones]:
    """Built once per finished game, not once per part."""
    from .app import _review_frame_views  # lazy: it imports this module through `seat_mcp`

    cached = _ZONES.get(game_id)
    if cached is None:
        try:
            cached = _review_frame_views(game_id, seqs, keep=review_zones.zones)
        except Exception as exc:  # noqa: BLE001 - the record stands without its zones
            logger.warning("review zones of game %s failed (%s)", game_id, type(exc).__name__)
            cached = {}
        _ZONES[game_id] = cached
        while len(_ZONES) > _ZONES_GAMES:
            _ZONES.popitem(last=False)
    return cached


def record_text(game_id: str, part: int = 1) -> str:
    from .sim.claude import ClaudeMatchManager

    archived = _finished(game_id)
    ledger = ClaudeMatchManager._read_ledger(game_id)
    if archived is None or ledger is None:
        return "refused: the game record cannot be read"
    rows, _, names = ledger
    secrets = [*archived.seat_uids, archived.admin_key, *store.advisor_uids(game_id)]
    ending = next(
        (r["payload"] for r in reversed(rows) if r["payload"]["action"] == audit.GAME_OVER_ACTION),
        None,
    )
    head = [
        f"players: {', '.join(sorted(set(archived.seat_uids.values())))}",
        f"result: {ending['detail'].get('note') if ending else 'not recorded'}",
    ]
    for player, decklist in store.decklists(game_id).items():
        head.append(f"\ndecklist of {player}:\n{decklist.strip()}")
    flt = gamelog.LogFilter(kinds="all", board="changes")
    states = _zones_by_seq(game_id, [row["seq"] for row in rows])
    body = "\n".join(review_zones.weave(gamelog.project(rows, names, flt), states))
    text = "\n".join(head) + "\n\n" + body
    for secret in secrets:
        if secret:
            text = text.replace(secret, "<redacted>")
    parts = range(0, len(text), RECORD_PART_CHARS)
    if not 1 <= part <= len(parts):
        return f"refused: this record has {len(parts)} part(s)"
    start = parts[part - 1]
    return f"part {part} of {len(parts)}\n{text[start : start + RECORD_PART_CHARS]}"


def post(game_id: str, player: str, text: str, turning_points: dict[str, Any]) -> str:
    archived = _finished(game_id)
    if archived is None:
        return _REFUSED
    if player not in archived.seat_uids.values():
        return f"refused: {player!r} did not play in this game"
    if player in _players_with(game_id, audit.AI_REVIEW_ACTION):
        return f"refused: {player!r} already has a review"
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


def after_game(pool: str = POOL) -> AfterGame:
    return AfterGame(
        KIND,
        pool,
        brief=brief,
        followup="File each missing review with post_review, then stop.",
        done=done,
        fail=failed,
    )


def build_server() -> MCPServer:
    server = MCPServer(name="mtg-review")
    always = {"anthropic/alwaysLoad": True, "anthropic/maxResultSizeChars": 500_000}

    @server.tool(meta=always)
    def game_record(ticket: str, part: int = 1) -> str:
        """The finished game: result, decklists and every action with its reason. The first
        line says how many parts there are."""
        game_id = game_of(ticket)
        return record_text(game_id, part) if game_id else _REFUSED

    @server.tool(meta=always)
    def post_review(
        ticket: str,
        player: str,
        text: str,
        turning_points: dict[str, list[dict[str, Any]]] | None = None,
    ) -> str:
        """File your review of one player's play, once per player. `turning_points` is
        `{<player>: [{"turn": 3, "action": "...", "why": "..."}]}`."""
        game_id = game_of(ticket)
        return post(game_id, player, text, turning_points or {}) if game_id else _REFUSED

    return server
