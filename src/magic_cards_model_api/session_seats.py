"""AI seats as Sessions of the session operator (`AI_SEAT_MODE=session`).

One Session per seat, keyed `seat/<game>/<player>`, and per buddy, keyed `buddy/<game>/<player>`;
the uid travels in the prompt only, never in the key or the labels. A monitor thread nudges a seat
that owes a move and has been quiet, stops the Sessions of finished games, and after a restart
stops those with no live game and adopts the rest. Nudges are counted until the seat moves the
game, and capped per game too: at a cap the seat is `stalled` and its Session stopped. So is a
seat that owes a move while nothing has moved the game for `SEAT_STALL_ABORT_SECONDS`, whatever
it calls.

A finished game gets one Session per `AfterGame` kind, keyed `<kind>/<game>`. Before that, a
lobby seat has `NOTE_SECONDS` to file its own note about the game, and the AI seat of a match
that goes on is asked once how it sideboards (`match_ai`).
"""

from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from typing import Any

from . import compact_answer
from .agent_operator import OperatorClient, pool_reader, secret_token_reader
from .agent_settings import AgentSettings
from .seat_thoughts import keep as keep_thoughts

logger = logging.getLogger(__name__)

MECHANISM = "session"
DEFAULT_POOLS = "claude-opus-5-5/low=play-magic-seat,claude-sonnet-5/high=play-magic-seat-sonnet"
FOLLOWUP = (
    "The game is not over. Call wait_for_priority and go on until it shows a winner or a draw."
)
BUDDY_POOL = "play-magic-buddy"
_PREFIXES = {"seat": "seat/", "advisor": "buddy/"}
#: How long a buddy waits for a free slot before its human is told.
_QUEUE_NOTE_SECONDS = 60.0
_ENDED = ("Finished", "Failed")
#: How long a finished lobby game's seat has to file its note before it is stopped.
NOTE_SECONDS = 180.0
SCRIPTS_POOL = "play-magic-scripts"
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
        "script_staged",
        "undo",
        "cancel_cast",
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


def missing_settings(env: Mapping[str, str]) -> list[str]:
    """What a seat as a Session needs and this process was not given."""
    return [name for name in ("SESSION_OPERATOR_URL", "SEAT_MCP_TOKEN") if not env.get(name)]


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
    #: The human was told the buddy waits for a slot.
    noted: bool = False

    @property
    def key(self) -> str:
        return f"{_PREFIXES[self.role]}{self.game_id}/{self.player}"


@dataclass(frozen=True)
class AfterGame:
    """One kind of Session a finished game gets. `done` says its work is stored; `fail` stores
    why it never will be; `brief` answers `None` for a game that gets none."""

    kind: str
    pool: str
    brief: Callable[[str], str | None]
    followup: str
    done: Callable[[str], bool]
    fail: Callable[[str, str, bool], None]
    seconds: float = 1800.0
    #: Whether the lobby row waits for it.
    shown: bool = True


@dataclass
class _Job:
    started: float
    item: str | None = None
    #: The operator has listed its Session.
    seen: bool = False


class SessionSeats:
    def __init__(
        self,
        client: OperatorClient,
        pools: Mapping[tuple[str, str], str],
        *,
        brief: Callable[[str, str, str], str],
        probe: Callable[[str, str], str],
        uid_of: Callable[[str, str], str | None],
        progress: Callable[[str, str], int] | None = None,
        moved_at: Callable[[str], float] | None = None,
        abort_seconds: float = 1200.0,
        wall: Callable[[], float] = time.time,
        stall_seconds: float = 180.0,
        max_nudges: int = 3,
        max_nudges_per_game: int = 10,
        clock: Callable[[], float] = time.monotonic,
        buddy_pool: str = BUDDY_POOL,
        buddy_brief: Callable[[str, str, str], str] | None = None,
        buddy_uid_of: Callable[[str, str], str | None] | None = None,
        after: Sequence[AfterGame] = (),
        note_pending: Callable[[str, str], bool] | None = None,
        read_pool: Callable[[str], Mapping[str, Any]] | None = None,
        game_left: Callable[[str, str], None] | None = None,
        question: Callable[[str, str], str | None] | None = None,
        unasked: Callable[[str, str], None] | None = None,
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
        self._stall = stall_seconds
        self._max_nudges = max_nudges
        self._max_nudges_per_game = max_nudges_per_game
        self._clock = clock
        self._lock = threading.RLock()
        self._seats: dict[str, _Seat] = {}
        #: Games of released seats whose Session is still being stopped.
        self._halting: Counter[str] = Counter()
        self._calls: dict[str, float] = {}
        self._inflight: dict[str, int] = {}
        self._bound: dict[str, str] = {}
        self._stopped: set[str] = set()
        self._halt = threading.Event()
        self.buddy_pool = buddy_pool
        self._buddy_brief = buddy_brief or brief
        self._buddy_uid_of = buddy_uid_of or advisor_uid
        self._after = tuple(after)
        self._jobs: dict[tuple[str, str], _Job] = {}
        self._note_pending = note_pending
        #: Told of each AI seat whose Session is about to stop, its thinking already kept.
        self._game_left = game_left
        #: What to ask the seat of a finished game while its answer is awaited, and what is
        #: told when no Session is left to ask.
        self._question = question
        self._unasked = unasked
        self._asked: set[tuple[str, str]] = set()
        #: `(game_id, player)` it failed for, told again on the next tick.
        self._left_untold: set[tuple[str, str]] = set()
        #: Reads a pool's `SessionPool` object; without one every pool is unreadable.
        self.read_pool = read_pool
        #: Places taken by game starts that have no seat yet, per pool.
        self._claims: Counter[str] = Counter()
        #: Which of them this thread made: a game starts its seats on the thread that claimed.
        self._mine = threading.local()
        #: When a sweep first found a seat's game over with its note still missing.
        self._over: dict[tuple[str, str], float] = {}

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
            compact_answer.forget(uid)  # a new Session has read nothing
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

    # -- places --------------------------------------------------------------------

    def games_in(self, pool: str) -> list[str]:
        """The game of every seat that holds a place in `pool`."""
        with self._lock:
            return [s.game_id for s in self._seats.values() if s.pool == pool and not s.stalled]

    def claim(
        self, pool: str, limit: int, reported: int, *, keep: bool, held: int = 0
    ) -> tuple[int, bool]:
        """`(places taken, whether one is free)`; with `keep`, a free one is claimed until
        `release`. `reported` is what the pool's status counts, which lags a start; `held` is
        the places matches hold while their seat is not there."""
        with self._lock:
            taken = max(reported, len(self.games_in(pool)) + held) + self._claims[pool]
            free = taken < limit
            if free and keep:
                self._claims[pool] += 1
                self._own_claims()[pool] += 1
            return taken, free

    def release(self, pool: str) -> None:
        """Drop one claim of this thread on `pool`, if a seat has not taken it over."""
        with self._lock:
            own = self._own_claims()
            if own[pool]:
                own[pool] -= 1
                self._claims[pool] -= 1

    def _own_claims(self) -> Counter[str]:
        return self._mine.__dict__.setdefault("claims", Counter())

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
            refused, pool = None, self.buddy_pool  # one pool: its Agent says what it runs
        else:
            refused = refusal_for(self.pools, agent.model, agent.effort)
            pool = self.pools.get((agent.model, agent.effort), "")
        if refused is None:
            seat = _Seat(uid, game_id, player, pool, self._clock(), role=role)
            seat.begun = self._wall()
            with self._lock:
                self._calls.pop(uid, None)
                self._seats[uid] = seat
                self.release(pool)  # the seat holds the place now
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
            compact_answer.forget(uid)
            if seat is None:
                return False
            if seat.role == "seat":
                self._halting[seat.game_id] += 1
        try:
            self._halt_session(seat)
        finally:
            if seat.role == "seat":
                with self._lock:
                    self._halting[seat.game_id] -= 1
        return True

    def holds(self, game_id: str) -> bool:
        """Whether an AI seat of the game is still held or being stopped: a Session of it may
        yet have thinking to keep."""
        with self._lock:
            return self._halting[game_id] > 0 or any(
                s.game_id == game_id and s.role == "seat" for s in self._seats.values()
            )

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
            self._keep_thoughts(pool, session)
            self.client.stop(pool, session["name"])
            self._stopped.add(session["uid"])

    def _keep_thoughts(self, pool: str, session: Mapping[str, Any]) -> None:
        """An AI seat's thinking is gone with its Session. Never stands in the way of a stop."""
        key = session.get("key") or ""
        if not key.startswith(_PREFIXES["seat"]):
            return
        game_id, _, player = key.removeprefix(_PREFIXES["seat"]).partition("/")
        try:
            events = self.client.events(pool, session["name"])
            keep_thoughts(game_id, player, session["uid"], events, (self.client.token(pool),))
        except Exception as exc:  # noqa: BLE001 - the type only: a message may quote the text
            logger.warning("seat thoughts not kept (%s)", type(exc).__name__)
        self._tell_left(game_id, player)

    def _tell_left(self, game_id: str, player: str) -> None:
        if self._game_left is None:
            return
        try:
            self._game_left(game_id, player)
            self._left_untold.discard((game_id, player))
        except Exception as exc:  # noqa: BLE001 - the type only: a message may quote the text
            self._left_untold.add((game_id, player))
            logger.warning("game document not noted (%s)", type(exc).__name__)

    def _send(self, seat: _Seat) -> None:
        answer = self.client.send(
            pool=seat.pool,
            message_id=f"seat-{uuid.uuid4().hex}",
            key=seat.key,
            text=(self._buddy_brief if seat.role == "advisor" else self._brief)(
                seat.uid, seat.game_id, seat.player
            ),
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
        for game_id, player in list(self._left_untold):
            self._tell_left(game_id, player)
        steps = [
            (pool, self._tick_pool)
            for pool in dict.fromkeys([*self.pools.values(), self.buddy_pool])
        ]
        steps += [(after.pool, partial(self._tick_after, after)) for after in self._after]
        for pool, step in steps:
            try:
                step(pool)
            except Exception as exc:  # noqa: BLE001 - one pool down must not stop the others
                logger.warning("seat monitor skipped pool %s (%s)", pool, type(exc).__name__)

    def _tick_pool(self, pool: str) -> None:
        living: dict[str, Mapping[str, Any]] = {}
        role = "advisor" if pool == self.buddy_pool else "seat"
        prefix = _PREFIXES[role]
        for session in self.client.sessions(pool):
            key = session.get("key") or ""
            if not key.startswith(prefix) or session["uid"] in self._stopped:
                continue
            game_id, _, player = key.removeprefix(prefix).partition("/")
            state = self._probe(game_id, player)
            ended = session.get("phase") in _ENDED
            if state == GONE_GAME or (
                state == OVER and (ended or not self._lingers(role, game_id, player))
            ):
                self._stop_session(pool, session)
            elif not ended:
                living[key] = session
                self._adopt(pool, game_id, player, role)
        with self._lock:
            seats = [seat for seat in self._seats.values() if seat.pool == pool]
        for seat in seats:
            self._watch(seat, living.get(seat.key))

    def _adopt(self, pool: str, game_id: str, player: str, role: str) -> None:
        uid = (self._buddy_uid_of if role == "advisor" else self._uid_of)(game_id, player)
        with self._lock:
            if uid is not None and uid not in self._seats:
                # An outage is not the seat's silence: the game stood with nobody to serve it.
                seat = _Seat(
                    uid, game_id, player, pool, self._clock(), begun=self._wall(), role=role
                )
                self._seats[uid] = seat

    def _watch(self, seat: _Seat, session: Mapping[str, Any] | None) -> None:
        state = self._probe(seat.game_id, seat.player)
        if state == OVER and seat.role == "seat":
            self._ask(seat, session)
        if state in (OVER, GONE_GAME):
            lingers = state == OVER and session is not None
            if not (lingers and self._lingers(seat.role, seat.game_id, seat.player)):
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
        if seat.role == "advisor":
            self._note_queue(seat, session)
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
        if seat.role == "advisor" or self._wall() - since < self._abort:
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
        who = "buddy" if seat.role == "advisor" else "seat"
        if seat.nudges >= self._max_nudges:
            reason = f"the {who} did not move the game after {seat.nudges} nudges"
        elif seat.total_nudges >= self._max_nudges_per_game:
            reason = f"the {who} needed more than {seat.total_nudges} nudges in this game"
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

    def _ask(self, seat: _Seat, session: Mapping[str, Any] | None) -> None:
        """Send a match's question to the Session that played. Never to a new one: a Session
        the operator queued for it is taken back."""
        if self._question is None:
            return
        try:
            text = self._question(seat.game_id, seat.player)
            if text is None:
                return
            if session is None or session.get("phase") in _ENDED:
                if self._unasked is not None:
                    self._unasked(seat.game_id, seat.player)
                return
            if (seat.game_id, seat.player) in self._asked:
                return
            answer = self.client.send(
                pool=seat.pool,
                # The operator takes a message id once, also after a restart here.
                message_id=f"sideboard-{seat.game_id}",
                key=seat.key,
                text=text,
                followup=text,
                labels={"game": seat.game_id},
            )
            self._asked.add((seat.game_id, seat.player))
            if answer.get("item"):  # its Session ended since the list was read
                seat.item = answer["item"]
                if self._unasked is not None:
                    self._unasked(seat.game_id, seat.player)
                self._halt_session(seat)
        except Exception as exc:  # noqa: BLE001 - tried again on the next tick
            logger.warning("match question not sent (%s)", type(exc).__name__)

    def _lingers(self, role: str, game_id: str, player: str) -> bool:
        """Whether a finished game's seat is still left alone: to answer its match's question
        or to file its note."""
        if role != "seat":
            return False
        if self._question is not None and self._question(game_id, player) is not None:
            return True
        if self._note_pending is None or not self._note_pending(game_id, player):
            return False
        since = self._over.setdefault((game_id, player), self._wall())
        return self._wall() - since < NOTE_SECONDS

    def _give_up(self, seat: _Seat, reason: str) -> None:
        """Mark the seat stalled and stop its Session; a stop that fails is tried again on
        the next sweep."""
        seat.stalled = reason
        if seat.role == "advisor":
            self._note_buddy(seat, reason)
        self._halt_session(seat)

    def _note_queue(self, seat: _Seat, session: Mapping[str, Any] | None) -> None:
        if seat.phase == "Queued":
            if not seat.noted and self._clock() - seat.started >= _QUEUE_NOTE_SECONDS:
                seat.noted = True
                self._note_buddy(seat, "it is waiting for a free buddy slot")
        elif seat.noted and session is not None:
            seat.noted = False
            self._note_buddy(seat, None)

    def _note_buddy(self, seat: _Seat, failure: str | None) -> None:
        """The newest `ai_seat` row of a buddy is what its human's advice box shows."""
        from . import audit

        note = f"started as an agent session in pool {seat.pool}"
        if failure:
            note = f"NOT STARTED - {failure}"
        audit.record(seat.game_id, "ai_seat", player=seat.player, note=note, role=seat.role)

    # -- after a game ------------------------------------------------------------

    def start_after(self, game_id: str) -> None:
        """Every `AfterGame` Session of a finished game. Pending at once; sent off this
        thread, because a game ends inside a request."""
        for after in self._after:
            if after.done(game_id):
                continue
            with self._lock:
                if (after.kind, game_id) in self._jobs:
                    continue
                job = self._jobs[(after.kind, game_id)] = _Job(self._wall())
            threading.Thread(
                target=self._send_after, args=(after, game_id, job), daemon=True
            ).start()

    def _send_after(self, after: AfterGame, game_id: str, job: _Job) -> None:
        try:
            text = after.brief(game_id)
            if text is None:
                self._jobs.pop((after.kind, game_id), None)
                return
            job.item = self.client.send(
                pool=after.pool,
                message_id=f"{after.kind}-{game_id}",
                key=f"{after.kind}/{game_id}",
                text=text,
                followup=after.followup,
                labels={"game": game_id},
            ).get("item")
        except Exception as exc:  # noqa: BLE001 - stored as the failure, never raised
            logger.warning("%s session start failed (%s)", after.kind, type(exc).__name__)
            reason = f"the agent operator did not take it ({type(exc).__name__})"
            self._end_job(after, game_id, reason, False)

    def after_pending(self, game_id: str) -> bool:
        for after in (a for a in self._after if a.shown):
            job = self._jobs.get((after.kind, game_id))
            if job and self._wall() - job.started < after.seconds and not after.done(game_id):
                return True
        return False

    def _end_job(self, after: AfterGame, game_id: str, reason: str, invoked: bool) -> None:
        if not after.done(game_id):
            after.fail(game_id, reason, invoked)
        self._jobs.pop((after.kind, game_id), None)

    def _tick_after(self, after: AfterGame, pool: str) -> None:
        """The Sessions list is the record of what runs, so a restart adopts them."""
        prefix = f"{after.kind}/"
        listed = set()
        for session in self.client.sessions(pool):
            key = session.get("key") or ""
            if not key.startswith(prefix) or session["uid"] in self._stopped:
                continue
            game_id = key.removeprefix(prefix)
            listed.add(game_id)
            with self._lock:
                job = self._jobs.setdefault((after.kind, game_id), _Job(self._wall()))
            job.seen = True
            late = self._wall() - job.started >= after.seconds
            if late or session.get("phase") in _ENDED or after.done(game_id):
                self._stop_session(pool, session)
                reason = "it ran out of time" if late else "its session ended without filing it"
                self._end_job(after, game_id, reason, True)
        with self._lock:
            jobs = [(game, job) for (kind, game), job in self._jobs.items() if kind == after.kind]
        for game_id, job in jobs:
            if game_id in listed:
                continue
            if job.seen or after.done(game_id):
                self._end_job(after, game_id, "its session is gone", True)
            elif self._wall() - job.started >= after.seconds:
                if job.item:
                    self.client.delete_item(pool, job.item)
                self._end_job(after, game_id, "it got no free slot in time", False)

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


def seat_uid(game_id: str, player: str) -> str | None:
    from .store import store

    return next((u for u, name in store.seat_uids(game_id).items() if name == player), None)


def advisor_uid(game_id: str, player: str) -> str | None:
    from .store import store

    advisors = store.advisor_uids(game_id).items()
    return next((uid for uid, advisor in advisors if advisor.player == player), None)


def takes_note(game_id: str) -> bool:
    """A lobby game or a match that counts for scores."""
    from .store import store
    from .visibility import SCORED_GAMES, takes_reflection

    listed = game_id in store.ui_games() or game_id in SCORED_GAMES  # a match is not listed
    return listed and takes_reflection(game_id, store.owner_user_id(game_id))


def note_pending(game_id: str, player: str) -> bool:
    """An AI seat that has not filed its note yet, in a game that takes one."""
    from . import audit
    from .store import store

    if not takes_note(game_id):
        return False
    return player in store.ai_players(game_id) and not any(
        row["payload"].get("action") == audit.REFLECTION_ACTION
        and row["payload"]["detail"].get("player") == player
        for row in store.records(game_id)
    )


def _document_due(since: datetime, game_id: str, player: str) -> None:
    from . import player_upload

    player_upload.expect(game_id, player, since)


def ran_as_session(game_id: str) -> bool:
    """An AI seat of the game was started as a Session and played: its pool start is in the
    ledger, and so is a move of its own."""
    from .store import store

    ai = store.ai_players(game_id)
    started, moved = set(), set()
    for row in store.records(game_id):
        payload = row["payload"]
        detail = payload.get("detail") or {}
        player = detail.get("player")
        if player not in ai:
            continue
        if payload.get("action") == "ai_seat":
            note = str(detail.get("note"))
            if detail.get("role") == "seat" and note.startswith("started as an agent session"):
                started.add(player)
        elif _moves_the_game(payload):
            moved.add(player)
    return bool(started & moved)


def _script_writer(pool: str) -> AfterGame:
    from . import session_scripts

    def brief(game_id: str) -> str | None:
        return session_scripts.brief(game_id) if ran_as_session(game_id) else None

    def fail(game_id: str, reason: str, _invoked: bool) -> None:
        session_scripts.record_outcome(game_id, reasons=f"no scripts: {reason}")

    return AfterGame(
        "scripts",
        pool,
        brief=brief,
        followup="Call submit_scripts once, with a reason if there are no scripts, then stop.",
        done=session_scripts.reported,
        fail=fail,
        shown=False,
    )


# -- the process's one instance -------------------------------------------------------

_manager: SessionSeats | None = None
_manager_lock = threading.Lock()


def from_env(env: Mapping[str, str]) -> SessionSeats:
    from . import match_ai, player_upload, seat_brief, session_review

    rag = player_upload.Settings.from_env(env)
    url = (env.get("SESSION_OPERATOR_URL") or "").strip()
    if not url:
        raise ValueError("SESSION_OPERATOR_URL is not set")
    namespace = (env.get("SESSION_NAMESPACE") or "ai").strip()
    lobby = (env.get("AI_SEAT_MODE") or "").strip().lower() == MECHANISM
    after = [session_review.after_game(env.get("SEAT_REVIEW_POOL") or session_review.POOL)]
    if lobby:
        after.append(_script_writer(env.get("SEAT_SCRIPTS_POOL") or SCRIPTS_POOL))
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
        buddy_brief=partial(seat_brief.build, role="advisor"),
        after=after,
        note_pending=note_pending,
        read_pool=pool_reader(namespace),
        game_left=partial(_document_due, rag.since) if rag else None,
        question=match_ai.question,
        unasked=match_ai.give_up,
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
