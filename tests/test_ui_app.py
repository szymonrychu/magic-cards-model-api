"""What the old page's app tests checked in kept logic files
(`web/src/logic/js/`): the mana payment answer and the hand menu of a
double-faced or split card. The plans handed to `handMenuItems` are the ones
`web/src/game/plans.ts` makes for these cards.
"""

from __future__ import annotations

from ui_node import requires_node, run_module

pytestmark = requires_node

MOUNTAIN = {
    "id": "land1",
    "name": "Mountain",
    "type_line": "Basic Land - Mountain",
    "zone": "hand",
    "controller": "alice",
}

MEMNITE = {
    "id": "mm",
    "name": "Memnite",
    "type_line": "Artifact Creature",
    "zone": "hand",
    "controller": "alice",
    "cast": {
        "mana_cost": "{0}",
        "needs_x": False,
        "modes": None,
        "targeting": {"targets_anything": False},
    },
}

WITCH_ENCHANTER = {
    "id": "we1",
    "name": "Witch Enchanter",
    "card_name": "Witch Enchanter // Witch-Blessed Meadow",
    "type_line": "Creature — Human Warlock // Land",
    "zone": "hand",
    "controller": "alice",
    "faces": [
        {
            "name": "Witch Enchanter",
            "mana_cost": "{3}{W}",
            "type_line": "Creature — Human Warlock",
        },
        {
            "name": "Witch-Blessed Meadow",
            "mana_cost": "",
            "type_line": "Land",
            "land_face": True,
        },
    ],
    "cast": {"mana_cost": "{3}{W}", "needs_x": False, "targeting": {"targets_anything": False}},
    "abilities": [],
}

#: The generality card: a different MDFC layout (`Instant // Land`, not
#: `Creature // Land`), from a different deck, never the reported one.
SINK_INTO_STUPOR = {
    "id": "ss1",
    "name": "Sink into Stupor",
    "card_name": "Sink into Stupor // Soporific Springs",
    "type_line": "Instant // Land",
    "zone": "hand",
    "controller": "alice",
    "faces": [
        {"name": "Sink into Stupor", "mana_cost": "{1}{U}{U}", "type_line": "Instant"},
        {"name": "Soporific Springs", "mana_cost": "", "type_line": "Land", "land_face": True},
    ],
    "cast": {
        "mana_cost": "{1}{U}{U}",
        "needs_x": False,
        "targeting": {"targets_anything": True, "understood": True},
    },
    "abilities": [],
}

WEAR_TEAR = {
    "id": "wt1",
    "name": "Wear",
    "card_name": "Wear // Tear",
    "type_line": "Instant // Instant",
    "zone": "hand",
    "controller": "alice",
    "cast": {
        "mana_cost": "{1}{R} // {W}",
        "needs_x": False,
        "targeting": {"targets_anything": True, "understood": True},
        "spell_faces": [
            {
                "spell_face": "Wear",
                "name": "Wear",
                "mana_cost": "{1}{R}",
                "type_line": "Instant",
                "needs_x": False,
            },
            {
                "spell_face": "Tear",
                "name": "Tear",
                "mana_cost": "{W}",
                "type_line": "Instant",
                "needs_x": False,
            },
        ],
    },
    "abilities": [],
}


def _menu_plan(land_face: str | None = None, spell_faces: list | None = None) -> dict:
    return {
        "kind": "menu",
        "isLand": False,
        "specials": [],
        "cycling": [],
        "landFace": land_face,
        "spellFaces": spell_faces or [],
    }


def _hand_menu(card: dict, plan: dict) -> list[dict]:
    return run_module("menus.js", "m.handMenuItems(plan, card)", plan=plan, card=card)


def test_a_pay_mana_answer_carries_the_pinned_mana_abilities() -> None:
    pending = {"kind": "pay_mana", "player": "alice", "prompt": "pay {2}", "mana_sources": []}
    unpinned = run_module("decisions.js", "m.viewModel(p, {})", p=pending)
    assert unpinned["submit"]["answer"] == {"accept": True}
    pinned = run_module(
        "decisions.js",
        "m.viewModel(p, d)",
        p={**pending, "affirmative_is_legal": False},
        d={"pinned": [{"card_id": "vv", "color": "U,R", "ability_index": 0}]},
    )
    assert pinned["submit"]["enabled"] is True
    assert pinned["submit"]["answer"] == {
        "accept": True,
        "mana_sources": [{"card_id": "vv", "colors": ["U", "R"], "ability_index": 0}],
    }


def test_a_modal_dfc_offers_both_halves_each_named() -> None:
    """Both halves, each labelled with its own face name so the player can
    tell them apart - and each naming the engine row it would take, so
    `enrichItems` can grey out exactly the one that cannot be paid for."""
    assert _hand_menu(WITCH_ENCHANTER, _menu_plan("Witch-Blessed Meadow")) == [
        {
            "key": "cast",
            "label": "Cast Witch Enchanter",
            "sublabel": "{3}{W}",
            "match": {"card_id": "we1", "kind": "cast", "ability_index": None},
        },
        {
            "key": "play",
            "label": "Play Witch-Blessed Meadow",
            "sublabel": "",
            "match": {
                "card_id": "we1",
                "kind": "play_land",
                "ability_index": None,
                "land_face": "Witch-Blessed Meadow",
            },
        },
    ]


def test_the_other_modal_dfc_offers_both_halves_too() -> None:
    assert [
        item["label"] for item in _hand_menu(SINK_INTO_STUPOR, _menu_plan("Soporific Springs"))
    ] == [
        "Cast Sink into Stupor",
        "Play Soporific Springs",
    ]


def test_a_plain_land_and_a_plain_spell_are_untouched() -> None:
    """The regression guard for the two menus that were already right."""
    assert [item["label"] for item in _hand_menu(MOUNTAIN, {"kind": "land"})] == ["Play"]
    assert [item["label"] for item in _hand_menu(MEMNITE, {"kind": "cast"})] == ["Cast"]


def test_a_split_card_offers_one_cast_per_half() -> None:
    """CR 709.3: the caster "chooses which half of a split card they are
    casting", and `machines.casting.castable_faces` is the engine's own
    enumeration of those halves. Each item names its own `spell_face`, which
    is what `CastRequest.spell_face` takes back verbatim."""
    assert _hand_menu(WEAR_TEAR, _menu_plan(spell_faces=WEAR_TEAR["cast"]["spell_faces"])) == [
        {
            "key": "cast:Wear",
            "label": "Cast Wear",
            "sublabel": "{1}{R}",
            "match": {
                "card_id": "wt1",
                "kind": "cast",
                "ability_index": None,
                "spell_face": "Wear",
            },
        },
        {
            "key": "cast:Tear",
            "label": "Cast Tear",
            "sublabel": "{W}",
            "match": {
                "card_id": "wt1",
                "kind": "cast",
                "ability_index": None,
                "spell_face": "Tear",
            },
        },
    ]
