"""Who plays an AI seat: a Session of the session operator, or nobody.

`AI_SEAT_MODE` is `session` (`session_seats.SessionSeats` starts, watches and stops one
Session per seat) or `off` (the default: nothing is started, and every start answers a
`fallback` that says why). `registry` is the one door the lobby, the pregame backstop and
the sim matches go through.
"""

from __future__ import annotations

import os
import threading
from typing import Any

from . import match_metrics, session_seats
from .agent_settings import AgentSettings

__all__ = ["ROLE_ADVISOR", "ROLE_SEAT", "AiSeatRegistry", "registry"]

#: What a seat uid is for, on the lobby's routes and in the ledger.
ROLE_SEAT = "seat"
ROLE_ADVISOR = "advisor"

OFF = "off"
MODES = (session_seats.MECHANISM, OFF)

#: What `AiSeatRegistry.activity` is allowed to conclude about one seat:
#:
#: - `WORKING` - its session is playing. It is thinking, and however long that takes it is
#:   going to answer for itself.
#: - `STARTING` - its session is queued or booting, so no grace period runs against it.
#: - `GONE` - nothing is playing this seat: never started, failed to start, or gave up.
#:   Only this one is evidence that the human is waiting on nobody.
WORKING = "working"
STARTING = "starting"
GONE = "gone"


def ai_seat_mode() -> str:
    mode = (os.environ.get("AI_SEAT_MODE") or OFF).strip().lower()
    if mode not in MODES:
        raise ValueError(f"AI_SEAT_MODE={mode!r} is not one of: {', '.join(MODES)}")
    return mode


def api_service_url() -> str:
    """Where this API is reached in the cluster - never derived from a request, which may
    have arrived through a public host."""
    return (
        os.environ.get("API_SERVICE_URL") or "http://mtg-stack.mtg-engine.svc.cluster.local:8000"
    ).strip()


def _not_stalled_while_controlled(status: dict[str, Any]) -> dict[str, Any]:
    """A `stalled` seat whose player somebody else is deciding for, restated.

    CR 723.5: while another player controls this seat's player (Emrakul, the Promised End),
    every choice is theirs, so a session with nothing to do is exactly right - not the
    stranded seat `stalled` warns about. Reported `idle`, with the engine's own sentence."""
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


class AiSeatRegistry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        #: uid -> the `fallback` its last start answered: "we tried and could not" and
        #: "nobody has asked" are different answers, and only the first has a reason.
        self._fallbacks: dict[str, dict[str, Any]] = {}

    def _session(self, uid: str) -> session_seats.SessionSeats | None:
        """The session-seat manager when it holds `uid`."""
        if ai_seat_mode() != session_seats.MECHANISM:
            return None
        try:
            manager = session_seats.manager()
        except ValueError:
            return None
        return manager if manager.has(uid) else None

    def start(
        self,
        *,
        uid: str,
        game_id: str,
        player: str,
        agent: AgentSettings,
        role: str = ROLE_SEAT,
    ) -> dict[str, Any]:
        """Start (or report the existing) session for `uid`. Never raises: a seat that
        could not be started answers `mechanism: "fallback"` with the reason."""
        manager = self._session(uid)
        if manager is not None and manager.status(uid)["state"] != "stalled":
            return manager.status(uid)
        try:
            if ai_seat_mode() == OFF:
                raise ValueError("AI seats are off on this server")
            status = session_seats.manager().start(
                uid=uid, game_id=game_id, player=player, agent=agent, role=role
            )
        except ValueError as exc:
            status = {
                "uid": uid,
                "player": player,
                "role": role,
                "mechanism": "fallback",
                "state": "not_started",
                "reason": str(exc),
            }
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

    def start_review(self, game_id: str) -> bool:
        """The finished game's review session. Never raises."""
        try:
            if ai_seat_mode() != session_seats.MECHANISM:
                return False
            return session_seats.manager().start_review(game_id)
        except ValueError:
            return False

    def review_pending(self, game_id: str) -> bool:
        if ai_seat_mode() != session_seats.MECHANISM:
            return False
        try:
            return session_seats.manager().review_pending(game_id)
        except ValueError:
            return False

    def activity(self, uid: str) -> str:
        """Is anything playing this seat right now: `WORKING`, `STARTING` or `GONE`.

        Errs towards `GONE` for anything it cannot establish: the failure of `GONE` is a
        bot's default keep, while the failure of `WORKING` is a human stranded at a panel
        with no button that moves."""
        manager = self._session(uid)
        if manager is None:
            return GONE
        state = manager.status(uid)["state"]
        return {"thinking": WORKING, "pending": STARTING}.get(state, GONE)

    def why_gone(self, uid: str) -> str:
        """One line of evidence for a `GONE` verdict, for the audit log."""
        manager = self._session(uid)
        if manager is not None:
            return manager.status(uid)["reason"] or "its agent session is not playing"
        with self._lock:
            fallback = self._fallbacks.get(uid)
        return fallback["reason"] if fallback else "no agent was ever started for this seat"

    def mechanism(self, uid: str) -> str | None:
        """`session` when `release` would let go of something for `uid`, else `None`."""
        return session_seats.MECHANISM if self._session(uid) is not None else None

    def status(self, uid: str) -> dict[str, Any] | None:
        """What is known about `uid` right now, or `None` for a uid nothing was started for."""
        manager = self._session(uid)
        if manager is not None:
            return _not_stalled_while_controlled(manager.status(uid))
        with self._lock:
            fallback = self._fallbacks.get(uid)
        return dict(fallback) if fallback is not None else None

    def stop(self, uid: str) -> bool:
        manager = self._session(uid)
        return manager.stop(uid) if manager is not None else False

    def release(self, uid: str) -> dict[str, Any]:
        """Stop whatever plays `uid` and forget everything kept under it."""
        stopped = self.stop(uid)
        with self._lock:
            self._fallbacks.pop(uid, None)
        return {"uid": uid, "mechanism": session_seats.MECHANISM if stopped else None}


registry = AiSeatRegistry()
