"""Taking back a mana ability, and cancelling a cast or activation that is not finished.

The run is the mana abilities one player has activated in a row: the board
before the first, then each command with the board after it (CR 734.1 as the
model: nothing that touched a library, a hidden card or the stack is ever
reversed). Taking one back starts from the board before it and replays only
the later ones. It is memory only, and it offers nothing once the committed
board is not the one the run left.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from dataclasses import dataclass, replace
from typing import Any
from uuid import UUID

from magic_cards_model.machines.abilities import CostKind
from magic_cards_model.machines.decisions import Answer
from magic_cards_model.models import Game, Zone

from . import commands, engine_api, player_control


@dataclass(frozen=True)
class Step:
    command: commands.Command
    tape: tuple[Answer, ...]
    #: The ledger rows this activation wrote.
    seqs: tuple[int, ...]
    tapped: frozenset[str]
    source: str
    spends: bool
    #: The board after this step.
    board: Game

    @property
    def permanents(self) -> frozenset[str]:
        return self.tapped | {self.source}


@dataclass(frozen=True)
class Run:
    """Never changed: a commit keeps a new one, so a reader has one whole run."""

    player: str
    checkpoint: Game
    steps: tuple[Step, ...]
    after: dict[str, Any]

    @property
    def offered(self) -> list[str]:
        """What was tapped since mana was last spent, the spending step
        included: an earlier tap may be what it was paid with."""
        since = max((i for i, step in enumerate(self.steps) if step.spends), default=0)
        return sorted({card for step in self.steps[since:] for card in step.permanents})


_runs: OrderedDict[str, Run] = OrderedDict()
_runs_lock = threading.Lock()
#: A run holds whole boards, tens of megabytes; a dropped one only offers nothing.
_RUNS_LIMIT = 8


def _keep(game_id: str, run: Run | None) -> None:
    with _runs_lock:
        _runs.pop(game_id, None)
        if run is not None:
            _runs[game_id] = run
            while len(_runs) > _RUNS_LIMIT:
                _runs.popitem(last=False)


def forget(game_id: str) -> None:
    _keep(game_id, None)


def _run_on(game_id: str, game: Game) -> Run | None:
    run = _runs.get(game_id)
    if run is None or game.is_over or run.after != game.model_dump():
        return None
    return run


def _hidden(game: Game) -> tuple[Any, ...]:
    """What may never be taken back once it moved: libraries and reveals."""
    return (
        [
            (player.library_epoch, [card.id for card in player.zones[Zone.LIBRARY]])
            for player in game.players
        ],
        len(game.reveals),
    )


def _places(game: Game) -> tuple[Any, ...]:
    """Which object is where: every zone, the stack included."""
    return (
        {zone: [obj.id for obj in objects] for zone, objects in game.shared_zones.items()},
        [
            {zone: [card.id for card in cards] for zone, cards in player.zones.items()}
            for player in game.players
        ],
        _hidden(game),
    )


def _tapped(before: Game, after: Game) -> frozenset[str]:
    def now(game: Game) -> set[str]:
        return {str(card.id) for card in game.shared_zones.get(Zone.BATTLEFIELD, []) if card.tapped}

    return frozenset(now(after) - now(before))


def _allowed(outcome: Any) -> bool:
    return not isinstance(outcome, engine_api.Outcome) or outcome.allowed


def committed(
    game_id: str,
    before: Game,
    command: commands.Command,
    result: commands.RunResult,
    seqs: tuple[int, ...],
) -> None:
    """Called under the game lock for every command that committed."""
    after = result.game
    assert after is not None
    if after.is_over:
        forget(game_id)
        return
    run = _run_on(game_id, before) if game_id in _runs else None
    if not _allowed(result.outcome):
        # A refusal takes nothing from the run.
        if run is not None:
            _keep(game_id, replace(run, after=after.model_dump()))
        return
    outcome = result.outcome
    if not (
        command.kind == "activate_ability"
        and isinstance(outcome, engine_api.Outcome)
        and outcome.detail.get("mana_ability")
        and _places(before) == _places(after)
    ):
        _keep(game_id, None)
        return
    source = UUID(str(command.payload["card_id"]))
    ability = before.activated_abilities(engine_api.find_card(before, source))[
        command.payload.get("ability_index") or 0
    ]
    tapped = _tapped(before, after)
    step = Step(
        command=command,
        tape=result.tape,
        seqs=seqs,
        tapped=tapped,
        source=str(source),
        spends=any(piece.kind is CostKind.MANA for piece in getattr(ability, "costs", ())),
        board=after,
    )
    player = command.payload["player"]
    if run is None or run.player != player:
        run = Run(player=player, checkpoint=before, steps=(), after={})
    _keep(game_id, replace(run, steps=(*run.steps, step), after=after.model_dump()))


def _replay(game: Game, steps: tuple[Step, ...]) -> tuple[Step, ...] | None:
    """`steps` played again on `game`, or `None` when one can not be played the
    way it was: it used the mana that is gone."""
    played: list[Step] = []
    for step in steps:
        try:
            result = commands.run_command(game, step.command, step.tape)
        except (ValueError, KeyError, AssertionError, RuntimeError):
            return None
        if (
            result.status is not commands.RunStatus.COMPLETED
            or not _allowed(result.outcome)
            or _tapped(game, result.game) != step.tapped
        ):
            return None
        game = result.game
        played.append(replace(step, board=game))
    return tuple(played)


def take_back(
    game_id: str, game: Game, player: str, card_id: UUID | None
) -> tuple[Game, Step, Run] | str:
    """The board without `player`'s newest activation of `card_id` (the newest
    of all without one), or why it can not be taken back."""
    run = _run_on(game_id, game)
    if run is None or run.player != player:
        return "there is nothing to take back"
    wanted = None if card_id is None else str(card_id)
    index = next(
        (
            i
            for i in range(len(run.steps) - 1, -1, -1)
            if wanted is None or wanted in run.steps[i].permanents
        ),
        None,
    )
    if index is None:
        return "that permanent has nothing to take back"
    base = run.steps[index - 1].board if index else run.checkpoint
    later = _replay(base, run.steps[index + 1 :])
    if later is None:
        return "that mana has already been used"
    without = later[-1].board if later else base
    steps = run.steps[:index] + later
    rest = Run(run.player, run.checkpoint, steps, without.model_dump())
    return without, run.steps[index], rest


def taken_back(game_id: str, run: Run) -> None:
    """Keep what is left of the run, once the board without the step committed."""
    _keep(game_id, run if run.steps else None)


def cancel_refusal(game: Game, paused: Any, player: str) -> str | None:
    """Why `player` can not cancel the paused command, or `None` when they can."""
    if paused is None or paused[0].kind not in ("cast", "activate_ability"):
        return "no cast is waiting to be cancelled"
    command, tape, _ = paused
    if command.payload.get("player") != player:
        return f"only {command.payload.get('player')} can cancel this cast"
    board = commands.board_at_pause(game, command, tape)
    if board is None:
        return "no cast is waiting to be cancelled"
    # CR 601.2i: the record of a cast is written when the spell becomes cast.
    if set(board.cast_records) - set(game.cast_records):
        return "the spell is already cast (CR 601.2i), so it can not be cancelled"
    # A mana ability never reaches the stack, so the activation count is asked too.
    if command.kind == "activate_ability" and (
        board.activations != game.activations
        or {obj.id for obj in board.stack} - {obj.id for obj in game.stack}
    ):
        return "the ability is already activated (CR 602.2), so it can not be cancelled"
    if _hidden(board) != _hidden(game):
        return "a card was revealed or a library changed, so this cast can not be cancelled"
    return None


def view(game_id: str, game: Game, paused: Any) -> dict[str, dict[str, Any]]:
    """`{deciding seat: {player, permanents, cancel}}`, empty when nothing is
    on offer. `visibility.redact_view` cuts it to the viewer's own entry."""
    if paused is not None:
        player = paused[0].payload.get("player")
        if player is None or cancel_refusal(game, paused, player) is not None:
            return {}
        permanents, cancel = [], True
    else:
        run = _run_on(game_id, game) if game_id in _runs else None
        if run is None or not (permanents := run.offered):
            return {}
        player, cancel = run.player, False
    return {
        player_control.decider(game, player): {
            "player": player,
            "permanents": permanents,
            "cancel": cancel,
        }
    }
