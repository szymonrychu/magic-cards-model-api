"""Async simulator matches: the caller plays one seat, one Claude Session plays the other.

The game is booted in this process (`decks_api.boot_decklist_game`), owner `SIM_OWNER`, outside
the lobby (no slot, not listed, not reachable to an OIDC user). `start` answers at once with the
uid of the caller's seat (`me`, played over `/sim/play/mcp`); the boot (card resolution may be
cold) and the opponent's Session (`session_seats`, through the operator API) run in a background
thread, so the tool call stays under the call cap; `status` says `starting` until then and
`failed` if they fail. The pregame backstop (`ai_pregame`) acts for the opponent only. A match
whose opponent is gone, or whose caller owes a move and makes none for `claude_stall_abort_s`,
fails on a reaper pass instead of holding the slot. A match is bounded by `claude_deadline_s`.
On game over, at the deadline or on failure the opponent is stopped and the game is deleted; the
result is kept `result_ttl_s` in memory and `log_retention_s` as a row. A start that has not
finished `START_DEADLINE_S` after the call fails and frees the slot; a start thread that
finishes later cleans up what it created. `cancel` stops a live match the same way (status
`cancelled`) and keeps its log.

While a match is live, every answer holds only what the caller's seat can see: log rows pass
`visibility.redact_blind_log_entry`, card ids resolve only to public or own cards, and a seed
this server picked is not told. After any end everything opens.

Every terminal transition (done, deadline, failed, cancelled) goes through `_finish`: one
status-guarded claim under the match lock, the `ended` event, one count on
`mtg_sim_claude_matches_total{status}` and one cleanup, so a racing cancel and reaper pass
stop the opponent exactly once.

`status` answers from cached match state only: no cluster read, no lock held across I/O, so a
status call stays under MTG_SIM_CALL_TIMEOUT_S whatever the cluster does. The reaper (every
30 s) reads the opponent and the game and applies the transitions; it claims a transition under
the match lock and runs the cleanup I/O after releasing it.

Match rows are written by one background writer thread that coalesces the newest snapshot per
match and retries a failed write on its next pass; no tool call or reaper pass waits on the
database to write (reads stay direct).

Seat uids are credentials: only `start` answers one, the caller's own, and nothing logs one.
"""

from __future__ import annotations

import logging
import os
import random
import re
import threading
import time
import uuid
from collections.abc import Callable, Collection
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from magic_cards_model.models import CardState, Game, Zone
from prometheus_client import Counter, Gauge

from magic_cards_model_api import ai_seat, session_seats, visibility
from magic_cards_model_api.match_metrics import REGISTRY
from magic_cards_model_api.sim import gamelog
from magic_cards_model_api.sim.config import SimLimits
from magic_cards_model_api.sim.gamelog import TAIL_LINES, LogFilter, LogLine
from magic_cards_model_api.sim.manager import SimRefused
from magic_cards_model_api.sim.match import checked_support, resolve_deck
from magic_cards_model_api.sim.redact import redact, support_unknown

logger = logging.getLogger(__name__)

SIM_OWNER = visibility.SIM_OWNER
ME, OPPONENT = "me", "opponent"  # what the simulator's answers call the two seats
#: Their player names inside the game: neither is a word a seat means "myself" or "the other" by.
CALLER, RIVAL = "caller", "rival"
_WORDS = {CALLER: ME, RIVAL: OPPONENT}
EXPECTED_MINUTES = "10-20 per game"
NEXT_HINT = (
    "brief one subagent with match_id, player_uid and your analysis and let it play that seat"
    " over mtg-sim-play; do not play it yourself. When it is done, call"
    " sim_match_claude_wait(match_id) once for the result and the full log"
)
_LAST_LOG = 10
_SEATS = (CALLER, RIVAL)
_PREFIX_LEN = 8
#: Seat states in which nothing plays the opponent any more.
_DEAD_STATES = frozenset({"gone", "error"})
#: The branches the player dreamer pushes (`scripts/dream_guides.py` of the guides repo).
_PLAYS_BRANCH = re.compile(r"dream/[a-z0-9-]{1,100}")
#: Statuses that hold the match slot; every other status is in `TERMINAL`.
_LIVE = ("starting", "running", "stalled")
TERMINAL = frozenset({"done", "deadline", "failed", "cancelled"})
_REASON_MAX = 200
RESTART_ERROR = "the server restarted during the match; the log so far is kept"
#: The retention sweep of persisted rows runs at most this often (monotonic seconds).
_RETENTION_EVERY_S = 3600
_LIST_MAX = 50
LOG_LIMIT_MAX = 500
EXPORT_FORMATS = {"md": "text/markdown; charset=utf-8", "jsonl": "application/x-ndjson"}
#: A start (boot with cold card resolution, the opponent's Session) that has not finished after
#: this long is failed by the reaper and its slot freed; a healthy start takes seconds.
START_DEADLINE_S = 300.0

MATCHES = Counter(
    "mtg_sim_claude_matches",
    "Simulator matches by final status",
    ["status"],
    registry=REGISTRY,
)
STALL_SECONDS = Gauge(
    "mtg_sim_claude_stall_seconds",
    "Seconds without a new record of the longest-stalled live simulator match (0 when none)",
    registry=REGISTRY,
)


_EPOCH = datetime.min.replace(tzinfo=UTC)
STALLED_NOTE = (
    "the match is stalled; call sim_match_claude_cancel(match_id) or"
    " sim_match_claude_wait(match_id) again"
)


@dataclass(frozen=True)
class WaitTick:
    """What `sim_match_claude_wait` reports between reads: the cached status, and with a log
    read the newest record's seq and its compact line (`None` when nothing is new)."""

    status: str
    turn: int | None
    step: str | None
    last_seq: int | None
    newest_line: str | None


def _count(status: str) -> None:
    MATCHES.labels(status=status).inc()


@dataclass
class _ClaudeMatch:
    match_id: str
    decks: dict[str, str]  # seat -> deck label
    seed: int
    seed_given: bool  # the caller passed it, so it may be told while the match is live
    started: float
    opponent: tuple[str, str]  # (model, effort)
    first: str  # the seat that takes the first turn
    counts_for_scores: bool = False
    plays_branch: str | None = None  # the unmerged guides branch the opponent's scripts come from
    over_since: float | None = None  # clock time the reaper first saw the game over
    game_id: str | None = None  # set once the background boot has booted the game
    uids: dict[str, str] = field(default_factory=dict)  # seat -> uid; credentials
    status: str = "starting"
    opponent_state: str = "unknown"
    to_move: str | None = None
    #: (clock time, newest game movement) since which the caller has owed a move.
    owed: tuple[float, float] | None = None
    checked: float | None = None  # clock time of the reaper's last seat and game read
    booting: threading.Thread | None = None
    turn: int | None = None
    step: str | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    finished: float | None = None
    started_wall: datetime | None = None  # wall time of `start`, the row's started_at
    finished_wall: datetime | None = None  # stamped when the match first becomes terminal
    support: dict[str, Any] = field(default_factory=lambda: support_unknown("pending"))
    lock: threading.Lock = field(default_factory=threading.Lock)
    last_seq: int | None = None  # newest `records.seq` the reaper saw
    last_progress: float | None = None  # clock time of the last new record (or of `running`)
    stalled_reason: str | None = None
    ended: threading.Event = field(default_factory=threading.Event)  # set on the terminal claim

    def secrets(self) -> list[str]:
        return [s for uid in self.uids.values() for s in (uid, uid[:_PREFIX_LEN])]


class ClaudeMatchManager:
    def __init__(
        self,
        limits: SimLimits,
        clock: Callable[[], float] = time.monotonic,
        wall: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._limits = limits
        self._clock = clock
        self._wall = wall
        # Row writes go through one background writer (see `_persist`): callers never
        # block on the database.
        self._wlock = threading.Lock()
        self._wake = threading.Condition(self._wlock)  # new snapshot, or shutdown
        self._idle = threading.Condition(self._wlock)  # writer drained (flush_persist)
        self._pending: dict[str, dict[str, Any]] = {}  # newest unwritten snapshot per match
        self._writing = False
        self._writer: threading.Thread | None = None
        self._closing = False
        self._persist_retry_s = 5.0
        self._last_retention: float | None = None
        self._lock = threading.Lock()
        self._matches: dict[str, _ClaudeMatch] = {}

    def live_ids(self) -> list[str]:
        """Ids of the match runs currently held (the test suite's leak guard reads this)."""
        with self._lock:
            return list(self._matches)

    def is_caller_uid(self, uid: str) -> bool:
        """Whether `uid` opens the caller's seat of a live match."""
        with self._lock:
            matches = list(self._matches.values())
        return any(uid and m.status in _LIVE and m.uids.get(CALLER) == uid for m in matches)

    def is_starting_uid(self, uid: str) -> bool:
        with self._lock:
            matches = list(self._matches.values())
        return any(m.status == "starting" and m.uids.get(CALLER) == uid for m in matches)

    def start(
        self,
        deck: str,
        opponent_deck: str,
        opponent: dict[str, str] | None = None,
        on_the_play: str | None = None,
        seed: int | None = None,
        counts_for_scores: bool = False,
        plays_branch: str | None = None,
    ) -> dict[str, Any]:
        if missing := session_seats.missing_settings(os.environ):
            raise SimRefused(
                "Simulator matches are not set up on this deployment: the opponent is a Session"
                f" of the agent operator and {' and '.join(missing)} is not set."
            )
        if on_the_play not in (None, ME, OPPONENT):
            raise SimRefused('on_the_play must be "me", "opponent" or null (random).')
        if plays_branch is not None and not _PLAYS_BRANCH.fullmatch(plays_branch):
            raise SimRefused("plays_branch must be a dream/<name> branch of the deck guides.")
        if plays_branch is not None and counts_for_scores:
            raise SimRefused("A match that tries a plays_branch cannot count for scores.")
        try:
            label_me, text_me = resolve_deck(deck)
            label_opponent, text_opponent = resolve_deck(opponent_deck)
        except ValueError as exc:
            raise SimRefused(str(exc)) from exc
        settings = self._opponent_settings(opponent)
        seed_given = seed is not None
        if seed is None:
            seed = random.SystemRandom().randrange(2**31)
        first = on_the_play or (ME if random.Random(seed).random() < 0.5 else OPPONENT)
        first = CALLER if first == ME else RIVAL
        uid = uuid.uuid4().hex
        match = _ClaudeMatch(
            f"claude-{uuid.uuid4().hex}",
            {ME: label_me, OPPONENT: label_opponent},
            seed,
            seed_given,
            self._clock(),
            settings,
            first,
            counts_for_scores,
            plays_branch,
            uids={CALLER: uid},
        )
        with self._lock:
            active = [m for m in self._matches.values() if m.status in _LIVE]
            if len(active) >= self._limits.max_claude_matches:
                oldest = min(active, key=lambda m: m.started)
                minutes = int((self._clock() - oldest.started) // 60)
                verb = "being started" if oldest.status == "starting" else oldest.status
                raise SimRefused(
                    f"A match is already {verb} ({minutes} min elapsed; it is bounded"
                    f" by the {self._limits.claude_deadline_s:g} s seat deadline). Only one"
                    " runs at a time: wait for it or retry later."
                )
            self._matches[match.match_id] = match
        match.started_wall = self._wall()
        self._persist(match)
        match.booting = threading.Thread(
            target=self._start_in_background,
            args=(match, {CALLER: text_me, RIVAL: text_opponent}),
            daemon=True,
            name=f"{match.match_id}-start",
        )
        match.booting.start()
        out = {
            "match_id": match.match_id,
            "status": "starting",
            "player_uid": uid,
            "expected_minutes": EXPECTED_MINUTES,
            "next": NEXT_HINT,
            "decks": dict(match.decks),
            "opponent": _echo(settings),
        }
        if seed_given:
            out["seed"] = seed
        return out

    @staticmethod
    def _opponent_settings(opponent: dict[str, str] | None) -> tuple[str, str]:
        """The opponent's (model, effort): a pair a seat pool plays, the first pool by default."""
        pools = session_seats.pools_from_env(os.environ)
        if opponent is None:
            return next(iter(pools))
        if set(opponent) != {"model", "effort"}:
            raise SimRefused("opponent: give exactly model and effort.")
        pair = (opponent["model"], opponent["effort"])
        if refused := session_seats.refusal_for(pools, *pair):
            raise SimRefused(f"opponent: {refused}.")
        return pair

    def _start_in_background(self, match: _ClaudeMatch, texts: dict[str, str]) -> None:
        """Boot, start the pregame backstop and the opponent; on any failure fail the match.

        The match holds its slot while this runs (status `starting`). A failure frees it:
        whatever was created (the game, the Session, the backstop) is cleaned up and the reason
        is a fixed text or an exception type, never a message that may echo an operator error.
        """
        try:
            error = self._boot(match, texts)
        except BaseException as exc:  # noqa: BLE001 - a crashed start must free the slot
            logger.warning("claude sim match start failed (%s)", type(exc).__name__)
            error = f"The match could not be started ({type(exc).__name__}). Try again."
        if error is None:
            with match.lock:
                promoted = match.status == "starting"
                if promoted:
                    match.status = "running"
                    match.last_progress = self._clock()
            if promoted:
                self._persist(match)
                return
        elif self._finish(match, "failed", error, expect=("starting",)):
            return
        # Already failed by the start deadline or cancelled while this thread ran: clean up
        # everything it created (it may have created more after that cleanup).
        self._cleanup(match)

    def _boot(self, match: _ClaudeMatch, texts: dict[str, str]) -> str | None:
        """The slow half of `start`. Returns `None` once the opponent runs, else the reason."""
        from magic_cards_model_api import ai_pregame, seat_brief
        from magic_cards_model_api.agent_settings import AgentSettings
        from magic_cards_model_api.decks_api import boot_decklist_game

        threading.Thread(
            target=self._compute_support,
            args=(match, texts[CALLER], texts[RIVAL]),
            daemon=True,
            name=f"{match.match_id}-support",
        ).start()
        model, effort = match.opponent
        agent = AgentSettings.default(os.environ).model_copy(
            update={"model": model, "effort": effort}
        )
        order = sorted(_SEATS, key=lambda seat: seat != match.first)
        try:
            game_id, by_name, _ = boot_decklist_game(
                [(seat, texts[seat], seat == RIVAL) for seat in order],
                match.seed,
                SIM_OWNER,
                {RIVAL: agent},
                {CALLER: match.uids[CALLER]},
            )
        except ValueError as exc:  # an illegal list: the message names the cards
            return str(exc)
        except Exception as exc:  # noqa: BLE001
            logger.warning("claude sim match boot failed (%s)", type(exc).__name__)
            return f"The match could not be booted ({type(exc).__name__}). Try again."
        with match.lock:
            match.game_id, match.uids = game_id, by_name
            if match.counts_for_scores:
                visibility.SCORED_GAMES.add(game_id)
            if match.status != "starting":
                return "abandoned"  # the start deadline passed; the caller cleans up
        if match.plays_branch and not seat_brief.register_from_branch(
            game_id, by_name[RIVAL], texts[RIVAL], match.plays_branch
        ):
            return "plays_branch holds no play scripts for opponent_deck, or cannot be read."
        # The opponent's pregame backstop: a seat that exits after its keep would otherwise
        # leave the game in PREGAME_ACTIONS until the deadline. The caller's seat is its own.
        ai_pregame.start(game_id, [RIVAL])
        try:
            started = ai_seat.registry.start_session(
                uid=by_name[RIVAL],
                game_id=game_id,
                player=RIVAL,
                agent=agent,
            )
        except Exception as exc:  # noqa: BLE001 - registry.start should never raise
            logger.warning("claude sim seat start raised (%s)", type(exc).__name__)
            started = {}
        if started.get("mechanism") != session_seats.MECHANISM:
            # The fallback's reason may echo an operator error: not answered.
            return "The opponent could not be started, so nothing is running. Retry later."
        return None

    @staticmethod
    def _compute_support(match: _ClaudeMatch, text_a: str, text_b: str) -> None:
        match.support = checked_support(text_a, text_b)

    def _find(self, match_id: str) -> _ClaudeMatch | None:
        with self._lock:
            return self._matches.get(match_id)

    def _unknown(self, match_id: str) -> SimRefused:
        return SimRefused(
            f"No Claude match {match_id}; finished matches are kept"
            f" {self._limits.log_retention_s:g} s. Start one with sim_match_claude_start, or"
            " list recent ones with sim_match_claude_list."
        )

    def status(self, match_id: str) -> dict[str, Any]:
        """The match as the reaper last saw it; no cluster I/O, no lock held across I/O.
        A match this process no longer holds (result TTL, restart) answers from its row."""
        match = self._find(match_id)
        if match is not None:
            return self._answer(match)
        row = self._row(match_id)
        if row is None:
            raise self._unknown(match_id)
        return self._answer_from_row(row)

    def cancel(self, match_id: str, reason: str | None = None) -> dict[str, Any]:
        """Stop a starting, running or stalled match: opponent stopped, game deleted, slot freed,
        log kept. A terminal match answers its final status unchanged, and so does a match
        known only from its persisted row (nothing in this process to stop)."""
        match = self._find(match_id)
        if match is None:
            row = self._row(match_id)
            if row is None:
                raise self._unknown(match_id)
            lines = self._log_lines_for(row.get("game_id"), [], LogFilter())
            out = self._answer_from_row(row)
            return {
                **out,
                "log_tail": gamelog.render(lines[-TAIL_LINES:]),
                "export": self.export_handle(match_id),
            }
        error = "cancelled by caller"
        text = " ".join(gamelog.ascii_text(reason or "").split())[:_REASON_MAX]
        if text:
            error = f"{error}: {text}"
        with match.lock:
            over = match.over_since is not None
        if over:  # only the look back was outstanding
            self._finish(match, "done", None)
        else:
            self._finish(match, "cancelled", error)
        with match.lock:
            game_id, status = match.game_id, match.status
        lines = self._log_lines_for(game_id, match.secrets(), LogFilter(), blind=status in _LIVE)
        return {
            **self._answer(match),
            "log_tail": gamelog.render(lines[-TAIL_LINES:]),
            "export": self.export_handle(match_id),
        }

    def _game_ref(self, match_id: str) -> tuple[_ClaudeMatch | None, dict[str, Any] | None]:
        """The in-memory match, else its persisted row; refused like `status` when neither."""
        match = self._find(match_id)
        if match is not None:
            return match, None
        row = self._row(match_id)
        if row is None:
            raise self._unknown(match_id)
        return None, row

    def log(
        self,
        match_id: str,
        since_seq: int = 0,
        limit: int = 200,
        turn: int | str | None = None,
        seat: str | None = None,
        kinds: str = "plays",
        reasoning: bool = True,
        board: str = "changes",
    ) -> dict[str, Any]:
        """One page of the compact-v1 log of a match, live or finished (see `gamelog`).

        Pass `next_seq` back as `since_seq` while `more`. A match with no game (the start
        failed before boot) answers an empty log with a note, never an error."""
        limit = max(1, min(int(limit), LOG_LIMIT_MAX))
        since_seq = max(0, int(since_seq))
        try:
            flt = gamelog.parse_filter(turn, seat, kinds, reasoning, board, limit)
        except ValueError as exc:
            raise SimRefused(str(exc)) from exc
        match, row = self._game_ref(match_id)
        if match is not None:
            with match.lock:
                game_id, status, step = match.game_id, match.status, match.step
                cur_turn, stalled_reason = match.turn, match.stalled_reason
            secrets = match.secrets()
        else:
            assert row is not None
            game_id, status, step = row.get("game_id"), row["status"], None
            cur_turn, stalled_reason = None, row.get("stalled_reason")
            secrets = []  # the seat uids are gone with the process
        out: dict[str, Any] = {
            "match_id": match_id,
            "status": status,
            "format": gamelog.FORMAT,
            "lines": "",
            "first_seq": None,
            "last_seq": None,
            "next_seq": since_seq,
            "more": False,
            "total_rows": 0,
            "turn": cur_turn,
            "step": step,
        }
        if game_id is None:
            out["note"] = "the match has no game log (it failed before the game was booted)"
            return out
        lines = self._log_lines_for(game_id, secrets, flt, since_seq, blind=status in _LIVE)
        kept, more = gamelog.page(lines, limit, gamelog.LOG_ANSWER_MAX_CHARS)
        text = gamelog.render(kept)
        actions = [line for line in kept if not line.header]
        if kept:
            out["first_seq"] = kept[0].seq
            out["last_seq"] = kept[-1].end_seq or kept[-1].seq
        if actions:
            out["next_seq"] = actions[-1].end_seq or actions[-1].seq
        out["more"] = more
        total = self._max_seq(game_id)
        out["total_rows"] = total or 0
        if status == "stalled" and stalled_reason:
            stall = gamelog.ascii_text(f"-- stalled: {stalled_reason}")
            for secret in secrets:
                stall = stall.replace(secret, "<redacted>")
            text = f"{text}\n{stall}" if text else stall
        out["lines"] = text  # scrubbed per line above; redact() would blank the whole log
        return out

    def wait_tick(self, match_id: str, read_log: bool, after_seq: int = 0) -> WaitTick:
        """The wait loop's view of a match. `read_log=False` reads the in-memory cache only (a
        match this process does not hold answers its row status); `read_log=True` also reads
        the newest record seq and, when it is above `after_seq`, that record's compact line."""
        match, row = self._game_ref(match_id)
        if match is None:
            assert row is not None
            return WaitTick(row["status"], None, None, row.get("last_seq"), None)
        with match.lock:
            status, turn, step = match.status, match.turn, match.step
            last_seq, game_id = match.last_seq, match.game_id
        if not read_log:
            return WaitTick(status, turn, step, last_seq, None)
        newest = self._max_seq(game_id)
        if newest is None:
            return WaitTick(status, turn, step, last_seq, None)
        line = None
        if newest > after_seq:
            # since_seq=N answers the rows after N, so the newest row needs N = newest - 1.
            flt = LogFilter(board="none")
            lines = self._log_lines_for(
                game_id, match.secrets(), flt, since_seq=newest - 1, blind=status in _LIVE
            )
            actions = [x for x in lines if not x.header]
            line = actions[-1].text if actions else None
        return WaitTick(status, turn, step, newest, line)

    def wait_answer(self, match_id: str) -> dict[str, Any]:
        """The answer of `sim_match_claude_wait`: the result, the seats and the compact log
        (head and tail within `WAIT_LOG_MAX_CHARS`), redacted with the match secrets."""
        match, row = self._game_ref(match_id)
        if match is not None:
            base = self._answer(match)
            with match.lock:
                game_id, stalled_reason = match.game_id, match.stalled_reason
            secrets = match.secrets()
        else:
            assert row is not None
            base = self._answer_from_row(row)
            game_id, stalled_reason = row.get("game_id"), row.get("stalled_reason")
            secrets = []  # the seat uids are gone with the process
        result = base.get("result") or {}
        status = base["status"]
        lines = self._log_lines_for(game_id, secrets, LogFilter(), blind=status in _LIVE)
        kept, truncated = gamelog.head_tail(lines, gamelog.WAIT_LOG_MAX_CHARS)
        marker = next((x for x in kept if x.header and x.text.startswith("... ")), None)
        total = self._max_seq(game_id)
        out: dict[str, Any] = {
            "match_id": match_id,
            "status": status,
            "winner": result.get("winner"),
            "drawn": result.get("drawn"),
            "turns": result.get("turns", base.get("turn")),
            "error": base.get("error"),
            "stalled_reason": stalled_reason,
            "duration_s": base["elapsed_s"],
            "decks": base["decks"],
            "opponent": base["opponent"],
            "to_move": base.get("to_move"),
            "log": {
                "format": gamelog.FORMAT,
                "lines": gamelog.render(kept),
                "first_seq": kept[0].seq if kept else None,
                "last_seq": (kept[-1].end_seq or kept[-1].seq) if kept else None,
                "total_rows": total or 0,
                "truncated": truncated,
                "next_seq": marker.seq if truncated and marker is not None else None,
            },
            "export": self.export_handle(match_id),
            **{key: base[key] for key in base if key == "seed" or key.startswith("support_")},
        }
        if status == "stalled":
            out["note"] = STALLED_NOTE
        # The lines are scrubbed per line already, so this blanks no log text.
        return redact(out, secrets)

    @staticmethod
    def export_handle(match_id: str) -> dict[str, str]:
        """Where the whole log of a match is downloaded (HTTP only, behind the sim bearer)."""
        base = f"{ai_seat.api_service_url()}/sim/matches/{match_id}"
        return {
            "markdown": f"{base}/export.md",
            "jsonl": f"{base}/export.jsonl",
            "fetch": (
                'curl -fsS -H "Authorization: Bearer $MTG_SIM_TOKEN" -o <file> <url>'
                " (in-cluster only)"
            ),
        }

    def export(self, match_id: str, fmt: str) -> tuple[str, str]:
        """The whole match as a document: `(body, media type)` for `fmt` "md" or "jsonl".

        A match with no ledger (failed before boot, cancelled while starting, row-only after a
        restart whose game is gone) exports its header and an empty log. Seat uids are removed
        by substring, never by replacing the body."""
        if fmt not in EXPORT_FORMATS:
            raise SimRefused('export format must be "md" or "jsonl"')
        match, row = self._game_ref(match_id)
        if match is not None:
            header = self._answer(match)
            with match.lock:
                game_id, header["stalled_reason"] = match.game_id, match.stalled_reason
            secrets = match.secrets()
        else:
            assert row is not None
            header = self._answer_from_row(row)
            game_id, header["stalled_reason"] = row.get("game_id"), row.get("stalled_reason")
            secrets = []  # the seat uids are gone with the process
        scrub = self._scrubber(secrets)
        ledger = self._read_ledger(game_id, blind=header["status"] in _LIVE)
        rows, names = (ledger[0], ledger[2]) if ledger is not None else ([], lambda _v: None)
        if fmt == "jsonl":
            return gamelog.render_jsonl(rows, scrub), EXPORT_FORMATS[fmt]
        return gamelog.render_markdown(header, rows, names, scrub), EXPORT_FORMATS[fmt]

    def list(self, limit: int = 10) -> dict[str, Any]:
        """Recent matches, newest first: persisted rows, with a match held in memory
        reporting its live status. A store failure leaves the in-memory matches."""
        limit = max(1, min(_LIST_MAX, int(limit)))
        entries: dict[str, dict[str, Any]] = {}
        try:
            from magic_cards_model_api.store import store

            rows = store.list_sim_claude_matches(limit)
        except Exception as exc:  # noqa: BLE001 - the list stands without the table
            logger.warning("claude sim list failed (%s)", type(exc).__name__)
            rows = []
        for row in rows:
            result = row.get("result") or {}
            entries[row["match_id"]] = {
                "match_id": row["match_id"],
                "status": row["status"],
                "decks": row["decks"],
                "opponent": row["seats"].get(OPPONENT),
                "started_at": row["started_at"],
                "finished_at": row["finished_at"],
                "turns": result.get("turns"),
                "winner": result.get("winner"),
                "error": row["error"],
            }
        with self._lock:
            held = list(self._matches.values())
        for match in held:
            with match.lock:
                result = match.result or {}
                entries[match.match_id] = {
                    "match_id": match.match_id,
                    "status": match.status,
                    "decks": dict(match.decks),
                    "opponent": _echo(match.opponent),
                    "started_at": match.started_wall,
                    "finished_at": match.finished_wall,
                    "turns": result.get("turns"),
                    "winner": result.get("winner"),
                    "error": match.error,
                }
        newest = sorted(entries.values(), key=lambda e: e["started_at"] or _EPOCH, reverse=True)
        for entry in newest:
            for key in ("started_at", "finished_at"):
                if entry[key] is not None:
                    entry[key] = entry[key].isoformat()
        return {"matches": newest[:limit]}

    def _row(self, match_id: str) -> dict[str, Any] | None:
        from magic_cards_model_api.store import store

        try:
            row = store.get_sim_claude_match(match_id)
        except Exception as exc:  # noqa: BLE001 - an unreadable row is an unknown match
            logger.warning("claude sim row read failed (%s)", type(exc).__name__)
            return None
        if row is None or row["status"] not in _LIVE:
            return row
        # A live row this process does not hold is an orphan (the restart sweep missed it):
        # its seats are gone, so it is the restart failure. A snapshot still queued for the
        # writer is newer than the row and wins.
        with self._wlock:
            queued = self._pending.get(match_id)
            if queued is not None:
                return dict(queued)
            row = {
                **row,
                "status": "failed",
                "error": RESTART_ERROR,
                "finished_at": row.get("finished_at") or self._wall(),
                "stalled_reason": None,
            }
            self._enqueue(row)
        return dict(row)

    def _persist(self, match: _ClaudeMatch) -> None:
        """Queue the match header row for the background writer (written eventually).
        Never blocks on the store and never raises: the match runs from memory when the store
        is down. The snapshot is taken here under the match lock (no I/O)."""
        # The snapshot is taken while holding the queue lock (order: _wlock, then match.lock;
        # nothing takes them the other way round), so snapshot order is enqueue order.
        with self._wlock:
            with match.lock:
                row = {
                    "match_id": match.match_id,
                    "game_id": match.game_id,
                    "decks": dict(match.decks),
                    "seed": match.seed,
                    "counts_for_scores": match.counts_for_scores,
                    "seats": {OPPONENT: _echo(match.opponent)},
                    "status": match.status,
                    "error": match.error,
                    # last_log carries seat reasoning: scrub it so no row ever holds a uid
                    "result": gamelog.scrub_values(match.result, self._scrubber(match.secrets())),
                    "started_at": match.started_wall,
                    "finished_at": match.finished_wall,
                    "last_seq": match.last_seq,
                    "last_progress_at": (
                        None
                        if match.last_progress is None
                        else self._wall() - timedelta(seconds=self._clock() - match.last_progress)
                    ),
                    "stalled_reason": match.stalled_reason,
                }
            self._enqueue(row)

    def _enqueue(self, row: dict[str, Any]) -> None:
        """Queue one snapshot (call with `_wlock` held): the newest wins, but a terminal
        snapshot is never replaced by a live one."""
        queued = self._pending.get(row["match_id"])
        if queued is None or queued["status"] not in TERMINAL or row["status"] in TERMINAL:
            self._pending[row["match_id"]] = row
        self._closing = False
        if self._writer is None:
            self._writer = threading.Thread(
                target=self._write_loop, daemon=True, name="claude-sim-persist"
            )
            self._writer.start()
        self._wake.notify_all()

    def _write_loop(self) -> None:
        """The one writer of match rows: drains the pending snapshots outside every manager
        and match lock. A failed write keeps its snapshot (unless a newer one arrived) and is
        retried on the next pass; the thread exits when nothing is pending."""
        from magic_cards_model_api.store import store

        while True:
            with self._wlock:
                if not self._pending or self._closing:
                    self._writer = None
                    self._idle.notify_all()
                    return
                batch, self._pending = self._pending, {}
                self._writing = True
            failed: dict[str, dict[str, Any]] = {}
            for match_id, row in batch.items():
                try:
                    store.put_sim_claude_match(row)
                except Exception as exc:  # noqa: BLE001 - persistence must never stop a match
                    logger.warning("claude sim match persist failed (%s)", type(exc).__name__)
                    failed[match_id] = row
            with self._wlock:
                self._writing = False
                for match_id, row in failed.items():
                    self._pending.setdefault(match_id, row)  # keep, unless superseded
                if not self._pending:
                    self._writer = None
                    self._idle.notify_all()
                    return
                self._idle.notify_all()
                if failed and not self._closing:
                    self._wake.wait(self._persist_retry_s)

    def flush_persist(self, timeout: float = 5.0) -> bool:
        """Wait until every queued row is written; True when drained, False on timeout."""
        deadline = time.monotonic() + timeout
        with self._wlock:
            while self._pending or self._writing:
                left = deadline - time.monotonic()
                if left <= 0:
                    return False
                self._idle.wait(left)
        return True

    def shutdown(self, timeout: float = 5.0) -> None:
        """Flush the queued rows (bounded) and stop the writer; a later persist restarts it."""
        self.flush_persist(timeout)
        with self._wlock:
            self._closing = True
            self._pending.clear()
            writer = self._writer
            self._wake.notify_all()
        if writer is not None:
            writer.join(timeout=timeout)

    def _answer_from_row(self, row: dict[str, Any]) -> dict[str, Any]:
        """`_answer` for a match this process does not hold: the persisted header."""
        status = row["status"]
        started, finished = row["started_at"], row["finished_at"]
        end = finished if finished is not None else self._wall()
        out: dict[str, Any] = {
            "match_id": row["match_id"],
            "status": status,
            "elapsed_s": round((end - started).total_seconds(), 1),
            "deadline_s": self._limits.claude_deadline_s,
            "decks": dict(row["decks"]),
            "turn": None,
            "step": None,
            "to_move": None,
            "opponent": {"state": "stopped", **(row["seats"].get(OPPONENT) or {})},
            **support_unknown("unavailable"),
        }
        if status in TERMINAL:
            out["seed"] = row["seed"]
        if row.get("result") is not None:
            out["result"] = row["result"]
        if row.get("error") is not None:
            out["error"] = row["error"]
        return redact(out)

    def _finish(
        self,
        match: _ClaudeMatch,
        status: str,
        error: str | None,
        *,
        expect: Collection[str] = _LIVE,
        cleanup: bool = True,
    ) -> bool:
        """The one terminal transition: claim it only from a status in `expect`, set the
        result, `ended` and the metric, then clean up outside the lock. Returns whether this
        call claimed it (a racing caller that lost does nothing)."""
        result = self._result_of(match)
        with match.lock:
            if match.status not in expect:
                return False
            match.status, match.error, match.finished = status, error, self._clock()
            match.finished_wall = self._wall()
            if result is not None:
                match.result = result
            match.ended.set()
        _count(status)
        if cleanup:
            self._cleanup(match)  # before the row write: seats and game never wait on the store
        self._persist(match)
        return True

    def _result_of(self, match: _ClaudeMatch) -> dict[str, Any] | None:
        """Winner, drawn, turns and the last log lines of the match's game, or `None` when
        the game is not readable (not booted, gone or unloadable). Call without the lock."""
        from magic_cards_model_api.store import store

        with match.lock:
            game_id = match.game_id
        if game_id is None:
            return None
        try:
            game = store.get(game_id)
        except Exception as exc:  # noqa: BLE001 - GameUnloadable or a read failure: no result
            logger.warning("claude sim result read failed (%s)", type(exc).__name__)
            return None
        if game is None:
            return None
        turn = game.turn
        return {
            "winner": _WORDS.get(game.winner),
            "drawn": bool(game.drawn),
            "turns": turn.turn_number if turn is not None else None,
            "last_log": self._last_log(game_id),
        }

    @staticmethod
    def _log_lines_for(
        game_id: str | None,
        secrets: list[str],
        flt: LogFilter,
        since_seq: int = 0,
        *,
        blind: bool = False,
    ) -> list[LogLine]:
        """The compact-v1 lines of a game's ledger, live or deleted, secrets scrubbed; `blind`
        for a live match.

        `since_seq > 0` projects only the rows after `since_seq` (that row itself is read as
        the delta baseline). `[]` when there is no game or the read fails.
        """
        ledger = ClaudeMatchManager._read_ledger(game_id, since_seq, blind=blind)
        if ledger is None:
            return []
        rows, baseline, names = ledger
        if not blind:
            flt = replace(flt, refused=True)
        return gamelog.project(
            rows, names, flt, baseline=baseline, scrub=ClaudeMatchManager._scrubber(secrets)
        )

    @staticmethod
    def _scrubber(secrets: list[str]) -> Callable[[str], str]:
        def scrub(text: str) -> str:
            for secret in secrets:
                if secret:
                    text = text.replace(secret, "<redacted>")
            return text

        return scrub

    @staticmethod
    def _read_ledger(
        game_id: str | None, since_seq: int = 0, *, blind: bool = False
    ) -> tuple[list[dict[str, Any]], dict[str, Any] | None, gamelog.Names] | None:
        """(rows, baseline snapshot, card name resolver) of a live or archived game; None when
        there is no game or the read fails (the answer stands without its log). `blind` cuts
        rows and names to what the caller's seat can see."""
        from magic_cards_model_api.store import store

        if game_id is None:
            return None
        try:
            baseline = None
            if since_seq > 0:
                rows = store.records_since(game_id, since_seq - 1)
                if rows:
                    baseline = rows[0]["payload"].get("snapshot")
                    rows = rows[1:]
            else:
                rows = store.records(game_id)
        except Exception as exc:  # noqa: BLE001 - the answer stands without its log
            logger.warning("claude sim log read failed (%s)", type(exc).__name__)
            return None
        try:
            game = store.get(game_id)
            if game is None:
                archived = store.archived(game_id)
                game = archived.game if archived is not None else None
        except Exception as exc:  # noqa: BLE001 - GameUnloadable: names fall back to "card"
            logger.warning("claude sim log names read failed (%s)", type(exc).__name__)
            game = None

        def names(value: str) -> str | None:
            try:
                found = game.find_by_id(UUID(value)) if game is not None else None
            except Exception:  # noqa: BLE001 - not a card id of this game
                return None
            return getattr(found, "name", None)

        if not blind:
            recorded: dict[str, str] | None = None

            def final_names(value: str) -> str | None:
                nonlocal recorded
                if name := names(value):
                    return name
                if recorded is None:
                    recorded = _recorded_names(game_id)
                return recorded.get(value)

            return _labelled(rows), _relabel(baseline), final_names
        rows = [
            {**row, "payload": payload}
            for row in rows
            if (payload := visibility.redact_blind_log_entry(row["payload"], CALLER)) is not None
        ]
        if baseline is not None:
            baseline = visibility.redact_snapshot(baseline, CALLER)
        public = visible_ids(game)

        def seen_names(value: str) -> str | None:
            try:
                return names(value) if UUID(value) in public else "card"
            except ValueError:
                return None

        return _labelled(rows), _relabel(baseline), seen_names

    def _advance(self, match: _ClaudeMatch) -> None:
        """The reaper's pass over one match: read opponent and game, apply the transitions.

        All reads and the cleanup run without `match.lock`; the lock only guards the cached
        fields and the claim of a transition, so `status` never waits on cluster I/O.
        """
        from magic_cards_model_api.repository import GameUnloadable
        from magic_cards_model_api.store import store

        with match.lock:
            if match.status == "starting":
                if self._clock() - match.started < self._start_deadline_s():
                    return
                start_timed_out = True
            elif match.status not in ("running", "stalled"):
                return
            else:
                start_timed_out = False
                uid, game_id = match.uids[RIVAL], match.game_id
        if start_timed_out:
            # Cleans up what the start created so far; its thread cleans up the rest.
            self._finish(
                match,
                "failed",
                f"The match did not finish starting within {self._start_deadline_s():g} s"
                " (card resolution or the agent operator hung), so it stopped. Try again.",
                expect=("starting",),
            )
            return
        state = _seat_state(uid)
        try:
            game = store.get(game_id)
        except GameUnloadable:
            game = None
        turn = game.turn if game is not None else None
        seq = self._max_seq(game_id) if game is not None else None
        to_move, moved = None, 0.0
        if game is not None and not game.is_over:
            to_move = _to_move(game_id)
            if to_move == CALLER:
                moved = self._moved_at(game_id)
        status, error = None, None
        if game is None:
            status = "failed"
            error = "The game is gone (ended outside the sim), so the match stopped."
        elif game.is_over:
            if self._awaits_look_back(match, game, uid, state):
                return  # the seat and the game stay until it is filed
            status = "done"
        elif self._clock() - match.started >= self._limits.claude_deadline_s:
            status = "deadline"
        elif state in _DEAD_STATES:
            status = "failed"
            error = (
                "The opponent's seat stopped (gone or error) before the game ended, so the"
                " match stopped; the result is the game so far."
            )
        abort = self._limits.claude_stall_abort_s
        with match.lock:
            if match.status not in ("running", "stalled"):
                return
            now = self._clock()
            match.opponent_state, match.checked, match.to_move = state, now, to_move
            if game is not None:
                match.turn = turn.turn_number if turn is not None else None
                match.step = str(turn.step) if turn is not None else None
            changed = False
            if seq is not None and seq != match.last_seq:
                if match.last_seq is not None:
                    match.last_progress = now
                match.last_seq = seq
                changed = True
                if match.status == "stalled":
                    match.status, match.stalled_reason = "running", None
            if to_move != CALLER:
                match.owed = None
            elif match.owed is None or match.owed[1] != moved:
                match.owed = (now, moved)
            owed_s = now - match.owed[0] if match.owed is not None else 0.0
            if to_move == CALLER and match.status == "stalled":
                match.status, match.stalled_reason, changed = "running", None, True
            idle = now - (match.last_progress if match.last_progress is not None else match.started)
        if status is None and owed_s >= self._limits.caller_abort_s:
            status = "failed"
            error = (
                f"Your seat (me) owed a move for {owed_s:.0f} s and made none (limit"
                f" {self._limits.caller_abort_s:g} s), so the match stopped and the opponent"
                " with it."
            )
        if status is not None:
            self._finish(match, status, error)
            return
        # A failed progress read (seq None) is no information, not "no progress"; and the
        # opponent waiting for the caller is not stalled.
        if seq is not None and to_move != CALLER and idle >= self._limits.claude_stall_s:
            reason = self._stall_reason(game_id, game, state, idle)
            if idle >= abort:
                self._finish(
                    match, "failed", f"aborted after {abort:g} s without progress: {reason}"
                )
                return
            with match.lock:
                if match.status not in ("running", "stalled"):
                    return
                match.status, match.stalled_reason = "stalled", reason
            changed = True
        if changed:
            self._persist(match)

    @staticmethod
    def _moved_at(game_id: str) -> float:
        try:
            return session_seats.moved_at_of(game_id)
        except Exception as exc:  # noqa: BLE001 - no read: the caller's clock runs on
            logger.warning("claude sim progress read failed (%s)", type(exc).__name__)
            return 0.0

    @staticmethod
    def _max_seq(game_id: str | None) -> int | None:
        from magic_cards_model_api.store import store

        if game_id is None:
            return None
        try:
            return store.max_record_seq(game_id)
        except Exception as exc:  # noqa: BLE001 - no progress read: the watchdog skips this pass
            logger.warning("claude sim progress read failed (%s)", type(exc).__name__)
            return None

    def _stall_reason(self, game_id: str, game: Game | None, state: str, idle_s: float) -> str:
        """One ASCII line on why the match looks stuck; a part whose data is missing is left
        out. Reads the store without `match.lock`."""
        from magic_cards_model_api.store import store

        parts = [f"no action for {idle_s:.0f} s"]
        turn = game.turn if game is not None else None
        if turn is not None:
            parts[0] += f" at T{turn.turn_number} {turn.step}"
        payload: dict[str, Any] = {}
        pending = None
        try:
            tail = store.recent_records(game_id, 1)
            payload = tail[0]["payload"] if tail else {}
            paused = store.paused_command(game_id)
            pending = paused[2].decision if paused is not None else None
        except Exception as exc:  # noqa: BLE001 - the reason stands with what could be read
            logger.warning("claude sim stall read failed (%s)", type(exc).__name__)
        if payload.get("priority_holder"):
            holder = payload["priority_holder"]
            parts.append(f"priority: {_WORDS.get(holder, holder)}")
        if pending is not None:
            kind = getattr(pending.kind, "value", pending.kind)
            # The opponent's question can name a card of its hidden zones.
            prompt = f": {str(pending.prompt)[:120]}" if pending.player == CALLER else ""
            actor = _WORDS.get(pending.player, pending.player)
            parts.append(f"pending decision: {kind} ({actor}){prompt}")
        stack = (payload.get("snapshot") or {}).get("stack") or []
        if stack:
            top = stack[-1]
            parts.append(f"stack top: {top.get('name') if isinstance(top, dict) else top}")
        parts.append(f"opponent seat {state}")
        return gamelog.ascii_text("; ".join(parts))

    def _start_deadline_s(self) -> float:
        return min(START_DEADLINE_S, self._limits.claude_deadline_s)

    @staticmethod
    def _last_log(game_id: str) -> list[dict[str, Any]]:
        from magic_cards_model_api.seatkit import log_headline
        from magic_cards_model_api.store import store

        try:
            rows = store.recent_records(game_id, _LAST_LOG)
        except Exception as exc:  # noqa: BLE001 - the result stands without its tail
            logger.warning("claude sim log read failed (%s)", type(exc).__name__)
            return []
        return [log_headline({**_relabel(row["payload"]), "seq": row["seq"]}) for row in rows]

    def _awaits_look_back(self, match: _ClaudeMatch, game: Game, uid: str, state: str) -> bool:
        if match.over_since is None:
            self._note_over(match, game)
        elif self._clock() - match.over_since >= session_seats.NOTE_SECONDS:
            return False  # before any read: a failing one must not hold the match open
        # A released seat answers `unknown`, so ask whether the registry still holds it.
        if state in _DEAD_STATES or ai_seat.registry.mechanism(uid) is None:
            return False
        return session_seats.note_pending(match.game_id, RIVAL)

    def _note_over(self, match: _ClaudeMatch, game: Game) -> None:
        """Keep the result as soon as the game is over: a restart during the wait for the
        look back must not lose it."""
        result = self._result_of(match)
        seq = self._max_seq(match.game_id)
        with match.lock:
            if match.status not in ("running", "stalled"):
                return
            match.over_since, match.result = self._clock(), result
            match.status, match.stalled_reason = "running", None
            match.to_move, match.owed = None, None
            if game.turn is not None:
                match.turn, match.step = game.turn.turn_number, str(game.turn.step)
            if seq is not None:
                match.last_seq = seq
        self._persist(match)

    @staticmethod
    def _cleanup(match: _ClaudeMatch) -> None:
        """Stop the opponent and delete the game; call without `match.lock` (cluster I/O)."""
        with match.lock:
            game_id = match.game_id
            uids = [uid for seat, uid in match.uids.items() if seat == RIVAL]
        if game_id is not None:
            _stop_and_delete(game_id, uids)
            visibility.SCORED_GAMES.discard(game_id)

    def _answer(self, match: _ClaudeMatch) -> dict[str, Any]:
        with match.lock:
            status, turn, step = match.status, match.turn, match.step
            result, error, finished = match.result, match.error, match.finished
            opponent_state, checked = match.opponent_state, match.checked
            last_seq, last_progress = match.last_seq, match.last_progress
            stalled_reason, to_move = match.stalled_reason, match.to_move
        if status == "starting":
            state = "starting"
        elif status in ("running", "stalled"):
            state = opponent_state
        else:
            state, to_move = "stopped", None
        end = finished if finished is not None else self._clock()
        out: dict[str, Any] = {
            "match_id": match.match_id,
            "status": status,
            "elapsed_s": round(end - match.started, 1),
            "deadline_s": self._limits.claude_deadline_s,
            "decks": dict(match.decks),
            "turn": turn,
            "step": step,
            "to_move": _WORDS.get(to_move),
            "opponent": {"state": state, **_echo(match.opponent)},
            **match.support,
        }
        if match.seed_given or status in TERMINAL:
            out["seed"] = match.seed
        if status in ("running", "stalled"):
            out["last_seq"] = last_seq
            out["last_progress_s_ago"] = (
                None if last_progress is None else round(self._clock() - last_progress, 1)
            )
            if status == "stalled":
                out["stalled_reason"] = stalled_reason
            # Opponent state, turn, step and to_move are the reaper's last read (every 30 s).
            out["checked_s_ago"] = None if checked is None else round(self._clock() - checked, 1)
        if result is not None:
            out["result"] = result
        if error is not None:
            out["error"] = error
        return redact(out, match.secrets())

    def reap(self) -> list[str]:
        """Refresh each match's opponent state, turn and step; apply the start-deadline,
        game-over, deadline, dead-opponent and stall transitions; drop old results. Runs on the
        reaper thread."""
        with self._lock:
            matches = list(self._matches.values())
        for match in matches:
            try:
                self._advance(match)
            except Exception as exc:  # noqa: BLE001 - one match must not stop the others
                logger.warning("claude sim reap failed (%s)", type(exc).__name__)
        now = self._clock()
        with self._lock:
            live = list(self._matches.values())
        idles = []
        for match in live:
            with match.lock:
                if match.status == "stalled" and match.last_progress is not None:
                    idles.append(now - match.last_progress)
        STALL_SECONDS.set(max(idles, default=0))
        with self._lock:
            old = [
                mid
                for mid, m in self._matches.items()
                if m.finished is not None and now - m.finished > self._limits.result_ttl_s
            ]
            for mid in old:
                del self._matches[mid]
        self._drop_old_rows(now)
        return old

    def _drop_old_rows(self, now: float) -> None:
        """Delete persisted rows past the log retention, at most once per hour."""
        if self._last_retention is not None and now - self._last_retention < _RETENTION_EVERY_S:
            return
        self._last_retention = now
        from magic_cards_model_api.store import store

        try:
            store.delete_sim_claude_matches_before(
                self._wall() - timedelta(seconds=self._limits.log_retention_s)
            )
        except Exception as exc:  # noqa: BLE001 - retention is best effort
            logger.warning("claude sim retention failed (%s)", type(exc).__name__)

    def sweep_orphans(self) -> list[str]:
        """Stop and delete every live `SIM_OWNER` game this manager does not track.

        After a restart the in-memory registry and match table are gone, so nothing would
        ever stop those seats or delete the game. The registry forgot the seats too, so
        stopping is best effort; deleting the game takes it out of the live set, and
        `K8sSeats.reconcile` then deletes its seat Jobs.
        """
        from magic_cards_model_api.store import store

        with self._lock:
            tracked = {m.game_id for m in self._matches.values() if m.status in _LIVE}
        swept: list[str] = []
        for game_id in store.ids():
            if game_id in tracked:
                continue
            try:
                if store.owner_user_id(game_id) != SIM_OWNER:
                    continue
                uids = list(store.seat_uids(game_id))
            except Exception as exc:  # noqa: BLE001 - one unreadable row must not stop the sweep
                logger.warning("claude sim sweep skipped a game (%s)", type(exc).__name__)
                continue
            _stop_and_delete(game_id, uids)
            swept.append(game_id)
        if swept:
            logger.info("claude sim sweep deleted %d orphaned game(s)", len(swept))
        self._fail_orphan_rows()
        return swept

    def _fail_orphan_rows(self) -> None:
        """A restart stopped the seats of every row still live: mark them failed, except the
        matches this manager holds."""
        with self._lock:
            keep = [mid for mid, m in self._matches.items() if m.status in _LIVE]
        try:
            from magic_cards_model_api.store import store

            failed = store.fail_live_sim_claude_matches(RESTART_ERROR, self._wall(), keep=keep)
        except Exception as exc:  # noqa: BLE001 - the sweep must not stop the lifespan
            logger.warning("claude sim row sweep failed (%s)", type(exc).__name__)
            return
        if failed:
            logger.info("claude sim sweep failed %d orphaned match row(s)", len(failed))


def _relabel(value: Any) -> Any:
    """A ledger value as the simulator answers it: the in-game player names read `me` and
    `opponent`, wherever one stands alone or opens a board line. Reasoning is left as written."""
    if isinstance(value, dict):
        return {_WORDS.get(k, k): v if k == "reasoning" else _relabel(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_relabel(item) for item in value]
    if not isinstance(value, str):
        return value
    if value in _WORDS:
        return _WORDS[value]
    return _SEAT_MENTION.sub(lambda m: m[1] + _WORDS[m[2]], value)


_SEAT_MENTION = re.compile(rf"(^|-> )({CALLER}|{RIVAL})(?=:| \(|$)")


def _recorded_names(game_id: str) -> dict[str, str]:
    """The card names `audit.record` kept beside a simulator game's rows: the final game no
    longer holds the loser's cards from the table, the stack and exile (CR 800.4a)."""
    from magic_cards_model_api.store import store

    try:
        rows = store.records(game_id)
    except Exception as exc:  # noqa: BLE001 - the log stands, those cards read "card"
        logger.warning("claude sim recorded names read failed (%s)", type(exc).__name__)
        return {}
    return {k: v for row in rows for k, v in (row["payload"].get("card_names") or {}).items()}


def _labelled(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**row, "payload": _relabel(row["payload"])} for row in rows]


def _echo(settings: tuple[str, str]) -> dict[str, str]:
    return {"model": settings[0], "effort": settings[1]}


def _to_move(game_id: str) -> str | None:
    """Whose move the game waits for, `None` when neither or unreadable."""
    try:
        return next(
            (s for s in _SEATS if session_seats.probe_game(game_id, s) == session_seats.OWES),
            None,
        )
    except Exception as exc:  # noqa: BLE001 - no read: nobody is blamed
        logger.warning("claude sim turn read failed (%s)", type(exc).__name__)
        return None


def visible_ids(game: Game | None, viewer: str = CALLER) -> set[UUID]:
    """Ids of the cards `viewer` may name: the table's, and its own hand."""
    if game is None:
        return set()
    cards = [c for z in (Zone.BATTLEFIELD, Zone.EXILE) for c in game.shared_zones.get(z, [])]
    for player in game.players:
        cards += list(player.graveyard)
        if player.username == viewer:
            cards += list(player.hand)
    cards += list(game.stack)
    return {c.id for c in cards if not isinstance(c, CardState) or c.face_up}


def _seat_state(uid: str) -> str:
    try:
        status = ai_seat.registry.status(uid)
    except Exception as exc:  # noqa: BLE001 - an unreadable seat is reported, not raised
        logger.warning("claude sim seat status failed (%s)", type(exc).__name__)
        return "unknown"
    state = (status or {}).get("state")
    return str(state) if state else "unknown"


def _stop_and_delete(game_id: str, uids: list[str]) -> None:
    """Stop the pregame backstop and each seat (its Job and any F1 follow-up Job), then delete
    the game. Never raises."""
    from magic_cards_model_api import ai_pregame
    from magic_cards_model_api.store import store

    ai_pregame.stop(game_id)
    for uid in uids:
        try:
            ai_seat.registry.stop(uid)
        except Exception as exc:  # noqa: BLE001 - the game is deleted regardless
            logger.warning("claude sim seat stop failed (%s)", type(exc).__name__)
    try:
        store.delete(game_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("claude sim game delete failed (%s)", type(exc).__name__)
