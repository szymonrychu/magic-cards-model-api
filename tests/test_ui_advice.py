"""The mtg-buddy advisor: `web/src/logic/js/advice_model.js`, run as the real
shipped module under Node.

The advisor is a seat that watches the human's own view and proposes a play
with its reasoning. A proposal is not a message on a side channel - it is a
row in this game's audit ledger (`action: "advice"`), so it arrives on the
very `GET /api/games/{id}/log?since=` read the page already makes. Nothing
here re-derives the board.

FRESHNESS is deliberately over-conservative: `isFresh` calls a proposal stale
the moment any log row that is not itself advice-related lands after the board
the agent read. A false "stale" costs the human one re-think; a false "fresh"
means approving a play against a board that has already moved.
"""

from __future__ import annotations

from conftest import add_card, card_id
from fastapi.testclient import TestClient
from ui_node import requires_node, run_module

from magic_cards_model_api import schemas
from magic_cards_model_api.repository import Advisor
from magic_cards_model_api.store import store

pytestmark = requires_node

LEDGER = """
// One `action: "advice"` ledger row, as `audit.record` really writes it: the
// agent's own words in the row's TOP-LEVEL `reasoning` (the keyword argument
// every route passes, never a `detail` key), the server-derived `summary`,
// and the request it wants performed spelled out as `{method, path, body}`.
// `over` may still name `reasoning`; it is lifted out of `detail` here.
function advice(seq, over) {
  const detail = {
    player: "alice",
    method: "POST",
    path: "/api/games/g1/actions/cast",
    body: { card_id: "c1" },
    summary: "Cast Lightning Bolt targeting Grizzly Bears",
    reasoning: "Bears is their only blocker, and killing it now lets your two " +
      "attackers through for six before they untap.",
    based_on_seq: 10,
    validated: true,
    ...(over || {}),
  };
  const reasoning = detail.reasoning;
  delete detail.reasoning;
  return {
    seq, action: "advice", turn: 4, step: "precombat_main", phase: "precombat_main",
    reasoning, detail,
  };
}

function passEntry(seq, player) {
  return {
    seq, action: "pass_priority", turn: 4, step: "precombat_main",
    detail: { player, allowed: true },
  };
}

function approvedEntry(seq, adviceSeq) {
  return {
    seq, action: "advice_approved", turn: 4, step: "precombat_main",
    detail: { player: "alice", advice_seq: adviceSeq },
  };
}

const FRESH_LOG = { entries: [passEntry(10, "bob"), advice(11)], lastSeq: 11 };
const STALE_LOG = {
  entries: [passEntry(10, "bob"), advice(11), passEntry(12, "bob")],
  lastSeq: 12,
};
"""


#: The human-facing status per panel state (bd1). Distinct wording per
#: state, never the internal verification or staleness sentences.
READY = "Buddy is waiting for your call"
UNVERIFIED = "Buddy is unsure about this play"
BUSY = "Buddy is waiting for your play to finish"
STALE = "Buddy has no advice right now"


def model(expression: str, **bindings: object) -> object:
    return run_module("advice_model.js", LEDGER + expression, **bindings)


# ------------------------------------------------------------ the model ----


def test_current_advice_is_the_newest_advice_row_addressed_to_this_player() -> None:
    """Two proposals in the ledger means the older one has been superseded -
    a newer advice row simply replaces it, so only the newest is ever the
    one on screen. The opponent's own advice row (their buddy pod advising
    them) is not this seat's business and must not surface here."""
    result = model(
        """
        (() => {
          const log = { entries: [
            advice(11, { summary: "older" }),
            advice(12, { player: "bob", summary: "the opponent's own advice" }),
            advice(13, { summary: "newest" }),
            passEntry(14, "bob"),
          ], lastSeq: 14 };
          const got = m.currentAdvice(log, "alice");
          return {
            summary: got.summary,
            seq: got.seq,
            turn: got.turn,
            step: got.step,
            method: got.method,
            path: got.path,
            body: got.body,
            basedOnSeq: got.based_on_seq,
            validated: got.validated,
            hasReasoning: got.reasoning.length > 0,
          };
        })()
        """
    )
    assert result["summary"] == "newest"
    assert result["seq"] == 13
    assert result["turn"] == 4
    assert result["step"] == "precombat_main"
    assert result["method"] == "POST"
    assert result["path"] == "/api/games/g1/actions/cast"
    assert result["body"] == {"card_id": "c1"}
    assert result["basedOnSeq"] == 10
    assert result["validated"] is True
    assert result["hasReasoning"] is True


def test_current_advice_is_null_when_nothing_has_been_proposed() -> None:
    assert model('m.currentAdvice({ entries: [passEntry(1, "bob")], lastSeq: 1 }, "alice")') is None
    assert model('m.currentAdvice({ entries: [], lastSeq: 0 }, "alice")') is None
    assert model('m.currentAdvice(null, "alice")') is None
    assert model("m.currentAdvice(FRESH_LOG, null)") is None


def test_a_proposal_stays_fresh_while_only_advice_rows_follow_the_board_it_read() -> None:
    """The advice row itself lands after `based_on_seq` (it is recorded once
    the agent has spoken), and so does the `advice_approved` row that pairs
    with an approval. Neither is the board moving, so neither stales
    anything - otherwise no proposal could ever be approved at all."""
    result = model(
        """
        (() => {
          const one = m.currentAdvice(FRESH_LOG, "alice");
          const withApproval = { entries: [
            passEntry(10, "bob"), advice(11), approvedEntry(12, 11), advice(13),
          ], lastSeq: 13 };
          const two = m.currentAdvice(withApproval, "alice");
          return {
            plain: m.isFresh(one, FRESH_LOG),
            alongsideApprovalAndNewerAdvice: m.isFresh(two, withApproval),
          };
        })()
        """
    )
    assert result["plain"] is True
    assert result["alongsideApprovalAndNewerAdvice"] is True


def test_any_other_row_after_the_board_it_read_stales_the_proposal() -> None:
    """Deliberately over-conservative: not only a real action, but the
    opponent's `plan_declared` and anybody's `report_problem` - rows that
    move nothing on the board - stale a proposal too. The rule is "the
    ledger grew in a way this agent has not seen", not "the board provably
    changed", because deciding the latter client-side means re-implementing
    the engine in the browser."""
    result = model(
        """
        (() => {
          const at = (seq, action) => ({
            seq, action, turn: 4, step: "precombat_main", detail: { player: "bob" },
          });
          const after = (row) => {
            const log = { entries: [passEntry(10, "bob"), advice(11), row], lastSeq: row.seq };
            return m.isFresh(m.currentAdvice(log, "alice"), log);
          };
          return {
            action: m.isFresh(m.currentAdvice(STALE_LOG, "alice"), STALE_LOG),
            plan: after(at(12, "plan_declared")),
            problem: after(at(12, "report_problem")),
            gameOver: after(at(12, "game_over")),
          };
        })()
        """
    )
    assert result == {"action": False, "plan": False, "problem": False, "gameOver": False}


def test_a_proposal_with_no_recorded_baseline_is_never_fresh() -> None:
    """`based_on_seq` is the whole basis of the freshness judgement. Without
    it there is nothing to compare the ledger against, and the conservative
    answer is the only honest one - an unknown baseline is not a fresh
    board."""
    result = model(
        """
        (() => {
          const log = { entries: [advice(11, { based_on_seq: null })], lastSeq: 11 };
          return {
            missing: m.isFresh(m.currentAdvice(log, "alice"), log),
            nothingProposed: m.isFresh(null, FRESH_LOG),
          };
        })()
        """
    )
    assert result == {"missing": False, "nothingProposed": False}


def test_the_staling_row_is_named_so_the_panel_can_say_which_one_it_was() -> None:
    """ "The board moved" is not much use without saying where to look. The
    seq reported is the FIRST non-advice row after the baseline - the one
    that actually invalidated the proposal, not the newest thing in the
    ledger."""
    result = model(
        """
        (() => {
          const log = { entries: [
            passEntry(10, "bob"), advice(11), passEntry(12, "bob"), passEntry(13, "alice"),
          ], lastSeq: 13 };
          return {
            staled: m.stalingSeq(m.currentAdvice(log, "alice"), log),
            fresh: m.stalingSeq(m.currentAdvice(FRESH_LOG, "alice"), FRESH_LOG),
          };
        })()
        """
    )
    assert result["staled"] == 12
    assert result["fresh"] is None


def test_the_proposed_path_is_sent_under_the_humans_own_uid_not_the_advisors() -> None:
    """The advisor seat is read-only server-side (`game_access.py`), so its
    own uid on the proposed path would be refused - and approving a play
    means the HUMAN made it. `send()` attaches this seat's uid to any path
    that carries none, so the proposal's own credential comes off first."""
    result = model(
        """
        ({
          advisors: m.withoutUid("/api/games/g1/actions/cast?uid=advisor-uid"),
          middle: m.withoutUid("/api/games/g1/actions/cast?uid=advisor-uid&dry_run=false"),
          trailing: m.withoutUid("/api/games/g1/actions/cast?dry_run=false&uid=advisor-uid"),
          none: m.withoutUid("/api/games/g1/actions/cast"),
        })
        """
    )
    assert result["advisors"] == "/api/games/g1/actions/cast"
    assert result["middle"] == "/api/games/g1/actions/cast?dry_run=false"
    assert result["trailing"] == "/api/games/g1/actions/cast?dry_run=false"
    assert result["none"] == "/api/games/g1/actions/cast"


# ----------------------------------------------------- bd1: rationale ----


def test_the_rationale_sent_through_the_real_route_is_what_the_model_reads(
    client: TestClient, game: str
) -> None:
    """The owner's report, reproduced end to end: the buddy's rationale is in
    the ledger, and the page still said none was recorded.
    `audit.record` lands `reasoning` top-level on the row; the page read
    `detail.reasoning`."""
    store.register_advisors(game, {"buddy-uid": Advisor(player="alice")})
    add_card(client, game, "Mountain", "alice", "hand")
    land = card_id(client, game, "Mountain", "alice", "hand")
    said = "Land first: it turns on the bolt next turn."
    recorded = client.post(
        f"/api/games/{game}/advice",
        params={"uid": "buddy-uid"},
        json={
            "player": "alice",
            "method": "POST",
            "path": f"/api/games/{game}/actions/play-land",
            "body": {"player": "alice", "card_id": land},
            "reasoning": said,
            "validated": True,
        },
    )
    assert recorded.status_code == 200, recorded.text
    alice = next(uid for uid, name in store.seat_uids(game).items() if name == "alice")
    read = client.get(f"/api/games/{game}/log", params={"uid": alice}).json()

    result = model(
        'm.currentAdvice({ entries: LOG.log, lastSeq: LOG.last_seq }, "alice").reasoning',
        LOG=read,
    )

    assert result == said


def test_a_rationale_still_read_from_detail_is_shown_too() -> None:
    """Belt and braces with `review.py`, which reads top-level first and falls
    back to `detail.reasoning`: the two readers agree on the field."""
    result = model(
        """
        (() => {
          const row = advice(11);
          row.detail.reasoning = row.reasoning;
          row.reasoning = null;
          return m.currentAdvice([row], "alice").reasoning;
        })()
        """
    )
    assert result.startswith("Bears is their only blocker")


def test_the_model_clips_an_unbounded_rationale() -> None:
    """Rows recorded before the cap (or by the admin key) can still be long;
    the model clips to the same 240 characters the route enforces."""
    result = model('m.clipRationale("y".repeat(900))')
    assert len(result) <= 240, len(result)
    assert result.endswith("...")


def test_the_ui_cap_is_the_routes_cap() -> None:
    assert model("m.RATIONALE_MAX_CHARS") == schemas.ADVICE_REASONING_MAX_CHARS


def test_advice_status_names_each_state_distinctly() -> None:
    result = model(
        """
        (() => {
          const noBase = { entries: [passEntry(10, "bob"), advice(11, { based_on_seq: null })] };
          const unverified = { entries: [passEntry(10, "bob"), advice(11, { validated: false })] };
          const pick = (log, busy) => m.adviceStatus(m.currentAdvice(log, "alice"), log, busy);
          return {
            ready: pick(FRESH_LOG, 0),
            busy: pick(FRESH_LOG, 2),
            unverified: pick(unverified, 0),
            stale: pick(STALE_LOG, 0),
            staleBusy: pick(STALE_LOG, 1),
            noBase: pick(noBase, 0),
            none: m.adviceStatus(null, FRESH_LOG, 0),
          };
        })()
        """
    )
    assert result["ready"] == {"state": "ready", "text": READY}
    assert result["busy"] == {"state": "busy", "text": BUSY}
    assert result["unverified"] == {"state": "unverified", "text": UNVERIFIED}
    assert result["stale"] == {"state": "stale", "text": STALE}
    assert result["staleBusy"] == {"state": "stale", "text": STALE}
    assert result["noBase"] == {"state": "stale", "text": STALE}
    assert result["none"] is None
    assert len({READY, BUSY, UNVERIFIED, STALE}) == 4
