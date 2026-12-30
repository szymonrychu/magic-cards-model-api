"""The play UI offers level up (CR 702.87a) and reconfigure (CR 702.151a).

Equip's own shape: neither keyword has an entry in `card.abilities`, so the
page's permanent planner (`game/plans.ts`) flags the card from its keywords,
and the menu's items are matched to the engine's own `legal-actions` rows
(`kind: level_up`, `kind: reconfigure`, the unattach row marked
`unattach: true`).
"""

from __future__ import annotations

from typing import Any

from test_ui_cast_path import PLANS_URL, TS_PRELUDE
from test_ui_menus import call
from ui_node import requires_node, run_module

pytestmark = requires_node

LEVELER = {
    "id": "lv1",
    "name": "Lord of Shatterskull Pass",
    "type_line": "Creature - Minotaur Shaman",
    "zone": "battlefield",
    "controller": "alice",
    "keywords": ["Level Up"],
    "abilities": [],
}

SLING = {
    "id": "sl1",
    "name": "Simian Sling",
    "type_line": "Artifact Creature - Equipment Monkey",
    "zone": "battlefield",
    "controller": "alice",
    "keywords": ["Reconfigure"],
    "abilities": [],
}


def _level_up_row() -> dict[str, Any]:
    return {
        "card_id": "lv1",
        "kind": "level_up",
        "ability_index": None,
        "keyword": "Level Up",
        "rule": "CR 702.87a",
        "cost": "{1}{R}",
        "affordable": "yes",
    }


def _attach_row() -> dict[str, Any]:
    return {
        "card_id": "sl1",
        "kind": "reconfigure",
        "ability_index": None,
        "keyword": "Reconfigure",
        "rule": "CR 702.151a",
        "cost": "{2}",
        "affordable": "yes",
        "target_slots": [{"minimum": 1, "maximum": 1}],
        "targets": {
            "understood": True,
            "slots": [
                {
                    "slot": 0,
                    "count": 1,
                    "candidates": ["bears1 Grizzly Bears (battlefield, alice)"],
                }
            ],
        },
    }


def _unattach_row() -> dict[str, Any]:
    return {
        "card_id": "sl1",
        "kind": "reconfigure",
        "ability_index": None,
        "keyword": "Reconfigure",
        "rule": "CR 702.151a",
        "cost": "{2}",
        "affordable": "yes",
        "unattach": True,
    }


# -- planPermanent ------------------------------------------------------------


def test_a_leveler_and_a_reconfigure_permanent_route_to_a_menu() -> None:
    """Simian Sling is an Equipment too, so it carries Equip's own routing
    flag beside its reconfigure one; neither decides what the menu offers."""
    board = {"you": "alice", "active_player": "alice", "players": [{"username": "alice"}]}
    expected = (
        (LEVELER, {"levelUp"}),
        (SLING, {"equipment", "reconfigure"}),
    )
    for card, flags in expected:
        plan = run_module(
            "menus.js",
            "(async () => {"
            + TS_PRELUDE
            + "return (await import(plansUrl)).planPermanent(card, null, board); })()",
            card=card,
            board=board,
            plansUrl=PLANS_URL,
        )
        assert plan["kind"] == "menu" and plan["abilities"] == [], plan
        assert not plan["vehicle"], plan
        assert {key for key, value in plan.items() if value is True} == flags, plan


# -- abilityMenuItems ----------------------------------------------------------


def test_the_menu_items_name_their_rows() -> None:
    plan = {"kind": "menu", "abilities": [], "vehicle": False, "levelUp": True}
    assert call("m.abilityMenuItems(plan, card)", plan=plan, card=LEVELER) == [
        {
            "key": "level_up",
            "label": "Level up",
            "sublabel": "",
            "match": {"card_id": "lv1", "kind": "level_up", "ability_index": None},
        }
    ]
    plan = {"kind": "menu", "abilities": [], "vehicle": False, "attach": True, "unattach": True}
    assert call("m.abilityMenuItems(plan, card)", plan=plan, card=SLING) == [
        {
            "key": "reconfigure",
            "label": "Reconfigure",
            "sublabel": "",
            "match": {"card_id": "sl1", "kind": "reconfigure", "ability_index": None},
        },
        {
            "key": "unattach",
            "label": "Unattach",
            "sublabel": "",
            "match": {
                "card_id": "sl1",
                "kind": "reconfigure",
                "ability_index": None,
                "unattach": True,
            },
        },
    ]


def test_the_attach_and_unattach_items_are_enriched_by_their_own_rows() -> None:
    """The two reconfigure rows share card and kind; `unattach` is what tells
    them apart, so an unaffordable unattach greys out only its own item."""
    plan = {"kind": "menu", "abilities": [], "vehicle": False, "attach": True, "unattach": True}
    unaffordable = {**_unattach_row(), "affordable": "no", "unaffordable_reason": "short {2}"}
    items = call(
        "m.enrichItems(m.abilityMenuItems(plan, card), rows)",
        plan=plan,
        card=SLING,
        rows=[_attach_row(), unaffordable],
    )
    assert [bool(i.get("disabled")) for i in items] == [False, True], items


def test_reconfigure_target_menu_items_are_one_per_candidate_line() -> None:
    lines = ["bears1 Grizzly Bears (battlefield, alice)"]
    assert call("m.reconfigureTargetMenuItems(lines)", lines=lines) == [
        {"key": "target:bears1", "label": "Attach to Grizzly Bears", "sublabel": "", "match": None}
    ]
