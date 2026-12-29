"""The game document: what one AI player saw, thought and concluded in one finished game.

Markdown, one per AI player and game. Player names are removed, and a document that would hold
a key or a token of any kind is refused as a whole.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any
from uuid import UUID

from . import audit, review, visibility
from .repository import ArchivedGame
from .seat_thoughts import CREDENTIAL
from .sim import gamelog
from .store import store

#: One decision's thinking is cut to this many characters.
THINKING_MAX = 1500
#: Rows written about the game, not moves in it: the own ones get sections, the rest are left out.
_AFTERWORDS = frozenset(
    {
        audit.REFLECTION_ACTION,
        audit.AI_REVIEW_ACTION,
        audit.AI_REVIEW_FAILED_ACTION,
        audit.PLAYS_OUTCOME_ACTION,
        audit.PLAYS_OUTCOME_FOLLOWUP_ACTION,
    }
)
_LOOK_BACK = (
    ("decided", "What decided the game"),
    ("worst_decision", "My worst decision"),
    ("surprised", "What surprised me"),
    ("differently", "What I would do differently"),
    ("text", "In my words"),
)


class Refused(Exception):
    """A key is in the text. Carries nothing of it."""


def path(game_id: str, player: str) -> str | None:
    """Where `player`'s document of the game lives: by seat number, never by name."""
    archived = store.archived(game_id)
    players = sorted(set(archived.seat_uids.values())) if archived else []
    return f"games/{game_id}/seat-{players.index(player) + 1}.md" if player in players else None


def _kind(archived: ArchivedGame, player: str) -> str | None:
    """What kind of game it was, `None` for one that no document is kept of."""
    if player not in archived.ai_players:
        return None
    if archived.owner_user_id == visibility.SIM_OWNER:
        scored = visibility.takes_reflection(archived.game_id, archived.owner_user_id)
        return "simulator match that counts for scores" if scored else None
    others = set(archived.seat_uids.values()) - {player}
    return "game against an AI player" if others & archived.ai_players else "game against a person"


def _names_removed(archived: ArchivedGame, player: str, text: str) -> str:
    words = {name.casefold(): "opponent" for name in archived.seat_uids.values()}
    words[player.casefold()] = "me"
    # A digit may follow: the log writes `alice20` for a life total.
    names = "|".join(re.escape(name) for name in sorted(words, key=len, reverse=True))
    return re.sub(
        rf"(?<!\w)(?:{names})(?![^\W\d])",
        lambda m: words.get(m[0].casefold(), "a player"),
        text,
        flags=re.IGNORECASE,
    )


def _refuse_keys(secrets: Iterable[str | None], texts: Iterable[str], shapes: bool = True) -> None:
    known = [s for s in secrets if s]
    for text in texts:
        if any(s in text for s in known) or (shapes and CREDENTIAL.search(text)):
            raise Refused("a key is in the text of a game document")


def _card_names(archived: ArchivedGame, player: str, rows: list[dict[str, Any]]) -> gamelog.Names:
    """Names by card id, except of cards in the hand or library of someone else."""
    game = archived.game
    hidden = {
        card.id
        for other in (game.players if game else [])
        if other.username != player
        for card in [*other.hand, *other.library, *other.sideboard]
    }
    recorded = {k: v for r in rows for k, v in (r["payload"].get("card_names") or {}).items()}

    def names(value: str) -> str | None:
        try:
            card_id = UUID(value)
        except ValueError:
            return None
        if card_id in hidden:
            return "card"
        found = game.find_by_id(card_id) if game else None
        return getattr(found, "name", None) or recorded.get(value)

    return names


def _when(value: str | None) -> float:
    return datetime.fromisoformat(value).timestamp() if value else float("inf")


def _quote(text: str, indent: str = "") -> str:
    return "\n".join(f"{indent}> {line}".rstrip() for line in text.strip().splitlines())


def _thinking(texts: list[str]) -> str:
    text = "\n\n".join(texts)
    if len(text) > THINKING_MAX:
        text = text[: THINKING_MAX - 3] + "..."
    return _quote(text, "  ")


def _decisions(
    archived: ArchivedGame,
    player: str,
    rows: list[dict[str, Any]],
    thoughts: list[dict[str, Any]],
) -> list[str]:
    """The log as `player` saw it, each own move followed by the thinking that led to it."""
    redact = (
        visibility.redact_blind_log_entry
        if archived.owner_user_id == visibility.SIM_OWNER
        else visibility.redact_log_entry
    )
    names = _card_names(archived, player, rows)
    seen = [
        {**row, "payload": payload}
        for row in rows
        if row["payload"].get("action") not in _AFTERWORDS
        if (payload := redact(row["payload"], player)) is not None
    ]
    own = [
        (index, _when(row["payload"].get("ts")))
        for index, row in enumerate(seen)
        if (row["payload"].get("detail") or {}).get("player") == player
    ]
    led: dict[int, list[str]] = {}  # row index, or len(seen) for none -> thinking
    for thought in thoughts:
        at = _when((thought["tool"] or thought)["time"])
        index = next((i for i, ts in own if ts >= at), len(seen))
        led.setdefault(index, []).append(_names_removed(archived, player, thought["thinking"]))

    out: list[str] = []
    flt = gamelog.LogFilter(kinds="all")
    start, turn, snapshot = 0, None, None
    for end in sorted({*(i + 1 for i in led if i < len(seen)), len(seen)}):
        for line in gamelog.project(seen[start:end], names, flt, snapshot, reason_max=None):
            if not line.header:
                out.append(f"- {line.text}")
            elif line.turn != turn:
                turn = line.turn
                out.append(f"\n### {line.text.strip('= ')}\n")
        if end - 1 in led:
            out.append(_thinking(led[end - 1]))
        for row in seen[start:end]:
            snapshot = row["payload"].get("snapshot") or snapshot
        start = end
    if len(seen) in led:
        out += ["\nAfter my last move I thought:\n", _thinking(led[len(seen)])]
    return out


def build(game_id: str, player: str) -> str | None:
    """`player`'s document, or `None` while the game runs and for games none is kept of.

    Raises `Refused` when a key is in the text.
    """
    from .app import _gate_entries, _post_game

    archived = store.archived(game_id)
    if archived is None or not (kind := _kind(archived, player)):
        return None
    if not _post_game(archived, _gate_entries(archived)):
        return None
    rows = store.records(game_id)
    thoughts = store.seat_thoughts(game_id, player)
    secrets = [
        *archived.seat_uids,
        archived.admin_key,
        *store.advisor_uids(game_id),
        os.environ.get("SEAT_MCP_TOKEN"),
    ]
    # Before anything is cut short, which could leave a part of a key behind.
    _refuse_keys(secrets, (t["thinking"] for t in thoughts))
    said = (json.dumps([r["payload"].get("reasoning"), r["payload"].get("detail")]) for r in rows)
    _refuse_keys(secrets, said, shapes=False)

    def last(action: str) -> Mapping[str, Any]:
        for row in reversed(rows):
            detail = row["payload"].get("detail") or {}
            if row["payload"].get("action") == action and detail.get("player") == player:
                return detail
        return {}

    ending = (review.ending_of([r["payload"] for r in rows]) or {}).get("detail") or {}
    result = "not recorded"
    if ending.get("drawn"):
        result = "draw"
    elif ending.get("winner"):
        result = "won" if ending["winner"] == player else "lost"
    out = [f"# Game {game_id}", "", f"- Kind: {kind}", f"- Result: {result}"]
    for other in sorted(set(archived.seat_uids.values()) & archived.ai_players - {player}):
        link = (path(game_id, other) or "").rsplit("/", 1)[-1]
        out.append(f"- [The other player's document]({link})")
    if decklist := store.decklists(game_id).get(player):
        out += ["", "## My deck", "", _quote(decklist)]
    out += ["", "## Decisions", *_decisions(archived, player, rows, thoughts)]

    note = last(audit.REFLECTION_ACTION)
    out += ["", "## Look back"]
    for key, title in _LOOK_BACK:
        if note.get(key):
            out += ["", f"### {title}", "", _quote(note[key])]
    if not note:
        out += ["", "None was filed."]

    own_review = last(audit.AI_REVIEW_ACTION)
    out += ["", "## Review of my play", ""]
    out.append(_quote(own_review["text"]) if own_review else "None was filed.")
    for point in (own_review.get("turning_points") or {}).get(player, []):
        out.append(f"- T{point.get('turn')}: {point.get('action')} - {point.get('why')}")

    text = _names_removed(archived, player, "\n".join(out) + "\n")
    # The game's own id is 32 hex digits, the shape of a key.
    _refuse_keys(secrets, [text.replace(game_id, "")])
    return text
