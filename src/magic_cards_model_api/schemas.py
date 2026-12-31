"""Request bodies, and (T1) the response views built on top of
`serialize.state_view`/`visibility.redact_view`. Requests are deliberately
loose: this is a self-test harness. Responses are not loose - `/openapi.json`
is a contract three other repos will pin against by sha, so every one of
these must be a named component FastAPI can put in `#/components/schemas`,
not a bare `dict[str, Any]` that serialises to `{"type": "object"}`.

Adding a field to a view the browser reads is only half a change.
`tests/test_ui_surface_coverage.py` is the drift guard for the other half: a
field published on `ActionRow` (including one inherited from the engine's own
`Action`), `CardView`/`_CardViewFields`, `PendingDecisionView` or the
affordance views has to be read somewhere under `web/` or written down there
with a one-line reason - and a field left for a sibling task to wire is held
to that task still being open, so a promise cannot quietly become an excuse.
Six live bugs came from skipping that step."""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal
from uuid import UUID

from magic_cards_model.models import Action, Card
from magic_cards_model.models.action import ActionKind
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    StringConstraints,
    Tag,
    WithJsonSchema,
    model_validator,
)
from pydantic_core import PydanticCustomError


class RequestModel(BaseModel):
    """The base every request body in this api is built on, and it exists for
    one line: `extra="forbid"`.

    Pydantic's default is to **discard** a key a model does not declare,
    silently, and that turned a request field into something a caller could
    claim without the route ever honouring it. `game_access._advisor_may`
    permitted a POST carrying `dry_run: true` - a probe, changing nothing -
    but only nine routes declare `dry_run`, so on every other shape pydantic
    threw the key away and the route committed for real. `MintSeatRequest.
    model_validate({"player": "alice", "dry_run": True})` produced
    `player='alice'` and nothing else, and `POST .../seats` then handed the
    caller a fresh, unrestricted seat credential.

    The gate reads the route's own declared shape now rather than the body
    (`game_access.DRY_RUN_ROUTES`), and that is the fix for *that* hole.
    This is the invariant that catches the next one: a caller that sends a
    field the route cannot honour gets a 422 saying so, instead of a 200
    that did something other than what it asked for. It applies to the
    shape a route added tomorrow declares, without anybody listing it
    anywhere.

    Two things it cannot cover, both worth knowing:

    - `POST .../cards/{card_id}/tap` takes a raw `dict[str, bool]`, not a
      model, so no `model_config` reaches it. `{"dry_run": true}` there
      simply defaults `tapped` to `True` and taps for real - the gate is the
      only thing that can refuse it.
    - `uid`/`key` are read off the raw request by `game_access._credentials`
      rather than declared as parameters, precisely so no route's OpenAPI
      shape changes because of the gate. A body-borne credential therefore
      *is* an undeclared field on most shapes - so the four models whose
      route carries one (`DeclarePlanIn`, `ReflectionIn`, and
      `ai_seat_api.StartAiSeat`) declare `uid` for real, and always did.
    """

    model_config = ConfigDict(extra="forbid")


#: A player's own display name (`NewPlayer.username` here, `decks_api.py`'s
#: `NewUiPlayer.username`) - free text otherwise, but never a control
#: character or a newline. A username reaches the AI review prompt
#: (`mtg_agent.driver.review.review_prompt`) verbatim, outside its own
#: BEGIN/END markers (it names who is playing, before the untrusted data
#: block even starts) - a newline lets it fabricate a whole new "line"
#: there, and a control character more broadly could disguise itself as
#: driver-authored structure rather than the untrusted data it actually is.
#: `\A`/`\z` (pydantic-core's Rust `regex` crate, not Python's `re`: lowercase
#: `\z`, `\Z` is not valid there), not `^`/`$`: unlike Rust's, Python's own
#: `$` also matches just before a trailing newline, which would let exactly
#: the one character this exists to block slip through at the end of the
#: string - `\A`/`\z` name "start/end of the whole string" unambiguously in
#: either engine.
Username = Annotated[str, StringConstraints(min_length=1, pattern=r"\A[^\x00-\x1f\x7f]+\z")]


MAX_DECK_TEXT_BYTES = 64 * 1024


def _storable(text: str) -> str:
    if "\x00" in text or len(text.encode()) > MAX_DECK_TEXT_BYTES:
        raise ValueError(f"a deck text is at most {MAX_DECK_TEXT_BYTES} bytes and holds no NUL")
    return text


DeckText = Annotated[str, StringConstraints(min_length=1), AfterValidator(_storable)]


class DeckSupportClause(BaseModel):
    """One clause of a `DeckSupportWarning`'s card - `magic_cards_model.
    support.SupportClause`'s own `text`/`outcome`/`reason`, carried verbatim
    rather than the whole clause (`kind`/`status`/`source` are the engine's
    own bookkeeping, not something a decklist owner needs to see). Only a
    clause that is not itself `handled` is ever included here - see
    `decks._support_warning_for`."""

    text: str
    outcome: str
    reason: str


class DeckSupportWarning(BaseModel):
    """One card the engine does not fully support, as flow 6 (W2) surfaces
    it on every decklist submit/validate/load: `magic_cards_model.support.
    card_support`'s own verdict for the card, sourced never hard-coded.
    `unaudited` is one of `docs/engine-coverage.md`'s own four-tier ladder -
    a static ability nothing has checked either way, as opposed to `silent`
    (nothing reads the clause at all) or `notice` (read, but fails closed on
    purpose) - but every non-`handled` status here is treated the same way:
    likely not working, never a softer tier a caller can afford to ignore.
    A fully `handled` card never appears; `decks.deck_support_warnings` is
    what builds this list."""

    card: str
    status: Literal["silent", "notice", "unaudited"]
    clauses: list[DeckSupportClause]


class NewPlayer(RequestModel):
    username: Username
    life: int = 20
    is_agent: bool = False
    """T10: this seat's kind, recorded once at game creation - `POST
    /api/games` registers every `True` username the same way
    `decks_api.start_game_from_decklists` already registers a decklist's own
    `ai` seats (`store.register_ai_players`), so `store.ai_players(game_id)`
    is the single place either boot path's "is this an agent" fact lands.
    `records.require_reasoning` reads it from there to decide whether a
    mutating action needs `reasoning`."""


class NewGame(RequestModel):
    players: list[NewPlayer] = Field(min_length=1)
    active_player: str | None = None
    """Defaults to the first player listed."""
    step: str = "precombat_main"
    """Step the game starts in. Any Step value."""


class PutCard(RequestModel):
    card: str
    """A card name. Always fetched from Scryfall (cache first)."""
    player: str
    zone: str = "hand"
    position: str | None = None
    """For the library: "top" (default) or "bottom"."""
    tapped: bool = False
    face_up: bool = True


class MoveCard(RequestModel):
    to_zone: str
    player: str | None = None
    """The player whose zone receives the card (their hand, library, ...)."""
    controller: str | None = None
    """New controller, for shared zones (battlefield, exile)."""
    position: str | None = None
    tapped: bool | None = None
    face_up: bool | None = None


class PatchCard(RequestModel):
    tapped: bool | None = None
    face_up: bool | None = None
    damage: int | None = None
    summoning_sick: bool | None = None
    counters: dict[str, int] | None = None
    """Counter kind -> count to set; any name is accepted (e.g. "+1/+1", "chorus"; CR 122.1)."""


class PatchPlayer(RequestModel):
    life: int | None = None
    counters: dict[str, int] | None = None
    """Counter kind -> count to set; any name is accepted (e.g. "poison", "energy", "rad")."""


class ManaPoolUpdate(RequestModel):
    empty: bool = False
    add: dict[str, int] | None = None
    """Color letter ("W", "U", "B", "R", "G", "C") -> amount."""
    set: dict[str, int] | None = None
    """Replace the whole pool with this."""


class BoardRead(RequestModel):
    """P4: the ledger position a seat decided against, named by the seat.

    **Optional, and it stays optional.** Every caller that existed before
    this field - the browser above all - sends no `expected_seq` and is
    refused on nothing new; `None` means "I am not naming a board", which is
    exactly the behaviour this api always had.

    When it *is* given, `records.require_current_board` compares it to
    `audit.last_seq(game_id)` before anything else runs, and refuses the
    call outright when the two differ. That is what makes the corpus answer
    the question it could not answer before: how many of a seat's refusals
    were races (it acted on a board that had already moved) and how many
    were genuine misreads of the rules. The two used to be
    indistinguishable - losing a race produced `claude does not have
    priority, you does`, prose a reader can only guess at.

    **`detail.stale` on the ledger row carries all three answers**, and
    naming the field is only half of it - `scripts/eval_report.py` reads
    every one:

    - `true` - the board had moved; the engine was never asked.
    - `false` - this seat named the board it decided against, that board was
      current, and the engine judged the action illegal on it. A rules error
      only when the api had not itself offered that action for that board
      (`detail.offered`, `records.offered_action`) - a refusal of an action
      this api's own enumeration listed is not the seat misreading anything.
    - absent - the caller sent no `expected_seq`, so nothing can be said
      about which of the two it was.

    The `false` case is the reason sending this field is worth a seat's
    while beyond the refusal itself: without it every rules refusal is
    indistinguishable from an unmeasured one, and `eval_report`'s rules
    bucket is structurally zero (MEMORY.md 2026-09-12).

    It is a *ledger* position and not a game version on purpose: `records
    .seq` is the number every answer already hands a seat back
    (`log_seq`, `GET .../log`'s `last_seq`, `seatkit.Seat.recent_log`), so
    a seat names the board it read using the number it was already given,
    with nothing new to track.
    """

    expected_seq: int | None = None


class StepUpdate(BoardRead):
    step: str
    player: str | None = None
    """Who is moving the marker, for the log's who-did-what line."""
    reasoning: str | None = None
    """T10: required for an agent seat (`records.require_reasoning`),
    optional for a human one. This route reads like board setup and is not
    one: it moves the turn marker and drives the suspend upkeep the route
    itself runs when it lands on `upkeep`, and every agent has it as an
    MCP tool
    (`mcp.set_step`). An agent moving the game's own turn marker with no
    stated why is exactly what this gate exists to prevent."""


class ActorRequest(BoardRead):
    """An optional body for endpoints that take no other input: just who is
    calling, so the audit log can attribute the action."""

    player: str | None = None
    reasoning: str | None = None
    """T10: this action's own reasoning - required for an agent seat
    (`records.require_reasoning`), optional for a human one."""


#: A field a seat has to actually say something in. Whitespace is stripped
#: first and then required to be non-empty, so `"   "` is refused the same
#: way `""` is - `records.require_reasoning` already treats a
#: whitespace-only reason as none given, and a declaration made of spaces
#: would satisfy the plan gate while telling a reviewer nothing.
Stated = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]

#: The most characters an advisor's rationale may run to (bd1). The buddy's
#: `reasoning` is read by a human in a small panel beside the game, and the
#: production buddy was writing ~1,000-character paragraphs that nobody reads
#: mid-turn. Enforced on `AdviceIn.reasoning` as a typed 422
#: (`reasoning_too_long`) the buddy can act on, pre-checked client-side by
#: `seatkit.ADVICE_REASONING_MAX_CHARS` (kept equal by hand, pinned by
#: `tests/test_advise_mode.py`), and clipped to in the UI
#: (`web/src/logic/js/advice_model.js`'s `RATIONALE_MAX_CHARS`) for rows older than the cap.
ADVICE_REASONING_MAX_CHARS = 240


def _short_rationale(value: str) -> str:
    """Refuse a rationale over `ADVICE_REASONING_MAX_CHARS`, typed and saying
    what to do about it - an agent's only feedback is the response body."""
    if len(value) > ADVICE_REASONING_MAX_CHARS:
        raise PydanticCustomError(
            "reasoning_too_long",
            "reasoning is {length} characters and an advice rationale is capped at "
            "{max_chars}: shorten it to one or two plain sentences and propose again",
            {"length": len(value), "max_chars": ADVICE_REASONING_MAX_CHARS},
        )
    return value


#: A `Stated` rationale no longer than `ADVICE_REASONING_MAX_CHARS`, with the
#: cap written into the contract as `maxLength`.
Rationale = Annotated[
    Stated,
    AfterValidator(_short_rationale),
    Field(json_schema_extra={"maxLength": ADVICE_REASONING_MAX_CHARS}),
]


class OpponentPrediction(RequestModel):
    """What a seat expects its opponent to do next, and why.

    The prediction is the part of a declaration that makes it evidence
    rather than commentary: it is checkable against what the opponent then
    actually did, and `review.py` puts the two side by side without grading
    either. `because` is required for the same reason - a call with no read
    behind it is a guess, and a guess that happens to land proves nothing.
    """

    expecting: Stated
    """What the opponent will do, concretely enough to be wrong about."""
    because: Stated
    """The read that supports it - what on the board, in the log, or in the
    matchup makes this the expected line."""
    confidence: Literal["low", "medium", "high"] = "medium"
    """How strongly. Three levels rather than a percentage: a number invites
    false precision nobody can calibrate, and a sceptic reading the review
    will argue with a 65% far harder than with a "medium"."""


class DeclarePlanIn(RequestModel):
    """`POST /api/games/{game_id}/plan` - a seat's declaration, made before
    it acts, of how it reads this turn.

    Five fields and no more, but three of them are now cheaper to write
    (F3, MEMORY.md dated): `board_read` and `my_role` are objective/stable
    enough that a seat should not have to retype them every turn, and a plan
    that still holds should not have to be re-composed from scratch. What
    never gets cheaper is `prediction` - the part of a declaration that is
    actually evidence, checkable against what the opponent then did.

    `uid` is the seat's own credential, carried in the body beside `player`
    rather than in the query string: a plan is hidden information about how
    a seat intends to play, so the server checks that the caller *is* the
    seat it is declaring for before writing anything into its name.
    """

    player: Stated
    uid: Stated
    """This seat's own uid - `player` must be the seat it opens."""
    board_read: Stated | None = None
    """What you see on the board right now, in your own words - optional.
    Left off, `app.declare_plan` fills the row's `board_read_auto` in for
    you: `playscripts.decision_dsl.compact_board` of your own redacted view
    at the moment you declare. That is objective and costs you nothing to
    produce, which is the whole point of making this field optional - write
    prose here only when the compact board would miss something that
    matters (a read on the opponent's likely hand, a line you are watching
    for)."""
    my_role: Stated | None = None
    """Your own role in this matchup - who is the beatdown, what your deck
    is trying to do, what losing looks like. Required on your first
    declaration of the game (refused 422, naming `my_role`, when it is not);
    optional on every one after that, where leaving it off carries your most
    recent declaration's role forward unchanged (the row is marked
    `my_role_carried: true`). Give it again only when your role has actually
    changed."""
    plan: Stated | None = None
    """What you intend to do this turn, and why that follows from the two
    above. Required on a fresh declaration; left out entirely when
    `reuse_previous` is set, since that copies it forward instead."""
    prediction: OpponentPrediction | None = None
    """What you expect the opponent to do in response, and why. Required on
    a fresh declaration, exactly like `plan` - the prediction is the one
    field this whole facility exists for, and it never gets a shortcut."""
    for_turn: Literal["current", "next"] = "current"
    """Which turn this declaration is about. `"current"` (the default) is
    the turn already under way - the only shape this ever took before this
    field existed. `"next"`, given while it is NOT this seat's own turn,
    plans ahead: the row is written against this seat's own *next* turn
    (`records.next_own_turn`, which asks the engine's own `TurnMachine.
    begin_next_turn` rather than re-deriving turn order here), so an agent
    can think during the opponent's turn instead of holding priority in its
    own upkeep to do it - the failure this field exists to fix (live game
    2026-09-14: a ~110s plan written in upkeep with the human waiting on
    it). `"next"` while this seat's own turn is already in progress is
    refused - `app.declare_plan` answers 409 `own_turn_in_progress`; one
    plan per turn, and `"current"` is how that turn gets its own.

    Declare `for_turn: "next"` during the opponent's turn by default: your
    own-turn declaration then only has to cover what changed, and is off
    the critical path of your own turn entirely."""
    reuse_previous: bool = False
    """`true` copies `plan` and `prediction` forward from your most recent
    declaration (plan-ahead or current) into this turn's row, verbatim -
    when the read that produced them still holds and there is nothing new
    to say. Requires `still_because`. Refused 422 when you have no earlier
    declaration this game to copy from. `plan`/`prediction` are left out of
    the request entirely when this is set - they come from the row being
    reused, not from you."""
    still_because: Stated | None = None
    """One line saying why the reused plan still holds - required exactly
    when `reuse_previous` is set, and meaningless otherwise. Not a second
    prediction: it is the one-sentence reason today's board has not moved
    you off yesterday's read."""

    @model_validator(mode="after")
    def _shape(self) -> DeclarePlanIn:
        if self.reuse_previous:
            if not self.still_because:
                raise ValueError(
                    "reuse_previous requires still_because: one line saying why "
                    "the plan you are carrying forward still holds"
                )
        else:
            if self.plan is None:
                raise ValueError(
                    "plan is required on a fresh declaration - set reuse_previous: "
                    "true (with still_because) to carry your last plan forward instead"
                )
            if self.prediction is None:
                raise ValueError(
                    "prediction is required on a fresh declaration - set "
                    "reuse_previous: true (with still_because) to carry your last "
                    "prediction forward instead"
                )
        return self


class DeclarePlanResponse(BaseModel):
    """`POST .../plan`'s answer. No state view: a declaration mutates no
    `Game`, so there is nothing about the board that this could have
    changed."""

    declared: bool
    log_seq: int
    """The `records` row this declaration became - the same monotonic marker
    every action response carries."""
    player: str
    turn_number: int | None = None
    """The turn this plan covers, as the ledger stamped it - the current
    turn's own `turn_number` for `for_turn: "current"`, or the computed
    target turn's `turn_number` for `for_turn: "next"` (`records.
    next_own_turn`'s own `TurnMachine.turn_number`, which is `None` only
    when there is no turn under way at all to plan against)."""
    for_turn: Literal["current", "next"] = "current"
    """Which turn `turn_number` above names - see `DeclarePlanIn.for_turn`."""


class ReflectionIn(RequestModel):
    """`POST /api/games/{game_id}/reflection` - a seat's own post-game
    write-up, filed once the result is already known.

    Deliberately the only shape this ever takes: one seat, one block of
    free text. Unlike `DeclarePlanIn`'s five structured fields, there is
    nothing here a post-game review has to show and cannot reconstruct from
    the board - the whole point of a reflection is that it is the agent's
    own words, in its own shape, written after the game rather than during
    it. Splitting it into board-read/plan/prediction fields the way a
    declaration is split would dress up a narrative as evidence it never
    was; `review.py`'s reflection section already says in words that
    nothing here is evidence of anything the review pairs above it.

    `uid` mirrors `DeclarePlanIn.uid`: the seat's own credential, carried in
    the body, so nobody may write a reflection into another seat's name.
    """

    player: Stated
    uid: Stated
    """This seat's own uid - `player` must be the seat it opens."""
    text: Stated
    """The write-up itself, in the seat's own words."""


class ReflectionResponse(BaseModel):
    """`POST .../reflection`'s answer. No state view, for the same reason
    `DeclarePlanResponse` has none: a reflection mutates no `Game`."""

    recorded: bool
    log_seq: int
    """The `records` row this reflection became."""
    player: str


class AiReviewIn(RequestModel):
    """`POST /api/games/{game_id}/ai-review` - the post-game AI review
    (`audit.AI_REVIEW_ACTION`), a separate critique generated on Opus from a
    seat's own reflection plus the game's review record
    (`mtg_agent.driver.review`), never a seat's own account of what it did.

    Shaped mostly like `ReflectionIn` and gated the same way (post-game
    only, `uid` must open `player`'s own seat) - see that class's docstring
    for why the review itself stays one block of text, nothing structured.

    **`turning_points`, DR3 owner addon 2, is the one deliberately
    structured field.** `mtg_agent.driver.review.parse_turning_points` pulls
    it out of the reviewer's own `turning_points: {...}` line so the game's
    turning points are stored on the review record as data
    (`{<seat>: [{"turn": ..., "action": ..., "why": ...}, ...]}`), not only
    argued in `text`'s own prose. Defaulted to `{}` rather than required: a
    review whose text carried no parseable line still files."""

    player: Stated
    uid: Stated
    """The seat whose driver generated this review - its own credential, so
    nobody may write one into another seat's name."""
    text: Stated
    """The review itself, in Opus's own words."""
    turning_points: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)
    """Each seat's own turning points, `{<seat>: [{"turn", "action", "why"},
    ...]}` - the reviewer's own opinion, keyed by seat, never validated
    beyond being JSON-shaped: this is a critique's parsed opinion, not a
    fact `visibility.redact_log_entry` or anything else needs to check."""
    review_key: str | None = None
    """FD7 gap 15: the human-seat review Job's own credential - this game's
    admin key, minted at creation and handed only to whoever created the
    game, never to an ordinary seat. `app.declare_ai_review`'s AI-seat check
    (`archived.ai_players`) has nothing to match for a human seat, since a
    human is never registered as one; presenting the admin key here, which
    `k8s_seats.build_review_job` carries in the Job's own assignment and
    nowhere else, is what proves this POST is the sanctioned review
    dispatch rather than the seat writing its own words into this route
    directly - the forgery `AiReviewIn`'s `uid` field already documents.
    `None` for an AI seat's own driver, which needs nothing beyond
    `archived.ai_players` membership."""


class AiReviewResponse(BaseModel):
    """`POST .../ai-review`'s answer. No state view, for the same reason
    `ReflectionResponse` has none: this mutates no `Game`."""

    recorded: bool
    log_seq: int
    """The `records` row this review became."""
    player: str


#: The four calls `mtg_agent.driver.app`'s `post_ai_review` makes, in order,
#: any of which can leave a game with no review. A closed vocabulary so
#: `review.build_review`'s `ai_review_failures` reads as data rather than as
#: free text a driver invented:
#:
#: - `review_record`: `GET /api/games/{id}/review` failed, so there was
#:   nothing to build a prompt from;
#: - `prompt`: the record came back but `review.review_prompt` could not be
#:   built from it;
#: - `generate`: the wrapper's `/v1/review` failed, timed out, or could not
#:   be reached at all;
#: - `empty`: the wrapper answered, with no usable text;
#: - `file`: the review existed and `POST .../ai-review` refused it.
AI_REVIEW_STAGES = ("review_record", "prompt", "generate", "empty", "file")


class AiReviewFailureIn(RequestModel):
    """`POST /api/games/{game_id}/ai-review-failure` - the durable record
    that a post-game AI review could not be produced, and why.

    Gated exactly like `AiReviewIn` (post-game only, `uid` must open
    `player`'s own seat, and `player` must be a registered AI seat), for the
    same reasons: only an AI seat's own driver ever generates a review, so
    only it can report that one failed.

    `invoked` is the field this shape exists for. Without it "the reviewer
    failed" and "the reviewer was never invoked" are the same absence, which
    is precisely the ambiguity the pod logs left - it is `True` only when the
    wrapper's `/v1/review` was actually reached and answered."""

    player: Stated
    uid: Stated
    """The seat whose driver was generating the review - its own credential,
    so nobody may write a failure into another seat's name."""
    stage: Literal[AI_REVIEW_STAGES]
    """Which of the four calls failed."""
    reason: Stated
    """What it said - a status code, an exception's text, or the driver's own
    description of an answer it could not use."""
    invoked: bool
    """Whether the reviewer itself was ever asked."""
    review_key: str | None = None
    """Gated exactly like `AiReviewIn.review_key` beside it - the human-seat
    review Job's own credential, this game's admin key, for the same reason:
    T35's failure signal must reach the ledger for a human seat's review
    exactly as it does for an AI seat's."""


class AiReviewFailureResponse(BaseModel):
    """`POST .../ai-review-failure`'s answer, shaped like
    `AiReviewResponse`: this mutates no `Game` either."""

    recorded: bool
    log_seq: int
    """The `records` row this failure became."""
    player: str


#: The bound on each of `PlaysOutcomeAdmitted`'s three id lists - generous
#: enough for any one handover's own corpus (DR5 removed the play-count caps
#: outright) while still refusing an unbounded body.
MAX_ADMITTED_PLAY_IDS = 500


class PlaysOutcomeAdmitted(RequestModel):
    """One `plays admit` of the handover that landed: its commit on
    mtg-decks main and whether it was a DSL change (a play added, deleted,
    or changed beyond its `priority`), as the results journal recorded it.

    `added`/`updated`/`reprioritized` (DR2) are the same three play-id lists
    `admit._Landing` already classifies one admit's own git diff into - a
    play file added, one changed beyond its `priority` (or deleted, which
    `_Landing` also files under `updated`), or one whose only change was its
    `priority`. Optional and empty by default, so a body posted before this
    field existed still validates; `playscripts.stats.game_play_stats` is
    what turns them, across every `plays_outcome` row of a game, into a
    seat's own `play_stats`."""

    sha: Stated
    dsl_change: bool
    added: list[Stated] = Field(default_factory=list, max_length=MAX_ADMITTED_PLAY_IDS)
    updated: list[Stated] = Field(default_factory=list, max_length=MAX_ADMITTED_PLAY_IDS)
    reprioritized: list[Stated] = Field(default_factory=list, max_length=MAX_ADMITTED_PLAY_IDS)


class PlaysOutcomeProposed(RequestModel):
    """One `guides propose` of the handover: the commit it landed (`sha`),
    or, when it landed nothing, its result (`conflict`, `refused`, ...)."""

    sha: Stated | None = None
    result: Stated | None = None

    @model_validator(mode="after")
    def _names_one(self) -> PlaysOutcomeProposed:
        if self.sha is None and self.result is None:
            raise ValueError("a proposal names its sha, its result, or both")
        return self


class PlaysOutcomeNoChange(RequestModel):
    """One `plays no-change`: the candidate (a play id or a hand-played
    line) and why it needs no DSL change."""

    candidate: Stated
    reason: Stated


class PlaysOutcomeOpponent(RequestModel):
    """The revealed opponent as the driver identified it post-game (A2):
    the guided deck's `slug` when there is one, the `archetype` the list
    resolved to, and how sure the classifier was. What F1's follow-up is
    handed when the opponent's list is no longer readable."""

    slug: Stated | None = None
    archetype: Stated | None = None
    confidence: Literal["confident", "low", "none"]


class PlaysOutcomeIn(RequestModel):
    """`POST /api/games/{game_id}/plays-outcome` - the driver's record of
    what one handover did to the DSL (`audit.PLAYS_OUTCOME_ACTION`), built
    from the guides clone's results journal after the handover turn.

    Gated like `AiReviewIn`: post-game only, and `uid` must be `player`'s own
    credential - an AI seat's own seat uid (`role: seat`), or an advisor uid
    for the human it watches (`role: advisor`). Never a controlled player's:
    CR 723.5 hands a controller in-game decisions, not the post-game record.

    `role: reviewer` (review fix, gap 4/15) is the SAME seat uid filing a
    SECOND time, for the post-game DR3 review rather than the handover
    itself - `review.py`'s own `play_stats[seat]["reviewer"]` reads exactly
    these rows apart from the handover's own (`app.declare_plays_outcome`
    lets a seat uid file either `seat` or `reviewer`, and does not require
    `player` be an AI seat for a `reviewer` row, since FD7 gap 15 gives a
    human seat a review Job too).

    `state` is `complete` when the handover landed a DSL change or a
    no-change for every candidate, and `unfinished` otherwise, with
    `unfinished_reasons` saying why (nudged, timed out, an admit or propose
    that did not succeed, a re-push that did not satisfy). `repushed` says
    the one re-push turn ran; `followup` that this row comes from the
    follow-up DSL-development Job rather than the handover itself.

    An `unfinished` row that is not a follow-up's own schedules F1's one
    follow-up Job for this (game, uid) in kubernetes mode
    (`lobby.schedule_followup`); `deck` and `opponent` are what that Job's
    assignment is built from, so they ride in the row."""

    uid: Stated
    """The filing credential - never recorded in the row."""
    player: Stated
    role: Literal["seat", "advisor", "reviewer"]
    state: Literal["complete", "unfinished"]
    admitted: list[PlaysOutcomeAdmitted] = Field(default_factory=list)
    proposed: list[PlaysOutcomeProposed] = Field(default_factory=list)
    no_change: list[PlaysOutcomeNoChange] = Field(default_factory=list)
    unfinished_reasons: list[Stated] = Field(default_factory=list)
    repushed: bool = False
    followup: bool = False
    deck: Stated | None = None
    """The deck slug the seat played, as its driver identified it."""
    opponent: PlaysOutcomeOpponent | None = None


class PlaysOutcomeResponse(BaseModel):
    """`POST .../plays-outcome`'s answer, shaped like `AiReviewResponse`:
    this mutates no `Game` either."""

    recorded: bool
    log_seq: int
    """The `records` row this outcome became."""
    player: str
    followup: (
        Literal["scheduled", "exists", "deduped", "unavailable", "skipped", "failed"] | None
    ) = None
    """What an `unfinished` row did about F1's follow-up Job: `scheduled`
    (or `exists`, the cluster already held it), `deduped` (the ledger
    already names one for this uid), `unavailable` (not kubernetes mode),
    `skipped` (the post-game backstop already released this game) or
    `failed` (the cluster refused). Absent for any other row."""


class AdviceIn(RequestModel):
    """`POST /api/games/{game_id}/advice` - one action an **advisor** thinks
    its human should take, recorded and never performed.

    An advisor credential (`repository.Advisor`) is read-only by
    construction: `game_access.py` refuses every mutating POST it makes
    except this one and `/report`. So this is not a convenience - it is the
    only way a buddy pod reaches the game it is watching at all, and the
    reason it is a *ledger row* rather than anything held in memory is that
    the api is multi-replica: a proposal kept in one process would be
    invisible to the replica the human's next poll happens to hit.

    `method`/`path`/`body` are the **request the human's client will post
    verbatim** once it agrees, built by `seatkit` (which already knows how to
    shape every action) rather than hand-written by a model - see
    `seatkit.Seat._advise_answer`. `body` names the human as `player` and
    carries no `dry_run`: an approved proposal is a real action.

    There is deliberately no `summary` field here. What the proposal *says*
    is derived server-side from `body` and the live game
    (`records.advice_summary`), so it cannot disagree with the request it
    describes - an agent-written summary naming a different card from the one
    `body` would actually cast is exactly the failure that shape invites.

    `reasoning` is the half that *is* the agent's own words, and the half the
    human actually reads before deciding. Required and non-blank: a proposal
    with no argument for it is a button, not advice.
    """

    player: Stated
    """The human seat being advised - the `player` an approved `body` acts
    as, and (via `visibility.resolve_viewer`) the only viewer other than that
    seat's own advisor who may read this row back."""
    method: Stated
    """The HTTP method of the request being proposed - `POST` for every
    action shape there is; carried rather than assumed so the row stays a
    complete, replayable description of a request."""
    path: Stated
    """The request path, e.g. `/api/games/{id}/actions/cast`."""
    body: dict[str, Any] = Field(default_factory=dict)
    """The exact ready-to-post request body: `player` is the human, and
    `dry_run` is absent."""
    reasoning: Rationale
    """Why, in the advisor's own words. This is the rationale the human
    reads: one or two plain sentences, at most `ADVICE_REASONING_MAX_CHARS`
    (240) characters. A longer one is refused with a 422 of type
    `reasoning_too_long` and nothing is recorded."""
    validated: bool = False
    """Whether the engine itself has already agreed this action is legal.
    `True` only for the 7 of 12 action shapes that carry `dry_run`
    (`seatkit.DRY_RUN_SHAPES`), which an advisor probes before proposing.
    `False` says "nobody has checked this" - the honest answer for the other
    5, whose shapes have no way to ask, and which an advisor therefore must
    not send at all."""
    drafted_at_seq: int | None = None
    """S2 A6: the ledger position this proposal was drafted at
    (`stage_advice`/`seatkit.resolve_advice_draft`), when it was staged ahead
    of the human's own priority rather than proposed the moment it was
    probed. `None` for an ordinary proposal, which was never staged at all.
    Recorded verbatim into the `advice` row's `detail` so a metrics reader can
    measure how long a draft sat staged before it posted - never read or
    interpreted here, and never required."""


class AdviceResponse(BaseModel):
    """`POST .../advice`'s answer. No state view: recording a proposal
    mutates no `Game`, so there is nothing about the board it could have
    changed - the same reason `DeclarePlanResponse` carries none."""

    proposed: bool
    log_seq: int
    """The `records` row this proposal became - the `seq` the human's client
    passes back to `POST .../advice/{seq}/approve`."""
    player: str
    summary: str
    """What the server read this proposal as (`records.advice_summary`) -
    returned as well as recorded so the advisor can see whether the body it
    built says what it meant."""
    validated: bool
    based_on_seq: int
    """The ledger head this proposal was recorded against. A command that
    landed between the advisor's read and this row makes the proposal
    born-stale, which is the safe direction: the human's own action carries
    `expected_seq` and is refused rather than applied to a board that moved."""


class AdviceApproveIn(RequestModel):
    """`POST /api/games/{game_id}/advice/{seq}/approve` - the human saying
    yes to one proposal, by its ledger `seq`.

    Human uid only. An advisor's own uid is refused by `game_access.py`
    before this route ever runs (the path is neither `/advice` nor `/report`
    and the body claims no `dry_run`), and the route checks the same thing
    again against `store.player_for_uid`: an advisor must never be able to
    approve its own advice, and that must hold whether or not the gate is
    the thing enforcing it on any given day.
    """

    player: Stated
    """The approving human - must be the advised `player` of the row at
    `seq`, and must be the seat the caller's own uid opens."""


class AdviceApprovedResponse(BaseModel):
    """`POST .../advice/{seq}/approve`'s answer. Mutates no `Game` either."""

    recorded: bool
    log_seq: int
    """The `advice_approved` row this became."""
    advice_seq: int
    """The `advice` row it approves."""
    player: str


class ScriptsRegisterIn(RequestModel):
    """`PUT /api/games/{game_id}/seats/{uid}/scripts` - the play-script corpus
    a seat Job runs, registered under the uid it runs with.

    `scripts` is deliberately a list of plain objects here rather than
    `playscripts.schema.Play`: every script is judged by
    `playscripts.schema.play_errors`, which answers with the coded errors
    (`unknown-field`, `forbidden-kind`, ...) mtg-decks' own checker shares,
    and a refusal the runner can act on is worth more than pydantic's
    generic 422. The shape each must satisfy is
    `contract/playscript.schema.json`.
    """

    deck_slug: Stated
    """The mtg-decks deck directory these scripts came from."""
    guides_revision: Stated
    """The guides checkout revision they were read at."""
    scripts: list[dict[str, Any]]
    inputs: Annotated[
        Any,
        WithJsonSchema(
            {"type": "array", "items": {"type": "object", "additionalProperties": True}}
        ),
    ] = Field(default_factory=list)
    """The deck's declared inputs, `decks/<slug>/plays/inputs.json`'s
    `inputs` list, judged by `playscripts.inputs` and refused as
    `malformed-inputs`. Empty when the deck declares none. Typed `Any` for the
    same reason as `scripts`: a value that is not a list of objects reaches
    `records.inputs_errors` and is refused in its words, not pydantic's."""


class ScriptsRegisteredResponse(BaseModel):
    """`PUT .../seats/{uid}/scripts`'s answer. The corpus itself is not echoed
    back; `GET` of the same path reads it."""

    registered: bool
    uid: str
    deck_slug: str
    guides_revision: str
    count: int
    """How many scripts the corpus holds."""
    registered_at: str


class ScriptsCorpusResponse(BaseModel):
    """`GET .../seats/{uid}/scripts` - the registered corpus, readable by that
    uid, the seat's advisor and the admin key only."""

    uid: str
    deck_slug: str
    guides_revision: str
    scripts: list[dict[str, Any]]
    inputs: list[dict[str, Any]]
    """The declared inputs registered beside `scripts`; empty for none."""
    registered_at: str


class AdhocScriptRequest(RequestModel):
    """`POST /api/games/{game_id}/seats/{uid}/scripts/adhoc` (FD5 (7)): a
    mid-game ad-hoc play script `uid` wrote and wants staged into its own
    corpus - `records.stage_adhoc_script`. Judged exactly like a registered
    corpus's own script (`playscripts.lint.check_play`), plus a static
    conflict check against the corpus it lands in - a conflict is a
    `warning` on a successful stage, never a refusal."""

    play: dict[str, Any]
    """One inline `Play` document - the same shape `PUT .../scripts`
    validates each of `scripts` against."""
    reasoning: str
    """Why this sequence is worth writing as a script rather than chaining
    manual calls - required the same way every committing action's own
    `reasoning` is (`records.require_reasoning`)."""
    keep: list[str] = Field(default_factory=list)
    """Ids armed right now: never dropped to make room for this one."""


class AdhocScriptResponse(BaseModel):
    """`POST .../scripts/adhoc`'s answer on a successful stage."""

    id: str
    """The assigned `adhoc-<n>` id - what `run_script`/`stage_script`
    and the CLI's `script run`/`script stage` name this play by afterward."""
    warnings: list[dict[str, Any]] = Field(default_factory=list)
    """Static conflicts with a play already in this uid's own corpus, one
    `PlaysError`-shaped entry each - not a refusal (see the request's own
    docstring)."""


class ScriptRunIn(RequestModel):
    """`POST /api/games/{game_id}/script-runs` - one script run, reported by
    the runner at its `start` and again at its `finish`, or one offer of a
    play the runner never ran (`phase: offer`).

    Not a game action: it mutates no `Game`, and the moves a script makes go
    through the action routes, which gate them. So none of
    `records.require_current_board`, `require_reasoning` or `require_plan`
    applies, and there is no `expected_seq` or `reasoning` here to read.

    `start` is refused with `code: unknown_script` when `script_id` is not
    in the corpus registered under the uid that runs it, and with exit
    `already_ran` when this `seat` already started (or finished) `script_id`
    at this `turn` and `step`. `finish`
    writes one `script_run` row carrying every field below.
    """

    phase: Literal["start", "finish", "offer"]
    """`start`/`finish` bracket a run the runner actually made. `offer` is
    different: it is the runner telling the ledger that this play was
    offered to this seat at this turn and step, out of band - a play the
    runner surfaced but that the seat may or may not have taken - so that
    whether the seat took it or did something else can be paired up later,
    at read time, from the ledger's own rows. Nothing live tracks that
    pairing; an offer row does not consume the once-per-turn-and-step slot
    a `start` does, so it never blocks (and is never blocked by) a `start`
    of the same script at the same turn and step."""
    run_id: Stated
    """The runner's own id for this run."""
    parent_run_id: str | None = None
    """The run that chained into this one through `next`, when one did."""
    seat: Stated
    """The player this run plays for - the advised human, for an advisor."""
    role: Literal["seat", "advisor"]
    """Which kind of uid the runner holds: a seat uid or an advisor uid."""
    advise: bool = False
    """Whether the moves were proposed as advice rather than taken."""
    script_id: Stated
    script_sha: str | None = None
    """A digest of the script as registered, so a row names the exact text."""
    guides_revision: str | None = None
    priority: int | None = Field(default=None, ge=0)
    opposing_archetype_asserted: str | None = None
    """The `opposing_archetype` input the runner believed when it matched."""
    turn: int = Field(ge=0)
    """The game's `turn` number the script matched at."""
    step: Stated
    """The step the script matched at."""
    seq_start: int | None = Field(default=None, ge=0)
    """The ledger position the run started from."""
    seq_end: int | None = Field(default=None, ge=0)
    """The ledger position the run ended at."""
    moves_done: int | None = Field(default=None, ge=0)
    moves_total: int | None = Field(default=None, ge=0)
    exit: str | None = None
    """How the run ended, in the runner's own vocabulary. Required on
    `finish`."""
    stop_reason: str | None = None
    refusal_text: str | None = None
    """The engine's refusal, verbatim, when a move was refused."""
    resumes: int | None = Field(default=None, ge=0)
    """How many times the run resumed across a paused decision."""
    wall_ms: int | None = Field(default=None, ge=0)
    reapplicable_after: str | None = None
    """When the runner may try this script again."""
    invoked_via: Literal["mcp", "cli", "armed"] = "mcp"
    """Which front end started this run: the MCP `run_script` tool,
    `mcp-seat script run`, or `"armed"` for one `playscripts.arming.arm`
    fired on its own between a seat's own moves (S2). Recorded on both
    `start` and `finish` - S1: a live seat cracked every fetch land by hand
    because nothing told it a script applied, and a stale memory line
    claiming scripts "auto-fire" traced back to runs a human had staged from
    the CLI during development. Recording who actually started a run is what
    lets a seat (and `eval_report.py`) tell its own runs apart from one an
    operator staged, or one arming fired for it.

    Defaults to `"mcp"` rather than being required: a seat Job already in
    flight at deploy time was built before this field existed and never
    sends it, and refusing that run's `start`/`finish` with 422 would leave
    a bare `start` row with no matching `finish` ever able to land,
    permanently blocking that turn and step slot (`already_ran` only clears
    on a `finish`). `"mcp"` is the front end every run predating this field
    was in fact started from."""

    @model_validator(mode="after")
    def _a_finish_names_its_exit(self) -> ScriptRunIn:
        if self.phase == "finish" and not (self.exit and self.exit.strip()):
            raise ValueError("a finish must name its exit")
        return self


class ScriptRunResponse(BaseModel):
    """`POST .../script-runs`'s answer."""

    recorded: bool
    phase: str
    run_id: str
    log_seq: int
    """The ledger row this report became."""


#: `ReportProblemRequest.category` (DR2) - the three kinds a `report_problem`
#: MCP call sorts a report into: `engine` (a rules/engine/api bug - the game
#: itself got something wrong), `dsl` (a play the play-script DSL could not
#: express, or a DSL feature that is missing - the report should name the
#: missing condition or move kind), `ux` (friction with the MCP tools
#: themselves - an overcomplicated call, a confusing answer, workflow steps
#: that could be merged). Defaults to `engine`, the category every report
#: carried before this field existed, so an old body still validates and a
#: row written before this bump reads back as `engine` (`audit.
#: problem_category`) exactly as one filed under it explicitly would.
ReportProblemCategory = Literal["engine", "dsl", "ux"]


class ReportProblemRequest(RequestModel):
    player: str
    text: str = Field(min_length=1)
    """What the player thinks is wrong, written by the player."""
    category: ReportProblemCategory = "engine"


class ManaSource(RequestModel):
    card_id: UUID
    colors: list[str] | None = None
    """Which colors to tap it for; defaults to the ability's own production."""
    ability_index: int | None = None
    """Which of this source's mana abilities to tap it for (CR 605.1a), in the
    same index space `AbilityView.index` publishes and `ActivateRequest.
    ability_index` takes - one space, one meaning, everywhere.

    Only a source that prints more than one needs it, and every such printing
    in this pool pairs a plain `{T}: Add ...` with a CR 106.6-restricted one:
    Eldrazi Temple's `{C}` against its `{C}{C}`, Cavern of Souls's and
    Delighted Halfling's `{C}` against their one mana of any colour, Sunken
    Citadel's one mana of the chosen colour against two of it. Naming the index
    is how a player says which of the two they meant, and it is what lets
    `engine_api.pay_with` hand `CostPayment.tap_for_mana` that ability's own
    restriction rather than let the engine re-derive one from what the mana
    turned out to be (`machines.cost.restriction_for_production`).

    Sunken Citadel is the pair where that matters, and it is the only one:
    inference matches on production, so `{C}` tells Cavern's and Delighted
    Halfling's two abilities apart on its own ("any color" is CR 106.1a's five
    colours, and colorless is a type of mana that is not a color, CR 106.1b).
    Both of Sunken Citadel's read "the chosen color", which
    `restriction_for_production` resolves with no board at all - so neither
    matches, and its restricted mana is reported as unrestricted.

    `None` - absent, or explicitly null - is exactly today's behaviour: the
    other two shapes of this model are untouched by this field's existence.
    """


class CastRequest(BoardRead):
    player: str
    card_id: UUID | None = None
    card: str | None = None
    """Card name, used when no card_id is given: first match in from_zone."""
    from_zone: str = "hand"
    spell_face: str | None = None
    """Which face this cast announces - a half of a split card (CR 709.3) or
    an adventurer card's Adventure (CR 715.3) - by that face's own printed
    name: `"Tear"` for Wear // Tear's back half, `"Swift End"` for Murderous
    Rider's Adventure.

    **The value is the engine's own.** It is exactly the string the engine put
    in `Action.spell_face` on the row this cast is taking, so a seat hands back
    what it was offered, unmodified and untransformed - post `GET
    .../legal-actions`'s `"Tear"` straight into this field. That round trip is
    the whole point of naming the field after the engine's own: a caller that
    had to convert what it read into some parallel vocabulary of this api's
    invention is a caller that will convert it wrong, and there is no second
    place to look up the spelling.

    `None` - absent, or explicitly null - is the card's plain front-face cast,
    which is what every caller written before this field existed sends, what a
    single-faced card only ever has, and how an adventurer card's creature
    half is cast (CR 715.3's other branch names no face at all).

    CR 709.3a: "Only the chosen half is evaluated to see if it can be cast";
    CR 715.3a says the same of an Adventure, "only the alternative
    characteristics are evaluated to see if it can be cast", and CR 601.3e is
    the general rule both instance - those characteristics "replace the
    object's characteristics for this determination". So the named face is
    what decides the cost paid (`Casting.base_cost` reads that face's own
    `mana_cost`, not the combined `{1}{R} // {W}` the printing carries, CR
    709.4b), what the spell may target (CR 709.3b/715.3b: on the stack it has
    only that face's characteristics) - Tear takes an enchantment where Wear
    takes an artifact - and, for an Adventure, where the card goes as it
    resolves (CR 715.3d exiles it instead of putting it into a graveyard).

    Two refusals, both in the engine's own words, neither of them a silent
    fallback to the front half:

    - a face this card does not print ("Wear has no half called Naturalize");
    - a face named on a card that has no halves to choose between
      ("Lightning Bolt is not a split card (CR 709)").

    An Adventure face used to be a third: the api refused it with a reason of
    its own while the engine's `Casting.targeting` read the whole printing for
    every layout but a split card, which measurably announced Stomp with no
    target requirement at all. Engine commit fd28021 reads the chosen face on
    every casting path, so it is cast rather than refused.

    Casting *both* halves of a split card with fuse (CR 702.102) is a different
    announcement again (`Casting.cast_fused`), and this api does not offer it
    yet: this field always names exactly one face."""
    targets: list[str] | None = None
    """Card ids or player names."""
    modes: list[int] | None = None
    x_value: int | None = None
    shares: list[int] | None = None
    """CR 601.2d: how a divided effect (Electrolyze's damage, distributed
    counters) is split among `targets`, one entry per target in the same
    order. Only for a card whose affordance carries `division`."""
    mana_sources: list[UUID | ManaSource] | None = None
    keyword: str | None = None
    """The keyword this cast is announced under (CR 601.2b).

    Two different jobs, one field. For a card that is **not** in `player`'s
    hand it is the CR 601.3 permission ("a player can begin to cast a spell
    only if a rule or effect allows that player to cast it") that makes
    casting from that zone legal at all. For a card that **is** in hand,
    CR 402.3 already permits the cast and the keyword instead names the
    CR 118.9 alternative cost paid rather than the printed mana cost - evoke
    (CR 702.74a), dash (CR 702.109a), morph (CR 702.37a), megamorph
    (CR 702.37b), disguise (CR 702.168a), bestow (CR 702.103a) or warp's hand
    half (CR 702.185a). `alternative_cost` below takes exactly the same
    announcement by index or name; only one may be applied (CR 118.9a).

    Every one of these is read straight off the engine's own
    `machines/casting.py::keyword_cast_options`/`marker_cast_options`/
    `granted_cast_options` - see `serialize.py`'s `cast_options` field, now on
    a hand card view as well as a graveyard/exile one (and
    `available_actions`'s `cast`-kind entries, each naming its own `keyword`)
    for which keyword a given card actually offers right now, rather than
    guessing from this list:

    - `"Flashback"` - a card in the GRAVEYARD with flashback (CR 702.34a).
    - `"Mayhem"` - a card in the GRAVEYARD with mayhem, discarded this turn
      (CR 702.187a/b).
    - `"Plot"` - a card in EXILE, plotted on an earlier turn (CR 702.170d).
    - `"Foretell"` - a card in EXILE, foretold on an earlier turn
      (CR 702.143a).
    - `"Madness"` - a card in EXILE via its madness trigger, same turn
      (CR 702.35a/b).
    - `"Airbend"` - a card in EXILE via an airbend effect, for {2}
      (CR 701.65a).
    - `"Evoke"`, `"Dash"`, `"Morph"`, `"Megamorph"`, `"Disguise"`,
      `"Bestow"`, `"Warp"` - a card in HAND, cast for that keyword's cost
      rather than its printed mana cost (CR 702.74a, 702.109a, 702.37a,
      702.37b, 702.168a, 702.103a, 702.185a).
    - `"Sneak"` (CR 702.190a) - a card in HAND, castable only during its
      caster's own declare blockers step, whose cost also returns an
      unblocked attacker the caster controls to its owner's hand (named in
      `choosing`, same as Solitude's evoke pitch). A permanent spell cast
      this way enters tapped and attacking whoever the returned creature was
      attacking (CR 702.190b) - the engine reads that off the creature
      named, nothing else to announce for it.
    - a printed CR 604.6/CR 113.6f sentence ("You may cast this card from
      your graveyard using its X ability") opening one of the above keywords
      in a zone it does not otherwise reach - `keyword` is still that
      keyword's own name, only the zone changed.
    - any keyword another permanent's static ability is granting this spell
      right now (CR 610.5's "... spells you cast ... gain X as you cast
      them", or CR 611.3d's "each ... card in your graveyard has X") - named
      the same way a printed one would be.

    A card covered by a live standing `PlayPermission` (Past in Flames'
    graveyard grant, a flashback grant, a card exiled and made playable
    "this turn") needs no `keyword`: that permission is found and used
    automatically whenever one is live for this player and card - see
    `play_permissions` on the state view. Cascade's hit and a suspended
    card's own free cast (CR 702.62a's third ability) are not
    `PlayPermission`s any more (battle 8): accepting either casts the card
    immediately while the permitting spell or ability is still resolving,
    answered through `decide`, never through a later `cast`."""
    convoke: list[ConvokeChoice] | None = None
    """Creatures tapped for convoke (CR 702.51a). Applied after the total
    cost is determined, never as part of the announcement."""
    delve: list[UUID] | None = None
    """Cards exiled from the payer's graveyard for delve (CR 702.66a), one
    per generic mana in the total cost."""
    improvise: list[UUID] | None = None
    """Untapped artifacts you control, tapped for improvise (CR 702.126a), one
    per generic mana in the total cost. Like convoke and delve it is applied
    after the total cost is determined (CR 702.126b), never as part of the
    announcement - `object_costs.improvise.candidates` on `GET
    .../affordances/{card_id}` lists the artifacts that qualify, and a cast
    row names a set that pays in its own `improvise`."""
    alternative_cost: int | str | None = None
    """The CR 118.9 alternative cost this spell is announced under. Send the
    option's `alternative_cost` value - the one its `legal-actions` row, its
    `cast_options` entry and `GET .../affordances/{card_id}`'s
    `alternative_costs[i]` all print. Also accepted: its `index`, its keyword
    or source name, and the card's printed phrase in any case or punctuation,
    with or without "you may" / "rather than pay this spell's mana cost"
    ("exile a blue card from your hand"). An unmatched value is refused
    naming the card and listing every accepted value. This is how Force of Negation gets
    pitched: a seat had no way to *find* an alternative cost before, and so
    could not announce one - see `affordances.alternative_costs`. Announced
    at CR 601.2b, ahead of targets, and mutually exclusive with `keyword`
    (which is the same announcement for the specific keyword origin).
    Only one alternative cost may ever be paid (CR 118.9a)."""
    choosing: list[UUID] | None = None
    """The objects an alternative cost requires the caster to supply - the
    cards pitched to Force of Negation, the Mountains sacrificed to Fireblast,
    the white card Solitude's evoke exiles (CR 702.74a), the unblocked
    attacker Sneak returns to its owner's hand (CR 702.190a) - a battlefield
    creature the caster controls, not a hand card, for that last one.
    `alternative_costs[i].requires` says how many are needed, and that same
    view's `candidates` says which cards actually qualify.

    Read by *both* announcements, not just one: `alternative_cost` (the option
    by index or name) and `keyword` (the same option named by its keyword) are
    two spellings of one CR 601.2b announcement, so a seat that announced
    evoke the way `legal-actions` and a hand card's `cast_options` spell it -
    by keyword - names its pitch here exactly as one announcing by index
    would. Handing this to only one of the two branches is what made
    `keyword="Evoke"` unusable for every non-mana evoke cost."""
    sacrificing: list[UUID] | None = None
    """The permanents chosen to pay a printed "As an additional cost to cast
    this spell, sacrifice ..." sentence (CR 118.8a) - Fling's own creature.

    An *additional* cost, not an alternative one, so it stacks with the
    printed mana cost rather than replacing it, and it is announced at
    CR 601.2b and folded into the total cost at CR 601.2f
    (`Casting._charge_printed_additional_costs`). The engine has carried
    `Casting.sacrificing`/`.discarding`/`.exiling`/`.tapping` all along with
    nothing on this request able to fill them, so Fling was announced for
    {1}{R}, sacrificed nothing, and refused to be paid.

    Same vocabulary and same shape as `ActivateRequest.sacrificing` on
    purpose: the engine decides how many objects a given sentence asks for and
    whether each one qualifies, and this only carries the caster's answer.
    Naming too few is refused with the engine's own count ("sacrifice needs N
    card(s) chosen, M given"), never silently cast for less."""
    discarding: list[UUID] | None = None
    """Same shape, for a printed "discard ..." additional cost - Cathartic
    Reunion's two cards (CR 701.9a)."""
    exiling: list[UUID] | None = None
    """Same shape, for a printed "exile ..." additional cost - Abhorrent
    Oculus's six graveyard cards (CR 406.2; the component's own `zone` says
    where each card must presently be)."""
    tapping: list[UUID] | None = None
    """Same shape, for a printed "tap ..." additional cost - Swallow Whole's
    "tap an untapped creature you control"."""
    beholding: list[UUID] | None = None
    """Same shape, for a mandatory "behold ..." additional cost (CR 701.4a)."""
    revealing: list[UUID] | None = None
    """Same shape, for a mandatory "reveal ..." additional cost; left out, the
    engine asks."""
    optional_costs: list[OptionalCostChoice] | None = None
    """The optional additional costs this cast pays (CR 118.8, announced at
    CR 601.2b: "If the spell has alternative or additional costs that will be
    paid as it's being cast such as buyback or kicker costs ..., the player
    announces their intentions to pay any or all of those costs").

    One entry per cost, named by its keyword - the `keyword` of an entry in
    the cast row's own `optional_costs` (`GET .../legal-actions`), handed back
    as read: `[{"keyword": "Kicker"}]` kicks Burst Lightning (CR 702.33a), and
    CR 702.33d is what its "if this spell was kicked" reads afterwards.
    Absent or empty pays none of them, which is every cast written before this
    field existed.

    Refused in the engine's own words: a keyword the card does not have
    ("Lightning Bolt has no kicker ability (CR 702.33a)"), plain kicker paid
    twice, and a kicked total the sources cannot pay."""
    dry_run: bool = False
    reasoning: str | None = None
    """T10: this cast's own reasoning - required for an agent seat
    (`records.require_reasoning`), optional for a human one."""


class OptionalCostChoice(RequestModel):
    """One optional cost a cast pays (`CastRequest.optional_costs`).

    `keyword` is the cost's own keyword, case-insensitively: `Kicker` and
    `Multikicker` (CR 702.33a/c, `Casting.pay_kicker`), `Replicate`
    (CR 702.56a, `Casting.pay_replicate`), `Offspring` (CR 702.175a,
    `Casting.pay_offspring`), `Blight` (CR 701.68a's "you may blight N",
    `Casting.pay_blight`), `Gift` (CR 702.174a, `Casting.pay_gift`),
    `Entwine` (CR 702.42a, `Casting.choose_modes(entwined=True)` - name every
    mode in `modes` too), `Escalate` (CR 702.120a, `Casting.pay_escalate` -
    charged for every mode beyond the first whether or not it is named; name
    it to hand over the objects a non-mana escalate cost takes) and
    `Harmonize` (CR 702.180a/b, `Casting.pay_harmonize` - the creature a
    `keyword: Harmonize` cast taps to reduce its cost) and `Pay life`
    (CR 601.2b, the life half of a "pay N life or pay {M}" additional cost,
    `Casting.paying_life_for_additional_cost`), `Bargain` (CR 702.166a,
    `Casting.pay_bargain` - name the sacrificed permanent in `choosing`),
    `Collect evidence` (CR 701.59a, `Casting.collect_evidence` - the cards in
    `choosing`, or left for the payment to pick) and `Reveal` (CR 701.20a,
    `Casting.reveal_for_cost` - the revealed card in `choosing`) and `Behold`
    (CR 701.4a's "you may choose a creature type and behold N creatures of
    that type", `Casting.behold_chosen_type_for_cost` - the type in
    `creature_type`, the beheld creatures in `choosing`) - every optional cost
    choice the engine charges."""

    keyword: str
    cost: str | None = None
    """Which printed cost of the keyword is paid, as the row's own
    `optional_costs[].cost` prints it - only for a card printing two kicker
    costs ("Kicker {R} and/or {W}", CR 702.33b), where each is announced on its
    own and "if it was kicked with its {W} kicker" (CR 702.33f) reads which."""
    times: int = 1
    """How many times it is paid. Only a repeatable cost (multikicker,
    replicate) takes more than 1; the engine refuses a second payment of any
    other."""
    choosing: list[UUID] | None = None
    """The objects the cost names: a kicker or replicate cost that is not only
    mana, the one creature a blight cost puts its -1/-1 counters on, the cards
    a non-mana escalate cost takes (one set per mode beyond the first), and the
    at most one creature harmonize taps."""
    opponent: str | None = None
    """The opponent a gift is promised to (CR 702.174a)."""
    creature_type: str | None = None
    """The creature type a `Behold` names (CR 607.2d's "choose a creature
    type"), which "the chosen type" reads back at resolution."""


class ConvokeChoice(RequestModel):
    """One creature tapped to pay one symbol of a convoke spell's cost.

    CR 702.51b: convoke "isn't an additional or alternative cost and applies
    only after the total cost of the spell with convoke is determined", so
    this is not part of the announcement - it is which objects the payer
    offers against the already-determined cost."""

    card_id: UUID
    color: str | None = None
    """The coloured symbol this creature covers (CR 702.51a: only a colour
    the creature actually is). Omitted, it is offered against a generic
    symbol instead."""


class CrewRequest(BoardRead):
    """CR 702.122a: "Crew N" means "Tap any number of other untapped
    creatures you control with total power N or greater: This permanent
    becomes an artifact creature until end of turn."

    Crew is an activated ability of the Vehicle, not of the creatures, and it
    has no `{T}` symbol of its own - so this is not an `ActivateRequest`
    against an ability index. The creatures are the cost."""

    player: str
    card_id: UUID
    """The Vehicle being crewed."""
    crewing: list[UUID] = Field(min_length=1)
    """The creatures tapped to pay for it (CR 702.122b: "a creature crews a
    Vehicle when it's tapped to pay the cost")."""
    dry_run: bool = False
    reasoning: str | None = None
    """T10: required for an agent seat (`records.require_reasoning`),
    optional for a human one."""


class StationRequest(BoardRead):
    """CR 702.184a: "Station" means "Tap another untapped creature you
    control: Put a number of charge counters on this permanent equal to the
    tapped creature's power. Activate only as a sorcery."

    Station is an activated ability of the Spacecraft, not of the creature,
    and its cost is that one creature - so, like crew, this is not an
    `ActivateRequest` against an ability index."""

    player: str
    card_id: UUID
    """The station permanent being stationed."""
    tapping: UUID
    """The one other untapped creature tapped to pay for it."""
    dry_run: bool = False
    reasoning: str | None = None
    """T10: required for an agent seat (`records.require_reasoning`),
    optional for a human one."""


class EquipRequest(BoardRead):
    """CR 702.6a: "Equip [cost]" means "[Cost]: Attach this permanent to
    target creature you control. Activate only as a sorcery."

    A keyword ability the engine builds on its own (`machines.keywords.
    equip_activation`) rather than one of the Equipment's
    `activated_abilities`, so there is no ability index to name - the same
    reason crew and cycling have their own request shapes."""

    player: str
    card_id: UUID
    """The Equipment."""
    target: UUID
    """The creature to attach it to - CR 702.6a's "target creature you control"."""
    mana_sources: list[UUID | ManaSource] | None = None
    dry_run: bool = False
    reasoning: str | None = None
    """T10: required for an agent seat (`records.require_reasoning`),
    optional for a human one."""


class LevelUpRequest(BoardRead):
    """CR 702.87a: "Level up [cost]" means "[Cost]: Put a level counter on
    this permanent. Activate only as a sorcery."

    A keyword ability the engine builds on its own (`machines.level_up.
    level_up_activation`), not one of the leveler's `activated_abilities`,
    so - like equip - there is no ability index to name."""

    player: str
    card_id: UUID
    """The leveler permanent."""
    mana_sources: list[UUID | ManaSource] | None = None
    dry_run: bool = False
    reasoning: str | None = None
    """T10: required for an agent seat (`records.require_reasoning`),
    optional for a human one."""


class ReconfigureRequest(BoardRead):
    """CR 702.151a: "Reconfigure [cost]" means "[Cost]: Attach this permanent
    to another target creature you control. Activate only as a sorcery" and
    "[Cost]: Unattach this permanent. Activate only if this permanent is
    attached to a creature and only as a sorcery."

    Both are keyword abilities the engine builds (`machines.reconfigure`),
    so there is no ability index to name. `target` says which of the two:
    given, the attach (the legal-action row with a target slot); left out,
    the unattach (the row marked `unattach: true`)."""

    player: str
    card_id: UUID
    """The Equipment with reconfigure."""
    target: UUID | None = None
    """The creature to attach it to - CR 702.151a's "another target creature
    you control". Left out to activate the unattach ability instead."""
    mana_sources: list[UUID | ManaSource] | None = None
    dry_run: bool = False
    reasoning: str | None = None
    """T10: required for an agent seat (`records.require_reasoning`),
    optional for a human one."""


class CycleRequest(BoardRead):
    """CR 702.29a: "[Cost], Discard this card: Draw a card." An activated
    ability, but one `Game.begin_activating`/`activate_ability` cannot reach -
    they only ever activate a battlefield permanent's ability, and cycling
    "functions only while the card... is in a player's hand" (CR 702.29b) - so
    it gets its own request shape and endpoint rather than reusing
    `ActivateRequest`."""

    player: str
    card_id: UUID | None = None
    card: str | None = None
    """Card name, used when no card_id is given: first match in the player's hand."""
    ability_index: int = 0
    """Which of the card's cycling abilities (printed order) - almost always
    0; only a card with more than one line ending "cycling" needs another."""
    sacrificing: list[UUID] | None = None
    """What a "Cycling—Sacrifice a land" cost sacrifices (CR 601.2b), from the
    card's `special_actions.cycling[].sacrifice.candidates`."""
    mana_sources: list[UUID | ManaSource] | None = None
    dry_run: bool = False
    reasoning: str | None = None
    """T10: required for an agent seat (`records.require_reasoning`),
    optional for a human one."""


class SpecialActionRequest(BoardRead):
    """A CR 116.2 special action that exiles a card from hand to cast later:
    suspend (CR 116.2f), plot (CR 116.2k), or foretell (CR 116.2h). All three
    share this shape - locate the card, pay its special-action cost, exile it
    into its own marked pile - so one request body serves all three actions."""

    player: str
    card_id: UUID | None = None
    card: str | None = None
    """Card name, used when no card_id is given: first match in the player's hand."""
    x_value: int | None = None
    """Suspend X (CR 702.62a): the announced X - the time counters and the X
    in the cost. Required for a "Suspend X" card, ignored otherwise."""
    mana_sources: list[UUID | ManaSource] | None = None
    dry_run: bool = False
    reasoning: str | None = None
    """T10: required for an agent seat (`records.require_reasoning`),
    optional for a human one."""


class TurnFaceUpRequest(BoardRead):
    """FD5 (5)/FD1: CR 702.37e/701.40b-d - turn a face-down permanent (a
    morph, megamorph, disguise, or manifested permanent) face up, paying
    whatever cost that reveals."""

    player: str
    card_id: UUID
    procedure: str | None = None
    """CR 701.40c-d's own choice between the manifest and morph/disguise
    procedures - only meaningful for a permanent that is both manifested and
    carries a morph or disguise ability; `None` for every other case, the
    engine's own default (`Game.why_cannot_turn_face_up_as`/
    `begin_turning_face_up`/`turn_face_up`)."""
    mana_sources: list[UUID | ManaSource] | None = None
    dry_run: bool = False
    reasoning: str | None = None
    """T10: required for an agent seat, optional for a human one."""


class UnlockDoorRequest(BoardRead):
    """CR 709.5e: pay the mana cost of a locked half ("door") of a Room
    permanent you control to unlock it - only in a main phase of your own
    turn with an empty stack (CR 709.5e). `door` names the half by its own
    printed name (e.g. "Ritual Chamber")."""

    player: str
    card_id: UUID
    door: str
    mana_sources: list[UUID | ManaSource] | None = None
    dry_run: bool = False
    reasoning: str | None = None
    """T10: required for an agent seat, optional for a human one."""


class CompanionRequest(BoardRead):
    """FD5 (5)/FD1: CR 116.2g - pay {3} to put your chosen companion from
    outside the game into your hand. Names no card: `Player.companion_id`
    is set once at deck load (CR 702.139a already checked), so there is
    nothing here to choose between."""

    player: str
    mana_sources: list[UUID | ManaSource] | None = None
    dry_run: bool = False
    reasoning: str | None = None
    """T10: required for an agent seat, optional for a human one."""


class TargetRequest(RequestModel):
    source_id: UUID
    """A spell on the stack, a card in hand, or a permanent."""
    ability_index: int | None = None
    """For an activated ability on a permanent."""
    mode_index: int | None = None
    target: str
    """A card id or a player name."""


class ActivateRequest(BoardRead):
    # The ONE request shape exempt from `RequestModel`'s `extra="forbid"`,
    # and the exemption is about `shares`.
    #
    # `web/src/logic/js/actions.js`'s `bodyFor` sends `shares` for any targeting action
    # whose affordance carries a division, an activated ability included
    # (`tests/test_ui_actions.py::
    # test_an_activated_abilitys_division_sends_shares_too` asserts it does),
    # and this shape has never declared the field - so pydantic has always
    # dropped it and `engine_api.activate_ability` has never seen one. Making
    # that a 422 would turn a silent wrong answer into a human player unable
    # to activate a divided ability at all, mid-game, and honouring it needs
    # division support on the activation path in `magic-cards-model` (the
    # engine's `announce_division` lives on `Casting`, i.e. the cast path
    # only) - a change in the other repo, not this one.
    #
    # So: accepted and dropped, exactly as before, with a note rather than a
    # pretence. This costs nothing here, because the advisor gate no longer
    # reads the body at all - it reads this route's own declared shape
    # (`game_access.DRY_RUN_ROUTES`), and `dry_run` below is a real field, so
    # a probe on this route is the permitted case and any other extra key is
    # inert.
    model_config = ConfigDict(extra="ignore")

    player: str
    card_id: UUID
    ability_index: int = 0
    targets: list[str] | None = None
    """Card ids or player names. For a modal ability they answer the first
    targeted mode; another targeted mode's are asked as a pending decision."""
    modes: list[int] | None = None
    """CR 700.2a: the chosen modes of a modal ability, by the numbers of
    `AbilityView.modes`, in order. Left out, the choice is asked as a pending
    decision."""
    mana_sources: list[UUID | ManaSource] | None = None
    x_value: int | None = None
    """CR 107.3a's X, announced as this activation begins (CR 602.2b) - the
    activated-ability twin of `CastRequest.x_value`. Fiend Artisan's
    `{X}{B/G}, {T}, Sacrifice another creature: Search ...` is the pool's
    example: omitting this for an ability whose cost carries `{X}` is refused
    with the engine's own `needs_x` answer (`affordances.ability_hints`,
    `AbilityView.needs_x`) rather than silently activated for X=0."""
    sacrificing: list[UUID] | None = None
    """The objects an activation cost's own `[Sacrifice|Discard|Exile] a
    ...` piece needs named (CR 118.3) - Goblin Bombardment's own "Sacrifice
    a creature", read the same general way `CastRequest.choosing` already
    reads Fireblast's Mountains: the engine (`Game.activation_cost`,
    `machines.cost.ComponentKind`) decides how many a given ability's cost
    actually asks for and whether each object named qualifies, this field
    only carries the seat's answer. A list, not a single id, because a cost
    can name a quantity greater than one ("Sacrifice two creatures") - the
    engine consumes as many as the cost needs and refuses with its own count
    if too few were named ("sacrifice needs N card(s) chosen, M given")."""
    discarding: list[UUID] | None = None
    """Same shape as `sacrificing`, for an activation cost's own `Discard
    ...` piece - Waker of Waves' `{1}{U}, Discard this card: ...` is the one
    already reachable through `off_zone_activation`; a battlefield ability
    with an independent discard cost reaches it here."""
    exiling: list[UUID] | None = None
    """Same shape again, for an activation cost's own `Exile ...` piece -
    Back from the Brink's "Exile a creature card from your graveyard and pay
    its mana cost" is the engine's own example (`Game.activation_cost`'s
    docstring). The off-battlefield path (`machines.keywords.
    off_zone_activation`) takes it too - Scrapheap Scrounger's graveyard
    ability exiles another creature card as its cost."""
    tapping: list[UUID] | None = None
    """Same shape, for a "Tap N untapped ... you control" cost of a
    battlefield ability."""
    revealing: list[UUID] | None = None
    """Same shape, for a "Reveal ..." cost of a battlefield ability; left out,
    the engine asks."""
    color: str | None = None
    """Color letter ("W", "U", "B", "R", "G", "C") chosen for a mana ability
    that offers one - an "any color" source or a dual land. Ignored by any
    ability that does not need a choice."""
    colors: list[str] | None = None
    """The split for "Add N mana in any combination of <colours>" (CR 106.1a):
    one colour letter per mana, `AbilityView.mana_choice_count` of them, each
    from `AbilityView.mana_options` - `["U", "R", "R"]` for Vivi Ornitier at
    power 3. Instead of `color`, never beside it."""
    dry_run: bool = False
    reasoning: str | None = None
    """T10: required for an agent seat (`records.require_reasoning`),
    optional for a human one."""


class AttackPair(RequestModel):
    card_id: UUID
    defender: str
    """A player name or a planeswalker card id."""


class AttackRequest(BoardRead):
    attackers: list[AttackPair] = Field(default_factory=list)
    """Empty is a legal answer, not a missing one: CR 508.1a's "if any" makes
    "declare nobody" a real attack declaration, the one an autopilot run
    sends (`seatkit.pass_until`) when it has decided not to stop for combat.
    A `min_length=1` here used to make that answer inexpressible through this
    endpoint at all, forcing an empty declaration through `decide()`'s own
    `pairs` field instead - now both reach `decisions.declared_pairs_answer`
    with the same, undifferentiated empty list."""
    dry_run: bool = False
    reasoning: str | None = None
    """T10: required for an agent seat (`records.require_reasoning`),
    optional for a human one - checked against the *deciding* player
    (`_answer_declaration`'s own `engine_decision.player`), not any player
    named on this request."""


class PlayLandRequest(BoardRead):
    player: str
    card_id: UUID | None = None
    card: str | None = None
    land_face: str | None = None
    """CR 712.12: which of a modal double-faced card's land faces to play (a
    Pathway's front and back are both lands). The engine's `Action.land_face`
    is the value to send; omitted, a card name that is itself one of the land
    faces picks that face, else the engine's default face plays."""
    dry_run: bool = False
    reasoning: str | None = None
    """T10: required for an agent seat (`records.require_reasoning`),
    optional for a human one."""


class PassPriorityRequest(BoardRead):
    player: str
    reasoning: str | None = None
    """T10: required for an agent seat (`records.require_reasoning`),
    optional for a human one."""


class ConcedeRequest(BoardRead):
    """CR 104.3a: a player may concede at any time, and leaves the game
    immediately. No priority is required and nothing can refuse it, so unlike
    every other action request this one has no `dry_run` - there is nothing to
    ask permission for."""

    player: str
    reasoning: str | None = None
    """T10: required for an agent seat (`records.require_reasoning`),
    optional for a human one."""


class AdvanceRequest(BoardRead):
    """Who is advancing the turn - required, unlike `ActorRequest`, because
    `Game.advance` now authorizes the call against the active player (or
    their controller, CR 723.5) rather than merely logging who asked."""

    player: str
    reasoning: str | None = None
    """T10: required for an agent seat (`records.require_reasoning`),
    optional for a human one."""


class BlockPair(RequestModel):
    blocker: UUID
    """The creature declaring the block."""
    blocked: UUID
    """The attacking creature it blocks."""


class DeclareBlockersRequest(BoardRead):
    player: str
    blocks: list[BlockPair] = Field(default_factory=list)
    """(blocker, blocked) pairs, in the order damage should be assigned
    through them. Empty is a legal answer, not a missing one - CR 509.1a's
    "if any" makes "declare no blockers" a real declaration, the one an
    autopilot run sends (`seatkit.pass_until`) when it has decided not to
    stop for combat; a `min_length=1` here used to make that answer
    inexpressible through this endpoint, the same gap `AttackRequest.attackers`
    had."""
    reasoning: str | None = None
    """T10: required for an agent seat (`records.require_reasoning`),
    optional for a human one - checked against the *deciding* player
    (`_answer_declaration`'s own `engine_decision.player`), not `player`
    above."""


class DeclaredPairRequest(RequestModel):
    """One `(creature, defender)` pair for the `declare_attackers`/
    `declare_blockers` kinds' `decide` answer (CR 508.1, CR 509.1) - the
    request-side twin of the engine's `machines.decisions.DeclaredPair`.

    `defender` is a card id (UUID string) or a player's username, the same
    token shape `CastRequest.targets`/`ActivateRequest.targets`/
    `DecideRequest.targets` already use for "a card or a player" - told apart
    the same way (`decisions.declared_pairs_answer`). A blocker always blocks
    a creature (CR 509.1a), so `defender` is a card id for every
    `declare_blockers` pair; an attacker's defender is overwhelmingly a
    player (CR 508.1b) but can also be a planeswalker or a battle's card id.
    """

    creature: UUID
    defender: str


class DamageAssignmentRequest(RequestModel):
    """One `(target, amount)` entry for the `assign_combat_damage` kind's
    `decide` answer (CR 510.1c, CR 702.19b) - the request-side twin of the
    engine's `machines.decisions.DamageAssignment`.

    `target` is a card id (a blocker, from `pending_decision.cards[1:]`) or a
    player's username (the defending player or planeswalker, offered only
    once every blocker has been assigned its own `pending_decision
    .lethal_damage` and only when `pending_decision.trample` is true) - the
    same "card id or player name" token shape `DeclaredPairRequest.defender`
    already uses, told apart the same way (`decisions.damage_answer`).
    """

    target: str
    amount: int


class DecideRequest(BoardRead):
    player: str
    """Must be the pending decision's own player; anyone else is rejected."""
    card_ids: list[str] = Field(default_factory=list)
    """The chosen cards, for the `choose_cards` kind (the cleanup discard)."""
    targets: list[str] = Field(default_factory=list)
    """The chosen targets, for the `choose_targets` kind - a triggered
    ability's targets (CR 603.3d), answered here rather than through
    `actions/cast` or `actions/activate` because a trigger is put on the stack
    by the engine itself, with no announcement request of its own to carry
    them. Each entry is a card or ability id, or a player's username - the
    same token shape `CastRequest.targets` and `ActivateRequest.targets`
    already use, so a client does not learn a second format for "a target"."""
    accept: bool | None = None
    """The yes/no answer, for the `may`, `pay_life`, and `pay_energy` kinds
    (CR 608.2d, CR 119.4, CR 118.3) - a shockland's "pay 2 life" is a
    `pay_life` decision, a fixed "pay {E}{E}" is `pay_energy`. `None` (the
    default) is refused rather than treated as "no": a client must say which
    one it means."""
    mana_sources: list[str | ManaSource] | None = None
    """The `pay_mana` kind's optional companion to `accept` (CR 608.2g, CR
    605.3a; engine PR #17, B6-08): which of `pending_decision.mana_sources` -
    the payer's own untapped permanents - to activate while paying, rather
    than leaving the engine to tap them all. An entry naming an
    `ability_index` (`ManaSource`) activates that mana ability whatever its
    cost - Vivi Ornitier's `{0}` is never among the offered `{T}` sources -
    and the engine refuses it in its own words when it cannot be paid. Legal only alongside `accept:
    true` - naming sources while declining is refused, matching the engine's
    own `Answer` shape. `None` (the default) is the plain yes/no this kind has
    always taken; an empty list is a real, different answer from omitting the
    field - pay from the floating pool alone, activating none of the offered
    sources."""
    energy_amount: int | None = None
    """The `pay_energy_amount` kind's answer (CR 107.14, CR 118.3) - "pay any
    amount of {E}" (Galvanic Discharge), an integer from 0 up to
    `pending_decision.amount` (the energy the player actually has). Not the
    same question as `pay_energy`'s `accept`: this kind asks how much, not
    whether. `None` (the default) is refused, matching `accept`."""
    choice: str | None = None
    """The `choose_a_quality` kind's answer (CR 614.12a) - "as this enters,
    choose a color/card name/creature type". A color choice is narrowed to
    `pending_decision.options`; a card name or creature type choice offers no
    `options` (the universe is too large to enumerate) and accepts any
    non-empty string. `None` (the default) is refused, matching `accept`.
    Also the `choose_a_mode` kind's answer (CR 603.3c, CR 700.2a) - a modal
    triggered ability's "choose one -" (Elder Gargaroth's attack/block
    trigger): one of `pending_decision.options`, the ability's own printed
    modes, always non-empty for this kind unlike `choose_a_quality`'s open
    shapes. Shares this field rather than growing its own - both kinds are
    "which of these printed strings did you pick"."""
    life_amount: int | None = None
    """The `pay_life_amount` kind's answer (CR 119.4) - "you may pay any
    amount of life" (Necrodominance), an integer from 0 up to
    `pending_decision.amount` (the player's life total). Not the same
    question as `pay_life`'s `accept`: this kind asks how much, not whether.
    Distinct from `energy_amount` - the two pay from different resources.
    `None` (the default) is refused, matching `accept`/`energy_amount`."""
    amount: int | None = None
    """The `choose_an_amount` kind's answer (CR 608.2d) - "put up to N +1/+0
    counters on this creature" (Clockwork Steed's `{X}, {T}` ability) and any
    other resolution-time "choose an amount from 0 up to N" with no cost or
    payment attached: an integer from 0 up to `pending_decision.amount` (the
    ceiling this question offers). Not `energy_amount`/`life_amount` -
    `pay_energy_amount`/`pay_life_amount` pay something away, and nothing is
    paid here at all. `None` (the default) is refused, matching
    `accept`/`energy_amount`/`life_amount`."""
    moved: list[str] = Field(default_factory=list)
    """For the `scry` and `surveil` kinds: which of `pending_decision.cards`
    move off the top - to the bottom of the library for a scry (CR 701.22a),
    to the graveyard for a surveil (CR 701.25a). Every card not named here
    goes back on top. Empty is a real answer: "keep everything on top".
    How many may be named is `pending_decision.exact`/`.amount`, the same
    count `choose_cards` is held to: `exact=True` means exactly `amount`
    (Codecracker Hound's "put one into your hand and the other into your
    graveyard"), `exact=False` means zero up to `amount` (CR 107.1c) - a
    plain scry/surveil's `amount` is every card looked at, while Devourer of
    Destiny's "may put one of those cards back" is `amount=1`, a real
    ceiling rather than "any"."""
    top_order: list[str] | None = None
    """For `scry`/`surveil`: the order the cards that stay on top go back,
    topmost first. `None` (the default) keeps them in the order they were
    looked at, which is what a rigged library needs to stay rigged."""
    top: bool | None = None
    """The `put_on_top_or_bottom` kind's answer (Subtlety, CR 608.2d) - `True`
    for the top of the library, `False` for the bottom. Asked of the targeted
    spell's *owner* (CR 108.3), not of Subtlety's controller - see
    `pending_decision.player`. Not `accept`: this is a top/bottom choice, not
    a yes/no, even though both happen to be booleans. `None` (the default) is
    refused, matching `accept`/`choice`/`energy_amount`."""
    to_hand: bool | None = None
    """The `put_into_hand_or_graveyard` kind's answer (Dina's Guidance,
    CR 608.2d) - `True` for the hand, `False` for the graveyard. Not
    `accept`, the same reason `top` is not. `None` (the default) is refused,
    matching `top`."""
    pile_one: bool | None = None
    """The `choose_pile` kind's answer (CR 700.3's pile primitive, Liliana of
    the Veil's own `-6`, Do or Die) - `True` for pile one
    (`pending_decision.cards`), `False` for its complement. Not `accept`,
    the same reason `top` is not: this is a two-way pile choice, not a
    yes/no, even though both are booleans. `None` (the default) is refused,
    matching `top`."""
    usernames: list[str] = Field(default_factory=list)
    """The `choose_players` kind's answer (CR 701.34a's own Proliferate
    player half) - `card_ids`' own twin, a subset of
    `pending_decision.players` named by username rather than by id, since a
    player has no id of their own. Empty is a real answer: every printed
    proliferate in the pool offers "any number", so declining every player is
    the legal decline, the same as an empty `card_ids` is for a
    `choose_cards` question with `exact=False`."""
    order: list[str] = Field(default_factory=list)
    """The `order_triggers` kind's answer (CR 603.3b) - the order this
    player's simultaneously triggered abilities go on the stack, "in any order
    they choose".

    A permutation of exactly `pending_decision.cards`, which for this kind
    holds `AbilityOnStack` ids rather than card ids - hence its own field
    rather than `card_ids`. **Bottom of the stack first**, so the last id
    listed is the ability that resolves first. Anything that is not a
    permutation (a dropped ability, a duplicate, a stray id) is refused."""
    pairs: list[DeclaredPairRequest] = Field(default_factory=list)
    """The `declare_attackers`/`declare_blockers` kinds' answer (CR 508.1,
    CR 509.1) - the creatures declared and what each attacks or blocks, in
    declaration order. Empty is a real answer: "declare nobody", always legal
    ("if any"). The one field both declaration kinds share, the same way
    `choice` serves both `choose_a_quality` and `choose_a_mode` - see
    `DeclaredPairRequest`."""
    damage: list[DamageAssignmentRequest] = Field(default_factory=list)
    """The `assign_combat_damage` kind's answer (CR 510.1c, CR 702.19b) - how
    one attacking creature's combat damage divides among its blockers and,
    with trample, the player or planeswalker it attacks. Every entry's
    `amount` must sum to exactly `pending_decision.amount` (the attacker's
    power), and damage may reach the attacked player or planeswalker only
    once every blocker named in `pending_decision.cards[1:]` has been
    assigned at least its own `pending_decision.lethal_damage` (CR 702.19b) -
    see `DamageAssignmentRequest`."""
    generation: int | None = None
    """Which standing question this answer is for -
    `pending_decision.generation`, echoed back.

    A resolution that asks two decisions hands the same seat a second
    question the instant the first is accepted, and a client that assembled
    its answer from the earlier read would otherwise post it against a
    question it never saw. Naming the generation makes that a refusal
    instead: the counter advances only when the pause slot's question is
    replaced (`repository.GameRepository.pause_generation`), so a mismatch
    means exactly "the question you read is not the one standing".

    `None` (the default) skips the check entirely, which is what every
    client that predates this field does. It is a guarantee a caller opts
    into, never a required field."""
    reasoning: str | None = None
    """T10: required for an agent seat (`records.require_reasoning`),
    optional for a human one."""


class MulliganRequest(BoardRead):
    """One seat's CR 103.5 declaration: "a player who is dissatisfied with
    their initial hand may take a mulligan".

    `BoardRead` because this is a mutating move a seat makes and records
    (`mulligan_declared`, one of `scripts/eval_report.py`'s `PLAY_ACTIONS`),
    so a refusal of it belongs in the same measured split as every other:
    without an `expected_seq` to name, a seat's first declaration of the game
    was the one move whose refusals could not be told apart from a lost race.
    Optional here exactly as it is everywhere else - the browser names no
    board and is refused on nothing new."""

    player: str
    take: bool
    reasoning: str | None = None
    """T10: required for an agent seat (`records.require_reasoning`),
    optional for a human one."""
    bottom: list[UUID] | None = None
    """Which cards to put on the bottom of the library when keeping.

    CR 103.5 charges one card per counted mulligan, and *which* cards is the
    keeping player's own choice. Required in length exactly when the seat owes
    one (`pregame.cards_to_bottom`); `null` takes the engine's own default -
    the back of the hand - and the audit log records that it was defaulted, not
    chosen. Ignored when `take` is true, since a mulliganed hand is shuffled
    back rather than paid for.
    """


class OpeningHandActionRequest(RequestModel):
    """One CR 103.6 action with a card in this seat's own opening hand -
    "some cards allow a player to take actions with them from their opening
    hand"."""

    player: str
    card_id: UUID
    reasoning: str | None = None
    """T10: required for an agent seat (`records.require_reasoning`),
    optional for a human one."""


class PregameSettleRequest(BoardRead):
    """Admin-only: run the whole pregame (CR 103.5's mulligan process, CR
    103.6's opening-hand actions) forward, all at once, over every seat.

    `BoardRead` for the same reason every other mutating request carries it:
    this is a command like any other (`commands._run_pregame_settle`), it
    reaches the same `records.legal_actions_before` sites, and an operator
    settling a pregame against a board that has since moved is owed the news
    that it moved rather than a settled game they did not ask for."""

    use_defaults: bool = False
    """`False` (the default): run as an ordinary command
    (`commands.run_command`) - pause on the first `mulligan`/
    `opening_hand_action`/bottoming `choose_cards` question the engine asks
    with no scripted answer, exactly like `advance` pauses on a combat
    declaration, and let a live seat answer it through `POST .../decide`.

    `True`: restore this endpoint's original, headless behaviour - answer
    every one of those questions with the engine's own default (keep the
    dealt hand, decline every CR 103.6 action, bottom the back of the hand)
    before the call returns, so the whole pregame settles in one request
    with nobody consulted (`commands.run_command_to_completion`)."""


# == Response views (T1) =====================================================
#
# These mirror serialize.py's dict-building functions field for field -
# serialize.py keeps returning plain dicts (nothing about its runtime
# behaviour changes here); each mirrored model is declared as a route's
# `response_model` in app.py, and FastAPI validates/documents against it.
#
# `visibility.redact_view` mutates that dict per-viewer before it leaves the
# process: it pops `libraries`/`sideboards` outright for anyone but the
# admin, shrinks `pending_decision` down to `{player, kind, prompt}` for
# anyone but the deciding player, can replace a face-down card's view with a
# much smaller stub (`_redact_facedown_card`), drops `decklist`/`cast_options`
# for anyone but their own seat, and adds a `you` key `state_view` itself
# never sets. None of that is a second shape a client must learn - it is the
# same shape with fields absent - so every field a redaction step can remove
# is modelled `| None = None` here rather than required, and `you` is on the
# model even though `serialize.state_view` never sets it.


class ChoiceView(BaseModel):
    """CR 614.12a's "as this enters, choose ..." answer
    (`serialize._card_view`'s `choice` key, from `models.card_state.Choice`)."""

    kind: str
    value: str


class TargetRef(BaseModel):
    """One pending-decision candidate or chosen target - a card, a player, or
    an ability on the stack named the way a card is (`decisions._target_view`).
    No `name`: unlike `TargetRefView` below, this is what a client answers
    `POST .../decide` with, not a display value."""

    kind: Literal["card", "player"]
    id: str


class TargetRefView(BaseModel):
    """One resolved target, with a display name for the UI
    (`serialize._target_refs`) - what `CardView.target_refs` and a stack
    ability's own `target_refs` carry, as opposed to `TargetRef` above."""

    kind: Literal["card", "player", "ability", "unknown"]
    id: str
    name: str


class TargetStateView(BaseModel):
    """Where one target of a stack object is now. `zone` and `owner` are null
    for a player, a target that is gone, and a card that went where this viewer
    may not know it."""

    zone: str | None
    owner: str | None
    legal: bool
    """CR 608.2b, as it would be judged now."""
    amount: int | None = None
    """This target's share of a divided effect (CR 601.2d)."""


class AbilitySourceView(BaseModel):
    """The object an ability on the stack came from (CR 113.7). `zone` is null
    when it is gone; `id` and `zone` are null when it went where this viewer
    may not know it."""

    id: str | None
    name: str
    zone: str | None


class ModeChoiceView(BaseModel):
    """One chosen mode (CR 700.2), by its printed position."""

    number: int
    text: str | None = None


class CastChoicesView(BaseModel):
    """What was chosen while casting besides modes and X (CR 601.2b). Only
    what was chosen is present."""

    keyword: str | None = None
    """The keyword whose cost was paid."""
    kicked: int | None = None
    replicated: int | None = None
    casualty_paid: int | None = None
    conspire_paid: int | None = None
    offspring_paid: bool | None = None
    blight_paid: bool | None = None
    teamwork_paid: bool | None = None
    waterbend_paid: bool | None = None
    gift_promised_to: str | None = None
    beheld_type: str | None = None


class TargetRequirementView(BaseModel):
    """One targeting requirement's shape (`affordances._profile_view`'s
    `requirements` entries) - how many targets it wants and, for a modal
    card, which mode it belongs to."""

    phrase: str
    count: int | None = None
    minimum: int | None = None
    unbounded: bool | None = None
    variable_count: bool | None = None
    mode: int | None = None
    mode_text: str | None = None


class DivisionView(BaseModel):
    """CR 601.2d's divided-effect shape (`affordances._profile_view`'s
    `division`) - Electrolyze's damage, distributed counters."""

    amount: int | None = None
    """`None` when the total is not printed as a number; `amount_from` says
    where it comes from."""
    what: str
    amount_from: Literal["x", "count", "source_power"] | None = None
    """`x`: the announced X. `count`: a count the card's text defines, fixed
    by the engine. `source_power`: the source's power. `None` with a number."""
    doubled_if_x_at_least: int | None = None
    """With `amount_from: "x"`: X of at least this divides twice X."""


class TargetingProfileView(BaseModel):
    """What an announcement's targeting looks like right now
    (`affordances._profile_view`) - shared by `CardView.cast.targeting`,
    every `AbilityView.targeting`, and `AffordancesResponse` itself."""

    targets_anything: bool
    understood: bool
    minimum: int | None = None
    maximum: int | None = None
    requirements: list[TargetRequirementView]
    division: DivisionView | None = None


class ModeOptionView(BaseModel):
    number: int
    text: str
    understood: bool = True
    """`False` is the loud case, and the one this field exists for: CR 700.2a
    carries each chosen mode out one by one, and a mode this engine cannot
    read into an effect resolves doing nothing at all
    (`engine_api.unreadable_modes`, the same reading that refuses a cast
    naming one). Published beside the printed text so a surface can mark the
    mode *before* it is chosen - the refusal lands after targets have been
    picked, which is far too late to have chosen a different mode."""
    notice: str | None = None
    """Why the engine cannot read it, in the engine's own words
    (`engine_api.unreadable_mode_notice` - the exact sentence a cast choosing
    this mode is refused with). `None` whenever `understood` is true."""


class ModalHintsView(BaseModel):
    """CR 700.2's modal shape (`affordances.cast_hints`'s `modes` key) -
    present only for a modal card."""

    instruction: str
    minimum: int
    maximum: int
    repeatable: bool
    understood: bool
    entwine_cost: str | None = None
    escalate_cost: str | None = None
    options: list[ModeOptionView]


class AdditionalCostHintView(BaseModel):
    """One optional additional cost this card may be cast with (CR 601.2b,
    CR 118.8b) - `affordances.cast_hints`' own reading of the engine's
    `machines/casting.optional_additional_costs`, the same enumeration
    `Action.additional_cost_options` carries on a row.

    On the card view rather than only on a row because this is what the
    browser holds the moment the player picks the card up, before any
    legal-actions row or affordance has been fetched - and a choice that is
    not on screen before the cast is committed is a choice the player never
    had.
    """

    keyword: str | None = None
    """What `CastRequest.optional_costs[].keyword` takes back (`Kicker`,
    `Multikicker`, `Replicate`, `Offspring`, `Gift`, `Blight`). `None` for a
    cost printed as an "As an additional cost to cast this spell, you may
    ..." sentence carrying no keyword - there is nothing to name back, which
    is also why `understood` is false for one."""
    cost: str
    """The cost exactly as printed: `{1}{C}`, or the whole "you may ..."
    phrase for a sentence-printed one."""
    rule: str
    """The CR rule that defines it, in the engine's own citation."""
    repeatable: bool = False
    """CR 702.33c's multikicker and CR 702.56a's replicate are announced "any
    number of times", so they take a count (`OptionalCostChoice.times`);
    plain kicker and offspring are not."""
    understood: bool = True
    """`False` is the loud case: the cost is printed and optional, and this
    engine cannot charge it. Shown and said so, never silently omitted - the
    same shape `ManaRestriction.understood` already gets on the mana pool."""


class SpellFaceHintView(BaseModel):
    """One face a cast of this card may name (CR 709.3's split halves, CR
    715.3's Adventure) - `affordances.cast_hints`' own reading of the
    engine's `machines/casting.castable_faces`, the same set `legal_actions`
    emits one `Action` per.

    On the card view rather than only on a row for the reason every other
    cast hint is: the hand menu has to offer the halves the moment the player
    picks the card up, and a half that is not on screen before the cast is
    committed is a half the player never chose. Without it the browser cast
    Wear // Tear with no face named at all, which keeps the printing's
    combined cost and both halves' targeting.
    """

    spell_face: str | None = None
    """What `CastRequest.spell_face` takes back, verbatim - the engine's own
    string, never transformed. `None` is CR 715.3's "play the card normally"
    option, which names no face."""
    name: str
    """What to call this option in a menu: the face's own name, or the
    printing's for the faceless entry."""
    mana_cost: str | None = None
    """This face's own cost (CR 709.3b), not the printing's combined one."""
    type_line: str | None = None
    needs_x: bool = False
    """Whether announcing this face announces an X (CR 107.3a) - read off
    this face's own cost, since CR 709.3a evaluates only the chosen half."""


class ObjectCostHintView(BaseModel):
    """One way this card's cost may be paid with objects rather than mana -
    convoke (CR 702.51a), delve (CR 702.66a) or improvise (CR 702.126a), as
    `affordances.cast_hints` reads them off the printing.

    The printed half only: *which* creatures, graveyard cards or artifacts
    qualify needs a board, and is `object_costs` on
    `GET .../affordances/{card_id}`. This rides the card view for the same
    reason `additional_costs` does - it is what a client holds the moment the
    card is picked up, before any affordance fetch, and a cost not known that
    early is one the client cannot stop the cast for. Kappa Cannoneer is the
    case that proved it: no targets, no X, no modes, so the browser fired the
    cast at its full {5}{U} with the artifact-tap step never offered."""

    keyword: str
    """`Convoke`, `Delve` or `Improvise` - the same spelling
    `object_costs` keys its candidate lists by, lowercased."""
    rule: str
    """The CR rule that defines it, in the engine's own citation."""


class CastHintsView(BaseModel):
    """What casting this hand/exile card asks for - X, modes, targets, the
    faces it may be cast as, and the optional additional costs it may be
    announced with (`affordances.cast_hints`)."""

    mana_cost: str | None = None
    needs_x: bool
    """CR 107.3a's whole reading: an `{X}` in the mana cost, **or** an X in a
    printed additional cost (Toxic Deluge's "pay X life"). The same question
    `Action.x_range` answers on a row."""
    targeting: TargetingProfileView
    modes: ModalHintsView | None = None
    spell_faces: list[SpellFaceHintView] | None = None
    """CR 709.3/CR 715.3's castable faces, absent (never a one-entry list)
    for a card that offers no choice of face."""
    additional_costs: list[AdditionalCostHintView] | None = None
    """CR 601.2b's optional additional costs, absent (never empty) for a card
    that prints none."""
    object_costs: list[ObjectCostHintView] | None = None
    """Convoke, delve and improvise, absent (never empty) for a card printing
    none of the three."""


class LoyaltyHintView(BaseModel):
    """CR 606.2's loyalty symbol (`affordances.ability_hints`'s `loyalty`
    key) - present only for a loyalty ability."""

    amount: int | None = None
    """`None` for "-X"; `amount_from` says where it comes from."""
    label: str
    amount_from: Literal["x"] | None = None


class AbilityView(BaseModel):
    """One activated ability this card could be asked to activate right now
    (`engine_api.list_abilities`, `serialize._card_view`'s `abilities`
    key) - its own index (what `ActivateRequest.ability_index` names), plus
    everything `affordances.ability_hints` reports about what activating it
    would ask for."""

    index: int
    text: str
    mana: bool
    cost: str | None = None
    needs_x: bool
    is_mana_ability: bool
    loyalty: LoyaltyHintView | None = None
    mana_options: list[str] | None = None
    mana_choice_count: int | None = None
    """How many colours an activation names out of `mana_options` - one per
    mana for "Add N mana in any combination of <colours>" (CR 106.1a: each
    mana's colour chosen on its own; Vivi Ornitier's "X mana in any
    combination of {U} and/or {R}" at power 3 is 3), 1 for any other colour
    choice, 0 when there is none. `None` for an ability that is not a mana
    ability. Pass the split as `ActivateRequest.colors` or `ManaSource.colors`.
    """
    targeting: TargetingProfileView
    modes: ModalHintsView | None = None
    """CR 700.2a's modes, present only for a modal ability - what
    `ActivateRequest.modes` takes. `targeting` is then not understood: each
    mode targets on its own (CR 700.2c)."""
    restriction: RestrictionView | None = None
    """The CR 106.6 restriction the mana this ability makes would carry
    (`machines.cost.spend_restriction` over the ability's own effect text),
    or `None` for an ability that prints no such sentence.

    The read-only half of `ManaPoolView.restricted`, one step earlier: a seat
    deciding *which* ability to tap a two-ability source for needs to know what
    the mana would be tied to before it taps, not after."""
    mana_amount: int | None = None
    """How much mana this mana ability adds if activated now, or `None` for an
    ability that is not a mana ability.

    Board-resolved (CR 605.1a's "add X instead" clauses: Urza's Tower beside
    a Mine and a Power-Plant adds 3), and 0 when it cannot be activated now
    (CR 602.5, CR 302.6's summoning sickness) or its mana type is undefined
    (CR 106.5). A restricted ability (`restriction`) carries its full amount:
    CR 106.6 restricts how the mana is spent, not whether it is made."""
    mana_cost_value: int | None = None
    """The mana value of the mana part of this mana ability's own activation
    cost - 1 for a `{1}, {T}` or `{W/U}, {T}` filter, 0 for a bare `{T}` - or
    `None` for an ability that is not a mana ability. Read with `mana_amount`,
    it is what a filter adds net of the mana it consumes."""


class OpeningHandOptionView(BaseModel):
    """One CR 103.6 action a seat's own opening hand offers right now
    (`opening.pregame_view`'s `opening_hand_options` entries)."""

    card_id: str
    source: str
    prompt: str


class PregameStallView(BaseModel):
    """One pregame obligation the game is held on: a move owed by a seat
    nothing is playing, that `ai_pregame.py`'s backstop refused to answer
    because the answer would have been a choice rather than a forced move.
    See `ai_pregame.is_forced` and `ai_pregame.stall_text`."""

    player: str
    kind: str
    """`"mulligan"` (CR 103.5) or `"opening_hand"` (CR 103.6)."""
    reason: str
    """The evidence that nothing is playing that seat - `ai_seat.why_gone`'s
    own line, or the ceiling that a live-but-silent seat blew."""
    text: str
    """The whole notice, as a human at a panel and an agent reading the board
    are both shown it: what is owed, why nothing answered it, and every way
    out."""


class PregameView(BaseModel):
    """What the game is waiting for in the pregame (`opening.pregame_view`),
    or `None` once CR 103.8's first turn has begun. `opening_hand_options`
    and `opening_hand_notices` tell of cards in a hidden zone (CR 402.3), so
    `visibility.redact_pregame` empties every seat's entry but the viewer's own
    - never removes the key, so this needs no `| None` of its own beyond the
    whole field on `GameStateView`."""

    step: str
    awaiting_mulligan: list[str]
    hand_kept: dict[str, bool]
    mulligans_taken: dict[str, int]
    cards_to_bottom: dict[str, int]
    can_mulligan: dict[str, bool]
    opening_hand_actor: str | None = None
    opening_hand_options: dict[str, list[OpeningHandOptionView]]
    opening_hand_notices: dict[str, list[str]]
    stalled: list[PregameStallView] = []
    """Pregame moves owed by a seat nothing is playing that the backstop
    refused to make - `[]` for every game waiting on nobody, which is nearly
    all of them. Public: `visibility.redact_pregame` does not touch it."""


class ExilePileView(BaseModel):
    """CR 406.4's pile marker (`serialize._exile_pile`) - which special
    action put this card in exile, whose it is, and the turn it landed."""

    marker: str
    owner: str | None = None
    turn_exiled: int | None = None
    """Comparable with the state's `turns_taken` (every player's turns counted);
    only a `foretold` card is stamped with `turn_number`."""
    linked_permanent_id: str | None = None
    """The permanent this card was exiled *with* - imprint, hideaway. Absent
    for every marker that links nothing, and a lookup that may find nothing
    even when present: nothing unlinks the two when the permanent leaves."""


class SpecialActionEntry(BaseModel):
    """One of `suspend`/`plot`/`foretell`'s current cost, if this hand card
    can take that action right now (`serialize._special_actions`)."""

    cost: str
    time_counters: int | None = None
    """Suspend only: how many time counters this card would enter exile with."""
    x_minimum: int | None = None
    """Suspend X only (CR 702.62a): the least X the card allows. `cost` and
    `time_counters` are listed at that X; the seat sends the X it wants as
    `SpecialActionRequest.x_value`."""


class CostObjectView(BaseModel):
    """One permanent that could be named to pay a cost."""

    id: str
    name: str


class CyclingSacrificeView(BaseModel):
    """A cycling cost that sacrifices permanents: how many, and which of the
    player's own can pay it right now."""

    count: int
    candidates: list[CostObjectView]


class CyclingEntry(BaseModel):
    """One cycling ability this hand card can activate right now
    (`serialize._special_actions`'s `cycling` list)."""

    index: int
    keyword: str
    cost: str
    sacrifice: CyclingSacrificeView | None = None


class SpecialActionsView(BaseModel):
    """A hand card's live CR 116.2 special actions and cycling
    (`serialize._special_actions`). Every field is the "not right now" answer
    when absent - the card simply cannot take that action at the moment."""

    plot: SpecialActionEntry | None = None
    foretell: SpecialActionEntry | None = None
    suspend: SpecialActionEntry | None = None
    cycling: list[CyclingEntry] | None = None


class CastOptionView(BaseModel):
    """One CR 601.2b keyword a hand, graveyard or exile card can be cast with
    right now (`serialize._cast_option_view`).

    From a graveyard or exile it is a CR 601.3 permission to cast the card
    from where it sits at all - flashback, mayhem, plot, foretell, madness,
    airbend, a printed CR 604.6 zone permission, or a keyword granted by
    another permanent's static ability. From the hand it is a bare CR 118.9
    alternative cost that replaces the printed mana cost, which is evoke,
    dash, morph, megamorph, disguise, bestow and warp's hand half.

    `usable_now` is the option's own answer (`KeywordCastOption.why_not`:
    zone, marker owner and turn, "discarded this turn", a keyword's own "as a
    sorcery" clause) and never CR 117.1a's timing rule for the card itself -
    `GET .../legal-actions` is what answers "could I do this right now"."""

    keyword: str | None
    """`None` only for a hand card's own printed alternative cost (Force of
    Negation's pitch), which has no keyword."""
    rule: str
    pays_mana_cost: bool
    alternative_cost: str | None = None
    """The one value to send as `POST .../actions/cast`'s `alternative_cost`
    for this option - `None` when it does not replace the mana cost. The same
    string the option's `legal-actions` row prints; the printed phrase in any
    case or punctuation is accepted too."""
    cost: str | None
    usable_now: bool
    why_not: str | None
    granted_by: str | None = None


class CardFaceView(BaseModel):
    """One face of a double-faced card (`serialize._faces_view`), as printed."""

    name: str
    mana_cost: str | None = None
    type_line: str | None = None
    oracle_text: str | None = None
    land_face: bool | None = None
    """True on the one face a modal double-faced card plays as a land
    (CR 712.12, `Card.land_face`) - never set on a transform or meld card's
    faces, whichever of them types as a Land: that land is reached only by
    transforming or melding (CR 712.2), never a land drop. Absent (not
    False) on every other face."""


class PermanentStatusView(BaseModel):
    """The marks on a permanent (`serialize._status_view`). Each is left out
    when the permanent does not have it, and `CardView.status` when none."""

    token: bool | None = None
    is_copy: bool | None = None
    goaded_by: list[str] | None = None
    monstrous: bool | None = None
    saddled: bool | None = None
    suspected: bool | None = None
    exerted: bool | None = None
    class_level: int | None = None
    """Only on a Class, level 1 included."""
    unlocked_doors: list[str] | None = None
    """A Room's unlocked doors, by face name (CR 709.5c)."""
    loyalty_used: bool | None = None
    """A loyalty ability of this permanent was activated this turn (CR 606.3)."""


class _CardViewFields(BaseModel):
    """Every field a card view can carry. `CardView` requires the `id`;
    `ContentsCardView` is the same view that never names one."""

    id: str | None = None
    name: str
    card_name: str | None = None
    zone: str
    controller: str | None = None
    owner: str | None = None
    tapped: bool
    face_up: bool
    type_line: str | None = None
    mana_cost: str | None = None
    mana_value: float | None = None
    """This object's mana value (CR 202.3) - set only on the stack, where
    CR 202.3e makes it depend on the chosen X (`x_value` below), which is why
    it is not simply carried for every zone: off the stack, `mana_cost` plus
    a client's own symbol counting already gets CR 107.3g's "X is 0" answer
    for free. See `serialize._mana_value`."""
    x_value: int | None = None
    """The X a spell with `{X}` in its mana cost was cast for (CR 107.3a),
    set only while it sits on the stack. Absent for a spell with no `{X}`,
    not only a zero one - `mana_cost` already says whether one was ever
    announced."""
    oracle_text: str | None = None
    """The printed rules text. For a double-faced card, the face that is up:
    the front face anywhere but the battlefield or stack (CR 712.8a)."""
    faces: list[CardFaceView] | None = None
    """Double-faced cards only (CR 712): every face, front first."""
    counters: dict[str, int] | None = None
    damage: int | None = None
    summoning_sick: bool | None = None
    power: int | None = None
    toughness: int | None = None
    colors: list[str] | None = None
    """Color letters as the engine computes them right now
    (`serialize._current_colors`)."""
    keywords: list[str] | None = None
    targets: list[str] | None = None
    target_refs: list[TargetRefView] | None = None
    image: str | None = None
    small_image: str | None = None
    art_crop: str | None = None
    abilities: list[AbilityView] | None = None
    choice: ChoiceView | None = None
    cast: CastHintsView | None = None
    special_actions: SpecialActionsView | None = None
    exile_pile: ExilePileView | None = None
    cast_options: list[CastOptionView] | None = None
    attached_to: TargetRefView | None = None
    printed_type_line: str | None = None
    printed_power: int | None = None
    printed_toughness: int | None = None
    prepared: bool | None = None
    status: PermanentStatusView | None = None


class CardView(_CardViewFields):
    """One card or permanent, wherever it sits (`serialize._card_view`).

    Almost everything past the first eight fields is `| None`, and that is
    not laxness: `visibility._redact_facedown_card` replaces a face-down
    exile/battlefield card's view with a stub carrying only `id`, `zone`,
    `controller`, `owner`, `tapped`, `face_up`, `name` (`"a face-down card"`),
    `card_name` (`None`) and `exile_pile` - every other key is simply absent
    from that dict. A required field here would make FastAPI's own response
    validation fail on exactly the redaction this api exists to perform.
    """

    id: str


class StackSpellView(CardView):
    """A spell on the stack (`serialize._stack_view`) - a `CardView` plus the
    `kind` discriminator that tells it apart from `StackAbilityView`."""

    kind: Literal["spell"] = "spell"
    is_copy: bool | None = None
    modes: list[ModeChoiceView] | None = None
    cast_choices: CastChoicesView | None = None
    target_states: list[TargetStateView] | None = None
    """Aligned with `target_refs`."""


class StackAbilityView(BaseModel):
    """An activated or triggered ability on the stack (CR 113.1c, CR 603) -
    `serialize._stack_view`'s other shape. No `CardView` fields: an ability
    is "an object that's not a card" (CR 603.3), so it carries its own
    source name and ability text instead."""

    kind: Literal["ability"] = "ability"
    id: str
    name: str
    controller: str | None = None
    text: str
    targets: list[str]
    target_refs: list[TargetRefView]
    zone: Literal["stack"] = "stack"
    target_states: list[TargetStateView] | None = None
    """Aligned with `target_refs`."""
    source: AbilitySourceView | None = None
    activation: Literal["activated", "triggered"] | None = None
    modes: list[ModeChoiceView] | None = None
    x_value: int | None = None


StackEntry = Annotated[StackSpellView | StackAbilityView, Field(discriminator="kind")]


class RestrictionView(BaseModel):
    """A CR 106.6 "Spend this mana only to ..." sentence, as a seat sees it.

    `text` is the printed sentence verbatim, so a refusal quotes the card
    rather than the parser's reading of it.

    `understood` is whether the engine turned that sentence into anything it
    can check. **False is not cosmetic and is never hidden**: an unread
    restriction is fail-closed in the engine - the mana exists, is announced
    (CR 106.4a), empties with the pool, and pays for nothing at all - so a view
    that showed the mana without this flag would be telling the player they
    have a resource they cannot spend.

    Deliberately two fields and no third: the engine's own `SpendClause` tuple
    is the parser's internal shape and is still being changed underneath, so
    publishing it here would pin it.
    """

    text: str
    understood: bool


class RestrictedManaView(BaseModel):
    """How much of a pool carries one particular CR 106.6 restriction
    (`models.mana.RestrictedMana`).

    `amounts` is a **subset** of `ManaPoolView.floating`, never a replacement
    for it: CR 106.4a has the player announce all the mana that is there, and
    the restriction narrows only what may be done with it. Without the amount
    two restricted `{C}` and two plain `{C}` are one `floating {"C": 2}` and
    nothing tells them apart.
    """

    restriction: RestrictionView
    amounts: dict[str, int]


class SpendEffectManaView(BaseModel):
    """`RestrictedManaView`'s twin for CR 106.6's *other* clause - "have an
    additional effect that affects the spell or ability that mana is spent on"
    (`models.mana.SpendEffectMana`).

    Its own list rather than a permissive restriction, because it narrows
    nothing: the mana pays for whatever it could have paid for anyway, and the
    sentence only says what happens to the spell it is spent on. So there is no
    `understood` half to report - an unread one costs the player nothing.
    """

    text: str
    amounts: dict[str, int]


class ManaPoolView(BaseModel):
    floating: dict[str, int]
    snow: dict[str, int]
    restricted: list[RestrictedManaView]
    """The CR 106.6-restricted part of `floating`, one entry per distinct
    restriction. Empty for a pool with nothing tagged - always present, so a
    client never has to tell "none" from "this build does not report it"."""
    spend_effects: list[SpendEffectManaView]
    """The part of `floating` carrying CR 106.6's additional-effect clause,
    one entry per distinct effect. Same always-present shape as `restricted`."""


class DungeonMarkView(BaseModel):
    card_id: str
    name: str
    room: str


class PlayerMarksView(BaseModel):
    """One player's designations (`serialize._player_marks`), only those held."""

    monarch: bool | None = None
    citys_blessing: bool | None = None
    speed: int | None = None
    ring_temptations: int | None = None
    ring_bearer_id: str | None = None
    dungeon: DungeonMarkView | None = None
    extra_turns: int | None = None
    """Extra turns this player has waiting (CR 500.7)."""


class GameMarksView(BaseModel):
    day_night: Literal["day", "night"] | None = None


class PlayerView(BaseModel):
    """One seat's own block (`serialize._player_view`). No `decklist` or
    `agent` field any more (2b's T8, map's S6): both were lobby-owned state
    read here on every state poll, the hot reverse seam the six-way cut
    cannot carry. Both moved to the lobby's own
    `GET /api/lobby/games/{id}/seats` (`decks_api.SeatDetail`), `decklist`
    redacted there per-viewer the same way it used to be redacted here - see
    `serialize._player_view`'s own docstring."""

    username: str
    life: int
    starting_life: int | None = None
    """Optional only so a snapshot recorded before it existed still reads."""
    marks: PlayerMarksView | None = None
    counters: dict[str, int]
    mana_pool: ManaPoolView
    hand_count: int
    library_count: int
    graveyard_count: int
    sideboard_count: int
    maximum_hand_size: int
    lands_played: int | None = None
    """Lands this player has played this turn (`Game.lands_played`). Optional
    only so a snapshot recorded before the field existed still reads."""
    land_allowance: int | None = None
    """How many lands this player may play this turn (`Game.land_allowance`)."""
    own_turns_taken: int | None = None
    """How many of this player's own turns have begun, extra turns included
    (CR 500.7, `TurnMachine.own_turns_taken`) - 0 before their first turn,
    pregame included. Optional only so a snapshot recorded before this field
    existed (schema < 17) still reads; a live view always carries it."""
    decisions_made_by: str | None = None
    """Who is making this player's decisions right now, when somebody else is
    (CR 723.5 - Emrakul, the Promised End's "you gain control of target
    opponent during that player's next turn"); `None` while they decide for
    themselves. CR 723.3 leaves them the active player and the priority
    holder, so this is what says a held priority is the controller's move."""


class PlayPermissionView(BaseModel):
    """One live CR 601.3 dynamic cast/play grant (`serialize._play_permission_view`)."""

    card: CardView
    granted_by: str
    action: str
    pays_mana_cost: bool
    from_zone: str
    rule: str
    until_end_of_turn: bool
    immediate: bool
    granted_step: str | None = None
    expires: str
    expired: bool
    usable_now: bool
    why_not: str | None = None


class DecisionAbilityView(BaseModel):
    """One `card_details` entry naming an ability rather than a card -
    `decisions.PendingDecision.abilities`' own shape (`ORDER_TRIGGERS`,
    CR 603.3b) and `serialize._stack_view`'s ability entry (a `CHOOSE_TARGETS`
    aimed at an ability on the stack, CR 115.2) both validate as this, since
    an ability "can be an activated or triggered ability on the stack. This
    kind of ability is an object" (CR 113.1c) with no card of its own behind
    it to name it by.

    `source_card_id` is the permanent the trigger came from
    (`machines.decisions.PendingAbility.source_id`) - what lets a client
    point at that permanent on the board, and tell two copies of one card
    apart, which the source name alone cannot. `zone` is `None` for an
    `ORDER_TRIGGERS` entry: CR 603.3b is asked one step *before* CR 603.3's
    "its controller puts it on the stack", so at the moment this entry is
    published the ability is in no zone at all - `"stack"` only once
    `serialize._stack_view` is the one publishing it, after it has actually
    been placed there.
    """

    kind: Literal["ability"] = "ability"
    id: str
    name: str
    controller: str | None = None
    text: str
    source_card_id: str | None = None
    targets: list[str] | None = None
    target_refs: list[TargetRefView] | None = None
    zone: str | None = None


def _decision_detail_kind(value: Any) -> str:
    """`PendingDecisionView.card_details`'s own discriminator: `"ability"`
    for an ability entry (`decisions.PendingDecision.abilities`' own shape,
    or `serialize._stack_view`'s), `"card"` for everything else - a
    `CardView` dict never carries a `kind` key at all, so its absence is
    itself the card branch's own signal, not an omission this function has
    to special-case."""
    kind = value.get("kind") if isinstance(value, dict) else getattr(value, "kind", None)
    return "ability" if kind == "ability" else "card"


#: One `card_details` entry: a full `CardView`, or a `DecisionAbilityView`
#: for an id that names an ability rather than a card. `CardView` carries no
#: `kind` field of its own (unlike `StackSpellView`/`StackAbilityView`, which
#: exist to be told apart on the stack), so the discriminator reads the
#: dict's `kind` key directly rather than a `Field(discriminator=...)` on a
#: shared attribute - see `_decision_detail_kind`.
DecisionDetail = Annotated[
    Annotated[CardView, Tag("card")] | Annotated[DecisionAbilityView, Tag("ability")],
    Discriminator(_decision_detail_kind),
]


class PendingDecisionView(BaseModel):
    """The question a paused command is waiting on (`decisions.PendingDecision
    .to_view`), or - for any viewer but the deciding player and the admin -
    `visibility.redact_pending_decision`'s `{player, kind, prompt}` shrink of
    it (CR 101.4a: a choice made in a hidden zone stays face down for
    everyone else). Every field past `prompt` is `| None` for that reason,
    not because the engine ever leaves them unset for the deciding player.

    Named `PendingDecisionView` rather than `PendingDecision`: that name is
    already the (non-pydantic) dataclass in `decisions.py` this view mirrors,
    and the two are not interchangeable - `decisions.PendingDecision` also
    knows how to build itself `from_engine`, which is no part of a response
    contract."""

    player: str
    kind: str
    prompt: str
    players: list[str] | None = None
    """`choose_players` only: the players to choose from."""
    quality: str | None = None
    """`choose_a_quality` only: what is being chosen ("color", "card_name",
    "creature_type", ...), when the asker says."""
    generation: int | None = None
    source: str | None = None
    source_card_id: str | None = None
    """The id of the object asking (`decisions.PendingDecision
    .source_card_id`): the card or token, or the card behind an ability on
    the stack. `None` for a question no object asks, and for a viewer who
    cannot see the zone that object is in (`visibility
    .redact_pending_decision`)."""
    amount: int | None = None
    cards: list[str] | None = None
    targets: list[TargetRef] | None = None
    target_maximum: int | None = None
    target_minimum: int | None = None
    affirmative_is_legal: bool | None = None
    options: list[str] | None = None
    moved_label: str | None = None
    kept_label: str | None = None
    card_labels: list[str] | None = None
    exact: bool | None = None
    default_cards: list[str] | None = None
    default_may: bool | None = None
    """`may` only (engine schema 41): what an unanswered question resolves
    to, in place of the engine-wide "take it" convention - `default_cards`'s
    own shape, one kind over (`decisions.PendingDecision.default_may`).
    `None` when the engine stamped no deviation, in which case silence takes
    the affirmative whenever `affirmative_is_legal` allows it. `Game.may`'s
    "you may shuffle" clause is the one caller that stamps `False`."""
    lethal_damage: list[int] | None = None
    """`assign_combat_damage` only (CR 702.19b): the damage each of `targets`
    still needs before it counts as assigned lethal damage, aligned with it
    positionally - 0 for the defending player or planeswalker itself. `None`
    for every other kind (`decisions.PendingDecision.lethal_damage`)."""
    trample: bool | None = None
    """`assign_combat_damage` only: whether the attacker has trample (CR
    702.19b), so damage may reach the defending player or planeswalker once
    every blocker has its own `lethal_damage`. `None` for every other kind."""
    mana_sources: list[str] | None = None
    """`pay_mana` only: the untapped permanents whose mana abilities the
    payer may activate while paying (CR 608.2g, CR 605.3a; engine PR #17,
    B6-08) - a subset of these is what `decide`'s own `mana_sources` names
    back. Empty for every other kind."""
    card_details: list[DecisionDetail] | None = None
    """Only for the deciding player - one entry per `cards` id, positionally
    aligned: the full `CardView` for an id `redact_view` can resolve against
    a zone (`visibility.redact_pending_decision`), or a `DecisionAbilityView`
    for one that names an ability instead - `ORDER_TRIGGERS`'s own batch
    (CR 603.3b), stamped directly by the engine since it sits in no zone a
    lookup can walk, or a `CHOOSE_TARGETS` aimed at an ability already on the
    stack (CR 115.2). An id that resolves to neither is skipped."""
    answer_field: str | None = None
    """Which single MCP tool parameter carries this kind's answer
    (`decisions.TOOL_FIELD_FOR_KIND`) - `accept` for a `may`, `card_ids` for
    a `choose_cards`, `choice` for a mode, `moved` for a scry."""
    answer_with: str | None = None
    """The call that answers this exact question, paste-ready, naming this
    decision's own `generation` (`decisions.PendingDecision.answer_with`).

    Emitted rather than derived because the mapping from `kind` to parameter
    disagrees with the engine-facing field name on twelve of the twenty-four
    kinds, and lived only in the MCP `decide` tool's own docstring before
    this - see `decisions.TOOL_FIELD_FOR_KIND`'s note for the table of
    divergences and the refusal it was costing."""


class CombatAttackView(BaseModel):
    attacker: str
    defender: str
    blockers: list[str]


class AttackStateView(BaseModel):
    """More about one attack of `CombatView.attacks`."""

    blocked: bool
    """CR 509.1h: stays true when every blocker has left combat."""
    defender_kind: Literal["player", "planeswalker", "battle"] | None = None
    """Absent when the defender is gone."""


class CombatView(BaseModel):
    attacks: list[CombatAttackView]
    attack_states: list[AttackStateView] | None = None
    """Aligned with `attacks`."""


class KnownLibraryCardView(BaseModel):
    """One library card a player knows, with where it sits right now
    (`serialize._known_cards_view`; CR 701.20d ends it on a reordering)."""

    index_from_top: int
    source: str | None = None
    """The name of what showed the card (`KnownCard.source`), when recorded."""
    card: CardView


class KnownCardsView(BaseModel):
    """What one player knows about hidden cards (`Game.known_to`): cards in
    another player's hand, library cards with their live position, and
    sideboard cards. The player's own hand and sideboard are never listed."""

    hand: list[CardView]
    library: list[KnownLibraryCardView]
    sideboard: list[CardView]


class ContentsCardView(_CardViewFields):
    """A card view with no `id` (`serialize._contents_view` never sets one) -
    a contents entry names no single object, because naming one would pin it
    to a place in an unordered zone."""


class ContentsEntryView(BaseModel):
    """One entry of `library_contents`/`sideboard_contents`: identical cards
    counted together, with no id and no position (CR 401.2)."""

    card: ContentsCardView
    count: int


class UndoRequest(BoardRead):
    """Take back a mana ability: the newest of `card_id`, or the newest of all."""

    player: str
    card_id: UUID | None = None
    reasoning: str | None = None


class CancelCastRequest(BoardRead):
    player: str
    reasoning: str | None = None


class UndoView(BaseModel):
    """What the reading seat can take back now. `player` is whose it is, and
    the one to name in the request (CR 723.5)."""

    player: str
    permanents: list[str]
    cancel: bool


class GameStateView(BaseModel):
    """The full board (`serialize.state_view`), as a viewer may see it after
    `visibility.redact_view` - see this section's own module-level note for
    why so much of this is `| None`. `libraries`/`sideboards` are the two
    fields redaction removes outright rather than merely emptying (CR 401.2:
    nobody may look at a library, not even their own); `you` is the one field
    `redact_view` *adds* that `state_view` itself never sets."""

    game_id: str
    pending_decision: PendingDecisionView | None = None
    turn_number: int | None = None
    turns_taken: int | None = None
    """S1: counts every turn, extra ones (CR 500.7) included - unlike
    `turn_number`, which counts rounds of the table and does not move for an
    extra turn. The play-script already-ran filter keys on this instead."""
    step: str
    first_strike_damage_step: bool = False
    """Whether `step == "combat_damage"` names CR 510.4's first-strike
    occurrence rather than the second (or only) one - `Game.
    is_first_strike_damage_step`'s own read (CR 510.4/506.1: "a second combat
    damage step" is still `Step.COMBAT_DAMAGE`, never a step of its own, so
    this flag is what tells the two occurrences apart). `False` in every
    other step, and in a combat with no first or double striker. The api's
    own `serialize.step_position`/`seatkit.step_position` name this
    occurrence `"first_strike_damage"` wherever it compares, ranks, stamps or
    records the current step - `PUT .../step` refuses that name outright,
    since it is an occurrence of `combat_damage`, not a step to move to."""
    phase: str | None = None
    pregame: PregameView | None = None
    active_player: str | None = None
    priority_holder: str | None = None
    player_control: dict[str, str] | None = None
    """Controlled player -> the player making their decisions this turn
    (CR 723.5); `{}` when nobody is controlled. Public: the effect that set it
    up is. Optional only so a snapshot recorded before it existed still
    reads."""
    players: list[PlayerView]
    battlefield: list[CardView]
    stack: list[StackEntry]
    exile: list[CardView]
    exile_pile: list[CardView]
    play_permissions: dict[str, list[PlayPermissionView]]
    command: list[CardView]
    hands: dict[str, list[CardView]]
    graveyards: dict[str, list[CardView]]
    libraries: dict[str, list[CardView]] | None = None
    sideboards: dict[str, list[CardView]] | None = None
    known_cards: dict[str, KnownCardsView] | None = None
    """Keyed by the player who knows. `visibility.redact_view` keeps only the
    viewer's own entry (the admin sees all, a viewer who is nobody gets
    `{}`)."""
    hand_known_to_opponents: dict[str, list[str]] | None = None
    """Per player, the ids of its hand cards another player knows. Only the
    hand's owner (and, CR 723.4, its controller) is told. Absent when none."""
    library_contents: dict[str, list[ContentsEntryView]] | None = None
    """Only with `?include=contents`: each player's own library as an
    unordered multiset, cut to the viewer's own entry by redaction."""
    sideboard_contents: dict[str, list[ContentsEntryView]] | None = None
    """Only with `?include=contents`: the sideboard, shaped like
    `library_contents`."""
    decklists: dict[str, str] | None = None
    """Only with `?include=decklist`: the decklist text the game was booted
    from, cut to the viewer's own entry by redaction."""
    phased_out: list[CardView] | None = None
    """Phased-out permanents (CR 702.26); absent when there are none."""
    marks: GameMarksView | None = None
    """Designations of the game itself; absent when there are none."""
    winner: str | None = None
    drawn: bool
    last_event: int | None = None
    """Only with `?include=events`: the number of the newest event (`events_api`) this
    board is known to hold; the page streams from it (`?after=`)."""
    losers: list[str]
    conceded: list[str]
    combat: CombatView
    undo: dict[str, UndoView] | None = None
    you: str | None = None
    """Not set by `serialize.state_view` - `visibility.redact_view` stamps
    this onto the view for any non-`None` viewer, after every other field is
    already settled."""
    deciding_for: list[str] | None = None
    """Set beside `you` by `visibility.redact_view`: every other player whose
    decisions `you` is making right now (CR 723.5). A priority held by, or a
    decision addressed to, any of them is `you`'s to act on; `[]` otherwise."""


class PlayableResponse(BaseModel):
    """`GET .../playable` (`playable.get_playable`)."""

    last_seq: int
    playable: dict[str, list[str]]
    """Card id to the kinds of legal-actions row it has and can be paid for."""


class GameEventView(BaseModel):
    """One line of `GET .../events` (`events_api`). The other keys depend on `type`
    (`events._diff`)."""

    model_config = ConfigDict(extra="allow")

    number: int
    ledger: int | None
    type: str


class NewGameResponse(GameStateView):
    """`POST /api/games`'s own response - the full, unredacted state view
    (the creator gets every seat's uid and the admin key in one call, so a
    filtered view would hide nothing a redaction step is for) plus the seat
    credentials themselves."""

    seat_uids: dict[str, str]
    admin_key: str


class AddedCardInfo(BaseModel):
    card_id: str
    name: str
    modern_status: str
    warning: str | None = None


class PutCardResponse(GameStateView):
    added: AddedCardInfo


class PatchCardResponse(GameStateView):
    patched: str


class SetStepResponse(GameStateView):
    """`PUT .../step`'s response - the harness teleport, always just the
    board: it moves the raw turn marker (`engine_api.set_step`,
    `Game.advance_to`) rather than running `Game.advance`'s own
    beginning-of-step turn-based actions and triggers, so there is nothing
    beyond `GameStateView` for it to carry."""


class ActionOutcome(BaseModel):
    """The response shape of every action-mutating route
    (`app._respond`/`app.audit_outcome`) - `engine_api.Outcome.body()` plus
    the audit log's own `log_seq`.

    `allowed` is `None` exactly when the action paused on an unanswered
    decision (`paused=True`, `pending_decision` set) rather than completing
    or being refused outright. Fields beyond the five declared here are
    action-specific (`Outcome.detail` - e.g. `cost`, `tapped`, `spell_id`,
    `ability_id`, `card_id`, `attackers`, `mana_ability`, `ability`) and are
    deliberately **not** enumerated as named fields: `engine_api.Outcome
    .detail` is untyped by design - each of its call sites across
    `engine_api.py` builds a different key set for a different action, and
    naming them all here would either claim a field a given route's response
    never actually carries, or force one implausibly wide union. This model
    instead declares the fields every mutating route's response shares and
    lets the rest through as additional, unnamed properties
    (`extra="allow"`) - the same honesty `serialize.state_view`'s own
    dynamically-keyed fields get, extended to this genuinely per-action
    shape. A consumer that needs one action's exact detail keys should pin
    against that route's own example response, not against this component.

    `notices` is the one `Outcome.detail` key declared here rather than left
    to `extra="allow"`: unlike `cost`/`tapped`/`spell_id`/..., it is not
    per-action - `commands.run_command` files it onto every command kind's
    outcome generically (`commands._attach_notices`), so every route this
    model serves can carry one. Each entry is one of `Game`'s 19 fail-closed
    notice records (`{"kind": ..., **notice.model_dump(mode="json")}`, plus
    this api's own `zone`/`controller` bookkeeping - see
    `commands._new_notices`), already redacted for this response's own
    viewer (`app.audit_outcome`) - not the engine's raw list.
    """

    model_config = ConfigDict(extra="allow")

    allowed: bool | None
    reason: str | None = None
    paused: bool = False
    pending_decision: PendingDecisionView | None = None
    notices: list[dict[str, Any]] = Field(default_factory=list)
    log_seq: int | None = None


class MoveCardSuccessResponse(GameStateView):
    """`move_card`'s response when the move was allowed:
    `{**state_view(...), **outcome.body()}` plus `log_seq`. When the move was
    refused, `move_card` returns bare `ActionOutcome` instead - no state at
    all - so the route's real response type is
    `ActionOutcome | MoveCardSuccessResponse`, not this model alone."""

    model_config = ConfigDict(extra="allow")

    allowed: bool
    reason: str | None = None
    log_seq: int | None = None


class HealthResponse(BaseModel):
    status: str
    protocol_version: str
    build_id: str | None = None


class SeatResponse(BaseModel):
    player: str


class MintSeatRequest(RequestModel):
    """2b's T8, the seat back door's mint half. `player` must already be
    registered on the game (`Game.players`) - this mints a fresh credential
    for an existing seat, it does not add a player to the game."""

    player: str = Field(min_length=1)


class MintSeatResponse(BaseModel):
    uid: str
    player: str


class SeatLookupResponse(BaseModel):
    """2b's T8, the seat back door's lookup half: `GET /api/seats/{uid}`
    resolves a uid to its game with no game id known in advance - the
    capability `store.seat_uids` gave an in-process caller for free and no
    out-of-process one (a test, or a shared mcp server, M2) can reach."""

    game_id: str
    player: str
    role: Literal["seat", "advisor"] = "seat"
    """What kind of credential this uid is: a seat that plays `player`, or an
    advisor that reads `player`'s view and may not act (`repository.Advisor`,
    enforced by `game_access.py`). Defaulted to `"seat"` so a caller written
    before advisors existed reads exactly what it always read; a client that
    holds uids without a game pin - one mcp process serving several games -
    needs it to know which of the two it is driving."""


class GameSummary(BaseModel):
    game_id: str
    players: list[str]
    step: str | None = None
    unloadable: str | None = None
    """Set only when this game's row exists but this build cannot decode the
    snapshot in it - the decoder's own message, verbatim
    (`repository.GameUnloadable.reason`), which for the case this field
    exists for is the engine's `SchemaVersionMismatch` after
    `Game.CURRENT_SCHEMA_VERSION` moved past what the row was written at.
    `None` for every game that loaded normally.

    Such a game is *listed*, not omitted: a game somebody played must not
    read as a game that vanished. `players` still comes back (from the
    seats/decklists columns, which need no decoding); `step`, which can only
    come from the board, is `None`. Opening the game directly answers 409
    with this same text."""


class ListGamesResponse(BaseModel):
    games: list[GameSummary]


class GameSummaryScalars(BaseModel):
    """One game's row from `GET /api/games/summary` (2b's T8, map's S2) -
    exactly the scalars a lobby list needs and nothing a full `state_view`
    would cost to build: no card views, no Scryfall images, one bulk call
    for every id a poll asks about instead of one `state_view` per game."""

    game_id: str
    is_over: bool
    turn_number: int | None = None
    active_player: str | None = None
    phase: str | None = None
    seat_count: int
    unloadable: str | None = None
    """`GameSummary.unloadable` on this row shape - see there. On such a row
    every scalar that could only be read off the board is at its "unknown"
    value: `turn_number`, `active_player` and `phase` are `None`, and
    `is_over` is `False`, since a board this build cannot read is a board on
    which CR 104.1 cannot be judged and must not be guessed at."""


class GameSummariesResponse(BaseModel):
    summaries: list[GameSummaryScalars]


class GameLogResponse(BaseModel):
    """`GET .../log`'s response. `log` entries are left as `dict[str, Any]`
    deliberately: `audit.entries`' `detail` payload is exactly as
    per-action-shaped as `ActionOutcome`'s own extra fields (T10's
    `audit.record(**keys)` writes whatever the calling route passed), and a
    log entry additionally carries an optional full board `snapshot`
    (`serialize.snapshot`) - modelling either faithfully is a second task's
    worth of work this one does not need, since neither is one of the four
    components T1 requires by name (the request models, `PendingDecision`,
    the state view, the outcome shape)."""

    log: list[dict[str, Any]]
    last_seq: int
    omitted: int | None = None


class HypotheticalFactsResponse(BaseModel):
    """`GET .../playscripts/hypothetical-facts`'s response
    (`hypothetical_facts.build_hypothetical_facts`) - O4/O7's engine-computed
    per-card facts, keyed by card id (a string: JSON has no UUID keys).
    `cards[id]` is `{"enters"?: str, "unlocks"?: bool,
    "unlocks_by_search"?: bool, "unlocks_by_basic_search"?: bool,
    "payable_any"?: str, "unlocks_next"?: bool}` - only the facts that card
    actually has, the same shape `selectors.Hypo` reads. The last two
    (T5) reach the response only when the request named `?horizon=next_turn`
    (T4, `app.get_hypothetical_facts`); with no horizon, this is byte for
    byte what it always was. `notices` is every notice the engine
    raised while working any of them out (an unread enters-tapped line, a
    lethal optional payment, an unresolved trigger); it is not tied to one
    card, since `selectors.matches` already applies the "any notice fails
    `unlocks` closed" rule per pair before this response is built - it is
    here for a caller that wants to see why."""

    cards: dict[str, dict[str, Any]]
    notices: list[str] = Field(default_factory=list)


class ReviewEntry(BaseModel):
    """One ledger row as a declaration's pairing carries it - no `snapshot`,
    which lives once in `GameReviewResponse.entries` (see `review.py`)."""

    seq: int
    ts: str | None = None
    turn: int | None = None
    step: str | None = None
    phase: str | None = None
    action: str
    player: str | None = None
    """Whose row this is - lifted out of `detail` for readability, and still
    in `detail` too."""
    reasoning: str | None = None
    detail: dict[str, Any] = Field(default_factory=dict)
    """The action's own per-route keys - as per-action-shaped as
    `GameLogResponse.log`'s, and left `dict[str, Any]` for the same reason."""


class ReviewDeclaration(BaseModel):
    """One `plan_declared` row, paired with what happened next.

    Nothing on this model grades the prediction - no score, no hit flag, no
    verdict. See `review.py` for why the raw pairing is the thing a sceptic
    cannot argue with.
    """

    seq: int
    ts: str | None = None
    turn: int | None = None
    turns_taken: int | None = None
    step: str | None = None
    phase: str | None = None
    player: str | None = None
    board_read: str | None = None
    my_role: str | None = None
    plan: str | None = None
    prediction: OpponentPrediction | None = None
    did: list[ReviewEntry] = Field(default_factory=list)
    """What the declaring seat actually did, its own reasoning beside each."""
    opponent_did: list[ReviewEntry] = Field(default_factory=list)
    """What the opponent actually did in the same window."""


class ReviewAdvice(BaseModel):
    """One `audit.ADVICE_ACTION` row - the mtg-buddy advisor's own proposal
    to a human seat - paired with whether it was approved and what the seat
    did about it (`review.py`'s `_advice`).

    A stream of its own, beside `declarations` rather than folded into it: a
    declaration's window runs from one `plan_declared` row to the next *by
    any seat*; an advice row is per-decision-point and would fragment that
    window if it were treated as a second kind of marker. It is not - see
    `_advice`'s own docstring.

    Nothing here grades the advice either, for the same reason
    `ReviewDeclaration` grades no prediction: whether it was *good* is a
    judgement, not an outcome. What is reported is one of four things:
    approved and followed; approved, attempted, and refused by the engine
    (`did` is `None` - a refusal is a failed attempt, never the outcome -
    but `refused` carries the row and the engine's own verbatim reason, so
    nothing is lost); never approved and the seat did something else (`did`
    is that row); or never approved and the seat did nothing before the next
    piece of advice (`did` is `None`, `refused` is empty).

    `approved` and `followed` are independent, and the pair a reader is most
    often after is `approved: true, followed: false` - the seat agreed to
    this and then did something else. That takes BOTH fields to see: `did`
    alone cannot say it, and `approved` alone cannot either.
    """

    seq: int
    ts: str | None = None
    turn: int | None = None
    step: str | None = None
    phase: str | None = None
    player: str | None = None
    summary: str | None = None
    """Server-derived from the proposal's request body - card names resolved
    from ids, targets, cost."""
    reasoning: str | None = None
    """The advisor's own stated reason for proposing this."""
    path: str | None = None
    """The route the proposal would have posted to."""
    body: dict[str, Any] | None = None
    """The proposed request body, verbatim."""
    based_on_seq: int | None = None
    """The ledger position the proposal was made against."""
    validated: bool | None = None
    """Whether the proposal could be checked with `dry_run` before ever
    reaching the human - `False` for a request shape with no `dry_run`
    support, and therefore not probed."""
    approved: bool = False
    approved_seq: int | None = None
    """The matching `advice_approved` row's own `seq` - paired by `seq`,
    never by comparing bodies, since a field like `mana_sources` legitimately
    differs between what was proposed and what the engine actually taps."""
    did: ReviewEntry | None = None
    """The first real move this seat made after the advice and before its
    own next piece of advice, excluding any row the engine refused. `None`
    covers two different situations distinguished only by `approved`: the
    approved attempt was refused, or nothing followed at all."""
    followed: bool = False
    """Whether `did` actually matches the proposal - same action kind for
    `path`, and the same card where `body` names one. Independent of
    `approved`: a human can do exactly what was proposed without ever
    approving it, and can approve a proposal and then do something else.
    Rendered as its own line above the `did` frame, because without it the two approved outcomes
    are the same page."""
    refused: list[ReviewEntry] = Field(default_factory=list)
    """Every row by this seat, in the same window, that the engine refused -
    carrying its verbatim `reason` inside each row's own `detail`, exactly as
    `GET .../log` shows it. `did` never covers this: a refusal is a failed
    attempt, not "what happened", but the reason it failed is not thrown
    away either - "you approved this and the engine refused it because X" is
    the single most instructive line this page can show. Ordinarily zero or
    one row; not assumed to be at most one, since nothing stops a seat
    retrying a refused attempt more than once."""


class AiReviewFailure(BaseModel):
    """One `audit.AI_REVIEW_FAILED_ACTION` row, flattened - `review.py`'s
    `_ai_review_failures`. `invoked` separates a reviewer that ran and
    failed from one that was never asked at all."""

    seq: int
    ts: str | None = None
    player: str | None = None
    stage: str | None = None
    reason: str | None = None
    invoked: bool | None = None


class ReviewDecision(BaseModel):
    """One committing row of one seat's own ledger, converted to the
    play-script DSL (DR2, `playscripts.decision_dsl.decision_rows`) - a cast,
    an activation, a land play, an answer to a pending decision, a combat
    declaration, a mulligan, an opening-hand action, a priority pass, or a
    script run it started.

    `dsl` is that decision written as a schema-valid `Play`, or `None` when
    the DSL vocabulary cannot say it at all - `unexpressible` then names why,
    and exactly one of the two fields is ever `None`. `board` is the compact,
    card-name-free board (`decision_dsl.compact_board`) built from this
    row's own recorded exact state (`GET .../review/frames/{seq}`'s own
    shape) - `None` for a row with no state recorded, never a board from
    another `seq`. `board_by_perspective` (the 2026-09-24 owner addon) is
    two such boards, one per player, each independently redacted through
    `visibility.redact_view` to what that player could actually see at this
    exact moment: `hand` is that player's own hand card names,
    `known_opponent_hand` is whatever of the opponent's hand this player was
    specifically shown or looked at by then (`known_cards`), and
    `known_library` is whatever specific library card - anyone's, including
    this player's own - this player had looked at or been shown by then
    (CR 701.20a/e, a scry or a look at the top of a library being the
    canonical case), in the order those cards sit. Never the opponent's
    hidden cards otherwise, and never a library's full *contents* or order
    for anyone, including its own owner - only the specific cards this
    player actually knows. `None` for the same rows `board` is `None` for."""

    seq: int
    turn: int | None = None
    step: str | None = None
    action: str
    dsl: dict[str, Any] | None = None
    reasoning: str | None = None
    board: dict[str, Any] | None = None
    board_by_perspective: dict[str, dict[str, Any]] | None = None
    unexpressible: str | None = None


class ReviewerPlayStats(BaseModel):
    """FD7 gap 4: the same `added`/`updated`/`reprioritized` classification
    `ReviewPlayStats` carries for a seat's own totals, over only the
    `plays_outcome` rows the post-game reviewer filed (`detail["role"] ==
    "reviewer"`) - `review.py`'s own `_REVIEWER_STATS_FIELDS`. Zero fields
    and empty id lists, never a missing key, when the reviewer filed
    nothing under this seat at all."""

    added: int = 0
    updated: int = 0
    reprioritized: int = 0
    added_ids: list[str] = Field(default_factory=list)
    updated_ids: list[str] = Field(default_factory=list)


class ReviewPlayStats(BaseModel):
    """One seat's per-game play-script statistics (DR2,
    `playscripts.stats.game_play_stats`): its registered corpus size, split
    move-bearing/advice-only; how many script offers it saw and what became
    of them (`used`/`denied`/`passed_over`, out of `offered`); and, across
    every `plays_outcome` row of this game, the distinct play ids its
    handovers admitted as `added`/`updated`/`reprioritized`."""

    plays_total: int = 0
    plays_move_bearing: int = 0
    plays_advice: int = 0
    offered: int = 0
    used: int = 0
    denied: int = 0
    passed_over: int = 0
    added: int = 0
    updated: int = 0
    reprioritized: int = 0
    added_ids: list[str] = Field(default_factory=list)
    updated_ids: list[str] = Field(default_factory=list)
    reviewer: ReviewerPlayStats = Field(default_factory=ReviewerPlayStats)
    """FD7 gap 4: this seat's own totals above already include whatever the
    reviewer admitted, whichever role filed it - this is the same admits,
    counted again on their own, so a reader can see how much of the totals
    the reviewer itself contributed without subtracting by hand."""
    manual_calls: int = 0
    """FD10 (c): this seat's own committing or refused rows that were not
    part of a play-script run (`playscripts.stats.game_play_stats`) - the
    complement of `script_actions`."""
    script_actions: int = 0
    """FD10 (c): this seat's own committing or refused rows that a
    `run_script` call drove, identified by `runtime`'s own reasoning suffix
    or `report._run_spans`' start/finish pairing."""
    adhoc_staged: int = 0
    """FD10 (c): `script_staged` rows this seat wrote this game
    (`records.stage_adhoc_script`) - a mid-game play written and staged
    without registering it into the seat's own corpus first."""
    adhoc_runs: int = 0
    """FD10 (c): `script_run` finish rows of one of this seat's own staged
    ids."""
    manual_chains: list[dict[str, Any]] = Field(default_factory=list)
    """FD10 (c): every run of `playscripts.stats.MANUAL_CHAIN_MIN` or more
    consecutive manual action rows this seat made, within one turn and step
    with no opponent action between - `{seqs, kinds, turn, step}` each,
    oldest first. A candidate the post-game review owes a generalized
    `repeat`/multi-move play, or a `plays no-change`."""


class ReviewDslCoverage(BaseModel):
    """FD7 gap 4: one decision kind's own DSL coverage for a game
    (`review.dsl_coverage`) - `count` decisions of this kind, `unexpressible`
    of them that could not become a play at all, and the distinct
    `unexpressible` reasons (`labels`) seen for it."""

    count: int = 0
    unexpressible: int = 0
    labels: list[str] = Field(default_factory=list)


class GameReviewResponse(BaseModel):
    """`GET /api/games/{game_id}/review` - post-game only, and never open."""

    game_id: str
    players: list[str]
    created_at: str | None = None
    ended_at: str | None = None
    """When the game was ended from the lobby or deleted, `None` for one that
    simply finished."""
    is_over: bool | None = None
    """`None` only on a `reconstructed` review with no `game_over` row: with
    no decodable board there is no `Game.is_over` to read, and the absence of
    a recorded ending establishes nothing. Never guessed - see
    `unestablished`."""
    winner: str | None = None
    drawn: bool | None = None
    ended_seq: int | None = None
    """The `game_over` row's own `seq`, `None` for a game that was ended
    before it finished."""
    reconstructed: bool = False
    """True when this review was rebuilt from the ledger because this build
    cannot decode the game's stored snapshot (`review.py`). Everything a
    reader sees is then a frame recorded when it happened, not a reading off
    a final state - which is the honest description of it, and the reason it
    is said in the payload rather than left to be inferred."""
    unloadable: str | None = None
    """On a `reconstructed` review, the engine's own refusal verbatim
    (`repository.GameUnloadable.reason`); `None` otherwise."""
    unestablished: list[str] = Field(default_factory=list)
    """The names of the fields above that this review could not establish at
    all, and which are therefore `None` rather than a value. Empty for every
    review built from a decodable final state."""
    declarations: list[ReviewDeclaration] = Field(default_factory=list)
    advice: list[ReviewAdvice] = Field(default_factory=list)
    """Every piece of advice the mtg-buddy advisor made to a seat in this
    game, paired with whether it was approved and what happened next - a
    stream of its own, beside `declarations` rather than folded into it. See
    `ReviewAdvice`."""
    ai_review_failures: list[AiReviewFailure] = Field(default_factory=list)
    """Every recorded reason this game has no AI review (T35). Empty when
    the review was produced, and empty for a game whose driver never got as
    far as trying - which is itself the distinction `invoked` draws inside
    each row. The rows are in `entries` too; this is the flattened read, so
    "why is there no review here?" is answered without walking the ledger."""
    entries: list[dict[str, Any]] = Field(default_factory=list)
    """The whole ledger, oldest first, each row carrying its own
    full-information `snapshot` - the frames a reviewer renders. Left
    `dict[str, Any]` exactly as `GameLogResponse.log` is, and for the same
    reason."""
    exact_frames: list[int] = Field(default_factory=list)
    """R2: the ascending `seq`s of `entries` above that also have an exact
    engine state recorded (`GET .../review/frames/{seq}` can serve one) -
    the intersection of every recorded `seq` with this review's own filtered
    ledger. Empty for a game played before R2 shipped and for a
    `reconstructed` review, since neither has anything recorded."""
    viewer: str | None = None
    """R2: the seat username the presented `uid`/`key` credential belongs
    to, or `None` when it is the admin key - the same distinction
    `visibility.redact_view`'s own `you` field draws on a live board, handed
    back here so a client can tell which seat's perspective a frame's `you`
    should read as."""
    decisions: dict[str, list[ReviewDecision]] = Field(default_factory=dict)
    """DR2: every seat's own committing rows, DSL-converted, keyed by seat -
    present only for a seat `viewer` may see: both for the admin key,
    `viewer`'s own only for a seat uid, the same rule `visibility.
    hides_script_run` already applies to that seat's script-run rows."""
    play_stats: dict[str, ReviewPlayStats] = Field(default_factory=dict)
    """DR2: one `ReviewPlayStats` per seat named in `decisions` - the same
    per-seat visibility rule, computed whether or not that seat's
    `decisions` list happens to be empty."""
    dsl_coverage: dict[str, ReviewDslCoverage] = Field(default_factory=dict)
    """FD7 gap 4 (`review.dsl_coverage`): `{kind: {count, unexpressible,
    labels}}` across every seat's own `decisions` this `viewer` may see -
    empty for a game with none. FD5's ops endpoint calls the same function
    once per game to aggregate this across every game."""
    adhoc_scripts: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)
    """FD5 (7)/FD10 (a) (`review.adhoc_scripts_by_seat`): every mid-game
    ad-hoc script one of this review's seats staged (`records.
    stage_adhoc_script`), keyed by seat and scoped to whichever seat
    `viewer` may see - each `{id, staged_at, turn, step, play, reasoning,
    warnings, runs}`, `runs` the `script_run` finish rows the ledger
    recorded of it. Left `dict[str, Any]` per entry, like `entries`, for the
    same reason."""


class OpsGameDslCoverage(BaseModel):
    """One game's own DSL coverage and handover/reviewer admit counts, as
    `GET /api/ops/dsl-coverage` (FD5 (6)) reports it per game."""

    game_id: str
    created_at: str | None = None
    dsl_coverage: dict[str, ReviewDslCoverage] = Field(default_factory=dict)
    handover_admits: dict[str, int] = Field(default_factory=dict)
    """`{added, updated, reprioritized}`, summed across every seat's own
    `ReviewPlayStats` for this game - every handover admit, whichever role
    filed it."""
    reviewer_admits: dict[str, int] = Field(default_factory=dict)
    """Same three keys, summed across every seat's own `ReviewPlayStats.
    reviewer` instead - the subset of `handover_admits` the post-game
    reviewer itself filed."""


class OpsDslCoverageResponse(BaseModel):
    """`GET /api/ops/dsl-coverage` (FD5 (6)): per-game and aggregated DSL
    coverage across every game since `since`, using FD7's `review.
    dsl_coverage` - what makes prod coverage measurable without a per-game
    admin key. Behind `records.authorized_ops_caller`'s own env-configured
    `OPS_TOKEN`."""

    since: str | None = None
    games: list[OpsGameDslCoverage] = Field(default_factory=list)
    aggregated: dict[str, ReviewDslCoverage] = Field(default_factory=dict)
    """The same `{kind: {count, unexpressible, labels}}` shape as one game's
    own `dsl_coverage`, folded across every game in `games`."""
    handover_admits: dict[str, int] = Field(default_factory=dict)
    reviewer_admits: dict[str, int] = Field(default_factory=dict)


class DeleteGameResponse(BaseModel):
    deleted: str


class CardNamesResponse(BaseModel):
    suggestions: list[str]


class CardLookupResponse(BaseModel):
    """`GET /api/cards`/`GET /api/cards/{name}` (`scryfall.lookup_card`)."""

    requested: str
    name: str | None = None
    scryfall_id: str | None = None
    images: dict[str, str] = Field(default_factory=dict)
    modern_status: str
    modern_legal: bool
    ok: bool
    error: str | None = None
    card: Card | None = None
    """Only when `ok` - the raw fetch validated against the engine's own
    `Card` model, reused directly rather than re-declared here."""


class TapCardResponse(BaseModel):
    """`POST .../cards/{card_id}/tap` - `audit_outcome` only, no state view
    merged in. `tapped` is present only on the success outcome
    (`engine_api.Outcome(True, detail={"tapped": ...})`); the refusal branch
    (`engine_api.refused(exc)`) carries no detail at all."""

    allowed: bool
    reason: str | None = None
    tapped: bool | None = None
    log_seq: int | None = None


class AdvanceResponse(GameStateView):
    """`POST .../advance`'s paused-or-completed response - always the full
    state view. The one branch with none at all (the engine's own refusal,
    caught before `_run_command` ever attempted anything) is bare
    `ActionOutcome` instead, so the route's real response type is
    `ActionOutcome | AdvanceResponse`."""

    allowed: bool | None = None
    paused: bool = False
    advanced_to: str | None = None
    notices: list[dict[str, Any]] = Field(default_factory=list)
    """`commands.run_command`'s notices for this `advance` (see
    `ActionOutcome.notices`'s own docstring) - absent whenever there is
    nothing to report: always on the paused branch (`commands.
    _attach_notices` never runs against a `PAUSED` `RunResult`), and on a
    completed one too when nothing failed closed."""
    log_seq: int | None = None


class StateBasedActionsResponse(GameStateView):
    """`POST .../state-based-actions` - always the full state view, both
    paused and completed."""

    allowed: bool | None = None
    paused: bool = False
    destroyed: list[str] | None = None
    changed: list[str] | None = None
    notices: list[dict[str, Any]] = Field(default_factory=list)
    """See `ActionOutcome.notices`."""
    log_seq: int | None = None


class ResolveTopResponse(GameStateView):
    """`POST .../resolve-top` - always the full state view. `reason` is set
    (with `resolved: None`) when `engine_api.resolve_top` itself refused
    (no legal object to resolve), which is still a `RunStatus.COMPLETED`
    result, not a paused or a raised one."""

    resolved: str | None = None
    zone: str | None = None
    reason: str | None = None
    changed: bool | None = None
    """Whether resolving actually changed anything observable - `None` only
    when nothing was there to resolve (`resolved` is also `None` then). See
    `commands._resolution_state`; the same marker `pass_priority`'s own
    `resolve_top` outcome carries."""
    allowed: bool | None = None
    paused: bool = False
    notices: list[dict[str, Any]] = Field(default_factory=list)
    """See `ActionOutcome.notices`."""
    log_seq: int | None = None


class PregameSettleResponse(GameStateView):
    """`POST .../pregame/settle` - always the full state view, both paused
    and completed (admin-only, T7b)."""

    allowed: bool | None = None
    paused: bool = False
    log_seq: int | None = None


class ConcedeResponse(BaseModel):
    """`POST .../actions/concede` - its own shape (CR 104.3a: nothing can
    refuse a concession, so this never carries `reason`), not
    `_respond`/`ActionOutcome`."""

    allowed: bool | None = None
    paused: bool = False
    pending_decision: PendingDecisionView | None = None
    winner: str | None = None
    log_seq: int | None = None


class PassPriorityResponse(BaseModel):
    """`POST .../actions/pass-priority`'s own shape - never merges the state
    view (unlike `advance`, which moves the turn marker, passing priority
    only ever resolves the stack's top or ends the step)."""

    allowed: bool | None = None
    reason: str | None = None
    paused: bool = False
    pending_decision: PendingDecisionView | None = None
    outcome: str | None = None
    """`magic_cards_model.machines.priority.PriorityOutcome`'s value -
    `"resolve_top"` or `"end_step"`."""
    settled_through: list[str] | None = None
    notices: list[dict[str, Any]] = Field(default_factory=list)
    """See `ActionOutcome.notices`."""
    log_seq: int | None = None


class DecideResponse(BaseModel):
    """`POST .../decide` - its own `accepted`/`reason` shape, not
    `allowed`/`ActionOutcome`: `decide` answers a standing question rather
    than attempting a new action, so "was this answer accepted" is the
    question, not "was this allowed"."""

    accepted: bool
    reason: str | None = None
    paused: bool = False
    pending_decision: PendingDecisionView | None = None
    notices: list[dict[str, Any]] = Field(default_factory=list)
    """See `ActionOutcome.notices`. Only ever set on a `COMPLETED` answer:
    an answer that itself pauses on the next question carries none yet, the
    same way `commands._attach_notices` never runs against a `PAUSED`
    `RunResult`. Engine 41's `MAY.default_may` is what makes this reachable
    at all - before it, a `may` this route answers never raised a notice of
    its own resolving, because nothing that could pause mid-resolution and
    then complete inside `decide` yet did."""
    log_seq: int | None = None


class DecideForcedRequest(RequestModel):
    """`POST .../decide-forced`'s body - a nudge naming the standing
    question, nothing else: `forced_decisions` reads the answer straight off
    the engine's own enumeration, so there is no answer for the caller to
    propose and no `reasoning` to carry (the route writes its own, prefixed
    `forced_decisions.AUTO_REASONING_PREFIX`)."""

    player: str
    """Must be the pending decision's own player - matching `DecideRequest.player`."""
    generation: int
    """`pending_decision.generation`, echoed back - matching `DecideRequest.
    generation`, but required rather than optional: a caller that does not
    know which question it is nudging has nothing safe to nudge."""


class AutoAnsweredView(BaseModel):
    """One decision `decide-forced` answered on the caller's behalf - the
    same shape `forced_decisions.auto_answer_forced`'s own entries carry,
    minus the bookkeeping (`outcome`/`refused`) that only applies to a run of
    several in a row, since this route only ever answers one."""

    kind: str
    answer: dict[str, Any]
    """The `DecideRequest` fields this route filled in and posted - `player`/
    `generation` left out, since the caller already knows both."""
    why: str
    """`forced_decisions.forced_reason`'s own words for why this was the
    only legal answer - the same text folded into the ledger's `reasoning`."""


class DecideForcedResponse(BaseModel):
    """`POST .../decide-forced` - `DecideResponse`'s own fields (all
    optional here: the not-forced case sends none of them, just `forced:
    false`) plus `forced` and, only once something was actually answered,
    `auto_answered`."""

    forced: bool
    reason: str | None = None
    """Set on a `forced: false` answer that is not simply "no, there were
    two or more legal answers" - a stale `generation`, no pending decision
    addressed to this player, or an auth refusal (`DecideRequest`'s own auth
    conventions - see `decide_forced`'s docstring)."""
    accepted: bool | None = None
    paused: bool = False
    pending_decision: PendingDecisionView | None = None
    notices: list[dict[str, Any]] = Field(default_factory=list)
    log_seq: int | None = None
    auto_answered: AutoAnsweredView | None = None


#: The largest `PUT /api/me/preferences` body this api will store, in bytes
#: of its `preferences` value serialised as JSON - generous for the UI's own
#: speed-mode stop settings (a handful of booleans/strings), tight enough
#: that this table never becomes a place to park a whole game's worth of
#: state. Measured on the JSON encoding, not the Python object, so it is the
#: same number a client can check against its own `JSON.stringify(...).
#: length` before sending.
USER_PREFERENCES_MAX_BYTES = 16 * 1024


def _sized_preferences(value: dict[str, Any]) -> dict[str, Any]:
    """Refuse a `preferences` body over `USER_PREFERENCES_MAX_BYTES`, typed
    and saying what to do about it - matching `_short_rationale`'s own
    shape."""
    size = len(json.dumps(value).encode("utf-8"))
    if size > USER_PREFERENCES_MAX_BYTES:
        raise PydanticCustomError(
            "preferences_too_large",
            "preferences are {size} bytes and this endpoint is capped at {max_bytes}: "
            "store only what genuinely needs to follow this user across devices, and keep "
            "the rest in localStorage",
            {"size": size, "max_bytes": USER_PREFERENCES_MAX_BYTES},
        )
    return value


class UserPreferencesIn(RequestModel):
    """`PUT /api/me/preferences`'s body - an opaque JSON object stored
    wholesale (replacing whatever was there, never merged) and handed back
    verbatim by `GET`. Never interpreted here: the UI's own speed-mode
    stop-setting opt-outs are this route's business to store, never to
    understand - a new setting needs no change on this side at all."""

    preferences: Annotated[dict[str, Any], AfterValidator(_sized_preferences)]


class UserPreferencesResponse(BaseModel):
    """`GET`/`PUT /api/me/preferences` - `preferences` defaults to `{}` for a
    user who has never called `PUT`, so the UI never has to special-case a
    first read; `updated_at` is `None` for that same case and a UTC ISO 8601
    stamp otherwise."""

    preferences: dict[str, Any] = Field(default_factory=dict)
    updated_at: str | None = None


class ReportProblemResponse(BaseModel):
    recorded: bool


class MulliganResponse(BaseModel):
    """`POST .../pregame/mulligan` (`opening.declare_mulligan`)."""

    declared: bool
    step: str
    pregame: PregameView | None = None
    settled_through: list[str] | None = None


class OpeningHandActionResponse(BaseModel):
    """`POST .../pregame/opening-hand/action` (`opening.take_opening_hand_action`)."""

    taken: str
    step: str
    pregame: PregameView | None = None


class OpeningHandFinishResponse(BaseModel):
    """`POST .../pregame/opening-hand/finish` (`opening.finish_opening_hand_actions`,
    settled through any priorityless step by `app._settled`)."""

    step: str
    pregame: PregameView | None = None
    settled_through: list[str] | None = None
    already_passed: bool | None = None
    """True when this seat is a human seat whose CR 103.6 window offered
    nothing and had already been passed for it (`opening._pass_forced_human_
    windows`): this Done is that same move, answered rather than refused."""


class TargetSlotCandidates(BaseModel):
    """The legal candidates for ONE of an announcement's targeting
    requirements (`affordances.target_candidates`), by that requirement's own
    index into `Action.target_slots` - so `slot` says which phrase these
    answer, and the phrase itself is not repeated here.

    `count` is the true total whatever the caps did to `candidates`: a seat
    weighing a sweeper needs the number even when it does not need the names,
    and a list that quietly shrank while its count shrank with it would be a
    list that lies. `truncated` and the absence of `candidates` are the two
    ways it can shrink - the per-slot cap (`affordances.CANDIDATE_SLOT_CAP`)
    and the whole answer's candidate budget (`mcp.MAX_CANDIDATE_BYTES`).
    """

    slot: int
    count: int
    candidates: list[str] | None = None
    """`"<uuid> <name> (<zone>, <controller>)"`, or `"<player> (player)"`.
    Strings rather than objects on purpose - see `affordances.candidate_line`
    for the byte measurement that decided it. Absent (never empty) when the
    answer's candidate budget was spent before this entry."""
    truncated: int | None = None
    """How many legal candidates this slot has beyond the ones listed.
    Absent, never `0`, when the list is complete."""


class ActionTargets(BaseModel):
    """What one action may legally name, per requirement slot.

    `understood: false` carries NO slots and a `note` saying why, which is
    `affordances.candidates`' existing contract kept intact: an empty
    candidate list would read as "nothing on this board is legal", a
    different and false statement, and the page
    already branches on exactly that difference.
    """

    understood: bool
    slots: list[TargetSlotCandidates] | None = None
    more_with: str | None = None
    """Where the rest of the candidates are, present only when something was
    cut."""
    note: str | None = None
    """Why there are no candidates, present only when `understood` is false."""


class OptionalCostView(BaseModel):
    """One optional additional cost a cast row's card offers (CR 118.8) -
    `action_rows.legal_action_rows`. Its `keyword` is what
    `CastRequest.optional_costs[].keyword` takes back."""

    keyword: str | None = None
    """`None` only for an option `understood: false` names: a cost printed as
    an "As an additional cost to cast this spell, you may ..." sentence with
    no keyword on it, which there is nothing to hand back for."""
    rule: str
    cost: str | None = None
    """The cost as printed after the keyword (`{4}` for Burst Lightning's
    kicker), or `blight N`; `None` for gift, whose cost is choosing an
    opponent, and for harmonize, whose choice is the creature tapped."""
    repeatable: bool
    """Whether it may be paid more than once (multikicker, replicate) -
    `OptionalCostChoice.times`."""
    understood: bool = True
    """Whether this api can actually announce it. `False` is the loud case
    and the reason the entry is listed at all: the engine's own
    `Action.additional_cost_options` says the printing carries an optional
    cost it cannot charge, and a row that simply omitted it would read
    exactly like a card with no optional cost. Failing closed out loud, never
    a silent omission - `unaffordable_reason` says so in words."""
    affordable: str
    """`yes`/`no`/`unknown` for this row's cost with this one added, in the
    engine's own `Affordability` words."""
    unaffordable_reason: str | None = None


class ManualManaStepView(BaseModel):
    """One mana ability to activate by hand before a cast row is payable
    (`ActionRow.activate_first`) - `POST .../actions/activate` with these
    `card_id`/`ability_index` (and `color`, when present)."""

    card_id: str
    name: str
    ability_index: int
    cost: str | None = None
    adds: str
    """The mana this activation added on a copy of the board."""
    color: str | None = None


class UnreadableModeView(BaseModel):
    """One mode of a modal spell the engine cannot read into an effect -
    `action_rows.legal_action_rows`, from the reading
    `effects.resolve_modal_spell` records a `ModeNotice` for."""

    mode_number: int
    """The mode's 1-based position on the card (CR 700.2), the number
    `CastRequest.modes` takes."""
    text: str
    notice: str


class XCostView(BaseModel):
    """What an X cast row is charged at one X its `cost` does not describe
    (`action_rows._Rows.with_charged_cost`)."""

    x: int
    cost: str | None = None
    mana_cost: str | None = None


class ActionRow(Action):
    """The engine's own `Action` as `GET .../legal-actions` serves it, plus
    what the api adds to a row (`action_rows.legal_action_rows`). Every field
    here is left off a row it does not apply to."""

    kind: ActionKind | Literal["equip", "level_up", "reconfigure"]
    """The engine's `ActionKind`, or one of the keyword activations a route
    of its own takes (`action_rows.keyword_route_kind`): `equip` (CR 702.6a,
    `POST .../actions/equip`), `level_up` (CR 702.87a, `POST .../actions/
    level-up`) and `reconfigure` (CR 702.151a, `POST .../actions/
    reconfigure`)."""

    unattach: bool | None = None
    """Set `true` on the `reconfigure` row that is CR 702.151a's unattach
    ability (posted with no `target`); left off the attach row."""

    acting_for: str | None = None
    """Set on a row that is another player's, offered to the player making
    their decisions this turn (CR 723.5, `app._rows_while_controlling`):
    `player` names them, and posting the row as it stands from the
    controller's uid takes the action for them."""

    optional_costs: list[OptionalCostView] | None = None
    """A cast row's optional costs - kicker and its siblings, entwine and
    escalate on a modal row, harmonize's creature tap on a harmonize row."""
    printed_produces: str | None = None
    """A mana row whose `produces` was resolved on this board (Urza's Tower
    making `{C}{C}{C}` beside Mine and Power-Plant) keeps the printed phrase
    here."""
    activate_first: list[ManualManaStepView] | None = None
    """A cast row the engine's auto-tap cannot pay, but which is payable once
    these mana abilities are activated by hand (CR 118.3c). Such a row reads
    `affordable: yes`; cast it after activating them, in order."""
    printed_cost: str | None = None
    """A cast row whose `cost` was changed by a cost increase, reduction or
    floor (CR 601.2f, 118.7) keeps the cost it would otherwise print here;
    `cost` is what the cast is charged. On an X row `cost` keeps the X - for
    every X not listed in `x_costs` - and when a reduction eats into the mana
    X adds, no one mana cost says that: `cost` then states the reduction in
    words (`{X}{R} less {1}`) and `mana_cost` is left off."""
    x_costs: list[XCostView] | None = None
    """An X cast row's charge at each X its `cost` does not describe, lowest
    first - a floor or a reduction reads the cost X has already left
    (CR 601.2f), so Walking Ballista under Trinisphere is `{3}` at X=0 and
    X=1 and `{X}{X}` from there on."""
    unreadable_modes: list[UnreadableModeView] | None = None
    """A modal cast row's modes the engine cannot read (CR 700.2a): chosen,
    each would resolve doing nothing, so a cast naming one is refused with
    the same `notice`."""
    improvise: list[str] | None = None
    """A cast row whose cost is payable once these untapped artifacts are
    tapped for improvise (CR 702.126a) and the rest is paid from mana. Such a
    row reads `affordable: yes`; pass these ids back as
    `CastRequest.improvise`."""


class ActionWithTargets(ActionRow):
    """The engine's own `Action`, plus the candidates the api enumerates for
    it (`app._attach_target_candidates`). A subclass rather than a re-shape:
    every field of `Action` is passed through untouched and by inheritance,
    so a field the engine adds arrives here without this file changing.

    `targets` is **required**, which is what makes this a distinguishable
    branch of `LegalActionsResponse.actions` rather than a replacement for
    `Action` - see there.
    """

    targets: ActionTargets


class LegalActionsResponse(BaseModel):
    """`GET .../legal-actions` (T11) - the engine's own `Action` model,
    reused as-is rather than re-shaped: `get_legal_actions` returns exactly
    `[action.model_dump(mode="json") for action in actions]`, and
    `records.LegalActionsBefore.actions` (surfaced redacted, per-viewer, as
    `LogEntry.legal_actions_before`) is the identical dump - now with the
    legal candidates for each targeting action folded in alongside.

    **Both names stay in `#/components/schemas`, and the union is why.**
    Typing this `list[ActionWithTargets]` alone read as an enrichment and was
    one: every `Action` field is still there, by inheritance. But FastAPI
    names a component only where a route references it, and the subclass was
    the only thing referenced - so the engine's `Action`, which downstream
    repos validate against **by name** (`tests/test_openapi_drift.py`'s own
    docstring), silently stopped being published at all. The union restores
    it without touching the wire, because it is also the truth about the
    answer: `candidates=false` (the default, and what the page asks for)
    answers plain engine `Action` rows, and `candidates=true` adds `targets`
    to the targeting ones - `_attach_target_candidates` sets that key or
    leaves it off, never sets it to null. `targets` being required on the
    subclass is what keeps the two branches apart: a row carrying candidates
    matches `ActionWithTargets` and only it, a row without matches `Action`
    and only it, so neither branch is decoration and a client can tell which
    it is holding by the one key that differs.
    """

    actions: list[ActionWithTargets | ActionRow | Action]
    """`ActionRow` is the same engine `Action` with the api's own additions
    (`optional_costs`, `printed_produces`, `activate_first`, `improvise`), each present only
    on a row it applies to - so a row carrying none of them is exactly an
    engine `Action`, and `Action` stays a published name."""

    not_now: list[BlockedCastView] = Field(default_factory=list)
    """F1: every cast CR 601.3 refuses right now on timing (CR 117.1a) or a
    CR 611.1 prohibition alone, for this same `player` and this same board -
    `machines.legal_actions.blocked_casts`'s own `BlockedCast` rows,
    `model_dump(mode="json")`-ed exactly like `actions`.

    **Never a row in `actions`, and never treated as legal by anything that
    reads this answer** - `seatkit.available_actions`'s `legal_actions_
    before`/auto-pass/"nothing legal" checks and the baseline seat's own
    choice all read `actions` alone. This is the *other* thing worth telling
    a seat: not "nothing to do", but "this would work later" - Ocelot Pride
    sitting in hand the whole game, uncastable only because the stack was
    never empty, is now visible as exactly that instead of indistinguishable
    from a hand with nothing playable in it. Empty while a decision is
    pending, the same way `blocked_casts` itself answers empty then - nothing
    but the decision's own answers is live."""

    last_seq: int = 0
    """The ledger position this enumeration was computed against
    (`audit.last_seq`) - the number a seat names back as
    `BoardRead.expected_seq` on whatever it decides to do about it.

    Here rather than in a second call, because a seat that has to *ask* for
    the position it just read at has already lost the thing worth naming: one
    more round trip is one more window for the board to move, and in a
    parallel gauntlet it is also one more read through the single `serve`
    process every game shares. This is the same number `GET .../log` answers
    as its own `last_seq` and the same one `seatkit.Seat.last_seq` carries
    from a `recent_log`; a seat driven by `api_client.SeatApiClient` has no
    log read in its loop at all (three calls, deliberately - see there), so
    without this it could name no board and every refusal it collected was
    unsplittable (`scripts/eval_report.py`'s `unknown` bucket).

    `0` for a game with no ledger, which is the same "name nothing" answer
    `require_current_board` already short-circuits on."""


class BlockedCastView(BaseModel):
    """One `LegalActionsResponse.not_now` row - the engine's own
    `models.action.BlockedCast`, `model_dump(mode="json")`-ed unchanged.
    `zone`/`spell_face` are plain strings on the wire (the engine's `Zone`
    enum and `str | None` respectively, already JSON-safe from that dump)."""

    card_id: str
    name: str
    zone: str
    spell_face: str | None = None
    reason: str
    rule: str


class CandidateView(BaseModel):
    """One object `affordances.candidates` found legal for at least one of
    an announcement's targeting requirements (`affordances._label` plus
    which requirement slots it fills)."""

    id: str
    kind: str
    name: str
    zone: str | None = None
    controller: str | None = None
    requirements: list[int]


class AlternativeCostView(BaseModel):
    """One CR 118.9 alternative cost this card could be cast under
    (`affordances.alternative_costs`), available or not."""

    index: int
    source: str
    rule: str
    source_name: str
    keyword: str | None = None
    description: str
    alternative_cost: str
    """The one value to send as `POST .../actions/cast`'s `alternative_cost`
    to announce this option - the same string its `legal-actions` row prints
    (the keyword, the printed phrase, or the granting card's name). The index,
    and the printed phrase in any case, punctuation or with its "you may" /
    "rather than pay this spell's mana cost" framing, are accepted too."""
    cost: str | None = None
    requires: int
    candidates: list[ObjectCostCandidateView] = Field(default_factory=list)
    """Which of the caster's cards could actually be named in
    `CastRequest.choosing` for this option, each carrying the `pays` kind of
    cost component it would answer ("exile", "sacrifice", "discard", "tap").

    `requires` says how many; this says which, and without it neither a UI's
    pitch tray nor an agent seat can tell a legal answer from a refusal:
    Solitude's evoke cost is "Exile a white card from your hand", and a hand
    of six with two white cards has four cards in it that will be refused.
    `object_costs` has published `candidates` for convoke, delve and crew from
    the start (`ObjectCostsView`); this is the same answer on the other half
    of the cost model."""
    available: bool
    unavailable: str | None = None


class ObjectCostCandidateView(BaseModel):
    """One object offered against a cost that is paid with objects rather
    than mana - convoke/delve/crew (`affordances.object_costs`'s `eligible()`)
    or an alternative cost's own `choosing`
    (`affordances.cost_candidates`). `CandidateView`'s shape
    minus `requirements` (this is a payment offer, not a targeting slot) plus
    an optional `power`, present only for a battlefield candidate, and an
    optional `pays`, present only on an alternative cost's candidates."""

    id: str
    kind: str
    name: str
    zone: str | None = None
    controller: str | None = None
    power: int | None = None
    pays: str | None = None
    """Which kind of cost component this card would answer - "exile",
    "sacrifice", "discard" or "tap" (`machines.cost.ComponentKind`). An
    alternative cost can carry more than one component ("sacrifice a creature
    and exile a card"), and a caller passing everything in one `choosing` list
    needs to know which of its cards covered which half."""


class ConvokeCostView(BaseModel):
    rule: str
    candidates: list[ObjectCostCandidateView]


class DelveCostView(BaseModel):
    rule: str
    candidates: list[ObjectCostCandidateView]


class ImproviseCostView(BaseModel):
    rule: str
    candidates: list[ObjectCostCandidateView]


class CrewCostView(BaseModel):
    rule: str
    number: int
    candidates: list[ObjectCostCandidateView]


class StationCostView(BaseModel):
    rule: str
    candidates: list[ObjectCostCandidateView]


class ObjectCostsView(BaseModel):
    """Which objects could be spent on this card's cost, and for what
    (`affordances.object_costs`) - only the keys that apply are ever
    present."""

    convoke: ConvokeCostView | None = None
    delve: DelveCostView | None = None
    improvise: ImproviseCostView | None = None
    crew: CrewCostView | None = None
    station: StationCostView | None = None


class MandatoryCostView(BaseModel):
    """One object-choosing part of a cost the announcement cannot skip
    (`mandatory_costs.mandatory_costs`)."""

    kind: str
    key: str | None = None
    """The request field that takes the chosen ids; ids of entries sharing a
    field are sent as one list, in entry order. `optional_costs` means
    `[{"keyword": "Blight", "choosing": [id]}]`. `None`: the request takes no
    ids, the engine asks a decision."""
    description: str
    minimum: int
    maximum: int
    count_is_x: bool = False
    """The count is the announced X; ask again with `x_value`."""
    candidates: list[ObjectCostCandidateView]
    choice_group: int | None = None
    """Entries with the same number are alternatives: pay one of them."""
    or_pay: str | None = None
    """What is paid instead when nothing is named for the group."""


class AffordancesResponse(TargetingProfileView):
    """`GET .../affordances/{card_id}` - `affordances.candidates`'s own
    `TargetingProfileView` fields plus its candidate list, and (for a cast,
    not an ability) the alternative costs and object-cost offers this card
    carries right now."""

    candidates: list[CandidateView]
    error: str | None = None
    """Set instead of a normal profile when building one itself failed
    (`affordances.candidates`'s `IndexError`/`ValueError` catch) - the
    profile fields are then `_no_targets()`'s empty defaults, `candidates`
    is `[]`, and this names why."""
    alternative_costs: list[AlternativeCostView] | None = None
    object_costs: ObjectCostsView | None = None
    mandatory_costs: list[MandatoryCostView] | None = None
    """Only for a caller who may act for `player`; absent when nothing is to
    be chosen."""
