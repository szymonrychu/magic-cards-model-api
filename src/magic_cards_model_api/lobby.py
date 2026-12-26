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
Retiring stops the pregame watcher and nothing else: the seat monitor stops
the sessions of a finished game on its own (`session_seats`). The game is not
deleted: a finished game is still there to read, still refuses every action,
and still has a review; an ended one is gone.

Nothing here resets a game nobody asked about. `store.register_ui_game` is set
by `POST /api/lobby/games` alone; a game booted by `serve.py --match` or by
`POST /api/games` is somebody else's, and both routes reach this function only
for the one game id their caller named and proved a credential for.
"""

from __future__ import annotations

import threading
from typing import Any

from . import ai_pregame, ai_seat, audit
from .repository import GameUnloadable
from .store import known_players, store

DEFAULT_REASON = "ended from the lobby"
#: The owner of the games `sim/claude.py` boots.
SIM_OWNER = "sim:claude"
DEFAULT_ACTION = "game_reset"

#: What `retire_game` records itself under, and why. A separate name from
#: `game_reset`/`delete_game` on purpose: those three words all mean "a human
#: took this game away", and this one means "the game itself finished", which
#: is a different fact about a different ledger position.
#: `scripts/eval_report.py` lists it beside them.
RETIRE_ACTION = "game_retired"
RETIRE_REASON = "the game is over"


def _release_runners(game_id: str) -> dict[str, Any]:
    """Let go of every live thing this api holds *beside* `game_id`'s board -
    the pregame watcher thread, whatever the registry holds for each seat uid,
    and the same for each buddy - and report what was covered.

    Split out of `reset_game` for `release_overdue`, which needs exactly this
    and must not delete the game. Nothing here reads the board, which is what
    makes it work unchanged on a game this build cannot decode.
    """
    seats = store.seat_uids(game_id)  # uid -> username
    advisors = store.advisor_uids(game_id)  # uid -> repository.Advisor

    watcher_stopped = ai_pregame.stop(game_id)
    # Every uid is released, not only the ones flagged `ai: true`: the flag
    # says what the lobby *meant* a seat to be, and the registry is what
    # actually holds a process or a dispatch. A uid it knows nothing about
    # releases to nothing, cheaply and without touching the driver, so
    # covering the human's seat too costs nothing and leaves no uid behind.
    released = [
        entry | {"player": name}
        for uid, name in seats.items()
        if (entry := ai_seat.registry.release(uid))["mechanism"] is not None
    ]
    # The buddies, in the same pass and through the same registry call. Same
    # reasoning as the seats above: the advisor map is what actually holds
    # the credential, the registry is what holds the process or dispatch
    # behind it, and a uid the registry knows nothing about releases to
    # nothing, cheaply. `role` is stamped on the advisor entries alone, the
    # same convention the Job labels and the dispatch payload follow: a seat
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
    """The game ended on its own: stop its pregame watcher, and leave the game
    and its uids where they are. Recorded as `game_retired` when a watcher was
    still running."""
    watcher_stopped = ai_pregame.stop(game_id)
    # A sim match's game is deleted when it is done, so nothing would show its review.
    if store.ai_players(game_id) and store.owner_user_id(game_id) != SIM_OWNER:
        # Off this thread: the game's lock is held, and the operator may be slow.
        threading.Thread(
            target=ai_seat.registry.start_review, args=(game_id,), daemon=True
        ).start()
    covered: dict[str, Any] = {
        "seats_invalidated": 0,
        "advisors_invalidated": 0,
        "watcher_stopped": watcher_stopped,
        "ai_seats_released": [],
    }
    if watcher_stopped:
        note = f"{RETIRE_REASON}: pregame watcher stopped"
        audit.record(game_id, RETIRE_ACTION, reason=RETIRE_REASON, note=note, **covered)
    return covered


def post_game_work(game_id: str) -> bool:
    """Whether a finished game is still being reviewed (`session_review`); the lobby row
    offers no End or Forget meanwhile."""
    return ai_seat.registry.review_pending(game_id)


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
    which is the case that matters most: an undecodable live row counts
    against `MAX_LIVE_GAMES` (`_live_ui_game_ids`), so a reset that refused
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
    covered: dict[str, Any] = {
        "game_id": game_id,
        "players": players,
        **_release_runners(game_id),
    }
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


__all__ = ["post_game_work", "reset_game", "retire_game"]
