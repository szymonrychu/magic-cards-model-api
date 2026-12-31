"""Who plays an AI seat: a Session of the session operator, or nobody.

With `AI_SEAT_MODE=session` the lobby's AI seats and buddies are Sessions
(`session_seats.SessionSeats` starts, watches and stops one per seat). Any other value, or
none, is off: nothing is started, and `start` answers a `fallback` that says why. A simulator
match's opponent is a Session in either case (`start_session`). `registry` is the one door the
lobby, the pregame backstop and the sim matches go through.

**Never raises.** A buddy is strictly optional to play, and a seat that could not be started
must leave a fully playable game and a status the UI can render, never an error that blocks
anything.

**"Visibly alive."** What a session is doing is `session_seats`' answer; what an AI seat last
did is the game's own audit log, exactly as accurate as the log the human's actions land in.
"""

from __future__ import annotations

import contextlib
import os
import threading
from typing import Any

from . import match_metrics, session_seats
from .agent_settings import AgentSettings

__all__ = ["ROLE_ADVISOR", "ROLE_SEAT", "AiSeatRegistry", "registry"]

#: What a seat uid is for, on the lobby's routes and in the ledger. A buddy advises one
#: player and never acts for them.
ROLE_SEAT = "seat"
ROLE_ADVISOR = "advisor"

OFF = "off"

#: What `AiSeatRegistry.activity` is allowed to conclude about one seat. Three
#: answers rather than two, because `ai_pregame.py`'s backstop has to tell
#: "leave it alone" apart from "leave it alone for now":
#:
#: - `WORKING` - its session has this seat. It is thinking, and however long
#:   that takes it is going to answer for itself.
#: - `STARTING` - its session is queued or booting, so it has been handed the
#:   seat but cannot act yet. No grace period may run against this: a clock
#:   that starts before the agent can see the game measures nothing.
#: - `GONE` - nothing is playing this seat. Never started, failed to start, or
#:   gave up. Only this one is evidence that the human is waiting on nobody.
WORKING = "working"
STARTING = "starting"
GONE = "gone"


def ai_seat_mode() -> str:
    """`session` (the lobby's AI seats are Sessions of the session operator) or `off`, which
    is every other value and none."""
    mode = (os.environ.get("AI_SEAT_MODE") or "").strip().lower()
    return mode if mode == session_seats.MECHANISM else OFF


def api_service_url() -> str:
    """Where this API is reached in the cluster - never derived from a request, which may
    have arrived through a public host."""
    return (
        os.environ.get("API_SERVICE_URL") or "http://mtg-stack.mtg-engine.svc.cluster.local:8000"
    ).strip()


def _not_stalled_while_controlled(status: dict[str, Any]) -> dict[str, Any]:
    """A `stalled` seat whose player somebody else is deciding for, restated.

    CR 723.5: while another player controls this seat's player (Emrakul, the
    Promised End), every choice is theirs, so an agent with nothing running
    is exactly right - not the stranded seat `stalled` warns about. Reported
    `idle`, with the engine's own sentence as the reason."""
    if status.get("state") != "stalled":
        return status
    from . import player_control
    from .store import store

    game_id, player = status.get("game_id"), status.get("player")
    game = store.get(game_id) if isinstance(game_id, str) else None
    if game is None or not isinstance(player, str):
        return status
    controller = player_control.decider(game, player)
    if controller == player:
        return status
    return {**status, "state": "idle", "reason": player_control.refusal(controller, player)}


def _fallback(uid: str, player: str, role: str, reason: str) -> dict[str, Any]:
    return {
        "uid": uid,
        "player": player,
        "role": role,
        "mechanism": "fallback",
        "state": "not_started",
        "reason": reason,
    }


class AiSeatRegistry:
    """What this process knows about the AI seats beyond what the session
    manager holds: the starts that failed. Process-lifetime state, same as
    `store.GameStore`."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        #: uid -> the `fallback` its last start answered. Kept so `status()` can
        #: still answer for a uid nothing is running, which is what makes a
        #: failure *pollable*: "we tried and could not" and "nobody has asked"
        #: are different answers, and only the first has a reason.
        self._fallbacks: dict[str, dict[str, Any]] = {}

    def _session(self, uid: str) -> session_seats.SessionSeats | None:
        """The session-seat manager when it holds `uid`, in any mode."""
        try:
            manager = session_seats.manager()
        except ValueError:
            return None
        return manager if manager.has(uid) else None

    def _record(
        self, game_id: str, uid: str, status: dict[str, Any], *, player: str, role: str
    ) -> dict[str, Any]:
        """Keep what a start answered and write it down as `ai_seat`."""
        with self._lock:
            if status["mechanism"] == "fallback":
                self._fallbacks[uid] = status
                note = f"NOT STARTED - {status['reason']}"
            else:
                self._fallbacks.pop(uid, None)
                if role == ROLE_SEAT:
                    match_metrics.dispatched(game_id, uid, session_seats.MECHANISM)
                note = f"started as an agent session in pool {status['pool']}"
        from . import audit  # lazy: ai_seat is imported by modules audit imports

        audit.record(game_id, "ai_seat", player=player, note=note, role=role)
        return status

    def start(
        self,
        *,
        uid: str,
        game_id: str,
        player: str,
        agent: AgentSettings,
        role: str = ROLE_SEAT,
    ) -> dict[str, Any]:
        """Start (or report the existing) session for `uid`. A seat that could not be
        started answers `mechanism: "fallback"` with the reason."""
        if ai_seat_mode() == session_seats.MECHANISM:
            return self.start_session(
                uid=uid, game_id=game_id, player=player, agent=agent, role=role
            )
        manager = self._session(uid)  # a simulator match's opponent
        if manager is not None and manager.status(uid)["state"] != "stalled":
            return manager.status(uid)
        status = _fallback(uid, player, role, "AI seats are off on this server")
        return self._record(game_id, uid, status, player=player, role=role)

    def start_session(
        self,
        *,
        uid: str,
        game_id: str,
        player: str,
        agent: AgentSettings,
        role: str = ROLE_SEAT,
    ) -> dict[str, Any]:
        """A seat as a Session of the agent operator, whatever `AI_SEAT_MODE` is: the lobby's
        in session mode, a simulator match's opponent always."""
        try:
            manager = session_seats.manager()
            if manager.has(uid) and manager.status(uid)["state"] != "stalled":
                return manager.status(uid)
            status = manager.start(uid=uid, game_id=game_id, player=player, agent=agent, role=role)
        except ValueError as exc:
            status = _fallback(uid, player, role, str(exc))
        return self._record(game_id, uid, status, player=player, role=role)

    def start_after_game(self, game_id: str) -> None:
        """The finished game's after-game Sessions (`SessionSeats.start_after`)."""
        with contextlib.suppress(ValueError):  # no session operator configured
            session_seats.manager().start_after(game_id)

    def after_game_pending(self, game_id: str) -> bool:
        try:
            return session_seats.manager().after_pending(game_id)
        except ValueError:
            return False

    def activity(self, uid: str) -> str:
        """Is anything actually playing this seat right now: `WORKING`,
        `STARTING` or `GONE`.

        The question `ai_pregame.py`'s backstop needs answered before it takes
        a decision away from a seat. It is deliberately *not* the same as
        `status`, which is written for a human reading a panel: this returns
        one of three words with a defined meaning for that one caller, and
        errs towards `GONE` for anything it cannot establish - a seat nobody
        ever started - because the failure of `GONE` is a bot's default keep,
        while the failure of `WORKING` is a human stranded at a panel with no
        button that moves.
        """
        manager = self._session(uid)
        if manager is None:
            return GONE
        state = manager.status(uid)["state"]
        return {"thinking": WORKING, "pending": STARTING}.get(state, GONE)

    def why_gone(self, uid: str) -> str:
        """One line of evidence for a `GONE` verdict, for the audit log.

        The backstop declaring for a seat is a decision taken away from a
        player; a transcript that says only "automatic" leaves nobody able to
        tell a seat that could not be started from one that quietly gave up.
        """
        manager = self._session(uid)
        if manager is not None:
            return manager.status(uid)["reason"] or "its agent session is not playing"
        with self._lock:
            fallback = self._fallbacks.get(uid)
        if fallback is not None:
            return fallback["reason"]
        return "no process or agent was ever started for this seat"

    def mechanism(self, uid: str) -> str | None:
        """`session` when `release` would let go of something for `uid`, else
        `None`. Never asks the operator."""
        return session_seats.MECHANISM if self._session(uid) is not None else None

    def status(self, uid: str) -> dict[str, Any] | None:
        """What is known about `uid` right now, or `None` for a uid nothing
        was ever started for.

        A uid whose last `start` came back a fallback answers that fallback
        rather than `None` - see `_fallbacks`."""
        manager = self._session(uid)
        if manager is not None:
            return _not_stalled_while_controlled(manager.status(uid))
        with self._lock:
            fallback = self._fallbacks.get(uid)
        return dict(fallback) if fallback is not None else None

    def stop(self, uid: str) -> bool:
        """Stop whatever is playing `uid`."""
        manager = self._session(uid)
        return manager.stop(uid) if manager is not None else False

    def release(self, uid: str) -> dict[str, Any]:
        """Stop whatever plays `uid` and forget everything kept under it, so a
        stale status can never be polled back out of a finished game."""
        manager = self._session(uid)
        if manager is not None:
            manager.stop(uid)
        with self._lock:
            self._fallbacks.pop(uid, None)
        mechanism = session_seats.MECHANISM if manager is not None else None
        return {"uid": uid, "mechanism": mechanism}


registry = AiSeatRegistry()
