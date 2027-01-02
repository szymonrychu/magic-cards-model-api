"""Legal-action rows as this api serves them: the engine's own enumeration,
plus what the api can say about a row that the engine's `Action` does not.

`GET .../legal-actions` and every `records` row's `legal_actions_before` are
built here, so a seat and the ledger read one answer. Four things are added,
each read off the engine rather than guessed:

- **A double-faced card's front face cost.** Scryfall leaves a `transform` or
  `modal_dfc` printing's top-level `mana_cost` blank and puts each face's cost
  on `card_faces`; CR 712.8a gives the card in hand "only the characteristics
  of its front face". `Casting.base_cost` charges that face's cost, but the
  enumeration's plain cast option reads the blank top-level field and reports
  CR 118.6's unpayable cost - Ajani, Nacatl Pariah offered as uncastable and
  cast for `{1}{W}` all the same. The row is rebuilt by the engine's own
  `_cast_action` from the cost the cast actually charges.
- **`optional_costs`** on a cast row: kicker and every other optional cost
  the engine charges (announced at CR 601.2b) - entwine and escalate on a
  modal row, harmonize's creature tap on a harmonize row - with
  whether the row's cost plus that one is payable - `CastRequest.
  optional_costs` takes the keyword back.
- **`produces`** on a mana row, resolved on this board. The engine's field is
  the printed "Add ..." phrase by design; with Urza's Mine and Urza's
  Power-Plant controlled, Urza's Tower's "add {C}{C}{C} instead" is what an
  activation adds (CR 205.3i's land types, read by `ManaAbility.effective` the
  way `Game.activate_ability` reads them). When the two differ the row states
  the board's answer and keeps the printed one as `printed_produces`.
- **`activate_first`** on a cast row the engine calls unpayable only because
  the mana it needs sits behind a mana ability costing more than `{T}`.
  CR 118.3c: "Activating mana abilities is not mandatory, even if paying a
  cost is", so auto-tap never activates one - but a seat may, and then the
  cast is payable. The activation is performed on a throwaway copy of the
  game through `engine_api.activate_ability`, the same call `POST
  .../actions/activate` makes, and the row is `affordable: yes` naming the
  activations to make first only when the engine's own payment planner then
  pays the cost.
- **`improvise`** on a cast row the engine left `affordable: unknown` because
  "improvise could reduce this cost and is not evaluated". CR 702.126a taps an
  untapped artifact the caster controls "rather than pay" one generic mana, so
  the row is re-asked with the controller's untapped artifacts: the engine's
  own `ObjectOffer.why_not` says which qualify, one generic symbol comes off
  per artifact (`ManaCost.minus`), and `plan_mana_payment` pays the rest from
  every other source - never from an artifact already improvising, which is
  tapped once. A payable row reads `affordable: yes` naming the artifacts to
  pass back as `CastRequest.improvise`; an unpayable one gets the engine's own
  `no` back, without the "not evaluated" caveat.

A finished game (CR 104.1) has no legal actions at all.

Nothing here mutates the game it is handed.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from itertools import combinations, product
from typing import Any, NamedTuple
from uuid import UUID

from magic_cards_model.machines.abilities import CostKind, keyword_abilities
from magic_cards_model.machines.casting import (
    _BLIGHT_PHRASE,
    granted_cast_options,
    keyword_cast_options,
    kicker_costs,
    mandatory_additional_costs,
    marker_cast_options,
)
from magic_cards_model.machines.casting.permissions import play_permissions_on
from magic_cards_model.machines.cost import (
    ComponentKind,
    TotalCost,
    additional_cost_phrases,
    apply_modifications,
    mana_candidate_scan,
    pay_life_cost,
    plan_mana_payment,
    total_cost_for_phrase,
)
from magic_cards_model.machines.decisions import PendingDecision
from magic_cards_model.machines.keywords import off_zone_abilities
from magic_cards_model.machines.legal_actions import (
    _base_cost_options,
    _cast_action,
    _cost_affordability,
    _cost_strings,
    legal_actions,
)
from magic_cards_model.machines.objects_as_costs import has_improvise, improvise_offer
from magic_cards_model.machines.spell_grants import granted_affinity_reductions
from magic_cards_model.models import Action, CardState, Color, Game, Zone
from magic_cards_model.models.action import ActionKind, Affordability
from magic_cards_model.models.mana import ManaCost, ManaSpend, ManaSymbol, SymbolKind

from .board_scope import on_one_board
from .engine_api import (
    activate_ability,
    dry_run_copy,
    effective_production,
    unreadable_mode_notice,
    unreadable_modes,
    without_loyalty_mana_advice,
)
from .schemas import ActivateRequest

#: The printed cost pieces that never move the card they are on (CR 602.1a):
#: an ability made only of these has no CR 113.6m zone of its own to read.
_NO_ZONE_COST_KINDS = frozenset(
    {CostKind.MANA, CostKind.TAP, CostKind.UNTAP, CostKind.LOYALTY, CostKind.PAY_LIFE}
)

#: Marker for a component whose own `zone` field names where its card must be.
_COMPONENT_ZONE = object()

#: The cost components that move a chosen card out of a zone, and that zone:
#: a discard is always from hand (CR 701.9a), an exile from the component's
#: own `zone` ("Exile this card from your graveyard").
_SELF_MOVE_ZONE: dict[ComponentKind, Any] = {
    ComponentKind.DISCARD: Zone.HAND,
    ComponentKind.EXILE: _COMPONENT_ZONE,
}

#: The optional costs a keyword ability carries, each with the rule that
#: defines it and whether it may be paid more than once. One row per mechanic,
#: keyed by the keyword every card carrying it prints - the same spellings
#: `engine_api._announce_optional_costs` hands to `Casting.pay_kicker`/
#: `pay_replicate`/`pay_offspring`/`pay_gift`/`pay_harmonize`, to
#: `choose_modes(entwined=True)` and to `pay_escalate`. Blight is printed as a
#: sentence, not a keyword, and is read below. Escalate is not repeatable by
#: count: it is paid once per mode chosen beyond the first (CR 702.120a).
_OPTIONAL_COST_KEYWORDS: dict[str, tuple[str, bool]] = {
    "kicker": ("CR 702.33a", False),
    "multikicker": ("CR 702.33c", True),
    "replicate": ("CR 702.56a", True),
    "offspring": ("CR 702.175a", False),
    "gift": ("CR 702.174a", False),
    "entwine": ("CR 702.42a", False),
    "escalate": ("CR 702.120a", False),
    "harmonize": ("CR 702.180b", False),
}

#: The caveat `legal_actions._widen_for_object_costs` appends when improvise
#: is the only object cost it left unevaluated - removed once this module has
#: evaluated it.
_IMPROVISE_NOT_EVALUATED = (
    "improvise could reduce this cost and is not evaluated by this affordability check"
)

#: How many sources with a costlier mana ability, and how many activation
#: combinations of them, one enumeration tries. Every trial is a deep copy of
#: the game, and a real board holds one or two such sources.
_MAX_MANUAL_TRIALS = 16


#: The engine's keyword activation rows (an `ACTIVATE` with a `keyword` and no
#: `ability_index`, since none has an entry in `Game.activated_abilities`)
#: that a route of their own takes, keyed by that keyword: the served row's
#: `kind` names the route - `actions/equip` (CR 702.6a), `actions/level-up`
#: (CR 702.87a) and `actions/reconfigure` (CR 702.151a).
_KEYWORD_ROUTE_KINDS = {"Equip": "equip", "Level Up": "level_up", "Reconfigure": "reconfigure"}


def keyword_route_kind(action: Action) -> str | None:
    """The served `kind` of one of the engine's keyword activation rows
    (`_KEYWORD_ROUTE_KINDS`), or None for every other row."""
    if action.kind is not ActionKind.ACTIVATE or action.ability_index is not None:
        return None
    return _KEYWORD_ROUTE_KINDS.get(action.keyword or "")


def is_equip_row(action: Action) -> bool:
    """The engine's equip row (CR 702.6a): an `ACTIVATE` with `keyword="Equip"`
    and no `ability_index`, since equip has no entry in
    `Game.activated_abilities`."""
    return keyword_route_kind(action) == "equip"


def is_reconfigure_unattach_row(action: Action) -> bool:
    """CR 702.151a's second ability, "[Cost]: Unattach this permanent": the
    engine's `Reconfigure` row with no target slot. The attach row always
    carries its "another target creature you control" slot
    (`legal_actions._reconfigure_actions`), even when no creature is there to
    fill it. The one row the engine serves when the reconfigure cost cannot
    be read has neither a slot nor a cost, and is neither ability."""
    return (
        keyword_route_kind(action) == "reconfigure"
        and not action.target_slots
        and action.cost is not None
    )


@on_one_board
def legal_action_rows(
    game: Game, player: str, pending: PendingDecision | None
) -> tuple[list[Action], list[dict[str, Any]]]:
    """`player`'s legal actions, as engine `Action`s and as the JSON rows the
    api serves - the two lists index-aligned, so `app._attach_target_
    candidates` can still walk them together."""
    if game.is_over:
        return [], []
    actions = legal_actions(game, player, pending=pending)
    if pending is not None:
        return actions, [action.model_dump(mode="json") for action in actions]
    rows = _Rows(game, player)
    actions = [
        rows.as_loyalty_activation(rows.with_front_face_cost(action))
        for action in actions
        if rows.functions_where_it_is(action)
    ]
    charged = [rows.with_charged_cost(action) for action in actions]
    actions = [action for action, _ in charged]
    views = [action.model_dump(mode="json") for action in actions]
    for (action, charge), view in zip(charged, views, strict=True):
        route_kind = keyword_route_kind(action)
        if route_kind is not None:
            # CR 702.6a/702.87a/702.151a: the engine's own keyword activation
            # row, taken by its own route - the kind names that route.
            view["kind"] = route_kind
            if is_reconfigure_unattach_row(action):
                view["unattach"] = True
        view.update(charge)
        if action.kind is ActionKind.CAST:
            rows.add_optional_costs(action, view)
            rows.name_unreadable_modes(action, view)
        elif action.kind is ActionKind.ACTIVATE_MANA:
            rows.state_production(action, view)
    for action, view in zip(actions, views, strict=True):
        if action.kind is ActionKind.CAST:
            rows.offer_manual_mana(action, view)
            rows.offer_improvise(action, view)
        if view.get("unaffordable_reason"):
            view["unaffordable_reason"] = without_loyalty_mana_advice(
                game, view["unaffordable_reason"]
            )
    return actions, views


#: How far `charge_schedule` walks X looking for the point the charge settles.
#: A floor is three or so and a reduction a handful of mana, so this is never
#: reached on a real board; past it the row fails closed.
_MAX_X_WALK = 64


class ChargeSchedule(NamedTuple):
    """What a cast is charged across every X (`charge_schedule`)."""

    listed: list[ManaCost]
    """The charge at X = 0, 1, ... up to the first X `cost`/`words` covers."""
    cost: ManaCost
    """The charge from there on, X kept - meaningful only if `words` is None."""
    words: str | None
    """The charge from there on in words, when no one mana cost says it."""


def charge_schedule(
    printed: ManaCost,
    increases: list[ManaCost],
    reductions: list[ManaCost],
    floor: int | None,
) -> ChargeSchedule:
    """`Casting.total_cost`'s mana arithmetic, `apply_modifications(printed.
    with_x(x), ...)`, laid out over every X.

    CR 107.3a: X is announced before CR 601.2f determines the total cost, so
    an increase lands on the cost X has already made and a floor or a
    generic reduction reads it. Past some X the charge settles into adding
    each X symbol's one generic mana per X: the increases and the coloured
    part of a reduction do not depend on X, a generic reduction stops
    growing once the generic mana covers it, and a floor stops applying once
    the cost reaches it. The first X one step of which grows that way is that
    point - a step smaller than that means one of the two is still biting.
    The X below it are `listed`; from it on the charge is one cost with X in
    it, unless the reduction ate into X's own mana, which no mana cost can
    say - then `words` says it (`{X}{R} less {1}`).

    A cost with no X settles at X = 0, so `cost` is simply the charge."""

    def charged(x: int) -> ManaCost:
        return apply_modifications(printed.with_x(x), increases, reductions, floor=floor)

    per_x = printed.x_count
    for settled in range(_MAX_X_WALK):
        here, there = charged(settled), charged(settled + 1)
        if _generic(there) == _generic(here) + per_x and _coloured(there) == _coloured(here):
            break
    else:
        raise ValueError(f"the charge for {printed} does not settle by X={_MAX_X_WALK}")
    listed = [charged(x) for x in range(settled)]
    if not per_x:
        return ChargeSchedule(listed, here, None)
    xs = tuple(symbol for symbol in printed.symbols if symbol.kind is SymbolKind.VARIABLE)
    rest = tuple(symbol for symbol in here.symbols if symbol.kind is not SymbolKind.GENERIC)
    offset = _generic(here) - per_x * settled
    if offset < 0:
        return ChargeSchedule(listed, here, f"{ManaCost(symbols=xs + rest)} less {{{-offset}}}")
    generic = (ManaSymbol(kind=SymbolKind.GENERIC, amount=offset),) if offset else ()
    return ChargeSchedule(listed, ManaCost(symbols=xs + generic + rest), None)


def _generic(cost: ManaCost) -> int:
    return sum(symbol.amount for symbol in cost.symbols if symbol.kind is SymbolKind.GENERIC)


def _coloured(cost: ManaCost) -> list[str]:
    return sorted(str(symbol) for symbol in cost.symbols if symbol.kind is not SymbolKind.GENERIC)


def _cost_text(mana: ManaCost, parts: list[str]) -> tuple[str | None, str | None]:
    """`legal_actions._cost_strings` for a mana part and the text of the
    other cost parts - `str(TotalCost)`'s own joining."""
    free = not mana.converted and not mana.x_count and not parts
    pieces = ([str(mana)] if mana.converted or mana.x_count else []) + parts
    return (None if free else ", ".join(pieces) or "{0}"), (str(mana) if mana.symbols else None)


def _symbols(colors: list[Color]) -> str:
    return "".join(f"{{{color.value}}}" for color in colors)


def front_face_cost(state: CardState) -> ManaCost | None:
    """The front face's mana cost of a card whose printing leaves the top-level
    cost blank (a `transform` or `modal_dfc` layout), or None - the same
    fallback `Casting.base_cost` makes."""
    if state.card.mana_cost:
        return None
    face = state.card.front_face
    if face is None or not face.mana_cost:
        return None
    cost = ManaCost.parse(face.mana_cost)
    return cost if cost.symbols else None


class _Rows:
    """One enumeration's worth of shared, lazily built work."""

    def __init__(self, game: Game, player: str) -> None:
        self.game = game
        self.player = player
        self._scan: list[Any] | None = None
        self._boards: list[tuple[Game, list[dict[str, Any]]]] | None = None

    @property
    def scan(self) -> list[Any]:
        if self._scan is None:
            self._scan = mana_candidate_scan(
                self.game.battlefield, game=self.game, payer=self.player
            )
        return self._scan

    def _card(self, card_id: UUID | None) -> CardState | None:
        if card_id is None:
            return None
        found = self.game.find_by_id(card_id)
        return found if isinstance(found, CardState) else None

    # -- a double-faced card's front face -------------------------------------

    def with_front_face_cost(self, action: Action) -> Action:
        if (
            action.kind is not ActionKind.CAST
            or action.mana_cost is not None
            or action.spell_face is not None
            or action.alternative_cost is not None
            or action.keyword is not None
        ):
            return action
        card = self._card(action.card_id)
        cost = front_face_cost(card) if card is not None else None
        if card is None or cost is None:
            return action
        rebuilt = _cast_action(
            self.game,
            self.player,
            card,
            rule=action.rule,
            keyword=None,
            alternative_cost=None,
            total=TotalCost.of(cost),
            candidate_scan=self.scan,
            spell_face=None,
            splice_options=action.splice_options,
        )
        if cost.x_count and not rebuilt.modes and rebuilt.x_range is None:
            # CR 107.3a: the X is on the face, where `_cast_action`'s own
            # top-level `{X}` check does not look.
            rebuilt = rebuilt.model_copy(update={"x_range": (0, None)})
        return rebuilt

    # -- where an ability functions (CR 113.6, CR 602.2) ------------------------

    def functions_where_it_is(self, action: Action) -> bool:
        """Whether an activation row's ability functions in the zone its card
        is in, and belongs to this seat.

        CR 113.6b: "An ability that states which zones it functions in
        functions only from those zones", and CR 113.6m: "An ability whose
        cost or effect specifies that it moves the object it's on out of a
        particular zone functions only in that zone". The zone is the engine's
        own reading of the ability - `OffZoneAbility.zone` for an off-zone row,
        and the cost components `Game.activation_cost` builds for a battlefield
        row, whose self-exile or self-discard names where the card has to be.
        CR 602.2: "Only an object's controller (or its owner, if it doesn't
        have a controller) can activate its activated ability" - CR 108.4a's
        owner for a card in exile, which the engine's enumeration offers to
        every seat alike."""
        if action.kind is ActionKind.ACTIVATE_OFF_ZONE:
            card = self._card(action.card_id)
            if card is None or action.ability_index is None:
                return True
            if card.controller_or_owner not in (None, self.player):
                return False
            pool = off_zone_abilities(card.card)
            if not 0 <= action.ability_index < len(pool):
                return True
            return pool[action.ability_index].zone is card.zone
        if action.kind not in (ActionKind.ACTIVATE, ActionKind.ACTIVATE_MANA):
            return True
        permanent = self._card(action.card_id)
        if permanent is None or action.ability_index is None:
            return True
        abilities = list(self.game.activated_abilities(permanent))
        if not 0 <= action.ability_index < len(abilities):
            return True
        ability = abilities[action.ability_index]
        zone = getattr(ability, "zone", None)
        if zone is not None and zone is not permanent.zone:
            return False
        if all(
            piece.kind in _NO_ZONE_COST_KINDS for piece in getattr(ability, "costs", None) or []
        ):
            return True
        try:
            total = self.game.activation_cost(permanent, action.ability_index, self.player)
        except ValueError:
            return True
        for component in total.components:
            moved_from = _SELF_MOVE_ZONE.get(component.kind)
            if moved_from is None:
                continue
            origin = component.zone if moved_from is _COMPONENT_ZONE else moved_from
            if origin is not permanent.zone and any(
                card.id == permanent.id for card in component.cards
            ):
                return False
        return True

    # -- a loyalty ability is never a mana ability (CR 605.1a) --------------------

    def as_loyalty_activation(self, action: Action) -> Action:
        """CR 605.1a: an activated ability is a mana ability only if "it's not
        a loyalty ability". The engine's enumeration keys `ACTIVATE_MANA` on
        the ability adding mana alone, so Ugin, Eye of the Storms' `0: Add
        {C}{C}{C}` came out a mana row - it uses the stack like any other
        loyalty ability (CR 606.3)."""
        if action.kind is not ActionKind.ACTIVATE_MANA or action.ability_index is None:
            return action
        permanent = self._card(action.card_id)
        if permanent is None:
            return action
        abilities = list(self.game.activated_abilities(permanent))
        if not 0 <= action.ability_index < len(abilities):
            return action
        if getattr(abilities[action.ability_index], "loyalty", None) is None:
            return action
        return action.model_copy(update={"kind": ActionKind.ACTIVATE})

    # -- the cost the cast will charge (CR 601.2f) --------------------------------

    def with_charged_cost(self, action: Action) -> tuple[Action, dict[str, Any]]:
        """What a charged row's view gains - `printed_cost`, and `x_costs` on
        an X row - and the row with an X cost restated for every X.

        CR 601.2f: "Some effects may increase or reduce the cost to pay". The
        engine's enumeration prices and judges a cast with every increase,
        reduction and floor `Casting.total_cost` charges, but says neither
        what was printed nor, on an X row, what each X is charged: it cannot
        apply a floor to an X nobody has announced. Those come from the
        printed cost (`_printed_total`) and `charge_schedule`, which runs the
        same arithmetic at each X."""
        if action.kind is not ActionKind.CAST:
            return action, {}
        card = self._card(action.card_id)
        if card is None:
            return action, {}
        try:
            increases, reductions, floor = self.game.static_cost_modifiers_for(card, self.player)
            reductions = [
                *reductions,
                *granted_affinity_reductions(self.game, card, self.player, card.zone),
            ]
            own = self.game.cost_reduction_for(card, self.player)
        except ValueError:
            return action, {}
        if own.symbols:
            reductions.append(own)
        if not increases and not reductions and floor is None:
            return action, {}
        total = self._printed_total(action, card, increases, reductions, floor)
        if total is None:
            if "{X}" not in (action.mana_cost or ""):
                return action, {}
            return action.model_copy(
                update={
                    "affordable": Affordability.UNKNOWN,
                    "unaffordable_reason": (
                        "this row's cost matches none of the card's cast options, so what "
                        "each X is charged (CR 601.2f) is not judged here"
                    ),
                    "pays_with": (),
                }
            ), {}
        printed = total.mana
        schedule = charge_schedule(printed, increases, reductions, floor)
        if not schedule.listed and schedule.words is None and str(schedule.cost) == str(printed):
            return action, {}
        parts = [str(component) for component in total.components]
        extra: dict[str, Any] = {"printed_cost": _cost_strings(total)[0] or "{0}"}
        if schedule.listed:
            extra["x_costs"] = [
                dict(zip(("x", "cost", "mana_cost"), (x, *_cost_text(mana, parts)), strict=True))
                for x, mana in enumerate(schedule.listed)
            ]
        if schedule.words is None:
            cost, mana_cost = _cost_text(schedule.cost, parts)
            return action.model_copy(update={"cost": cost, "mana_cost": mana_cost}), extra
        return action.model_copy(
            update={
                "cost": ", ".join([schedule.words, *parts]),
                "mana_cost": None,
                "affordable": Affordability.UNKNOWN,
                "unaffordable_reason": "X has not been announced yet (CR 107.3a)",
                "pays_with": (),
            }
        ), extra

    def _printed_total(
        self,
        action: Action,
        card: CardState,
        increases: list[ManaCost],
        reductions: list[ManaCost],
        floor: int | None,
    ) -> TotalCost | None:
        """The unmodified `TotalCost` a cast row was priced from, mandatory
        additional costs included: the one of the card's cast options that,
        charged as `legal_actions._cast_action` charges it, prints the row's
        own strings - `None` when none does."""
        base = [
            TotalCost.of(mana)
            for face, mana in _base_cost_options(card)
            if face == action.spell_face
        ]
        front = front_face_cost(card)
        if front is not None and action.spell_face is None:
            base.append(TotalCost.of(front))
        # CR 107.3b: a cost of nothing (a free grant) is `TotalCost()`, as
        # `legal_actions._cast_actions` prices it.
        others: list[TotalCost] = []
        for option in [
            *keyword_cast_options(card.card),
            *marker_cast_options(card),
            *(
                granted.option
                for granted in granted_cast_options(self.game, card, self.player, card.zone)
            ),
        ]:
            if option.pays_mana_cost:
                continue
            total = option.cost or TotalCost()
            if option.pays_life_for_mana_value:
                life = pay_life_cost(
                    int(card.mana_value or 0),
                    payer=self.player,
                    description="pay life equal to its mana value",
                )
                total = TotalCost(mana=total.mana, components=[*total.components, life])
            others.append(total)
        others.extend(
            alternative.cost or TotalCost()
            for alternative in self.game.alternative_costs_for(card, self.player)
        )
        hand = list(base)
        for permission in play_permissions_on(self.game, card):
            surcharge = permission.cost_increase or ManaCost()
            if permission.pays_mana_cost:
                base.extend(TotalCost.of(option.mana.plus(surcharge)) for option in hand)
            else:
                others.append(TotalCost.of(surcharge))
        plain = action.keyword is None and action.alternative_cost is None
        x_announced = "{X}" in (card.card.mana_cost or "") or any(
            re.search(r"\bX\b", phrase) for phrase in additional_cost_phrases(card.card)
        )
        try:
            extras = mandatory_additional_costs(
                card,
                self.player,
                None,
                primary_alternatives=None
                if x_announced
                else self.game.or_cost_choices_for_judging(card, self.player),
            )
        except ValueError:
            extras = []
        for option in base + others if plain else others + base:
            mana, components = option.mana, list(option.components)
            for extra in extras:
                mana = mana.plus(extra.mana) if extra.mana.symbols else mana
                components.extend(
                    component
                    for component in extra.components
                    if not component.variable_count or component.kind is ComponentKind.REVEAL
                )
            shown = apply_modifications(
                mana, increases, reductions, floor=None if mana.x_count else floor
            )
            if _cost_strings(TotalCost(mana=shown, components=components)) == (
                action.cost,
                action.mana_cost,
            ):
                return TotalCost(mana=mana, components=components)
        return None

    # -- modes the engine cannot read (CR 700.2a) --------------------------------

    def name_unreadable_modes(self, action: Action, view: dict[str, Any]) -> None:
        card = self._card(action.card_id)
        if card is None or not action.modes:
            return
        unreadable = unreadable_modes(card)
        if unreadable:
            view["unreadable_modes"] = [
                {
                    "mode_number": mode.number,
                    "text": mode.text,
                    "notice": unreadable_mode_notice(card, mode),
                }
                for mode in unreadable
            ]

    # -- optional additional costs ------------------------------------------------

    def add_optional_costs(self, action: Action, view: dict[str, Any]) -> None:
        if action.spell_face is not None:
            return
        card = self._card(action.card_id)
        if card is None:
            return
        face = card.up_face_name
        offers: list[dict[str, Any]] = []
        for ability in keyword_abilities(card.card):
            known = _OPTIONAL_COST_KEYWORDS.get(ability.canonical.lower())
            if known is None or (face is not None and ability.face != face):
                continue
            rule, repeatable = known
            costs = kicker_costs(card.card) if ability.canonical.lower() == "kicker" else []
            if len(costs) > 1:
                # CR 702.33b: "Kicker [cost 1] and/or [cost 2]" is two kicker
                # costs, each announced on its own - one offer each, named back
                # by `OptionalCostChoice.cost`.
                for cost in costs:
                    offers.append(
                        {
                            "keyword": ability.keyword,
                            "rule": rule,
                            "cost": cost,
                            "repeatable": False,
                            **_UNDERSTOOD,
                            **self._affordable_with(action, card, ability.keyword, cost),
                        }
                    )
                continue
            offer: dict[str, Any] = {
                "keyword": ability.keyword,
                "rule": rule,
                "cost": ability.cost,
                "repeatable": repeatable,
                **_UNDERSTOOD,
            }
            if ability.canonical.lower() == "gift":
                # CR 702.174a: the cost is choosing an opponent - nothing to pay.
                offer["affordable"] = view["affordable"]
                offer["unaffordable_reason"] = view.get("unaffordable_reason")
            elif ability.canonical.lower() == "harmonize":
                if (action.keyword or "").lower() != "harmonize":
                    continue
                offer.update(self._harmonize_tap(view))
            else:
                offer.update(self._affordable_with(action, card, ability.keyword, ability.cost))
            offers.append(offer)
        for phrase in additional_cost_phrases(card.card):
            match = _BLIGHT_PHRASE.match(phrase)
            if match is None:
                continue
            offers.append(
                {
                    "keyword": "Blight",
                    "rule": "CR 701.68a",
                    "cost": f"blight {match.group('n')}",
                    "repeatable": False,
                    **_UNDERSTOOD,
                    "affordable": Affordability.UNKNOWN.value,
                    "unaffordable_reason": (
                        "the creature blighted is named as the spell is cast (CR 701.68a) - "
                        "pass its id in the optional cost's choosing"
                    ),
                }
            )
        offers.extend(_unreadable_offers(action, offers))
        if offers:
            view["optional_costs"] = offers

    @staticmethod
    def _harmonize_tap(view: dict[str, Any]) -> dict[str, Any]:
        """CR 702.180a's "tapping up to one untapped creature you control",
        chosen as the harmonize cost is (CR 702.180b). The harmonize cost
        itself is this row's `cost`; the tap only reduces it, by the tapped
        creature's power, so it is priced by which creature is named."""
        if view["affordable"] == Affordability.YES.value:
            return {"cost": None, "affordable": Affordability.YES.value}
        return {
            "cost": None,
            "affordable": Affordability.UNKNOWN.value,
            "unaffordable_reason": (
                "tapping an untapped creature you control reduces this cost by its power "
                "(CR 702.180a) - pass its id in the optional cost's choosing"
            ),
        }

    def _affordable_with(
        self, action: Action, card: CardState, keyword: str, printed: str | None
    ) -> dict[str, Any]:
        extra = total_cost_for_phrase(printed or "", self.player)
        if extra is None:
            return {
                "affordable": Affordability.UNKNOWN.value,
                "unaffordable_reason": (
                    f"{card.name}'s {keyword} cost {printed!r} could not be read"
                ),
            }
        if (
            action.x_range is not None
            or (action.mana_cost is not None and action.cost != action.mana_cost)
            or (action.mana_cost is None and "less {" in (action.cost or ""))
        ):
            return {
                "affordable": Affordability.UNKNOWN.value,
                "unaffordable_reason": (
                    f"this row's cost {action.cost} is not judged here with {keyword} added"
                ),
            }
        combined = TotalCost(
            mana=ManaCost.parse(action.mana_cost or "").plus(extra.mana),
            components=list(extra.components),
        ).assign_payer(self.player)
        status, reason, _ = _cost_affordability(
            self.game,
            self.player,
            combined,
            self.scan,
            spend=ManaSpend.casting(card.card, zone=card.zone),
        )
        return {"affordable": status.value, "unaffordable_reason": reason}

    # -- what a mana ability makes on this board --------------------------------

    def state_production(self, action: Action, view: dict[str, Any]) -> None:
        permanent = self._card(action.card_id)
        if permanent is None or action.ability_index is None or action.produces is None:
            return
        abilities = list(self.game.activated_abilities(permanent))
        if not 0 <= action.ability_index < len(abilities):
            return
        mana = abilities[action.ability_index].mana
        if mana is None or mana.amount_from_devotion:
            return
        try:
            options, any_color = effective_production(self.game, permanent, mana)
        except ValueError:
            return
        if any_color or len(options) != 1:
            return
        made = _symbols(options[0])
        if made and made != action.produces:
            view["printed_produces"] = action.produces
            view["produces"] = made

    # -- a cast payable once a costlier mana ability is activated --------------

    def offer_manual_mana(self, action: Action, view: dict[str, Any]) -> None:
        if (
            view.get("affordable") != Affordability.NO.value
            or action.x_range is not None
            or not action.mana_cost
            or action.cost != action.mana_cost
        ):
            return
        card = self._card(action.card_id)
        if card is None:
            return
        cost = ManaCost.parse(action.mana_cost)
        if cost.x_count:
            return  # CR 107.3a: left as an `x_range` row is; a modal X cast has none
        spend = ManaSpend.casting(card.card, zone=card.zone)
        for board, steps in self._manual_boards():
            plan = plan_mana_payment(
                cost, board.battlefield, game=board, payer=self.player, spend=spend
            )
            if plan is not None:
                view["affordable"] = Affordability.YES.value
                view["unaffordable_reason"] = None
                view["activate_first"] = steps
                return

    # -- a cast payable once untapped artifacts improvise (CR 702.126a) ---------

    def offer_improvise(self, action: Action, view: dict[str, Any]) -> None:
        reason = view.get("unaffordable_reason") or ""
        if (
            view.get("affordable") != Affordability.UNKNOWN.value
            or _IMPROVISE_NOT_EVALUATED not in reason
            or action.keyword is not None
            or action.alternative_cost is not None
            or not action.mana_cost
            or action.cost != action.mana_cost
        ):
            return
        card = self._card(action.card_id)
        if card is None or not has_improvise(card.card):
            return
        engine_reason = reason.replace(f"; {_IMPROVISE_NOT_EVALUATED}", "").replace(
            _IMPROVISE_NOT_EVALUATED, ""
        )
        cost = ManaCost.parse(action.mana_cost)
        if cost.x_count:
            cost = cost.with_x(0)  # CR 107.3: the row is the cheapest announcement
        artifacts = self._improvisers()
        spend = ManaSpend.casting(card.card, zone=card.zone)
        for count in range(min(cost.generic, len(artifacts)), 0, -1):
            chosen = artifacts[:count]
            tapped = {artifact.id for artifact in chosen}
            plan = plan_mana_payment(
                cost.minus(ManaCost.parse(f"{{{count}}}")),
                [source for source in self.game.battlefield if source.id not in tapped],
                game=self.game,
                payer=self.player,
                spend=spend,
            )
            if plan is not None:
                view["affordable"] = Affordability.YES.value
                view["unaffordable_reason"] = None
                view["improvise"] = [str(artifact.id) for artifact in chosen]
                return
        view["affordable"] = Affordability.NO.value
        view["unaffordable_reason"] = engine_reason or (
            f"neither your mana sources nor your untapped artifacts can pay {cost}"
        )

    def _improvisers(self) -> list[CardState]:
        """The artifacts CR 702.126a lets this player tap for improvise, by the
        engine's own `ObjectOffer.why_not`, those that make no mana first - an
        artifact with a mana ability could pay a coloured symbol instead."""
        offer = improvise_offer()
        eligible = [
            permanent
            for permanent in self.game.permanents_controlled_by(self.player)
            if offer.why_not(permanent, self.player, self.game) is None
        ]
        return sorted(
            eligible,
            key=lambda permanent: any(
                ability.mana is not None for ability in self.game.activated_abilities(permanent)
            ),
        )

    def _manual_boards(self) -> list[tuple[Game, list[dict[str, Any]]]]:
        if self._boards is None:
            self._boards = list(self._build_manual_boards())
        return self._boards

    def _build_manual_boards(self) -> Iterator[tuple[Game, list[dict[str, Any]]]]:
        by_source: dict[UUID, list[tuple[int, str | None, Color | None]]] = {}
        for source_id, index, cost, color in self._manual_activations():
            by_source.setdefault(source_id, []).append((index, cost, color))
        trials = 0
        for size in (1, 2):
            for sources in combinations(list(by_source), size):
                for picks in product(*(by_source[source] for source in sources)):
                    if trials >= _MAX_MANUAL_TRIALS:
                        return
                    trials += 1
                    built = self._activate_on_a_copy(list(zip(sources, picks, strict=True)))
                    if built is not None:
                        yield built

    def _manual_activations(self) -> Iterator[tuple[UUID, int, str | None, Color | None]]:
        """Every untapped source's mana ability whose cost is `{T}` plus mana
        (or mana alone) - the ones auto-tap leaves alone (CR 118.3c) and that
        need no other choice to activate - once per colour it could be made
        to add."""
        for permanent in self.game.permanents_controlled_by(self.player):
            if permanent.tapped:
                continue
            for index, ability in enumerate(self.game.activated_abilities(permanent)):
                mana = ability.mana
                if mana is None or ability.loyalty is not None:
                    continue
                kinds = {piece.kind for piece in ability.costs}
                if kinds == {CostKind.TAP} or not kinds <= {CostKind.TAP, CostKind.MANA}:
                    continue
                if self.game.why_cannot_activate(permanent, index, self.player) is not None:
                    continue
                for color in self._colour_choices(permanent, index, mana):
                    yield permanent.id, index, ability.cost, color

    def _colour_choices(self, permanent: CardState, index: int, mana: Any) -> list[Color | None]:
        try:
            options, any_color = effective_production(self.game, permanent, mana)
        except ValueError:
            return []
        if any_color or mana.any_color_mixed:
            # "N mana in any combination" tried one colour at a time, as an
            # any-colour source is - the engine fills in its own count.
            return list(self.game.mana_color_options(permanent, index, self.player))
        if len(options) == 1:
            return [None]
        # One colour names one printed option only when that option is one mana.
        return [option[0] for option in options if len(option) == 1]

    def _activate_on_a_copy(
        self, picks: list[tuple[UUID, tuple[int, str | None, Color | None]]]
    ) -> tuple[Game, list[dict[str, Any]]] | None:
        probe = dry_run_copy(self.game)
        steps: list[dict[str, Any]] = []
        for source_id, (index, cost, color) in picks:
            source = probe.find_by_id(source_id)
            if not isinstance(source, CardState) or source.tapped:
                return None
            others = [
                other.id
                for other in probe.permanents_controlled_by(self.player)
                if other.id != source_id and not other.tapped
            ]
            before = dict(probe.player(self.player).mana_pool.floating)
            outcome = activate_ability(
                probe,
                ActivateRequest(
                    player=self.player,
                    card_id=source_id,
                    ability_index=index,
                    color=color.value if color is not None else None,
                    mana_sources=list(others),
                ),
            )
            if not outcome.allowed:
                return None
            after = probe.player(self.player).mana_pool.floating
            added = [
                color_added
                for color_added in Color
                for _ in range(after.get(color_added, 0) - before.get(color_added, 0))
            ]
            step: dict[str, Any] = {
                "card_id": str(source_id),
                "name": source.name,
                "ability_index": index,
                "cost": cost,
                "adds": _symbols(added),
            }
            if color is not None:
                step["color"] = color.value
            steps.append(step)
        return probe, steps


#: The offer rows above carry `understood: True` by construction: each one is
#: a mechanic this api knows how to hand back (`engine_api.
#: _announce_optional_costs` has a door for every keyword in
#: `_OPTIONAL_COST_KEYWORDS`, and for blight's own sentence).
_UNDERSTOOD = {"understood": True}


def _unreadable_offers(action: Action, offers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The CR 601.2b optional additional costs the engine printed on this
    action that the loop above did not offer - `Action.additional_cost_options`
    minus what this api already knows how to announce.

    What is left is the loud case, and the reason this exists: a printed
    optional cost this engine cannot charge (no keyword to name back,
    `understood: false` off the engine's own enumeration). Dropping
    it would show a seat a cast row that reads exactly like a card with no
    optional cost at all, and the standing preference here is failing closed
    with a notice over a silent omission - the same shape
    `Action.restriction_understood` already gets for an unread CR 106.6
    sentence.

    Matched by keyword, case-insensitively, so the moment the engine learns a
    new optional cost keyword it arrives on the row whether or not this api's
    own `_OPTIONAL_COST_KEYWORDS` has caught up; a keyword-less entry is
    matched on its printed phrase instead.
    """
    named = {str(offer["keyword"]).lower() for offer in offers}
    printed = {str(offer.get("cost") or "").lower() for offer in offers}
    extra: list[dict[str, Any]] = []
    for option in action.additional_cost_options:
        if option.keyword is not None:
            if option.keyword.lower() in named:
                continue
        elif option.cost.lower() in printed:
            continue
        extra.append(
            {
                "keyword": option.keyword.capitalize() if option.keyword else None,
                "rule": option.rule,
                "cost": option.cost,
                "repeatable": option.repeatable,
                "understood": option.understood,
                "affordable": Affordability.UNKNOWN.value,
                "unaffordable_reason": (
                    "this engine cannot charge this printed optional additional cost "
                    f"({option.rule}) - it is listed rather than hidden, but naming it on "
                    "a cast is not available here"
                )
                if not option.understood
                else None,
            }
        )
    return extra
