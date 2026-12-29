"""Passing on the server: one seat's stops, yields and runs, stored in `seat_runs` and
acted on by one thread. A seat is on the server's rules once it has a row whose `run` is
set; a restart picks those rows up (`running_seat_runs`).

Every command of a game and every step taken here hold `driver.lock(game_id)`, taken
before the game's own lock. So the board a step decides on is the board it passes, and a
client's pass can never fall between the two.
"""

from __future__ import annotations

import contextlib
import functools
import logging
import threading
from collections.abc import Callable, Iterator
from dataclasses import asdict
from typing import Any

from magic_cards_model.models import Game, Zone

from . import baseline_seat, commands, engine_api, player_control, records, seat_rules
from .board_scope import read_on_one_board
from .play_records import SeatRun
from .repository import GameUnloadable
from .schemas import (
    AttackRequest,
    DecideForcedRequest,
    DecideRequest,
    DeclareBlockersRequest,
    PassPriorityRequest,
)
from .seatkit import decision_is_mine, holds_priority
from .serialize import _stack_view, state_view
from .store import store

logger = logging.getLogger("mcm.seat_runs")

#: One run passing this often is going nowhere.
MAX_PASSES = 500
SWEEP_SECONDS = 1.0

#: Says nothing of the seat's settings: the ledger is read by both seats.
REASONING = "passed by the server for this seat"

_STACK_ACTIONS = frozenset(
    {"cast", "activate_ability", "crew", "station", "equip", "cycle", "level_up", "reconfigure"}
)


def fresh_state() -> dict[str, Any]:
    return {
        "goal": None,
        "owed": [],
        "keep_next": None,
        "held": None,
        "stopped_because": None,
        "judged": None,
    }


def columns_of(row: SeatRun) -> dict[str, Any]:
    data = asdict(row)
    for key in ("game_id", "player", "updated_at", "run"):
        data.pop(key)
    return data


def light_view(game: Game, game_id: str, player: str) -> dict[str, Any]:
    """The fields `seat_rules` reads, without the cost of a whole board view."""
    paused = store.paused_command(game_id)
    turn = game.turn
    pending = None
    if paused is not None:
        decision = paused[2].decision
        pending = {"player": decision.player, "kind": decision.kind.value}
    deciders = player_control.controllers(game)
    return {
        "you": player,
        "winner": game.winner,
        "drawn": game.drawn,
        "pending_decision": pending,
        "priority_holder": game.priority.holder if game.priority is not None else None,
        "active_player": turn.players[turn.active_index] if turn is not None else None,
        "turn_number": turn.turn_number if turn is not None else None,
        "turns_taken": turn.turns_taken if turn is not None else None,
        "step": turn.step.value if turn is not None else None,
        "first_strike_damage_step": game.is_first_strike_damage_step,
        "players": [
            {"username": p.username, "decisions_made_by": deciders.get(p.username)}
            for p in game.players
        ],
        "stack": read_on_one_board(lambda: _stack_view(game, game, {}), game),
        "battlefield": [
            {"id": str(card.id), "controller": card.controller}
            for card in game.shared_zones.get(Zone.BATTLEFIELD, [])
        ],
        "combat": {"attacks": [{"defender": str(a.defender)} for a in game.combat.attacks]},
    }


def signature_of(state: dict[str, Any]) -> list[Any]:
    return [
        *seat_rules.turn_of(state),
        seat_rules.position(state),
        state["priority_holder"],
        [obj["id"] for obj in state["stack"]],
    ]


def _stored_judgement(run: dict[str, Any]) -> tuple[Any, set[str], set[str]]:
    """What the last process judged; its count of commands starts over at 0."""
    if not run.get("judged"):
        return None, set(), set()
    signature, last, seen = run["judged"]
    return (0, signature), set(last), set(seen)


class Driver:
    """The process's one passer. `drain` does everything there is to do; in production a
    thread calls it (`start`)."""

    def __init__(self) -> None:
        self._locks: dict[str, threading.RLock] = {}
        self._guard = threading.Lock()
        self._watched: dict[tuple[str, str], int] = {}
        self._dirty: set[tuple[str, str]] = set()
        #: Per seat, for idle passes: the board last judged, its stack, and the stack
        #: that counted as already seen there.
        self._seen: dict[tuple[str, str], tuple[Any, set[str], set[str]]] = {}
        #: Per seat, the question it last tried to answer: one try, so that a refusal
        #: (a row in the ledger, which wakes us) cannot repeat for ever.
        self._tried: dict[tuple[str, str], int] = {}
        self._commits: dict[str, int] = {}
        self._wake = threading.Event()
        self._stopping = threading.Event()
        self._thread: threading.Thread | None = None
        self._lifecycle = threading.Lock()
        self._internal = threading.local()

    def lock(self, game_id: str) -> threading.RLock:
        with self._guard:
            return self._locks.setdefault(game_id, threading.RLock())

    def watch(self, game_id: str, player: str) -> None:
        with self._guard:
            self._watched.setdefault((game_id, player), -1)
            self._dirty.add((game_id, player))
        self._wake.set()

    def _unwatch(self, key: tuple[str, str]) -> None:
        with self._guard:
            self._watched.pop(key, None)
            self._dirty.discard(key)
            self._seen.pop(key, None)

    def rejudge(self, key: tuple[str, str]) -> None:
        """Look at the board again for an idle pass: a yield was just added."""
        with self._guard:
            _, last, seen = self._seen.get(key, (None, set(), set()))
            self._seen[key] = (None, last, seen)

    def retry(self, key: tuple[str, str]) -> None:
        """Answer the standing question again: the seat's stored answers changed."""
        self._tried.pop(key, None)

    def load(self) -> None:
        for row in store.running_seat_runs():
            self.watch(row.game_id, row.player)

    def start(self) -> None:
        with self._lifecycle:
            self._stopping.clear()
            self.load()
            self._thread = threading.Thread(target=self._loop, name="seat-runs", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        with self._lifecycle:
            self._stopping.set()
            self._wake.set()
            if self._thread is not None:
                self._thread.join(timeout=5)
                self._thread = None

    def _loop(self) -> None:
        while not self._stopping.is_set():
            self._wake.wait(SWEEP_SECONDS)
            self._wake.clear()
            try:
                self._sweep()
                self.drain()
            except Exception:  # noqa: BLE001 - one bad game must not end passing for all
                logger.exception("seat runs: a round failed")

    def _sweep(self) -> None:
        """What moved without telling us (pregame, admin edits)."""
        with self._guard:
            watched = list(self._watched.items())
        for key, seq in watched:
            if store.max_record_seq(key[0]) != seq:
                with self._guard:
                    self._dirty.add(key)

    def drain(self, limit: int = 2000) -> None:
        for _ in range(limit):
            with self._guard:
                if not self._dirty:
                    return
                key = self._dirty.pop()
            try:
                self.step(*key)
            except Exception:  # noqa: BLE001
                logger.exception("seat run of game %s failed", key[0])
                with contextlib.suppress(Exception):
                    self._end(key, "the server could not pass")

    # -- commands -----------------------------------------------------------

    def active_row(self, game_id: str, player: str) -> SeatRun | None:
        row = store.get_seat_run(game_id, player)
        return row if row is not None and row.run is not None else None

    def check_client_pass(self, game_id: str, request: Any) -> None:
        """Refuse a client's pass that could be the second one for the same priority."""
        if getattr(self._internal, "passing", False):
            return
        # Asked again under the lock: the route's own check ran before it.
        records.require_current_board(
            game_id,
            "pass_priority",
            request.expected_seq,
            player=request.player,
            reasoning=request.reasoning,
        )
        game = store.get(game_id)
        if game is None:
            return
        row = self.active_row(game_id, player_control.decider(game, request.player))
        if row is None:
            return
        if row.run["goal"] is not None or row.run["owed"]:
            raise ValueError("the server is passing for you: stop its run first")
        if request.expected_seq is None:
            raise ValueError(
                "the server passes for this seat: a pass of your own needs the board "
                "number it was pressed on (expected_seq)"
            )

    def woken(self, game_id: str) -> None:
        with self._guard:
            self._dirty.update(key for key in self._watched if key[0] == game_id)
        self._wake.set()

    def drop_keep_next(self, game_id: str, player: str) -> None:
        """The one cast `keep_next` was for is not going to happen."""
        row = self.active_row(game_id, player)
        if row is not None and row.run["keep_next"] is not None:
            store.update_seat_run(game_id, player, run={**row.run, "keep_next": None})

    def acted(self, game_id: str, player: str | None, game: Game) -> None:
        """A seat's own command, other than a pass, ends its run (Magic Online)."""
        if player is None:
            return
        seat = player_control.decider(game, player)
        row = self.active_row(game_id, seat)
        if row is not None and row.run["goal"] is not None:
            run = {**row.run, "goal": None, "stopped_because": "you took an action"}
            store.update_seat_run(game_id, seat, run=run)

    def forget(self, game_id: str) -> None:
        """Drop what is kept in memory for a game nothing can change any more."""
        with self._guard:
            self._locks.pop(game_id, None)
            self._commits.pop(game_id, None)
            for kept in (self._seen, self._tried):
                for key in [key for key in kept if key[0] == game_id]:
                    del kept[key]

    def committed(
        self, game_id: str, kind: str, player: str | None, before: Game | None, after: Game
    ) -> None:
        """A command changed the board. A stack action of a seat that does not keep
        priority owes one pass."""
        # Not for an ability: a mistaken mana tap must not get the board passed away
        # before it is undone, and any other ability shows on the stack.
        if kind != "activate_ability":
            self._commits[game_id] = self._commits.get(game_id, 0) + 1
        if kind in _STACK_ACTIONS and player is not None and before is not None:
            seat = player_control.decider(after, player)
            row = self.active_row(game_id, seat)
            old = {str(obj.id) for obj in before.stack}
            new = [str(obj.id) for obj in after.stack if str(obj.id) not in old]
            if row is not None and new:
                keep = row.run["keep_next"]
                keep = row.keep_priority if keep is None else keep
                store.update_seat_run(
                    game_id,
                    seat,
                    run={**row.run, "keep_next": None, "owed": [] if keep else new},
                )
        self.woken(game_id)
        if after.is_over:
            self.forget(game_id)

    # -- one step -----------------------------------------------------------

    def _end(self, key: tuple[str, str], reason: str) -> None:
        with self.lock(key[0]):
            row = self.active_row(*key)
            if row is not None:
                store.update_seat_run(
                    *key, run={**row.run, "goal": None, "owed": [], "stopped_because": reason}
                )

    def step(self, game_id: str, player: str) -> None:
        """Decide on the board as it stands, and do at most one thing."""
        key = (game_id, player)
        with self.lock(game_id):
            row = self.active_row(game_id, player)
            try:
                game = store.get(game_id)
            except GameUnloadable:
                game = None
            if row is None or game is None:
                self._unwatch(key)
                return
            seq = store.max_record_seq(game_id)
            with self._guard:
                if key in self._watched:
                    self._watched[key] = seq
            names = [p.username for p in game.players]
            if game.is_over or player not in names or player in store.ai_players(game_id):
                store.update_seat_run(game_id, player, run=None)
                self._unwatch(key)
                if game.is_over:
                    self.forget(game_id)
                return
            if game.turn is None:
                return
            self._act(key, row, game)

    def _uid(self, game_id: str, player: str) -> str | None:
        return next((uid for uid, name in store.seat_uids(game_id).items() if name == player), None)

    def _act(self, key: tuple[str, str], row: SeatRun, game: Game) -> None:
        game_id, player = key
        state = light_view(game, game_id, player)
        run = {**row.run}
        one_time = [
            stop if "object_id" in stop else seat_rules.mark_left(stop, state)
            for stop in row.one_time_stops
        ]
        if run["goal"] is not None:
            run["goal"] = seat_rules.mark_left(run["goal"], state)
        one_time = seat_rules.drop_missed(one_time, state, run["goal"])
        columns = columns_of(row)
        if run["held"] != signature_of(state):
            run["held"] = None

        def save(**changes: Any) -> None:
            run.update(changes)
            if run != row.run or one_time != row.one_time_stops:
                store.update_seat_run(game_id, player, run=run, one_time_stops=one_time)

        def halt(reason: str) -> None:
            fired = seat_rules.fired_stop(state, one_time)
            if fired is not None and not state["pending_decision"]:
                one_time.pop(fired)
            save(goal=None, owed=[], stopped_because=reason, held=signature_of(state))

        pending = state["pending_decision"]
        if pending is not None:
            if not decision_is_mine(pending, state, player):
                save()
            elif not self._answer(key, row, pending):
                if run["goal"] is not None:
                    halt("a decision is pending")
                else:
                    save()
            return
        if not holds_priority(state, player):
            save()
            return

        holder = state["priority_holder"]
        on_stack = [obj["id"] for obj in state["stack"]]
        fired = seat_rules.fired_stop(state, one_time)
        # A one-time stop beats the pass a cast owes.
        if run["owed"] and fired is not None:
            halt(seat_rules.stop_message(one_time[fired], state))
            return
        if run["owed"]:
            owed, run["owed"] = run["owed"], []
            if set(owed) & set(on_stack):
                save()
                self._pass(key, holder)
                return

        stops = columns["stops"]
        idle: bool | None = None

        def nothing_to_do() -> bool:
            nonlocal idle
            if idle is None:
                idle = self._only_pass(game_id, holder, player)
            return idle

        goal = run["goal"]
        if goal is not None:
            judged = columns
            if stops.get("skip_idle_stops") and nothing_to_do():
                # our own stops of our next turn are not skipped, or it would be played away
                mine = stops["mine"] if seat_rules.own_new_turn(state, goal) else []
                judged = {**columns, "stops": {**stops, "mine": mine, "theirs": []}}
            reason = seat_rules.stop_reason(state, goal, judged, one_time)
            if reason is None and goal["passes"] >= MAX_PASSES:
                reason = "too many passes without reaching a stop"
            if reason is not None:
                halt(reason)
                return
            save(goal={**goal, "passes": goal["passes"] + 1})
            if not self._pass(key, holder):
                halt("the pass was refused")
                return
            # What arrived during this pass stays unknown, so it can end the run.
            run["goal"] = {**run["goal"], "known": on_stack}
            store.update_seat_run(game_id, player, run=run)
            return

        signature = signature_of(state)
        if run["held"] == signature:
            save()
            return
        if fired is not None:
            halt(seat_rules.stop_message(one_time[fired], state))
            return
        judged_on, last, seen = self._seen.get(key) or _stored_judgement(run)
        board = (self._commits.get(game_id, 0), signature)
        if judged_on == board:
            save()
            return
        # Another look at the same stack judges it as the first did: our own object
        # does not become an old one by being looked at again.
        if set(on_stack) != last:
            seen = last
        self._seen[key] = (board, set(on_stack), seen)
        # Kept with the row, so a restart does not look at the same board as a new one.
        run["judged"] = [signature, on_stack, sorted(seen)]
        top = state["stack"][0] if state["stack"] else None
        yielded = top is not None and seat_rules.is_yielded(top, columns["yields"])
        save()
        passable = yielded or (
            stops.get("auto_pass_nothing", True)
            and seat_rules.idle_window(state, seen, own_main_too=bool(stops.get("skip_idle_stops")))
            and nothing_to_do()
        )
        if passable and not self._pass(key, holder):
            save(held=signature)

    def _only_pass(self, game_id: str, holder: str, player: str) -> bool:
        from .app import get_legal_actions

        answer = get_legal_actions(game_id, holder, uid=self._uid(game_id, player))
        return seat_rules.only_pass_legal(answer.get("actions"))

    @contextlib.contextmanager
    def _as_server(self) -> Iterator[None]:
        self._internal.passing = True
        try:
            yield
        finally:
            self._internal.passing = False

    def _pass(self, key: tuple[str, str], holder: str) -> bool:
        from .app import action_pass_priority

        game_id, player = key
        with self._as_server():
            try:
                result = action_pass_priority(
                    game_id,
                    PassPriorityRequest(player=holder, reasoning=REASONING),
                    uid=self._uid(game_id, player),
                )
            except (commands.GameOverError, commands.DecisionInProgressError):
                return False
        return result.get("allowed") is not False

    def _answer(self, key: tuple[str, str], row: SeatRun, pending: dict[str, Any]) -> bool:
        """Give the answers the server gives: always-yes, always-no and identical
        triggers at any time; during a run also the ones the old page gives by itself (a
        declaration with nothing to declare or not asked for, a forced decision)."""
        from .app import action_attack, action_declare_blockers, decide, decide_forced

        game_id, player = key
        uid = self._uid(game_id, player)
        asked = store.paused_command(game_id)[2].decision
        kind, decider = pending["kind"], pending["player"]
        generation = store.pause_generation(game_id)
        if self._tried.get(key) == generation:
            return False
        running = row.run["goal"] is not None
        body: dict[str, Any] = {}
        if kind in ("declare_attackers", "declare_blockers"):
            if not running:
                return False
            attack = kind == "declare_attackers"
            candidates = (
                baseline_seat.attack_candidates if attack else baseline_seat.block_candidates
            )
            asked = row.stops.get("at_own_attack" if attack else "ask_blockers", True)
            if asked and candidates(state_view(store.get(game_id), game_id), decider):
                return False
            self._tried[key] = generation
            with self._as_server():
                if attack:
                    result = action_attack(
                        game_id, AttackRequest(attackers=[], reasoning=REASONING), uid=uid
                    )
                else:
                    result = action_declare_blockers(
                        game_id,
                        DeclareBlockersRequest(player=decider, blocks=[], reasoning=REASONING),
                        uid=uid,
                    )
            return result.get("allowed") is not False
        if kind == "may":
            game = store.get(game_id)
            stack = light_view(game, game_id, player)["stack"]
            text = stack[0].get("text") if stack else None
            accept = seat_rules.auto_answer(row.auto_answers, asked.source, text, asked.prompt)
            if accept is not None:
                body["accept"] = accept
        elif kind == "order_triggers" and row.order_identical_triggers:
            if len({(a.source_name, a.text) for a in asked.abilities}) == 1:
                body["order"] = [str(a.id) for a in asked.abilities]
        if not body and not (running and row.stops.get("auto_forced", True)):
            return False
        self._tried[key] = generation
        if not body:
            with self._as_server():
                result = decide_forced(
                    game_id,
                    DecideForcedRequest(player=decider, generation=generation),
                    uid=uid,
                )
            return bool(result.get("forced")) and result.get("accepted") is not False
        with self._as_server():
            result = decide(
                game_id,
                DecideRequest(player=decider, generation=generation, reasoning=REASONING, **body),
                uid=uid,
            )
        return result.get("accepted") is not False


driver = Driver()


def _allowed(outcome: Any) -> bool:
    return not isinstance(outcome, engine_api.Outcome) or outcome.allowed


def guarded_command(run: Callable[..., Any]) -> Callable[..., Any]:
    """`app._run_command` under the game's passing lock."""

    @functools.wraps(run)
    def wrapper(game_id: str, kind: str, request: Any, **kwargs: Any) -> Any:
        player = getattr(request, "player", None)
        with driver.lock(game_id):
            if kind == "pass_priority":
                driver.check_client_pass(game_id, request)
            if getattr(request, "dry_run", False):
                return run(game_id, kind, request, **kwargs)

            def refused(game: Game | None) -> None:
                if game is not None and player is not None and kind in _STACK_ACTIONS:
                    driver.drop_keep_next(game_id, player_control.decider(game, player))
                if game is not None and kind != "pass_priority":
                    driver.acted(game_id, player, game)
                driver.woken(game_id)

            try:
                outcome = run(game_id, kind, request, **kwargs)
            except Exception:
                refused(store.get(game_id))
                raise
            result, before = outcome[0], outcome[1]
            completed = result.status is commands.RunStatus.COMPLETED
            # A refusal changed nothing, so it must never lead to a pass.
            if completed and not _allowed(result.outcome):
                refused(before)
                return outcome
            if completed:
                driver.committed(game_id, kind, player, before, result.game)
            else:
                driver.woken(game_id)
            if kind != "pass_priority":
                driver.acted(game_id, player, before)
            return outcome

    return wrapper


def guarded_resume(resume: Callable[..., Any]) -> Callable[..., Any]:
    """`app._resume` under the game's passing lock."""

    @functools.wraps(resume)
    def wrapper(game_id: str, command: Any, *args: Any, **kwargs: Any) -> Any:
        with driver.lock(game_id):
            before = store.get(game_id)
            outcome = resume(game_id, command, *args, **kwargs)
            result = outcome[0]
            if result.status is not commands.RunStatus.COMPLETED:
                driver.woken(game_id)
            elif _allowed(result.outcome):
                player = command.payload.get("player")
                driver.committed(game_id, command.kind, player, before, result.game)
            return outcome

    return wrapper


def lifespan(inner: Callable[[Any], Any]) -> Callable[[Any], Any]:
    @contextlib.asynccontextmanager
    async def run(app: Any) -> Any:
        driver.start()
        try:
            async with inner(app) as state:
                yield state
        finally:
            driver.stop()

    return run
