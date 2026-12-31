"""The post-game session: one agent session that reads the finished game record, reviews each
player, after writing play scripts (`session_scripts`) when those are due: until they are reported
the record holds no hidden cards, so no script is tuned to them.

The session's only tools are served at `/seat/review/mcp`. Each takes a ticket signed with
`SEAT_MCP_TOKEN` for one game, so it opens that game only, once it is over, and survives an API
restart.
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
_NO_ZONES = (
    "This record holds no hidden cards. The full record, to review from, follows after "
    "submit_scripts."
)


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


def reviewed(game_id: str) -> bool:
    """Every player has a review or a failure row."""
    archived = store.archived(game_id)
    if archived is None:
        return True
    answered = _players_with(game_id, audit.AI_REVIEW_ACTION, audit.AI_REVIEW_FAILED_ACTION)
    return set(archived.seat_uids.values()) <= answered


def _scripts_pending(game_id: str) -> bool:
    from . import session_scripts

    return session_scripts.due(game_id) and not session_scripts.reported(game_id)


def done(game_id: str) -> bool:
    """The reviews are filed, and the scripts are reported or not due."""
    from . import session_scripts  # lazy, here and below: it brings the play script checker

    return reviewed(game_id) and (
        session_scripts.reported(game_id) or not session_scripts.due(game_id)
    )


def failed(game_id: str, reason: str, invoked: bool) -> None:
    """A row for each half left missing: a failure row, which the replay shows, per player
    without a review, and why there are no scripts."""
    from . import session_scripts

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
    if session_scripts.due(game_id):  # one row per game: refused once the session reported
        session_scripts.record_outcome(game_id, reasons=f"no scripts: {reason}")


def brief(game_id: str) -> str:
    """The session's prompt, with the part on play scripts only while they are due."""
    from . import session_scripts

    text = (
        importlib.resources.files("magic_cards_model_api")
        .joinpath("docs", "review_session_brief.md")
        .read_text()
    )
    intro, first, rest = text.partition("\n## First write play scripts\n")
    scripts, then, reviews = rest.partition("\n## Review the game\n")
    if _scripts_pending(game_id):
        intro += first + scripts
    return (intro + then + reviews).format(
        ticket=ticket(game_id), game_id=game_id, max_scripts=session_scripts.MAX_SCRIPTS
    )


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
    pending = _scripts_pending(game_id)
    if pending:
        head.append(_NO_ZONES)
    for player, decklist in store.decklists(game_id).items():
        head.append(f"\ndecklist of {player}:\n{decklist.strip()}")
    flt = gamelog.LogFilter(kinds="all", board="changes")
    states = {} if pending else _zones_by_seq(game_id, [row["seq"] for row in rows])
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
    if _scripts_pending(game_id):
        return "refused: first call submit_scripts, with a reason if there are no scripts"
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
        followup="If your task has a part on play scripts and you have not submitted them, call "
        "submit_scripts once, with a reason if there are none. Then call game_record and file "
        "each missing review with post_review. Then stop.",
        done=done,
        fail=failed,
        row_done=reviewed,
    )


def _scriptable(value: str) -> str | None:
    """The ticket's game while scripts may be read from it: not yet ended from the lobby."""
    from . import session_scripts

    game_id = game_of(value)
    if game_id is None or not _finished(game_id) or not session_scripts.interactive(game_id):
        return None
    return game_id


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

    @server.tool(meta=always)
    def script_candidates(ticket: str) -> str:
        """Both decks' present scripts, the offers an AI seat passed over, the lines it played
        by hand again and again."""
        from . import seat_brief, session_scripts

        game_id = _scriptable(ticket)
        if game_id is None:
            return _REFUSED
        return session_scripts.candidates(seat_brief.decks_root(), game_id)

    @server.tool(meta=always)
    def script_format(ticket: str, part: str = "") -> str:
        """How a script is written. Without `part`: a short index with an example, naming the
        parts. With `part`: that part of the JSON Schema."""
        from .playscripts import format_parts

        return format_parts.script_format(part) if _scriptable(ticket) else _REFUSED

    @server.tool(meta=always)
    def check_scripts(ticket: str, deck: str, scripts: list[dict[str, Any]]) -> str:
        """Check drafts beside the deck's present set; nothing is stored. `scripts` is a list of
        {"name": "<play id>", "content": "<the script's JSON>"}."""
        from . import seat_brief, session_scripts

        game_id = _scriptable(ticket)
        if game_id is None:
            return _REFUSED
        return session_scripts.check(seat_brief.decks_root(), game_id, deck, scripts)

    @server.tool(meta=always)
    def submit_scripts(ticket: str, deck: str, scripts: list[dict[str, Any]], reasons: str) -> str:
        """Once, at the end: the same check again, then the scripts are stored; one refusal
        stores none. `reasons` says why, in plain lines; with an empty `scripts` it is required."""
        from . import seat_brief, session_scripts

        game_id = game_of(ticket)
        if game_id is None or not _finished(game_id):
            return _REFUSED
        # Where none are due, the record with the hidden cards was readable from the start.
        if scripts and session_scripts.interactive(game_id) and not session_scripts.due(game_id):
            return "refused: no play scripts are due for this game"
        root = seat_brief.decks_root()
        return session_scripts.submit(root, game_id, deck, scripts, reasons)

    return server
