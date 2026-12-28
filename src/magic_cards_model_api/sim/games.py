"""Read-only access to finished play-magic games for `/sim/mcp`.

Only a game past the review's own post-game gate (`app._post_game`: over, or ended) is ever
answered. Seat uids are credentials and players write free text, so every string leaving here
is scrubbed. `app` is imported lazily: it mounts the sim server.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from magic_cards_model_api import audit, review, visibility
from magic_cards_model_api.repository import ArchivedGame
from magic_cards_model_api.sim import gamelog
from magic_cards_model_api.sim.claude import ClaudeMatchManager
from magic_cards_model_api.sim.manager import SimRefused
from magic_cards_model_api.sim.redact import REDACTED

#: Every uid and admin key is a `uuid4().hex`; card ids are hyphenated and never match.
_HEX_CREDENTIAL = re.compile(r"[0-9a-fA-F]{32,}")
_REFUSED = "no finished game with that id (unknown, or still in progress)"


def _finished(game_id: str) -> ArchivedGame | None:
    """The game, if it is a finished (or ended) one that is not a simulator match."""
    from magic_cards_model_api.app import _gate_entries, _post_game
    from magic_cards_model_api.store import store

    archived = store.archived(game_id)
    if archived is None or archived.owner_user_id == visibility.SIM_OWNER:
        return None
    return archived if _post_game(archived, _gate_entries(archived)) else None


def _scrubber(archived: ArchivedGame) -> Callable[[str], str]:
    secrets = [s for s in (*archived.seat_uids, archived.admin_key) if s]

    def scrub(text: str) -> str:
        for secret in secrets:
            text = text.replace(secret, REDACTED)
        return _HEX_CREDENTIAL.sub(REDACTED, text)

    return scrub


def _scrubbed(value: Any, scrub: Callable[[str], str]) -> Any:
    """`gamelog.scrub_values`, dict keys included: request bodies are kept as sent."""
    if isinstance(value, dict):
        return {_scrubbed(k, scrub): _scrubbed(v, scrub) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_scrubbed(v, scrub) for v in value]
    return scrub(value) if isinstance(value, str) else value


def _summary(archived: ArchivedGame) -> dict[str, Any]:
    game = archived.game
    if game is not None:
        players = [player.username for player in game.players]
        winner, drawn = game.winner, game.drawn
        turns = game.turn.turn_number if game.turn else None
    else:  # this build cannot decode the board: the ledger's `game_over` row, if any
        ending = review.ending_of(audit.entries(archived.game_id)) or {}
        detail = ending.get("detail") or {}
        players = sorted(set(archived.seat_uids.values()))
        winner, drawn, turns = detail.get("winner"), detail.get("drawn"), ending.get("turn")
    body = {"players": players, "decks": archived.decklists, "winner": winner}
    return {
        "game_id": archived.game_id,
        "created_at": archived.created_at,
        "ended_at": archived.deleted_at,
        **_scrubbed(body, _scrubber(archived)),
        "drawn": drawn,
        "turns": turns,
    }


def _newest_first(before: str | None) -> list[str]:
    from magic_cards_model_api.store import store

    ids = store.ids_since(None)[::-1]
    if before is None:
        return ids
    if before not in ids:
        raise SimRefused("before must be a next_before of an earlier answer")
    return ids[ids.index(before) + 1 :]


def list_games(limit: int, before: str | None) -> dict[str, Any]:
    limit = max(1, min(int(limit), 20))
    found: list[dict[str, Any]] = []
    for game_id in _newest_first(before):
        if (archived := _finished(game_id)) is None:
            continue
        found.append(_summary(archived))
        if len(found) == limit:
            return {"games": found, "next_before": game_id}
    return {"games": found, "next_before": None}


def game_log(
    game_id: str, since_seq: int, limit: int, turn: int | str | None, kinds: str, board: str
) -> dict[str, Any]:
    limit = max(1, min(int(limit), 500))
    since_seq = max(0, int(since_seq))
    try:
        parsed = gamelog.parse_filter(turn, None, kinds, True, board, limit)
    except ValueError as exc:
        raise SimRefused(str(exc)) from exc
    archived = _finished(game_id)
    if archived is None:
        raise SimRefused(_REFUSED)
    ledger = ClaudeMatchManager._read_ledger(game_id, since_seq)
    if ledger is None:
        raise SimRefused("the game record cannot be read")
    rows, baseline, names = ledger
    scrub = _scrubber(archived)
    # Scrubbed before rendering, which cuts long texts and could leave part of a uid.
    rows = [
        {**row, "payload": _scrubbed(row["payload"], scrub)}
        for row in rows
        if not visibility.hides_script_run(row["payload"], None)
    ]
    flt = gamelog.LogFilter(
        turn=parsed.turn, kinds=kinds, board=board, refused=True
    )  # the game is over: refused moves too
    lines = gamelog.project(rows, names, flt, _scrubbed(baseline, scrub), scrub=scrub)
    kept, more = gamelog.page(lines, limit, gamelog.LOG_ANSWER_MAX_CHARS)
    actions = [line for line in kept if not line.header]
    return {
        **_summary(archived),
        "format": gamelog.FORMAT,
        "lines": gamelog.render(kept),
        "next_seq": (actions[-1].end_seq or actions[-1].seq) if actions else since_seq,
        "more": more,
    }


def list_problems(limit: int, before: str | None) -> dict[str, Any]:
    from magic_cards_model_api.store import store

    limit = max(1, min(int(limit), 100))
    reports: list[dict[str, Any]] = []
    for game_id in _newest_first(before):
        # The heads first: they are cheap, and most games have no report.
        found = [
            row
            for row in store.record_heads(game_id, 0)
            if row["payload"].get("action") == audit.PROBLEM_ACTION
        ]
        if not found or (archived := _finished(game_id)) is None:
            continue
        scrub = _scrubber(archived)
        for row in found:
            detail = row["payload"].get("detail") or {}
            body = {"player": detail.get("player"), "text": detail.get("text")}
            body["category"] = audit.problem_category(detail)
            reports.append({"game_id": game_id, "seq": row["seq"], **_scrubbed(body, scrub)})
        if len(reports) >= limit:
            return {"reports": reports, "next_before": game_id}
    return {"reports": reports, "next_before": None}
