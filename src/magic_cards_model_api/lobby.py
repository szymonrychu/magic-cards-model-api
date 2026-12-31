"""Ending a game is a fresh start, for the game and the seat.

Games the lobby boots live side by side, up to `MAX_LIVE_GAMES`
(`decks_api.max_live_games`) - starting a new one from the lobby never touches
another. **End game** (`DELETE /api/lobby/games/{id}`,
`decks_api.end_lobby_game`) is the only reset the lobby has, and it is
explicit: a human picks a game in the lobby and ends it, rather than starting
a new one silently ending an old one.

`reset_game` covers, per game:

- the watcher thread, asked to stop (`ai_pregame.stop`) so nothing can make a
  pregame move in a game nobody is at,
- every AI seat, released (`ai_seat.registry.release`): its session is
  stopped, so no stale status can be polled out of it,
- every **buddy** (`repository.Advisor`, B5), released the same way and in
  the same pass,
- the game itself, deleted from the store, which is what takes the old seat
  uids and the old admin key out of existence.

**And it is written down.** Every reset records `game_reset` in the ended
game's own audit log, naming what it covered, before the game is deleted - so
a transcript ends with the reset rather than trailing off.

**Two routes end a game, and both come through here.** End game is the
lobby's; `DELETE /api/games/{id}` (`app.delete_game`) is the other, and it
deletes *any* game rather than only a lobby-booted one. It used to record the
deletion and drop the game and nothing else, which left every one of the
bullets above undone: the watcher polling, the seat still playing, the
registry still answering for uids of a game that no longer existed. So it
delegates here too, and the `action` argument is how the ended game's own
transcript still says which of the two routes ended it.

**A game that ends on its own retires itself, through `retire_game`** - run
from `app._record_game_over` the moment a committed command leaves
`Game.is_over` true (a concession, CR 104.3a; a lethal-damage sweep; a draw).
Retiring stops the pregame watcher and starts the after-game Sessions, and
releases nothing: the seat monitor stops the sessions of a finished game on its
own (`session_seats`), and `release_overdue`, armed here on a daemon timer, is
the bounded backstop (`POSTGAME_RELEASE_SECONDS`). The game is not deleted: a
finished game is still there to read, still refuses every action, and still has
a review; an ended one is gone.

Nothing here resets a game nobody asked about. `store.register_ui_game` is set
by `POST /api/lobby/games` alone; a game booted by `serve.py --match` or by
`POST /api/games` is somebody else's, and both routes reach this function only
for the one game id their caller named and proved a credential for.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

from . import ai_pregame, ai_seat, audit, match_ai, results, session_seats
from .repository import RECENT_RECORDS_WINDOW, GameUnloadable
from .store import known_players, store
from .visibility import SIM_OWNER

DEFAULT_REASON = "ended from the lobby"
DEFAULT_ACTION = "game_reset"

#: What `retire_game` records itself under, and why. A separate name from
#: `game_reset`/`delete_game` on purpose: those three words all mean "a human
#: took this game away", and this one means "the game itself finished", which
#: is a different fact about a different ledger position.
#: `scripts/eval_report.py` lists it beside them.
RETIRE_ACTION = "game_retired"
RETIRE_REASON = "the game is over"

#: How recently a game must have ended for `resume_after_game` to send again.
_RESEND_SECONDS = 1800.0

POSTGAME_RELEASE_SECONDS = 7900.0
"""How long after a game ended on its own `release_overdue` hard-releases whatever is still
held for its uids."""

#: The wall clock `resume_after_game` measures that on, against the `game_over`
#: row's own `ts`. A module attribute so a test can move it.
clock: Callable[[], float] = time.time


#: game_id -> the daemon timer `retire_game` armed for `release_overdue`.
_release_timers: dict[str, threading.Timer] = {}
#: Games whose backstop has already run in this process.
_released_overdue: set[str] = set()
_timers_lock = threading.Lock()


def _release_runners(game_id: str) -> dict[str, Any]:
    """Let go of every live thing this api holds *beside* `game_id`'s board -
    the pregame watcher thread, whatever the registry holds for each seat uid,
    and the same for each buddy - and report what was covered.

    Nothing here reads the board, which is what makes it work unchanged on a
    game this build cannot decode.
    """
    seats = store.seat_uids(game_id)  # uid -> username
    advisors = store.advisor_uids(game_id)  # uid -> repository.Advisor

    watcher_stopped = ai_pregame.stop(game_id)
    # Every uid is released, not only the ones flagged `ai: true`: the flag
    # says what the lobby *meant* a seat to be, and the registry is what
    # actually holds a session. A uid it knows nothing about releases to
    # nothing, cheaply, so covering the human's seat too costs nothing and
    # leaves no uid behind.
    released = [
        entry | {"player": name}
        for uid, name in seats.items()
        if (entry := ai_seat.registry.release(uid))["mechanism"] is not None
    ]
    # The buddies, in the same pass and through the same registry call. Same
    # reasoning as the seats above: the advisor map is what actually holds
    # the credential. `role` is stamped on the advisor entries alone: a seat
    # entry stays byte-identical to what it always was, and absence means
    # seat.
    released += [
        entry | {"player": advisor.player, "role": ai_seat.ROLE_ADVISOR}
        for uid, advisor in advisors.items()
        if (entry := ai_seat.registry.release(uid))["mechanism"] is not None
    ]
    return {
        "seats_invalidated": len(seats),
        "advisors_invalidated": len(advisors),
        "watcher_stopped": watcher_stopped,
        "ai_seats_released": released,
    }


def retire_game(game_id: str) -> dict[str, Any]:
    """The game ended on its own: stop its pregame watcher, start its after-game Sessions, and
    leave the game and its uids where they are. When a uid holds a session, `release_overdue`
    is armed as the bounded backstop. Recorded as `game_retired` when a watcher was still
    running."""
    watcher_stopped = ai_pregame.stop(game_id)
    _start_after_game(game_id)
    covered: dict[str, Any] = {
        "seats_invalidated": 0,
        "advisors_invalidated": 0,
        "watcher_stopped": watcher_stopped,
        "ai_seats_released": [],
    }
    if any(
        ai_seat.registry.mechanism(uid)
        for uid in (*store.seat_uids(game_id), *store.advisor_uids(game_id))
    ):
        _arm_release_timer(game_id)
    if watcher_stopped:
        note = f"{RETIRE_REASON}: pregame watcher stopped"
        audit.record(game_id, RETIRE_ACTION, reason=RETIRE_REASON, note=note, **covered)
    return covered


def _start_after_game(game_id: str) -> None:
    if (
        ai_seat.ai_seat_mode() == session_seats.MECHANISM
        and store.ai_players(game_id)
        and store.owner_user_id(game_id) != SIM_OWNER
    ):
        ai_seat.registry.start_after_game(game_id)


def _arm_release_timer(game_id: str) -> None:
    timer = threading.Timer(POSTGAME_RELEASE_SECONDS, _release_timer_fired, args=(game_id,))
    timer.daemon = True
    timer.name = f"postgame-release-{game_id}"
    with _timers_lock:
        previous = _release_timers.pop(game_id, None)
        _release_timers[game_id] = timer
    if previous is not None:
        previous.cancel()
    timer.start()


def _release_timer_fired(game_id: str) -> None:
    try:
        release_overdue(game_id)
    finally:
        with _timers_lock:
            if _release_timers.get(game_id) is threading.current_thread():
                _release_timers.pop(game_id, None)


def _cancel_release_timer(game_id: str) -> None:
    with _timers_lock:
        timer = _release_timers.pop(game_id, None)
        _released_overdue.discard(game_id)
    if timer is not None:
        timer.cancel()


def _already_released_overdue(game_id: str) -> bool:
    """The "once" of `release_overdue`: this process ran it, or the ledger
    already carries its row (an api restart forgets the first)."""
    with _timers_lock:
        if game_id in _released_overdue:
            return True
    for row in store.recent_records(game_id, RECENT_RECORDS_WINDOW):
        payload = row["payload"]
        if payload.get("action") == RETIRE_ACTION and str(
            (payload.get("detail") or {}).get("reason", "")
        ).startswith("post-game work overran"):
            with _timers_lock:
                _released_overdue.add(game_id)
            return True
    return False


def release_overdue(game_id: str) -> None:
    """Hard-release every uid of a game that ended `POSTGAME_RELEASE_SECONDS` ago, through
    `_release_runners` - once. Recorded as `game_retired` with reason "post-game work overran
    Ns" when anything was actually released."""
    if _already_released_overdue(game_id):
        return
    with _timers_lock:
        _released_overdue.add(game_id)
    covered = _release_runners(game_id)
    if covered["ai_seats_released"]:
        reason = f"post-game work overran {int(POSTGAME_RELEASE_SECONDS)}s"
        audit.record(
            game_id,
            RETIRE_ACTION,
            reason=reason,
            note=_note(covered, reason),
            **covered,
        )


def resume_after_game() -> None:
    """At startup: send again for the games that ended just before it, since a restart between
    a game's end and the send loses the Session. The operator takes a message id once."""
    for game_id in store.ui_games():
        ended_at = _ended_at(game_id)
        if ended_at is not None and clock() - ended_at < _RESEND_SECONDS:
            _start_after_game(game_id)


def _ended_at(game_id: str) -> float | None:
    """The `game_over` row's `ts` as epoch seconds, or `None` when the
    bounded window holds none (or its stamp does not parse)."""
    for row in reversed(store.recent_records(game_id, RECENT_RECORDS_WINDOW)):
        payload = row["payload"]
        if payload.get("action") == audit.GAME_OVER_ACTION:
            try:
                return datetime.fromisoformat(str(payload.get("ts"))).timestamp()
            except ValueError:
                return None
    return None


def post_game_work(game_id: str) -> bool:
    """Is a finished game's AI still doing its post-game work: the game is over and an
    after-game Session of it is still to run. The lobby's "recording plays..." row reads
    this (`LobbyGameSummary.post_game_work`)."""
    try:
        game = store.get(game_id)
    except GameUnloadable:
        return False
    if game is None or not game.is_over:
        return False
    return ai_seat.registry.after_game_pending(game_id)


def reset_game(
    game_id: str, *, reason: str = DEFAULT_REASON, action: str = DEFAULT_ACTION
) -> dict[str, Any]:
    """Reset one game: stop its watcher, release its AI seats, delete it.

    `action` is the name the reset records itself under, so a transcript
    still says which route ended the game: `game_reset` for End game,
    `delete_game` for `DELETE /api/games/{id}`. Both carry the same payload,
    and `scripts/eval_report.py` already knows both names.

    Returns what was covered, for the audit entry and for the caller. Safe for
    a game that is already gone - it simply reports nothing covered - and
    safe for one this build cannot decode (`repository.GameUnloadable`),
    which is the case that matters most: an undecodable row with no
    recorded ending counts against `MAX_LIVE_GAMES` (`_live_ui_game_ids`), so a reset that refused
    to run on one would leave the lobby with a slot nobody could ever free.
    Everything this function does is readable without the board - the seats
    and the watcher are held beside the game, not in it - and the players it
    names come from `store.known_players` instead, so even the audit entry
    for such a reset still says who was in it.
    """
    unloadable: str | None = None
    try:
        game = store.get(game_id)
    except GameUnloadable as exc:
        game, unloadable = None, exc.reason
    if game is not None:
        players = [player.username for player in game.players]
    elif unloadable is not None:
        players = known_players(game_id)
    else:
        players = []
    _cancel_release_timer(game_id)
    covered: dict[str, Any] = {
        "game_id": game_id,
        "players": players,
        **_release_runners(game_id),
    }
    # Nobody is left to answer a match's question about this game.
    for player in store.ai_players(game_id):
        match_ai.give_up(game_id, player)
    if game is not None or unloadable is not None:
        # Recorded *before* the delete, so the entry still carries this game's
        # own snapshot: the last thing in its transcript is the state it was
        # abandoned in. An undecodable game gets the entry too, with no
        # snapshot to carry (`audit.record` reads the board through the same
        # `store.get` and tolerates the same refusal) and `unloadable` saying
        # why - a transcript that ends "this build stopped being able to read
        # it, and then it was ended" is the true account of what happened to
        # that game, and the one an operator reading back will need.
        audit.record(
            game_id,
            action,
            reason=reason,
            note=_note(covered, reason),
            seats_invalidated=covered["seats_invalidated"],
            advisors_invalidated=covered["advisors_invalidated"],
            watcher_stopped=covered["watcher_stopped"],
            ai_seats_released=covered["ai_seats_released"],
            **({"unloadable": unloadable} if unloadable is not None else {}),
        )
    covered["deleted"] = store.delete(game_id)
    results.record(game_id)
    return covered


def _note(covered: dict[str, Any], reason: str) -> str:
    """The one console line a reset or a retirement gets, saying what it
    covered."""
    seats = ", ".join(
        f"{entry['player']}:{entry['mechanism'] or 'nothing'}"
        for entry in covered["ai_seats_released"]
    )
    advisors = covered.get("advisors_invalidated") or 0
    buddies = f", {advisors} buddy uid(s) invalidated" if advisors else ""
    return (
        f"{reason}: {covered['seats_invalidated']} seat uid(s) invalidated{buddies}, "
        f"pregame watcher {'stopped' if covered['watcher_stopped'] else 'was not running'}, "
        f"ai seats released [{seats or 'none'}]"
    )


__all__ = [
    "POSTGAME_RELEASE_SECONDS",
    "post_game_work",
    "release_overdue",
    "reset_game",
    "retire_game",
]
