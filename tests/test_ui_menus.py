"""`ui/menus.js` - the pure half of "a click opened a choice; where does it go".

Three questions, all answerable without a DOM (the `ui/board_layout.js` and
`ui/app.js` `bootTarget` seams are the pattern):

1. **which surface** a given choice is presented on. A choice that is *about a
   card* (which way to cast it, which of its abilities, which colour a land
   taps for, which player an attacker is aimed at) is a short list anchored
   over that card. The in-flight announcement is not: it has
   several steps, and it has to stay on screen while the player clicks
   targets on the board, so it is a panel in the control ribbon. A question
   the *game* is asking this seat is turn-scoped and belongs in the one
   prompt box that already asks everything.
2. **which items** a card-scoped menu offers, in order - so the list a click
   produces is decided in one place rather than inline in a handler.
3. **where an anchored menu is positioned**, as arithmetic over rectangles.
   This is the one the owner's complaint is actually about: a menu opened on
   a card in the hand row (the bottom of the window) used to be placed below
   it in document coordinates, which pushed the document taller than the
   viewport and gave the page a vertical scrollbar it did not have. The
   contract asserted here is that the returned box is always inside the
   viewport, so opening one can never change the page's geometry.

No CR number is cited anywhere in this file. Nothing in the Comprehensive
Rules says where a client draws its menus, so the surface split needs none -
and the session that wrote this had no `knowledge_search` available, so no
rule number for the announcement sequence is restated here either
(`ui/style.css`'s `.casting-strip` note already carries the one this repo
verified when that panel was written).
"""

from __future__ import annotations

import re
from pathlib import Path

from conftest import add_card, find, state
from synthetic_cards_testkit import UNREADABLE_MODE
from ui_node import requires_node, run_module

from magic_cards_model_api.store import store

pytestmark = requires_node

UI = Path(__file__).resolve().parents[1] / "ui"


def call(expression, **bindings):
    return run_module("menus.js", expression, **bindings)


# --------------------------------------------------------------- surfaces ---


def test_card_scoped_choices_get_an_anchored_popover():
    kinds = ["hand_actions", "abilities", "mana_colour", "defender"]
    assert call("kinds.map((k) => m.surfaceForChoice(k))", kinds=kinds) == ["popover"] * 4


def test_the_in_flight_announcement_gets_the_ribbon_panel():
    assert call('m.surfaceForChoice("announcement")') == "ribbon"


def test_turn_scoped_questions_get_the_prompt_box():
    kinds = ["decision", "pregame", "combat", "game_over"]
    assert call("kinds.map((k) => m.surfaceForChoice(k))", kinds=kinds) == ["prompt"] * 4


def test_an_unknown_choice_kind_has_no_surface():
    assert call('m.surfaceForChoice("something-new")') is None


# ------------------------------------------------- plan -> choice mapping ---


def test_a_hand_card_menu_is_a_card_scoped_popover():
    plan = {"kind": "menu", "isLand": False, "specials": ["flashback"], "cycling": []}
    assert call("m.choiceForPlan(plan)", plan=plan) == {
        "kind": "hand_actions",
        "surface": "popover",
    }


def test_a_permanent_with_several_abilities_is_a_card_scoped_popover():
    plan = {"kind": "menu", "abilities": [{"index": 0, "text": "tap"}], "vehicle": False}
    assert call("m.choiceForPlan(plan)", plan=plan) == {"kind": "abilities", "surface": "popover"}


def test_pinning_a_land_and_aiming_an_attacker_are_card_scoped():
    assert call('m.choiceForPlan({kind: "pin"})') == {"kind": "mana_colour", "surface": "popover"}
    assert call('m.choiceForPlan({kind: "attack"})') == {"kind": "defender", "surface": "popover"}


def test_crew_picked_from_a_menu_stages_in_the_ribbon():
    """Crew is not a plan a click produces - it is a key picked out of a
    Vehicle's own menu - and what it begins is the in-flight announcement,
    which is the ribbon panel's, not a menu's. The row survives the confirm
    dialog unchanged: `cast` and `activate` open a confirm *first* and stage
    in the ribbon only once it is picked."""
    assert call('m.choiceForPlan({kind: "crew"})') == {
        "kind": "announcement",
        "surface": "ribbon",
    }


def test_station_picked_from_a_menu_stages_in_the_ribbon():
    """Station, like Crew, is a key picked out of the permanent's own menu
    and what it begins is the in-flight announcement."""
    assert call('m.choiceForPlan({kind: "station"})') == {
        "kind": "announcement",
        "surface": "ribbon",
    }


def test_a_station_permanent_adds_station_after_crew():
    plan = {"kind": "menu", "abilities": [], "vehicle": True, "station": True}
    card = {"id": "p1", "name": "Some Spacecraft", "abilities": []}
    assert call("m.abilityMenuItems(plan, card)", plan=plan, card=card) == [
        {"key": "crew", "label": "Crew", "sublabel": "", "match": None},
        {"key": "station", "label": "Station", "sublabel": "", "match": None},
    ]


def test_every_action_click_opens_a_confirm_and_a_selection_click_opens_nothing():
    """T5, and the literal inverse of what this case used to assert. A click
    that *acts* - playing a land, casting, activating the one ability a
    permanent has - no longer fires on the click: it opens the same anchored
    picker a multi-ability permanent already opened, with one option in it,
    and that single-option popover IS the confirm.

    A click that *selects* is untouched, and that is the other half of the
    contract: picking a target, cancelling, toggling a blocker into the
    combat draft and a click on a card with nothing to do all still open
    nothing at all. A confirm on a target pick would make a three-target
    spell a nine-click affair."""
    acting = ["land", "cast", "activate"]
    assert (
        call("kinds.map((k) => m.choiceForPlan({kind: k}).surface)", kinds=acting)
        == ["popover"] * 3
    )
    assert call('m.choiceForPlan({kind: "land"})') == {
        "kind": "hand_actions",
        "surface": "popover",
    }
    assert call('m.choiceForPlan({kind: "cast"})') == {
        "kind": "hand_actions",
        "surface": "popover",
    }
    assert call('m.choiceForPlan({kind: "activate"})') == {
        "kind": "abilities",
        "surface": "popover",
    }
    for kind in ("target", "cancel", "block", "none"):
        assert call("m.choiceForPlan({kind: k})", k=kind) is None


def test_a_play_permission_is_an_action_click_and_names_the_same_popover():
    """A dynamic play permission (cascade's hit, suspend's own third ability)
    begins a cast out of exile or a graveyard, so it ACTS - and it is wired
    to the board itself (`#permitted-row`, the zone ribbon) as much as to the
    zones modal. It gets the confirm every other action click gets, on the
    surface a card-scoped choice already had."""
    assert call('m.choiceForPlan({kind: "permission"})') == {
        "kind": "hand_actions",
        "surface": "popover",
    }


# ------------------------------------------------------------ menu items ---


def test_a_land_with_cycling_offers_play_first_then_cycle():
    # `index` is what `serialize._special_actions` actually prints on a
    # cycling offer, and it is the `ability_index` the engine's own
    # `activate_off_zone` row carries - so the item can name the row it is.
    offer = {"index": 0, "keyword": "Cycling", "cost": "{2}"}
    plan = {"kind": "menu", "isLand": True, "specials": [], "cycling": [offer]}
    card = {"id": "c1", "name": "Lonely Sandbar", "special_actions": {"cycling": [offer]}}
    assert call("m.handMenuItems(plan, card)", plan=plan, card=card) == [
        {
            "key": "play",
            "label": "Play",
            "sublabel": "",
            "match": {"card_id": "c1", "kind": "play_land", "ability_index": None},
        },
        {
            "key": "cycle",
            "label": "Cycle",
            "sublabel": "{2}",
            "match": {"card_id": "c1", "kind": "activate_off_zone", "ability_index": 0},
        },
    ]


def test_a_spell_with_a_special_action_offers_cast_first_then_the_special():
    plan = {"kind": "menu", "isLand": False, "specials": ["suspend"], "cycling": []}
    card = {"id": "c2", "name": "Rift Bolt", "special_actions": {"suspend": {"cost": "{R}"}}}
    assert call("m.handMenuItems(plan, card)", plan=plan, card=card) == [
        {
            "key": "cast",
            "label": "Cast",
            "sublabel": "",
            "match": {"card_id": "c2", "kind": "cast", "ability_index": None},
        },
        {
            "key": "special:suspend",
            "label": "Suspend",
            "sublabel": "{R}",
            "match": {"card_id": "c2", "kind": "suspend", "ability_index": None},
        },
    ]


def test_a_permission_offers_one_cast_item_keyed_to_the_engines_own_row():
    """One option, which IS the confirm - and it names the row
    `legal_actions` emits for a permission cast: the card, plain `cast`, and
    no ability index. So the same enrichment every other action menu gets
    finds it."""
    permission = {
        "card": {"id": "x1", "name": "Tarmogoyf"},
        "granted_by": "Bloodbraid Elf",
        "from_zone": "exile",
        "action": "cast",
        "usable_now": True,
    }
    assert call("m.permissionMenuItems(permission)", permission=permission) == [
        {
            "key": "cast",
            "label": "Cast",
            "sublabel": "Bloodbraid Elf",
            "match": {"card_id": "x1", "kind": "cast", "ability_index": None},
        }
    ]


def test_a_permission_naming_no_card_still_builds_a_menu_that_enriches_nothing():
    """`match: null` is "no row in the engine's answer identifies this", the
    same answer Crew gets - never a match that would silently disable an
    option because the id was missing."""
    permission = {"card": {}, "from_zone": "graveyard"}
    assert call("m.permissionMenuItems(permission)", permission=permission) == [
        {"key": "cast", "label": "Cast", "sublabel": "", "match": None}
    ]


def test_ability_items_carry_their_index_and_a_vehicle_adds_crew_last():
    plan = {
        "kind": "menu",
        "abilities": [
            {"index": 0, "text": "{T}: Add {G}.", "cost": "{T}", "is_mana_ability": True},
            {"index": 2, "text": "{2}: Draw a card.", "cost": None, "is_mana_ability": False},
        ],
        "vehicle": True,
    }
    card = {"id": "p1", "name": "Vehicle of Some Kind", "abilities": plan["abilities"]}
    assert call("m.abilityMenuItems(plan, card)", plan=plan, card=card) == [
        {
            "key": "activate:0",
            "label": "{T}: Add {G}.",
            "sublabel": "",
            "match": {"card_id": "p1", "kind": "activate_mana", "ability_index": 0},
        },
        {
            "key": "activate:2",
            "label": "{2}: Draw a card.",
            "sublabel": "",
            "match": {"card_id": "p1", "kind": "activate", "ability_index": 2},
        },
        # Crew is the one item with no row in the engine's enumeration to
        # match: `ActionKind` has no `crew`, so it is never enriched and
        # never wrongly disabled.
        {"key": "crew", "label": "Crew", "sublabel": "", "match": None},
    ]


def test_an_ability_does_not_repeat_a_cost_its_own_text_already_opens_with():
    """Walking Ballista in the browser pass: the menu printed "Remove a +1/+1
    counter from this creature: It deals 1 damage to any target." and then,
    in dim type underneath it, "Remove a +1/+1 counter from this creature"
    again. A printed activated ability is "cost: effect", so the cost is
    already the first thing the label says."""
    cost = "Remove a +1/+1 counter from this creature"
    text = f"{cost}: It deals 1 damage to any target."
    plan = {
        "kind": "menu",
        "abilities": [
            {"index": 1, "text": text, "cost": cost},
            # A cost the text does not open with is still worth showing.
            {"index": 3, "text": "Draw a card.", "cost": "{2}, {T}"},
        ],
        "vehicle": False,
    }
    card = {"id": "wb", "name": "Walking Ballista", "abilities": plan["abilities"]}
    assert call("m.abilityMenuItems(plan, card)", plan=plan, card=card) == [
        {
            "key": "activate:1",
            "label": text,
            "sublabel": "",
            "match": {"card_id": "wb", "kind": "activate", "ability_index": 1},
        },
        {
            "key": "activate:3",
            "label": "Draw a card.",
            "sublabel": "{2}, {T}",
            "match": {"card_id": "wb", "kind": "activate", "ability_index": 3},
        },
    ]


def test_an_equipment_menu_offers_equip_after_its_own_abilities():
    """Blade of the Bloodchief has no printed activated ability at all
    (equip is not one - CR 702.6a builds it separately, `Game.
    activated_abilities` never lists it), so its menu is Equip alone; a card
    with a real activated ability besides equip gets both, Equip last so an
    ordinary ability is never pushed down by it."""
    plan = {"kind": "menu", "abilities": [], "vehicle": False, "equipment": True}
    card = {"id": "eq1", "name": "Blade of the Bloodchief", "abilities": []}
    assert call("m.abilityMenuItems(plan, card)", plan=plan, card=card) == [
        {
            "key": "equip",
            "label": "Equip",
            "sublabel": "",
            "match": {"card_id": "eq1", "kind": "equip", "ability_index": None},
        }
    ]

    plan_with_ability = {
        "kind": "menu",
        "abilities": [{"index": 0, "text": "{T}: Add {C}.", "cost": "{T}"}],
        "vehicle": False,
        "equipment": True,
    }
    card_with_ability = {
        "id": "eq2",
        "name": "Bonesplitter",
        "abilities": plan_with_ability["abilities"],
    }
    items = call("m.abilityMenuItems(plan, card)", plan=plan_with_ability, card=card_with_ability)
    assert [i["key"] for i in items] == ["activate:0", "equip"]


def test_a_plain_permanent_without_the_equipment_flag_never_offers_equip():
    plan = {"kind": "menu", "abilities": [], "vehicle": False}
    card = {"id": "pw1", "name": "Test Planeswalker", "abilities": []}
    assert call("m.abilityMenuItems(plan, card)", plan=plan, card=card) == []


def test_a_room_menu_offers_unlock_for_each_locked_door_named_by_the_row():
    """CR 709.5e/709.5j: Unholy Annex // Ritual Chamber has no printed
    activated ability at all (unlock is not one, the same reason equip is
    not - `app.js`'s `openPermanentMenu` reads `door` off the engine's own
    legal-actions answer rather than off the card), so with both halves
    still locked the menu offers one Unlock item per door, each carrying
    that door's own name on both its key and its `match` - the field
    `matchesAction` needs to tell two `unlock_door` rows on the same card
    apart."""
    plan = {
        "kind": "menu",
        "abilities": [],
        "vehicle": False,
        "doors": ["Unholy Annex", "Ritual Chamber"],
    }
    card = {"id": "rm1", "name": "Unholy Annex // Ritual Chamber", "abilities": []}
    assert call("m.abilityMenuItems(plan, card)", plan=plan, card=card) == [
        {
            "key": "unlock:Unholy Annex",
            "label": "Unlock Unholy Annex",
            "sublabel": "",
            "match": {
                "card_id": "rm1",
                "kind": "unlock_door",
                "ability_index": None,
                "door": "Unholy Annex",
            },
        },
        {
            "key": "unlock:Ritual Chamber",
            "label": "Unlock Ritual Chamber",
            "sublabel": "",
            "match": {
                "card_id": "rm1",
                "kind": "unlock_door",
                "ability_index": None,
                "door": "Ritual Chamber",
            },
        },
    ]


def test_a_room_with_one_locked_door_offers_just_that_one():
    plan = {"kind": "menu", "abilities": [], "vehicle": False, "doors": ["Ritual Chamber"]}
    card = {"id": "rm1", "name": "Unholy Annex // Ritual Chamber", "abilities": []}
    items = call("m.abilityMenuItems(plan, card)", plan=plan, card=card)
    assert [i["key"] for i in items] == ["unlock:Ritual Chamber"]


def test_a_plain_permanent_with_no_doors_field_never_offers_unlock():
    plan = {"kind": "menu", "abilities": [], "vehicle": False}
    card = {"id": "pw1", "name": "Test Planeswalker", "abilities": []}
    assert call("m.abilityMenuItems(plan, card)", plan=plan, card=card) == []


def test_two_unlock_door_rows_on_one_room_are_told_apart_by_their_own_door():
    """The same collision `matchesAction`'s own docstring already argues for
    a split card's two cast rows: without comparing `door`, either
    `unlock_door` row would enrich BOTH menu items, so an unaffordable
    Ritual Chamber could grey out the (perfectly legal) Unholy Annex item
    too."""
    items = [
        {
            "key": "unlock:Unholy Annex",
            "label": "Unlock Unholy Annex",
            "sublabel": "",
            "match": {
                "card_id": "rm1",
                "kind": "unlock_door",
                "ability_index": None,
                "door": "Unholy Annex",
            },
        },
        {
            "key": "unlock:Ritual Chamber",
            "label": "Unlock Ritual Chamber",
            "sublabel": "",
            "match": {
                "card_id": "rm1",
                "kind": "unlock_door",
                "ability_index": None,
                "door": "Ritual Chamber",
            },
        },
    ]
    rows = [
        {
            "kind": "unlock_door",
            "card_id": "rm1",
            "ability_index": None,
            "door": "Ritual Chamber",
            "affordable": "no",
            "unaffordable_reason": "not enough mana: needs {3}{B}{B}",
        },
    ]
    assert call("m.enrichItems(items, rows)", items=items, rows=rows) == [
        items[0],
        {**items[1], "disabled": True, "sublabel": "not enough mana: needs {3}{B}{B}"},
    ]


def test_parse_candidate_line_splits_the_id_from_the_display_name():
    """`affordances.candidate_line`'s own format:
    `"<uuid> <name> (<zone>, <controller>)"` - the id is the first
    whitespace-delimited token, never a prefix of it."""
    line = "bears1 Grizzly Bears (battlefield, alice)"
    assert call("m.parseCandidateLine(line)", line=line) == {
        "id": "bears1",
        "name": "Grizzly Bears",
    }


def test_equip_target_menu_items_are_one_per_candidate_line():
    lines = [
        "bears1 Grizzly Bears (battlefield, alice)",
        "ballista1 Walking Ballista (battlefield, alice)",
    ]
    assert call("m.equipTargetMenuItems(lines)", lines=lines) == [
        {"key": "target:bears1", "label": "Equip Grizzly Bears", "sublabel": "", "match": None},
        {
            "key": "target:ballista1",
            "label": "Equip Walking Ballista",
            "sublabel": "",
            "match": None,
        },
    ]


def test_mana_and_defender_items():
    """Neither of these is an action menu: pinning a mana source and aiming
    an attacker are selections inside a flow that has already begun, so
    neither carries a `match` and neither is ever enriched."""
    assert call('m.manaMenuItems(["R", "G"])') == [
        {"key": "colour:R", "label": "Tap for {R}", "sublabel": "", "match": None},
        {"key": "colour:G", "label": "Tap for {G}", "sublabel": "", "match": None},
    ]
    defenders = [{"id": "p1", "label": "claude"}, {"id": "pw", "label": "Jace"}]
    assert call("m.defenderMenuItems(defenders)", defenders=defenders) == [
        {"key": "defender:p1", "label": "Attack claude", "sublabel": "", "match": None},
        {"key": "defender:pw", "label": "Attack Jace", "sublabel": "", "match": None},
    ]
    abilities = [{"index": 0, "text": "{T}: Add {C}.", "cost": "{T}"}]
    assert call("m.manaAbilityMenuItems(abilities)", abilities=abilities) == [
        {"key": "ability:0", "label": "{T}: Add {C}.", "sublabel": "", "match": None},
    ]


# ---------------------------------------------- the one-option confirm ---


def test_a_plain_land_click_offers_exactly_one_option_and_it_is_play():
    """`planHandCardClick`'s `{kind: "land"}` used to reach `playLand`
    directly. It builds the same one-item menu every other hand click builds
    now - no separate confirm component, no Cancel item (`showPopover`
    already leaves on Escape, on a click away, and on a pick)."""
    card = {"id": "land1", "name": "Mountain", "type_line": "Basic Land - Mountain"}
    assert call('m.handMenuItems({kind: "land"}, card)', card=card) == [
        {
            "key": "play",
            "label": "Play",
            "sublabel": "",
            "match": {"card_id": "land1", "kind": "play_land", "ability_index": None},
        },
    ]


def test_a_plain_cast_click_offers_exactly_one_option_and_it_is_cast():
    card = {"id": "mm", "name": "Memnite", "type_line": "Artifact Creature"}
    assert call('m.handMenuItems({kind: "cast"}, card)', card=card) == [
        {
            "key": "cast",
            "label": "Cast",
            "sublabel": "",
            "match": {"card_id": "mm", "kind": "cast", "ability_index": None},
        },
    ]


def test_a_one_ability_permanent_offers_that_ability_read_off_the_card():
    """The `{kind: "activate", abilityIndex}` plan names no ability list of
    its own - the one ability is read off the card here, so the confirm says
    what it is about to do rather than "OK"."""
    card = {
        "id": "pw1",
        "name": "Test Planeswalker",
        "abilities": [{"index": 0, "text": "+1: draw a card", "is_mana_ability": False}],
    }
    assert call('m.abilityMenuItems({kind: "activate", abilityIndex: 0}, card)', card=card) == [
        {
            "key": "activate:0",
            "label": "+1: draw a card",
            "sublabel": "",
            "match": {"card_id": "pw1", "kind": "activate", "ability_index": 0},
        },
    ]


def test_a_one_ability_permanent_whose_ability_is_a_mana_ability_matches_activate_mana():
    card = {
        "id": "b1",
        "name": "Mountain",
        "abilities": [{"index": 0, "text": "{T}: Add {R}.", "is_mana_ability": True}],
    }
    items = call('m.abilityMenuItems({kind: "activate", abilityIndex: 0}, card)', card=card)
    assert items[0]["match"] == {"card_id": "b1", "kind": "activate_mana", "ability_index": 0}


# ------------------------------------------------------- enrichment ---
#
# `GET .../legal-actions` is asked for on the click, in parallel with the
# menu opening, and folded into the menu that is already on screen. The
# engine's own `affordable`/`unaffordable_reason` is what it carries: CR
# 118.6 makes an unpayable cast a legal action, so the row is there either
# way and the menu says which it is rather than hiding it.


def action(**fields):
    row = {
        "kind": "cast",
        "card_id": "mm",
        "ability_index": None,
        "affordable": "yes",
        "unaffordable_reason": None,
    }
    row.update(fields)
    return row


ITEMS = [
    {
        "key": "cast",
        "label": "Cast",
        "sublabel": "",
        "match": {"card_id": "mm", "kind": "cast", "ability_index": None},
    },
]


def test_an_unaffordable_row_disables_its_item_and_prints_the_engines_own_reason():
    rows = [action(affordable="no", unaffordable_reason="not enough mana: needs {R}{R}")]
    assert call("m.enrichItems(items, rows)", items=ITEMS, rows=rows) == [
        {
            "key": "cast",
            "label": "Cast",
            "sublabel": "not enough mana: needs {R}{R}",
            "match": ITEMS[0]["match"],
            "disabled": True,
        },
    ]


def test_an_affordable_row_leaves_its_item_exactly_as_it_opened():
    assert call("m.enrichItems(items, rows)", items=ITEMS, rows=[action()]) == ITEMS


def test_an_unknown_affordability_is_not_a_no_and_leaves_the_item_alone():
    """A modal or X spell before its parameters are announced reports
    `"unknown"`, which is a real, distinct answer - folding it into "no"
    would grey out an option the player can in fact take."""
    rows = [action(affordable="unknown", unaffordable_reason="X is not announced yet")]
    assert call("m.enrichItems(items, rows)", items=ITEMS, rows=rows) == ITEMS


def test_a_row_for_another_card_or_another_ability_never_touches_this_item():
    rows = [
        action(card_id="other", affordable="no", unaffordable_reason="wrong card"),
        action(kind="play_land", affordable="no", unaffordable_reason="wrong kind"),
        action(
            kind="activate",
            ability_index=2,
            affordable="no",
            unaffordable_reason="wrong index",
        ),
    ]
    assert call("m.enrichItems(items, rows)", items=ITEMS, rows=rows) == ITEMS


def test_an_item_the_enumeration_says_nothing_about_is_left_alone():
    """Crew carries no `match` at all, and an empty answer says nothing
    about anything - neither is evidence that an option is unavailable."""
    items = ITEMS + [{"key": "crew", "label": "Crew", "sublabel": "", "match": None}]
    assert call("m.enrichItems(items, rows)", items=items, rows=[]) == items


def test_a_second_affordable_row_for_the_same_item_keeps_it_enabled():
    """Evoke: one card, two `cast` rows - the printed cost unaffordable, the
    alternative cost payable. The menu's single Cast item begins the
    announcement where that alternative is chosen, so disabling it because
    the *first* matching row said no would take away a cast the player can
    actually make."""
    rows = [
        action(affordable="no", unaffordable_reason="not enough mana", alternative_cost=None),
        action(affordable="yes", alternative_cost="Evoke"),
    ]
    assert call("m.enrichItems(items, rows)", items=ITEMS, rows=rows) == ITEMS


def test_an_unaffordable_row_with_no_reason_keeps_the_sublabel_it_opened_with():
    items = [{**ITEMS[0], "sublabel": "{2}{R}"}]
    rows = [action(affordable="no", unaffordable_reason=None)]
    assert call("m.enrichItems(items, rows)", items=items, rows=rows) == [
        {**items[0], "disabled": True},
    ]


# -- a mode the engine cannot read, on the row that names it ------------
#
# `ActionRow.unreadable_modes` (`action_rows._Rows.name_unreadable_modes`,
# from `engine_api.unreadable_modes`) is the row-side half of the reading
# `render/ribbon.js` already draws on the mode chips. It arrives one step
# EARLIER than those chips do - with the enumeration this menu is enriched
# from, before the cast has been begun at all - so the menu is where it is
# said first. A caption, never a filter: a card with one unreadable mode is
# still castable with the others, exactly as an unpayable row is still a
# legal action.


UNREADABLE = {
    "mode_number": 3,
    "text": "Exile any number of target players' graveyards.",
    "notice": "mode 3 is not readable by this engine (CR 700.2a)",
}


def test_a_row_naming_an_unreadable_mode_captions_its_item_without_disabling_it():
    rows = [action(affordable="unknown", unreadable_modes=[UNREADABLE])]
    (item,) = call("m.enrichItems(items, rows)", items=ITEMS, rows=rows)
    assert "disabled" not in item, item
    assert item["sublabel"] == "mode 3 cannot be read by this engine"
    assert item["title"] == "mode 3 is not readable by this engine (CR 700.2a)"


def test_several_unreadable_modes_are_named_together_lowest_first():
    first = {
        "mode_number": 1,
        "text": "Destroy target creature.",
        "notice": "mode 1 is not readable",
    }
    rows = [action(unreadable_modes=[UNREADABLE, first])]
    (item,) = call("m.enrichItems(items, rows)", items=ITEMS, rows=rows)
    assert item["sublabel"] == "modes 1, 3 cannot be read by this engine"
    assert item["title"] == (
        "mode 1 is not readable\nmode 3 is not readable by this engine (CR 700.2a)"
    )


def test_an_unreadable_mode_with_no_notice_still_says_the_cast_would_be_refused():
    rows = [action(unreadable_modes=[{"mode_number": 2, "text": "Draw a card.", "notice": None}])]
    (item,) = call("m.enrichItems(items, rows)", items=ITEMS, rows=rows)
    assert item["sublabel"] == "mode 2 cannot be read by this engine"
    assert item["title"] == (
        "mode 2 cannot be read by this engine, so a cast choosing it is refused"
    )


def test_an_unaffordable_row_keeps_its_reason_and_carries_the_mode_notice_in_the_title():
    """Two separate facts about the same cast: it cannot be paid for, and one
    of its modes cannot be read. The caption says the first - that is the one
    stopping the cast outright - and the second stays on the option as its
    tooltip rather than being dropped."""
    rows = [
        action(
            affordable="no",
            unaffordable_reason="not enough mana: needs {W}",
            unreadable_modes=[UNREADABLE],
        )
    ]
    (item,) = call("m.enrichItems(items, rows)", items=ITEMS, rows=rows)
    assert item["disabled"] is True
    assert item["sublabel"] == "not enough mana: needs {W}"
    assert item["title"] == "mode 3 is not readable by this engine (CR 700.2a)"


def test_an_unreadable_mode_on_another_cards_row_never_touches_this_item():
    rows = [action(card_id="other", unreadable_modes=[UNREADABLE])]
    assert call("m.enrichItems(items, rows)", items=ITEMS, rows=rows) == ITEMS


def test_a_row_with_no_unreadable_modes_leaves_its_item_exactly_as_it_opened():
    rows = [action(unreadable_modes=[]), action(unreadable_modes=None)]
    assert call("m.enrichItems(items, rows)", items=ITEMS, rows=rows) == ITEMS


def test_enriching_never_reorders_or_drops_an_item():
    items = [
        {"key": "cast", "label": "Cast", "sublabel": "", "match": ITEMS[0]["match"]},
        {
            "key": "special:suspend",
            "label": "Suspend",
            "sublabel": "{R}",
            "match": {"card_id": "mm", "kind": "suspend", "ability_index": None},
        },
        {"key": "crew", "label": "Crew", "sublabel": "", "match": None},
    ]
    rows = [action(kind="suspend", affordable="no", unaffordable_reason="no mana")]
    got = call("m.enrichItems(items, rows)", items=items, rows=rows)
    assert [i["key"] for i in got] == ["cast", "special:suspend", "crew"]
    assert [bool(i.get("disabled")) for i in got] == [False, True, False]


# -------------------------------------------------------------- geometry ---

VIEWPORT = {"width": 1440, "height": 900}


def place(anchor, menu, viewport=None, **opts):
    return call(
        "m.anchoredPosition(anchor, menu, viewport, opts)",
        anchor=anchor,
        menu=menu,
        viewport=viewport or VIEWPORT,
        opts=opts,
    )


def rect(left, top, width, height):
    return {"left": left, "top": top, "right": left + width, "bottom": top + height}


def test_with_room_below_the_menu_hangs_under_its_anchor():
    got = place(rect(300, 200, 96, 134), {"width": 180, "height": 160})
    assert got["placement"] == "below"
    assert got["top"] == 200 + 134 + 4
    assert got["left"] == 300


def test_a_card_in_the_hand_row_flips_above_instead_of_growing_the_page():
    # The hand row sits at the bottom of a 900px window: below the card there
    # are 22px, nowhere near the 160px the menu needs. Placing it below is
    # exactly what made the document taller than the viewport.
    anchor = rect(300, 744, 96, 134)
    got = place(anchor, {"width": 180, "height": 160})
    assert got["placement"] == "above"
    assert got["top"] + got["maxHeight"] <= anchor["top"]
    assert got["top"] >= 8


def test_the_box_never_leaves_the_viewport_wherever_the_anchor_is():
    menu = {"width": 220, "height": 260}
    anchors = [
        rect(0, 0, 96, 134),
        rect(1380, 10, 60, 134),
        rect(1400, 800, 40, 90),
        rect(-20, 700, 96, 134),
        rect(700, 430, 96, 134),
    ]
    boxes = call(
        "anchors.map((a) => m.anchoredPosition(a, menu, viewport, {}))",
        anchors=anchors,
        menu=menu,
        viewport=VIEWPORT,
    )
    for box in boxes:
        assert box["left"] >= 8
        assert box["left"] + menu["width"] <= VIEWPORT["width"] - 8
        assert box["top"] >= 8
        assert box["top"] + box["maxHeight"] <= VIEWPORT["height"] - 8


def test_a_menu_taller_than_the_window_is_capped_and_scrolls_in_place():
    got = place(rect(300, 400, 96, 134), {"width": 180, "height": 4000})
    assert got["maxHeight"] <= VIEWPORT["height"] - 16
    assert got["top"] >= 8
    assert got["top"] + got["maxHeight"] <= VIEWPORT["height"] - 8


def test_a_narrow_window_still_fits_the_menu():
    # A phone-width window; the menu still has to land inside.
    narrow = {"width": 380, "height": 640}
    got = place(rect(300, 500, 96, 134), {"width": 340, "height": 200}, viewport=narrow)
    assert got["left"] >= 8
    assert got["left"] + 340 <= narrow["width"] - 8
    assert got["top"] + got["maxHeight"] <= narrow["height"] - 8


# ------------------------------------------------------------- structure ---


def test_the_casting_strip_is_in_the_control_ribbon_not_inside_the_board():
    """The owner's "choices are rendered under the cards".

    `#casting-strip` used to be a row of `#mtg-board`, between the land row
    and the hand: starting a cast inserted a block into the board's own flex
    column, so every card above it moved. It is a panel in `#side-panel` now,
    beside the board rather than inside it.
    """
    html = (UI / "index.html").read_text()
    board = re.search(r'<div id="mtg-board">(.*?)\n  </div>', html, re.S)
    assert board, "could not find #mtg-board in ui/index.html"
    assert 'id="casting-strip"' not in board.group(1)
    side = re.search(r'<aside id="side-panel">(.*?)</aside>', html, re.S)
    assert side, "could not find #side-panel in ui/index.html"
    assert 'id="casting-strip"' in side.group(1)


def test_the_control_ribbon_holds_exactly_the_five_panels_that_ask_or_advise():
    """What that column is, in order, top to bottom: what is being asked
    (`#prompt-box`), the announcement in progress (`#casting-strip`), the
    priority controls (`#priority-box`), the stops autopilot halts for
    (`#stops-box`), and the mtg-buddy advisor's current proposal
    (`#advice-box`, last for a live game - which absorbs the leftover
    height).

    The game log panel (`#log-box`) used to be the last child; it is removed
    from the play UI, so the advisor takes its room
    (`tests/test_ui_advice_layout.py` holds that half). `#replay-log` (R5's
    Replay door) is the true last child - `#advice-box`'s own counterpart,
    taking the same leftover height instead while `#game.replaying` is set,
    never both at once. Pinned as an ordered list rather than a set of `in`
    checks, because this column's order is the reading order a player
    relies on.
    """
    html = (UI / "index.html").read_text()
    side = re.search(r'<aside id="side-panel">(.*?)</aside>', html, re.S)
    assert side, "could not find #side-panel in ui/index.html"
    assert re.findall(r'<div id="([\w-]+)"', side.group(1)) == [
        "prompt-box",
        "casting-strip",
        "priority-box",
        "stops-box",
        "advice-box",
        "replay-log",
    ]


def test_the_anchored_menu_is_viewport_fixed_never_document_absolute():
    """A `position: absolute` menu is placed in document coordinates, so one
    hanging past the bottom of the window extends the document and the page
    grows a scrollbar. Fixed positioning cannot do that."""
    css = (UI / "style.css").read_text()
    block = re.search(r"\n\.popover \{(.*?)\}", css, re.S)
    assert block, "could not find the .popover rule in ui/style.css"
    assert "position: fixed" in block.group(1)
    assert "position: absolute" not in block.group(1)
    assert "overflow-y: auto" in block.group(1)


# -- choosing WHICH mana ability (API2) -------------------------------------


def test_choosing_which_mana_ability_is_also_a_card_scoped_popover():
    """Pinning a source with more than one mana ability asks *which* one
    before it asks which colour - a choice about a card, so the same
    anchored popover the colour choice already uses."""
    assert call('m.surfaceForChoice("mana_ability")') == "popover"


def test_mana_ability_items_show_each_abilitys_own_text_keyed_by_its_index():
    """Eldrazi Temple: the restricted {C}{C} has to be identifiable from the
    menu, which means the item's label is the ability's whole printed text -
    the restriction sentence included - and its key is the ability's own
    index, the one that goes on the wire."""
    abilities = [
        {"index": 0, "text": "{T}: Add {C}.", "cost": "{T}"},
        {
            "index": 1,
            "text": "{T}: Add {C}{C}. Spend this mana only to cast Eldrazi spells.",
            "cost": "{T}",
        },
    ]
    assert call("m.manaAbilityMenuItems(abilities)", abilities=abilities) == [
        {"key": "ability:0", "label": "{T}: Add {C}.", "sublabel": "", "match": None},
        {
            "key": "ability:1",
            "label": "{T}: Add {C}{C}. Spend this mana only to cast Eldrazi spells.",
            "sublabel": "",
            "match": None,
        },
    ]


def test_a_mana_ability_whose_text_does_not_open_with_its_cost_keeps_it_dim():
    abilities = [{"index": 2, "text": "Add {G}{G}.", "cost": "{T}, Sacrifice this land"}]
    assert call("m.manaAbilityMenuItems(abilities)", abilities=abilities) == [
        {
            "key": "ability:2",
            "label": "Add {G}{G}.",
            "sublabel": "{T}, Sacrifice this land",
            "match": None,
        },
    ]


# ------------------------- the enrichment, against the real endpoint ---
#
# Everything above hands `enrichItems` rows written by hand. The matching
# rule (`card_id` + `kind` + `ability_index`) is only worth anything if those
# three fields line up with what the two REAL surfaces emit - the board view
# the menu is built from (`GET /api/games/{id}`) and the enumeration it is
# enriched from (`GET /api/games/{id}/legal-actions`). A card id that is a
# dashed uuid on one side and something else on the other would make every
# match silently miss, and nothing in a hand-written row could catch it. So
# these two build a real board through the real API and run the real
# `menus.js` over both answers, unedited.


def _seat_uid(game_id: str, player: str) -> str:
    return {name: uid for uid, name in store.seat_uids(game_id).items()}[player]


def _legal_actions(client, game_id: str, player: str = "alice") -> list[dict]:
    response = client.get(
        f"/api/games/{game_id}/legal-actions",
        params={"player": player, "uid": _seat_uid(game_id, player)},
    )
    assert response.status_code == 200, response.text
    return response.json()["actions"]


def _cast_menu(card: dict, rows: list[dict]) -> list[dict]:
    items = call('m.handMenuItems({kind: "cast"}, card)', card=card)
    return call("m.enrichItems(items, rows)", items=items, rows=rows)


def test_a_real_unpayable_cast_greys_out_the_real_menu_it_opened(client, game):
    """Lightning Bolt in hand and not a land on the battlefield. The engine
    still lists the cast - an unpayable cost does not make it illegal - and
    the one-option confirm the click opened says why it will not work."""
    add_card(client, game, "Lightning Bolt", "alice", "hand")
    bolt = find(state(client, game)["hands"]["alice"], "Lightning Bolt")
    rows = _legal_actions(client, game)

    (cast_row,) = [r for r in rows if r["kind"] == "cast" and r["card_id"] == bolt["id"]]
    assert cast_row["affordable"] == "no"

    (item,) = _cast_menu(bolt, rows)
    assert item["disabled"] is True
    assert item["sublabel"] == cast_row["unaffordable_reason"]
    assert item["sublabel"], "the engine's own reason is what the option prints"


def test_a_real_payable_cast_leaves_the_real_menu_exactly_as_it_opened(client, game):
    add_card(client, game, "Mountain", "alice", "battlefield")
    add_card(client, game, "Lightning Bolt", "alice", "hand")
    bolt = find(state(client, game)["hands"]["alice"], "Lightning Bolt")
    rows = _legal_actions(client, game)

    (cast_row,) = [r for r in rows if r["kind"] == "cast" and r["card_id"] == bolt["id"]]
    assert cast_row["affordable"] == "yes"

    (item,) = _cast_menu(bolt, rows)
    assert "disabled" not in item
    assert item == {
        "key": "cast",
        "label": "Cast",
        "sublabel": "",
        "match": {"card_id": bolt["id"], "kind": "cast", "ability_index": None},
    }


def test_a_real_battlefield_abilitys_own_index_is_the_one_the_menu_matches_on(client, game):
    """The other half of the matching rule: a permanent's ability menu keys
    on the ability index the board view printed, and that is the number the
    enumeration's `activate_mana` row carries for the same ability."""
    add_card(client, game, "Mountain", "alice", "battlefield")
    mountain = find(state(client, game)["battlefield"], "Mountain")
    rows = _legal_actions(client, game)

    items = call('m.abilityMenuItems({kind: "activate", abilityIndex: 0}, card)', card=mountain)
    (item,) = items
    matching = [
        r
        for r in rows
        if r["card_id"] == item["match"]["card_id"]
        and r["kind"] == item["match"]["kind"]
        and r["ability_index"] == item["match"]["ability_index"]
    ]
    assert len(matching) == 1, [r for r in rows if r["card_id"] == mountain["id"]]
    assert matching[0]["kind"] == "activate_mana"
    assert call("m.enrichItems(items, rows)", items=items, rows=rows) == items


def test_a_permission_on_a_split_card_offers_its_halves_too():
    """CR 709.3 does not care which zone the cast begins in: a split card
    made playable from exile or a graveyard (CR 601.3's dynamic play
    permissions) still has a half to choose, and a permission menu that
    offered one undifferentiated Cast would send no `spell_face` at all -
    the same silent wrong the hand menu had. The caption stays the granting
    source, which is what `enrichItems` replaces with the engine's reason
    when a half cannot be paid for."""
    permission = {
        "card": {
            "id": "x2",
            "name": "Wear",
            "cast": {
                "mana_cost": "{1}{R} // {W}",
                "needs_x": False,
                "spell_faces": [
                    {"spell_face": "Wear", "name": "Wear", "mana_cost": "{1}{R}"},
                    {"spell_face": "Tear", "name": "Tear", "mana_cost": "{W}"},
                ],
            },
        },
        "granted_by": "Bloodbraid Elf",
        "from_zone": "exile",
        "action": "cast",
        "usable_now": True,
    }
    assert call("m.permissionMenuItems(permission)", permission=permission) == [
        {
            "key": "cast:Wear",
            "label": "Cast Wear",
            "sublabel": "Bloodbraid Elf",
            "match": {
                "card_id": "x2",
                "kind": "cast",
                "ability_index": None,
                "spell_face": "Wear",
            },
        },
        {
            "key": "cast:Tear",
            "label": "Cast Tear",
            "sublabel": "Bloodbraid Elf",
            "match": {
                "card_id": "x2",
                "kind": "cast",
                "ability_index": None,
                "spell_face": "Tear",
            },
        },
    ]


def test_a_real_unreadable_mode_is_named_on_the_menu_before_the_cast_begins(
    client, game, unreadable_charm
):
    """A real board and the real engine, with `synthetic_cards_testkit`'s
    charm: the engine cannot read its mode 3, and casting it is refused -
    but only after the modes and the targets have been chosen
    (`tests/test_battle3_action_rows.py`'s
    `test_casting_an_unreadable_mode_is_refused_and_keeps_the_card`). The
    menu the click opens says so first, out of the row's own
    `unreadable_modes`, and still offers the cast: modes 1 and 2 are
    readable."""
    add_card(client, game, "Mountain", "alice", "battlefield")
    add_card(client, game, "Mountain", "alice", "battlefield")
    add_card(client, game, unreadable_charm, "alice", "hand")
    charm = find(state(client, game)["hands"]["alice"], unreadable_charm)
    rows = _legal_actions(client, game)

    (cast_row,) = [r for r in rows if r["kind"] == "cast" and r["card_id"] == charm["id"]]
    numbers = [mode["mode_number"] for mode in cast_row["unreadable_modes"]]
    assert numbers == [UNREADABLE_MODE], cast_row["unreadable_modes"]

    (item,) = _cast_menu(charm, rows)
    assert "disabled" not in item, item
    assert item["sublabel"] == f"mode {UNREADABLE_MODE} cannot be read by this engine"
    assert item["title"] == cast_row["unreadable_modes"][0]["notice"]
    assert "CR 700.2a" in item["title"], item["title"]


def test_plain_cast_declines_only_alternatives_the_menu_listed():
    """A free cast granted by another permanent (keywordless) and an empty
    list both leave the question to the casting strip."""
    dash = {
        "keyword": "Dash",
        "alternative_cost": "Dash",
        "cost": "{1}{R}",
        "pays_mana_cost": False,
    }
    static = {"keyword": None, "alternative_cost": "Omniscience", "pays_mana_cost": False}
    cards = [{"cast_options": [dash]}, {"cast_options": [dash, static]}, {}]
    assert call("cards.map(m.listsEveryAlternative)", cards=cards) == [True, False, False]
