"""Game events, derived from the board before and after each change.

The repositories call this, so every writer of the board (commands, undo, the
setup routes) is covered and the events share the board's transaction. Events
are stored whole: each card reference carries who could see the card at that
moment, and `visibility.redact_event` cuts it per viewer when it is sent.

The engine reports only the result of a command, so the order inside one is
fixed (`_diff`), and the board stays the truth.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from magic_cards_model.machines import AbilityOnStack
from magic_cards_model.machines.decisions import PendingDecision
from magic_cards_model.models import CardState, Game, Zone

from . import player_control
from .board_scope import read_on_one_board

logger = logging.getLogger("mcm.events")

_HIDDEN = frozenset({"library", "hand", "sideboard"})
_COUNTERS = re.compile(r"\bcounter (target|that|it|all|each)\b", re.IGNORECASE)


@dataclass(frozen=True)
class _Card:
    zone: str
    player: str | None
    stamp: Any
    name: str
    tapped: bool = False
    face_down: bool = False
    phased: bool = False
    lookers: frozenset[str] = frozenset()
    counters: dict[str, int] = field(default_factory=dict)
    attached: tuple[str, str] | None = None

    def seers(self) -> frozenset[str] | None:
        """Who sees which card this is; `None` is everyone."""
        if self.zone == "library":
            return frozenset()
        if self.zone in _HIDDEN:
            return frozenset({self.player or ""})
        return self.lookers if self.face_down else None


@dataclass(frozen=True)
class _Item:
    """One object on the stack."""

    id: str
    spell: bool
    stamp: Any
    player: str | None
    text: str
    targets: tuple[tuple[str, str], ...]
    source: str | None = None
    source_name: str = ""
    copy: bool = False
    #: Who may follow the source's id while it sits in a hidden zone; `None` is everyone.
    source_lookers: frozenset[str] | None = None


@dataclass(frozen=True)
class _Board:
    cards: dict[str, _Card]
    players: dict[str, tuple[int, dict[str, int]]]
    stack: list[_Item]
    attacks: dict[str, tuple[tuple[str, str], tuple[str, ...]]]
    turn: int | None
    active: str | None
    step: str | None
    controllers: dict[str, str]
    reveals: list[tuple[Any, ...]]
    damage: list[tuple[Any, ...]]
    fizzled: frozenset[str]
    winner: str | None
    drawn: bool


def _ref_of(target: Any) -> tuple[str, str]:
    if target.card_id is not None:
        return "card", str(target.card_id)
    return "player", target.username


def _card(game: Game, state: CardState, zone: str, player: str | None, phased: bool) -> _Card:
    if zone == "library":
        return _Card(zone, player, state.zone_change_stamp, state.card.name)
    face_down = not state.face_up and zone not in _HIDDEN
    lookers: frozenset[str] = frozenset()
    if face_down:
        from .serialize import may_look

        lookers = frozenset(may_look(game, state))
    return _Card(
        zone,
        player,
        state.zone_change_stamp,
        state.card.name if face_down else state.name or state.card.name,
        tapped=state.tapped,
        face_down=face_down,
        phased=phased,
        lookers=lookers,
        counters=dict(state.counters.root),
        attached=None if state.attachment is None else _ref_of(state.attachment),
    )


def _source_lookers(game: Game, source_id: Any) -> frozenset[str] | None:
    """The board view's own rule for an ability's source (`serialize._ability_source`)."""
    from .serialize import _find_card, _hidden_from_all_but

    state = None if source_id is None else _find_card(game, source_id)
    lookers = None if state is None else _hidden_from_all_but(game, state)
    return None if lookers is None else frozenset(lookers)


def _read(game: Game) -> _Board:
    cards: dict[str, _Card] = {}
    for seat in game.players:
        for zone, states in seat.zones.items():
            for state in states:
                cards[str(state.id)] = _card(game, state, zone.value, seat.username, False)
    stack: list[_Item] = []
    for zone, objects in game.shared_zones.items():
        for obj in objects:
            if isinstance(obj, CardState):
                holder = obj.controller or obj.owner
                cards[str(obj.id)] = _card(game, obj, zone.value, holder, False)
    for obj in game.shared_zones.get(Zone.STACK, []):
        targets = tuple(_ref_of(target) for target in obj.targets)
        if isinstance(obj, AbilityOnStack):
            stack.append(
                _Item(
                    str(obj.id),
                    False,
                    None,
                    obj.controller,
                    obj.ability.text,
                    targets,
                    source=None if obj.source_id is None else str(obj.source_id),
                    source_name=obj.source_name,
                    source_lookers=_source_lookers(game, obj.source_id),
                )
            )
        else:
            stack.append(
                _Item(
                    str(obj.id),
                    True,
                    obj.zone_change_stamp,
                    obj.controller,
                    obj.oracle_text or "",
                    targets,
                    copy=obj.is_copy,
                )
            )
    for state in game.phased_out:
        holder = state.phased_out_under or state.owner
        cards[str(state.id)] = _card(game, state, Zone.BATTLEFIELD.value, holder, True)
    turn = game.turn
    step = None
    if turn is not None:
        step = "first_strike_damage" if game.is_first_strike_damage_step else turn.step.value
    return _Board(
        cards=cards,
        players={p.username: (p.life, dict(p.counters.root)) for p in game.players},
        stack=stack,
        attacks={
            str(attack.attacker_id): (
                _ref_of(attack.defender),
                tuple(str(blocker) for blocker in attack.blockers),
            )
            for attack in game.combat.attacks
        },
        turn=None if turn is None else turn.turns_taken,
        active=None if turn is None else turn.players[turn.active_index],
        step=step,
        controllers=player_control.controllers(game),
        reveals=[
            (
                str(reveal.card_id),
                reveal.zone_change_stamp,
                reveal.turn,
                reveal.revealed_by,
                reveal.card_name,
                reveal.zone.value,
            )
            for reveal in game.reveals
            if reveal.viewers is None
        ],
        damage=[
            (
                None if hit.source_id is None else str(hit.source_id),
                None if hit.recipient_id is None else str(hit.recipient_id),
                hit.recipient_player,
                hit.amount,
                hit.combat,
            )
            for hit in game.damage_dealt_this_turn
        ],
        fizzled=frozenset(str(entry) for entry in game.fizzled),
        winner=game.winner,
        drawn=game.drawn,
    )


def read(game: Game) -> _Board | None:
    """The facts events are derived from, or `None` when they can not be read: a
    command must not fail for its events."""
    try:
        return read_on_one_board(lambda: _read(game), game)
    except Exception:
        logger.exception("could not read the board for events")
        return None


def derive(before: _Board | None, game: Game) -> list[dict[str, Any]]:
    after = read(game)
    if before is None or after is None:
        return []
    try:
        return _diff(before, after)
    except Exception:
        logger.exception("could not derive events")
        return []


class Recorder:
    """What a repository does for events. Off until `derives_events` is set: a store
    alone keeps only the events it is handed."""

    derives_events = False

    def __init__(self) -> None:
        #: The board a held game started from.
        self._baselines: dict[str, _Board | None] = {}

    @contextmanager
    def _tracked(self, game_id: str, game: Game) -> Iterator[list[dict[str, Any]]]:
        """Around a `locked()` body. A `replace()` inside takes the baseline; when
        none did, the yielded list holds what was edited in place."""
        found: list[dict[str, Any]] = []
        if self.derives_events:
            self._baselines[game_id] = read(game)
        try:
            yield found
        finally:
            before = self._baselines.pop(game_id, None)
            if before is not None:
                found.extend(derive(before, game))

    def _committed(
        self, game_id: str, game: Game, events: Sequence[Mapping[str, Any]]
    ) -> list[Mapping[str, Any]]:
        """`events` and what `replace()` is about to change."""
        if not self.derives_events:
            return list(events)
        before = self._baselines.pop(game_id, None)
        if before is None and (current := self.get(game_id)) is not None:
            before = read(current)
        return [*events, *derive(before, game)]

    def _asked(
        self, pending: PendingDecision, events: Sequence[Mapping[str, Any]]
    ) -> list[Mapping[str, Any]]:
        """`events` and the question a paused command now stands on."""
        if not self.derives_events:
            return list(events)
        decision = pending.decision
        asked = {"type": "question", "player": decision.player, "kind": decision.kind.value}
        return [*events, asked]

    def get(self, game_id: str) -> Game | None:
        raise NotImplementedError


class _Refs:
    """Card references, each with who could see the card when this happened."""

    def __init__(self, before: _Board, after: _Board) -> None:
        self.before, self.after = before, after
        # Somebody who controls a player (CR 723.4) sees what that player sees. Across a
        # turn boundary only control that held on both sides counts.
        self.controllers = after.controllers
        if before.turn != after.turn:
            self.controllers = dict(before.controllers.items() & after.controllers.items())

    def of(self, card_id: str, *facts: _Card, everyone: bool = False) -> dict[str, Any]:
        if not facts:
            found = (self.before.cards.get(card_id), self.after.cards.get(card_id))
            facts = tuple(fact for fact in found if fact is not None)
        seen: set[str] | None = set()
        public = False
        name = ""
        for fact in facts:
            seers = fact.seers()
            public = public or fact.zone not in _HIDDEN
            if fact.zone != "library" or not name:
                name = fact.name
            if seers is None:
                seen = None
            elif seen is not None:
                seen |= seers
        if everyone:
            seen = None
        return {
            "ref": card_id,
            "name": name,
            "see": None if seen is None else self.with_controllers(seen),
            "pid": public or not facts,
        }

    def with_controllers(self, seen: Iterable[str]) -> list[str]:
        found = set(seen)
        return sorted(found | {self.controllers[p] for p in found if p in self.controllers})

    def target(self, kind: str, ident: str) -> dict[str, Any]:
        if kind == "player":
            return {"player": ident}
        stacked = (*self.before.stack, *self.after.stack)
        if any(item.id == ident and not item.spell for item in stacked):
            return {"ability": ident}
        return {"card": self.of(ident)}


def _added(before: list[Any], after: list[Any]) -> Iterable[Any]:
    left = Counter(before)
    for entry in after:
        if left[entry]:
            left[entry] -= 1
        else:
            yield entry


def _counter_events(
    before: dict[str, int], after: dict[str, int], subject: dict[str, Any]
) -> Iterable[dict[str, Any]]:
    for kind in sorted(before.keys() | after.keys()):
        old, new = before.get(kind, 0), after.get(kind, 0)
        if old != new:
            yield {"type": "counters", **subject, "kind": str(kind), "from": old, "to": new}


def _place(card: _Card) -> dict[str, Any]:
    return {"zone": card.zone, "player": card.player}


def _diff(before: _Board, after: _Board) -> list[dict[str, Any]]:
    refs = _Refs(before, after)
    untapped, tapped, moves, turned, phased, attached, counters = [], [], [], [], [], [], []

    def move(card_id: str, old: _Card, new: _Card) -> None:
        event = {
            "type": "move",
            "card": refs.of(card_id, old, new),
            "from": _place(old),
            "to": _place(new),
        }
        if new.zone == "battlefield" and new.tapped:
            event["tapped"] = True
        if new.face_down:
            event["face_down"] = True
        moves.append(event)

    for card_id in dict.fromkeys((*before.cards, *after.cards)):
        old, new = before.cards.get(card_id), after.cards.get(card_id)
        if new is None:
            moves.append({"type": "ceased", "card": refs.of(card_id, old), "from": _place(old)})
            continue
        if old is None:
            event = {"type": "created", "card": refs.of(card_id, new), "to": _place(new)}
            if new.zone == "battlefield" and new.tapped:
                event["tapped"] = True
            moves.append(event)
            moved = True
        else:
            moved = (old.zone, old.player) != (new.zone, new.player)
            if moved:
                move(card_id, old, new)
            elif old.stamp != new.stamp:
                # Left and came back. In a hand it went through the library, and saying
                # nothing would show which cards a shuffle gave back.
                if new.zone == "hand":
                    library = _Card("library", new.player, None, new.name)
                    move(card_id, old, library)
                    move(card_id, library, new)
                elif new.zone not in _HIDDEN:
                    moved = True
                    move(card_id, old, new)
        if new.zone in _HIDDEN:
            continue
        kept = None if old is None or moved else old
        # Also after a change of holder: an attachment goes out under its host's controller.
        if old is not None and old.zone == new.zone and old.phased != new.phased:
            phased.append({"type": "phased", "card": refs.of(card_id, new), "out": new.phased})
        if kept is not None:
            if kept.tapped != new.tapped:
                (tapped if new.tapped else untapped).append(
                    {
                        "type": "tapped" if new.tapped else "untapped",
                        "card": refs.of(card_id, new),
                    }
                )
            if kept.face_down != new.face_down:
                turned.append(
                    {"type": "turned", "card": refs.of(card_id), "face_up": not new.face_down}
                )
        if (kept.attached if kept else None) != new.attached:
            attached.append(
                {
                    "type": "attached",
                    "card": refs.of(card_id, new),
                    "to": None if new.attached is None else refs.target(*new.attached),
                }
            )
        counters.extend(
            _counter_events(
                kept.counters if kept else {}, new.counters, {"card": refs.of(card_id, new)}
            )
        )

    events: list[dict[str, Any]] = []
    if before.turn != after.turn and after.turn is not None:
        events.append({"type": "turn", "turn": after.turn, "player": after.active})
    if (before.step, before.turn) != (after.step, after.turn) and after.step is not None:
        events.append({"type": "step", "step": after.step, "player": after.active})
    events += untapped + tapped

    still = {(item.id, item.stamp) for item in after.stack}
    was = {(item.id, item.stamp) for item in before.stack}
    gone = [item for item in before.stack if (item.id, item.stamp) not in still]
    for item in reversed(gone):
        countered = item.id in after.fizzled - before.fizzled or any(
            other is not item
            and ("card", item.id) in other.targets
            and _COUNTERS.search(other.text)
            for other in gone
        )
        outcome = (
            "countered" if countered else "resolved" if item is before.stack[-1] else "left_stack"
        )
        subject = (
            {"card": refs.of(item.id, before.cards[item.id])}
            if item.spell
            else {"ability": item.id}
        )
        events.append({"type": outcome, **subject})

    for card_id, _stamp, _turn, player, name, zone in _added(before.reveals, after.reveals):
        events.append(
            {
                "type": "revealed",
                "player": player,
                "zone": zone,
                "card": {"ref": card_id, "name": name, "see": None, "pid": True},
            }
        )
    events += moves + turned + phased + attached

    dealt = before.damage if before.turn == after.turn else []
    for source, recipient, player, amount, combat in _added(dealt, after.damage):
        events.append(
            {
                "type": "damage",
                "source": None if source is None else {"card": refs.of(source)},
                "target": {"card": refs.of(recipient)} if recipient else {"player": player},
                "amount": amount,
                "combat": combat,
            }
        )
    for username, (life, held) in after.players.items():
        old_life, old_held = before.players.get(username, (life, held))
        if old_life != life:
            events.append({"type": "life", "player": username, "from": old_life, "to": life})
        counters.extend(_counter_events(old_held, held, {"player": username}))
    events += counters

    for attacker, (defender, _blockers) in after.attacks.items():
        if attacker not in before.attacks:
            events.append(
                {
                    "type": "attack",
                    "attacker": refs.of(attacker),
                    "defender": refs.target(*defender),
                }
            )
    for attacker, (_, blockers) in after.attacks.items():
        already = before.attacks.get(attacker, (None, ()))[1]
        for blocker in blockers:
            if blocker not in already:
                events.append(
                    {"type": "block", "blocker": refs.of(blocker), "attacker": refs.of(attacker)}
                )

    old_targets = {(item.id, item.stamp): item.targets for item in before.stack}
    for item in after.stack:
        key = (item.id, item.stamp)
        if item.spell:
            subject = {"card": refs.of(item.id, after.cards[item.id])}
        else:
            subject = {"ability": item.id}
        if key not in was:
            event = {"type": "cast" if item.spell else "ability", "player": item.player, **subject}
            if item.copy:
                event["copy"] = True
            if not item.spell and item.source is not None:
                event["source"] = _source(refs, item)
            events.append(event)
        if item.targets and item.targets != old_targets.get(key):
            events.append(
                {
                    "type": "targets",
                    **subject,
                    "targets": [refs.target(*target) for target in item.targets],
                }
            )

    if (before.winner, before.drawn) != (after.winner, after.drawn):
        events.append({"type": "game_over", "winner": after.winner, "drawn": after.drawn})
    return events


def _source(refs: _Refs, item: _Item) -> dict[str, Any]:
    """An ability names its source to the whole table, unless that lies face down on it.
    The id of a source in a hidden zone would follow the card, so only its lookers get it."""
    if item.source_lookers is not None:
        return {
            "ref": item.source,
            "name": item.source_name,
            "see": refs.with_controllers(item.source_lookers),
            "pid": False,
            "named": True,
        }
    fact = refs.after.cards.get(item.source) or refs.before.cards.get(item.source)
    ref = (
        refs.of(item.source, fact)
        if fact is not None and fact.face_down
        else {"ref": item.source, "see": None, "pid": True}
    )
    return {**ref, "name": item.source_name}
