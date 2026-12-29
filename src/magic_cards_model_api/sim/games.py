"""Read-only access to finished play-magic games for `/sim/mcp`.

Only a game past the review's own post-game gate (`app._post_game`: over, or ended) is ever
answered. Seat uids are credentials and players write free text, so every string leaving here
is scrubbed. `app` is imported lazily: it mounts the sim server.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import replace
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
REPORT_TEXT_MAX = 4000


def _finished(game_id: str) -> ArchivedGame | None:
    """The game, if it is a finished (or ended) one that is not a simulator match."""
    from magic_cards_model_api import matches
    from magic_cards_model_api.app import _gate_entries, _post_game
    from magic_cards_model_api.store import store

    archived = store.archived(game_id, skip_owner=visibility.SIM_OWNER)
    if archived is None or matches.closed_opponent(game_id) is not None:
        return None
    return archived if _post_game(archived, _gate_entries(archived)) else None


def _scrubber(archived: ArchivedGame) -> Callable[[str], str]:
    secrets = [s for s in (*archived.seat_uids, archived.admin_key) if s]

    def scrub(text: str) -> str:
        for secret in secrets:
            text = text.replace(secret, REDACTED)
        return _HEX_CREDENTIAL.sub(REDACTED, text)

    return scrub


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
        **gamelog.scrub_values(body, _scrubber(archived)),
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
    limit = max(1, min(int(limit), 10))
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
        {**row, "payload": gamelog.scrub_values(row["payload"], scrub)}
        for row in rows
        if not visibility.hides_script_run(row["payload"], None)
    ]
    flt = replace(parsed, refused=True)  # the game is over: refused moves too
    baseline = gamelog.scrub_values(baseline, scrub)
    # Nothing is trimmed per field; `page` caps the whole answer.
    lines = gamelog.project(rows, names, flt, baseline, reason_max=None, scrub=scrub)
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
    filed: dict[str, list[dict[str, Any]]] = {}
    for row in store.records_of_action(audit.PROBLEM_ACTION):
        filed.setdefault(row["game_id"], []).append(row)
    reports: list[dict[str, Any]] = []
    for game_id in _newest_first(before):
        if game_id not in filed or (archived := _finished(game_id)) is None:
            continue
        scrub = _scrubber(archived)
        for row in filed[game_id]:
            detail = row["detail"] or {}
            body = {"player": detail.get("player"), "text": detail.get("text")}
            body["category"] = audit.problem_category(detail)
            body = gamelog.scrub_values(body, scrub)
            # Cut after the scrub, so a cut never leaves part of a uid.
            text = body["text"]
            if isinstance(text, str) and len(text) > REPORT_TEXT_MAX:
                body["text"] = text[:REPORT_TEXT_MAX] + gamelog.CUT_MARK
            reports.append({"game_id": game_id, "seq": row["seq"], **body})
        if len(reports) >= limit:
            return {"reports": reports, "next_before": game_id}
    return {"reports": reports, "next_before": None}
