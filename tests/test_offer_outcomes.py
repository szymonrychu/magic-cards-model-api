"""`playscripts.report._offer_outcomes`: how each play offered to a seat is
paired with what the seat did next, off the rows `POST .../script-runs` writes."""

from __future__ import annotations

from typing import Any

from magic_cards_model_api import audit
from magic_cards_model_api.playscripts import report


def offer_table(records, game_id: str, seat: str) -> str:
    """One line per paired offer under a header line, for the tests to read."""
    lines = ["play | run_id | priority | turn | step | outcome | action | reasoning"]
    for offer, outcome, action, reasoning in report._offer_outcomes(records, game_id, seat):
        label = str(offer.detail.get("script_id"))
        fields = (label, offer.run_id, offer.detail.get("priority"), offer.turn, offer.step)
        lines.append(" | ".join(map(str, (*fields, outcome, action or "-", reasoning or "-"))))
    return "\n".join(lines)


def stored(seq: int, action: str, detail: dict[str, Any]) -> dict[str, Any]:
    """A row as `store.records` returns it."""
    return {"seq": seq, "payload": {"action": action, "detail": detail, "turn": 3}}


def entry(seq: int, action: str, detail: dict[str, Any]) -> dict[str, Any]:
    """A row as `audit.entries` returns it."""
    return {"seq": seq, "action": action, "detail": detail, "turn": 3}


def lines_of(table: str) -> list[str]:
    return table.splitlines()


def row_for(table: str, label: str) -> str:
    matches = [line for line in lines_of(table) if line.split(" | ")[0] == label]
    assert len(matches) == 1, table
    return matches[0]


def offer_detail(
    script_id: str,
    run_id: str,
    *,
    game_id: str = "g1",
    seat: str = "alice",
    turn: int = 3,
    step: str = "precombat_main",
    priority: int | None = 50,
    advise: bool = False,
) -> dict[str, Any]:
    return {
        "player": seat,
        "run_id": run_id,
        "parent_run_id": None,
        "game_id": game_id,
        "seat": seat,
        "role": "seat",
        "advise": advise,
        "script_id": script_id,
        "script_sha": "sha",
        "guides_revision": "rev",
        "priority": priority,
        "opposing_archetype_asserted": "dimir-frog",
        "turn": turn,
        "step": step,
        "seq_start": None,
        "seq_end": None,
        "moves_done": None,
        "moves_total": None,
        "exit": None,
        "stop_reason": None,
        "refusal_text": None,
        "resumes": None,
        "wall_ms": None,
        "reapplicable_after": None,
        "invoked_via": "mcp",
    }


def started_detail(
    script_id: str,
    run_id: str,
    *,
    game_id: str = "g1",
    seat: str = "alice",
    turn: int = 3,
    step: str = "precombat_main",
) -> dict[str, Any]:
    return {
        "player": seat,
        "run_id": run_id,
        "parent_run_id": None,
        "game_id": game_id,
        "seat": seat,
        "role": "seat",
        "advise": False,
        "script_id": script_id,
        "script_sha": "sha",
        "guides_revision": "rev",
        "priority": 50,
        "opposing_archetype_asserted": "dimir-frog",
        "turn": turn,
        "step": step,
        "seq_start": None,
        "seq_end": None,
        "moves_done": None,
        "moves_total": None,
        "exit": None,
        "stop_reason": None,
        "refusal_text": None,
        "resumes": None,
        "wall_ms": None,
        "reapplicable_after": None,
        "invoked_via": "mcp",
    }


def action_detail(
    seat: str = "alice", *, allowed: bool | None = True, reasoning: str | None = "because"
) -> dict[str, Any]:
    return {"player": seat, "allowed": allowed, "reasoning": reasoning}


def offer_row_for(table: str, run_id: str) -> str:
    matches = [line for line in lines_of(table) if line.split(" | ")[1] == run_id]
    assert len(matches) == 1, table
    return matches[0]


def test_an_offer_with_nothing_after_it_is_just_offered_not_declined():
    """API-8 requirement 4: a cut log window or a finished game leaves an
    offer with no committing row after it - that is an offer and nothing
    else, never a decline."""
    records = [stored(1, audit.SCRIPT_RUN_OFFERED_ACTION, offer_detail("fetch-shock", "run-1"))]

    table = offer_table(records, "g1", "alice")

    row = offer_row_for(table, "run-1")
    assert row.split(" | ")[5] == "offered"
    assert "declined" not in row


def test_a_started_row_for_the_same_play_is_taken():
    records = [
        stored(1, audit.SCRIPT_RUN_OFFERED_ACTION, offer_detail("fetch-shock", "run-1")),
        stored(2, audit.SCRIPT_RUN_STARTED_ACTION, started_detail("fetch-shock", "run-1")),
    ]

    table = offer_table(records, "g1", "alice")

    assert offer_row_for(table, "run-1").split(" | ")[5] == "taken"


def test_a_started_row_for_a_sibling_offer_is_passed_over_not_declined():
    """F3: several plays ride one answer under a conflict - the hint offers
    every candidate as its own row at the same seat/turn/step, adjacent in
    the ledger, and the seat can take at most one. The others are 'passed
    over', not declined, so a reviewer bar counting `declined` never fires on
    a seat that did exactly what the conflict hint told it to."""
    records = [
        stored(1, audit.SCRIPT_RUN_OFFERED_ACTION, offer_detail("fetch-shock", "run-a")),
        stored(2, audit.SCRIPT_RUN_OFFERED_ACTION, offer_detail("fetch-shock", "run-b")),
        stored(3, audit.SCRIPT_RUN_STARTED_ACTION, started_detail("fetch-shock", "run-b")),
    ]

    table = offer_table(records, "g1", "alice")

    assert offer_row_for(table, "run-a").split(" | ")[5] == "passed over"
    assert offer_row_for(table, "run-b").split(" | ")[5] == "taken"


def test_offers_at_different_ledger_positions_are_not_one_offer_set():
    """Same seat/turn/step but NOT adjacent in the ledger (something else was
    recorded in between) is two separate offer sets, so a start of the other
    one is a decline, not a pass-over."""
    records = [
        stored(1, audit.SCRIPT_RUN_OFFERED_ACTION, offer_detail("fetch-shock", "run-a")),
        stored(2, "cast", action_detail(allowed=False, reasoning=None)),
        stored(3, audit.SCRIPT_RUN_OFFERED_ACTION, offer_detail("fetch-shock", "run-b")),
        stored(4, audit.SCRIPT_RUN_STARTED_ACTION, started_detail("fetch-shock", "run-b")),
    ]

    table = offer_table(records, "g1", "alice")

    assert offer_row_for(table, "run-a").split(" | ")[5] == "declined"
    assert offer_row_for(table, "run-b").split(" | ")[5] == "taken"


def test_a_decline_names_the_action_and_its_reasoning():
    """Reasoning is already mandatory on every committing agent action but a
    pass (`records.require_reasoning`), so it rides along for free here. A
    non-committing `plan_declared` row in between is skipped, never mistaken
    for the commitment."""
    records = [
        stored(1, audit.SCRIPT_RUN_OFFERED_ACTION, offer_detail("fetch-shock", "run-1")),
        stored(2, audit.PLAN_ACTION, {"player": "alice", "plan": "attack"}),
        stored(3, "cast", action_detail(reasoning="racing the clock, tapping out now")),
    ]

    table = offer_table(records, "g1", "alice")

    row = offer_row_for(table, "run-1")
    fields = row.split(" | ")
    assert fields[5] == "declined"
    assert fields[6] == "cast"
    assert fields[7] == "racing the clock, tapping out now"


def test_a_decline_by_pass_names_the_action_with_no_blank_reasoning():
    """A pass declining an offer carries its action name and no reasoning
    (`require_reasoning`'s `pass_shaped` exemption) - the table says so
    rather than leaving the column blank. A refused (`allowed: false`) row in
    between is not a commitment and is skipped."""
    records = [
        stored(1, audit.SCRIPT_RUN_OFFERED_ACTION, offer_detail("fetch-shock", "run-1")),
        stored(2, "cast", action_detail(allowed=False, reasoning=None)),
        stored(3, "pass_priority", action_detail(allowed=True, reasoning=None)),
    ]

    table = offer_table(records, "g1", "alice")

    row = offer_row_for(table, "run-1")
    fields = row.split(" | ")
    assert fields[5] == "declined"
    assert fields[6] == "pass_priority"
    assert fields[7] != "-"
    assert fields[7].strip() != ""
    assert "reasoning" in fields[7].lower()


def test_an_advise_only_plays_offer_is_counted_and_not_a_failure():
    """An advisor's play can be offered and declined like any other; it can
    simply never be 'taken' (only the seat itself ever posts `script_run_
    started`). With nothing after it, that must still read as 'offered', not
    as some implied failure."""
    records = [
        stored(
            1,
            audit.SCRIPT_RUN_OFFERED_ACTION,
            offer_detail("advisor-line", "run-1", advise=True),
        )
    ]

    table = offer_table(records, "g1", "alice")

    row = offer_row_for(table, "run-1")
    assert row.split(" | ")[0] == "advisor-line"
    assert row.split(" | ")[5] == "offered"


def test_other_seats_other_games_are_not_this_seats_offers():
    records = [
        stored(1, audit.SCRIPT_RUN_OFFERED_ACTION, offer_detail("s", "run-1", seat="bob")),
        stored(2, audit.SCRIPT_RUN_OFFERED_ACTION, offer_detail("s", "run-2", game_id="g2")),
    ]

    assert report._offer_outcomes(records, "g1", "alice") == []


def test_audit_entries_shaped_offer_rows_are_read_the_same():
    records = [entry(1, audit.SCRIPT_RUN_OFFERED_ACTION, offer_detail("fetch-shock", "run-1"))]

    table = offer_table(records, "g1", "alice")

    assert offer_row_for(table, "run-1").split(" | ")[5] == "offered"
