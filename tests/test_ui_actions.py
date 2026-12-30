from __future__ import annotations

from ui_node import requires_node, run_module

pytestmark = requires_node

BOLT = {
    "id": "b1",
    "name": "Lightning Bolt",
    "zone": "hand",
    "controller": "alice",
    "type_line": "Instant",
    "cast": {
        "mana_cost": "{R}",
        "needs_x": False,
        "modes": None,
        "targeting": {
            "targets_anything": True,
            "understood": True,
            "minimum": 1,
            "maximum": 1,
            "requirements": [
                {
                    "phrase": "any target",
                    "count": 1,
                    "minimum": 1,
                    "unbounded": False,
                    "variable_count": False,
                    "mana": None,
                    "mode": None,
                    "mode_text": None,
                }
            ],
        },
    },
    "abilities": [],
}
MEMNITE = {
    "id": "mm",
    "name": "Memnite",
    "zone": "hand",
    "controller": "alice",
    "type_line": "Artifact Creature",
    "cast": {
        "mana_cost": "{0}",
        "needs_x": False,
        "modes": None,
        "targeting": {
            "targets_anything": False,
            "understood": True,
            "minimum": 0,
            "maximum": 0,
            "requirements": [],
        },
    },
    "abilities": [],
}
KOZILEK = {
    "id": "kc",
    "name": "Kozilek's Command",
    "zone": "hand",
    "controller": "alice",
    "type_line": "Kindred Instant",
    "cast": {
        "mana_cost": "{X}{C}{C}",
        "needs_x": True,
        "modes": {
            "instruction": "Choose two -",
            "minimum": 2,
            "maximum": 2,
            "repeatable": False,
            "understood": True,
            "options": [
                {"number": 1, "text": "Target player creates X ..."},
                {"number": 2, "text": "Target player scries X, then draws a card."},
                {"number": 3, "text": "Exile target creature with mana value X or less."},
                {"number": 4, "text": "Exile up to X target cards from graveyards."},
            ],
        },
        "targeting": {
            "targets_anything": True,
            "understood": False,
            "minimum": 0,
            "maximum": None,
            "requirements": [],
        },
    },
    "abilities": [],
}
BOLT_AFF = {
    "targets_anything": True,
    "understood": True,
    "minimum": 1,
    "maximum": 1,
    "requirements": [
        {
            "phrase": "any target",
            "count": 1,
            "minimum": 1,
            "unbounded": False,
            "variable_count": False,
            "mode": None,
            "mode_text": None,
        }
    ],
    "division": None,
    "candidates": [
        {"id": "bob", "kind": "player", "name": "bob", "requirements": [0]},
        {"id": "c9", "kind": "card", "name": "Memnite", "requirements": [0]},
    ],
}
KOZ_AFF = {
    "targets_anything": True,
    "understood": True,
    "minimum": 2,
    "maximum": 2,
    "requirements": [
        {
            "phrase": "target player",
            "count": 1,
            "minimum": 1,
            "unbounded": False,
            "variable_count": False,
            "mode": 1,
            "mode_text": "Target player creates X ...",
        },
        {
            "phrase": "target player",
            "count": 1,
            "minimum": 1,
            "unbounded": False,
            "variable_count": False,
            "mode": 2,
            "mode_text": "Target player scries X, then draws a card.",
        },
    ],
    "division": None,
    "candidates": [
        {"id": "alice", "kind": "player", "name": "alice", "requirements": [0, 1]},
        {"id": "bob", "kind": "player", "name": "bob", "requirements": [0, 1]},
    ],
}


def test_memnite_needs_no_choices_and_bolt_does() -> None:
    assert run_module(
        "actions.js",
        "[m.needsChoices(memnite, null), m.needsChoices(bolt, null)]",
        memnite=MEMNITE,
        bolt=BOLT,
    ) == [False, True]


def test_needs_choices_is_true_for_a_hand_alternative_cost_the_targeting_hints_never_saw() -> None:
    """The owner's report, restated as the smallest fixture that reproduces
    it: Wistfulness and Solitude both target only on their enter-the-
    battlefield trigger, which `_spell_text` strips before it ever reaches
    `cast.targeting` - so `targets_anything`/`needs_x`/`modes` are all false
    or absent, exactly like a card with nothing to choose. The one place a
    hand-zone alternative cost (evoke) is visible before the affordance
    itself has been fetched is the card's own `cast_options`
    (`serialize._cast_options_of`, published on every hand card in the board
    poll) - `needsChoices` must read it, or the page never fetches the
    affordance and the evoke chip is never drawn."""
    wistfulness = {
        "id": "w1",
        "name": "Wistfulness",
        "zone": "hand",
        "controller": "alice",
        "type_line": "Enchantment Creature",
        "cast": {
            "mana_cost": "{3}{G}{G}",
            "needs_x": False,
            "modes": None,
            "targeting": {
                "targets_anything": False,
                "understood": True,
                "minimum": 0,
                "maximum": 0,
                "requirements": [],
            },
        },
        "abilities": [],
        "cast_options": [
            {
                "keyword": "Evoke",
                "rule": "CR 702.74a",
                "pays_mana_cost": False,
                "cost": "{G}",
                "usable_now": True,
                "why_not": None,
            }
        ],
    }
    solitude = {
        **wistfulness,
        "id": "s1",
        "name": "Solitude",
        "cast_options": [
            {
                "keyword": "Evoke",
                "rule": "CR 702.74a",
                "pays_mana_cost": False,
                "cost": None,
                "usable_now": True,
                "why_not": None,
            }
        ],
    }
    no_alt_cost = {**wistfulness, "cast_options": []}
    assert run_module(
        "actions.js",
        "[m.needsChoices(wistfulness, null), m.needsChoices(solitude, null), "
        "m.needsChoices(no_alt_cost, null)]",
        wistfulness=wistfulness,
        solitude=solitude,
        no_alt_cost=no_alt_cost,
    ) == [True, True, False]


def test_bolt_body_carries_target_and_all_sources() -> None:
    body = run_module(
        "actions.js",
        "(() => { let a = m.begin('cast', bolt, {}); a = m.withAffordance(a, aff); "
        "a = m.chooseTarget(a, 'bob'); "
        "return [m.readyToFire(a), m.bodyFor(a, 'alice', ['m1', 'm2'])]; })()",
        bolt=BOLT,
        aff=BOLT_AFF,
    )
    assert body == [
        True,
        {"player": "alice", "card_id": "b1", "targets": ["bob"], "mana_sources": ["m1", "m2"]},
    ]


def test_kozilek_flow_same_player_twice() -> None:
    result = run_module(
        "actions.js",
        """(() => {
          let a = m.begin('cast', koz, {});
          const before = m.affordanceQuery(a);
          a = m.toggleMode(a, 1); a = m.toggleMode(a, 2); a = m.setX(a, 1);
          const q = m.affordanceQuery(a);
          a = m.withAffordance(a, aff);
          a = m.chooseTarget(a, 'alice'); a = m.chooseTarget(a, 'alice');
          return [before, q, m.readyToFire(a), m.bodyFor(a, 'alice', ['w1', 'w2', 'w3'])];
        })()""",
        koz=KOZILEK,
        aff=KOZ_AFF,
    )
    assert result[0] == {}
    assert result[1] == {"modes": [1, 2], "x_value": 1}
    assert result[2] is True
    assert result[3] == {
        "player": "alice",
        "card_id": "kc",
        "targets": ["alice", "alice"],
        "modes": [1, 2],
        "x_value": 1,
        "mana_sources": ["w1", "w2", "w3"],
    }


def test_choosing_a_target_again_unfills_it() -> None:
    targets = run_module(
        "actions.js",
        "(() => { let a = m.withAffordance(m.begin('cast', bolt, {}), aff); "
        "a = m.chooseTarget(a, 'bob'); a = m.chooseTarget(a, 'bob'); "
        "return m.bodyFor(a, 'alice', []).targets; })()",
        bolt=BOLT,
        aff=BOLT_AFF,
    )
    assert targets == []


def test_modes_are_not_ready_until_enough_are_chosen() -> None:
    assert run_module(
        "actions.js",
        "[m.modesReady(m.begin('cast', koz, {})), "
        "m.modesReady(m.toggleMode(m.toggleMode(m.begin('cast', koz, {}), 1), 3))]",
        koz=KOZILEK,
    ) == [False, True]


def test_pinned_source_leads_the_mana_sources() -> None:
    body = run_module(
        "actions.js",
        "m.bodyFor(m.pinSource(m.withAffordance(m.chooseTarget("
        "m.begin('cast', bolt, {}), 'bob'), aff), 'd1', 'R'), 'alice', ['d1', 'm1'])",
        bolt=BOLT,
        aff=BOLT_AFF,
    )
    assert body["mana_sources"] == [{"card_id": "d1", "colors": ["R"]}, "m1"]


def test_a_colourless_pinned_source_leads_the_mana_sources_as_a_bare_id() -> None:
    """Pinning a source with no colour (`mana.js`'s `pin(pinned, id, null)` -
    what the page does when `colorOptions` comes back empty,
    a one-option ability's `mana_options: null`) must not turn into the
    coloured `{card_id, colors}` shape `test_pinned_source_leads_the_mana_sources`
    exercises - it goes out as a bare id, same as any other untapped source,
    still first in the list."""
    body = run_module(
        "actions.js",
        "m.bodyFor(m.pinSource(m.withAffordance(m.chooseTarget("
        "m.begin('cast', bolt, {}), 'bob'), aff), 'd1', null), 'alice', ['d1', 'm1'])",
        bolt=BOLT,
        aff=BOLT_AFF,
    )
    assert body["mana_sources"] == ["d1", "m1"]


def test_activate_body_and_endpoint() -> None:
    land = {
        "id": "d1",
        "name": "Sunbaked Canyon",
        "zone": "battlefield",
        "controller": "alice",
        "abilities": [
            {
                "index": 0,
                "text": "{T}, Pay 1 life: Add {R} or {W}.",
                "is_mana_ability": True,
                "needs_x": False,
                "mana_options": [["R"], ["W"]],
                "targeting": {
                    "targets_anything": False,
                    "understood": True,
                    "minimum": 0,
                    "maximum": 0,
                    "requirements": [],
                },
            }
        ],
    }
    result = run_module(
        "actions.js",
        "(() => { let a = m.begin('activate', land, { abilityIndex: 0 }); "
        "a = m.chooseColor(a, 'W'); "
        "return [m.endpointFor(a), m.bodyFor(a, 'alice', ['d1']), m.readyToFire(a)]; })()",
        land=land,
    )
    assert result == [
        "actions/activate",
        {"player": "alice", "card_id": "d1", "ability_index": 0, "color": "W"},
        True,
    ]


def test_a_mana_ability_activation_offers_another_untapped_source() -> None:
    """A filter land's `{1}, {T}: Add ...` needs its generic mana paid from
    somewhere else - only the land's own id drops out of the offer, not the
    whole list, so a second untapped source is still there to pay it."""
    land = {
        "id": "d1",
        "name": "Cascade Bluffs",
        "zone": "battlefield",
        "controller": "alice",
        "abilities": [
            {
                "index": 0,
                "text": "{1}, {T}: Add {U} or {R}.",
                "is_mana_ability": True,
                "needs_x": False,
                "mana_options": [["U"], ["R"]],
                "targeting": {
                    "targets_anything": False,
                    "understood": True,
                    "minimum": 0,
                    "maximum": 0,
                    "requirements": [],
                },
            }
        ],
    }
    body = run_module(
        "actions.js",
        "m.bodyFor(m.begin('activate', land, { abilityIndex: 0 }), 'alice', ['d1', 'm1'])",
        land=land,
    )
    assert body["mana_sources"] == ["m1"]


# -- specials (CR 116.2: foretell, plot, suspend) never gate on the card's --
# -- own cast.targeting, and still need to pay their own cost --------------


def test_special_action_is_ready_regardless_of_the_cards_own_targeting() -> None:
    """CR 116.2h: foretell exiles a card face down, choosing nothing about
    the spell it will become - Lightning Bolt's "any target" must not block
    a foretell of it from firing."""
    result = run_module(
        "actions.js",
        "(() => { let a = m.begin('special', bolt, { keyword: 'Foretell' }); "
        "return [m.readyToFire(a), m.endpointFor(a)]; })()",
        bolt=BOLT,
    )
    assert result == [True, "actions/foretell"]


def test_special_action_body_carries_mana_sources() -> None:
    """`SpecialActionRequest` accepts `mana_sources`, and the engine only
    auto-taps what it is handed - foretell's `{2}` (and plot's, suspend's)
    has to be payable from the request body like any other cost."""
    body = run_module(
        "actions.js",
        "m.bodyFor(m.begin('special', bolt, { keyword: 'Foretell' }), 'alice', ['m1', 'm2'])",
        bolt=BOLT,
    )
    assert body == {"player": "alice", "card_id": "b1", "mana_sources": ["m1", "m2"]}


DIVIDING_PW = {
    "id": "pw1",
    "name": "Test Planeswalker",
    "zone": "battlefield",
    "controller": "alice",
    "type_line": "Legendary Planeswalker",
    "abilities": [
        {
            "index": 0,
            "text": "-3: Divide two damage among any number of target creatures.",
            "is_mana_ability": False,
            "needs_x": False,
            "mana_options": None,
            "targeting": {
                "targets_anything": True,
                "understood": True,
                "minimum": 1,
                "maximum": 2,
                "requirements": [],
            },
        }
    ],
}
DIVIDING_PW_AFF = {
    "targets_anything": True,
    "understood": True,
    "minimum": 1,
    "maximum": 2,
    "requirements": [
        {
            "phrase": "any number of target creatures",
            "count": 2,
            "minimum": 1,
            "unbounded": False,
            "variable_count": False,
            "mode": None,
            "mode_text": None,
        }
    ],
    "division": {"amount": 2},
    "candidates": [
        {"id": "bob", "kind": "player", "name": "bob", "requirements": [0]},
        {"id": "c9", "kind": "card", "name": "Memnite", "requirements": [0]},
    ],
}


def test_an_activated_abilitys_division_sends_shares_too() -> None:
    """`shares` (CR 601.2d) used to be emitted only for a cast; `readyToFire`
    already enforces `sharesValid` for every kind, so an activated ability
    with a division needs `shares` in its body just as much."""
    result = run_module(
        "actions.js",
        "(() => { let a = m.withAffordance(m.begin('activate', pw, "
        "{ abilityIndex: 0 }), aff); a = m.chooseTarget(a, 'bob'); "
        "a = m.chooseTarget(a, 'c9'); a = m.setShare(a, 'bob', 1); "
        "a = m.setShare(a, 'c9', 1); "
        "return [m.readyToFire(a), m.bodyFor(a, 'alice', []).shares]; })()",
        pw=DIVIDING_PW,
        aff=DIVIDING_PW_AFF,
    )
    assert result == [True, [1, 1]]


# -- completeness: the exports the eight cases above don't exercise --------


def test_alt_cost_and_pitch_choices_appear_in_the_body() -> None:
    """`chooseAltCost` and `togglePitch` cover Force of Will-style
    alternative costs (CR 118.9): an index into the card's alternative costs,
    plus the cards pitched to pay one that asks for them."""
    body = run_module(
        "actions.js",
        "(() => { let a = m.begin('cast', memnite, {}); a = m.chooseAltCost(a, 0); "
        "a = m.togglePitch(a, 'c2'); a = m.togglePitch(a, 'c3'); a = m.togglePitch(a, 'c3'); "
        "return m.bodyFor(a, 'alice', []); })()",
        memnite=MEMNITE,
    )
    assert body == {
        "player": "alice",
        "card_id": "mm",
        "alternative_cost": 0,
        "choosing": ["c2"],
    }


def test_convoke_and_delve_choices_appear_in_the_body() -> None:
    """`toggleConvoke` (CR 702.51a) and `toggleDelve` (CR 702.66a) each toggle
    an id into their own list; a second click on the same id removes it."""
    body = run_module(
        "actions.js",
        "(() => { let a = m.begin('cast', memnite, {}); a = m.toggleConvoke(a, 'g1'); "
        "a = m.toggleConvoke(a, 'g2'); a = m.toggleConvoke(a, 'g2'); a = m.toggleDelve(a, 'gy1'); "
        "return m.bodyFor(a, 'alice', []); })()",
        memnite=MEMNITE,
    )
    assert body == {
        "player": "alice",
        "card_id": "mm",
        "convoke": [{"card_id": "g1"}],
        "delve": ["gy1"],
    }


SPLIT = {
    "id": "sp1",
    "name": "Electrolyze",
    "zone": "hand",
    "controller": "alice",
    "type_line": "Instant",
    "cast": {
        "mana_cost": "{1}{U}{R}",
        "needs_x": False,
        "modes": None,
        "targeting": {
            "targets_anything": True,
            "understood": True,
            "minimum": 1,
            "maximum": 2,
            "requirements": [
                {
                    "phrase": "up to two target creatures and/or players",
                    "count": 2,
                    "minimum": 1,
                    "unbounded": False,
                    "variable_count": False,
                    "mode": None,
                    "mode_text": None,
                }
            ],
        },
    },
    "abilities": [],
}
SPLIT_AFF = {
    "targets_anything": True,
    "understood": True,
    "minimum": 1,
    "maximum": 2,
    "requirements": [
        {
            "phrase": "up to two target creatures and/or players",
            "count": 2,
            "minimum": 1,
            "unbounded": False,
            "variable_count": False,
            "mode": None,
            "mode_text": None,
        }
    ],
    "division": {"amount": 2},
    "candidates": [
        {"id": "bob", "kind": "player", "name": "bob", "requirements": [0]},
        {"id": "c9", "kind": "card", "name": "Memnite", "requirements": [0]},
    ],
}


def test_setshare_divides_damage_between_two_targets() -> None:
    """CR 601.2d: a divided effect's `shares` line up with `targets`, one
    entry per target in the same order."""
    result = run_module(
        "actions.js",
        "(() => { let a = m.withAffordance(m.begin('cast', split, {}), aff); "
        "a = m.chooseTarget(a, 'bob'); a = m.chooseTarget(a, 'c9'); "
        "a = m.setShare(a, 'bob', 1); a = m.setShare(a, 'c9', 1); "
        "return [m.readyToFire(a), m.bodyFor(a, 'alice', []).shares]; })()",
        split=SPLIT,
        aff=SPLIT_AFF,
    )
    assert result == [True, [1, 1]]


def test_unpin_source_drops_it_from_the_body() -> None:
    sources = run_module(
        "actions.js",
        "(() => { let a = m.pinSource(m.begin('cast', memnite, {}), 'd1', 'R'); "
        "a = m.unpinSource(a, 'd1'); "
        "return m.bodyFor(a, 'alice', ['d1', 'm1']).mana_sources; })()",
        memnite=MEMNITE,
    )
    assert sources == ["d1", "m1"]


KARN = {
    "id": "k1",
    "name": "Karn, the Great Creator",
    "zone": "battlefield",
    "controller": "alice",
    "type_line": "Legendary Planeswalker",
    "abilities": [
        {
            "index": 0,
            "text": "+1: Up to one target noncreature artifact...",
            "is_mana_ability": False,
            "needs_x": False,
            "mana_options": None,
            "targeting": {
                "targets_anything": True,
                "understood": True,
                "minimum": 0,
                "maximum": 1,
                "requirements": [],
            },
        }
    ],
}
KARN_AFF = {
    "targets_anything": True,
    "understood": True,
    "minimum": 0,
    "maximum": 1,
    "requirements": [
        {
            "phrase": "up to one target noncreature artifact",
            "count": 1,
            "minimum": 0,
            "unbounded": False,
            "variable_count": False,
            "mode": None,
            "mode_text": None,
        }
    ],
    "division": None,
    "candidates": [{"id": "c9", "kind": "card", "name": "Memnite", "requirements": [0]}],
}


def test_an_up_to_slot_needs_done_before_it_can_fire_empty() -> None:
    """Karn, the Great Creator's `+1` again: "up to one" (CR 115.6) must not
    fire empty just because nothing was clicked - `markDone` is the
    deliberate way to say "I looked, and I'm choosing none"."""
    result = run_module(
        "actions.js",
        "(() => { let a = m.withAffordance(m.begin('activate', karn, "
        "{ abilityIndex: 0 }), aff); const before = m.readyToFire(a); "
        "a = m.markDone(a); return [before, m.readyToFire(a)]; })()",
        karn=KARN,
        aff=KARN_AFF,
    )
    assert result == [False, True]


def test_needs_explicit_fire_covers_pinned_division_and_up_to_slots() -> None:
    """`needsExplicitFire` is the one predicate the Cast button and
    `readyToFire`'s own open-slot gate both read - pinned mana, a division,
    or any "up to"/unbounded slot (CR 115.6, CR 601.2d) all mean "wait for
    the player to say so" rather than auto-firing the moment the
    announcement becomes legal. The filled-to-capacity "up to one" case is
    the one that regressed: an "up to one" slot that already has its one
    target chosen is still not exact, and must still ask for an explicit
    Cast rather than firing on its own."""
    result = run_module(
        "actions.js",
        """[
          m.needsExplicitFire({
            pinned: [{ card_id: 'd1', color: 'R' }], affordance: null, slots: [],
          }),
          m.needsExplicitFire({ pinned: [], affordance: { division: { amount: 2 } },
            slots: [{ count: 1, minimum: 1, targets: ['a'] }] }),
          m.needsExplicitFire({ pinned: [], affordance: null,
            slots: [{ count: 1, minimum: 0, targets: [] }] }),
          m.needsExplicitFire({ pinned: [], affordance: null,
            slots: [{ count: 1, minimum: 0, targets: ['a'] }] }),
          m.needsExplicitFire({ pinned: [], affordance: null,
            slots: [{ count: null, minimum: 0, targets: [] }] }),
          m.needsExplicitFire({ pinned: [], affordance: null,
            slots: [{ count: 1, minimum: 1, targets: ['a'] }] }),
        ]""",
    )
    assert result == [
        True,  # pinned mana alone
        True,  # a division alone, slot itself exact
        True,  # "up to one", empty
        True,  # "up to one", already filled to its cap - the regression case
        True,  # unbounded (count: null), empty
        False,  # an ordinary exact slot, nothing else in play
    ]


def test_needs_explicit_fire_waits_for_an_unchosen_available_alternative_cost() -> None:
    """The owner's report ("I'm not able to evoke through webUI ... I tried to
    evoke Wistfulness"): a non-targeting cast with no unbounded slot and no
    pinned mana used to be treated as decision-free and fired the instant its
    affordance landed, so the casting strip's evoke chip
    was never clickable - the cast had already gone out at full price.

    A CR 118.9 alternative cost the affordance published as an option is a
    real, unmade choice, exactly like an unbounded target slot already is -
    it must hold the fire until the player picks it or the announcement is
    marked done some other way. Nothing here names a keyword: the branch is
    on `alternative_costs[i].available`, published by the engine, never on
    what the option is called."""
    no_targets_no_alt = {
        "pinned": [],
        "affordance": {"alternative_costs": []},
        "slots": [],
        "altCost": None,
    }
    available_alt = {
        "pinned": [],
        "affordance": {
            "alternative_costs": [
                {"index": 0, "keyword": "Evoke", "available": True, "unavailable": None}
            ]
        },
        "slots": [],
        "altCost": None,
    }
    only_unavailable_alt = {
        "pinned": [],
        "affordance": {
            "alternative_costs": [
                {
                    "index": 0,
                    "keyword": "Evoke",
                    "available": False,
                    "unavailable": "not enough mana",
                }
            ]
        },
        "slots": [],
        "altCost": None,
    }
    chosen_alt = {
        "pinned": [],
        "affordance": {
            "alternative_costs": [
                {"index": 0, "keyword": "Evoke", "available": True, "unavailable": None}
            ]
        },
        "slots": [],
        "altCost": 0,
    }
    targets_and_available_alt = {
        "pinned": [],
        "affordance": {
            "alternative_costs": [
                {"index": 0, "keyword": "Evoke", "available": True, "unavailable": None}
            ]
        },
        "slots": [{"count": 1, "minimum": 1, "targets": ["a"]}],
        "altCost": None,
    }
    result = run_module(
        "actions.js",
        """[
          m.needsExplicitFire(no_targets_no_alt),
          m.needsExplicitFire(available_alt),
          m.needsExplicitFire(only_unavailable_alt),
          m.needsExplicitFire(chosen_alt),
          m.needsExplicitFire(targets_and_available_alt),
        ]""",
        no_targets_no_alt=no_targets_no_alt,
        available_alt=available_alt,
        only_unavailable_alt=only_unavailable_alt,
        chosen_alt=chosen_alt,
        targets_and_available_alt=targets_and_available_alt,
    )
    assert result == [
        False,  # no targets, no alternative cost - auto-fires, unchanged
        True,  # an available alternative cost, unchosen - waits
        False,  # the only alternative cost is unavailable - auto-fires
        False,  # the available alternative cost was already chosen - fires
        True,  # an exact filled target slot AND an available alternative cost - waits
    ]


def test_ready_to_fire_waits_for_the_chosen_alt_costs_own_object_requirement() -> None:
    """The third problem the task brief names: the page used to
    dry-run the cast the instant Evoke was picked, with `choosing` still
    empty - Solitude's evoke costs "exile a white card from your hand", so
    that dry run came back refused before the player ever got to click a
    pitch chip, and every intermediate click on the way to `requires` posted
    another refused dry run. `readyToFire` must not consider the announcement
    ready until `action.choosing` has caught up with the *chosen* option's
    own `requires` - an unchosen or unavailable option (Wistfulness's
    mana-only evoke, `requires: 0`) must not gate anything at all."""
    solitude_alt = {
        "index": 0,
        "keyword": "Evoke",
        "requires": 1,
        "available": True,
        "unavailable": None,
        "candidates": [{"id": "w1", "kind": "card", "name": "Savannah Lions", "pays": "exile"}],
    }
    not_chosen = {
        "pinned": [],
        "slots": [],
        "modes": [],
        "xValue": None,
        "abilityIndex": None,
        "card": {},
        "kind": "cast",
        "affordance": {"alternative_costs": [solitude_alt]},
        "altCost": None,
        "choosing": [],
    }
    chosen_nothing_pitched = {**not_chosen, "altCost": 0}
    chosen_and_pitched = {**not_chosen, "altCost": 0, "choosing": ["w1"]}
    wistfulness_alt = {**solitude_alt, "requires": 0, "candidates": []}
    mana_only_chosen = {
        **not_chosen,
        "affordance": {"alternative_costs": [wistfulness_alt]},
        "altCost": 0,
    }
    result = run_module(
        "actions.js",
        """[
          m.readyToFire(not_chosen),
          m.readyToFire(chosen_nothing_pitched),
          m.readyToFire(chosen_and_pitched),
          m.readyToFire(mana_only_chosen),
        ]""",
        not_chosen=not_chosen,
        chosen_nothing_pitched=chosen_nothing_pitched,
        chosen_and_pitched=chosen_and_pitched,
        mana_only_chosen=mana_only_chosen,
    )
    assert result == [
        True,  # nothing chosen yet - the alt cost's own object requirement doesn't apply
        False,  # Evoke chosen, nothing pitched yet - not ready
        True,  # Evoke chosen and the one white card pitched - ready
        True,  # Wistfulness's mana-only evoke chosen, requires 0 - ready immediately
    ]


# -- crew (CR 702.122a): the Vehicle's own action kind ----------------------

SMUGGLERS_COPTER = {
    "id": "sc",
    "name": "Smuggler's Copter",
    "zone": "battlefield",
    "controller": "alice",
    "type_line": "Artifact Vehicle",
    "abilities": [],
}


def test_crew_needs_at_least_one_creature() -> None:
    """CR 702.122b: a creature crews a Vehicle when it's tapped to pay the
    cost - `crewing` is that set of creatures, and it must be non-empty
    before the request is ready to fire."""
    result = run_module(
        "actions.js",
        "(() => { let a = m.begin('crew', copter, {}); const before = m.readyToFire(a); "
        "a = m.toggleCrewing(a, 'g1'); "
        "return [before, m.readyToFire(a), m.endpointFor(a), m.bodyFor(a, 'alice', [])]; })()",
        copter=SMUGGLERS_COPTER,
    )
    assert result == [
        False,
        True,
        "actions/crew",
        {"player": "alice", "card_id": "sc", "crewing": ["g1"]},
    ]


def test_toggling_crewing_twice_removes_it() -> None:
    crewing = run_module(
        "actions.js",
        "(() => { let a = m.begin('crew', copter, {}); a = m.toggleCrewing(a, 'g1'); "
        "a = m.toggleCrewing(a, 'g1'); return m.bodyFor(a, 'alice', []).crewing; })()",
        copter=SMUGGLERS_COPTER,
    )
    assert crewing == []


# -- station (CR 702.184a): one creature tapped, not a list ------------------

EXTINGUISHER_BATTLESHIP = {
    "id": "eb",
    "name": "Extinguisher Battleship",
    "zone": "battlefield",
    "controller": "alice",
    "type_line": "Artifact Spacecraft",
    "keywords": ["station"],
    "abilities": [],
}


def test_station_needs_exactly_one_creature_and_a_second_click_replaces_it() -> None:
    result = run_module(
        "actions.js",
        "(() => { let a = m.begin('station', ship, {}); const before = m.readyToFire(a); "
        "a = m.selectTapping(a, 'c1'); const first = m.bodyFor(a, 'alice', []); "
        "a = m.selectTapping(a, 'c2'); "
        "return [before, m.readyToFire(a), m.endpointFor(a), first, "
        "m.bodyFor(a, 'alice', [])]; })()",
        ship=EXTINGUISHER_BATTLESHIP,
    )
    assert result == [
        False,
        True,
        "actions/station",
        {"player": "alice", "card_id": "eb", "tapping": "c1"},
        {"player": "alice", "card_id": "eb", "tapping": "c2"},
    ]


def test_selecting_the_station_creature_twice_clears_it() -> None:
    ready = run_module(
        "actions.js",
        "(() => { let a = m.begin('station', ship, {}); a = m.selectTapping(a, 'c1'); "
        "a = m.selectTapping(a, 'c1'); return [a.tapping, m.readyToFire(a)]; })()",
        ship=EXTINGUISHER_BATTLESHIP,
    )
    assert ready == [None, False]


# -- CR 601.3 play permissions: casting from a zone other than the hand -----


def test_from_zone_is_sent_only_when_begun_from_a_permission() -> None:
    """`fromZone` (CR 601.3's dynamic play permissions - cascade, suspend's
    own third ability) defaults to unset, matching `CastRequest.from_zone`'s
    own "hand" default (`schemas.py`) - only a cast begun from a
    permission sends it at all."""
    result = run_module(
        "actions.js",
        "(() => { const ordinary = m.begin('cast', memnite, {}); "
        "const fromExile = m.begin('cast', memnite, { fromZone: 'exile' }); "
        "return [m.bodyFor(ordinary, 'alice', []), m.bodyFor(fromExile, 'alice', [])]; })()",
        memnite=MEMNITE,
    )
    assert "from_zone" not in result[0]
    assert result[1]["from_zone"] == "exile"


# -- targetSlotIndex: the one place a board click's slot is decided --------


# -- item 7: a mode/X change drops a click still queued from before it -----


def test_toggling_a_mode_drops_any_queued_pending_target() -> None:
    """A click queued before the affordance arrived (`chooseTarget`'s own
    `pendingTargets` escape hatch) must not survive a mode change: the change
    starts a fresh affordance fetch against a possibly different targeting
    profile, and replaying a stale click into it once that fetch lands could
    fill a slot the player never actually clicked for under the new modes."""
    result = run_module(
        "actions.js",
        "(() => { let a = m.chooseTarget(m.begin('cast', koz, {}), 'alice'); "
        "const queuedBeforeToggle = a.pendingTargets; "
        "a = m.toggleMode(a, 1); "
        "const queuedAfterToggle = a.pendingTargets; "
        "a = m.withAffordance(a, koz_aff); "
        "return [queuedBeforeToggle, queuedAfterToggle, m.bodyFor(a, 'alice', []).targets]; })()",
        koz=KOZILEK,
        koz_aff=KOZ_AFF,
    )
    assert result == [["alice"], [], []]


def test_announcing_x_drops_any_queued_pending_target() -> None:
    """Same reasoning as the mode-toggle case above: announcing X restarts
    the affordance fetch too."""
    result = run_module(
        "actions.js",
        "(() => { let a = m.chooseTarget(m.begin('cast', koz, {}), 'alice'); "
        "a = m.setX(a, 2); "
        "const queuedAfterX = a.pendingTargets; "
        "a = m.withAffordance(a, koz_aff); "
        "return [queuedAfterX, m.bodyFor(a, 'alice', []).targets]; })()",
        koz=KOZILEK,
        koz_aff=KOZ_AFF,
    )
    assert result == [[], []]


def test_an_emptied_x_is_not_cast_as_zero() -> None:
    result = run_module(
        "actions.js",
        "(() => { let a = m.withAffordance(m.begin('cast', koz, {}), koz_aff); "
        "a = m.setX(m.setX(a, 2), null); "
        "return [a.xValue, m.readyToFire(m.withAffordance(a, koz_aff))]; })()",
        koz={**KOZILEK, "cast": {**KOZILEK["cast"], "modes": None}},
        koz_aff={**KOZ_AFF, "requirements": [], "candidates": []},
    )
    assert result == [None, False]


def test_target_slot_index_defers_to_active_slot_index_by_default() -> None:
    """No manual focus (`focusSlot: null`, `begin`'s own default) means the
    board click and the board's highlight both fall back to
    `targeting.js`'s own `activeSlotIndex` guess."""
    result = run_module(
        "actions.js",
        "(() => { let a = m.withAffordance(m.begin('cast', koz, {}), koz_aff); "
        "a = m.toggleMode(a, 1); a = m.toggleMode(a, 2); "
        "a = m.withAffordance(a, koz_aff); "
        "return m.targetSlotIndex(a); })()",
        koz=KOZILEK,
        koz_aff=KOZ_AFF,
    )
    assert result == 0


def test_target_slot_index_honours_an_explicit_focus() -> None:
    """A slot chip's own click (`onFocusSlot`) pins `action.focusSlot` -
    `targetSlotIndex` must return exactly that slot rather than whichever
    `activeSlotIndex` would otherwise pick."""
    result = run_module(
        "actions.js",
        "(() => { let a = m.withAffordance(m.begin('cast', koz, {}), koz_aff); "
        "a = m.toggleMode(a, 1); a = m.toggleMode(a, 2); "
        "a = m.withAffordance(a, koz_aff); "
        "a = { ...a, focusSlot: 1 }; "
        "return m.targetSlotIndex(a); })()",
        koz=KOZILEK,
        koz_aff=KOZ_AFF,
    )
    assert result == 1


def test_target_slot_index_ignores_a_stale_out_of_range_focus() -> None:
    """A focus left over from a slot list that has since shrunk (a mode
    toggled off, clearing `slots`) must not point past the end of the new
    one - falling back to `activeSlotIndex` is the safe default."""
    result = run_module(
        "actions.js",
        "(() => { let a = m.withAffordance(m.begin('cast', bolt, {}), aff); "
        "a = { ...a, focusSlot: 5 }; "
        "return m.targetSlotIndex(a); })()",
        bolt=BOLT,
        aff=BOLT_AFF,
    )
    assert result == 0


# -- pinning WHICH mana ability (API2) --------------------------------------


def test_a_pinned_ability_index_reaches_the_request_body() -> None:
    """`pinSource` takes the chosen ability index as its fourth argument and
    it survives all the way to `bodyFor`'s `mana_sources` as
    `ManaSource.ability_index` - Eldrazi Temple's restricted {C}{C} is index
    1, and without this the request could only ever name index 0."""
    body = run_module(
        "actions.js",
        "m.bodyFor(m.pinSource(m.begin('cast', memnite, {}), 'et1', null, 1), "
        "'alice', ['et1', 'm1'])",
        memnite=MEMNITE,
    )
    assert body["mana_sources"] == [{"card_id": "et1", "ability_index": 1}, "m1"]


def test_a_pinned_ability_index_and_colour_both_reach_the_request_body() -> None:
    body = run_module(
        "actions.js",
        "m.bodyFor(m.pinSource(m.begin('cast', memnite, {}), 'f1', 'R', 1), 'alice', ['f1'])",
        memnite=MEMNITE,
    )
    assert body["mana_sources"] == [{"card_id": "f1", "colors": ["R"], "ability_index": 1}]


def test_a_pin_that_names_no_ability_keeps_todays_wire_shapes() -> None:
    """The regression guard: a source pinned without an ability named - what
    every one-mana-ability permanent still does - serializes exactly as it
    did before `ability_index` existed, so the engine's `auto_tap` keeps
    solving the common case."""
    bodies = run_module(
        "actions.js",
        "[m.bodyFor(m.pinSource(m.begin('cast', memnite, {}), 'd1', null), 'alice', ['d1', 'm1']),"
        " m.bodyFor(m.pinSource(m.begin('cast', memnite, {}), 'd1', 'R'), 'alice', ['d1'])]",
        memnite=MEMNITE,
    )
    assert bodies[0]["mana_sources"] == ["d1", "m1"]
    assert bodies[1]["mana_sources"] == [{"card_id": "d1", "colors": ["R"]}]


def test_a_mana_abilitys_own_source_is_still_dropped_when_it_names_an_index() -> None:
    """The `isManaAbility` filter in `bodyFor` reads `card_id` off whichever
    shape a source came out as - a bare id, a coloured `ManaSource`, or now
    one carrying `ability_index`."""
    land = {
        "id": "d1",
        "name": "Cascade Bluffs",
        "zone": "battlefield",
        "controller": "alice",
        "type_line": "Land",
        "abilities": [
            {"index": 0, "text": "{T}: Add {C}.", "is_mana_ability": True},
            {"index": 1, "text": "{U/R}, {T}: Add {U}{U}.", "is_mana_ability": True},
        ],
    }
    body = run_module(
        "actions.js",
        "m.bodyFor(m.pinSource(m.begin('activate', land, { abilityIndex: 1 }), 'd1', null, 1),"
        " 'alice', ['d1', 'm1'])",
        land=land,
    )
    assert body["mana_sources"] == ["m1"]


# -- CR 601.2b's optional additional costs -------------------------------------
#
# The reported defect (2026-09-20): "Sowing Mycospawn, cast with kicker didn't
# work. I simply wasn't presented with option to pay the kicker." A kicker card
# targets nothing, has no X and no modes, so `needsChoices` read false, the
# affordance was never fetched, `needsExplicitFire` read false, and the cast
# fired at its unkicked price on the click that opened the menu. Fixtures are
# real hand-card views (`affordances.cast_hints`' `additional_costs`), and not
# the reported card: Mold Shambler prints `Kicker {1}{G}`, Consign to Memory
# prints the repeatable `Replicate {1}` (CR 702.56a's "any number of times"),
# and March of Otherworldly Light prints a cost this engine cannot charge.

MOLD_SHAMBLER = {
    "id": "ms",
    "name": "Mold Shambler",
    "mana_cost": "{3}{G}",
    "zone": "hand",
    "controller": "alice",
    "type_line": "Creature - Fungus Beast",
    "cast": {
        "mana_cost": "{3}{G}",
        "needs_x": False,
        "modes": None,
        "targeting": {
            "targets_anything": False,
            "understood": True,
            "minimum": 0,
            "maximum": 0,
            "requirements": [],
        },
        "additional_costs": [
            {
                "keyword": "Kicker",
                "cost": "{1}{G}",
                "rule": "CR 702.33a",
                "repeatable": False,
                "understood": True,
            }
        ],
    },
    "abilities": [],
}
CONSIGN_TO_MEMORY = {
    **MOLD_SHAMBLER,
    "id": "ctm",
    "name": "Consign to Memory",
    "mana_cost": "{U}",
    "cast": {
        **MOLD_SHAMBLER["cast"],
        "mana_cost": "{U}",
        "additional_costs": [
            {
                "keyword": "Replicate",
                "cost": "{1}",
                "rule": "CR 702.56a",
                "repeatable": True,
                "understood": True,
            }
        ],
    },
}
MARCH_OF_OTHERWORLDLY_LIGHT = {
    **MOLD_SHAMBLER,
    "id": "march",
    "name": "March of Otherworldly Light",
    "mana_cost": "{X}{W}",
    "cast": {
        **MOLD_SHAMBLER["cast"],
        "mana_cost": "{X}{W}",
        "additional_costs": [
            {
                "keyword": None,
                "cost": "you may exile any number of white cards from your hand",
                "rule": "CR 118.8b",
                "repeatable": False,
                "understood": False,
            }
        ],
    },
}


def test_a_printed_optional_cost_is_a_choice_worth_stopping_for() -> None:
    """`needsChoices` is what decides whether a cast opens the casting
    strip at all, and `needsExplicitFire` is what keeps it open until the
    player clicks Cast - the two gates the reported cast walked straight
    past."""
    assert run_module(
        "actions.js",
        """(() => {
          const a = m.begin('cast', shambler, {});
          return [
            m.needsChoices(shambler, null),
            m.needsExplicitFire(a),
            m.needsChoices(bolt, null) && m.needsExplicitFire(m.begin('cast', memnite, {})),
          ];
        })()""",
        shambler=MOLD_SHAMBLER,
        bolt=BOLT,
        memnite=MEMNITE,
    ) == [True, True, False]


def test_an_optional_cost_the_engine_cannot_charge_still_stops_the_cast() -> None:
    """Failing closed out loud: the player is shown the printed option and
    told the engine cannot charge it, rather than the card firing as though
    it printed nothing."""
    assert run_module(
        "actions.js",
        "[m.needsChoices(march, null), m.needsExplicitFire(m.begin('cast', march, {}))]",
        march=MARCH_OF_OTHERWORLDLY_LIGHT,
    ) == [True, True]


def test_a_kicked_cast_says_so_in_its_body() -> None:
    assert run_module(
        "actions.js",
        """(() => {
          let a = m.begin('cast', shambler, {});
          a = m.setOptionalCost(a, 'Kicker', 1);
          return m.bodyFor(a, 'alice', ['f1']);
        })()""",
        shambler=MOLD_SHAMBLER,
    ) == {
        "player": "alice",
        "card_id": "ms",
        "optional_costs": [{"keyword": "Kicker", "times": 1}],
        "mana_sources": ["f1"],
    }


def test_an_unkicked_cast_says_nothing_about_optional_costs() -> None:
    """Zero is not "kicked nothing times": the key is left off entirely, the
    same shape every cast written before the field existed sends."""
    assert run_module(
        "actions.js",
        """(() => {
          let a = m.begin('cast', shambler, {});
          a = m.setOptionalCost(a, 'Kicker', 1);
          a = m.setOptionalCost(a, 'Kicker', 0);
          return m.bodyFor(a, 'alice', []);
        })()""",
        shambler=MOLD_SHAMBLER,
    ) == {"player": "alice", "card_id": "ms"}


def test_a_repeatable_cost_carries_the_count_the_player_chose() -> None:
    """CR 702.56a's replicate is announced "any number of times" - a boolean
    here would silently cap it at one."""
    assert run_module(
        "actions.js",
        """(() => {
          let a = m.begin('cast', consign, {});
          a = m.setOptionalCost(a, 'Replicate', 3);
          return m.bodyFor(a, 'alice', []).optional_costs;
        })()""",
        consign=CONSIGN_TO_MEMORY,
    ) == [{"keyword": "Replicate", "times": 3}]


def test_a_cost_the_engine_cannot_charge_is_never_announced() -> None:
    """There is no keyword to hand back for it, and announcing one the engine
    refuses would turn a visible notice into a refused cast."""
    assert run_module(
        "actions.js",
        """(() => {
          let a = m.begin('cast', march, {});
          a = m.setOptionalCost(a, null, 1);
          return m.bodyFor(a, 'alice', []);
        })()""",
        march=MARCH_OF_OTHERWORLDLY_LIGHT,
    ) == {"player": "alice", "card_id": "march"}


# -- U1: CR 107.3a's X, and CR 709.3's chosen half --------------------------

#: Toxic Deluge: no `{X}` in the mana cost, and an X all the same - "As an
#: additional cost to cast this spell, pay X life." `cast.needs_x` is the
#: server's own answer (`affordances.cast_hints`, pinned in
#: `tests/test_affordances.py`); this file only asserts what the browser does
#: with it.
TOXIC_DELUGE = {
    "id": "td1",
    "name": "Toxic Deluge",
    "zone": "hand",
    "controller": "alice",
    "type_line": "Sorcery",
    "cast": {
        "mana_cost": "{2}{B}",
        "needs_x": True,
        "modes": None,
        "targeting": {
            "targets_anything": False,
            "understood": True,
            "minimum": 0,
            "maximum": 0,
            "requirements": [],
        },
    },
    "abilities": [],
}

WEAR_TEAR = {
    "id": "wt1",
    "name": "Wear",
    "zone": "hand",
    "controller": "alice",
    "type_line": "Instant // Instant",
    "cast": {
        "mana_cost": "{1}{R} // {W}",
        "needs_x": False,
        "modes": None,
        "targeting": {
            "targets_anything": True,
            "understood": True,
            "minimum": 1,
            "maximum": 1,
            "requirements": [
                {
                    "phrase": "target artifact",
                    "count": 1,
                    "minimum": 1,
                    "unbounded": False,
                    "variable_count": False,
                    "mode": None,
                    "mode_text": None,
                }
            ],
        },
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

# -- CR 702.126a's improvise, and a mode the engine cannot read --------------

KAPPA_CANNONEER = {
    "id": "kappa",
    "name": "Kappa Cannoneer",
    "zone": "hand",
    "controller": "alice",
    "type_line": "Artifact Creature - Turtle Warrior",
    "cast": {
        "mana_cost": "{5}{U}",
        "needs_x": False,
        "modes": None,
        "targeting": {
            "targets_anything": False,
            "understood": True,
            "minimum": 0,
            "maximum": 0,
            "requirements": [],
        },
        "object_costs": [{"keyword": "Improvise", "rule": "CR 702.126a"}],
    },
    "abilities": [],
}

THRABEN_CHARM = {
    "id": "tc",
    "name": "Thraben Charm",
    "zone": "hand",
    "controller": "alice",
    "type_line": "Instant",
    "cast": {
        "mana_cost": "{1}{W}",
        "needs_x": False,
        "modes": {
            "instruction": "Choose one -",
            "minimum": 1,
            "maximum": 1,
            "repeatable": False,
            "understood": True,
            "options": [
                {"number": 1, "text": "... to target creature.", "understood": True},
                {"number": 2, "text": "Destroy target enchantment.", "understood": True},
                {
                    "number": 3,
                    "text": "Exile any number of target players' graveyards.",
                    "understood": False,
                    "notice": "cannot be read by this engine",
                },
            ],
        },
        "targeting": {
            "targets_anything": True,
            "understood": False,
            "minimum": 0,
            "maximum": None,
            "requirements": [],
        },
    },
    "abilities": [],
}


def test_a_non_mana_x_is_announced_like_any_other() -> None:
    """The reported defect, at this layer: the announcement must not be
    fireable until X is chosen, and the chosen value must reach the request.
    Nothing here is special-cased to the additional-cost X - `needs_x` is one
    published answer and this is the one reader of it."""
    result = run_module(
        "actions.js",
        "(() => { let a = m.begin('cast', deluge, {}); "
        "const before = m.readyToFire(a); a = m.setX(a, 3); "
        "return [before, m.readyToFire(a), m.bodyFor(a, 'alice', ['s1'])]; })()",
        deluge=TOXIC_DELUGE,
    )
    assert result[0] is False, "a spell with an X to announce may not fire at X=0"
    assert result[1] is True
    assert result[2]["x_value"] == 3


def test_a_non_mana_x_spell_is_never_fired_on_the_click() -> None:
    """`needsChoices` is what the page asks before firing
    straight away. Toxic Deluge targets nothing, has no modes and prints no
    optional additional cost, so every other check in it reads false - the X
    is the only thing standing between the click and a -0/-0 wrath."""
    assert run_module("actions.js", "m.needsChoices(deluge, null)", deluge=TOXIC_DELUGE) is True


def test_the_chosen_half_rides_on_the_cast_and_on_the_affordance() -> None:
    """CR 709.3's chosen half, carried by the one action object: it is sent
    as `CastRequest.spell_face` and asked for in the affordance query, so the
    candidates the player is offered are that half's own (CR 709.3b)."""
    result = run_module(
        "actions.js",
        "(() => { const a = m.begin('cast', wear, { spellFace: 'Tear' }); "
        "return [m.bodyFor(a, 'alice', []), m.affordanceQuery(a), "
        "m.bodyFor(m.begin('cast', wear, {}), 'alice', [])]; })()",
        wear=WEAR_TEAR,
    )
    assert result[0]["spell_face"] == "Tear"
    assert result[1]["spell_face"] == "Tear"
    assert "spell_face" not in result[2], "a cast that named no half sends no face"


def test_a_chosen_half_always_asks_the_server_what_it_targets() -> None:
    """A half's own targeting is not on the card view - `cast.targeting` is
    the printing's combined reading, which is the FRONT half's text - so a
    cast that names a face can never fire off local state alone."""
    assert run_module("actions.js", "m.needsChoices(wear, null, 'Tear')", wear=WEAR_TEAR) is True


def test_x_follows_the_chosen_half() -> None:
    """Each half announces its own X: `needs_x` on the chosen `spell_faces`
    entry is what the strip asks for, not the printing's combined cost."""
    faces = [
        {
            "spell_face": "Consign",
            "name": "Consign",
            "mana_cost": "{1}{U}",
            "type_line": "Instant",
            "needs_x": False,
        },
        {
            "spell_face": "Oblivion",
            "name": "Oblivion",
            "mana_cost": "{X}{B}{B}",
            "type_line": "Sorcery",
            "needs_x": True,
        },
    ]
    card = {**WEAR_TEAR, "cast": {**WEAR_TEAR["cast"], "needs_x": True, "spell_faces": faces}}
    result = run_module(
        "actions.js",
        "[m.needsX(m.begin('cast', card, { spellFace: 'Consign' })), "
        "m.needsX(m.begin('cast', card, { spellFace: 'Oblivion' }))]",
        card=card,
    )
    assert result == [False, True]


def test_improvise_artifacts_appear_in_the_body() -> None:
    """`CastRequest.improvise` takes a flat list of ids, the same shape
    `delve` does; a second click on the same artifact takes it back."""
    body = run_module(
        "actions.js",
        "(() => { let a = m.begin('cast', kappa, {}); a = m.toggleImprovise(a, 'thopter'); "
        "a = m.toggleImprovise(a, 'drum'); a = m.toggleImprovise(a, 'drum'); "
        "return m.bodyFor(a, 'alice', []); })()",
        kappa=KAPPA_CANNONEER,
    )
    assert body == {"player": "alice", "card_id": "kappa", "improvise": ["thopter"]}


def test_an_improvise_card_needs_choices_before_it_is_cast() -> None:
    """The reported defect: nothing else about Kappa Cannoneer asks the
    player anything, so the page fired it at the full {5}{U} on the click
    that opened its own menu, with the artifact-tap step never drawn."""
    assert run_module("actions.js", "m.needsChoices(kappa, null)", kappa=KAPPA_CANNONEER) is True


def test_an_improvise_card_waits_for_an_explicit_cast() -> None:
    assert (
        run_module(
            "actions.js",
            "m.needsExplicitFire(m.begin('cast', kappa, {}))",
            kappa=KAPPA_CANNONEER,
        )
        is True
    )


def test_a_card_paying_with_no_objects_still_fires_on_its_own() -> None:
    assert run_module("actions.js", "m.needsChoices(memnite, null)", memnite=MEMNITE) is False
    assert (
        run_module(
            "actions.js", "m.needsExplicitFire(m.begin('cast', memnite, {}))", memnite=MEMNITE
        )
        is False
    )


def test_a_mode_the_engine_cannot_read_cannot_be_announced() -> None:
    """No silent refusal path: the casting strip offers no chip for it,
    and the store refuses the mode too, so it cannot reach `CastRequest.modes`
    and be refused after the targets have been chosen."""
    modes = run_module(
        "actions.js",
        "(() => { let a = m.begin('cast', charm, {}); a = m.toggleMode(a, 3); "
        "a = m.toggleMode(a, 2); return a.modes; })()",
        charm=THRABEN_CHARM,
    )
    assert modes == [2]


# ------------------------------- the legal-action row an announcement IS ---
#
# The menu read already fetches
# `GET .../legal-actions` on the click that opens a card's menu, and the
# announcement begun from that menu is one of the rows it answered with.
# `rowFor` is what finds it again, and `xRange`/`optionalCostOffer` are the
# two things the casting strip reads off it: the engine's own bounds on the
# X it will accept (`Action.x_range`) and its own verdict on each optional
# additional cost (`ActionRow.optional_costs`). Both were published and read
# by nothing.

CAST_ROW = {
    "kind": "cast",
    "card_id": "b1",
    "ability_index": None,
    "affordable": "yes",
    "x_range": [2, 5],
}
ABILITY_ROW = {
    "kind": "activate",
    "card_id": "b1",
    "ability_index": 0,
    "affordable": "yes",
    "x_range": [0, None],
}
MANA_ROW = {
    "kind": "activate_mana",
    "card_id": "b1",
    "ability_index": 1,
    "affordable": "yes",
    "x_range": [1, 1],
}


def _rows(expression: str, rows: list[dict] | None = None) -> object:
    return run_module("actions.js", expression, bolt=BOLT, rows=rows if rows is not None else [])


def test_the_row_for_a_cast_is_matched_on_card_kind_and_ability() -> None:
    """The three fields that identify an `Action` - `menus.js`'s own
    `matchesAction` rule, reused rather than re-derived."""
    assert (
        _rows(
            "(() => m.rowFor(m.begin('cast', bolt, {}), rows).kind)()",
            rows=[ABILITY_ROW, CAST_ROW],
        )
        == "cast"
    )


def test_the_browsers_one_activate_covers_both_engine_activation_kinds() -> None:
    """`ActionKind` splits an activation into `activate` and `activate_mana`;
    this browser's action state has one `activate` for both, so a row match
    that insisted on the name would find a mana ability's row never."""
    assert (
        _rows(
            "(() => m.rowFor(m.begin('activate', bolt, {abilityIndex: 1}), rows).kind)()",
            rows=[ABILITY_ROW, MANA_ROW],
        )
        == "activate_mana"
    )


def test_no_matching_row_is_no_row_rather_than_the_first_one() -> None:
    assert (
        _rows(
            "(() => m.rowFor(m.begin('activate', bolt, {abilityIndex: 7}), rows))()",
            rows=[CAST_ROW, ABILITY_ROW],
        )
        is None
    )


def test_the_x_range_is_the_engines_own_bounds() -> None:
    assert _rows("(() => m.xRange(m.begin('cast', bolt, {}), rows))()", rows=[CAST_ROW]) == [2, 5]


def test_an_open_ended_x_keeps_its_floor_and_no_ceiling() -> None:
    """`maximum: null` is the engine saying nothing caps how much mana could
    be spent - never "not applicable", which is `x_range` itself being null."""
    assert _rows(
        "(() => m.xRange(m.begin('activate', bolt, {abilityIndex: 0}), rows))()",
        rows=[ABILITY_ROW],
    ) == [0, None]


def test_a_row_that_names_no_x_range_answers_nothing() -> None:
    """A row without an X is not a row with an X of zero width: the strip has
    to be able to tell "the engine said nothing" apart from "the engine said
    0 to 0", because only the second one is a bound worth drawing."""
    assert (
        _rows(
            "(() => m.xRange(m.begin('cast', bolt, {}), rows))()",
            rows=[{"kind": "cast", "card_id": "b1", "ability_index": None}],
        )
        is None
    )


def test_no_rows_at_all_answers_nothing() -> None:
    """The strip can be opened before the menu's read has landed, and from
    paths that never opened a menu - which is silence, not a bound of zero."""
    assert _rows("(() => m.xRange(m.begin('cast', bolt, {}), rows))()") is None


def test_an_x_is_raised_to_the_engines_floor() -> None:
    assert _rows("(() => m.clampX(0, [2, 5]))()") == 2


def test_an_x_is_capped_at_the_engines_ceiling() -> None:
    assert _rows("(() => m.clampX(9, [2, 5]))()") == 5


def test_an_open_ended_x_is_never_capped() -> None:
    assert _rows("(() => m.clampX(99, [0, null]))()") == 99


def test_an_x_with_no_range_to_measure_against_is_left_alone() -> None:
    assert _rows("(() => m.clampX(4, null))()") == 4


KICKED_ROW = {
    "kind": "cast",
    "card_id": "b1",
    "ability_index": None,
    "affordable": "yes",
    "optional_costs": [
        {
            "keyword": "Kicker",
            "rule": "CR 702.33a",
            "cost": "{1}{G}",
            "repeatable": False,
            "understood": True,
            "affordable": "no",
            "unaffordable_reason": "cannot pay {3}{G} and {1}{G}: 4 mana available",
        }
    ],
}


def test_the_rows_verdict_on_an_optional_cost_is_found_by_keyword() -> None:
    """The row prices each option with this row's own cost plus that one -
    which the cast hints (`AdditionalCostHintView`) do not carry at all."""
    assert (
        _rows(
            "(() => m.optionalCostOffer(m.begin('cast', bolt, {}), rows, 'Kicker')"
            ".unaffordable_reason)()",
            rows=[KICKED_ROW],
        )
        == "cannot pay {3}{G} and {1}{G}: 4 mana available"
    )


def test_an_option_the_row_does_not_name_has_no_verdict() -> None:
    assert (
        _rows(
            "(() => m.optionalCostOffer(m.begin('cast', bolt, {}), rows, 'Replicate'))()",
            rows=[KICKED_ROW],
        )
        is None
    )
