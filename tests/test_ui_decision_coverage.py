"""The page's own drift guard, mirroring `test_decision_kinds.py`.

`decide` (`app.py`, `decisions.ANSWERABLE_KINDS`) is only half of what stops a
new `DecisionKind` from freezing a *live* game: the page also needs a question
for it, or a human cannot answer what the server would gladly accept. Two
tables carry that, and both are held to the engine's own members here:
`web/src/questions/kinds.ts`'s `WIDGET_BY_KIND` (which window a kind opens)
and `web/src/logic/js/decisions.js`'s `DECISION_KINDS` (the view model that
window shows and the answer it posts).

Neither is Python-importable, so this reads each file's source and extracts its
own object-literal keys - read the real artifact, do not re-implement it. A
missing file or table is a failure, never a skip.
"""

from __future__ import annotations

import re
from pathlib import Path

from magic_cards_model.machines.decisions import DecisionKind
from ui_node import requires_node, run_module

from magic_cards_model_api import decisions

WEB_SRC = Path(__file__).resolve().parents[1] / "web" / "src"
DECISIONS_JS = WEB_SRC / "logic" / "js" / "decisions.js"
COMBAT_JS = WEB_SRC / "logic" / "js" / "combat.js"
KINDS_TS = WEB_SRC / "questions" / "kinds.ts"

#: `declare_attackers`/`declare_blockers` reach `decide`, but the page does not
#: answer them from a view model: their widget is "combat", driven by
#: `attackBody`/`blockBody` in `logic/js/combat.js` and posted to
#: `actions/attack`/`actions/declare-blockers`, the two aliases `decide()`
#: resumes the paused command through (`app.py`'s `_answer_declaration`). So
#: `DECISION_KINDS` deliberately has no entry for either.
_UI_HANDLED_ELSEWHERE = {
    DecisionKind.DECLARE_ATTACKERS: "attackBody",
    DecisionKind.DECLARE_BLOCKERS: "blockBody",
}

#: Empty, and that is the point: every `DecisionKind` the engine can ask now
#: reaches a live seat somehow.
#:
#: `MULLIGAN` used to be the one kind with no live path at all - CR 103.5's
#: declaration was genuinely asked of each player, but
#: `machines/decisions.py`'s `ask_mulligan` answered it from
#: `DecisionScript.take`/`default_answer` without ever consulting the live
#: blocking transport the mailbox `pending_decision` was built from.
#: Pausing closed that, and T8 then deleted the transport outright:
#: `ask_mulligan` consults the scripted answer, then the replay tape, then
#: raises `DecisionPending` when neither has one, so a `mulligan` really does
#: land in a seat's `pending_decision` whenever `Game.settle_pregame` walks
#: the pregame. It is
#: in `decisions.ANSWERABLE_KINDS` and has its own entry in both of
#: `_TABLES` (a plain yes/no, like `may`). A seat declaring for *itself* has
#: a second, non-blocking transport that raises no decision at all - the
#: pregame panel over `POST .../pregame/mulligan` - which is what `/play/`
#: actually uses.
#:
#: `OPENING_HAND_ACTION` sat here before that and moved out for the same
#: reason: `Game.take_opening_hand_actions` asks it through `Game.ask`.
_NEVER_REACHES_A_LIVE_SEAT: set[DecisionKind] = set()


def _object_literal(path: Path, const_name: str) -> dict[str, str]:
    """`const_name`'s object literal in `path`, as `{key: the rest of its line}`."""
    match = re.search(rf"const {const_name}\b[^=\n]*= \{{(.*?)\n\}};", path.read_text(), re.S)
    assert match is not None, f"{path.name} no longer defines {const_name}"
    return dict(re.findall(r"^\s*(\w+):(.*)$", match.group(1), re.M))


def test_the_page_asks_through_the_table_checked_here() -> None:
    wrapper = (WEB_SRC / "logic" / "decisions.ts").read_text()
    assert 'from "./js/decisions.js"' in wrapper
    sources = [*WEB_SRC.rglob("*.ts"), *WEB_SRC.rglob("*.tsx")]
    assert not [p.name for p in sources if "const DECISION_KINDS" in p.read_text()]


def test_web_has_a_widget_for_every_kind() -> None:
    """A kind `WIDGET_BY_KIND` does not name would open with nothing to answer
    it with; only the combat declarations may open the combat widget."""
    widgets = _object_literal(KINDS_TS, "WIDGET_BY_KIND")
    assert set(widgets) == {kind.value for kind in DecisionKind}
    combat = {kind for kind, widget in widgets.items() if '"combat"' in widget}
    assert combat == {kind.value for kind in _UI_HANDLED_ELSEWHERE}


def test_decision_kinds_match_decide_answerable_kinds() -> None:
    """Every kind `decide` accepts has a view model on the page and vice versa,
    the combat declarations aside (see `_UI_HANDLED_ELSEWHERE`)."""
    server_side = {kind.value for kind in decisions.ANSWERABLE_KINDS}
    handled_elsewhere = {kind.value for kind in _UI_HANDLED_ELSEWHERE}
    page = set(_object_literal(DECISIONS_JS, "DECISION_KINDS"))
    missing = server_side - page - handled_elsewhere
    assert not missing, (
        f"decide() answers {sorted(missing)} but DECISION_KINDS has no view model for "
        "it - a human cannot answer this kind, and the game sits until it times out"
    )
    stale = page - server_side
    assert not stale, f"DECISION_KINDS claims {sorted(stale)}, which decide() does not accept"


def test_every_engine_decision_kind_is_covered_somewhere_in_the_ui() -> None:
    """Every `DecisionKind` the engine can ask is answerable through the combat
    widget, answerable through a view model, or proven never to reach a live
    seat. A kind in none of the three is the drift this file exists to catch."""
    page = set(_object_literal(DECISIONS_JS, "DECISION_KINDS"))
    combat_js = COMBAT_JS.read_text()
    for kind in DecisionKind:
        if kind in _UI_HANDLED_ELSEWHERE:
            marker = _UI_HANDLED_ELSEWHERE[kind]
            assert f"export function {marker}(" in combat_js, (
                f"{kind} is supposed to be handled by {marker}() in logic/js/combat.js, "
                "but that function is no longer there"
            )
        elif kind in decisions.ANSWERABLE_KINDS:
            assert kind.value in page, f"{kind} is answerable but DECISION_KINDS lacks it"
        elif kind not in _NEVER_REACHES_A_LIVE_SEAT:
            raise AssertionError(
                f"{kind} is a new DecisionKind this test has not been taught about: add "
                "it to ANSWERABLE_KINDS and both page tables, to _UI_HANDLED_ELSEWHERE "
                "with its own screen, or to _NEVER_REACHES_A_LIVE_SEAT with proof"
            )


#: The kinds `usesDecisionWindow` names: several cards to see, arrange or pick.
_WINDOW_KINDS = {
    "scry",
    "surveil",
    "choose_cards",
    "order_triggers",
    "mulligan",
    "assign_combat_damage",
}


@requires_node
def test_every_ui_decision_kind_has_exactly_one_surface() -> None:
    """`usesDecisionWindow` names exactly the complex kinds; the combat
    declarations are in neither list - their own widget owns them."""
    ui_side = set(_object_literal(DECISIONS_JS, "DECISION_KINDS"))
    routed = run_module(
        "decisions.js",
        "Object.fromEntries(ks.map((k) => [k, m.usesDecisionWindow({ kind: k })]))",
        ks=sorted(ui_side | {kind.value for kind in _UI_HANDLED_ELSEWHERE}),
    )
    window = {kind for kind, uses in routed.items() if uses}
    assert window == _WINDOW_KINDS
    assert not window & {kind.value for kind in _UI_HANDLED_ELSEWHERE}
    prompt = ui_side - window
    assert prompt | window == ui_side
    assert prompt == {
        "may",
        "pay_life",
        "pay_energy",
        "pay_mana",
        "pay_energy_amount",
        "pay_life_amount",
        "choose_an_amount",
        "opening_hand_action",
        "choose_targets",
        "choose_a_quality",
        "choose_a_mode",
        "put_on_top_or_bottom",
        "put_into_hand_or_graveyard",
        "choose_pile",
        "choose_players",
        "dredge",
    }


#: The kinds `usesDecisionPopover` names: small ones tied to a source card.
#: `choose_targets` is small but answered on the board.
_POPOVER_KINDS = {
    "may",
    "pay_life",
    "pay_energy",
    "pay_mana",
    "pay_energy_amount",
    "pay_life_amount",
    "choose_an_amount",
    "opening_hand_action",
    "choose_a_quality",
    "choose_a_mode",
    "put_on_top_or_bottom",
    "put_into_hand_or_graveyard",
    "choose_pile",
}


@requires_node
def test_every_popover_kind_has_a_prompt_box_renderer_and_no_window() -> None:
    """`usesDecisionPopover` names exactly the small kinds. Each has its
    `DECISION_KINDS` view model and none is also a window kind."""
    ui_side = set(_object_literal(DECISIONS_JS, "DECISION_KINDS"))
    kinds = sorted(ui_side | {kind.value for kind in _UI_HANDLED_ELSEWHERE})
    routed = run_module(
        "decisions.js",
        "Object.fromEntries(ks.map((k) => [k, "
        "[m.usesDecisionPopover({ kind: k }), m.usesDecisionWindow({ kind: k })]]))",
        ks=kinds,
    )
    popover = {kind for kind, (anchors, _) in routed.items() if anchors}
    assert popover == _POPOVER_KINDS
    assert popover <= ui_side, "an anchored kind lost its renderer"
    assert not {kind for kind in popover if routed[kind][1]}, "a kind is on two surfaces"
    assert not popover & {kind.value for kind in _UI_HANDLED_ELSEWHERE}
    assert ui_side - popover - _WINDOW_KINDS == {"choose_targets", "choose_players", "dredge"}
