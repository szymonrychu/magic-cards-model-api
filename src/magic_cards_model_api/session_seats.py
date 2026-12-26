"""AI seats as Sessions of the session operator (`AI_SEAT_MODE=session`).

One Session per seat, keyed `seat/<game>/<player>`, per buddy, keyed `buddy/<game>/<player>`,
and per finished game one review, keyed `review/<game>`; the seat uid travels in the prompt only,
never in the key or the labels. A monitor thread nudges a seat that owes a move and has been
quiet, stops the Sessions of finished games, and after a restart stops those with no live game
and adopts the rest. Nudges are counted until the seat moves the game, and capped per game
too: at a cap the seat is `stalled` and its Session stopped. So is a seat that owes a move while
nothing has moved the game for `SEAT_STALL_ABORT_SECONDS`, whatever it calls.
"""

from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from . import session_review
from .agent_operator import OperatorClient, secret_token_reader
from .agent_settings import AgentSettings

logger = logging.getLogger(__name__)

MECHANISM = "session"
DEFAULT_POOLS = "claude-opus-5-5/low=play-magic-seat,claude-sonnet-5/high=play-magic-seat-sonnet"
FOLLOWUP = (
    "The game is not over. Call wait_for_priority and go on until it shows a winner or a draw."
)
BUDDY_POOL = "play-magic-buddy"
REVIEW_POOL = "play-magic-review"
_PREFIXES = {"seat": "seat/", "advisor": "buddy/"}
_REVIEW_PREFIX = "review/"
#: How long a review may take before its Session is stopped and the game no longer waits.
_REVIEW_SECONDS = 1800.0
_ENDED = ("Finished", "Failed")
#: Ledger rows a seat writes that do not move the game.
_NO_PROGRESS = frozenset(
    {
        "ai_seat",
        "report_problem",
        "plan_declared",
        "pregame_stalled",
        "advice",
        "advice_approved",
        "script_run_started",
        "script_run",
        "script_run_offered",
    }
)

#: What `probe(game_id, player)` answers.
OVER, GONE_GAME, OWES, WAITS = "over", "gone", "owes", "waits"


def pools_from_env(env: Mapping[str, str]) -> dict[tuple[str, str], str]:
    """`SEAT_POOLS`: `model/effort=pool` entries, comma separated."""
    pools = {}
    for entry in (env.get("SEAT_POOLS") or DEFAULT_POOLS).split(","):
        pair, _, pool = entry.strip().partition("=")
        model, _, effort = pair.partition("/")
        if not (model and effort and pool):
            raise ValueError(f"SEAT_POOLS entry {entry!r} is not model/effort=pool")
        pools[(model, effort)] = pool
    return pools


def refusal_for(pools: Mapping[tuple[str, str], str], model: str, effort: str) -> str | None:
    if (model, effort) in pools:
        return None
    allowed = ", ".join(f"{m} at {e}" for m, e in pools)
    return f"no AI seat pool plays {model} at {effort} effort; use one of: {allowed}"


@dataclass
class _Seat:
    uid: str
    game_id: str
    player: str
    pool: str
    started: float
    item: str | None = None
    phase: str = "Queued"
    session: str | None = None
    nudged: float = 0.0
    #: Nudges since the seat last moved the game, and in the whole game.
    nudges: int = 0
    total_nudges: int = 0
    #: The `seq` of the seat's newest action that moved the game.
    progress: int = 0
    #: Wall clock: the last time the game moved, and when this process last saw the seat
    #: start or queue. `0` when unknown (a seat adopted after a restart).
    moved_at: float = 0.0
    begun: float = 0.0
    #: A sweep found the game standing too long; the next one has to agree.
    overdue: bool = False
    stalled: str | None = None
    #: `seat` plays; `advisor` is the buddy of a human seat.
    role: str = "seat"

    @property
    def key(self) -> str:
        return f"{_PREFIXES[self.role]}{self.game_id}/{self.player}"


class SessionSeats:
    def __init__(
        self,
        client: OperatorClient,
        pools: Mapping[tuple[str, str], str],
        *,
        brief: Callable[[str, str, str, str], str],
        probe: Callable[[str, str], str],
        uid_of: Callable[[str, str, str], str | None],
        progress: Callable[[str, str], int] | None = None,
        moved_at: Callable[[str], float] | None = None,
        abort_seconds: float = 1200.0,
        wall: Callable[[], float] = time.time,
        buddy_pool: str = BUDDY_POOL,
        review_pool: str = REVIEW_POOL,
        review_brief: Callable[[str], str] | None = None,
        reviewed: Callable[[str], bool] | None = None,
        stall_seconds: float = 180.0,
        max_nudges: int = 3,
        max_nudges_per_game: int = 10,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.client = client
        self.pools = dict(pools)
        self._brief = brief
        self._probe = probe
        self._uid_of = uid_of
        self._progress = progress or progress_of
        self._moved_at = moved_at or moved_at_of
        self._abort = abort_seconds
        self._wall = wall
        self._buddy_pool = buddy_pool
        self._review_pool = review_pool
        self._review_brief = review_brief or session_review.brief
        self._reviewed = reviewed or session_review.reviewed
        self._reviews: dict[str, float] = {}
        self._stall = stall_seconds
        self._max_nudges = max_nudges
        self._max_nudges_per_game = max_nudges_per_game
        self._clock = clock
        self._lock = threading.RLock()
        self._seats: dict[str, _Seat] = {}
        self._calls: dict[str, float] = {}
        self._inflight: dict[str, int] = {}
        self._bound: dict[str, str] = {}
        self._stopped: set[str] = set()
        self._halt = threading.Event()

    # -- the seat's own tool calls ---------------------------------------------

    def bind(self, uid: str, session_uid: str) -> bool:
        """The first Session to use a seat uid keeps it, and uses no other one."""
        with self._lock:
            owner = self._bound.get(uid)
            if owner is not None:
                return owner == session_uid
            if session_uid in self._bound.values():
                return False
            self._bound[uid] = session_uid
            return True

    def is_bound(self, uid: str, session_uid: str) -> bool:
        with self._lock:
            return self._bound.get(uid) == session_uid

    def call_started(self, uid: str) -> None:
        with self._lock:
            self._calls[uid] = self._clock()
            self._inflight[uid] = self._inflight.get(uid, 0) + 1

    def call_ended(self, uid: str) -> None:
        with self._lock:
            self._calls[uid] = self._clock()
            self._inflight[uid] = max(0, self._inflight.get(uid, 0) - 1)

    def last_call(self, uid: str) -> float | None:
        with self._lock:
            return self._calls.get(uid)

    # -- start, status, stop -----------------------------------------------------

    def has(self, uid: str) -> bool:
        with self._lock:
            return uid in self._seats

    def start(
        self, *, uid: str, game_id: str, player: str, agent: AgentSettings, role: str = "seat"
    ) -> dict[str, Any]:
        """Never raises: a seat that could not be started answers `mechanism: fallback`."""
        with self._lock:
            seat = self._seats.get(uid)
            if seat is not None and seat.stalled is None:
                return self.status(uid)
        if role == "advisor":
            refused, pool = None, self._buddy_pool  # one pool: its Agent says what it runs
        else:
            refused = refusal_for(self.pools, agent.model, agent.effort)
            pool = self.pools.get((agent.model, agent.effort), "")
        if refused is None:
            seat = _Seat(uid, game_id, player, pool, self._clock(), role=role)
            seat.begun = self._wall()
            with self._lock:
                self._calls.pop(uid, None)
                self._seats[uid] = seat
            try:
                self._send(seat)
                return self.status(uid)
            except Exception as exc:  # noqa: BLE001 - reported to the caller, never raised
                logger.warning("seat session start failed (%s)", type(exc).__name__)
                refused = f"the agent operator did not take the seat ({type(exc).__name__})"
                with self._lock:
                    self._seats.pop(uid, None)
        return {
            "uid": uid,
            "player": player,
            "role": role,
            "mechanism": "fallback",
            "state": "not_started",
            "reason": refused,
        }

    def status(self, uid: str) -> dict[str, Any] | None:
        with self._lock:
            seat = self._seats.get(uid)
            if seat is None:
                return None
            if seat.stalled is not None:
                state, reason = "stalled", seat.stalled
            elif uid in self._calls and seat.phase not in _ENDED:
                state, reason = "thinking", None
            else:
                state = "pending"
                reason = "queued" if seat.phase == "Queued" else "starting"
            return {
                "uid": uid,
                "player": seat.player,
                "role": seat.role,
                "game_id": seat.game_id,
                "mechanism": MECHANISM,
                "state": state,
                "reason": reason,
                "session": seat.session,
                "pool": seat.pool,
            }

    def stop(self, uid: str) -> bool:
        with self._lock:
            seat = self._seats.pop(uid, None)
            self._calls.pop(uid, None)
            self._bound.pop(uid, None)
        if seat is None:
            return False
        self._halt_session(seat)
        return True

    def _halt_session(self, seat: _Seat) -> None:
        try:
            if seat.item:
                self.client.delete_item(seat.pool, seat.item)
            for session in self.client.sessions(seat.pool):
                if session.get("key") == seat.key:
                    self._stop_session(seat.pool, session)
        except Exception as exc:  # noqa: BLE001 - the monitor's sweep tries again
            logger.warning("seat session stop failed (%s)", type(exc).__name__)

    def _stop_session(self, pool: str, session: Mapping[str, Any]) -> None:
        if session["uid"] not in self._stopped:
            self.client.stop(pool, session["name"])
            self._stopped.add(session["uid"])

    def _send(self, seat: _Seat) -> None:
        answer = self.client.send(
            pool=seat.pool,
            message_id=f"seat-{uuid.uuid4().hex}",
            key=seat.key,
            text=self._brief(seat.uid, seat.game_id, seat.player, seat.role),
            followup=FOLLOWUP,
            labels={"game": seat.game_id},
        )
        with self._lock:
            # `item` means a new Session was queued: the old one's claim on the uid is over.
            if answer.get("item"):
                seat.item = answer["item"]
                seat.phase = "Queued"
                seat.started = self._clock()
                self._bound.pop(seat.uid, None)
            seat.session = answer.get("session") or None

    # -- the monitor -------------------------------------------------------------

    def tick(self) -> None:
        steps = [(pool, self._tick_pool) for pool in {*self.pools.values(), self._buddy_pool}]
        for pool, step in [*steps, (self._review_pool, self._tick_reviews)]:
            try:
                step(pool)
            except Exception as exc:  # noqa: BLE001 - one pool down must not stop the others
                logger.warning("seat monitor skipped pool %s (%s)", pool, type(exc).__name__)

    def _tick_pool(self, pool: str) -> None:
        living: dict[str, Mapping[str, Any]] = {}
        for session in self.client.sessions(pool):
            key = session.get("key") or ""
            role = next((r for r, p in _PREFIXES.items() if key.startswith(p)), None)
            if role is None or session["uid"] in self._stopped:
                continue
            game_id, _, player = key.removeprefix(_PREFIXES[role]).partition("/")
            if self._probe(game_id, player) in (OVER, GONE_GAME):
                self._stop_session(pool, session)
            elif session.get("phase") not in _ENDED:
                living[key] = session
                self._adopt(pool, game_id, player, role)
        with self._lock:
            seats = [seat for seat in self._seats.values() if seat.pool == pool]
        for seat in seats:
            self._watch(seat, living.get(seat.key))

    def _adopt(self, pool: str, game_id: str, player: str, role: str) -> None:
        uid = self._uid_of(game_id, player, role)
        with self._lock:
            if uid is not None and uid not in self._seats:
                # An outage is not the seat's silence: the game stood with nobody to serve it.
                self._seats[uid] = _Seat(
                    uid, game_id, player, pool, self._clock(), begun=self._wall(), role=role
                )

    # -- the post-game review ------------------------------------------------------

    def start_review(self, game_id: str) -> bool:
        """One review Session for a finished game. Never raises."""
        with self._lock:
            if game_id in self._reviews:
                return True
            self._reviews[game_id] = self._wall()
        try:
            self.client.send(
                pool=self._review_pool,
                message_id=f"review-{game_id}",
                key=f"{_REVIEW_PREFIX}{game_id}",
                text=self._review_brief(game_id),
                followup="File the review with post_review, then stop.",
                labels={"game": game_id},
            )
        except Exception as exc:  # noqa: BLE001 - a game ends whether or not it is reviewed
            logger.warning("review session start failed (%s)", type(exc).__name__)
            with self._lock:
                self._reviews.pop(game_id, None)
            return False
        return True

    def review_pending(self, game_id: str) -> bool:
        with self._lock:
            started = self._reviews.get(game_id)
        if started is None or self._wall() - started >= _REVIEW_SECONDS:
            return False
        return not self._reviewed(game_id)

    def _tick_reviews(self, pool: str) -> None:
        for session in self.client.sessions(pool):
            key = session.get("key") or ""
            if not key.startswith(_REVIEW_PREFIX) or session["uid"] in self._stopped:
                continue
            game_id = key.removeprefix(_REVIEW_PREFIX)
            with self._lock:
                started = self._reviews.setdefault(game_id, self._wall())
            # A review per player: stopped once its turn has ended with one filed, or when late.
            late = self._wall() - started >= _REVIEW_SECONDS
            if late or (self._reviewed(game_id) and session.get("phase") != "Running"):
                self._stop_session(pool, session)

    def _watch(self, seat: _Seat, session: Mapping[str, Any] | None) -> None:
        state = self._probe(seat.game_id, seat.player)
        if state in (OVER, GONE_GAME):
            self.stop(seat.uid)
            return
        if session is not None:
            seat.session, seat.phase = session["name"], session.get("phase", "")
        elif seat.item and self.client.item_state(seat.pool, seat.item) == "queued":
            seat.phase = "Queued"
        else:
            seat.session, seat.phase = None, "Finished"
        if seat.stalled is not None:
            if session is not None:  # an earlier stop failed
                self._halt_session(seat)
            return
        seat.moved_at = max(seat.moved_at, self._moved_at(seat.game_id))
        if seat.phase == "Queued":
            seat.begun = self._wall()
        progress = self._progress(seat.game_id, seat.player)
        if progress > seat.progress:
            seat.progress, seat.nudges = progress, 0
        if state != OWES or seat.phase == "Queued":
            seat.overdue = False
            return
        since = max(seat.moved_at, seat.begun)
        if not since:
            seat.begun = since = self._wall()
        if seat.role != "seat" or self._wall() - since < self._abort:
            seat.overdue = False
        elif not seat.overdue:
            # A move is committed before its ledger row: it may be landing right now.
            seat.overdue = True
            return
        else:
            self._give_up(seat, f"the seat owed a move for {self._abort:.0f} s and the game stood")
            return
        with self._lock:
            if self._inflight.get(seat.uid):
                return
            quiet_since = max(self._calls.get(seat.uid, 0.0), seat.nudged, seat.started)
            if self._clock() - quiet_since < self._stall:
                return
        if seat.nudges >= self._max_nudges:
            reason = f"the seat did not move the game after {seat.nudges} nudges"
        elif seat.total_nudges >= self._max_nudges_per_game:
            reason = f"the seat needed more than {seat.total_nudges} nudges in this game"
        else:
            reason = None
        if reason is not None:
            self._give_up(seat, reason)
            return
        seat.nudges += 1
        seat.total_nudges += 1
        seat.nudged = self._clock()
        self._send(seat)
        if not self.has(seat.uid):  # released while the nudge was on its way
            self._halt_session(seat)

    def _give_up(self, seat: _Seat, reason: str) -> None:
        """Mark the seat stalled and stop its Session; a stop that fails is tried again on
        the next sweep."""
        seat.stalled = reason
        self._halt_session(seat)

    def run(self, interval: float = 10.0) -> None:
        self._halt.clear()

        def loop() -> None:
            while not self._halt.wait(interval):
                self.tick()

        threading.Thread(target=loop, daemon=True, name="seat-monitor").start()

    def close(self) -> None:
        self._halt.set()


# -- the game, as the monitor reads it ----------------------------------------------


def probe_game(game_id: str, player: str) -> str:
    from . import ai_pregame, player_control
    from .repository import GameUnloadable
    from .store import store

    try:
        with store.locked(game_id) as game:
            if game.is_over:
                return OVER
            if game.in_pregame:
                return OWES if ai_pregame.obligation(game, {player}) else WAITS
            paused = store.paused_command(game_id)
            if paused is not None:
                actor = paused[2].decision.player
            else:
                actor = game.priority.holder if game.priority is not None else None
            mine = actor is not None and player_control.decider(game, actor) == player
            return OWES if mine else WAITS
    except (KeyError, GameUnloadable):
        return GONE_GAME


def _moves_the_game(payload: Mapping[str, Any]) -> bool:
    detail = payload.get("detail") or {}
    return (
        payload.get("action") not in _NO_PROGRESS
        and detail.get("allowed") is not False
        and detail.get("accepted") is not False
    )


def progress_of(game_id: str, player: str) -> int:
    """The `seq` of `player`'s newest action that moved the game, `0` when the recent
    ledger shows none."""
    from .repository import RECENT_RECORDS_WINDOW
    from .store import store

    for row in reversed(store.recent_records(game_id, RECENT_RECORDS_WINDOW)):
        payload = row["payload"]
        detail = payload.get("detail") or {}
        if detail.get("player") == player and _moves_the_game(payload):
            return row["seq"]
    return 0


def moved_at_of(game_id: str) -> float:
    """When anything last moved the game, as a Unix time off the stored ledger; `0` when the
    recent ledger shows nothing."""
    from .repository import RECENT_RECORDS_WINDOW
    from .store import store

    for row in reversed(store.recent_records(game_id, RECENT_RECORDS_WINDOW)):
        payload = row["payload"]
        if _moves_the_game(payload):
            try:
                return datetime.fromisoformat(str(payload.get("ts"))).timestamp()
            except ValueError:
                return 0.0
    return 0.0


def seat_uid(game_id: str, player: str, role: str = "seat") -> str | None:
    from .store import store

    if role == "advisor":
        advisors = store.advisor_uids(game_id).items()
        return next((u for u, advisor in advisors if advisor.player == player), None)
    return next((u for u, name in store.seat_uids(game_id).items() if name == player), None)


# -- the process's one instance -------------------------------------------------------

_manager: SessionSeats | None = None
_manager_lock = threading.Lock()


def from_env(env: Mapping[str, str]) -> SessionSeats:
    from . import seat_brief

    url = (env.get("SESSION_OPERATOR_URL") or "").strip()
    if not url:
        raise ValueError("SESSION_OPERATOR_URL is not set")
    namespace = (env.get("SESSION_NAMESPACE") or "ai").strip()
    return SessionSeats(
        OperatorClient(url, namespace, secret_token_reader(namespace)),
        pools_from_env(env),
        brief=seat_brief.build,
        probe=probe_game,
        uid_of=seat_uid,
        stall_seconds=float(env.get("SEAT_STALL_SECONDS") or 180),
        max_nudges=int(env.get("SEAT_MAX_NUDGES") or 3),
        max_nudges_per_game=int(env.get("SEAT_MAX_NUDGES_PER_GAME") or 10),
        abort_seconds=float(env.get("SEAT_STALL_ABORT_SECONDS") or 1200),
        buddy_pool=env.get("SEAT_BUDDY_POOL") or BUDDY_POOL,
        review_pool=env.get("SEAT_REVIEW_POOL") or REVIEW_POOL,
    )


def manager() -> SessionSeats:
    global _manager
    with _manager_lock:
        if _manager is None:
            _manager = from_env(os.environ)
        return _manager


def configure(instance: SessionSeats | None) -> None:
    global _manager
    with _manager_lock:
        _manager = instance
