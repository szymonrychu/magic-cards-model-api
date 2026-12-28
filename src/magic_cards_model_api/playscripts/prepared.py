"""Preparing while the opponent holds priority: when to wake the seat for it, and the plays it
armed, which stay armed until the end of its own next turn."""

from __future__ import annotations

from typing import Any

MAX_PREPARED = 3
WAKE_REASON = (
    "prepare: your opponent has priority - send one `prepare` call now (your passing goes on "
    "meanwhile)"
)


def expired(armed_at: int, own_turns: int, own_turn_now: bool) -> bool:
    """Whether what was armed when `armed_at` of my turns had begun has run out."""
    return own_turns > armed_at + 1 or (own_turns == armed_at + 1 and not own_turn_now)


def own_turns(state: dict[str, Any], me: str) -> int:
    return next((p.get("own_turns_taken") or 0 for p in state["players"] if p["username"] == me), 0)


def signature(state: dict[str, Any], me: str) -> tuple[Any, ...]:
    """What a new preparation could rest on; a step or priority passing alone is not in it."""
    hand = next((p.get("hand") or [] for p in state["players"] if p["username"] == me), [])
    return (
        state.get("turns_taken"),
        tuple(sorted(card["id"] for card in hand)),
        tuple(sorted((card["id"], card["controller"]) for card in state["battlefield"])),
        tuple(str(obj.get("id")) for obj in state.get("stack") or []),
    )


def opponents_moment(state: dict[str, Any], me: str) -> bool:
    return not (
        state.get("winner")
        or state.get("drawn")
        or state.get("pregame")
        or state.get("pending_decision") is not None
        or state.get("priority_holder") in (None, me)
    )


def armed_for(armed: dict[str, dict[str, Any]], uid: str, state: dict[str, Any], me: str) -> dict:
    """The arm arguments `uid` still holds; an expired list is dropped here."""
    entry = armed.get(uid)
    if entry is None:
        return {}
    if expired(entry["own_turns"], own_turns(state, me), state.get("active_player") == me):
        del armed[uid]
        return {}
    return {key: value for key, value in entry.items() if key != "own_turns"}
