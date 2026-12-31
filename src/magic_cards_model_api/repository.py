"""The `GameRepository` seam: what the API needs from wherever games live,
and `InMemoryRepository`, the in-memory implementation that seam replaces
`store.GameStore`'s body with.

`GameRepository` is a `typing.Protocol` - structural, not a base class to
inherit from. It covers the surface every one of this store's 12 in-repo
callers and 20+ test files actually uses: game lifecycle (`create`, `get`,
`delete`, `ids`), the mutation boundary (`locked`), seat credentials
(`register_seats`, `seat_uids`, `player_for_uid`, `admin_key`, `is_admin`),
advisor credentials (`register_advisors`, `advisor_uids` - see `Advisor`),
`created_at`, decklists, and the three lobby-owned collections
(`register_agent_settings`/`agent_settings`, `register_ai_players`/
`ai_players`, `register_ui_game`/`ui_games`/`live_ui_games`).

**`reserve_slot`/`attach`/`release` (M8) replace the deleted
`create_if_under`.** The `MAX_LIVE_GAMES` cap used to be enforced by welding
the count-check to the create under one lock (`create_if_under`'s own
docstring recorded the two races that closed). It is now a reservation the
lobby-owned caller drives itself: `reserve_slot` claims a slot before doing
any work, `attach` turns a successful `create` into a real live game, and
`release` gives the slot back when creation failed. See `reserve_slot`'s own
docstring and `DEFAULT_RESERVATION_TTL_SECONDS` above for the full shape,
including how a stale reservation from a process that died is handled.

One thing on `InMemoryRepository` deliberately stays OFF the protocol:
`_locks` and its `locked()` internals are process-local by nature - a
postgres implementation (T9) makes `locked()` a transaction instead, but
nothing about *how* it does that belongs in the interface. `locked()` itself
IS on the protocol (its signature is the transaction boundary every
implementation must offer); only the lock dict backing this one is not.

`_automatic_pregame` / `record_automatic_pregame()` / `automatic_pregame()`
stay exactly as `GameStore` had them, just no longer part of the interface
this task is carving out - moving or reshaping them now would be scope this
task does not own.

`_paused_commands` / `store_paused_command()` / `paused_command()` /
`clear_paused_command()` are new here (T7b): the old `_mailboxes` /
`mailbox()` this docstring used to describe, and the `_decision_timeouts` /
`record_decision_timeout()` / `decision_timeouts()` beside it, were the
decision-transport machinery a blocking `Game.ask` needed - a live question
and, when nobody answered it in time, a record of what default was taken
instead. Pausing needs neither: a command that crosses an unanswered question
does not block and cannot time out, it returns immediately with the question
attached, and what a caller persists until it is answered is not a question
in flight but `(Command, tape, PendingDecision)` - everything
`commands.resume_command` needs to replay the same command with one more
answer appended. These three methods ARE on the protocol: T9's postgres
implementation must persist a paused command exactly as durably as the game
itself, which is the property this whole task exists to buy - see
`tests/test_command_runner.py`'s restart-survival test.

Nothing else about `InMemoryRepository`'s behaviour changes here: this is
`store.GameStore`'s previous body, moved and renamed, with `store.GameStore`
now an alias for it so every existing import keeps working.
"""

from __future__ import annotations

import copy
import json
import threading
import time
import zlib
from bisect import bisect_right
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, Protocol, runtime_checkable
from uuid import uuid4

from magic_cards_model.machines.decisions import Answer, PendingDecision
from magic_cards_model.models import Game

from .agent_settings import AgentSettings
from .audit import GAME_OVER_ACTION
from .commands import Command
from .events import Recorder
from .play_records import (
    MATCH_FIELDS,
    SEAT_RUN_FIELDS,
    SIDEBOARDING_FIELDS,
    GameEvent,
    GameResult,
    Match,
    MatchSeat,
    MatchSideboarding,
    ResultFacts,
    SeatDeck,
    SeatRun,
    UserDeck,
    check_fields,
)
from .revision import changes_game, holds_game

#: How long a reservation (`GameRepository.reserve_slot`) counts against the
#: cap before it is swept as abandoned - the "stale reservation from a
#: process that died" case M8 asks every implementation to answer
#: explicitly. A process that dies mid-request never calls `attach` or
#: `release` again, and nothing about this deployment's shape
#: (`replicas: 1` through the whole of 2b, per the plan's M9) makes a
#: reservation durable across *that* process's own restart either - a
#: restart wipes the repository outright, reservations included. What the
#: TTL actually guards against is narrower: a reservation that outlives its
#: request *without* the process dying (a caller bug that never reaches its
#: `finally`), which would otherwise hold a slot hostage for the life of the
#: process. Both implementations read this from an instance attribute of the
#: same name (`RESERVATION_TTL_SECONDS`), so a test can shrink it per
#: instance without needing a constructor argument the contract suite's
#: zero-argument factories don't have room for.
DEFAULT_RESERVATION_TTL_SECONDS = 30.0

#: The `sim_claude_matches.status` values of a match that has not ended. A
#: restart turns every row still in one of these into `failed`.
SIM_MATCH_LIVE_STATUSES = ("starting", "running", "stalled")

#: How many of a game's newest `records` rows a bounded lookup reads. The
#: plan gate (`records.require_plan`) sits on the hot action path and asks
#: one question of the ledger - "has this seat declared a plan for the turn
#: it is acting in" - and the answer, when it is yes, is always inside the
#: current player-turn's own rows, which are by construction the newest ones.
#: So the window only has to be comfortably larger than one player-turn's
#: record count (a dozen steps, a priority round each, both seats' actions
#: among them), and 500 is that with a wide margin while staying O(1) in the
#: length of the game. A full `store.records()` load here would get slower
#: every turn, which is exactly the failure this constant exists to avoid.
RECENT_RECORDS_WINDOW = 500


@dataclass(frozen=True)
class ArchivedGame:
    """Everything about one game that outlives its own deletion.

    `delete()` is a *soft* delete: the game stops being live, disappears
    from the lobby and answers `None` to `get()`, but its row is kept so a
    post-game review has something to read the audit trail against. This is
    the one accessor that sees a game whether it is live or archived, and it
    is deliberately the only one - every other method on the protocol
    behaves exactly as it did when `delete` threw the row away, so nothing
    that asks "can this game be played" can accidentally answer yes.

    `admin_key` and `seat_uids` are here because the review endpoint has to
    authorise a reader *after* the game has ended, and the credentials it
    authorises against are the ones the game was played with. `deleted_at`
    is `None` for a game that is still live, and a UTC ISO 8601 stamp for
    one that has been ended.

    **`game` is optional, and `unloadable` is why.** This is the one read
    whose caller must never be handed a `GameUnloadable` instead of an
    answer: `GET .../review` is the only way left to reach the ledger of a
    game that has been played, and a snapshot this build refuses to decode
    (an engine `CURRENT_SCHEMA_VERSION` bump - see `GameUnloadable`) made
    that ledger permanently unreachable, which is the exact opposite of what
    the soft delete was built for. So the refusal is reported as *data*: an
    `ArchivedGame` with `game=None` and `unloadable` carrying the decoder's
    own words, beside every other field here, none of which was ever stored
    inside the snapshot. Nothing about the engine's refusal is softened -
    the snapshot is still not decoded, and no caller gets a `Game` built
    from it.
    """

    game_id: str
    game: Game | None
    """`None` only when `unloadable` is set."""
    admin_key: str | None
    seat_uids: dict[str, str]
    """uid -> username, as `seat_uids()` returns it for a live game."""
    created_at: str | None
    deleted_at: str | None
    unloadable: str | None = None
    """The decoder's own refusal (`GameUnloadable.reason`), verbatim, or
    `None` for the ordinary case where `game` is there."""
    ai_players: frozenset[str] = frozenset()
    """The usernames registered as bot-driven (`register_ai_players`), as of
    whenever this game was last live - here for the same reason `admin_key`/
    `seat_uids` are: a post-game route (`app.declare_ai_review`) has to
    authorise "is this player an AI seat of this game" against a game that
    may already be soft-deleted by the time the call lands, and `ai_players`
    itself (unlike this field) answers `set()` for an archived game, same as
    every other plain accessor built on the live rows."""
    owner_user_id: str | None = None
    decklists: dict[str, str] = field(default_factory=dict)
    """username -> decklist text; here, like `owner_user_id`, so a read of an
    ended game (`sim/games.py`) still has it."""


@dataclass(frozen=True)
class Advisor:
    """One advisor credential: whose view a uid reads, and what agent (if
    any) is meant to run behind it.

    An advisor is not a seat. It reads exactly what its `player` reads
    (`visibility.resolve_viewer` resolves an advisor uid to that username,
    so every redaction downstream filters for the human without knowing an
    advisor exists) and it may not act: `game_access.py` refuses every
    mutating request that presents one. That refusal is a property of the
    uid itself rather than of whatever client is holding it, which is the
    whole reason this is a separate map from `seat_uids` instead of a flag
    beside one.

    **`agent` lives inside the entry, deliberately.** The obvious-looking
    alternative - reusing `register_agent_settings`, which is keyed by
    *username* - cannot express this at all: an advisor watching a seat that
    is itself an AI seat would collide with that seat's own entry, and two
    advisors on one seat would collide with each other. Keying by uid is
    what keeps "which settings belong to which credential" answerable, and
    the settings then have nowhere else sensible to live.
    """

    player: str
    """The username whose view this credential reads - a real player of the
    game, never a name of its own."""
    agent: AgentSettings | None = None
    """What runs behind this advisor, when something does. `None` for an
    advisor nobody has assigned an agent to (a human kibitzer, or one
    registered before its runner exists)."""

    def to_wire(self) -> dict[str, Any]:
        """The JSON shape stored in the `games.advisors` column, and the one
        an implementation must accept back from `from_wire`."""
        return {
            "player": self.player,
            "agent": None if self.agent is None else self.agent.to_wire(),
        }

    @classmethod
    def from_wire(cls, data: Mapping[str, Any]) -> Advisor:
        """The inverse of `to_wire`. `AgentSettings` validates either
        spelling of `max_thinking_tokens` (its `AliasChoices`), so a row
        written by an older build reads back unchanged."""
        agent = data.get("agent")
        return cls(
            player=data["player"],
            agent=None if agent is None else AgentSettings.model_validate(agent),
        )


class _ReservationLedger:
    """token -> the `time.monotonic()` it was reserved at. Shared plumbing
    for `InMemoryRepository` and `PostgresRepository`'s `reserve_slot`/
    `attach`/`release` - not itself thread-safe: every method here must be
    called with the owning repository's own lock already held, exactly like
    `InMemoryRepository`'s other `..._locked` helpers (`_live_ui_count_locked`,
    `_append_record_locked`). That lock is what makes a whole reserve-or-
    refuse decision atomic; this class only tracks which tokens are still
    outstanding.
    """

    def __init__(self) -> None:
        self._pending: dict[str, float] = {}

    def _expire(self, now: float, ttl_seconds: float) -> None:
        expired = [token for token, at in self._pending.items() if now - at > ttl_seconds]
        for token in expired:
            del self._pending[token]

    def reserve(self, *, live_count: int, cap: int, ttl_seconds: float) -> str | None:
        now = time.monotonic()
        self._expire(now, ttl_seconds)
        if live_count + len(self._pending) >= cap:
            return None
        token = uuid4().hex
        self._pending[token] = now
        return token

    def resolve(self, token: str, *, ttl_seconds: float) -> bool:
        """Remove `token` if it is still a live (unexpired) reservation and
        report whether it was. `attach` raises on `False`; `release` treats
        `False` as the no-op it already wants to be."""
        self._expire(time.monotonic(), ttl_seconds)
        return self._pending.pop(token, None) is not None


class GameUnloadable(Exception):
    """A game's row exists, but this build cannot turn the snapshot in it
    back into a `Game`.

    The case this exists for is an engine schema bump: `Game.
    CURRENT_SCHEMA_VERSION` moves, and every row written under the previous
    value is refused by `Game._check_schema_version` with
    `SchemaVersionMismatch`. That refusal is the engine's to make and is not
    softened anywhere in this repo - a snapshot whose behaviour was recorded
    under a different engine version genuinely must not be replayed as
    though it were current. What is wrong is only *where the refusal lands*:
    it used to escape a batch read as a bare `RuntimeError`, so one stale row
    500'd `GET /api/games`, `GET /api/lobby/games`, and (through
    `reserve_slot`'s live-game count) `POST /api/lobby/games` for every game,
    including the ones that decode perfectly.

    So the repository converts it, at its single decode point, into this -
    an exception of the api's own vocabulary that a batch read can catch per
    row and a single-game read can let escape to `app.py`'s handler (409,
    `reason` verbatim in the body). `reason` is always the underlying
    decoder's own message, never a paraphrase: the engine says why, and
    every layer above quotes it.

    Deliberately not a `ValueError` (`app.py`'s `ValueError` handler answers
    400, which would read as "your request was malformed" for a condition
    the caller cannot do anything about) and deliberately not a `KeyError`
    (404 would say the game does not exist, when it does - and would send a
    seat off to start a new one instead of reporting the real cause).
    """

    def __init__(self, game_id: str, reason: str) -> None:
        super().__init__(f"game {game_id} cannot be loaded: {reason}")
        self.game_id = game_id
        self.reason = reason


def encode_record_state(game: Game) -> bytes:
    """The wire encoding `put_record_state` stores and `record_state`
    decodes (R1): `zlib.compress` over `game.model_dump(mode="json")`,
    JSON-encoded with no incidental whitespace (`separators=(",", ":")`).

    Bytes, not JSONB (`db.py`'s `record_states` table): measured on a real
    two-deck game, one row's raw JSON dump is ~232 kB and its
    zlib-compressed form is ~11.7 kB, a ~20x difference that repeats every
    recorded decision point of a replayable game, and nothing ever queries
    a field out of this column - `record_state`'s only read is the whole
    blob or none of it - so paying postgres to parse and index it as JSONB
    buys nothing here.
    """
    payload = json.dumps(game.model_dump(mode="json"), separators=(",", ":")).encode()
    return zlib.compress(payload)


def decode_record_state(game_id: str, blob: bytes) -> Game:
    """The inverse of `encode_record_state`. Raises `GameUnloadable(game_id,
    <reason>)` - never a bare `zlib.error`/`json.JSONDecodeError`/pydantic
    `ValidationError` escaping raw - for a blob that will not decompress,
    will not parse as JSON, or will not validate as a `Game`, with `reason`
    the decoder's own message verbatim, exactly as `GameUnloadable`'s own
    docstring promises for `get()`'s decode point. This is the one decode
    point both `InMemoryRepository.record_state` and
    `PostgresRepository.record_state` route through, so a corrupted or
    unreadable row is refused identically by either implementation.
    """
    try:
        payload = zlib.decompress(blob)
        data = json.loads(payload)
        return Game.model_validate(data)
    except Exception as exc:
        raise GameUnloadable(game_id, str(exc)) from exc


def _when(stamp: str | None) -> datetime | None:
    return datetime.fromisoformat(stamp) if stamp else None


def ledger_ending(window: Sequence[Mapping[str, Any]]) -> int | None:
    """The `seq` of the newest `game_over` row in a game's recent records."""
    for row in reversed(window):
        if row["payload"].get("action") == GAME_OVER_ACTION:
            return int(row["seq"])
    return None


@runtime_checkable
class GameRepository(Protocol):
    """Everything the API needs from wherever games are held.

    Structural: an implementation satisfies this by having these methods with
    these signatures, not by inheriting from it. `InMemoryRepository` is
    today's implementation; a postgres-backed one (T9) is another.
    """

    #: Set on the app's store only (`events.Recorder`).
    derives_events: bool

    def create(self, game: Game, *, owner_user_id: str | None = None) -> str:
        """Store `game` under a fresh id and return it.

        `owner_user_id` is the OIDC subject (JWT `sub`) of whoever created
        this game, when the request that created it carried a valid bearer
        token - `None` (the default) for every caller that did not, which is
        every caller today. A game with no owner is unrestricted, exactly as
        every game was before this parameter existed: `game_access.py`'s
        ownership gate only ever narrows access for a game that *has* an
        owner, so an ownerless game stays reachable by uid/admin key alone,
        the pre-existing model. See `game_access.py`'s module docstring for
        the full authorization design and the migration story."""
        ...

    def reserve_slot(self, cap: int) -> str | None:
        """Claim one of `cap` lobby slots, atomically, and return a token -
        or `None` once `cap` slots are already spoken for. "Spoken for"
        counts both `live_ui_games()` and every other reservation this call
        has not yet resolved (`attach` or `release`), so the slot is claimed
        the instant this returns, before the caller has done any of the
        possibly slow, possibly failing work of actually creating the game.

        This is M8's reserve-then-create, replacing `create_if_under`
        (deleted): the two documented races that method's own docstring used
        to close - two concurrent callers both reading room under the cap,
        and a successful create only partially visible on return - are now
        closed by `reserve_slot` claiming the slot up front and `attach`
        making the eventual game fully visible in the same locked step it
        resolves the reservation. See `RESERVATION_TTL_SECONDS` for what
        happens to a reservation nobody ever resolves.
        """
        ...

    def attach(self, token: str, game_id: str) -> None:
        """Resolve a successful `reserve_slot` reservation into a real live
        game: `game_id` starts counting against the cap as an ordinary ui
        game (`register_ui_game`'s own effect), and `token` stops counting
        as an outstanding reservation - both in the same atomic step, so no
        concurrent `reserve_slot` can ever observe the gap between them.
        Raises `KeyError` for a token that is unknown, already resolved
        (attached or released), or expired past `RESERVATION_TTL_SECONDS`.
        """
        ...

    def release(self, token: str) -> None:
        """Give back a reservation that will never be attached - the
        `finally` `start_game_from_decklists` calls this from when creating
        the game failed or raised, so a slot is never leaked. Deliberately a
        no-op, never raising, for a token that is unknown, already released,
        or already attached: a caller that calls this unconditionally from a
        `finally` - including on the success path, after `attach` already
        ran - must never have that call blow up the response it is trying to
        return.
        """
        ...

    def get(self, game_id: str) -> Game | None:
        """The game for this id, or `None` if there is none.

        Raises `GameUnloadable` for a third case the `Game | None` return
        cannot express and must never be collapsed into either half of it: a
        row that exists but that this build cannot decode. `None` would say
        the game is gone (and a caller would tell a player their game
        vanished, or delete the seat's only handle on it); the underlying
        `RuntimeError` escaping raw is what took `GET /api/games` down. An
        implementation that holds live `Game` objects (`InMemoryRepository`)
        never decodes and so never raises this; one that stores a snapshot
        (`PostgresRepository`) can, on any row a schema bump left behind.

        **Every caller that reads more than one game must catch it per
        game**, skip that game, and say so in what it returns - see
        `app.list_games`, `decks_api.list_lobby_games` and
        `api_client.InProcessApiClient.game_summaries`. A caller reading one
        named game lets it escape: `app.py`'s handler answers 409 with the
        decoder's own words.
        """
        ...

    def replace(
        self,
        game_id: str,
        game: Game,
        *,
        record: dict[str, Any] | None = None,
        events: Sequence[Mapping[str, Any]] = (),
    ) -> int:
        """Replace `game_id`'s committed game outright with `game`. Raises
        `KeyError` for an unknown game.

        `commands.run_command`/`resume_command` never mutate the `Game` they
        are given - a command runs to completion (or pauses) against an
        internal deep copy - so a caller that gets back a `RunStatus.
        COMPLETED` `RunResult` has a brand new `Game` object to persist as
        this game's next committed state, not an in-place mutation of the one
        `locked()` handed it. This is how that new object actually replaces
        the old one. Called from inside the same `with locked(game_id):`
        block a command ran under, so the whole read-run-commit sequence
        stays covered by one held lock.

        **T10**: every successful `replace()` also appends one `records` row
        for this commit - `record` is that row's payload (`{}` when the
        caller has none ready yet). For `PostgresRepository` the row is
        inserted in the very same transaction as the game update it commits
        alongside, exactly as it was when T9 built this method; a caller that
        does not yet have the full payload (`app.py`'s `_run_command`/
        `_resume`, which only know the engine's outcome once `commands.
        run_command` has already returned) fills it in afterward with
        `fill_record`, addressed by the `seq` this call returns.

        `events` are stored in the same commit, numbered on from the game's
        last event and carrying this commit's `seq` as their `ledger_seq`.
        """
        ...

    def delete(self, game_id: str) -> bool:
        """End this game: it stops being live, and every other method here
        answers for it exactly as if it had been removed - `get` is `None`,
        `ids`/`ui_games`/`live_ui_games` omit it, `locked` raises, its seat
        credentials and admin key are gone, its paused command is cleared.
        Returns whether a live game actually existed to end (`False` for an
        unknown id, and for one already ended).

        **The row itself is kept** (`archived()` reads it back), which is
        the one thing this no longer does. The user's requirement was
        "Games must be persisting in the database even after are
        stopped/finished/conceded": the audit trail already outlived the
        game it describes (`records` carries no foreign key), but the board,
        hands and state it describes did not, so a post-game review would
        have had reasoning with nothing to read it against. See
        `ArchivedGame`.
        """
        ...

    def archived(self, game_id: str, *, skip_owner: str | None = None) -> ArchivedGame | None:
        """This game as a review may read it - live or ended - or `None`
        when no such game was ever created.

        The only method that sees past `delete()`. Everything a post-game
        review needs and nothing else: the final state, the credentials to
        authorise a reader against, and when (if ever) the game was ended.
        See `ArchivedGame`.

        **Never raises `GameUnloadable`**, unlike `get()`. A snapshot this
        build refuses to decode comes back as an `ArchivedGame` whose `game`
        is `None` and whose `unloadable` carries the decoder's own words, so
        the ledger of a game that was actually played stays reachable. See
        `ArchivedGame` for why this one read is the exception.

        `skip_owner` answers `None` for a game of that owner, before its
        snapshot is decoded.
        """
        ...

    def append_record(self, game_id: str, payload: dict[str, Any]) -> int:
        """Append one `records` row for `game_id`, standalone - not paired
        with a `replace()` call, because there is no game mutation to be
        atomic with (a refusal caught before any command ever ran, an admin
        action, a lobby reset, ...). Returns the row's own `seq`, this game's
        next one in append order.

        Never raises for an unknown `game_id` - this is `audit.record`'s own
        write path, and `audit.record`'s docstring has always promised "a
        game that is no longer in the store (or was never in it) still gets
        its entry" (the old module-global `_logs` dict enforced nothing about
        the id it was keyed by, and more than one caller - a test harness
        probing a game id that was never created, `ai_seat.AiSeatRegistry`
        dispatching before a game exists - relies on that leniency)."""
        ...

    def fill_record(self, game_id: str, seq: int, payload: dict[str, Any]) -> None:
        """Replace the payload of the `records` row `replace()` already wrote
        at `(game_id, seq)` - `seq` is what that `replace()` call returned.
        This is how a caller that only learns an action's full detail (the
        engine's outcome, `audit.record`'s turn/step/snapshot) *after*
        `replace()` has already committed the game update still ends up with
        one complete row rather than an empty placeholder plus an orphaned
        second insert. Raises `KeyError` when no such row exists."""
        ...

    def records(self, game_id: str) -> list[dict[str, Any]]:
        """Every `records` row for `game_id`, oldest (lowest `seq`) first, as
        `{"seq": int, "payload": dict, "created_at": str}`. Empty for an
        unknown game - this mirrors `audit.entries`'s old behaviour rather
        than raising, since `GET /api/games/{id}/log` reads this for a game
        that has already been checked to exist by its own 404."""
        ...

    def records_since(self, game_id: str, since: int) -> list[dict[str, Any]]:
        """Every `records` row for `game_id` whose `seq` is greater than
        `since`, oldest first, in the same shape `records()` returns them.
        `since=0` is therefore the whole ledger, and a `since` at or past the
        last row is empty. Empty for an unknown game, like `records()`.

        The other bounded read, and the one `GET /api/games/{id}/log` serves
        every poll from. `records()` was the wrong shape for it in exactly
        the way `recent_records`'s docstring describes: the route already
        discarded every row at or below `since` in Python, so a caller
        resuming from the end of a long game paid for the whole game's
        history - each row a full `snapshot(game)` plus a
        `legal_actions_before` enumeration - to be handed nothing. No
        implementation may load a row it will not return; postgres does it
        with a `seq > :since` predicate on the same
        `uq_records_game_id_seq` index `recent_records` uses.
        """
        ...

    def record_heads(self, game_id: str, since: int) -> list[dict[str, Any]]:
        """`records_since` as `{"seq", "payload"}` with only the payload's
        `action` and `detail` (each left out when it has none): what decides
        whether a viewer may see a row, without its snapshots."""
        ...

    def records_of_action(self, action: str) -> list[dict[str, Any]]:
        """Every game's rows of `action` as `{"game_id", "seq", "detail"}`,
        oldest first within a game, without their snapshots."""
        ...

    def live_position(self, game_id: str) -> object:
        """Turn and priority of a `Game` the in-memory store holds live, so the
        state ETag moves even when one is moved in place without a write (tests
        do). The postgres store answers `None`: its `get` also hands out a
        cached live `Game`, but no production code edits one unlocked."""
        ...

    def max_record_seq(self, game_id: str) -> int:
        """The highest `seq` recorded for `game_id`, `0` when it has no rows.

        The `last_seq` half of that same log read, and the reason bounding
        the read does not change what the route answers. `last_seq` is the
        watermark a client resumes from, so it must stay the true latest seq
        even when the bounded read comes back empty - which is precisely the
        case where the rows themselves can no longer tell anyone what it is.
        Answered from the index, never by counting rows.
        """
        ...

    def recent_records(self, game_id: str, limit: int) -> list[dict[str, Any]]:
        """At most `limit` of this game's newest `records` rows, in the same
        oldest-first order and the same shape `records()` returns them.

        The bounded read. `records()` is fine for a review, which runs once
        when a game is over; it is the wrong shape for anything on the hot
        action path, because its cost grows with every turn played. Every
        implementation must answer this without loading the whole ledger -
        postgres does it with `ORDER BY seq DESC LIMIT`, served by the
        `uq_records_game_id_seq` unique index that already exists on
        `(game_id, seq)`.

        Deliberately not a cache: the api may run more than one replica, and
        an in-process memo of "who has declared a plan" would answer
        differently depending on which pod took the request.
        """
        ...

    def put_record_state(self, game_id: str, seq: int, game: Game) -> None:
        """Store the exact engine state for this game's `records` row `seq`
        (R1), so a post-game replay can reconstruct the board byte-exactly
        rather than parsing it back out of `records.payload`'s
        human-readable snapshot string. Encoded with
        `encode_record_state` - see that function's own docstring for why
        this is a compressed blob and not a JSONB column.

        Upserts: a second `put_record_state` for the same `(game_id, seq)`
        replaces the first outright, never raising and never leaving two
        rows behind - the same shape a caller re-recording a step (a
        retried write, a corrected replay build) needs.

        **Never raises for an unknown `game_id`**, the same leniency
        `append_record`'s own docstring describes and for the same reason:
        this is not paired with any `games` row existing, and a caller
        racing a reset or dispatching before a game exists must not have
        this call blow up under it.

        A separate table from `records` entirely (`db.py`'s `record_states`,
        no `ForeignKey`, same independent-ledger reasoning as `records`
        itself) rather than a column on it: no reader of the ledger -
        `records`/`records_since`/`recent_records`, the hot action path and
        every poll of `GET .../log` - can leak this blob or pay to load it,
        because none of them ever join against this table.
        """
        ...

    def record_state_seqs(self, game_id: str) -> list[int]:
        """Every `seq` this game has an exact state recorded for, ascending,
        unique - empty for an unknown game or one with none.

        Answered from the `seq` column alone: **no implementation may read
        the `state` blob to answer this**, since which decision points have
        an exact state recorded never depends on being able to read that
        state, and a replay's step list is built from this list before any
        single frame is decoded.
        """
        ...

    def record_state(self, game_id: str, seq: int) -> Game | None:
        """The exact engine state recorded for `(game_id, seq)`, or `None`
        when there is no such row (unknown game, unknown seq, or one nothing
        ever called `put_record_state` for).

        Raises `GameUnloadable(game_id, <reason>)` - the decoder's own
        message verbatim, via `decode_record_state` - for a row whose blob
        will not decompress, will not parse, or will not validate as a
        `Game`. Same vocabulary as `get()`'s own decode point, and the same
        reason: a caller reading one named `(game_id, seq)` needs to
        distinguish "nothing was ever recorded here" from "something was
        recorded and this build cannot read it back".
        """
        ...

    def record_states_for_seqs(
        self, game_id: str, seqs: Iterable[int]
    ) -> Iterator[tuple[int, Game]]:
        """Every recorded state for `game_id` at one of `seqs`, decoded, in
        one round trip - `record_state`'s own batched sibling (DR2): a
        post-game review builds a board for every decision a seat made, and
        reading one `seq` at a time would cost it one round trip per
        decision rather than one for the whole game.

        **Yields `(seq, Game)` one at a time, ascending by `seq`, decoding
        each blob only when the caller asks for it** (OM1). A decoded `Game`
        is ~1.7 MB of heap against a ~30 kB blob, so a 250-decision game held
        decoded all at once was ~430 MB for one review - the prod OOM. The
        caller turns each state into what it needs and drops it before
        asking for the next.

        Deliberately not named `record_states` - that identifier is the
        table's own (`db.py`), and `tests/test_review_frames.py`'s
        structural guard pins it to `db.py`/`repository_postgres.py`/
        `alembic/` alone; a caller outside those needs its own name to call
        through, which this is.

        `seqs` with no `state` row for `game_id` are silently missing from
        the answer - the same "unknown seq" case `record_state` answers
        `None` for, just never yielded rather than raised or defaulted.
        **A blob this build cannot decode (`GameUnloadable`) is skipped,
        never raised**: unlike `record_state`,
        whose single-frame route can 409 with the decoder's own reason, a
        batched read backs a whole review, and one corrupted row must not
        take down every other decision's board with it - the caller sees
        that `seq` simply absent, the same as one nothing was ever recorded
        for. An empty `seqs` costs nothing - every implementation answers it
        without touching the store at all.
        """
        ...

    def record_automatic_pregame(self, game_id: str, player: str, kind: str) -> None:
        """Remember that `kind` (`"mulligan"` or `"opening_hand"`) was taken
        *for* `player` by `ai_pregame.py`'s backstop rather than by the seat.

        On the protocol as of the runtime store selection: `store.py` now
        picks its implementation from the environment, so `opening.py` calls
        this on whichever one was picked and both have to offer it. Both
        implementations keep it in process memory - the backstop that writes
        it is itself a thread in this process, so there is nothing a second
        replica could usefully read here anyway. See
        `PostgresRepository.__init__`."""
        ...

    def automatic_pregame(self, game_id: str, player: str) -> set[str]:
        """The pregame moves the backstop made for this seat, if any."""
        ...

    def record_pregame_stall(
        self, game_id: str, player: str, kind: str, reason: str, text: str
    ) -> bool:
        """Remember that `ai_pregame.py`'s backstop found `kind` owed by a
        seat nothing is playing, and **refused to answer it** because the
        answer would not have been forced. `True` the first time this
        (player, kind) is recorded, `False` afterwards - the watcher re-reads
        the obligation every grace period for as long as it stands, and one
        stall is one banner in the transcript, not one per poll.

        Process-local in both implementations for the same reason
        `record_automatic_pregame` is: the backstop that writes it is a thread
        in this process. See `PostgresRepository.__init__`."""
        ...

    def clear_pregame_stall(self, game_id: str, player: str, kind: str) -> None:
        """Drop the stall notice for one (player, kind), the obligation it
        was about having now been answered - by the seat itself, arriving
        late, or by the game's owner deciding for it."""
        ...

    def pregame_stalls(self, game_id: str) -> list[dict[str, str]]:
        """Every pregame obligation this game is currently held on, oldest
        first: `{"player", "kind", "reason", "text"}` each. Empty for a game
        that is waiting on nobody, which is nearly every game."""
        ...

    def ids(self) -> list[str]:
        """Every game id currently held."""
        ...

    def ids_since(self, since: str | None) -> list[str]:
        """FD5 (6): every game id this store has ever held, **archived
        included** - unlike `ids()`, which is `live-only by design (a
        lobby's own listing has no use for a game nobody can open any
        more). `since` is an ISO 8601 timestamp, compared against each
        game's own `created_at`; `None` returns every id. Ascending by
        `created_at`, so a paged ops caller reads oldest-first.

        This is what lets `GET /api/ops/dsl-coverage` measure prod coverage
        without a per-game admin key: nearly every game worth measuring has
        already ended (and so is archived, not live) by the time anyone
        asks."""
        ...

    def locked(self, game_id: str) -> AbstractContextManager[Game]:
        """Hold this game's mutation lock for the duration of the `with`
        block, yielding the `Game`. Raises `KeyError` for an unknown game
        before taking any lock, and `GameUnloadable` (see `get`) for one
        whose stored snapshot this build cannot decode - a game nobody can
        read is a game nobody may act on either.

        This is the transaction boundary: a request holds it for its whole
        mutating body, so two requests can never mutate the same game at
        once. A backing store that is a real transactional database
        implements this as a transaction around the block.
        """
        ...

    def register_seats(self, game_id: str, uids: dict[str, str]) -> None:
        """Record `uids` (uid -> username) as this game's seat credentials."""
        ...

    def seat_uids(self, game_id: str) -> dict[str, str]:
        """uid -> username, for whoever is dispatching the players."""
        ...

    def player_for_uid(self, game_id: str, uid: str) -> str | None:
        """Whose seat this uid is, or `None` when the uid is not in this
        game."""
        ...

    def register_advisors(self, game_id: str, advisors: dict[str, Advisor]) -> None:
        """Record `advisors` (uid -> `Advisor`) as this game's advisor
        credentials. Replaces the whole map rather than merging into it,
        exactly like `register_seats` - a caller adding one reads, modifies
        and writes back under `locked()`."""
        ...

    def advisor_uids(self, game_id: str) -> dict[str, Advisor]:
        """uid -> `Advisor`, for this game. Empty for an unknown game and
        for a game nobody has given an advisor.

        Durable, never process-local: the api runs several replicas
        (`repository_postgres.py`'s note on per-replica watchers) and an
        advisor uid minted on one of them must be recognised by all of them,
        which is the same reason `seat_uids` lives here rather than in an
        in-process registry.
        """
        ...

    def register_scripts(self, game_id: str, uid: str, corpus: dict[str, Any]) -> None:
        """Record `corpus` - `{deck_slug, guides_revision, scripts,
        registered_at}` - as the play scripts registered under `uid`,
        replacing that uid's previous corpus and no other. A no-op for an
        unknown or ended game.

        Per uid rather than per player: a seat and its advisor each run their
        own seat Job under their own uid, and each registers its own corpus.
        Durable for the reason `advisor_uids` is - a corpus registered on one
        replica is read back on another, and after a restart."""
        ...

    def scripts(self, game_id: str, uid: str) -> dict[str, Any] | None:
        """The corpus registered under `uid`, or `None` when nothing is -
        including for an unknown or ended game. A copy: mutating it changes
        nothing stored."""
        ...

    def admin_key(self, game_id: str) -> str | None:
        """This game's admin key, to hand to whoever just created it."""
        ...

    def is_admin(self, game_id: str, key: str) -> bool:
        """Whether `key` is this game's admin key. A missing key is never
        one."""
        ...

    def owner_user_id(self, game_id: str) -> str | None:
        """The OIDC subject that owns this game - `None` for an unknown game
        and, just as importantly, for a known one nobody ever attributed an
        owner to. `game_access.py`'s ownership gate treats the two
        identically: no owner means no restriction beyond the pre-existing
        uid/admin-key model. Set once, at `create()`, never afterward -
        `attach()` only turns a `reserve_slot()` reservation into a live ui
        game, it never touches ownership, which the caller already named at
        `create()` time. There is no `register_owner`, on purpose, so
        ownership can never be reassigned out from under a game after the
        fact.
        """
        ...

    def created_at(self, game_id: str) -> str | None:
        """When this game was created, UTC ISO 8601 - `None` for an unknown
        game."""
        ...

    def register_decklists(self, game_id: str, decklists: dict[str, str]) -> None:
        """Record the decklist text each seat was booted from: username ->
        text."""
        ...

    def decklists(self, game_id: str) -> dict[str, str]:
        """username -> decklist text, for a game booted from decklists."""
        ...

    def register_agent_settings(self, game_id: str, agents: dict[str, AgentSettings]) -> None:
        """Record each AI seat's `AgentSettings`: username -> settings.
        Lobby-owned."""
        ...

    def agent_settings(self, game_id: str) -> dict[str, AgentSettings]:
        """username -> `AgentSettings`, for this game's AI seats only.
        Lobby-owned."""
        ...

    def register_ai_players(self, game_id: str, players: list[str]) -> None:
        """Record which seats are meant to be driven by a bot rather than a
        human at a browser. Lobby-owned."""
        ...

    def ai_players(self, game_id: str) -> set[str]:
        """The usernames registered as bot-driven. Lobby-owned."""
        ...

    def register_ui_game(self, game_id: str) -> None:
        """Record that the play UI's lobby booted this game. Lobby-owned."""
        ...

    def ui_games(self) -> list[str]:
        """The lobby-booted games still in the store, oldest first.
        Lobby-owned."""
        ...

    def live_ui_games(self) -> list[str]:
        """The lobby-booted games that have not ended yet, oldest first. One
        that will not decode has ended when `recorded_ending` says so.
        Lobby-owned."""
        ...

    def recorded_ending(self, game_id: str) -> int | None:
        """The `seq` of this game's `game_over` row, or `None`. Asked only of
        a game that will not decode, so an implementation may cache it."""
        ...

    def finished_ai_turns(self, limit: int) -> list[int]:
        """The last turn of each of the newest finished lobby games with an AI seat, ended
        (archived) ones included, without games still in turn 0."""
        ...

    def store_paused_command(
        self,
        game_id: str,
        command: Command,
        tape: tuple[Answer, ...],
        pending: PendingDecision,
        *,
        events: Sequence[Mapping[str, Any]] = (),
    ) -> None:
        """Remember that `game_id` is paused mid-`command`, having replied to
        `tape` and now waiting on `pending`.

        Replaces whatever this game's previously stored paused command was,
        if any - a game has at most one live pause at a time, the same
        invariant `decisions.DecisionMailbox` used to hold ("every decision
        kind this module reaches ... never has two questions pending on the
        same player at once"). Called from a mutating route the moment
        `commands.run_command`/`resume_command` returns `RunStatus.PAUSED`.

        **Bumps `pause_generation`.** This is the only call that does, which
        is what makes the counter mean "the standing question changed" and
        not "something happened to this game".
        """
        ...

    def pause_generation(self, game_id: str) -> int:
        """How many times this game's standing question has been replaced -
        `0` for a game that has never paused.

        Monotonic per game and never reset, `clear_paused_command` included:
        a reset would let a later pause reuse a number a stale client is
        still holding, which is the one thing a generation may never do. It
        rides out on every `pending_decision` view and comes back as
        `DecideRequest.generation`, so a seat can say which question it
        believes it is answering - see `app.py`'s `decide`.
        """
        ...

    def paused_command(
        self, game_id: str
    ) -> tuple[Command, tuple[Answer, ...], PendingDecision] | None:
        """The paused command `game_id` is waiting to resume, or `None` when
        nothing is pending. This is where `serialize.state_view`'s
        `pending_decision` is read from, and what `POST .../decide` (and its
        `actions/attack`/`actions/declare-blockers` aliases) resume against.
        """
        ...

    def clear_paused_command(self, game_id: str) -> None:
        """Forget `game_id`'s paused command - called once it resumes to
        `RunStatus.COMPLETED`, or once a fresh command runs and pauses on a
        *different* question, in which case `store_paused_command` overwrites
        rather than needing this called first. A no-op when nothing was
        pending."""
        ...

    # -- what AI seats thought ----------------------------------------------

    def save_seat_thoughts(
        self, game_id: str, player: str, session_uid: str, thoughts: list[dict[str, Any]]
    ) -> None:
        """Store what one Session of an AI seat thought, replacing an earlier save of it."""
        ...

    def seat_thoughts(self, game_id: str, player: str) -> list[dict[str, Any]]:
        """Every kept thought of `player` in the game, oldest first."""
        ...

    def delete_seat_thoughts_before(self, cutoff: datetime) -> None:
        """Delete what was stored before `cutoff`."""
        ...

    # -- game documents in any-rag (`player_upload`) -------------------------

    def save_player_document(self, path: str, game_id: str, player: str, kind: str) -> None:
        """Note a document as due. One already there stays as it is."""
        ...

    def player_documents(self) -> list[dict[str, Any]]:
        """Every row: `path`, `game_id`, `player`, `kind`, `stored_at`, `uploaded`."""
        ...

    def player_document_uploaded(self, path: str) -> None: ...

    def delete_player_document(self, path: str) -> None: ...

    # -- per-user preferences (keyed on OIDC `sub`, not on any game) --------

    def get_user_preferences(self, sub: str) -> dict[str, Any] | None:
        """This OIDC user's stored preferences and when they were last
        written - `{"preferences": <opaque dict>, "updated_at": <UTC ISO
        8601>}` - or `None` for a `sub` that has never called `PUT
        /api/me/preferences`. `sub` is the OIDC subject
        (`oidc.AuthenticatedUser.sub`), never a game id or a seat uid - this
        is the one piece of state in this protocol that outlives any single
        game."""
        ...

    def set_user_preferences(self, sub: str, preferences: dict[str, Any]) -> str:
        """Replace `sub`'s whole stored `preferences` (never merged - the
        caller already read the old value back if it wanted to keep part of
        it) and return the UTC ISO 8601 timestamp this write was stamped
        with."""
        ...

    def user_preference_subs(self) -> list[str]:
        """Every `sub` that currently has stored preferences. Read by the test
        suite's leak guard (`tests/conftest.py`); nothing at runtime needs it."""
        ...

    def delete_user_preferences(self, sub: str) -> None:
        """Forget `sub`'s stored preferences; a no-op for a `sub` with none.
        The test suite uses it to clean up after itself; no route calls it."""
        ...

    # -- sim Claude-seat match headers (one writer: ClaudeMatchManager) -----

    def put_sim_claude_match(self, row: dict[str, Any]) -> None:
        """Insert or replace the `sim_claude_matches` row keyed on
        `row["match_id"]`. `row` holds exactly the column names of
        `sim_claude_matches`; datetimes are timezone-aware."""
        ...

    def get_sim_claude_match(self, match_id: str) -> dict[str, Any] | None:
        """The stored row for `match_id`, or `None`."""
        ...

    def list_sim_claude_matches(self, limit: int) -> list[dict[str, Any]]:
        """At most `limit` rows, newest `started_at` first."""
        ...

    def fail_live_sim_claude_matches(
        self, error: str, finished_at: datetime, keep: Collection[str] = ()
    ) -> list[str]:
        """Mark every row in `SIM_MATCH_LIVE_STATUSES` whose id is not in
        `keep` as `failed` (with `error`, `finished_at`, no stalled reason);
        return their ids."""
        ...

    def delete_sim_claude_matches_before(self, cutoff: datetime) -> int:
        """Delete rows with `finished_at < cutoff` (live rows never); return
        how many."""
        ...

    # -- matches ------------------------------------------------------------

    def create_match(
        self,
        *,
        owner_user_id: str | None,
        best_of: int,
        seats: list[MatchSeat],
        status: str,
        options: Mapping[str, Any] | None = None,
    ) -> Match: ...

    def get_match(self, match_id: str) -> Match | None: ...

    def list_matches(self, owner_user_id: str | None, limit: int | None = None) -> list[Match]:
        """That owner's matches (`None`: the ownerless ones), newest first."""
        ...

    def update_match(self, match_id: str, **changes: Any) -> Match | None:
        """Set the named `MATCH_FIELDS`, leaving the others; `None` for no such match."""
        ...

    def matches_holding_places(self) -> list[Match]: ...

    def put_match_sideboarding(
        self, match_id: str, game_number: int, player: str, **changes: Any
    ) -> None:
        """Set the named `SIDEBOARDING_FIELDS` of one seat's entry for one game, creating it."""
        ...

    def match_sideboardings(self, match_id: str) -> list[MatchSideboarding]:
        """By game number, then player."""
        ...

    def set_game_match(self, game_id: str, match_id: str, game_number: int) -> bool:
        """Make a live game that match's game `game_number`. `False`, changing
        nothing, when the game is not live or another game holds the number."""
        ...

    def game_match(self, game_id: str) -> tuple[str, int] | None:
        """`(match_id, game_number)`, of an ended game too."""
        ...

    def match_games(self, match_id: str) -> list[tuple[int, str]]:
        """`(game_number, game_id)` in order, ended games included."""
        ...

    def register_seat_decks(self, game_id: str, decks: Mapping[str, SeatDeck]) -> None: ...

    def seat_decks(self, game_id: str) -> dict[str, SeatDeck]:
        """By player, of an ended game too."""
        ...

    # -- own decks, per login -----------------------------------------------

    def create_user_deck(self, sub: str, *, name: str, text: str, fingerprint: str) -> UserDeck: ...

    def get_user_deck(self, sub: str, deck_id: str) -> UserDeck | None:
        """`None` for a deleted deck and for another login's."""
        ...

    def list_user_decks(self, sub: str) -> list[UserDeck]:
        """Oldest first."""
        ...

    def update_user_deck(
        self,
        sub: str,
        deck_id: str,
        *,
        name: str,
        text: str,
        fingerprint: str,
        expected_updated_at: datetime | None = None,
    ) -> UserDeck | None:
        """With `expected_updated_at`, `None` also for a deck changed since then."""
        ...

    def delete_user_deck(self, sub: str, deck_id: str) -> bool: ...

    # -- game results -------------------------------------------------------

    def add_game_result(self, result: GameResult) -> bool:
        """Store the game's one row; `False`, changing nothing, if it has one, unless that
        one is abandoned and this one is finished (End game raced the last command). Write
        it only for a finished or abandoned game."""
        ...

    def list_game_results(
        self, owner_user_id: str | None, limit: int | None = None
    ) -> list[GameResult]:
        """That owner's rows (`None`: the ownerless ones), last finished first."""
        ...

    def match_game_results(self, match_id: str) -> list[GameResult]:
        """By game number."""
        ...

    def game_ids_without_result(self) -> list[str]:
        """Every lobby game, live or ended, that has no result row."""
        ...

    def result_facts(self, game_id: str) -> ResultFacts | None:
        """Of a live or an ended game, without decoding its board; `None` for an unknown id."""
        ...

    # -- game events --------------------------------------------------------

    def events_since(self, game_id: str, after: int, limit: int | None = None) -> list[GameEvent]:
        """The events numbered above `after`, in order, of an ended game too."""
        ...

    def max_event_number(self, game_id: str) -> int: ...

    # -- seat runs ----------------------------------------------------------

    def get_seat_run(self, game_id: str, player: str) -> SeatRun | None: ...

    def update_seat_run(self, game_id: str, player: str, **changes: Any) -> SeatRun:
        """Set the named `SEAT_RUN_FIELDS`, creating the row with defaults."""
        ...

    def running_seat_runs(self) -> list[SeatRun]:
        """The rows of live games whose `run` is set: what a restart picks up."""
        ...


class InMemoryRepository(Recorder):
    """The in-memory `GameRepository`: game id -> engine `Game`. Nothing
    persists, and a restart wipes it.

    Alongside each game the store keeps that game's seat credentials - a
    secret uid per player - so a caller can prove which seat is theirs
    without the opponent ever being able to claim it. The uids are generated
    when the game is created, handed to whoever dispatches the players, and
    never appear in any state view.

    The store also mints one admin key per game, handed only to whoever
    created it (alongside the seat uids, in the same response) - the
    operator's own credential, good for the full, unfiltered view a harness
    needs to build and verify a scenario. It is never returned again after
    creation, exactly like a seat uid, and it never appears in any state view
    either.

    Each game also gets, at creation, a mutation lock. It closes a latent race
    this store used to leave open: `get()` used to hand out the shared `Game`
    with nothing stopping two requests from mutating it at once. `locked()`
    is that fix - every mutating endpoint holds it for the request's whole
    body. Answering a paused decision (`POST .../decide`) is an ordinary
    mutating request now and takes this same lock like any other - see
    `commands.py`'s module docstring for why that is safe: nothing blocks
    inside it any more.
    """

    #: See `DEFAULT_RESERVATION_TTL_SECONDS`'s docstring - an instance
    #: attribute (not a plain default parameter) so a test can shrink it per
    #: instance without the zero-argument contract-suite factory needing a
    #: constructor argument for it.
    RESERVATION_TTL_SECONDS: float = DEFAULT_RESERVATION_TTL_SECONDS

    def __init__(self) -> None:
        self._games: dict[str, Game] = {}
        self._seats: dict[str, dict[str, str]] = {}  # game_id -> uid -> username
        # game_id -> uid -> the advisor that uid is. Separate from `_seats`
        # on purpose: `game_access.py` refuses a mutating request that
        # presents one of these, and it can only do that if an advisor uid
        # is never mistakable for a seat uid. See `Advisor`.
        self._advisors: dict[str, dict[str, Advisor]] = {}
        # game_id -> uid -> the play-script corpus registered under that uid.
        self._scripts: dict[str, dict[str, dict[str, Any]]] = {}
        self._admin_keys: dict[str, str] = {}  # game_id -> admin key
        # (game_id, player, session uid) -> when it was stored, what that Session thought.
        self._seat_thoughts: dict[tuple[str, str, str], tuple[datetime, list[dict[str, Any]]]] = {}
        self._player_documents: dict[str, dict[str, Any]] = {}  # path -> row
        # game_id -> the OIDC subject that created it, only when the creating
        # request carried a valid bearer token - absent (never `None`, just
        # missing) for every ownerless game, matching every other optional
        # per-game fact this store keeps beside `_games`. See `create()`.
        self._owner_user_id: dict[str, str] = {}
        self._created_at: dict[str, str] = {}  # game_id -> UTC ISO 8601 creation time
        # game_id -> its mutation lock. Process-local by nature, and not part
        # of `GameRepository` - only `locked()` itself is.
        self._locks: dict[str, threading.Lock] = {}
        # game_id -> the command it is paused mid-way through, the tape of
        # answers already accepted, and the question it is waiting on. At
        # most one per game (`store_paused_command`'s own docstring).
        self._paused_commands: dict[str, tuple[Command, tuple[Answer, ...], PendingDecision]] = {}
        # game_id -> how many times its standing question has been replaced.
        # Bumped by `store_paused_command` and by nothing else; deliberately
        # NOT cleared by `clear_paused_command` (see `pause_generation`).
        self._pause_generations: dict[str, int] = {}
        self._decklists: dict[str, dict[str, str]] = {}  # game_id -> username -> decklist text
        # Lobby-owned. game_id -> username -> that seat's AgentSettings. Only
        # AI seats have an entry - a human seat is never given one, same as
        # `_ai_players`.
        self._agent_settings: dict[str, dict[str, AgentSettings]] = {}
        # Lobby-owned. game_id -> usernames driven by a bot.
        self._ai_players: dict[str, set[str]] = {}
        # game_id -> username -> the pregame moves something made *for* that
        # seat rather than the seat making them itself. Decision-transport
        # adjacent machinery (T7 owns it), not part of `GameRepository`. See
        # `record_automatic_pregame`.
        self._automatic_pregame: dict[str, dict[str, set[str]]] = {}
        # game_id -> (player, kind) -> the notice saying this pregame move is
        # owed by a seat nothing is playing and was NOT made for it. The
        # other side of `_automatic_pregame`: that one records what the
        # backstop did, this one records what it refused to do and why. See
        # `record_pregame_stall`.
        self._pregame_stalls: dict[str, dict[tuple[str, str], dict[str, str]]] = {}
        # Lobby-owned. The games the play UI's lobby booted, oldest first.
        # Only those are ever reset through `DELETE /api/ui/games/{id}`
        # (`lobby.py`): a game booted by `serve.py --match` or by
        # `POST /api/games` belongs to whoever booted it, and the browser
        # ending a lobby game must not touch somebody else's concurrent one.
        self._ui_games: list[str] = []
        # game_id -> its records rows, oldest first: {"seq", "payload",
        # "created_at"}. T10: what `audit.py` used to keep in its own
        # module-global `_logs` dict now lives here instead, so this store
        # satisfies exactly the same `GameRepository` surface postgres does -
        # see `replace`/`append_record`/`fill_record`/`records`.
        self._records: dict[str, list[dict[str, Any]]] = {}
        # game_id -> seq -> the `encode_record_state`-encoded blob (R1).
        # Deliberately NOT popped by `delete()`, matching `_records` above
        # and for the same reason: a post-game replay reads these after the
        # game is gone, not before it.
        self._record_states: dict[str, dict[int, bytes]] = {}
        # game_id -> what `delete()` kept when it ended that game. The
        # postgres implementation keeps the whole row and flags it with
        # `archived_at`; here, `delete` still pops every live collection
        # exactly as it always did (so no accessor has to learn about
        # archiving) and moves the handful of facts a review needs into
        # this one dict instead. See `ArchivedGame` and `archived()`.
        self._archived: dict[str, ArchivedGame] = {}
        self._archived_ui: set[str] = set()  # which of them the lobby had booted
        self._ended_agent_settings: dict[str, dict[str, AgentSettings]] = {}
        # OIDC `sub` -> `{"preferences": <opaque dict>, "updated_at": <UTC
        # ISO 8601>}`. Not keyed by game id or uid at all, unlike everything
        # else in this store - see `get_user_preferences`'s own docstring.
        self._user_preferences: dict[str, dict[str, Any]] = {}
        self._user_preferences_lock = threading.Lock()
        # match_id -> the `sim_claude_matches` row dict. Own lock: it shares
        # nothing with games.
        self._sim_matches: dict[str, dict[str, Any]] = {}
        self._sim_matches_lock = threading.Lock()
        self._matches: dict[str, Match] = {}
        self._match_sideboardings: dict[tuple[str, int, str], MatchSideboarding] = {}
        # These three outlive `delete()`.
        self._game_matches: dict[str, tuple[str, int]] = {}
        self._seat_decks: dict[str, dict[str, SeatDeck]] = {}
        self._events: dict[str, list[GameEvent]] = {}
        Recorder.__init__(self)
        self._user_decks: dict[str, UserDeck] = {}
        self._game_results: dict[str, GameResult] = {}
        self._seat_runs: dict[tuple[str, str], SeatRun] = {}
        self._lock = threading.Lock()
        # M8: pending reservations against `MAX_LIVE_GAMES`, keyed by token.
        # Protected by `self._lock`, exactly like everything else here - see
        # `_ReservationLedger`'s own docstring for why it takes no lock of
        # its own.
        self._reservations = _ReservationLedger()

    def create(self, game: Game, *, owner_user_id: str | None = None) -> str:
        game_id = uuid4().hex
        with self._lock:
            self._games[game_id] = game
            self._admin_keys[game_id] = uuid4().hex
            if owner_user_id is not None:
                self._owner_user_id[game_id] = owner_user_id
            self._created_at[game_id] = datetime.now(UTC).isoformat()
            self._locks[game_id] = threading.Lock()
        return game_id

    def recorded_ending(self, game_id: str) -> int | None:
        return ledger_ending(self.recent_records(game_id, RECENT_RECORDS_WINDOW))

    def _unreadable_ended(self) -> set[str]:
        """Takes `self._lock` itself, through `get`, so call it unlocked."""
        ended = set()
        for game_id in self.ui_games():
            try:
                self.get(game_id)
            except GameUnloadable:
                if self.recorded_ending(game_id) is not None:
                    ended.add(game_id)
        return ended

    def reserve_slot(self, cap: int) -> str | None:
        ended = self._unreadable_ended()
        with self._lock:
            live = self._live_ui_count_locked(ended)
            return self._reservations.reserve(
                live_count=live, cap=cap, ttl_seconds=self.RESERVATION_TTL_SECONDS
            )

    def attach(self, token: str, game_id: str) -> None:
        with self._lock:
            if not self._reservations.resolve(token, ttl_seconds=self.RESERVATION_TTL_SECONDS):
                raise KeyError(f"no such reservation {token}")
            self._register_ui_game_locked(game_id)

    def release(self, token: str) -> None:
        with self._lock:
            self._reservations.resolve(token, ttl_seconds=self.RESERVATION_TTL_SECONDS)

    def _register_ui_game_locked(self, game_id: str) -> None:
        """`register_ui_game`'s own body, called with `self._lock` already
        held - `attach` needs this, since the reservation's resolution and
        the `_ui_games` registration must happen as one atomic step (a
        concurrent `reserve_slot` must never observe the gap between
        them)."""
        if game_id not in self._ui_games:
            self._ui_games.append(game_id)

    def _live_ui_count_locked(self, ended: set[str]) -> int:
        """`len(live_ui_games())`, computed without re-taking `self._lock` -
        for `_create_locked`'s cap check, which already holds it."""
        return sum(
            1
            for gid in self._ui_games
            if gid in self._games and gid not in ended and not self._games[gid].is_over
        )

    def created_at(self, game_id: str) -> str | None:
        """When this game was created, UTC ISO 8601 - `None` for an unknown
        game. Stamped once, in `create()`, and never touched again."""
        with self._lock:
            return self._created_at.get(game_id)

    def register_ui_game(self, game_id: str) -> None:
        """Record that the play UI's lobby booted this game.

        `DELETE /api/ui/games/{id}` (End game, `lobby.reset_game`) resets
        exactly these and nothing else, so the marker is set only by
        `POST /api/ui/games` - never inferred.
        """
        with self._lock:
            self._register_ui_game_locked(game_id)

    def ui_games(self) -> list[str]:
        """The lobby-booted games still in the store, oldest first."""
        with self._lock:
            return [game_id for game_id in self._ui_games if game_id in self._games]

    def live_ui_games(self) -> list[str]:
        """The lobby-booted games that have not ended yet, oldest first.

        `Game.is_over` (CR 104.1: a winner or a draw) is what separates a game
        still worth a seat at the table from one that only hasn't been ended
        from the lobby yet - this is what `MAX_LIVE_GAMES` counts against, so
        a finished game does not itself block a new one.
        """
        ended = self._unreadable_ended()
        with self._lock:
            return [
                game_id
                for game_id in self._ui_games
                if game_id in self._games
                and game_id not in ended
                and not self._games[game_id].is_over
            ]

    def finished_ai_turns(self, limit: int) -> list[int]:
        with self._lock:
            games = [
                (self._created_at[gid], self._games[gid])
                for gid in self._ui_games
                if gid in self._games and self._ai_players.get(gid)
            ]
            games += [
                (ended.created_at or "", ended.game)
                for gid, ended in self._archived.items()
                if gid in self._archived_ui and ended.ai_players and ended.game
            ]
        games.sort(key=lambda entry: entry[0], reverse=True)
        turns = [g.turn.turn_number for _, g in games if g.is_over and g.turn]
        return [turn for turn in turns if turn > 0][:limit]

    def register_decklists(self, game_id: str, decklists: dict[str, str]) -> None:
        """Record the decklist text each seat was booted from: username -> text.

        Kept beside the game rather than on it, for the same reason the seat
        uids are: `Game` is the engine's model of a game in progress and a
        registered decklist is not part of one. The engine's `Match.decks`
        does hold the parsed lists, but this store keys everything by
        `game_id` and never sees the `Match` - `decks_api`/`serve` hand it the
        `Game` alone - so the text is recorded here at boot instead.

        Only games booted from decklists have any (`POST /api/games` builds a
        board with no decks at all), and a game with none simply has nothing
        to report.
        """
        with self._lock:
            self._decklists[game_id] = dict(decklists)

    def decklists(self, game_id: str) -> dict[str, str]:
        """username -> decklist text, for a game booted from decklists.

        Full information: `serialize.state_view` hands each seat only its own
        entry, and `visibility.redact_view` is what enforces that (CR 100.2a's
        "each player creates their own deck" is knowledge of one's own deck,
        not of the opponent's).
        """
        with self._lock:
            return dict(self._decklists.get(game_id, {}))

    def register_agent_settings(self, game_id: str, agents: dict[str, AgentSettings]) -> None:
        """Record each AI seat's `AgentSettings`: username -> settings.
        Lobby-owned.

        Kept beside the game for the same reason `register_decklists` is:
        `Game` is the engine's model of a game in progress, and which Claude
        Code model, effort and thinking budget play a seat is a fact about
        this deployment, not about the game. Only AI seats get an entry -
        `decks_api.start_game_from_decklists` builds this dict from `player.ai`
        already, so a human seat is simply absent rather than recorded as
        having none.
        """
        with self._lock:
            self._agent_settings[game_id] = dict(agents)

    def agent_settings(self, game_id: str) -> dict[str, AgentSettings]:
        """username -> `AgentSettings`, for this game's AI seats only.
        Lobby-owned."""
        with self._lock:
            return dict(self._agent_settings.get(game_id, {}))

    def register_ai_players(self, game_id: str, players: list[str]) -> None:
        """Record which seats are meant to be driven by a bot rather than a
        human at a browser. Lobby-owned.

        Kept beside the game for the same reason the seat uids are: "this seat
        has a subprocess playing it" is a fact about *this deployment*, not
        about the game, and `Game` must not learn it. The one thing the server
        does with it is `ai_pregame.py`'s backstop, which will make a seat's
        own CR 103.5 declaration for it - and must therefore never be able to
        confuse a bot seat with the human's.
        """
        with self._lock:
            self._ai_players[game_id] = set(players)

    def ai_players(self, game_id: str) -> set[str]:
        """The usernames registered as bot-driven. Lobby-owned. Empty for
        every game that did not say so - a human seat is never inferred into
        this set."""
        with self._lock:
            return set(self._ai_players.get(game_id, set()))

    def record_automatic_pregame(self, game_id: str, player: str, kind: str) -> None:
        """Remember that `kind` (`"mulligan"` or `"opening_hand"`) was taken
        *for* `player` by `ai_pregame.py`'s backstop rather than by the seat.

        This is what lets a late declaration from the seat itself be refused
        with the truth instead of the engine's bare "has already kept a hand".
        The seat did not already keep a hand; something kept one on its
        behalf, and those are different sentences to an agent whose only
        feedback is the response body. See `opening.py`'s `PregameOverruled`.
        """
        with self._lock:
            self._automatic_pregame.setdefault(game_id, {}).setdefault(player, set()).add(kind)

    def automatic_pregame(self, game_id: str, player: str) -> set[str]:
        """The pregame moves the backstop made for this seat, if any."""
        with self._lock:
            return set(self._automatic_pregame.get(game_id, {}).get(player, set()))

    @changes_game
    def record_pregame_stall(
        self, game_id: str, player: str, kind: str, reason: str, text: str
    ) -> bool:
        with self._lock:
            stalls = self._pregame_stalls.setdefault(game_id, {})
            if (player, kind) in stalls:
                return False
            stalls[(player, kind)] = {
                "player": player,
                "kind": kind,
                "reason": reason,
                "text": text,
            }
            return True

    @changes_game
    def clear_pregame_stall(self, game_id: str, player: str, kind: str) -> None:
        with self._lock:
            self._pregame_stalls.get(game_id, {}).pop((player, kind), None)

    def pregame_stalls(self, game_id: str) -> list[dict[str, str]]:
        with self._lock:
            return [dict(stall) for stall in self._pregame_stalls.get(game_id, {}).values()]

    @holds_game
    def locked(self, game_id: str) -> Iterator[Game]:
        """Hold `game_id`'s mutation lock for a whole request, yielding the
        `Game`. Raises `KeyError` for an unknown game before taking any lock.

        This is the lock the class docstring describes. Nothing parks inside
        it any more - `commands.run_command` never blocks, so a request that
        answers a paused decision (`POST .../decide`) takes this lock for its
        whole body exactly like any other mutating request.
        """
        with self._lock:
            game = self._games.get(game_id)
            lock = self._locks.get(game_id)
        if game is None or lock is None:
            raise KeyError(f"no game {game_id}")
        with lock:
            try:
                with self._tracked(game_id, game) as edited:
                    yield game
            finally:
                if edited:
                    with self._lock:
                        self._append_events_locked(game_id, edited, None)

    @changes_game
    def store_paused_command(
        self,
        game_id: str,
        command: Command,
        tape: tuple[Answer, ...],
        pending: PendingDecision,
        *,
        events: Sequence[Mapping[str, Any]] = (),
    ) -> None:
        events = self._asked(pending, events)
        with self._lock:
            if game_id in self._games:
                self._append_events_locked(game_id, events, None)
            self._paused_commands[game_id] = (command, tape, pending)
            self._pause_generations[game_id] = self._pause_generations.get(game_id, 0) + 1

    def pause_generation(self, game_id: str) -> int:
        with self._lock:
            return self._pause_generations.get(game_id, 0)

    def paused_command(
        self, game_id: str
    ) -> tuple[Command, tuple[Answer, ...], PendingDecision] | None:
        with self._lock:
            return self._paused_commands.get(game_id)

    @changes_game
    def clear_paused_command(self, game_id: str) -> None:
        with self._lock:
            self._paused_commands.pop(game_id, None)

    def save_seat_thoughts(
        self, game_id: str, player: str, session_uid: str, thoughts: list[dict[str, Any]]
    ) -> None:
        with self._lock:
            self._seat_thoughts[(game_id, player, session_uid)] = (
                datetime.now(UTC),
                copy.deepcopy(thoughts),
            )

    def seat_thoughts(self, game_id: str, player: str) -> list[dict[str, Any]]:
        with self._lock:
            found = [
                thought
                for (game, seat, _), (_, thoughts) in self._seat_thoughts.items()
                if (game, seat) == (game_id, player)
                for thought in thoughts
            ]
        return copy.deepcopy(sorted(found, key=lambda t: t["time"] or ""))

    def delete_seat_thoughts_before(self, cutoff: datetime) -> None:
        with self._lock:
            self._seat_thoughts = {k: v for k, v in self._seat_thoughts.items() if v[0] >= cutoff}

    def save_player_document(self, path: str, game_id: str, player: str, kind: str) -> None:
        with self._lock:
            row = {"path": path, "game_id": game_id, "player": player, "kind": kind}
            row["stored_at"] = datetime.now(UTC)
            self._player_documents.setdefault(path, {**row, "uploaded": False})

    def player_documents(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(row) for row in self._player_documents.values()]

    def player_document_uploaded(self, path: str) -> None:
        with self._lock:
            self._player_documents[path]["uploaded"] = True

    def delete_player_document(self, path: str) -> None:
        with self._lock:
            self._player_documents.pop(path, None)

    def get_user_preferences(self, sub: str) -> dict[str, Any] | None:
        with self._user_preferences_lock:
            stored = self._user_preferences.get(sub)
            return copy.deepcopy(stored) if stored is not None else None

    def set_user_preferences(self, sub: str, preferences: dict[str, Any]) -> str:
        updated_at = datetime.now(UTC).isoformat()
        with self._user_preferences_lock:
            self._user_preferences[sub] = {
                "preferences": copy.deepcopy(preferences),
                "updated_at": updated_at,
            }
        return updated_at

    def user_preference_subs(self) -> list[str]:
        with self._user_preferences_lock:
            return list(self._user_preferences)

    def delete_user_preferences(self, sub: str) -> None:
        with self._user_preferences_lock:
            self._user_preferences.pop(sub, None)

    def put_sim_claude_match(self, row: dict[str, Any]) -> None:
        with self._sim_matches_lock:
            self._sim_matches[row["match_id"]] = copy.deepcopy(row)

    def get_sim_claude_match(self, match_id: str) -> dict[str, Any] | None:
        with self._sim_matches_lock:
            stored = self._sim_matches.get(match_id)
            return copy.deepcopy(stored) if stored is not None else None

    def list_sim_claude_matches(self, limit: int) -> list[dict[str, Any]]:
        with self._sim_matches_lock:
            rows = sorted(self._sim_matches.values(), key=lambda r: r["started_at"], reverse=True)
            return copy.deepcopy(rows[:limit])

    def fail_live_sim_claude_matches(
        self, error: str, finished_at: datetime, keep: Collection[str] = ()
    ) -> list[str]:
        failed: list[str] = []
        with self._sim_matches_lock:
            for match_id, row in self._sim_matches.items():
                if row["status"] in SIM_MATCH_LIVE_STATUSES and match_id not in keep:
                    row.update(
                        status="failed", error=error, finished_at=finished_at, stalled_reason=None
                    )
                    failed.append(match_id)
        return failed

    def delete_sim_claude_matches_before(self, cutoff: datetime) -> int:
        with self._sim_matches_lock:
            old = [
                match_id
                for match_id, row in self._sim_matches.items()
                if row["finished_at"] is not None and row["finished_at"] < cutoff
            ]
            for match_id in old:
                del self._sim_matches[match_id]
        return len(old)

    def admin_key(self, game_id: str) -> str | None:
        """This game's admin key, to hand to whoever just created it."""
        with self._lock:
            return self._admin_keys.get(game_id)

    def is_admin(self, game_id: str, key: str) -> bool:
        """Whether `key` is this game's admin key. A missing key is never one."""
        with self._lock:
            return bool(key) and self._admin_keys.get(game_id) == key

    def owner_user_id(self, game_id: str) -> str | None:
        with self._lock:
            return self._owner_user_id.get(game_id)

    def register_seats(self, game_id: str, uids: dict[str, str]) -> None:
        """Record `uids` (uid -> username) as this game's seat credentials."""
        with self._lock:
            self._seats[game_id] = dict(uids)

    def seat_uids(self, game_id: str) -> dict[str, str]:
        """uid -> username, for whoever is dispatching the players."""
        with self._lock:
            return dict(self._seats.get(game_id, {}))

    def player_for_uid(self, game_id: str, uid: str) -> str | None:
        """Whose seat this uid is, or None when the uid is not in this game."""
        with self._lock:
            return self._seats.get(game_id, {}).get(uid)

    def register_advisors(self, game_id: str, advisors: dict[str, Advisor]) -> None:
        """Record `advisors` (uid -> `Advisor`) as this game's advisor
        credentials, replacing whatever was there."""
        with self._lock:
            self._advisors[game_id] = dict(advisors)

    def advisor_uids(self, game_id: str) -> dict[str, Advisor]:
        """uid -> `Advisor`, for this game."""
        with self._lock:
            return dict(self._advisors.get(game_id, {}))

    def register_scripts(self, game_id: str, uid: str, corpus: dict[str, Any]) -> None:
        with self._lock:
            if game_id not in self._games:
                return
            self._scripts.setdefault(game_id, {})[uid] = copy.deepcopy(corpus)

    def scripts(self, game_id: str, uid: str) -> dict[str, Any] | None:
        with self._lock:
            corpus = self._scripts.get(game_id, {}).get(uid)
            return copy.deepcopy(corpus) if corpus is not None else None

    def get(self, game_id: str) -> Game | None:
        with self._lock:
            return self._games.get(game_id)

    @changes_game
    def replace(
        self,
        game_id: str,
        game: Game,
        *,
        record: dict[str, Any] | None = None,
        events: Sequence[Mapping[str, Any]] = (),
    ) -> int:
        events = self._committed(game_id, game, events)
        with self._lock:
            if game_id not in self._games:
                raise KeyError(f"no game {game_id}")
            self._games[game_id] = game
            seq = self._append_record_locked(game_id, record or {})
            self._append_events_locked(game_id, events, seq)
            return seq

    def _append_events_locked(
        self, game_id: str, events: Sequence[Mapping[str, Any]], ledger_seq: int | None
    ) -> None:
        if not events:
            return
        log = self._events.setdefault(game_id, [])
        now = datetime.now(UTC)
        for payload in events:
            log.append(GameEvent(len(log) + 1, copy.deepcopy(dict(payload)), now, ledger_seq))

    @changes_game
    def delete(self, game_id: str) -> bool:
        from . import undo  # lazy: it imports the engine's commands, which import this

        undo.forget(game_id)
        # `self._records` is deliberately NOT popped here (T10, matching
        # `db.py`'s dropped `ForeignKey` on the postgres side) - the audit
        # trail outlives the game it describes, on purpose: a reset's own
        # `game_reset` row is written just before this call
        # (`lobby.reset_game`), and it must still be there to read
        # afterward, or "the transcript ends with the reset" is a lie.
        #
        # Nor is the game itself thrown away any more: it moves into
        # `self._archived`, which is the whole of this store's soft delete.
        # Every live collection is still popped, so `get`/`ids`/`ui_games`/
        # `locked`/`seat_uids`/`admin_key` keep answering exactly what they
        # answered when this really did destroy the game - only `archived()`
        # can see what was kept.
        with self._lock:
            game = self._games.pop(game_id, None)
            if game is not None:
                self._archived[game_id] = ArchivedGame(
                    game_id=game_id,
                    game=game,
                    admin_key=self._admin_keys.get(game_id),
                    seat_uids=dict(self._seats.get(game_id, {})),
                    created_at=self._created_at.get(game_id),
                    deleted_at=datetime.now(UTC).isoformat(),
                    ai_players=frozenset(self._ai_players.get(game_id, set())),
                    owner_user_id=self._owner_user_id.get(game_id),
                    decklists=dict(self._decklists.get(game_id, {})),
                )
            self._seats.pop(game_id, None)
            self._advisors.pop(game_id, None)
            self._scripts.pop(game_id, None)
            self._admin_keys.pop(game_id, None)
            self._owner_user_id.pop(game_id, None)
            self._created_at.pop(game_id, None)
            self._locks.pop(game_id, None)
            self._paused_commands.pop(game_id, None)
            self._pause_generations.pop(game_id, None)
            self._decklists.pop(game_id, None)
            settings = self._agent_settings.pop(game_id, None)
            if settings:
                self._ended_agent_settings[game_id] = settings
            self._ai_players.pop(game_id, None)
            self._automatic_pregame.pop(game_id, None)
            self._pregame_stalls.pop(game_id, None)
            if game_id in self._ui_games:
                self._ui_games.remove(game_id)
                self._archived_ui.add(game_id)
            return game is not None

    def archived(self, game_id: str, *, skip_owner: str | None = None) -> ArchivedGame | None:
        with self._lock:
            ended = self._archived.get(game_id)
            owner = ended.owner_user_id if ended else self._owner_user_id.get(game_id)
            if skip_owner is not None and owner == skip_owner:
                return None
            if ended is not None:
                return ended
        # Through `get`, outside the lock (which is not reentrant), rather
        # than off `self._games` directly: this class never decodes anything
        # and so never refuses a snapshot of its own, but `archived()` is
        # specified to report such a refusal rather than raise it, and the
        # cheapest way to be sure this implementation upholds that is to
        # read the game the same way every other caller does and answer the
        # refusal here if one ever arrives.
        unloadable: str | None = None
        try:
            game = self.get(game_id)
        except GameUnloadable as exc:
            game, unloadable = None, exc.reason
        with self._lock:
            if game is None and unloadable is None:
                return None
            return ArchivedGame(
                game_id=game_id,
                game=game,
                admin_key=self._admin_keys.get(game_id),
                seat_uids=dict(self._seats.get(game_id, {})),
                created_at=self._created_at.get(game_id),
                deleted_at=None,
                unloadable=unloadable,
                ai_players=frozenset(self._ai_players.get(game_id, set())),
                owner_user_id=self._owner_user_id.get(game_id),
                decklists=dict(self._decklists.get(game_id, {})),
            )

    def _append_record_locked(self, game_id: str, payload: dict[str, Any]) -> int:
        """`append_record`'s own body, called with `self._lock` already
        held - `replace()` needs this, since it must not release the lock
        between mutating `self._games` and appending this commit's row."""
        log = self._records.setdefault(game_id, [])
        seq = len(log) + 1
        log.append(
            {"seq": seq, "payload": dict(payload), "created_at": datetime.now(UTC).isoformat()}
        )
        return seq

    @changes_game
    def append_record(self, game_id: str, payload: dict[str, Any]) -> int:
        with self._lock:
            return self._append_record_locked(game_id, payload)

    def fill_record(self, game_id: str, seq: int, payload: dict[str, Any]) -> None:
        with self._lock:
            for entry in self._records.get(game_id, []):
                if entry["seq"] == seq:
                    entry["payload"] = dict(payload)
                    return
            raise KeyError(f"no records row {game_id}/{seq}")

    def records(self, game_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {**entry, "payload": dict(entry["payload"])}
                for entry in self._records.get(game_id, [])
            ]

    def recent_records(self, game_id: str, limit: int) -> list[dict[str, Any]]:
        with self._lock:
            # `[-limit:]` on a list is the in-memory twin of postgres's
            # `ORDER BY seq DESC LIMIT` - the point of the method is that
            # neither implementation's cost grows with the ledger.
            window = self._records.get(game_id, [])[-limit:] if limit > 0 else []
            return [{**entry, "payload": dict(entry["payload"])} for entry in window]

    def records_since(self, game_id: str, since: int) -> list[dict[str, Any]]:
        with self._lock:
            log = self._records.get(game_id, [])
            # A binary search for the first row past `since`, then a slice of
            # the tail - the in-memory twin of postgres's `WHERE seq >
            # :since` served by the `(game_id, seq)` index, and bounded for
            # the same reason. `mise run test` runs against this
            # implementation, so the cheap path has to be the one the tests
            # actually exercise. `bisect` rather than `log[since:]` because
            # the arithmetic shortcut would silently return the wrong window
            # the day `seq` stops being this list's own 1-based index; the
            # sortedness it does rely on is `append`-order, which
            # `_append_record_locked` guarantees.
            tail = log[bisect_right(log, since, key=lambda row: row["seq"]) :]
            return [{**entry, "payload": dict(entry["payload"])} for entry in tail]

    def live_position(self, game_id: str) -> object:
        with self._lock:
            game = self._games.get(game_id)
        if game is None:
            return None
        turn, priority = game.turn, game.priority
        return (
            turn and (turn.turn_number, turn.turns_taken, turn.step.value, turn.active_index),
            priority and priority.holder_index,
        )

    def record_heads(self, game_id: str, since: int) -> list[dict[str, Any]]:
        with self._lock:
            log = self._records.get(game_id, [])
            return [
                {
                    "seq": row["seq"],
                    "payload": {
                        key: value
                        for key in ("action", "detail")
                        if (value := row["payload"].get(key)) is not None
                    },
                }
                for row in log[bisect_right(log, since, key=lambda row: row["seq"]) :]
            ]

    def records_of_action(self, action: str) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {"game_id": game_id, "seq": row["seq"], "detail": row["payload"].get("detail")}
                for game_id, log in self._records.items()
                for row in log
                if row["payload"].get("action") == action
            ]

    def max_record_seq(self, game_id: str) -> int:
        with self._lock:
            log = self._records.get(game_id, [])
            return int(log[-1]["seq"]) if log else 0

    def put_record_state(self, game_id: str, seq: int, game: Game) -> None:
        blob = encode_record_state(game)
        with self._lock:
            self._record_states.setdefault(game_id, {})[seq] = blob

    def record_state_seqs(self, game_id: str) -> list[int]:
        with self._lock:
            return sorted(self._record_states.get(game_id, {}))

    def record_state(self, game_id: str, seq: int) -> Game | None:
        with self._lock:
            blob = self._record_states.get(game_id, {}).get(seq)
        if blob is None:
            return None
        return decode_record_state(game_id, blob)

    def record_states_for_seqs(
        self, game_id: str, seqs: Iterable[int]
    ) -> Iterator[tuple[int, Game]]:
        wanted = set(seqs)
        if not wanted:
            return
        with self._lock:
            blobs = sorted(
                (seq, blob)
                for seq, blob in self._record_states.get(game_id, {}).items()
                if seq in wanted
            )
        for seq, blob in blobs:
            try:
                decoded = [(seq, decode_record_state(game_id, blob))]
            except GameUnloadable:
                continue
            # Popped, never bound: a local would keep this state alive in
            # the suspended frame until the next one is asked for.
            yield decoded.pop()

    def ids(self) -> list[str]:
        with self._lock:
            return list(self._games)

    def ids_since(self, since: str | None) -> list[str]:
        with self._lock:
            # `delete` pops `_created_at`; the archived row keeps the stamp.
            created = {gid: ended.created_at for gid, ended in self._archived.items()}
            created.update(self._created_at)
            matching = [
                game_id
                for game_id in set(self._games) | set(self._archived)
                if since is None or ((stamp := created.get(game_id)) is not None and stamp >= since)
            ]
            return sorted(matching, key=lambda game_id: created.get(game_id) or "")

    # -- matches ------------------------------------------------------------

    def create_match(
        self,
        *,
        owner_user_id: str | None,
        best_of: int,
        seats: list[MatchSeat],
        status: str,
        options: Mapping[str, Any] | None = None,
    ) -> Match:
        now = datetime.now(UTC)
        match = Match(
            id=uuid4().hex,
            owner_user_id=owner_user_id,
            best_of=best_of,
            seats=copy.deepcopy(list(seats)),
            status=status,
            options=copy.deepcopy(dict(options or {})),
            created_at=now,
            updated_at=now,
        )
        with self._lock:
            self._matches[match.id] = match
        return copy.deepcopy(match)

    def get_match(self, match_id: str) -> Match | None:
        with self._lock:
            return copy.deepcopy(self._matches.get(match_id))

    def list_matches(self, owner_user_id: str | None, limit: int | None = None) -> list[Match]:
        with self._lock:
            found = [m for m in self._matches.values() if m.owner_user_id == owner_user_id]
            found.sort(key=lambda m: m.created_at, reverse=True)
            return copy.deepcopy(found[:limit])

    def update_match(self, match_id: str, **changes: Any) -> Match | None:
        check_fields(changes, MATCH_FIELDS)
        with self._lock:
            match = self._matches.get(match_id)
            if match is None:
                return None
            match = replace(match, **copy.deepcopy(changes), updated_at=datetime.now(UTC))
            self._matches[match_id] = match
            return copy.deepcopy(match)

    def matches_holding_places(self) -> list[Match]:
        with self._lock:
            return copy.deepcopy([m for m in self._matches.values() if m.held_pool is not None])

    def put_match_sideboarding(
        self, match_id: str, game_number: int, player: str, **changes: Any
    ) -> None:
        check_fields(changes, SIDEBOARDING_FIELDS)
        key = (match_id, game_number, player)
        now = datetime.now(UTC)
        with self._lock:
            entry = self._match_sideboardings.get(key) or MatchSideboarding(*key, now)
            self._match_sideboardings[key] = replace(entry, **changes, updated_at=now)

    def match_sideboardings(self, match_id: str) -> list[MatchSideboarding]:
        with self._lock:
            return [
                entry
                for key, entry in sorted(self._match_sideboardings.items())
                if key[0] == match_id
            ]

    def set_game_match(self, game_id: str, match_id: str, game_number: int) -> bool:
        slot = (match_id, game_number)
        with self._lock:
            if game_id not in self._games:
                return False
            if any(held == slot and gid != game_id for gid, held in self._game_matches.items()):
                return False
            self._game_matches[game_id] = slot
            return True

    def game_match(self, game_id: str) -> tuple[str, int] | None:
        with self._lock:
            return self._game_matches.get(game_id)

    def match_games(self, match_id: str) -> list[tuple[int, str]]:
        with self._lock:
            return sorted(
                (number, game_id)
                for game_id, (held, number) in self._game_matches.items()
                if held == match_id
            )

    def register_seat_decks(self, game_id: str, decks: Mapping[str, SeatDeck]) -> None:
        with self._lock:
            if game_id in self._games:
                self._seat_decks[game_id] = dict(decks)

    def seat_decks(self, game_id: str) -> dict[str, SeatDeck]:
        with self._lock:
            return dict(self._seat_decks.get(game_id, {}))

    # -- own decks, per login -----------------------------------------------

    def create_user_deck(self, sub: str, *, name: str, text: str, fingerprint: str) -> UserDeck:
        now = datetime.now(UTC)
        deck = UserDeck(uuid4().hex, sub, name, text, fingerprint, now, now)
        with self._lock:
            self._user_decks[deck.id] = deck
        return deck

    def _user_deck_locked(self, sub: str, deck_id: str) -> UserDeck | None:
        deck = self._user_decks.get(deck_id)
        if deck is None or deck.sub != sub or deck.deleted_at is not None:
            return None
        return deck

    def get_user_deck(self, sub: str, deck_id: str) -> UserDeck | None:
        with self._lock:
            return self._user_deck_locked(sub, deck_id)

    def list_user_decks(self, sub: str) -> list[UserDeck]:
        with self._lock:
            found = [d for d in self._user_decks.values() if d.sub == sub and d.deleted_at is None]
        return sorted(found, key=lambda d: d.created_at)

    def update_user_deck(
        self,
        sub: str,
        deck_id: str,
        *,
        name: str,
        text: str,
        fingerprint: str,
        expected_updated_at: datetime | None = None,
    ) -> UserDeck | None:
        with self._lock:
            deck = self._user_deck_locked(sub, deck_id)
            if deck is None or expected_updated_at not in (None, deck.updated_at):
                return None
            deck = replace(
                deck, name=name, text=text, fingerprint=fingerprint, updated_at=datetime.now(UTC)
            )
            self._user_decks[deck_id] = deck
            return deck

    def delete_user_deck(self, sub: str, deck_id: str) -> bool:
        with self._lock:
            deck = self._user_deck_locked(sub, deck_id)
            if deck is None:
                return False
            self._user_decks[deck_id] = replace(deck, deleted_at=datetime.now(UTC))
            return True

    # -- game results -------------------------------------------------------

    def add_game_result(self, result: GameResult) -> bool:
        with self._lock:
            kept = self._game_results.get(result.game_id)
            if kept is not None and (result.abandoned or not kept.abandoned):
                return False
            self._game_results[result.game_id] = result
            return True

    def list_game_results(
        self, owner_user_id: str | None, limit: int | None = None
    ) -> list[GameResult]:
        with self._lock:
            found = [r for r in self._game_results.values() if r.owner_user_id == owner_user_id]
        return sorted(found, key=lambda r: r.finished_at, reverse=True)[:limit]

    def match_game_results(self, match_id: str) -> list[GameResult]:
        with self._lock:
            found = [r for r in self._game_results.values() if r.match_id == match_id]
        return sorted(found, key=lambda r: r.game_number or 0)

    def game_ids_without_result(self) -> list[str]:
        with self._lock:
            lobby = set(self._ui_games) | self._archived_ui
            return sorted(lobby - set(self._game_results))

    def result_facts(self, game_id: str) -> ResultFacts | None:
        with self._lock:
            ended = self._archived.get(game_id)
            game = ended.game if ended else self._games.get(game_id)
            if game is None:
                return None
            rows = self._records.get(game_id, [])
            details = {
                row["payload"].get("action"): (row["payload"].get("detail") or {}, row)
                for row in rows
            }
            over = details.get("game_over")
            match_id, number = self._game_matches.get(game_id, (None, None))
            created = ended.created_at if ended else self._created_at.get(game_id)
            return ResultFacts(
                owner_user_id=ended.owner_user_id if ended else self._owner_user_id.get(game_id),
                lobby=game_id in self._ui_games or game_id in self._archived_ui,
                players=[player.username for player in game.players],
                ai_players=frozenset(
                    ended.ai_players if ended else self._ai_players.get(game_id, ())
                ),
                decklists=dict(ended.decklists if ended else self._decklists.get(game_id, {})),
                seat_decks=dict(self._seat_decks.get(game_id, {})),
                agent_settings=dict(
                    (self._ended_agent_settings if ended else self._agent_settings).get(game_id, {})
                ),
                created_at=_when(created),
                archived_at=_when(ended.deleted_at) if ended else None,
                winner=game.winner,
                drawn=game.drawn,
                turns=game.turn.turn_number if game.turn else 0,
                ended_at=_when(over[1]["created_at"]) if over else None,
                first_player=details.get("create_game", ({}, None))[0].get("first_player"),
                login_player=details.get("create_game", ({}, None))[0].get("login_player"),
                last_row_at=_when(rows[-1]["created_at"]) if rows else None,
                match_id=match_id,
                game_number=number,
                buddies=details.get("create_game", ({}, None))[0].get("buddies"),
            )

    # -- game events --------------------------------------------------------

    def events_since(self, game_id: str, after: int, limit: int | None = None) -> list[GameEvent]:
        with self._lock:
            found = [e for e in self._events.get(game_id, []) if e.number > after]
            return copy.deepcopy(found[:limit])

    def max_event_number(self, game_id: str) -> int:
        with self._lock:
            return len(self._events.get(game_id, []))

    # -- seat runs ----------------------------------------------------------

    def get_seat_run(self, game_id: str, player: str) -> SeatRun | None:
        with self._lock:
            return copy.deepcopy(self._seat_runs.get((game_id, player)))

    def update_seat_run(self, game_id: str, player: str, **changes: Any) -> SeatRun:
        check_fields(changes, SEAT_RUN_FIELDS)
        now = datetime.now(UTC)
        with self._lock:
            row = self._seat_runs.get((game_id, player)) or SeatRun(game_id, player, now)
            row = replace(row, **copy.deepcopy(changes), updated_at=now)
            self._seat_runs[(game_id, player)] = row
            return copy.deepcopy(row)

    def running_seat_runs(self) -> list[SeatRun]:
        with self._lock:
            return copy.deepcopy(
                [
                    row
                    for (game_id, _), row in sorted(self._seat_runs.items())
                    if row.run is not None and game_id in self._games
                ]
            )
