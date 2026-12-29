"""What an AI seat thought, kept from its Session's events before the Session is stopped.

Only the thinking text, its time and the tool call it led to are stored: never a prompt, an
answer, a tool's input or its result. Credentials are cut out of the text first.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from .sim.redact import REDACTED

#: Seat uids, buddy uids and admin keys are `uuid4().hex`; the rest are the shapes of tokens
#: (Anthropic, GitHub, JWT, an authorization header, and after
#: a bare "Bearer" only a value with a digit: "Ring-bearer attacking" is a sentence).
CREDENTIAL = re.compile(
    r"[0-9a-fA-F]{32,}|(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{16,}"
    r"|github_pat_\w{16,}"
    r"|eyJ[\w-]+\.[\w-]+\.[\w-]+"
    r"|(?<=[Aa]uthorization: [Bb]earer )[\w.~+/=-]{8,}"
    r"|(?<=[Bb]earer )(?=[A-Za-z_.~+/=-]*\d)[\w.~+/=-]{8,}"
)


def extract(events: Iterable[Mapping[str, Any]], secrets: Iterable[str]) -> list[dict[str, Any]]:
    """One entry per thought, with the first tool call after it in the same turn, or `None`."""
    known = sorted({s for s in secrets if s}, key=len, reverse=True)

    def scrub(text: str) -> str:
        # PostgreSQL takes no NUL in JSONB; gone first, or it would split a credential.
        text = text.replace("\x00", "")
        for secret in known:
            text = text.replace(secret, REDACTED)
        return CREDENTIAL.sub(REDACTED, text)

    thoughts: list[dict[str, Any]] = []
    waiting: list[dict[str, Any]] = []  # thoughts that no tool call has followed yet
    turn = None
    for event in events:
        # Others may carry no turn at all and must not end one.
        if event.get("type") not in ("agent.thinking", "agent.tool_use"):
            continue
        if event.get("turn_id") != turn:
            turn, waiting = event.get("turn_id"), []
        if event.get("type") == "agent.thinking" and event.get("text"):
            thought = {"time": event.get("time"), "thinking": scrub(event["text"]), "tool": None}
            thoughts.append(thought)
            waiting.append(thought)
        elif event.get("type") == "agent.tool_use":
            tool = {
                "id": event.get("tool_use_id"),
                "name": event.get("name"),
                "time": event.get("time"),
            }
            for thought in waiting:
                thought["tool"] = tool
            waiting = []
    return thoughts


def keep(
    game_id: str,
    player: str,
    session_uid: str,
    events: Iterable[Mapping[str, Any]],
    secrets: Sequence[str] = (),
) -> None:
    from .store import store

    known = [*secrets, os.environ.get("SEAT_MCP_TOKEN") or ""]
    # Both empty for a game that is gone: the shapes above still apply.
    known.extend([*store.seat_uids(game_id), *store.advisor_uids(game_id)])
    thoughts = extract(events, known)
    if thoughts:
        store.save_seat_thoughts(game_id, player, session_uid, thoughts)
