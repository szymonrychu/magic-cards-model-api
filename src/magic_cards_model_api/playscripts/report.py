"""What a seat's ledger rows say about its play scripts in one game.

`_offer_outcomes` pairs each play a runner offered a seat (the
`script_run_offered` rows) with what the seat did next. `stats` and
`development_candidates` (the declined or passed-over plays, and the lines
played by hand `HAND_PLAYED_REPEAT` or more times) read that pairing.
`assess` and `adhoc_script_candidates` read which expressible decisions no
play covers yet.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from ..audit import (
    PLAYS_OUTCOME_ACTION,
    SCRIPT_RUN_ACTION,
    SCRIPT_RUN_OFFERED_ACTION,
    SCRIPT_RUN_STARTED_ACTION,
    without_taken_back,
)
from ..records import SCRIPT_STAGED_ACTION
from . import decision_dsl


def _payload(record: Mapping[str, Any]) -> Mapping[str, Any]:
    """A row as `store.records` returns it wraps the entry in `payload`; one
    from `audit.entries` is the entry itself."""
    payload = record.get("payload")
    return payload if isinstance(payload, Mapping) else record


#: One offer resolved to: the seat's next committing row started exactly the
#: play this offer named.
TAKEN = "taken"

#: F3: the seat's next committing row started a *different* play offered in
#: the same offer set - one of several candidates a conflict hint offered
#: together, of which the seat may take at most one. Never counted as a
#: decline: the seat did exactly what the hint, which withheld every `call`
#: for the conflict and told the seat to pick, asked it to do.
PASSED_OVER = "passed over"

#: The seat's next committing row was something else entirely - neither this
#: play nor a sibling from the same offer set.
DECLINED = "declined"

#: No committing row followed this offer at all (the game ended, the log
#: window cut) - counted as an offer and nothing else, never a decline.
OFFERED = "offered"

#: Shown in the `reasoning` column of a decline that carries none - a pass
#: declining an offer (`records.require_reasoning`'s `pass_shaped`
#: exemption), or any other committing row that reached here with no
#: `reasoning` of its own. Never a blank column, which would read as "no
#: reasoning was recorded for this row" ambiguously with "not applicable,
#: this was not a decline".
_NO_REASONING = "(no reasoning recorded)"


@dataclass
class _Offer:
    index: int
    seq: Any
    run_id: str
    turn: Any
    step: Any
    detail: Mapping[str, Any]


def _committing_row(
    all_records: list[Mapping[str, Any]], after_index: int, seat: str
) -> Mapping[str, Any] | None:
    """The first row after `after_index` that is this seat's own next
    commitment, or `None` when nothing followed at all.

    Scanning forward from the offer's own position, this is the first row
    whose `detail.player` is `seat` and which is either a `script_run_
    started` row or an action row with `allowed` true. A refused row
    (`allowed: false`) is not a commitment and is skipped, and so is every
    non-action row - `plan_declared`, `report_problem`, `advice`, `game_
    reflection` and the rest - which never carries `allowed` at all and so
    never matches here either.
    """
    for record in all_records[after_index + 1 :]:
        payload = _payload(record)
        detail = payload.get("detail") or {}
        if detail.get("player") != seat:
            continue
        if payload.get("action") == SCRIPT_RUN_STARTED_ACTION or detail.get("allowed") is True:
            return payload
    return None


#: One offer, paired: the offer itself, its outcome (`TAKEN`, `PASSED_OVER`,
#: `DECLINED` or `OFFERED`), and for a decline the action taken instead and
#: its reasoning.
_Paired = tuple[_Offer, str, str | None, str | None]


def _offer_outcomes(records: Iterable[Mapping[str, Any]], game_id: str, seat: str) -> list[_Paired]:
    """Every offer to `seat` in `game_id`, in ledger order, paired with its
    outcome - the one pairing `stats` and
    `development_candidates` read, so the two can never disagree about
    what a seat declined."""
    all_records = list(records)
    offers: list[_Offer] = []
    for index, record in enumerate(all_records):
        payload = _payload(record)
        if payload.get("action") != SCRIPT_RUN_OFFERED_ACTION:
            continue
        detail = payload.get("detail") or {}
        if detail.get("seat") != seat or detail.get("game_id") != game_id:
            continue
        offers.append(
            _Offer(
                index=index,
                seq=record.get("seq"),
                run_id=str(detail.get("run_id")),
                turn=detail.get("turn"),
                step=detail.get("step"),
                detail=detail,
            )
        )

    # Offer sets: consecutive offers (already in ledger order) at the same
    # turn/step whose own `seq` are ledger-adjacent to the previous offer's.
    sets: list[list[_Offer]] = []
    for offer in offers:
        if sets:
            last = sets[-1][-1]
            same_point = last.turn == offer.turn and last.step == offer.step
            adjacent = last.seq is not None and offer.seq is not None and offer.seq == last.seq + 1
            if same_point and adjacent:
                sets[-1].append(offer)
                continue
        sets.append([offer])

    siblings: dict[str, set[str]] = {}
    for offer_set in sets:
        run_ids = {member.run_id for member in offer_set}
        for member in offer_set:
            siblings[member.run_id] = run_ids - {member.run_id}

    paired: list[_Paired] = []
    for offer in offers:
        commitment = _committing_row(all_records, offer.index, seat)
        if commitment is None:
            paired.append((offer, OFFERED, None, None))
            continue
        commitment_detail = commitment.get("detail") or {}
        if commitment.get("action") == SCRIPT_RUN_STARTED_ACTION:
            started_run_id = str(commitment_detail.get("run_id"))
            if started_run_id == offer.run_id:
                paired.append((offer, TAKEN, None, None))
                continue
            if started_run_id in siblings.get(offer.run_id, set()):
                paired.append((offer, PASSED_OVER, None, None))
                continue
        action_name = str(commitment.get("action"))
        reasoning = commitment_detail.get("reasoning")
        reasoning = reasoning.strip() if isinstance(reasoning, str) else reasoning
        reasoning_display = reasoning if reasoning else _NO_REASONING
        paired.append((offer, DECLINED, action_name, reasoning_display))
    return paired


# -- FD7 (1): decision candidates - every expressible decision is owed -----------
# a play or a `plays no-change --decision <seq>`, deduped by generalized DSL.
#
# `development_candidates`, above, stays exactly as it was (`app.
# _followup_payload` still reads it): the old candidate set was only declined
# or passed-over script offers, plus a hand-played line repeated
# `HAND_PLAYED_REPEAT` times. That undercounts on purpose - a single-use
# attack, block, decide or pass was never owed anything. `decision_candidates`
# is the fuller set: every decision `decision_dsl.decision_rows` could
# express at all (`row["dsl"] is not None`), one candidate per distinct
# generalized shape - two decisions whose `dsl` (the exact play
# `decision_rows` would write, card names never among its fields) is
# byte-for-byte identical need only one answer between them, since admitting
# or declining a play answers every decision it would have applied to alike.

#: The prefix a decision candidate's own id is built from - `plays no-change
#: --decision <seq>` posts this as the `no_change` entry's `candidate` (the
#: same free-form field `--play`/`--line` already write there), so
#: `assess` and a filed `plays_outcome` row agree on what closes it. Chosen
#: to collide with neither a play id (`check_name` refuses a `:`) nor a
#: hand-played line (an operator's own words, unlikely to start this way).
DECISION_CANDIDATE_PREFIX = "decision:"


def decision_candidate_id(seq: Any) -> str:
    """The id `plays no-change --decision <seq>` closes: stable for a given
    `seq`, so a candidate grouping several occurrences together is always
    named by its first (oldest, hence stable across a game in progress)."""
    return f"{DECISION_CANDIDATE_PREFIX}{seq}"


@dataclass(frozen=True)
class DecisionCandidate:
    """One expressible decision `seat` faced, generalized: `action` is
    `decision_dsl`'s own action-kind label, `dsl` is the exact generalized
    play every one of `seqs` converts to, and `seqs` is every occurrence,
    oldest first. `id` is what closes it (`decision_candidate_id` of its
    oldest occurrence)."""

    action: str
    dsl: Mapping[str, Any]
    seqs: tuple[int, ...]

    @property
    def id(self) -> str:
        return decision_candidate_id(self.seqs[0])


def decision_candidates(
    records: Iterable[Mapping[str, Any]], seat: str
) -> tuple[DecisionCandidate, ...]:
    """Every expressible decision `seat` faced, in `records` (one game's own
    ledger, unfiltered by `game_id` for the same reason `decision_dsl.
    decision_rows` itself takes none: its caller has already scoped it),
    deduped by generalized DSL - see the section docstring above."""
    all_records = list(records)
    rows = decision_dsl.decision_rows(all_records, seat)
    grouped: dict[str, list[dict[str, Any]]] = {}
    order: list[str] = []
    for decision in rows:
        dsl = decision.get("dsl")
        seq = decision.get("seq")
        if dsl is None or seq is None:
            continue
        key = json.dumps(dsl, sort_keys=True, default=str)
        if key not in grouped:
            order.append(key)
        grouped.setdefault(key, []).append(decision)
    candidates = []
    for key in order:
        group = sorted(grouped[key], key=lambda d: d["seq"])
        candidates.append(
            DecisionCandidate(
                action=group[0]["action"],
                dsl=group[0]["dsl"],
                seqs=tuple(d["seq"] for d in group),
            )
        )
    return tuple(candidates)


# -- FD10 (a): manual chains and ad-hoc scripts are candidates too ---------
#
# `stats._manual_chains` (FD10 (c)) finds every run of `MANUAL_CHAIN_MIN` or
# more consecutive manual action rows a seat made - exactly the shape the
# owner's own evidence names (finding seq 191: about 25 manual MCP calls
# hand-driving a mana loop). Each one is owed a generalized `repeat` or
# multi-move play, or a `plays no-change`, precisely like an ordinary
# expressible decision - so both candidate kinds below are built as ordinary
# `DecisionCandidate`s and closed the identical way, `decision_candidate_id`
# of a real ledger `seq` (a chain's own first `seq`; an ad-hoc script's own
# `script_staged` row `seq`) - `plays no-change --decision <seq>` needs no
# change of its own to close either kind.


def manual_chain_candidates(
    records: Iterable[Mapping[str, Any]], seat: str
) -> tuple[DecisionCandidate, ...]:
    """One candidate per manual chain `stats._manual_chains` finds for `seat`
    in `records` (one game's own ledger, unfiltered - same convention as
    `decision_candidates`)."""
    from .stats import _manual_chains

    all_records = list(records)
    return tuple(
        DecisionCandidate(
            action="manual_chain",
            dsl={"kinds": list(chain["kinds"]), "turn": chain["turn"], "step": chain["step"]},
            seqs=chain["seqs"],
        )
        for chain in _manual_chains(all_records, seat)
    )


def adhoc_script_candidates(
    records: Iterable[Mapping[str, Any]], seat: str
) -> tuple[DecisionCandidate, ...]:
    """One candidate per ad-hoc script `seat` staged (`records.
    stage_adhoc_script`'s own `script_staged` row) AND then actually ran at
    least once in this game - a script staged but never run asked nothing of
    the seat, so it is not a candidate at all. Told apart from a registered
    script's own run by `stats._is_adhoc_script_id`, off the `script_id`
    alone."""
    from .stats import _is_adhoc_script_id

    all_records = list(records)
    staged_at: dict[str, int] = {}
    order: list[str] = []
    ran: set[str] = set()
    for record in all_records:
        payload = _payload(record)
        detail = payload.get("detail") or {}
        if detail.get("seat") != seat:
            continue
        action = payload.get("action")
        if action == SCRIPT_STAGED_ACTION:
            script_id = detail.get("id")
            seq = record.get("seq")
            if isinstance(script_id, str) and isinstance(seq, int) and script_id not in staged_at:
                staged_at[script_id] = seq
                order.append(script_id)
        elif action == SCRIPT_RUN_ACTION and _is_adhoc_script_id(detail.get("script_id")):
            ran.add(str(detail.get("script_id")))
    return tuple(
        DecisionCandidate(
            action="adhoc_script", dsl={"id": script_id}, seqs=(staged_at[script_id],)
        )
        for script_id in order
        if script_id in ran
    )


@dataclass(frozen=True)
class Assessment:
    """`assess`'s own verdict: every candidate this seat faced, and which of
    them are still `open` - closed by neither an admitted play with a real
    `dsl_change` (any `plays_outcome` row of this seat's own that admitted
    at least one entry whose `dsl_change` is true, the same "development
    happened this game" signal that already closes every
    `development_candidates` line - see `mtg_agent.driver.handover.assess`)
    nor a `plays no-change --decision <seq>` naming one of its own `seqs`.

    Review fix: an `admitted` entry that is only a `plays priority` nudge
    (`dsl_change: False`, nothing in `added`/`updated`) is not a DSL change
    and must not count - `detail.get("admitted")` being a non-empty list is
    not itself the signal; at least one of its entries must actually carry
    `dsl_change: true`, exactly the distinction `handover.assess`'s own
    `dsl_change` accumulator already draws."""

    candidates: tuple[DecisionCandidate, ...]
    open: tuple[DecisionCandidate, ...]

    @property
    def satisfied(self) -> bool:
        return not self.open


def assess(records: Iterable[Mapping[str, Any]], seat: str) -> Assessment:
    """Every expressible decision `seat` faced, closed or open - see
    `Assessment`'s own docstring for exactly what closes one. FD10 (a): a
    manual chain and an ad-hoc script that ran are candidates here too
    (`manual_chain_candidates`/`adhoc_script_candidates`), listed alongside
    the ordinary per-decision ones."""
    all_records = list(records)
    candidates = (
        decision_candidates(all_records, seat)
        + manual_chain_candidates(all_records, seat)
        + adhoc_script_candidates(all_records, seat)
    )
    closed_ids: set[str] = set()
    any_admitted = False
    for record in all_records:
        payload = _payload(record)
        if payload.get("action") != PLAYS_OUTCOME_ACTION:
            continue
        detail = payload.get("detail") or {}
        if detail.get("player") != seat:
            continue
        for admitted_entry in detail.get("admitted") or ():
            if isinstance(admitted_entry, Mapping) and admitted_entry.get("dsl_change"):
                any_admitted = True
                break
        for entry in detail.get("no_change") or ():
            if not isinstance(entry, Mapping):
                continue
            candidate_id = entry.get("candidate")
            if isinstance(candidate_id, str):
                closed_ids.add(candidate_id)
    open_candidates = tuple(
        candidate
        for candidate in candidates
        if not any_admitted
        and not any(decision_candidate_id(seq) in closed_ids for seq in candidate.seqs)
    )
    return Assessment(candidates=candidates, open=open_candidates)


# -- D2b: the post-game development tables ---------------------------------------

#: The move rows a seat can make by hand that a play could make for it, and
#: the verb each one is printed with: a cast, an activation, a land play.
HAND_PLAYED_KINDS = {"cast": "cast", "activate": "activate", "play_land": "play land"}

#: How many times one hand-played line must repeat in a game before it is a
#: development candidate: a line played twice is a line a script could play.
HAND_PLAYED_REPEAT = 2

_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)


def _script_spans(all_records: list[Mapping[str, Any]], game_id: str, seat: str) -> list[range]:
    """The ledger spans `seat`'s own script runs covered in `game_id`: from a
    run's `script_run_started` row (or its finish's `seq_start`, whichever is
    earlier) to its `script_run` finish row (or `seq_end`, whichever is
    later). A run with no finish yet covers nothing but its own start row -
    a run that crashed must not swallow every later hand play."""
    starts: dict[str, int] = {}
    ends: dict[str, int] = {}
    for record in all_records:
        payload = _payload(record)
        action = payload.get("action")
        if action not in (SCRIPT_RUN_STARTED_ACTION, SCRIPT_RUN_ACTION):
            continue
        detail = payload.get("detail") or {}
        if detail.get("seat") != seat or detail.get("game_id") != game_id:
            continue
        seq = record.get("seq")
        if not isinstance(seq, int):
            continue
        run_id = str(detail.get("run_id"))
        if action == SCRIPT_RUN_STARTED_ACTION:
            starts[run_id] = min(seq, starts.get(run_id, seq))
            continue
        low = detail.get("seq_start")
        high = detail.get("seq_end")
        starts[run_id] = min(
            [seq, starts.get(run_id, seq), *([low] if isinstance(low, int) else [])]
        )
        ends[run_id] = max([seq, *([high] if isinstance(high, int) else [])])
    return [range(starts[run_id], ends[run_id] + 1) for run_id in ends]


def _card_names(all_records: list[Mapping[str, Any]]) -> dict[str, str]:
    """Card id -> name, from every ledger row that names both (`add_card`
    and its kin). A seat may cast by name or by id; this is how a line cast
    by id still groups with the same card cast by name."""
    names: dict[str, str] = {}
    for record in all_records:
        detail = _payload(record).get("detail") or {}
        card_id, card = detail.get("card_id"), detail.get("card")
        if isinstance(card_id, str) and isinstance(card, str) and not _UUID.match(card):
            names[card_id] = card
    return names


def _card_label(reference: Any, names: Mapping[str, str]) -> str:
    """The card a move names, by name where the ledger says it; an id no row
    names prints as `card <id>`."""
    text = str(reference or "").strip()
    if not text:
        return "card ?"
    if text in names:
        return names[text]
    if _UUID.match(text):
        return f"card {text}"
    return text


def _hand_played_counts(
    records: Iterable[Mapping[str, Any]], game_id: str, seat: str
) -> dict[str, int]:
    """How often `seat` played each line by hand: its own allowed casts,
    activations and land plays that no script run of its own covered."""
    all_records = without_taken_back(records)
    spans = _script_spans(all_records, game_id, seat)
    names = _card_names(all_records)
    counts: dict[str, int] = {}
    for record in all_records:
        payload = _payload(record)
        kind = HAND_PLAYED_KINDS.get(str(payload.get("action")))
        if kind is None:
            continue
        detail = payload.get("detail") or {}
        if detail.get("player") != seat or detail.get("allowed") is not True:
            continue
        seq = record.get("seq")
        if isinstance(seq, int) and any(seq in span for span in spans):
            continue
        if payload.get("action") == "activate":
            label = f"{kind} {_card_label(detail.get('card_id') or detail.get('card'), names)}"
            if detail.get("ability_index") is not None:
                label = f"{label} ability {detail['ability_index']}"
        else:
            label = f"{kind} {_card_label(detail.get('card') or detail.get('card_id'), names)}"
        counts[label] = counts.get(label, 0) + 1
    return counts


@dataclass(frozen=True)
class DevelopmentCandidates:
    """What a handover must answer, one way or the other: every play this
    seat declined or passed over, and every line it played by hand
    `HAND_PLAYED_REPEAT` or more times. Each needs a conditions or
    advice-only change landed, or a `plays no-change` naming why not."""

    plays: tuple[str, ...] = ()
    lines: tuple[str, ...] = ()

    @property
    def empty(self) -> bool:
        return not self.plays and not self.lines


def development_candidates(
    records: Iterable[Mapping[str, Any]], game_id: str, seat: str
) -> DevelopmentCandidates:
    """`DevelopmentCandidates` for `seat` in `game_id`: the declined or
    passed-over plays in the offer pairing `_offer_outcomes` makes, in ledger
    order, and the `candidate` lines of `_hand_played_counts`, most repeated
    first."""
    all_records = list(records)
    plays: list[str] = []
    for offer, outcome, _, _ in _offer_outcomes(all_records, game_id, seat):
        play_id = str(offer.detail.get("script_id"))
        if outcome in (DECLINED, PASSED_OVER) and play_id not in plays:
            plays.append(play_id)
    counts = _hand_played_counts(all_records, game_id, seat)
    lines = [
        line
        for line, times in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        if times >= HAND_PLAYED_REPEAT
    ]
    return DevelopmentCandidates(plays=tuple(plays), lines=tuple(lines))
