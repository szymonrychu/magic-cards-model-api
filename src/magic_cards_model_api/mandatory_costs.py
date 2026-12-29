"""Which objects a mandatory non-mana cost asks for, and which of the seat's
own or public objects can pay it (CR 118.3, 601.2b, 602.2b). The engine builds
the cost and judges every candidate; the answer names hidden cards of `player`,
so only a caller who may act for that seat gets it."""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from magic_cards_model.machines.casting import or_additional_cost_alternatives, substitute_x
from magic_cards_model.machines.cost import (
    ComponentKind,
    CostComponent,
    additional_cost_phrases,
    cost_announces_x,
    cost_component_for_phrase,
    total_cost_for_phrase,
)
from magic_cards_model.machines.keywords import off_zone_abilities
from magic_cards_model.machines.triggers.collect import (
    activated_abilities_of,
    granted_activated_abilities_of,
)
from magic_cards_model.machines.zone_grants import effective_card
from magic_cards_model.models import CardState, Game, Zone

#: The request field the engine takes each kind's ids in, per route. A kind
#: missing here is one the engine asks about (or fills) itself.
_CAST_KEYS = {
    ComponentKind.SACRIFICE: "sacrificing",
    ComponentKind.DISCARD: "discarding",
    ComponentKind.EXILE: "exiling",
    ComponentKind.TAP: "tapping",
    ComponentKind.BEHOLD: "beholding",
    ComponentKind.REVEAL: "revealing",
    ComponentKind.PLACE_COUNTERS: "optional_costs",
}
_ACTIVATE_KEYS = {
    ComponentKind.SACRIFICE: "sacrificing",
    ComponentKind.DISCARD: "discarding",
    ComponentKind.EXILE: "exiling",
    ComponentKind.TAP: "tapping",
    ComponentKind.REVEAL: "revealing",
}
_OFF_ZONE_KEYS = {
    kind: key for kind, key in _ACTIVATE_KEYS.items() if key not in ("tapping", "revealing")
}
#: Kinds that name an object, whether or not a request can carry the answer.
_OBJECT_KINDS = frozenset(_CAST_KEYS) | {
    ComponentKind.UNTAP,
    ComponentKind.REMOVE_COUNTERS,
    ComponentKind.RETURN_TO_HAND,
    ComponentKind.GAIN_CONTROL,
    ComponentKind.PUT_EXILED_INTO_GRAVEYARD,
}
_SACRIFICE_OR_DISCARD = re.compile(r"(?i)^sacrifice .+ or (?P<discard>discard .+)$")
_MAY = re.compile(r"(?i)^you may\b")
#: An X that sizes the objects, not their number ("a card with mana value X").
_OF_MANA_VALUE_X = re.compile(r"(?i)with mana value X\b")
_ANY_GRAVEYARD = re.compile(r"(?i)\bfrom a graveyard\b")


def _reach(game: Game, component: CostComponent, player: str, phrase: str) -> list[CardState]:
    """The objects this kind of component could name, before legality."""
    battlefield = [
        card for card in game.shared_zones.get(Zone.BATTLEFIELD, []) if isinstance(card, CardState)
    ]
    mine = [card for card in battlefield if card.controller == player]
    seat = game.player(player)
    kind = component.kind
    if kind in (ComponentKind.DISCARD, ComponentKind.REVEAL):
        return list(seat.hand)
    if kind is ComponentKind.BEHOLD:
        return [*seat.hand, *mine]
    if component.zone is Zone.GRAVEYARD and _ANY_GRAVEYARD.search(phrase):
        return [card for each in game.players for card in each.graveyard]
    if kind is ComponentKind.EXILE and component.zone is not Zone.BATTLEFIELD:
        return list(seat.zones.get(component.zone, []))
    if kind is ComponentKind.GAIN_CONTROL:
        return [card for card in battlefield if card.controller != player]
    if kind is ComponentKind.PUT_EXILED_INTO_GRAVEYARD:
        return [
            card for card in game.shared_zones.get(Zone.EXILE, []) if isinstance(card, CardState)
        ]
    return mine


def _can_pay(game: Game, component: CostComponent, card: CardState, player: str) -> bool:
    if component.kind is ComponentKind.PLACE_COUNTERS and component.requirement is None:
        return game.characteristics_of(card).is_creature
    if component.kind is ComponentKind.REMOVE_COUNTERS:
        needed = 1 if component.from_among or component.variable_count else component.amount
        probe = component.model_copy(update={"amount": needed})
    else:
        probe = component
    probe = probe.model_copy(
        update={"cards": [card], "required": 1, "payer": player, "from_among": False}
    )
    return probe.why_not(game) is None


def _entry(
    game: Game,
    component: CostComponent,
    phrase: str,
    *,
    source: CardState,
    player: str,
    x_value: int | None,
    keys: dict[ComponentKind, str],
    casting: bool,
    excluded: frozenset[UUID] = frozenset(),
    mana_value: int | None = None,
) -> dict[str, Any]:
    from .affordances import _label

    if component.requirement is not None and component.requirement.excludes_source:
        component.requirement.source_id = source.id
    candidates = [
        {**_label(card), "pays": component.kind.value}
        for card in _reach(game, component, player, phrase)
        # CR 601.2a: the spell being cast is on the stack when it is paid for.
        if not (casting and card.id == source.id)
        and card.id not in excluded
        and (mana_value is None or card.mana_value == mana_value)
        and _can_pay(game, component, card, player)
    ]
    required = 1 if component.kind is ComponentKind.PLACE_COUNTERS else component.required
    minimum: int = required
    maximum: int = required
    count_is_x = component.kind is not ComponentKind.PLACE_COUNTERS and cost_announces_x(
        _OF_MANA_VALUE_X.sub("", phrase)
    )
    if count_is_x:
        minimum, maximum = (0, len(candidates)) if x_value is None else (x_value, x_value)
    elif component.variable_count and component.kind is not ComponentKind.PLACE_COUNTERS:
        maximum = len(candidates)
    return {
        "kind": "blight"
        if casting and component.kind is ComponentKind.PLACE_COUNTERS
        else component.kind.value,
        "key": keys.get(component.kind),
        "description": phrase,
        "minimum": minimum,
        "maximum": maximum,
        "count_is_x": count_is_x,
        "candidates": candidates,
    }


def _cast_costs(
    game: Game, state: CardState, player: str, x_value: int | None, spell_face: str | None
) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for group, printed in enumerate(additional_cost_phrases(state.card, face=spell_face)):
        if _MAY.match(printed):
            continue
        phrase = substitute_x(printed, x_value)
        alternatives = or_additional_cost_alternatives(phrase)
        or_pay = None
        if printed.lower().startswith("blight") and " or pay " in printed.lower():
            continue
        choices = [phrase]
        if alternatives is not None:
            # "[cost] or pay [mana/life]": naming no object pays the last one.
            default = total_cost_for_phrase(alternatives[-1], player)
            if default is not None and any(c.kind in _OBJECT_KINDS for c in default.components):
                choices = alternatives
            else:
                choices, or_pay = alternatives[:-1], alternatives[-1]
        for choice in choices:
            cost = total_cost_for_phrase(choice, player)
            for component in cost.components if cost else ():
                if component.kind not in _OBJECT_KINDS or component.every_matching:
                    continue
                entry = _entry(
                    game,
                    component,
                    choice if alternatives else printed,
                    source=state,
                    player=player,
                    x_value=x_value,
                    keys=_CAST_KEYS,
                    casting=True,
                )
                if alternatives is not None:
                    entry["choice_group"] = group
                    if or_pay is not None:
                        entry["or_pay"] = or_pay
                found.append(entry)
    return found


def _activation_source(
    game: Game, state: CardState, index: int
) -> tuple[int, dict[ComponentKind, str]] | None:
    """`index` as `Game.activation_cost` counts it, and the fields its route takes."""
    if state.zone is Zone.BATTLEFIELD:
        return index, _ACTIVATE_KEYS
    pool = off_zone_abilities(effective_card(game, state), state, game)
    if not 0 <= index < len(pool) or pool[index].family != "printed":
        return None
    printed = [
        source_index
        for source_index, ability in enumerate(
            activated_abilities_of(state.card)
            + granted_activated_abilities_of(state.granted_ability_texts)
        )
        if ability.zone is not None
    ]
    return printed[pool[index].index], _OFF_ZONE_KEYS


def _activation_costs(
    game: Game, state: CardState, player: str, ability_index: int, x_value: int | None
) -> list[dict[str, Any]]:
    located = _activation_source(game, state, ability_index)
    if located is None:
        return []
    index, keys = located
    try:
        ability = game.activated_abilities(state)[index]
        cost = game.activation_cost(state, index, player, x_value=x_value or 0)
    except (IndexError, ValueError):
        return []

    # A source that {T} already taps can not also be one of the tapped objects.
    tapped = frozenset(
        card.id
        for component in cost.components
        if component.kind is ComponentKind.TAP
        for card in component.cards
    )
    sized_by_x = any(_OF_MANA_VALUE_X.search(piece.text) for piece in getattr(ability, "costs", ()))

    def entry(component: CostComponent) -> dict[str, Any]:
        return _entry(
            game,
            component,
            component.description,
            source=state,
            player=player,
            x_value=x_value,
            keys=keys,
            casting=False,
            excluded=tapped if component.kind is ComponentKind.TAP else frozenset(),
            mana_value=x_value if sized_by_x else None,
        )

    # A component already holding its object is the source itself ({T},
    # "Sacrifice this creature"): nothing to choose.
    found = [
        entry(component)
        for component in cost.components
        if component.kind in _OBJECT_KINDS
        and not component.cards
        and not component.every_matching
        and not component.from_among
    ]
    for piece in getattr(ability, "costs", ()):
        either = _SACRIFICE_OR_DISCARD.match(piece.text)
        if either is None:
            continue
        other = cost_component_for_phrase(either.group("discard").capitalize(), payer=player)
        sacrifice = next((e for e in found if e["kind"] == "sacrifice"), None)
        if other is not None and sacrifice is not None:
            sacrifice["choice_group"] = 0
            found.append({**entry(other), "description": piece.text, "choice_group": 0})
    return found


def mandatory_costs(
    game: Game,
    state: CardState,
    player: str,
    *,
    ability_index: int | None,
    x_value: int | None,
    spell_face: str | None,
) -> list[dict[str, Any]]:
    if ability_index is None:
        return _cast_costs(game, state, player, x_value, spell_face)
    return _activation_costs(game, state, player, ability_index, x_value)
