"""One seat's proxy onto the API, and the "one call, one meaningful action"
flow both player-facing transports (`mcp.py`, `seat_cli.py`) build on.

`Seat`/`Seats` used to live in `mcp.py`, with `seat_cli.py` importing them
from there; they move here because both transports now also need the action
flow below, and putting it in the module that names the MCP tools would make
`seat_cli` import transport code to get non-transport logic. This project has
twice shipped two implementations of one rule that quietly drifted apart (a
duplicated mana parser, client-side visibility filtering that diverged from
the server); the fix both times was one shared module, which is what this is.

## The flow: `run_action`

CR 117.3c: "If a player has priority when they cast a spell, activate an
ability, or take a special action, that player receives priority afterward."
The engine already does this (`Game.retain_priority`, called from
`engine_api.cast_card`/`activate_ability`) - a player who acts is legally
entitled to act again before passing. Auto-passing right after one action is
therefore a **harness convenience layered on top of a correct rule**, not a
rule itself: two agents playing through a seat found it chatty and error-prone
to separately call an action, then `pass`, then `wait`, then re-fetch state, so
`run_action` folds those into one call. `hold_priority=True` is the escape
hatch back to the real rule - keep priority and decide what to do next, the
same as a human player would after casting a spell they mean to protect.
Recorded honestly in `magic-cards-model/docs/engine-coverage.md` rather than
left looking like a rule of its own.

The convenience is only ever right for an action that *uses the stack*, where
releasing is how the thing you just did gets to resolve. Two families of
action do not use the stack, and auto-passing after one of them costs the
seat the rest of its own phase for nothing:

- **special actions** (CR 116.1: "special actions are actions a player may
  take when they have priority that don't use the stack"), which CR 116.3
  answers directly - "if a player takes a special action, that player receives
  priority afterward". Both transports therefore default those tools to
  holding: `play_land` (CR 116.2a), `suspend` (CR 116.2f), `plot` (CR 116.2k),
  `foretell` (CR 116.2h). `cycle` holds with them, though cycling is *not* a
  special action - CR 702.29a makes it an ordinary activated ability, so its
  warrant is CR 117.3c rather than CR 116.3.
- **mana abilities** (CR 605.3b: an activated mana ability "doesn't go on the
  stack ... it resolves immediately after it is activated"). `activate` cannot
  default on that, since it is one tool for every ability and only the answer
  says which kind it was, so `run_action` holds on the outcome instead - see
  `added_mana`.

Answering a decision is not an action at all (CR 608.2d), and `decide` never
releases: `run_decision` answers, then only checks, and whoever the engine
gave priority to keeps it (CR 117.3c, CR 117.3b). The pass is the seat's own
choice (CR 117.3d), made with `pass`/`pass_until`.

## Wake conditions

A blocked call returns as soon as one of these holds, for this seat:

- the game is still in the pregame - CR 103.5's mulligan step or CR 103.6's
  opening-hand step, which a game booted from decklists rests in before
  CR 103.8's first turn. Nobody has priority there, so every other condition
  below is unreachable and a seat waiting for one would wait out its whole
  bound while the game waited on it;
- it has priority *and* the visible board changed since the call began (not
  merely "has priority" - that would also fire the instant this seat's own
  action hands priority right back with nothing new to react to);
- a pending decision (CR 608.2d for most kinds; a `choose_targets` decision is
  CR 603.3d/601.2c instead, `declare_attackers`/`declare_blockers` CR 508.1/
  509.1) is addressed to it;
- the game is over (a winner is set, or it is a draw);
- the step gives nobody priority (untap, cleanup) and this seat is the active
  player - the harness has no other way to make the turn proceed but calling
  `advance`.

## Why this cannot deadlock

`block_until_wake` polls `GET /api/games/{id}` - a read that takes no lock
beyond what that endpoint already takes internally, and releases it before
returning. It never holds `store.locked(game_id)` (`store.py`) across the
poll loop. `hold_priority=True` additionally guarantees the *action* path
never enters `block_until_wake` at all: the check happens before the loop is
ever reached, by construction, not by timing.

This used to be wrong in one more place, past the loop, in a shape specific
to the old blocking decision transport: every return path of `run_action`
called `available_actions(seat, state)` unconditionally, and *that* function
issued `POST .../actions/cast?dry_run=true` for every card in hand (and
`.../activate` for every ability) - each of which takes `store.locked
(game_id)` (`app.py`). When this seat woke because a decision was now
pending *for it*, that lock used to not be free: it was held by the
opponent's request, parked deep inside `Game.ask` waiting on this same seat
to answer through `POST .../decide`. Calling `available_actions` there
queued this call behind the very decision it was returning to let the seat
answer, for the full decision timeout - a real deadlock, not a wait.

T11 removed the dry-run probe entirely: `available_actions` is now one `GET
.../legal-actions` call onto `machines.legal_actions.legal_actions` (Phase
1), which takes no lock at all - a pure read against the committed `Game`,
same as `GET /api/games/{id}` itself. The old deadlock shape cannot recur
because there is no longer a mutating request in this path to queue behind.
Whether a decision is pending for this seat is still read once, by the
server, before it enumerates anything - while one is outstanding, the answer
is that decision's own legal answers and nothing else (`legal_actions`'s own
module docstring) - which is correctness, not deadlock avoidance: nothing
else is legal while a decision stands, regardless of any lock.

## No transport-level block left to outlast

`block_until_wake` does one quick read and returns; so does `pass_until`,
which used to be the last deadline loop here (it slept until `max_seconds`,
so one MCP tool call sat open for as long as the opponent took to think).
`perform()` - one mutating call (`cast`/`activate`/`attack`/`pass-priority`/
`resolve-top`/`advance`) - used to be able to cross a live decision question
and block *inside that one request*, in `Game.ask`, for up to the server's
own `decision_timeout_seconds`; `Seat`'s HTTP client timeout used to be sized
to comfortably outlast that (`resolve_client_timeout`, since removed - see
`CLIENT_TIMEOUT_SECONDS`). That hazard is gone: a question with no scripted
answer now pauses and returns immediately instead of blocking the request at
all, so there is no long server-side hold for a client timeout to be shorter
than. `Seat.call_json` still reports a genuine read/write/pool timeout as
`UNKNOWN_OUTCOME` rather than raising - ordinary network jitter can still
happen - so a caller is never tempted to retry blind and risk a duplicate
cast/activation/attack.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from collections.abc import Callable, Mapping
from typing import Any

import httpx

from .audit import UNRECORDED_ACTION
from .baton import BatonStore

logger = logging.getLogger("mcm.seatkit")

DEFAULT_API = "http://127.0.0.1:8000"

#: Mirrors `records.SCRIPTS_ENABLED_ENV`/`records.scripts_enabled` - a
#: duplicate, not an import, for the same reason `PROTOCOL_VERSION` below is:
#: this module is moving to its own repo (`magic-cards-mcp`) where
#: `magic_cards_model_api.records` will not exist to import. Read from this
#: process's own environment - an operator flips the switch for a whole
#: deployment, api pod and seat pod alike, so the MCP process's own view of it
#: agrees with the server's.
SCRIPTS_ENABLED_ENV = "SCRIPTS_ENABLED"
_SCRIPTS_SWITCHED_OFF = frozenset({"false", "0", "no", "off"})


def scripts_enabled_here(env: Mapping[str, str] | None = None) -> bool:
    """Whether this MCP process's own environment has scripts switched on -
    the local half of the kill switch a script-applicability hint checks
    before ever offering `run_script` as a committing call (`playscripts.
    script_tools.applicable_hint`). Read per call, not at import: a test sets
    it for one call, and flipping it for real restarts the pod anyway."""
    env = os.environ if env is None else env
    return env.get(SCRIPTS_ENABLED_ENV, "true").strip().lower() not in _SCRIPTS_SWITCHED_OFF


#: Bumped whenever an action tool's contract changes shape. Every tool call in
#: `mcp.py` checks it against its own import of this constant (`api_trouble`,
#: below) and refuses that one call - loudly, naming both versions - on a
#: mismatch against whatever `/api/health` reports. Exists because the MCP
#: server is a long-running process spawned once at boot (`mcp.py`'s module
#: docstring) - editing this file after that process is already up does not
#: change what it is running, and without a check the first symptom used to
#: be a tool call failing in a way that looked like a bug in the call rather
#: than in the process serving it.
#:
#: This used to be a fatal check in `main()` before serving a single call -
#: correct in spirit (a stale server refusing to run beats a mysterious
#: failure later) but wrong in shape: the API is restarted once per playtest
#: game while the MCP process is spawned once for the whole session, so a
#: boot-time-only check meant the API being briefly unreachable at the wrong
#: moment (or, worse, at any later moment - the check never ran again) either
#: killed the MCP process outright or left it silently trusting a version it
#: had only confirmed once, forever. The check itself was right; only "fatal
#: at boot, never again" was the defect. See `api_trouble`.
#:
#: 2b T11: this used to be the value `/api/health` answered with too - the
#: api imported it straight out of this module, backwards (the api must not
#: depend on the future `magic-cards-mcp` package). The api now owns its own
#: copy (`magic_cards_model_api.protocol.PROTOCOL_VERSION`); this one stays,
#: independently, for exactly the comparison above - it has to be a value
#: baked into this build of the MCP process, not one read at the moment of
#: the check, or the check would trivially always agree with itself. The two
#: literals are kept equal by hand from here on - there is no import left to
#: do it for free once the repos actually split - the same way
#: `agent_settings.py`'s cross-repo spellings already are (MEMORY.md,
#: 2026-09-08). `tests/test_protocol_boundary.py` pins the two together.
#:
#: Bump this alongside any change to a tool's request/response shape.
PROTOCOL_VERSION = "seatkit-30"
#: `seatkit-30`: `cycle` takes `sacrificing`, for a cycling cost that sacrifices
#: a land.
#:
#: `seatkit-29`: `pass_until` takes the player's destinations (`until`), with
#: `step` now optional, and a `set_stops` tool over `/api/games/{id}/stops`.
#: An older process neither sends nor reads either.
#: `seatkit-28`: two new action tools over two new routes, both keyword
#: activations of a permanent the engine builds the way it builds equip -
#: `level_up` (CR 702.87a, `actions/level-up`: put a level counter on a
#: leveler) and `reconfigure` (CR 702.151a, `actions/reconfigure`: attach an
#: Equipment with reconfigure to another creature you control, or, with no
#: target, unattach it). Legal-action rows gain the kinds `level_up` and
#: `reconfigure`, the unattach row marked `unattach: true`. Both release
#: priority by default, like equip. Additive: a `seatkit-27` process has
#: neither tool and reads the new row kinds as rows it does not take.
#: `seatkit-27`: AI-seat speed, every change additive. `cast`, `activate`,
#: `play_land` and `decide` take `then_pass` (the `pass` a seat would send as
#: its next call, answered with the action's own outcome under `first`); a
#: decision with exactly one legal answer is answered server-side and listed
#: under `auto_answered` (`forced_decisions`); an idle `pass_until` hand-back
#: on the opponent's turn keeps running in the background and reports itself
#: under `background`; and every MCP answer is compact JSON (no indentation,
#: same fields). A `seatkit-26` process sends no `then_pass`, and reads the
#: new keys as harmless extra fields.
#: `seatkit-26`: one new action tool, `unlock_door` (CR 709.5e - a Room's own
#: unlock cost: pay the mana cost of a locked half ("door") of a Room
#: permanent you control to give it that door's unlocked designation, only
#: in a main phase of your own turn with an empty stack). Holds priority by
#: default like every other special action tool. Additive: a `seatkit-25`
#: process has no `unlock_door` tool to call and simply never calls one -
#: nothing about an existing tool's shape moved.
#: `seatkit-25` (FD5): two new action tools, both CR 116.2 special actions
#: (FD1's engine surface) - `turn_face_up` (CR 702.37e/701.40b-d: turn a
#: face-down morph/megamorph/disguise/manifested permanent face up) and
#: `bring_companion` (CR 116.2g: pay {3} to put your chosen companion into
#: your hand, once per game). Both hold priority by default like every
#: other special action tool. `run_script` gains `body` (an inline play
#: document, staged and run in one call - exactly one of `script`/`body`)
#: and a new `stage_script` tool stages one without running it
#: (`POST .../scripts/adhoc`) - both FD9's `repeat` and manual-chain-DSL
#: work, DSL-first: write and run a script for any multi-step or
#: repetitive sequence rather than chaining manual calls. A `seatkit-24`
#: process calling `run_script` with `body` gets `TypeError: unexpected
#: keyword argument 'body'` from its own call site - a bump because the
#: parameter is new, not because an old one changed shape.
#:
#: `seatkit-24` (EC3): an **additive request** change. `OptionalCostChoice`
#: gained `cost`, which of two printed kicker costs is paid - CR 702.33b's
#: "Kicker {R} and/or {W}" is two kicker costs, each announced on its own, and
#: its cast row now offers one `Kicker` entry per cost - and `optional_costs`
#: takes three more keywords the engine charges: `Bargain` (CR 702.166a, the
#: sacrificed permanent's id in `choosing`), `Collect evidence` (CR 701.59a)
#: and `Reveal` (CR 701.20a, the revealed card's id in `choosing`).
#: `parse_optional_costs` reads `Kicker:{W}` as that cost. A bump because a
#: seatkit-23 process parses `Kicker:{W}` as a gift's opponent, so a seat told
#: to kick with one cost would be refused for naming none.
#:
#: `seatkit-23` (DR2): the post-game review gains a DSL-shaped record of
#: every decision a seat made. `GET .../review` now carries `decisions`,
#: keyed by seat - each row `{seq, turn, step, action, dsl, reasoning,
#: board, board_by_perspective, unexpressible}`
#: (`playscripts.decision_dsl.decision_rows`) - and `play_stats`, one per
#: seat (`playscripts.stats.game_play_stats`): `plays_total`,
#: `plays_move_bearing`, `plays_advice`, `offered`, `used`, `denied`,
#: `passed_over`, `added`, `updated`, `reprioritized`, `added_ids`,
#: `updated_ids`. `board` is the omniscient post-game frame, unchanged from
#: `GET .../review/frames/{seq}`; `board_by_perspective` is new - one
#: redacted battlefield JSON per player (`visibility.redact_view`, the
#: engine's own rules, never re-derived), a `hand` list of that player's own
#: card names, a `known_opponent_hand` list of whatever of another player's
#: hand it was revealed or has looked at, and a `known_library` list of this
#: player's own live knowledge of any library's top cards, in the order they
#: sit (all three from `known_cards`) - nothing else of a hidden zone
#: crosses into any of them, and library *contents* (as opposed to a
#: specific known card) never do, for anyone. The opponent's own
#: `decisions`/`play_stats` are dropped for a seat-uid viewer exactly as its
#: script-run rows already are; the admin key sees both.
#:
#: `POST .../plays-outcome`'s `admitted` entries gain optional `added`,
#: `updated` and `reprioritized` (play ids, bounded), the same three lists
#: `plays admit` already classifies a corpus change into; an old body
#: without them still validates and reads back as three empty lists.
#:
#: `report_problem(player_uid, text, category="engine")` gains its third
#: argument: `engine` (a rules/engine/api bug), `dsl` (a play the DSL could
#: not express, or a missing DSL feature) or `ux` (MCP tool friction).
#: `POST .../report` refuses any other value with a 422; a row written
#: before this bump carries no `category` at all and reads as `engine`
#: everywhere it is read back.
#:
#: A process built before this bump reads none of the three additions above
#: and is unaffected by any of them - no existing key moved or changed
#: shape.
#:
#: `seatkit-22`: one player controlling another's turn (CR 723 - Emrakul,
#: the Promised End; live game 0cf08288 froze on it). The state gains a
#: per-player `decisions_made_by` (who is making that player's choices, or
#: null), a public `player_control` map (controlled -> controller), and, for
#: a seat viewer, `deciding_for` (the players it is deciding for). CR 723.3
#: leaves `priority_holder` and `pending_decision.player` on the controlled
#: player, so every "is this my move" check - `pass_until`, the wait,
#: arming, the auto-declare-nobody path, `run_action`'s release - now asks
#: `decides_for` instead of comparing names: CR 723.5 makes the controller's
#: move of the controlled player's priority and decisions. A legal-actions
#: row may carry `acting_for`: the controlled player's own row, offered to
#: the controller. A process built before this bump ignores every one of
#: those keys, so it sees a controlled player's priority as nobody's move and
#: stalls exactly the way the live game did - which is why this is a bump.
#:
#: `seatkit-21` (API-9): the changelog entry the offer/advice work owes -
#: API-4 through API-8 shipped every shape below straight to main without
#: ever moving this constant, so a process built against the version before
#: this one has been silently running one contract older than the answers
#: it actually gets back. This paragraph is the catch-up, verified against
#: the merged code rather than written from memory, and the whole reason
#: this bump exists: a stale MCP process should hit the loud "PROTOCOL
#: MISMATCH" refusal `api_trouble` already gives it, never keep running
#: quietly against shapes that moved out from under it.
#:
#: `scripts.applicable` (API-4, `script_tools.applicable_hint`): every kept
#: entry - a `call`-carrying one and a `conflict: true` one alike - now
#: carries `why`, the play's own `_hint_why`: its `note`, or its `intent`
#: cut to a sentence boundary when it has no `note`, or its bare `name`
#: when it has neither. `call` alone never said why THIS play was the one
#: offered; `why` does.
#:
#: `scripts.advice` (API-4) is a new sibling block on the same `scripts`
#: object: one entry per advice-only play (`schema.Play`'s own "exists to
#: explain a decision rather than to act on one") that applies right now,
#: judged under the identical gate `applicable` is - this seat holding
#: priority, its condition genuinely evaluated, not re-offered at this same
#: turn and step. Each entry is `{id, why}` only: no `call`, because there
#: is nothing to run, and no `name`, because `why` is the entry's whole
#: content. Never counted toward `applicable`'s own conflict either.
#:
#: `POST .../script-runs` gains a third `phase`, `"offer"` (API-5,
#: `schemas.ScriptRunIn.phase`), beside `start` and `finish`: a runner
#: telling the ledger a play was offered to this seat at this turn and
#: step, out of band, without running it. It writes one
#: `script_run_offered` row (`audit.SCRIPT_RUN_OFFERED_ACTION`) and is
#: deliberately not a `SCRIPT_RUN_SLOT_ACTIONS` member: an offer never
#: raises `already_ran` and never holds the once-per-turn-and-step slot a
#: `start` does, so it can never collide with, or block, the very `start`
#: it invited.
#:
#: `offer_seq` (API-6) joins every kept `applicable` and `advice` entry
#: once its own offer lands: before an answer is handed back, every
#: surviving entry - never `armable`, which offers nothing to run - is
#: posted as its own `phase: "offer"` row through this seat's existing HTTP
#: client, deduped on `(script_id, turn, step)` so the same applying play
#: re-rendered across several waits posts one row, not one per answer.
#: `offer_seq` is that row's own `log_seq`. A failed post - an HTTP error,
#: a post-game refusal, a malformed response - never costs the caller its
#: answer: the entry comes back exactly as it otherwise would, `why`/`call`
#: untouched, simply without `offer_seq`, never dropped.
#:
#: Nothing above changes arming's own contract - restated here because this
#: is the version a reader now expects to find it at: `arm`/`pass_until`
#: only ever judge the armed ids against the board and report which apply.
#: `arm` no longer runs anything, full stop, not even inside a multi-step
#: `pass_until` run, and there is no exception carved out for any wait
#: anywhere in this codebase - the owner dropped autofire entirely, no
#: field, no firing path, no exception. What an applying armed id gets
#: INSTEAD of a run is what it already got under the version before this
#: one: first place in `scripts.applicable`, ahead of every other applying
#: entry regardless of priority, carrying `armed: true`, its own `call`
#: ready exactly like any other applying entry's - the seat itself still
#: sends that call.
#:
#: A process built before this bump reads `why`, `offer_seq` and the whole
#: `scripts.advice` block the same way it already reads any extra key it
#: does not recognise - harmless, unacted-on noise, exactly the treatment
#: this convention exists to make safe. It never sends `phase: "offer"`
#: (that phase did not exist for it to send), so it never posts an offer
#: and never writes a `script_run_offered` row - the offer signal simply
#: is not there for a pre-bump process, silence over that one gap being the
#: correct answer, never a fabricated row.
#:
#: `seatkit-20` (S1): every wait/wake answer (`wait_for_priority`) and every
#: action answer (`cast`, `activate`, `play_land`, `pass_priority`,
#: `pass_until`, `run_script`, ...) now carries `scripts: {"applicable":
#: [...]}` when at least one of the seat's registered play scripts applies
#: right now - `playscripts.script_tools.applicable_hint`, the same
#: applicability judgement `list_scripts` makes, built from the state the
#: answer already carries rather than a second board fetch. The measured
#: problem this closes: a live seat cracked a fetch land by hand (`play_land`
#: then `activate`) every single time, because finding out a script applied
#: cost a separate `list_scripts` call no seat ever made on its own -
#: `run_script` sat registered and unused for the whole session.
#:
#: Each `applicable` entry is `{id, name, call}`, `call` a ready-to-use
#: `run_script(player_uid=..., script=..., reasoning="<say why>",
#: opposing_archetype=...)` invocation string naming the exact arguments the
#: tool accepts - or, when two or more registered scripts apply at once (the
#: runtime's own `runtime_conflict`), `{id, name, conflict: true}` with `call`
#: left out, since a seat has to pick one itself before either can commit.
#: The archetype it names is whichever this seat last asserted to `run_script`
#: or `list_scripts`, `*` when it never has. Capped at `MAX_HINT_SCRIPTS` (5)
#: so a corpus registering many scripts cannot blow out every answer's size.
#: `scripts` is absent outright - never an empty `applicable` - when nothing
#: applies, when this seat has no registered corpus, or when this MCP
#: process's own `SCRIPTS_ENABLED` is switched off (`scripts_enabled_here`).
#:
#: An MCP process built before this bump simply does not read or advertise
#: `scripts` on any answer - a stale process, in other words, keeps exactly
#: today's silent behaviour, which is precisely the case this bump exists to
#: turn into a loud PROTOCOL MISMATCH rather than a seat quietly starved of a
#: signal a newer build's own prose now tells it to expect.
#:
#: Also folded into `seatkit-20`, not a second bump (S1 review fix 3): the
#: state view carries `turns_taken` beside `turn_number` - the engine's own
#: count of every turn including extra ones (CR 500.7), which `turn_number`
#: (rounds of the table) deliberately does not move for. `scripts`' own
#: already-ran suppression now keys on it, so a script run once and reached
#: again on an extra turn at the same step is correctly re-offered rather
#: than wrongly treated as the same position. A stale process reads the new
#: key as extra, harmless noise; no existing field moved.
#:
#: Also `seatkit-20`, plan-ahead scheduling (S2 A1): `DeclarePlanIn.for_turn`
#: gains `"next"` beside its existing `"current"` default -
#: `declare_plan(for_turn="next")`, called during the opponent's turn,
#: writes the plan row against this seat's own next turn
#: (`records.next_own_turn`) rather than the turn under way right now; the
#: same call made while this seat's own turn is already in progress now
#: answers 409 with `code: own_turn_in_progress` instead of writing a stray
#: row. Also folded in, not a second bump: `pass_priority` is exempt from
#: the standing require-a-plan gate outright in the upkeep and draw steps
#: whenever the stack is empty - a bare pass through either needs no plan on
#: record, planned ahead or not; a trigger or spell sitting on the stack in
#: either step still gates the pass, since answering it is a real decision.
#: A pre-bump process never sends `for_turn`, which reads as today's
#: `"current"` default, and reads the new 409 as an ordinary typed refusal
#: like any other.
#:
#: Also `seatkit-20`, arming (S2 A2-A5): `wait_for_priority` and
#: `pass_until` both gain `arm` (a list of registered script ids, or a
#: comma-separated string of them, in priority order), `arm_reasoning`
#: (required and non-blank whenever `arm` is non-empty - an empty or
#: still-placeholder one is refused before anything is judged),
#: `opposing_archetype` and `inputs`, meaning what they mean for
#: `run_script`. The wait judges every armed id against the board the
#: moment it would otherwise wake for a real reason; two or more applying
#: at once is a conflict and neither is offered.
#:
#: **API-7 replaces this paragraph's original "it fires" contract: arming
#: never fires anything, ever - the owner dropped autofire outright.**
#: `wait_for_priority`/`pass_until` only judge the armed ids
#: (`playscripts.arming.arm`) and report which apply; the seat itself still
#: sends the one committing call that runs a play, read off
#: `scripts.applicable` (below) exactly as it would for any other applying
#: play. The answer carries `armed_applying` (the ids currently applying,
#: `[]` when none do - never a list of fired runs), `armed_conflict` (the
#: ids that would have conflicted), `armed_unregistered` (an armed id with
#: no script registered for it), `armed_error` (the judge itself raised,
#: rather than a script's own refusal) and `armed_facts_unavailable` (an
#: armed script whose own selectors needed a facts fetch that failed).
#: `pass_until`'s own `_pass_until_once` additionally judges arming on
#: every lap of its internal loop where this seat already holds priority,
#: BEFORE passing it - the load-bearing half of this change: without it, a
#: multi-step `pass_until` run crossed straight through the window an
#: armed play was armed for, since only the run's own final stop used to be
#: judged at all. It stops such a run immediately, `finished: true`, with a
#: `stopped_because` naming the play. `invoked_via: "armed"` on a ledger
#: row (`schemas.ScriptRunIn.invoked_via`, a third value beside `"mcp"` and
#: `"cli"`) is history now, never written again: it named a run `arm()`
#: itself fired, and `arm()` no longer runs anything at all.
#:
#: The S1 hint (`scripts.applicable` above) gains two siblings on the same
#: `scripts` object: `armable` (the registered ids that would be worth
#: arming for the wait or run ahead, matching priority and archetype but
#: not yet applicable to the board sitting in front of this answer) and
#: `arm_call`, one ready-to-use `pass_until(..., arm=[...])` or
#: `wait_for_priority(..., arm=[...])` invocation string arming every
#: surviving `armable` id at once. API-7: whichever ids the arming judge
#: above found applying sort first in `scripts.applicable` itself, ahead of
#: every other applying entry regardless of priority, each carrying
#: `armed: true` (`script_tools.applicable_hint`, reading `armed_applying`
#: off this very `state`).
#:
#: `pass_until` gains one more armed-only behaviour: reaching a
#: `theirs`/`either` destination with something armed for it, but before
#: this seat itself holds priority there (or has a decision pending for
#: it) - a `theirs`/`either` step's first priority is usually the active
#: opponent's own, CR 117.3a - now answers `finished: false` with a
#: `resume` token instead of treating "the board reached the step" as the
#: stop on its own, so a caller that hands the token straight back keeps
#: waiting inside that same occurrence for its own priority to arm
#: against, rather than the starting-step exemption silently carrying the
#: run past the window to the NEXT occurrence of that step, a whole turn
#: later. Once this seat does hold priority there, the same judge-and-offer
#: (never fire) treatment above applies.
#:
#: A pre-bump process sends no `arm`, so nothing here ever judges anything
#: on its behalf, and it reads `armed_applying`, `armed_conflict`,
#: `armed_error`, `armed_unregistered`, `armed_facts_unavailable`,
#: `scripts.armable`, `scripts.arm_call` and `scripts.applicable[].armed`
#: the same way it already reads any other extra key - untouched noise,
#: never acted on.
#:
#: Also `seatkit-20`, buddy pre-drafts (S2 A6): `wait_for_priority` gains
#: `wake_to_draft` (advisor uid only, refused outright for a seat), which
#: also wakes when the board changes while it is not yet the human's own
#: priority, provided nothing is staged right now - the cue to look ahead
#: and stage a proposal before the window it is actually for opens.
#: `stage_advice(player_uid, step, whose_turn)` is the new tool that arms
#: the next committing call as the one to capture into that draft; every
#: answer that can see a staged draft also carries `draft`:
#: `{"status": "held"}` while it is not yet time, `{"status": "posted",
#: "log_seq": ...}` the moment it posts on schedule, `{"status": "stale",
#: "failed": "window"|"board"|"legality"|"refused"}` the moment the window
#: has passed, the board moved underneath it, or the draft no longer
#: validates, and `{"status": "superseded_by_script", "script": ...}` when
#: a MANUAL `run_script`/CLI `script run` call already advised in this very
#: answer (API-7: arming itself can no longer cause this - it only ever
#: judges, never runs anything, so the two can no longer collide inside one
#: poll). `AdviceIn.drafted_at_seq`
#: carries the ledger position the draft was captured at, left null on an
#: ordinary undrafted proposal. A pre-bump process has no `wake_to_draft`
#: argument and no `stage_advice` tool to call, and reads a `draft` key on
#: any other answer the same as any other extra one - untouched.
#:
#: `stage_advice` itself refuses outright, `{"staged": false, "reason":
#: ...}`, before the game has left the pregame (mulligans, opening-hand
#: actions have no turn or step for a window to mean) - `STAGE_ADVICE_
#: PREGAME`, client-visible and distinct from a `stage`d draft later going
#: `"stale"`. And the CLI transport (`mcp-seat`, `seat_cli.py`) alone can
#: fold a `draft.note` string into any answer's `draft` block - a filesystem
#: problem persisting or reloading its own on-disk staged draft, surfaced
#: rather than raised past the command's own JSON, with no MCP equivalent
#: (the MCP transport keeps its draft in memory, not on disk, and has
#: nothing of the kind to report). A pre-bump process reads both the same as
#: any other extra key or refusal shape it does not recognise yet.
#:
#: Also `seatkit-20`, response-only, no request shape moved (S2 A7): every
#: ledger row now stamps `active_player`, `priority_holder` and
#: `turns_taken` (this one on the row itself, at write time - distinct
#: from the state view's own `turns_taken` above) at the moment
#: `audit.record` writes it, so a reader no longer has to reconstruct
#: whose window a row belonged to from its action name and outcome. `None`
#: on every row recorded before this, the same "unknown, not invented"
#: reading `stale`/`offered` already established for this ledger. A
#: pre-bump process reads them as three more keys on a log entry it
#: already treats as free-form.
#:
#: Also `seatkit-20`, the opening-plays DSL (o-opening-dsl, merged into the
#: same version rather than a second bump): each player entry in the state
#: view carries `own_turns_taken`, how many of that player's own turns have
#: begun, extra turns included, 0 before their first. A new read-only route,
#: `GET .../playscripts/hypothetical-facts` (`Seat.hypothetical_facts`),
#: answers `{cards, notices}`: engine-computed facts keyed by card id for the
#: seat's own hand cards, for every candidate a `choose_cards` decision
#: pending for that seat itself already offers (library lands included, and
#: only those), and for its own battlefield permanents (their
#: `unlocks_by_search`) - never library ids or order beyond those offered
#: candidates. A card's entry carries only the facts it has: `enters`,
#: `unlocks`, `unlocks_life_paid`, `unlocks_by_search`,
#: `unlocks_by_basic_search` and `castable_now`. A play selector gains
#: `enters_any`, `unlocks`, `unlocks_by_search`, `unlocks_by_basic_search`
#: and `affordable` (read with `castable_now`), all judged off that route,
#: plus `searches_for_any` (the basic land types a card's own search names)
#: and `land_face` (a modal double-faced card with a land face), both read
#: off the view. Conditions gain `{"kind": "turn", op, n}` over the viewer's
#: `own_turns_taken`; a `pick` gains ordered `prefer` tie-breaker selectors
#: and `ties: "any"` (take the first still-tied candidates by sorted name
#: instead of exiting `ambiguous`); and `Answer.choice` answers a choice
#: decision by name. A play's `accept: true` for a MAY (or pay life, pay
#: energy, pay mana) decision whose pending view says
#: `affirmative_is_legal: false` is sent as a no rather than the illegal yes.
#: `list_scripts`, the S1 hint and the arming judge fetch those facts once per
#: judgement, only for plays that need them; a failed fetch marks just those
#: plays not applicable (`failing_condition.list: "hypothetical"`) and
#: `armable` never fetches. A pre-bump process validates plays against its own
#: older schema, so a play naming any of these fields is refused there as
#: invalid rather than misjudged, and it reads `own_turns_taken` as one more
#: extra key.
#:
#: Still `seatkit-20` (int-agents-dsl follow-up, no field renamed, one added):
#: a `HypotheticalFactsUnavailable` fetch failure used to only ever mark the
#: plays that needed it not applicable, with no further trace in the
#: answer - indistinguishable from those same plays genuinely not applying.
#: `arm()` (`playscripts/arming.py`) now also answers
#: `armed_facts_unavailable: [{"id": ..., "reason": ...}, ...]`, naming
#: every armed script this call's own judge left un-judged for that reason
#: and the HTTP status/reason `Seat.hypothetical_facts` raised on. The S1 hint
#: (`scripts.applicable`/`armable` above) gains the same signal as a short
#: `scripts.note` string instead, present even when it is the only thing
#: that answer has to say. A pre-bump process reads both the same as any
#: other extra key it does not recognise yet.
#:
#: Also this follow-up, naming four things the opening-plays DSL paragraph
#: above left implicit rather than moving any shape: the live-together
#: active cap `too-many-active-for-archetype` (O8, `lint.py`) - how many
#: `priority > 0` plays could be live together per (deck, archetype key),
#: the largest subset of that key's own applying plays no two of which are
#: provably exclusive by `whose_turn`, `steps` or turn range, never the
#: plain count of plays that apply - no longer exists: DR5 (owner,
#: 2026-09-24, `lint.py`'s own corpus-rules docstring) removed it along with
#: its constant `MAX_ACTIVE_PER_ARCHETYPE`, so a deck may now carry any
#: number of archetype-active plays and no lint cap or constant governs
#: them. A card's `enters` fact is one of exactly three `EntersState` values:
#: `"untapped"`, `"tapped"`, `"untapped_if_paid"` (a land that only enters
#: untapped by paying a cost, e.g. a shock land). `prefer`/`ties` are not
#: only a `pick`'s: `play_land.card` (`LandCard`) and both `cast.card` and
#: `activate.source` (`ZonedCard`) carry the same two fields, picking among
#: tied legal cards the same way a decision's own `pick` does. And
#: `unlocks`/`unlocks_by_search`/`unlocks_by_basic_search` require a legal target,
#: not merely a payable cost: a hand card with a mandatory target
#: and none legal right now (Fatal Push, no creature anywhere) does not
#: unlock on the strength of the mana alone - at least one of its payable
#: options must also have a legal candidate for every mandatory target slot.
#: An X-cost hand card (CR 107.3) never counts as unlocked at all, by any of
#: the three: `payability_matrix` only ever judges it at X=0, never a real
#: unlock. A pre-bump process already read all four as ordinary board/answer
#: content it does not further interpret - nothing here is new on the wire.
#:
#: `seatkit-19` is the play-script DSL's version, with battle 8's cast-during-
#: resolution funnel (z1) and the buddy rationale cap (bd1) folded in: a
#: **response** shape change plus **additive requests** and two new tools,
#: one response field removed, and one request narrowed. The state view carries
#: `known_cards`, a seat can ask for its own `library_contents` and
#: `sideboard_contents`, the play-script routes exist, and `run_script` and
#: `list_scripts` run and judge a seat's registered scripts.
#:
#: `known_cards` is a sibling of `hands`, keyed by the player who knows: the
#: hidden cards the engine's `Game.known_to` says that seat was shown and that
#: are still the same objects - another player's hand cards from a reveal or
#: a look (CR 701.20a, CR 701.20e), library cards with their live
#: `index_from_top` until a reordering ends them (CR 701.20d), and revealed
#: sideboard cards, plus (battle 8, B8-03) a single card put into a library
#: from a public zone, known to every player at its live position.
#: `visibility.redact_view` keeps only the viewer's own entry.
#: `library_contents`/`sideboard_contents` are the viewer's own zones as
#: unordered `{card, count}` lists with no ids and no positions (CR 401.2),
#: returned only on `GET /api/games/{id}?include=contents` and through
#: `battlefield_state(sections="library_contents")` or
#: `sections="sideboard_contents"` - never in an action answer or a wake.
#:
#: Why a bump: `battlefield_state` gained three section names, and a stale
#: seatkit-18 MCP process refuses `sections="known_cards"` as an unknown
#: section while this build's prose tells a seat to ask for it. The same
#: stale process also never sends `include=contents`, so a seat told its own
#: library is one call away would get a refusal instead, and it has no
#: `run_script`/`list_scripts` to run the scripts the prose points at. That is
#: the stale-process case the PROTOCOL MISMATCH sentence exists to make loud.
#:
#: Numbered 19, not folded into 18: `main` shipped seatkit-17 for
#: `optional_costs` and then seatkit-18 for `equip` and the re-priced rows
#: while these additions were still on `script-dsl`. Two
#: builds answering one number with different shapes is the silent mismatch
#: this check exists to prevent.
#:
#: Folded into the same version, not a second bump: a double-faced card view
#: (CR 712) carries `faces`, each face's name, mana cost, type line and oracle
#: text, and its `oracle_text` is no longer null but the face that is up - the
#: front face anywhere but the battlefield or stack (CR 712.8a). And
#: `known_cards` now holds what a paused command already showed a seat while
#: that command's choice is still pending (Thoughtseize's revealed hand before
#: the discard is chosen), not only once it has been answered. A seatkit-18
#: process reads both as it read the fields before: `faces` is an extra key,
#: and a known record is the same shape whenever it arrives.
#:
#: Also folded in, not a bump: every `AbilityView` carries `mana_amount` and
#: `mana_cost_value`, `null` for an ability that is not a mana ability. A mana
#: ability's `mana_amount` is what it adds if activated now, board-resolved
#: (Urza's Tower beside a Mine and a Power Plant adds 3, CR 605.1a) and 0 when
#: it cannot be activated now (CR 602.5, CR 302.6) or its type is undefined
#: (CR 106.5); `mana_cost_value` is the mana value of its own cost's mana
#: pieces (1 for a `{1}, {T}` filter). The play-script `untapped_mana`
#: condition counts mana from them. A seatkit-18 process reads both as extra
#: keys; no request moved.
#:
#: What did NOT change: no existing field moved, `hands`
#: still holds only the viewer's own cards, and `libraries`/`sideboards` are
#: still stripped for every viewer but the admin.
#:
#: **The play-script routes.**
#: `PUT /api/games/{id}/seats/{uid}/scripts` registers the corpus a seat Job
#: runs under its own uid (`{deck_slug, guides_revision, scripts, inputs}`, every
#: script judged by `playscripts.schema` and refused as `invalid_scripts`
#: with its codes), and `GET` of the same path reads it back to that uid, the
#: seat's advisor and the admin key only. `POST /api/games/{id}/script-runs`
#: reports a run: `phase: start` refuses a script not registered under the uid
#: that runs it with code `unknown_script` (404) and a second start of one
#: script at one turn and step with exit `already_ran`, and `phase: finish` writes one
#: `script_run` ledger row that no other seat's log read ever returns. With
#: `SCRIPTS_ENABLED` off, registering and starting refuse with code
#: `scripts_disabled`.
#:
#: Two MCP tools call them, `run_script` and `list_scripts` (and the CLI's
#: `script run`/`script list`), both through `playscripts.script_tools`.
#: `run_script` runs one registered script with `playscripts.runtime` and
#: answers like an action: the narrowed board plus `script_exit` - `exit`,
#: `script`, `moves_done`, `moves_total`, and only the typed fields the exit
#: set (`failing_condition`, `stop_reason`, `refusal`, `invalid_input` for an
#: `invalid_input` exit, `resume` for a run the time cap cut off, ...).
#: `list_scripts` judges every registered script against the board without
#: running it, by priority, with its conflicts.
#: No existing tool's request or response moved; a seatkit-18 process simply
#: does not advertise either tool, and the PROTOCOL MISMATCH sentence says so
#: before a seat ever calls one.
#:
#: Also `seatkit-19`, a **response** field removed (z1, battle 8): a
#: legal-action or `play_permissions` entry's `bottom_if_unused` is gone.
#: Battle 8's funnel commit took the
#: standing `PlayPermission` away from cascade, suspend, rebound, Mosswort
#: Bridge and the rest of the "cast/play it without paying its mana cost"
#: effects - each now casts inline while the permitting spell or ability is
#: still resolving (`Game.cast_during_resolution`/`may_cast_during_
#: resolution`, CR 608.2g) - and took with it the one cleanup sweep
#: (`Game._bottom_unused_cascade_permissions`) that ever set the field to
#: anything but its own default. Permanently `False` on every permission this
#: engine still grants, it carried nothing left to say, so it is dropped
#: rather than kept as a key that can only ever read one value. An older
#: process reading `bottom_if_unused` off a row gets a plain missing key
#: (Python's `dict.get` default, not a KeyError) - safe for any reader that
#: was already treating it as informational rather than branching on it, and
#: `mcp.py`'s own tool description never told a seat to.
#: A cascade, suspend or rebound hit is now cast by the same `decide` that
#: accepted its "you may cast it": the hit's face, mode, target, kicker and
#: mana questions arrive as `pending_decision`s chained off that answer,
#: with no separate `cast` call and no standing permission left to use.
#:
#: Also `seatkit-19`, **two response values added** (ho1): a wait ends at once
#: on a game that is gone. `wait_for_priority` (and `seat_cli wait`) answers
#: `wake_reason` `GAME_GONE` ("the game is gone: ...") the first time its game
#: read answers 404 or 410, and `pass_until` answers `finished: true` with
#: `stopped_because` `GAME_GONE`; a call its caller cancelled mid-wait answers
#: `WAIT_INTERRUPTED` ("the wait was interrupted ...") in the same field, and
#: `pass_until` keeps `finished: false` and its `resume` token there. Both are
#: new values of existing free-text fields; no key moved. A seatkit-19 process
#: without them reads a deleted game as "nothing new yet" and waits out its
#: bound.
#:
#: Also `seatkit-19`, **one request narrowed** (bd1): an advisor's rationale is
#: capped at `ADVICE_REASONING_MAX_CHARS` (240) characters. `AdviceIn.reasoning`
#: gained `maxLength: 240` and the route refuses a longer one with a 422 of
#: type `reasoning_too_long`; an advise `Seat` refuses it first, client-side,
#: before any `dry_run` probe or `/advice` POST goes out, answering `allowed:
#: false`, `type: reasoning_too_long`, `max_chars` and a `reason` that says to
#: shorten it and propose again. A seat's own per-action `reasoning` is not
#: capped. A bump on its own: the prose this build serves promises the cap and
#: the typed refusal: a seatkit-18 process would still send the long
#: rationale, probe the engine for it, and read the server's 422 back only as
#: an untyped refusal.
#:
#: `seatkit-18` is an **additive request** change and an **additive
#: response** one: a new `equip` tool over a new `actions/equip` route, a
#: legal-action row of kind `equip`, and rows gaining `printed_cost`,
#: `x_costs` and `unreadable_modes`; `cast` gained `improvise` (the CLI
#: `--improvise`), a legal-action cast row gained `improvise`, and every
#: action route, `decide` and every dry run now answer a finished game with
#: a `409 {"type": "game_over", ...}`.
#:
#: Battle 3 found equip unreachable (B3-01): CR 702.6a's ability is a keyword
#: the engine builds (`equip_activation`), not one of the Equipment's
#: `activated_abilities`, so Blade of the Bloodchief had no row and `activate`
#: refused every index. `EquipRequest` names the Equipment and its target, the
#: row carries the cost and target candidates, and `seat_cli equip` takes the
#: same `card_id`/`--target`/`--sources` the tool does. Battles 3 and 4 also
#: found rows that contradicted the engine: a cast row now prices the total
#: cost the cast is charged (CR 601.2f) and keeps the old one as
#: `printed_cost` - an X row keeps its X and lists, as `x_costs`, each X a
#: floor or reduction charges differently; a modal row names each mode the engine cannot read as
#: `unreadable_modes`, and a cast choosing one is refused rather than spending
#: the card for nothing; a loyalty ability that adds mana is an `activate` row,
#: never `activate_mana` (CR 605.1a); and an ability is offered only from the
#: zone it functions in (CR 113.6). A paused read now carries the paused
#: board's step, priority holder and counters, and `wake_reason` names the
#: seat that owns a decision another seat's call raised.
#:
#: A bump, the same reasoning as `seatkit-17`: an MCP process built before it
#: has no `equip` tool, so a seat told to equip has no way to. An older build
#: meeting a row of kind `equip` passes it through untouched.
#:
#: Battle 6 found improvise unreachable (B6-05): the engine has paid CR
#: 702.126a's artifact taps all along (`Game.cast(..., improvise=...)`), but
#: `CastRequest` refused the field, so Kappa Cannoneer and Metallic Rebuke
#: could only be cast off lands. A seatkit-17 MCP process has no parameter to
#: send and keeps reading a castable row's `improvise` as unknown noise. The
#: same battle drove a game past its `game_over` row (B6-06); a seatkit-17
#: process reads the new 409 as an ordinary refusal through `allowed: False`,
#: which is safe, but only this build's prose says what it means. These rode
#: the same `seatkit-18` rather than a bump, so an MCP process built on the
#: first `seatkit-18` (equip only) misses `improvise` the same way.
#:
#: Battle 7 added two more response fields, also riding `seatkit-18`. B7-13:
#: a spell cast for X (Nature's Rhythm harmonized for X=8) showed `mana_value
#: 2.0` and no X anywhere on the stack; a stack `CardView` now carries
#: `mana_value` with the chosen X counted (CR 202.3e) and, when its cost has
#: an `{X}`, `x_value`. B7-11: `resolve-top`'s own response gained `changed`,
#: the marker `pass_priority`'s resolve outcome already carried, and that
#: marker now sees power, toughness, keywords, controller, player counters
#: and the stack. An older process passes the new fields through untouched,
#: so a seat on it simply does not see them.
#:
#: The battle 7 review rode `seatkit-18` too, with no request or response
#: shape changed. U1: a card's `controller` in every view is the computed one
#: after a control change (the api's game copies kept each card bound to a
#: stale duplicate board), and `declare_attacker`/`declare_blocker` rows now
#: appear while that declaration question stands. U2: `targets` on `cast` and
#: `activate` may name an ability on the stack by its stack `id`, the id the
#: legal-action candidates already listed. An older process sends the same
#: strings and reads the same fields.
#:
#: Battle 8 riveted the last hole in the same `game_over` refusal shape
#: `seatkit-18` first introduced (B6-06 above): the server's own 409 was
#: already right, but `run_action`'s refusal branch answered every `allowed:
#: False` alike, so a finished game still came back `held_priority: true`,
#: `wake_reason: "refused - nothing changed, still your move"` - contradicting
#: "the game is over" in the same answer (B8-07). It now recognises
#: `type: game_over` and answers `held_priority: null` with the server's own
#: reason instead. Purely a client-side reading fix - no request or response
#: shape changed, so an older MCP process reading a newer api's `game_over`
#: body is unaffected either way; this still rides `seatkit-18`. (B8-05, the
#: decklist parser's blank-line sideboard boundary, is a lobby/api-layer fix
#: with no seat-facing contract at all and touches no tool shape.)
#:
#: Battle 4 made combat damage assignment a decision (B4-06), also riding
#: `seatkit-18`: the engine's `ASSIGN_COMBAT_DAMAGE` kind (CR 703.4k, 510.1c,
#: 702.19b), asked when a blocked attacker has two or more blockers or
#: trample with power past its blockers' lethal damage. `decide` gained a
#: `damage` parameter (a JSON list of `{"target": ..., "amount": ...}`),
#: `seat_cli decide` the matching `--damage` flag, and a `pending_decision`
#: of this kind carries `lethal_damage` (aligned with `targets`) and
#: `trample`. An older process has no `damage` parameter to send, so it
#: cannot answer this kind and reads it as an unrecognised one.
#:
#: Found `pay_mana`'s named-sources answer unreachable: engine PR #17 (B6-08)
#: taught `pay_mana` (CR 118.12a's "unless its controller pays {N}") to accept
#: a tuple of mana-source ids alongside its plain yes/no, so CR 608.2g's
#: "activate mana abilities before taking that action" can be answered by
#: naming *which* untapped permanents to tap rather than only spending what
#: was already floating - but `DecideRequest` had no field for the tuple and
#: `PendingDecision` never carried the engine's own `Decision.mana_sources`,
#: so a seat could only ever answer the bare `accept` and let the engine tap
#: everything (or nothing). `decide` gained `mana_sources` (a subset of
#: `pending_decision.mana_sources`, legal only alongside `accept: true`), and
#: `pending_decision` itself gained `mana_sources` - the offered untapped
#: permanents - so `answer_with`'s hint can say the option exists at all.
#: `seat_cli decide` gained the matching `--sources`, following the same
#: "name none, let the engine pick" rule `--sources` already carries on
#: `cast`/`activate`.
#:
#: Nothing here is unsendable by an older build, unlike `improvise`: an MCP
#: process built before this has no `mana_sources` parameter on `decide`, but
#: the plain `accept` it already sends stays a real, legal answer - the
#: engine taps every offered source on its own, exactly as before. So this
#: rides the same `seatkit-18` for a different reason than `improvise`'s own
#: paragraph gives: not "no build shipped in between", but "no build is left
#: unable to express what the api still accepts".
#:
#: Engine M1e (task S1) also rides `seatkit-18`, additive response only.
#: Every `actions[]` entry's `target_slots[]` carries the engine's own
#: `candidates` (object ids) and `player_candidates` (usernames) beside
#: `phrase`/`minimum`/`maximum`, on a cast row and on every activation row -
#: battlefield, loyalty, off-zone and equip alike - and the `targets` block
#: is written from those same lists rather than a second walk of the board,
#: so a candidate listed is one the announcement accepts. The equip row is
#: the engine's own (`keyword: Equip`, no `ability_index`), still served as
#: `kind: equip`, listed once and priced. An older process ignores the two
#: new keys, so nothing it sends is refused.
#:
#: `seatkit-17` is an **additive request** change and an **additive
#: response** one: `cast` gained `optional_costs`, and a legal-action row
#: gained `optional_costs`, `printed_produces` and `activate_first`.
#:
#: Battle 2 found kicker unreachable: Sowing Mycospawn's only row was `cast
#: {3}{G}`, `CastRequest` had no field for the choice, and so the card's
#: exile-a-land half, and every kicker card in the pool, could never be chosen
#: by a seat - while the engine has charged kicker all along
#: (`Casting.pay_kicker`, CR 702.33a). `optional_costs` is the CR 601.2b
#: announcement of any optional cost the engine charges - kicker,
#: multikicker, replicate, offspring, blight, gift, entwine, escalate and
#: harmonize's creature tap - named by the keyword the
#: row's own `optional_costs` entry carries (`parse_optional_costs` is the one
#: parser both front ends use: `Kicker`, `Multikicker:2`, `Gift:bob`).
#:
#: A bump, the same reasoning as `seatkit-8`, `seatkit-12` and `seatkit-15`: an
#: MCP process built before it has no parameter to send the choice with, so a
#: seat told to kick would cast unkicked and believe otherwise. The response
#: fields are additive and an older build passes them through untouched.
#:
#: What did NOT change: no default. Absent `optional_costs` pays none, which
#: is every cast before this.
#:
#: `seatkit-16` is a **response** shape change: `wait_for_priority` answers an
#: advisor uid with `available_actions` on a real wake.
#:
#: An opponent seat has always been handed the engine's legal-action list -
#: target candidates and `pays_with` included - on its `pass`/`pass_until`
#: answers. An advise seat is refused `pass_until` (driving the game is not
#: advising it), so `wait_for_priority` is the answer that wakes it, and that
#: answer carried the whole board and no list. The buddy, the seat that thinks
#: at every decision point its human holds, was left to reason out legality
#: the engine would simply have told it. Now `mcp.wait_for_priority` adds the
#: list, shaped by the action answers' own `_compact_actions` (same candidate
#: and `pays_with` budgets, same stated truncation), when the seat is an
#: advisor AND a wake condition holds. An idle `nothing new yet` answer fetches
#: nothing, and a seat uid's wait is unchanged.
#:
#: Why a bump rather than a fold, against the precedent above: the widening
#: entry below declined one because no shape moved and nothing was unsendable,
#: and the response fields folded into an earlier version shipped in the same
#: build, with no build in between to describe. Neither holds here. A key is
#: added to an existing tool's answer, this build's advisor prose now says the
#: legal plays arrive on the wake and names no other way to look them up, and
#: the MCP server is a separate process spawned once and never reloaded. A
#: stale seatkit-15 MCP process serving a buddy that runs this prose would
#: answer every wake without the list, silently, leaving the advisor told to
#: choose from a list it never receives. That is the stale-process case the
#: PROTOCOL MISMATCH sentence exists to make loud, the same reasoning that
#: bumped seatkit-13 for a response-only change.
#:
#: What did NOT change: no request parameter anywhere, no api route (the
#: `legal-actions?candidates=true` read already existed), nothing an advisor
#: can use to move the game - the list is one more GET on a path that is
#: already a GET, and `pass_until` stays refused.
#:
#: `seatkit-15` is an **additive request** change: `cast` gained `spell_face`,
#: the half of a split card this cast announces (CR 709.3).
#:
#: The engine has always enumerated a split card as TWO `cast` actions, one
#: per half, each carrying `Action.spell_face` and its own cost - and this api
#: could not act on either of them. `CastRequest` had no face field and
#: `engine_api._drive_cast` never called `Casting.cast_as_split_half`, so
#: every cast of Wear // Tear resolved as Wear whatever row the seat thought
#: it was taking. A seat handed "cast Tear" in `available_actions` followed
#: its instructions and got the front half, or a refusal it could not
#: diagnose; `baseline_seat._plain_cast` skipped every `spell_face` row for
#: exactly that reason. The api was advertising an action it could not
#: perform, which is the same defect class as prose describing a field that
#: does not exist, except here the api itself was the liar.
#:
#: The value is the engine's own string, unmodified: what `Action.spell_face`
#: says is what `spell_face` takes, so a seat posts back what it read. That
#: round trip is the reason the field is named after the engine's own field
#: rather than given a parallel vocabulary of this api's invention - there is
#: no second place to look the spelling up.
#:
#: An MCP process built before this bump has no `spell_face` parameter to
#: forward however clearly the prompt tells it to announce one, so the silent
#: misbehaviour would be the old one: a seat casting the front half while
#: believing it cast the back. That is what turning this into the PROTOCOL
#: MISMATCH sentence prevents - same reasoning as `seatkit-8` and
#: `seatkit-12`, both of which closed a "the tool has no parameter for it"
#: gap on this same tool.
#:
#: What did NOT change: `spell_face` is the only parameter this bump touches
#: anywhere, additive and optional, and absent still means the plain front
#: face on every card. No response shape moved. Deliberately not folded in:
#: fuse (CR 702.102, casting both halves as one spell, `Casting.cast_fused`),
#: which is a second announcement with its own field and its own tests.
#:
#: **Widened in place, deliberately not a bump to `seatkit-16`.** This entry
#: used to end by excluding CR 715.3's Adventure, which this api refused with
#: a reason of its own: the engine's `Casting.targeting` was scoped to
#: `Layout.SPLIT`, so an Adventure was announced against the whole printing's
#: profile and a targeted Stomp came back "too many targets: 1 chosen where
#: the spell takes at most 0" while a targetless one resolved dealing no
#: damage. Engine commit fd28021 made the chosen face the discriminator on
#: every casting path (CR 601.3e: alternative characteristics "replace the
#: object's characteristics for this determination", the general rule CR
#: 709.3a and CR 715.3a both instance), so `spell_face` now accepts an
#: adventurer card's Adventure face too and `Action.target_slots` on that row
#: describes the Adventure rather than the printing's creature front.
#:
#: That is a widening of the accepted *value space* of a parameter that has
#: existed since this very version, with no request or response shape moved -
#: and this constant's own rule is "bump alongside any change to a tool's
#: request/response shape". A bump would make every `seatkit-15` MCP process
#: announce PROTOCOL MISMATCH and stop playing over a change that costs it
#: nothing: it already has the parameter, already forwards whatever
#: `Action.spell_face` string it read, and gains only that one more string now
#: works. The mismatch sentence exists for the opposite case - a build that
#: *cannot express* what the api now expects, which is why `seatkit-8`,
#: `seatkit-12` and `seatkit-15` itself were all bumps: each added a parameter
#: an older build had no way to send. Nothing here is unsendable by a
#: `seatkit-15` build. A newer build talking to an older api gets the old
#: api's refusal in its own words, which is diagnosable prose rather than a
#: silent wrong cast.
#:
#: `seatkit-14` is an **additive request** change and a **response** shape
#: change, and every half of it is one thing: handing a seat everything it
#: needs to *issue* its next action, not merely to choose one, in the answer
#: it has already been given.
#:
#: (1) **`available_actions.actions[].targets`.** Every entry that targets and
#: is not flatly unaffordable gains the legal candidates for each of its
#: requirement slots: `{understood, slots: [{slot, count, candidates,
#: truncated}], more_with}`, candidates as plain strings shaped
#: `"<uuid> <name> (<zone>, <controller>)"` or `"<player> (player)"` - the
#: exact spellings `targets` takes back, so a seat casts straight out of the
#: answer it just read. `Action.target_slots` was only ever the *shape* of a
#: requirement (the engine's own `TargetSlot` docstring points at
#: `Game.legal_targets` for the objects), so before this a seat holding a
#: legal, affordable, targeting action still had to spend a `battlefield_state`
#: round trip - and so a whole inference cycle - to find out what it could
#: name. `understood: false` carries no candidates and says why, never an
#: empty list, which would read as "nothing is legal"; a row with
#: `affordable: "no"` carries none either, which the new envelope key
#: `available_actions.targets_note` states once rather than every row
#: repeating.
#:
#: (2) **`board.battlefield_digest`.** One line per permanent, keyed by
#: controller: id, name, power/toughness, tapped, counters, summoning
#: sickness, what it is attached to, what it is attacking. `_action_answer`
#: already received the whole board and threw it away; ~62 bytes a permanent
#: is what it costs to stop doing that. `battlefield` STAYS in
#: `omitted_sections` - the digest is a summary of the section, not the
#: section - and a digest that will not fit its cap is replaced whole by a
#: pointer at `battlefield_state`, never emitted partially.
#:
#: (3) **Request, additive: `decide` gained `generation`.** Nothing else about
#: the call moved, and omitting it behaves exactly as before -
#: `DecideRequest.generation` has been `None`-means-skip since it was added,
#: `app.py`'s `decide` has enforced it with the right refusal text for as
#: long, and `seat_cli.py` has exposed `--generation` for as long. Only the
#: MCP tool had no parameter to send it with, so a diagnostic that already
#: existed server-side was unreachable from the one surface agents actually
#: call: a stale read earned the flat "no pending decision for you" (11
#: measured occurrences in the cluster's records table) instead of the
#: refusal that names both generations and says the resolution moved on.
#:
#: (4) **`pending_decision.answer_field` / `.answer_with`.** Every
#: `pending_decision` block - the state view's, the one an action's own answer
#: lifts to the top level, and the one an `input_required` result carries -
#: gained both keys. `answer_field` names the single tool parameter that
#: carries this kind's answer; `answer_with` is the whole call, paste-ready,
#: already carrying this question's own generation. The mapping they encode
#: (`decisions.TOOL_FIELD_FOR_KIND`/`TOOL_FOR_KIND`) disagrees with the
#: engine-facing field name on twelve of the twenty-four kinds and lived only in
#: `decide`'s own ~200-line docstring before this, which is exactly the
#: "how" thinking a seat had to do before it could answer at all - and where
#: it guessed wrong, the guess was a real parameter of `decide` accepted by
#: the tool and refused by the route ("this decision needs a yes/no answer
#: ('accept')", 2 measured occurrences).
#:
#: (5) **`available_actions.actions[].pays_with`.** The engine's `Action`
#: gained `pays_with` (`machines/cost.plan_mana_payment` in the engine, at
#: `4ad120c`): the tap plan `auto_tap` would actually execute for that cast,
#: one entry per source it would tap - `card_id`, `name`, `ability_index`,
#: `adds`, and `restriction` when that source's mana carries a CR 106.6
#: sentence. Present only on a `cast` action that owes mana and that the
#: engine has already said is payable (`affordable: "yes"`); absent
#: everywhere else, including on a payable cost the seat's own floating mana
#: already covers, where the honest answer is that nothing gets tapped.
#: Purely informational and never a request shape: nothing here asks a
#: caller to name mana sources back, and `mana_sources` is unchanged by this
#: entry - a seat spends its own reasoning on *which* of its sources a cast
#: eats ("this Bolt takes the Cavern of Souls I wanted for the
#: counterspell"), not on the mechanics of paying, which the engine already
#: does either way. The field reached `GET .../legal-actions` for free
#: (`schemas.ActionWithTargets` subclasses the engine's `Action` and passes
#: every field through untouched) and `mcp._compact_actions`/`_without_empty`
#: already dropped an empty list the same way they drop every other
#: empty/null key - so no code moved to carry it, and this paragraph is what
#: makes that fact into the standing contract rather than an accident an
#: unrelated refactor could quietly undo. An MCP process built before this
#: bump reads an answer whose `cast` entries carry a key it does not know and
#: goes on choosing mana sources the only way it ever could - by leaving
#: `mana_sources` empty and letting the engine pick - so the silent
#: misbehaviour this check exists to catch is a seat missing a reasoning cue
#: it did not know to look for, not a broken call.
#:
#: (6) **Advise mode: the action tools' answer shape, for an advisor uid
#: only.** `GET /api/seats/{uid}` now reports a `role` (`"seat"` or
#: `"advisor"`, wave 1), `Seats.seat_for` reads it - on every transport,
#: including the `--game`-pinned stdio branch, which did not consult that
#: endpoint at all before - and an advisor gets `Seat(advise=True)`. For such
#: a seat every *committing* POST is answered `{"proposed": true, "log_seq":
#: int, "summary": str, "outcome": ..., "state": ...}` instead of an action
#: outcome: the action is validated with `dry_run: true` where the request
#: shape has the field (exactly 7 of the 12 action shapes -
#: `DRY_RUN_SHAPES`), recorded as one `advice` ledger row, and never
#: performed. The other 5 shapes send no mutating request at all and are
#: marked `validated: false`. `run_action` stops before its auto-pass for an
#: advise seat (`held_priority: null`, `wake_reason` saying nothing moved),
#: `pass_until` is refused outright, and `declare_plan` returns the server's
#: own seat-only refusal. Nothing about a *seat* uid's answers moves.
#:
#: (7) **New api surface: `POST /api/games/{id}/advice` and
#: `POST /api/games/{id}/advice/{seq}/approve`** (`schemas.AdviceIn`,
#: `AdviceApproveIn`). Both record one ledger row and mutate no game.
#: `/advice` derives its own `summary` server-side from the request body it
#: is handed, so what a human reads can never disagree with what it would
#: send, and requires a non-blank `reasoning`; `/advice/{seq}/approve` is
#: human-uid only. The `advice` row is redacted to `{player}` for anyone but
#: its author (`visibility.redact_log_entry`) - a proposal names cards in
#: that player's hand.
#:
#: Items (6) and (7) are the *same* protocol version as (1)-(5) on purpose:
#: wave 1 (the advisor credential and its gate) and wave 2 (what the toolset
#: does with it) ship together, so there is no build in between for a
#: separate number to describe.
#:
#: An MCP process built before this bump neither sends `generation` nor knows
#: the new keys: it reads an answer whose action entries, `board` and
#: `pending_decision` carry keys it does not know, and goes on making the
#: extra round trip it was written to make - which is the silent,
#: slower-than-necessary behaviour this check exists to turn loud instead.
#:
#: What did NOT change, said plainly: `generation` on `decide` is the only
#: parameter this bump touches anywhere - additive, optional, and the sole
#: reason `contract/tools.json` moves at all. No tool lost or renamed a
#: parameter. Deliberately not folded in either: a `focus`/`for_action`
#: parameter to narrow which action's candidates come back. That shape was
#: considered and rejected - a seat must already know what it is about to do
#: in order to ask, which is exactly the question it was trying to answer.
#:
#: The api's own `GET .../legal-actions` grew `candidates=true` for this, and
#: that half is opt-in on purpose: the walk costs ~106 ms on a 28-permanent
#: board (`TargetRequirement.rejects` reaches `Game.characteristics_of`, and
#: `Game.computed_board` is uncached in the engine by CR 613.5's own
#: reasoning). A seat pays it once per action and saves a round trip;
#: the page, which polls the same endpoint every 1.2s and already has the
#: board on screen, does not ask and does not pay.
#:
#: `seatkit-13` is a **response** shape change: every mana source an action
#: tool offers now says what it actually makes and what it is allowed to pay
#: for. The engine's `Action` gained `produces`, `restriction` and
#: `restriction_understood`, so `available_actions` (and the `mana_sources`
#: block every action tool's answer carries) grew the same three fields, and
#: the api's own `ManaSource` grew `ability_index` to name *which* mana
#: ability of a multi-ability source is the one being described.
#:
#: `produces` is the printed production, not a board-resolved one - Cavern of
#: Souls reads "{1}" plus one of any colour because that is what the printing
#: says, and resolving it against the named creature type is the seat's job,
#: not this wire's. `restriction` carries the engine's own words for what the
#: mana may be spent on ("spend this mana only to cast a creature spell",
#: Cavern's chosen-type clause, Sunken Citadel's land-ability clause), and
#: `restriction_understood` says whether the engine parsed that clause or only
#: saw that one was printed - fail-closed, so a seat is never told an unread
#: restriction is absent.
#:
#: Before this a seat picking mana sources could not tell Delighted Halfling's
#: unrestricted mana from Cavern of Souls' creature-only mana, nor see that a
#: source it had just tapped was the reason its cast was refused: the tools
#: handed back a list of tappable permanents and nothing about what tapping
#: one would buy. An MCP process built before this bump reads an answer whose
#: `mana_sources` entries carry keys it does not know - which is the whole of
#: what this bump is, and the reason it is a **response** shape change and
#: nothing else.
#:
#: What did *not* change, said plainly so the next reader does not have to
#: check: the tool **request** shape is untouched, and `contract/tools.json`
#: is byte-identical across this bump because of it. `mcp.py` and
#: `seat_cli.py` both build `mana_sources` out of `sources_or_all`, which
#: returns a list of bare card ids parsed from a comma-separated string, so a
#: tool seat still cannot name an ability at all: on a two-mana-ability source
#: it names the permanent and the api picks the ability, exactly as before.
#: `ManaSource.ability_index` is reachable only through the HTTP API directly,
#: which today means the browser UI. Teaching the tools to name one is a
#: separate change to the request contract and its own bump - deliberately not
#: folded in here.
#:
#: `seatkit-12` is two shape changes at once, both found by one stuck
#: kubernetes seat that spent a whole turn failing to evoke Solitude.
#:
#: (1) **Request.** `cast` gained `choosing`, `alternative_cost`,
#: `sacrificing`, `discarding`, `exiling`, `tapping`, `delve` and `convoke`,
#: and `CastRequest` gained the four printed-additional-cost fields those
#: last need. Not one cost that names objects was reachable through the tool:
#: `CastRequest.choosing` had existed since Force of Negation's pitch and was
#: never exposed, `engine_api._drive_cast` dropped it entirely on the
#: `keyword` branch (which is the branch `legal-actions` and a hand card's
#: own `cast_options` both point a seat at), and CR 118.8a's printed
#: additional costs had no field on the request at all. The seat's own words:
#: "the cast tool has no parameter to specify which card to exile as the
#: alternative cost. Tried `targets`, `mana_sources`, and `exiling`
#: (undocumented) ... all rejected". Same reasoning as `seatkit-8`, which
#: closed exactly this gap for `activate`: an old MCP process has no
#: `choosing` parameter to forward however new the prompt telling it to is,
#: so the bump turns a silently-omitted field back into the PROTOCOL MISMATCH
#: sentence.
#:
#: (2) **Response.** Every action tool's answer (`cast`, `activate`, `pass`,
#: `decide`, `play_land`, `cycle`, `suspend`/`plot`/`foretell`,
#: `declare_attackers`/`declare_blockers`, `pass_until`) no longer carries the
#: whole board under `state`. It carries `outcome` first, then `wake_reason`,
#: `pending_decision`, a `board` block holding the spine, the stack, combat
#: and both players, then `available_actions` and `recent_log`;
#: `board.omitted_sections` names what was left out and `board
#: .read_the_board_with` points at `battlefield_state`. One `cast` answer had
#: reached 25,397 tokens - past the seat's own client's ceiling, so the agent
#: could not read the refusal the engine had spelled out and retried the same
#: illegal cast four times. `wait_for_priority` and `battlefield_state` are
#: unchanged: handing over the board is what they are for. An MCP process
#: built before this reads a response with no `state` key and shows a seat an
#: empty board rather than a narrowed one, which is precisely the silent
#: misbehaviour this check exists to make loud.
#:
#: `seatkit-11` (base `seatkit-9`; `seatkit-10` was claimed by another
#: unmerged branch, so this skips past it rather than colliding) added
#: `x_value` to the `activate` tool/CLI command, closing the gap a live game
#: found: Fiend Artisan's "{X}{B/G}, {T}, Sacrifice another creature: Search
#: your library for a creature card with mana value X or less..." had no way
#: to announce X at all, because `cast` already carried `x_value` and
#: `activate` did not - every activation of a cost with `{X}` in it silently
#: ran at the engine's own default, `x_value=0`, rather than refusing or
#: honouring what the seat actually asked for. `ActivateRequest.x_value` is
#: new, `engine_api.activate_ability` now threads it into
#: `Game.begin_activating`/`Game.activate_ability`, and refuses in words - the
#: engine's own `needs_x` answer, not a guess made here - when the ability's
#: own cost carries an `{X}` and none was named, rather than silently running
#: at zero. A request-shape change to a widely-used tool, the same
#: `seatkit-8` reasoning: an old MCP process built before this addition has
#: no `x_value` parameter to forward even if a newer prompt asked it to use
#: one, so the version bump is what turns that silent gap back into the
#: PROTOCOL MISMATCH sentence rather than a call that quietly omits X again.
#: `seatkit-10` (this repo's own numbering - picked deliberately past 8 and 9
#: to avoid a confusing collision: an unmerged branch had already taken this
#: constant to `seatkit-9` at the time this bump was written, and whichever
#: side lands second should reconcile to one higher than the other, not
#: retroactively fight over 8 or 9) is the T-something notice-plumbing wave:
#: `pass_priority`/`act`/every other mutating tool now carries a `notices`
#: key - `Game`'s own fail-closed notice records (19 lists,
#: `models/game.py:1148-1306`) that a resolving spell or ability's clause was
#: recognised but could not be read, attributed to the command that raised
#: them (`magic_cards_model_api.commands._attach_notices`) and redacted per
#: viewer (`visibility.redact_notices`). Before this bump a fail-closed
#: clause - Sheoldred's Edict-shaped, and every other card on the same
#: "recognised but unreadable" list - resolved doing nothing with no
#: indication anywhere in a seat's own tool result that the refusal had ever
#: happened; the engine already recorded why, this bump is what finally
#: hands that record to whoever asked. An MCP process built before it reads
#: a response missing `notices` entirely and silently treats every one of
#: these refusals as an ordinary no-op, same as before - not a hard failure,
#: but the exact silent-misbehaviour case this version check exists to turn
#: loud instead.
#:
#: `seatkit-9` merges two independent shape changes that landed on the same
#: base and were combined here: (1) `battlefield_state`'s per-card
#: `cast_options` now covers `Zone.HAND`, not only graveyard/exile, so a
#: hand card with a CR 118.9 keyword cost (evoke, dash, morph, megamorph,
#: disguise, bestow, warp's hand half) is badged on the poll instead of only
#: discoverable through the affordance endpoint. This is an additive
#: response field, the same shape of change `seatkit-5`'s `recent_log`
#: addition was, and that precedent - not an omission - is why it is bumped
#: alongside (2) rather than left to ride along unversioned: an MCP process
#: built before this sees the same silent gap `seatkit-5`'s docstring
#: describes, a hand that reads as carrying no alternative-cost options
#: rather than a hand that is missing a field it does not know to ask for.
#: (2) `activate`'s `sacrificing`/`discarding`/`exiling` parameters, below -
#: see that entry for what it closes. Two request/response shapes changed
#: between the same two points in history; one version bump covers both.
#:
#: `seatkit-8` added `sacrificing`/`discarding`/`exiling` to the `activate`
#: tool/CLI command, closing the gap a live game found: an activated ability
#: whose own cost names an object (Goblin Bombardment's "Sacrifice a
#: creature: ...") had no way to be paid at all, because
#: `ActivateRequest.sacrificing`/`.discarding` already existed on the request
#: schema (`engine_api.activate_ability` already threaded them into
#: `Game.begin_activating`) but neither seat surface exposed a way to set
#: them - every attempt failed with the engine's own honest, unreachable
#: refusal, "sacrifice needs 1 card(s) chosen, 0 given". A request-shape
#: change to a widely-used tool, per this constant's own rule: an old MCP
#: process built before this addition has no `sacrificing` parameter to
#: forward even if a newer prompt asked it to use one, so the version bump
#: is what turns that silent gap back into the PROTOCOL MISMATCH sentence
#: rather than a call that quietly omits the field again.
#:
#: `seatkit-7` replaced the `my_state` tool with `battlefield_state`, which
#: answers the same whole board when called with nothing but a uid and takes
#: two options to narrow it: `sections` (a comma-separated list of the state
#: view's own top-level keys) and `side` (`both`/`mine`/`opponent`, resolved
#: from the caller's own uid). The old name is gone outright rather than kept
#: as an alias, and this bump is what makes that safe to do: an MCP process
#: built before it serves `my_state` and has no `battlefield_state` at all,
#: so an agent driven by a prompt from after it would call a tool that does
#: not exist and read "Unknown tool" - a failure with no name on it. With the
#: bump, that same stale process refuses every call up front with the
#: PROTOCOL MISMATCH sentence naming which side is stale, which is exactly
#: what this check is for. An alias would not have helped either direction:
#: the stale process is stale in its *own* code, and nothing added here
#: reaches it (this process is spawned once and never reloads - see `mcp.py`).
#:
#: `seatkit-6` added the `declare_plan` tool/method (`POST .../plan`,
#: `schemas.DeclarePlanIn`). This one is not an optional-degrade case the way
#: earlier bumps mostly were (an older client missing a nicety, still able to
#: play): the backend gate this pays for, `records.require_plan`, already
#: refuses an agent seat's first mutating action of its own turn until a
#: `plan_declared` record exists for that turn - and it shipped *before* any
#: client could call the route that satisfies it. An MCP process built before
#: this bump has no `declare_plan` tool at all, so an agent seat driven by it
#: is refused, 422, on the very first action of every one of its own turns,
#: forever - not a degraded seat, a seat that cannot play. That is exactly
#: the silent-misbehaviour case this version check exists to turn into a
#: loud, named refusal instead of a mystery.
#:
#: `seatkit-5` put a `recent_log` on every answer that already carried a
#: state view (`my_state`, as `battlefield_state` was then called,
#: `wait_for_priority`, every action tool through `run_action`, `pass_until`)
#: and gave the `game_log` tool the `since` parameter the api's own
#: `GET .../log` has always had. "What happened since I last acted" and "what
#: can I do now" used to be two tool calls and two whole inference cycles -
#: `prompt.py` said so outright ("read `my_state`, read `game_log`") - and
#: they are one now. An MCP process from before this
#: simply does not carry the log, which reads to a seat as a game where
#: nothing ever happened between its own moves.
#:
#: `seatkit-4` (T10) gave every mutating tool a `reasoning` parameter - "why
#: are you doing this", in the seat's own words - required by the API for an
#: agent seat (refused 422 when it is missing) and optional for a human one.
#: An MCP process from before this omits the parameter entirely, so an agent
#: seat it drives would have every mutating call refused outright rather than
#: silently accepted with no reasoning recorded.
#:
#: `seatkit-3` removed `max_seconds` from every tool and command that carried
#: it - nothing blocks any more, so nothing was left for it to bound, and a
#: parameter that bounds nothing is a promise an MCP client cannot see
#: corrected (it receives no `description` on any parameter). It also gave
#: `pass_priority(until=...)`/`pass --until` a `resume` token, because that
#: run is poll-and-return now and spans several calls, and made that path
#: return `input_required` when it stops on a decision. An MCP process from
#: before this passes `max_seconds=` to tools that no longer take it.
#:
#: `seatkit-2` added the pregame tools (`mulligan`, `opening_hand_action`) and
#: the `pregame` block every state view now carries: a game booted from
#: decklists rests in CR 103.5's mulligan step until its seats declare, and an
#: MCP process from before this cannot drive one out of it - which looks, from
#: the seat's side, exactly like a game that never starts. Better a refusal
#: naming both versions.

_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)


#: Hex digits and dashes, at least six, with a digit or a dash among them - a
#: card id someone shortened or cut off. No printed card name has that shape
#: (one that did would need no letters past `f` and no spaces).
_ID_FRAGMENT = re.compile(r"^(?=.*[0-9-])[0-9a-f-]{6,}$", re.IGNORECASE)


def card_reference(value: str) -> dict[str, str]:
    """The request field a seat's `card` argument belongs in: `card_id` for
    an id, `card` for a name.

    An id fragment (`5609c7e2`) goes out as `card_id` too, not as a name: the
    API then refuses it as a malformed card id naming the full form
    (`app._validation_error`), where looking it up as a name could only say
    "no card named 5609c7e2" - true, and no help to a seat that meant an id.
    Shared by `seat_cli.py` and `mcp.py` so the two front ends split the same
    way."""
    stripped = value.strip()
    if _UUID.match(stripped) or _ID_FRAGMENT.match(stripped):
        return {"card_id": stripped}
    return {"card": value}


NO_SUCH_SEAT = (
    "that uid is no seat in this game. You cannot act, and you may see nothing - "
    "a seat uid is given to you when you are dispatched."
)

#: How many log entries ride along on an answer that already carries a state
#: view. A tail, not the history: `game_log` is still the tool for the whole
#: thing, and `recent_log["omitted"]` says when this tail dropped something so
#: a seat is never quietly told less than happened.
RECENT_LOG_ENTRIES = 15

#: The fields a ride-along log entry keeps. Deliberately NOT the whole entry:
#: `audit.record` stamps every row with a full-information `snapshot` of the
#: board and with `legal_actions_before`, the enumerated action pool of that
#: moment - so fifteen whole entries would be fifteen more board states and
#: fifteen more action pools bolted onto an answer that already carries the
#: current one of each. That is not a token-trimming judgement (payload size
#: buys no latency here); it is what a log *tail* is for. A seat asking "what
#: has happened since I last acted" is asking for the narrative, and the
#: snapshots are still one `game_log` call away, unchanged.
LOG_HEADLINE_FIELDS = ("seq", "ts", "action", "detail", "turn", "step", "reasoning")


def log_headline(entry: dict[str, Any]) -> dict[str, Any]:
    """One log entry as the narrative line a ride-along tail carries - the
    `LOG_HEADLINE_FIELDS` that are present, and nothing invented for one that
    is not."""
    return {field: entry[field] for field in LOG_HEADLINE_FIELDS if field in entry}


def _log_unavailable(since: int, reason: str) -> dict[str, Any]:
    """`recent_log`'s answer when the call itself failed: an empty tail that
    says so, rather than one a reader would take for "nothing happened"."""
    return {
        "entries": [],
        "last_seq": since,
        "omitted": 0,
        "log_error": (
            f"{reason} - this is NOT 'nothing has happened': the log could not be "
            "fetched at all. Call game_log, or call again."
        ),
    }


#: How often `_call_watching_for_self_decision` re-fetches state while one
#: mutating call of its own is genuinely in flight on another thread - the
#: only loop in this module that still polls at all, and it polls for the
#: duration of a request it is already waiting on rather than for anything to
#: happen at the table. Small: it has no condition variable to be woken by,
#: only "check the board again". Nothing else here sleeps: `block_until_wake`,
#: `wait_for_priority` and `pass_until` are all poll-and-return.
POLL_SECONDS = 0.2

#: The HTTP client read timeout every `Seat`/`Seats` builds with.
#:
#: This used to be derived from the server's own worst-case block
#: (`resolve_client_timeout`, since removed): a mutating call
#: (`cast`/`activate`/`attack`/`pass-priority`/`resolve-top`/`advance`)
#: crossing a live decision question used to block *inside that one
#: request*, in `Game.ask`, for up to the server's own
#: `decision_timeout_seconds` - and a client-side timeout shorter than that
#: turned a legitimate hold into a false "the action failed". That hazard is
#: gone, not merely mitigated: no mutating request blocks on a live decision
#: any more (`commands.py`'s pause-and-resume) - a question with no scripted
#: answer returns immediately instead of parking the request - so there is
#: no longer a server-side block for a client timeout to be shorter than.
#: `CLIENT_TIMEOUT_SECONDS` is just a generous, fixed bound against ordinary
#: network jitter and a slow deployment, the same as any other HTTP client.
CLIENT_TIMEOUT_SECONDS = 30.0

#: State bodies `Seats.state_cache` keeps: a finished game that is never polled
#: again must not stay for the life of the process.
STATE_CACHE_MAX = 32

#: Shown in place of a raised exception whenever a request genuinely times
#: out waiting for an answer (`httpx.ReadTimeout`/`WriteTimeout`/`PoolTimeout`
#: - a request that was sent, unlike a bare connection failure). The action
#: may already have been performed server-side, so this must never read like
#: an ordinary refusal (`run_action` checks for it before its normal
#: "refused" branch) and must never invite a blind retry, which is exactly
#: the duplicate-action hazard this exists to prevent.
#: The `httpx` timeout flavours that mean "a request was sent and we do not
#: know what happened to it" - as opposed to `httpx.ConnectTimeout`/
#: `ConnectError`, which mean the request never left this process, so there
#: is nothing that could have landed server-side. Only these get the
#: `UNKNOWN_OUTCOME` treatment; a plain connection failure keeps its
#: existing, unambiguous "could not reach the API" message.
_AMBIGUOUS_TIMEOUTS = (httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout)

UNKNOWN_OUTCOME = (
    "TIMED OUT waiting for an answer - the outcome of this call is UNKNOWN. "
    "The action may already have gone through on the server even though "
    "this call never got a response. Do NOT retry it blindly: call state "
    "(or read the game log, e.g. its last log_seq) to see what actually "
    "happened first, then decide what to do from that - never from this "
    "timeout alone."
)


# ------------------------------------------------------------- advise mode --
#
# An advisor is a *role of the uid*, not a separate toolset: a buddy pod is
# the seat Job with a different uid, gets the same 19 MCP tools an opponent
# pod gets, and nothing about its dispatch (no CLI flag, no MCP config, no new
# Job placeholder) says which it is. `GET /api/seats/{uid}` does - `role` is
# `"seat"` or `"advisor"` - and `Seats.seat_for` turns that into
# `Seat(advise=True)`.
#
# Everything the role changes is enforced in `Seat._advise_answer`, because
# `Seat.call`/`Seat.call_json` are the one place every HTTP request this
# module makes leaves. Enforcing it per tool would mean 19 places to forget
# it, and the 20th tool written next month would not be covered at all.
#
# The server refuses an advisor's mutating POST anyway (`game_access.py`), so
# none of this is the only line of defence - but "refused, one action at a
# time, with nothing to say why" is a useless thing to hand an agent, and the
# gate's own `dry_run: true` carve-out is exactly as wide as the request
# shapes that *have* that field. See `DRY_RUN_SHAPES` for why that matters.

#: Every game-mutating action path a seat's own tools POST to, and the request
#: shape each one takes (`schemas.py`) - the three CR 116.2 special actions
#: share `SpecialActionRequest`.
#:
#: Frozen here, and pinned against `openapi.json` by
#: `tests/test_advise_mode.py`, so the split below cannot drift silently: a
#: shape that gains or loses `dry_run` changes which of an advisor's calls get
#: validated before they are proposed, and - far worse - which of them would
#: start being *sent*.
ACTION_REQUEST_SHAPES: dict[str, str] = {
    "actions/activate": "ActivateRequest",
    "actions/attack": "AttackRequest",
    "actions/cast": "CastRequest",
    "actions/concede": "ConcedeRequest",
    "actions/crew": "CrewRequest",
    "actions/station": "StationRequest",
    "actions/cycle": "CycleRequest",
    "actions/equip": "EquipRequest",
    "actions/level-up": "LevelUpRequest",
    "actions/reconfigure": "ReconfigureRequest",
    "actions/declare-blockers": "DeclareBlockersRequest",
    "actions/foretell": "SpecialActionRequest",
    "actions/pass-priority": "PassPriorityRequest",
    "actions/play-land": "PlayLandRequest",
    "actions/plot": "SpecialActionRequest",
    "actions/suspend": "SpecialActionRequest",
    "actions/turn-face-up": "TurnFaceUpRequest",
    "actions/companion": "CompanionRequest",
    "actions/unlock-door": "UnlockDoorRequest",
    "advance": "AdvanceRequest",
    "decide": "DecideRequest",
}

#: The dry-run-carrying shapes of those that carry `dry_run` - the ones an advisor can ask
#: the engine to *validate* before proposing, against an isolated probe copy
#: of the game (`engine_api.dry_run_copy`) that commits nothing.
#:
#: The other 5 (`DecideRequest`, `DeclareBlockersRequest`,
#: `PassPriorityRequest`, `ConcedeRequest`, `AdvanceRequest`) are the
#: dangerous case, and the reason this set is a frozen constant rather than a
#: runtime check. `game_access._advisor_may` authorises a POST whose raw body
#: says `dry_run: true`; a shape with no such field either drops it as an
#: unknown key or refuses the body outright, and then the route commits for
#: real. So an advise `Seat` must never lean on that carve-out for these five:
#: it sends **no mutating request at all** for them, builds the proposal from
#: `available_actions` instead, and marks it `validated: false`.
DRY_RUN_SHAPES = frozenset(
    {
        "ActivateRequest",
        "AttackRequest",
        "CastRequest",
        "CrewRequest",
        "StationRequest",
        "CycleRequest",
        "EquipRequest",
        "LevelUpRequest",
        "ReconfigureRequest",
        "PlayLandRequest",
        "SpecialActionRequest",
        # FD5 (5): turn_face_up/bring_companion, CR 116.2 special actions
        # with a real payment to probe, the same shape every other one here
        # already gets.
        "TurnFaceUpRequest",
        "CompanionRequest",
        # CR 709.5e: unlock_door, a Room's own unlock cost, the same real
        # payment to probe.
        "UnlockDoorRequest",
    }
)

#: The POST paths an advise `Seat` sends exactly as a seat would. All four are
#: ways of *saying* something about a game rather than doing something to it,
#: and the server already decides which of them an advisor may use: `/advice`
#: is advise mode's own channel (proposing through it must not recurse),
#: `/report` files a problem, `/plan`/`/reflection` are seat-only - their
#: own refusal is the honest answer to give, not a proposal dressed up as one -
#: and `/script-runs` is the play-script runner reporting a buddy's advise run
#: (`game_access.ADVISOR_POST_SUFFIXES` lets an advisor post it).
ADVISE_PASSTHROUGH_SUFFIXES = ("/advice", "/report", "/plan", "/reflection", "/script-runs")

#: Why an advise `Seat` cannot run an auto-pass. A `pass_until` run gives up
#: priority over and over until a named point in the turn - which is not
#: advising, it is playing: the seat it advises would arrive at its own next
#: window to find the turn already spent.
ADVISE_NO_PASS_UNTIL = (
    "advisors propose one action at a time and never a pass - a run that keeps "
    "passing priority until a named step is driving the game, not advising "
    "it, and the seat you advise is the one who gets to decide whether its "
    "turn is over"
)

#: What an advise `Seat` says in place of `run_action`'s wake reason. There is
#: nothing to wake for: nothing was performed, priority never moved, and the
#: board below is the same board the proposal was built against.
ADVISE_WAKE_REASON = (
    "proposed, not performed: this is recorded in the game log for the seat "
    "you advise to approve or ignore. Nothing has moved - it is still their "
    "move, and you still hold no priority of your own"
)

ADVISE_NO_STOPS = (
    "you are an advisor: the stops belong to the seat you advise, and only that seat "
    "reads or sets them"
)

NO_OWN_MAIN_STOP = (
    "no own main phase is ticked: `something` can run past your land drop and main-phase casts"
)

#: The same, for a call that recorded no proposal (a pass, a refusal, a draft).
ADVISE_NOTHING_PROPOSED = (
    "nothing was proposed or performed: see outcome. Nothing has moved - it is "
    "still their move, and you still hold no priority of your own"
)

#: The most characters an advisor's `reasoning` may run to - the rationale a
#: human reads in the buddy panel. Kept equal by hand to the api's
#: `schemas.ADVICE_REASONING_MAX_CHARS` (this module cannot import the api's
#: package once the repos split); `tests/test_advise_mode.py` pins the two.
ADVICE_REASONING_MAX_CHARS = 240
#: The `type` of the refusal an overlong rationale gets, on both sides.
REASONING_TOO_LONG = "reasoning_too_long"

#: What an advise seat's pass answers: nothing is recorded or staged.
ADVISE_PASS_NOT_SHOWN = "a pass is not shown; wait for the next choice"

#: Why `Seat.stage_advice` refuses a non-advise seat (S2 A6). A seat already
#: wakes for its own real moments (`compute_wake_reason`) and drives the game
#: itself rather than proposing to it, so there is nothing here for it to
#: stage a draft toward - the same "refused outright, clearly" shape
#: `ADVISE_NO_PASS_UNTIL` gives the opposite misuse.
STAGE_ADVICE_ADVISOR_ONLY = (
    "stage_advice is for an advisor only: a seat drives the game directly and "
    "has no proposal to hold back for later, so there is no draft for it to stage"
)

#: `mcp.wait_for_priority`'s refusal when a non-advisor uid passes
#: `wake_to_draft=True` (S2 A6) - the mirror image of `STAGE_ADVICE_ADVISOR_ONLY`.
WAKE_TO_DRAFT_ADVISOR_ONLY = (
    "wake_to_draft is for an advisor only: a seat already wakes the moment it "
    "holds priority, and there is no draft for a seat to prepare ahead of that - "
    "leave wake_to_draft unset"
)

#: Why `Seat.stage_advice` refuses while the game is still in CR 103's
#: pregame (review fix 4, 2026-09-14). `serialize.py` has no `Turn` to read a
#: step or a `turns_taken` from before CR 103.8's first turn begins, so a
#: window staged here stamps `stamped_turns_taken: None` - and `draft_window_
#: status`'s "after" check, keyed on comparing that stamp to the board's
#: current `turns_taken`, never fires for a `None` stamp (its own guard reads
#: "stamped_turns_taken is not None"). A draft staged before the game starts
#: therefore never goes stale on its own: it sits `"held"` forever, and
#: `wake_to_draft` - which stands aside the moment a draft is staged at
#: all - never wakes the advisor again either. There is nothing useful to
#: stage yet regardless: CR 103.5's mulligans and CR 103.6's opening-hand
#: actions have no step or active player for a window to even mean, so this
#: is refused outright rather than left to produce a draft that could never
#: expire.
STAGE_ADVICE_PREGAME = (
    "stage_advice cannot arm a window before the game has started: the pregame "
    "(mulligans, opening-hand actions) has no turn or step for a window to mean, "
    "and a draft staged here would never be able to go stale on its own - wait "
    "for the first turn to begin"
)


def _overlong_rationale(reasoning: Any) -> dict[str, Any] | None:
    """The typed refusal for an advisor rationale over
    `ADVICE_REASONING_MAX_CHARS`, or `None` when it fits."""
    said = str(reasoning or "").strip()
    if len(said) <= ADVICE_REASONING_MAX_CHARS:
        return None
    return {
        "allowed": False,
        "type": REASONING_TOO_LONG,
        "max_chars": ADVICE_REASONING_MAX_CHARS,
        "reason": (
            f"{REASONING_TOO_LONG}: reasoning is {len(said)} characters and an advice "
            f"rationale is capped at {ADVICE_REASONING_MAX_CHARS}: shorten it to one or "
            "two plain sentences and propose again. Nothing was proposed."
        ),
    }


#: The reason carried by a proposal nobody validated - the 5 shapes with no
#: `dry_run` to ask with. Said out loud in the answer *and* recorded in the
#: ledger row (`validated: false`), because "the engine agreed this is legal"
#: and "seatkit thinks this is the shape of a legal action" are different
#: claims and a human approving one should know which they were handed.
ADVISE_UNVALIDATED_REASON = (
    "NOT validated: this action's request shape has no `dry_run`, so there "
    "is no way to ask the engine whether it is legal without actually doing "
    "it - and an advisor never does. The proposal was built from "
    "`available_actions` below; the seat you advise will find out for certain "
    "when it sends it"
)


def _action_key(path: str) -> str | None:
    """Which `ACTION_REQUEST_SHAPES` entry `path` names, or `None` for a path
    that is not one of them. Matched on the tail, so it is independent of the
    game id in the middle and of whichever router owns the route."""
    tail = path.rstrip("/")
    for key in ACTION_REQUEST_SHAPES:
        if tail.endswith("/" + key):
            return key
    return None


def _status_line(status: int | None) -> str:
    """The first line of `Seat.call`'s text answer. `None` is the ambiguous
    timeout case, which has no status to report - see `UNKNOWN_OUTCOME`."""
    return "HTTP TIMEOUT" if status is None else f"HTTP {status}"


def _reason_from_detail(detail: Any) -> str:
    """A human sentence out of whatever shape a non-2xx body's `detail`
    carries. Every exception handler in `app.py` writes `detail` as a plain
    string except the two shaped like a pydantic validation error
    (`RequestValidationError`, and `records.MissingReasoning`'s own handler,
    which mirrors that shape on purpose) - `detail: [{"loc", "msg", "type"},
    ...]`. The `msg` in there is the actual sentence a human wrote (an agent
    seat's own missing-`reasoning` explanation, say) - what a caller needs,
    not the list wrapping it, which is what `str(detail)` alone would hand
    back."""
    if isinstance(detail, str):
        return detail
    if isinstance(detail, list):
        msgs = [
            str(error["msg"]) for error in detail if isinstance(error, dict) and error.get("msg")
        ]
        if msgs:
            return "; ".join(msgs)
    return str(detail)


def _normalise_non_2xx(status_code: int, parsed: Any, text: str) -> dict[str, Any]:
    """A non-2xx response body, turned into the same tri-state-safe shape
    every `call_json` caller already checks with `_refused`/`_paused`/
    `_unknown_outcome` - never left in whatever raw shape the failing
    handler happened to write, which is exactly what let a 422 read as a
    completed action (see `call_json`'s own docstring).

    A body that already carries its own `allowed`
    (`commands.DecisionInProgressError`'s 409, `app.py`) is trusted and
    returned unchanged - it is already the shape this function would
    otherwise build. Every other 4xx is a request the server never acted on
    at all (refused before any command ran, same as `records.
    require_reasoning`'s 422), so it becomes an ordinary refusal, `reason`
    pulled out of whatever `detail` shape the body carried.

    A 5xx is the one status class kept out of that: unlike a 4xx, the
    request may genuinely have started running server-side before the
    server itself failed partway through, so this is not the same claim a
    4xx refusal makes ("nothing happened") - it gets the same honest
    `unknown_outcome` shape an ambiguous transport timeout already does, see
    `UNKNOWN_OUTCOME`, rather than a refusal a caller would wrongly trust as
    "still your move"."""
    base = parsed if isinstance(parsed, dict) else {}
    if "allowed" in base:
        return base
    reason = (
        _reason_from_detail(base["detail"]) if "detail" in base else f"HTTP {status_code}: {text}"
    )
    if status_code >= 500:
        return {
            **base,
            "allowed": False,
            "reason": f"{UNKNOWN_OUTCOME} (HTTP {status_code}: {reason})",
            "unknown_outcome": True,
        }
    return {**base, "allowed": False, "reason": reason}


def api_trouble(http: httpx.Client, api: str) -> str | None:
    """`None` when `api` is reachable and running this process's own
    `PROTOCOL_VERSION`; otherwise the clear, actionable message a tool call
    should return in place of doing anything - never an exception, because
    the caller here is a long-lived MCP process and the thing being checked
    (the API) is restarted far more often than it is (once per playtest
    game, per this module's `PROTOCOL_VERSION` docstring).

    `http` is the caller's own `httpx.Client` (`Seat.http`/`Seats.http`), not
    a fresh one, so this goes through whatever transport the caller is
    already using - tests point it at an in-process `TestClient` by
    monkeypatching `httpx.Client`; a bare module-level `httpx.get` would
    silently skip that and hit the real network instead.
    """
    try:
        health = http.get("/api/health").json()
    except httpx.HTTPError as exc:
        return f"the game server is not reachable at {api}: {exc}"
    except ValueError:
        return f"the game server at {api} did not answer /api/health with JSON"
    reported = health.get("protocol_version")
    if reported != PROTOCOL_VERSION:
        return (
            f"PROTOCOL MISMATCH - refusing this call: this MCP server speaks "
            f"{PROTOCOL_VERSION!r} but the API at {api} reports {reported!r}. "
            "One of the two is running stale code - most likely this MCP "
            "process, since it is spawned once and never reloads (see this "
            "module's PROTOCOL_VERSION docstring). Restart the stale one "
            "before trusting anything it returns."
        )
    return None


class HypotheticalFactsUnavailable(RuntimeError):
    """`Seat.hypothetical_facts()` could not read a real answer: a non-200
    status, or a 200 whose body is not JSON (D2). Carries `status`, the HTTP
    status code the response actually carried, so a caller can say which -
    never `{}`, which a `count {unlocks: true} == 0` condition (or any
    other selector reading these facts) would read as a real, empty answer
    rather than as this call having failed."""

    def __init__(self, status: int) -> None:
        self.status = status
        super().__init__(f"hypothetical facts unavailable (HTTP {status})")


class Seat:
    """One player's proxy onto the running game."""

    def __init__(
        self,
        player: str,
        uid: str,
        api: str,
        game_id: str | None,
        timeout: float | httpx.Timeout | None = None,
        *,
        advise: bool = False,
        wake_signatures: dict[str, Any] | None = None,
        advice_drafts: dict[str, Any] | None = None,
        advice_draft_locks: dict[str, threading.Lock] | None = None,
        state_cache: dict[tuple[str, str, bool], tuple[str, bytes]] | None = None,
    ) -> None:
        self.player = player
        self.uid = uid
        self.api = api.rstrip("/")
        self._game_id = game_id
        #: Advise mode: this uid is an *advisor* of `player` rather than
        #: `player`'s own seat (`GET /api/seats/{uid}`'s `role`, read by
        #: `Seats.seat_for` - never a flag a caller sets by hand, and never
        #: anything the agent holding this uid gets to choose).
        #:
        #: It reads exactly what `player` reads (the server resolves an
        #: advisor uid to that username - `visibility.resolve_viewer`) and it
        #: never moves the game: every committing POST becomes a proposal
        #: instead (`_advise_answer`), `run_action` stops before its auto-pass
        #: and `pass_until` is refused outright.
        self.advise = advise
        #: `timeout` is normally `Seats.http.timeout` - `Seats.seat_for`
        #: passes it down so the many `Seat` objects it mints all share one
        #: value. `None` (a `Seat` built directly, outside `Seats`) falls
        #: back to the same fixed default.
        if timeout is None:
            timeout = CLIENT_TIMEOUT_SECONDS
        self.http = httpx.Client(base_url=self.api, timeout=timeout)
        # Belt and suspenders, as a bare float (see `Seats.__init__`'s same
        # comment on why not `httpx.Timeout(...)`): tests monkeypatch
        # `httpx.Client` itself to hand back a fresh `TestClient` that
        # ignores every constructor argument including `timeout`, so the
        # line above alone would silently leave that client on its own
        # unrelated default. A real `httpx.Client` already has this timeout
        # from the constructor; re-setting it is a no-op there.
        self.http.timeout = timeout.read if isinstance(timeout, httpx.Timeout) else timeout
        #: P4: the newest ledger position this seat has actually been shown -
        #: `recent_log`'s own `last_seq`, which every `run_action` answer
        #: carries back to the caller. `None` until this seat has read the
        #: log even once, which is the "name no board" default every caller
        #: had before `expected_seq` existed.
        #:
        #: It lives on the `Seat` on purpose: an MCP action tool must not
        #: grow a parameter for this. An agent reasoning about a sequence
        #: number is an agent spending a decision on bookkeeping, and it
        #: would get it wrong (the number it would reach for is whatever it
        #: last saw in a transcript, not what it last read). The seat has the
        #: fact already and hands it over without being asked.
        self.last_seq: int | None = None
        #: Called with the outcome of every pass this seat makes that the
        #: server accepted (`call_json`): the one place every pass - `pass`,
        #: `pass_until`, an action's auto-pass or `then_pass`, a script's
        #: moves, a background run - goes through. `mcp._guarded` hangs the
        #: baton's end-of-window tracking here.
        self.on_pass: Callable[[Any], None] | None = None
        #: Armed by `send_expected_seq_once`, consumed by the very next
        #: mutating `call_json`. One-shot rather than sticky, because the
        #: action itself moves the ledger: `run_action`'s auto-pass, sent
        #: after that action landed, would be stale by construction if this
        #: stayed armed.
        self._expect_seq_once: int | None = None
        #: `uid` -> the `board_signature` this seat last saw on a genuine
        #: wake, read and written by `block_until_wake` alone. `Seats.seat_for`
        #: mints a brand new `Seat` on every single tool call (only the
        #: `(player, role, game_id)` lookup persists, on `Seats` itself), so
        #: this dict is handed down from there rather than owned outright: an
        #: instance attribute on this ephemeral `Seat` would reset to nothing
        #: on the very next call and could never remember anything across
        #: separate MCP tool invocations, which is exactly the case that
        #: matters (see `block_until_wake`). A bare `Seat` built directly
        #: (tests, `seat_cli`'s one-shot process) gets its own private dict -
        #: correct there too, since nothing else ever calls in with the same
        #: uid for it to share.
        self._wake_signatures: dict[str, Any] = (
            wake_signatures if wake_signatures is not None else {}
        )
        #: `uid` -> this advisor's staged draft (S2 A6), shared by reference
        #: into every `Seat` this uid mints - the same reason `_wake_signatures`
        #: is shared rather than owned: `Seats.seat_for` mints a brand new
        #: `Seat` on every tool call, so a draft armed by `stage_advice` on one
        #: call has to survive to be filled in by the next. Two shapes live at
        #: this key: `{"window": ..., "action": None}` once `stage_advice` has
        #: armed a window but no committing call has landed yet, and the same
        #: dict with `"action"` filled in (plus `"opponent_signature"`/
        #: `"drafted_at_seq"`) once one has - see `_advise_answer` and
        #: `resolve_advice_draft`. A bare `Seat` built directly (tests,
        #: `seat_cli`'s one-shot process) gets its own private dict, exactly
        #: as `_wake_signatures` does.
        self._advice_drafts: dict[str, Any] = advice_drafts if advice_drafts is not None else {}
        #: `uid` -> the lock `resolve_advice_draft` claims before reading and
        #: posting that uid's draft (review fix 5, 2026-09-14). Shared by
        #: reference the same way `_advice_drafts` is - a lock owned by one
        #: short-lived `Seat` would guard nothing, since sync MCP tools each
        #: run in their own thread against a freshly minted `Seat` (`Seats.
        #: seat_for`) and it is exactly two of THOSE racing this is for.
        self._advice_draft_locks: dict[str, threading.Lock] = (
            advice_draft_locks if advice_draft_locks is not None else {}
        )
        #: `(game_id, uid, include_contents)` -> the last state's `(ETag, body)`,
        #: shared by reference from `Seats` like `_wake_signatures`.
        self._state_cache = state_cache if state_cache is not None else {}
        #: The HTTP status of the latest `fetch_state`, read by `game_gone`.
        self.last_state_status: int | None = None

    def send_expected_seq_once(self, seq: int | None) -> None:
        """Arm the next mutating call this seat makes to name `seq` as the
        board it was decided against (`schemas.BoardRead.expected_seq`).

        Consumed by that one call and no other - see `_expect_seq_once`.
        `None` disarms, which is what a seat that has never read the log
        stays at."""
        self._expect_seq_once = seq

    def _with_expected_seq(self, method: str, body: dict[str, Any] | None) -> Any:
        """`body` with the armed `expected_seq` folded in, and the arming
        spent. Only a POST spends it: a read or a change of the seat's stops
        is no action to name a board for."""
        if method.upper() != "POST":
            return body
        seq = self._expect_seq_once
        self._expect_seq_once = None
        if seq is None:
            return body
        return {**(body or {}), "expected_seq": seq}

    def game_id(self) -> str:
        """The game to play: the one given, or the only live one."""
        if self._game_id is None:
            games = self.http.get("/api/games").json()["games"]
            if not games:
                raise RuntimeError("no live game on the API - start one first")
            self._game_id = games[0]["game_id"]
        return self._game_id

    def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> str:
        """One API call; the answer as text, HTTP errors included as text.

        Every call carries this seat's uid as a query parameter. The server
        is authoritative for hidden information (`visibility.py`): any answer
        that carries a state view is already filtered to this uid by the time
        it gets here. This only trims image URLs, pure token weight with no
        bearing on what may be seen.

        For an advise `Seat` a committing POST never leaves this method as
        itself - see `_advise_answer`, which is asked first and, when it
        answers, has already recorded the proposal this returns instead.
        """
        advised = self._advise_answer(method, path, body)
        if advised is not None:
            status, payload = advised
            if isinstance(payload, dict):
                _trim_images(payload)
            return f"{_status_line(status)}\n{json.dumps(payload, indent=1, sort_keys=True)}"
        try:
            response = self.http.request(method, path, json=body, params={"uid": self.uid})
            try:
                parsed = response.json()
            except ValueError:
                return f"HTTP {response.status_code}\n{response.text}"
            if isinstance(parsed, dict):
                _trim_images(parsed)
            return f"HTTP {response.status_code}\n{json.dumps(parsed, indent=1, sort_keys=True)}"
        except _AMBIGUOUS_TIMEOUTS as exc:
            return f"HTTP TIMEOUT\n{UNKNOWN_OUTCOME} ({exc})"
        except httpx.HTTPError as exc:
            return f"could not reach the API: {exc}"

    def stops(self) -> dict[str, Any]:
        """The steps this seat has ticked, `{"stops": {step: side}}`."""
        if self.advise:
            return {"allowed": False, "reason": ADVISE_NO_STOPS}
        return self.call_json("GET", f"/api/games/{self.game_id()}/stops")

    def set_stops(self, stops: dict[str, str]) -> dict[str, Any]:
        """Replace them all; a step left out is off."""
        if self.advise:
            return {"allowed": False, "reason": ADVISE_NO_STOPS}
        answer = self.call_json("PUT", f"/api/games/{self.game_id()}/stops", {"stops": stops})
        ticked = answer.get("stops")
        mains = ("precombat_main", "postcombat_main")
        if ticked is not None and not any(ticked.get(s) in ("mine", "both") for s in mains):
            answer["warning"] = NO_OWN_MAIN_STOP
        return answer

    def call_json(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        capture_draft: bool = True,
    ) -> Any:
        """Like `call`, but the parsed JSON body rather than text - what
        `run_action` needs to inspect whether an action was refused.

        A timeout that arrives *after* the request was sent
        (`_AMBIGUOUS_TIMEOUTS`) is reported the same shape as an ordinary
        refusal (`{"allowed": False, ...}`) so every existing caller's
        dict-merging keeps working, but carries `unknown_outcome: True` so
        `run_action` can tell "the server said no" apart from "we never
        heard back" and word its answer accordingly - see `UNKNOWN_OUTCOME`.
        A connection failure *before* anything was sent is not this kind of
        ambiguity (nothing to have landed) and is left to raise, same as
        before, for `_guarded`/`api_trouble` to report as "unreachable".

        **Every non-2xx response is normalised too** (`_normalise_non_2xx`) -
        this used to return `response.json()` regardless of status, so a 422
        from `records.require_reasoning` (a well-formed request refused
        before it ever reached the engine) came back as FastAPI's bare
        validation shape, `{"detail": [...]}`: no `allowed`, no `paused`, no
        `unknown_outcome`, which `_refused`/`_paused`/`_unknown_outcome` all
        missed and `run_action` read as a completed action. See this
        module's own defect writeup (2026-09-08) for the live reproduction.

        For an advise `Seat` a committing POST is answered by
        `_advise_answer` - asked before `expected_seq` is folded in, so the
        body recorded in the proposal is the one the human's own client will
        post rather than one naming a board position somebody else read.

        `capture_draft` (S2 A6 review fix 3, 2026-09-14): whether this call
        may be captured into a `stage_advice`-armed empty window rather than
        proposed right away. Defaults true - every ordinary caller (an MCP
        action tool, a CLI action command) IS the "next committing call" a
        staged window is waiting to be filled in by. `playscripts.runtime.
        _advise` passes `False`: a script run's own proposal is for *right
        now*, not the future window a draft is staged toward, and capturing
        it there swallowed the script's own move - the runtime read the
        resulting `{"drafted": True, ...}` shape as a refusal, since it
        never carries the `proposed` key a real proposal answer does.
        """
        advised = self._advise_answer(method, path, body, capture_draft=capture_draft)
        if advised is not None:
            return advised[1]
        body = self._with_expected_seq(method, body)
        answer = self._request_json(method, path, body)[1]
        if (
            self.on_pass is not None
            and method.upper() == "POST"
            and path.endswith("/actions/pass-priority")
            and not _refused(answer)
            and not _unknown_outcome(answer)
        ):
            self.on_pass(answer)
        return answer

    def _request_json(
        self, method: str, path: str, body: dict[str, Any] | None
    ) -> tuple[int | None, Any]:
        """`(status, body)` for one request, the body already normalised into
        the tri-state shape `call_json` promises. `status` is `None` for the
        ambiguous-timeout case, which never had one.

        Split out of `call_json` so `_advise_answer` can make requests of its
        own (the `dry_run` probe, the `/advice` record) through exactly the
        same normalisation as every other call, and still report the real
        status code back to `Seat.call`'s text form."""
        try:
            response = self.http.request(method, path, json=body, params={"uid": self.uid})
        except _AMBIGUOUS_TIMEOUTS as exc:
            return None, {
                "allowed": False,
                "reason": f"{UNKNOWN_OUTCOME} ({exc})",
                "unknown_outcome": True,
            }
        try:
            parsed = response.json()
        except ValueError:
            parsed = None
        if response.status_code >= 400:
            return response.status_code, _normalise_non_2xx(
                response.status_code, parsed, response.text
            )
        if parsed is None:
            return response.status_code, {
                "allowed": False,
                "reason": f"HTTP {response.status_code}: {response.text}",
            }
        return response.status_code, parsed

    def _advise_answer(
        self, method: str, path: str, body: dict[str, Any] | None, *, capture_draft: bool = True
    ) -> tuple[int | None, Any] | None:
        """`None` when this request may be sent as it is; `(status, answer)`
        when this is an advise `Seat` making a committing call, in which case
        the proposal has already been recorded by the time this returns.

        The one choke point advise mode is enforced at - `call` and
        `call_json` both ask it, and between them they are every HTTP request
        this module makes. The order of the guards below is the contract:

        1. **Not an advise seat, or not a POST.** Sent. A read is a read, and
           an advisor reads exactly what its human reads.
        2. **A path that is a channel for saying something**
           (`ADVISE_PASSTHROUGH_SUFFIXES`). Sent. `/plan` and `/reflection`
           are seat-only and the server's own refusal is the right answer to
           hand back; `/report` is allowed; `/advice` is this method's own
           output and must not recurse.
        3. **A body that already says `dry_run: true`.** Sent. That is
           already a question rather than a move - an advisor probing the
           engine on purpose gets exactly what a seat would.
        4. **A pass.** Nothing is sent, recorded or staged
           (`ADVISE_PASS_NOT_SHOWN`), and an armed, still unfilled draft slot
           is dropped (not for `capture_draft=False`).
        5. **A shape that supports `dry_run`** (`DRY_RUN_SHAPES`). Probed with
           `dry_run: true`; an outcome the engine refuses is handed straight
           back, verbatim and unrecorded, so the advisor tries something else
           rather than proposing something illegal.
        6. **Anything else.** *Nothing is sent.* The proposal is built from
           `available_actions` and marked `validated: false` - see
           `DRY_RUN_SHAPES` for why leaning on the gate's own `dry_run`
           carve-out here would be a way to commit a real action by accident.

        Before guard 5, a `reasoning` over `ADVICE_REASONING_MAX_CHARS` is
        refused outright (`type: reasoning_too_long`) and nothing is sent.

        **S2 A6: a call that reaches this far is captured as a draft instead
        of posted, when `stage_advice` has armed a window for this uid and no
        committing call has filled it in yet** (`self._advice_drafts[self.
        uid]`, present with `"action"` still `None`) **and `capture_draft` is
        true** (review fix 3, 2026-09-14: `playscripts.runtime._advise`
        passes `False` - an armed script's own proposal is for right now, not
        the later window a draft is staged toward, and capturing it there
        would swallow the script's move instead of posting it). Everything
        above this - the passthrough suffixes, the `dry_run` probe, the
        overlong-rationale refusal - runs exactly as it does for an ordinary
        proposal, so a refused probe or an overlong rationale still leaves
        the arm untouched for the advisor to try again. Only the final step
        changes: instead of `POST .../advice`, the ready-to-post body, the
        probe's own outcome and a signature of the opponent's board right now
        are stored, and this returns "staged", not "proposed" - see
        `resolve_advice_draft`, which is what later decides whether that
        draft ever becomes a real proposal.

        The `/advice` POST itself can be refused (a blank `reasoning`, most
        likely - the route requires the advisor's own words), and that
        refusal is returned rather than swallowed: a proposal nobody recorded
        must never read as one that was.
        """
        if not self.advise or method.upper() != "POST":
            return None
        if path.rstrip("/").endswith(ADVISE_PASSTHROUGH_SUFFIXES):
            return None
        sending = dict(body or {})
        if sending.get("dry_run") is True:
            return None
        action_key = _action_key(path) or ""
        # Owner: the buddy speaks only about real choices. Declaring no attackers
        # or blockers is one; a bare pass is not. No error, so it is not retried.
        if action_key == "actions/pass-priority":
            # The pass is this window's committing call: left armed, the next
            # real proposal would be drafted for a window already gone.
            if capture_draft:
                with self._advice_draft_locks.setdefault(self.uid, threading.Lock()):
                    armed = self._advice_drafts.get(self.uid)
                    if armed is not None and armed.get("action") is None:
                        del self._advice_drafts[self.uid]
            return 200, {"proposed": False, "reason": ADVISE_PASS_NOT_SHOWN}
        # A rationale the route would refuse is refused here, before the
        # probe: a proposal that cannot be recorded is not worth asking the
        # engine about, and the buddy gets a typed answer it can retry on.
        overlong = _overlong_rationale(sending.get("reasoning"))
        if overlong is not None:
            return 422, overlong
        shape = ACTION_REQUEST_SHAPES.get(action_key)
        validated = shape in DRY_RUN_SHAPES
        outcome: Any
        if validated:
            status, outcome = self._request_json(method, path, {**sending, "dry_run": True})
            if not (isinstance(outcome, dict) and outcome.get("allowed") is True):
                return status, outcome
        else:
            outcome = {
                "allowed": None,
                "validated": False,
                "reason": ADVISE_UNVALIDATED_REASON,
            }
        # The body the human's own client will post verbatim once it agrees:
        # the human as `player`, and no `dry_run` left in it (the probe above
        # was ours, not theirs). No `expected_seq` either - the row carries
        # `based_on_seq`, read server-side at the moment it is written, and
        # the human's client names its own board when it finally acts.
        ready = {key: value for key, value in sending.items() if key != "dry_run"}
        ready["player"] = self.player
        # Review fix 7: the READ of `self._advice_drafts.get(self.uid)` and
        # the "is this slot still free to claim" CHECK used to run outside
        # this uid's own per-uid lock, with only the final three-field
        # write installed under it (review fix 5's own fix, below). Two
        # committing calls racing on the same uid could both read
        # `armed.get("action") is None` as true before either had taken the
        # lock, both do the full precomputation (a `fetch_state`, an
        # `opponent_board_signature`, a `recent_log` HTTP call apiece), and
        # then both answer their own caller `"drafted": True` - but only
        # whichever `with lock:` block ran last actually stuck, silently
        # discarding the other caller's own committing call with no error at
        # all. The whole read-check-build-write sequence is now one atomic
        # section under the lock, the same "claim first, only then trust
        # what you read" shape `resolve_advice_draft`'s own lock already
        # uses - re-reading `armed` fresh here also covers a `stage_advice`
        # call that replaced `self._advice_drafts[self.uid]` with a brand
        # new dict between the check above and now.
        lock = self._advice_draft_locks.setdefault(self.uid, threading.Lock())
        with lock:
            armed = self._advice_drafts.get(self.uid)
            if capture_draft and armed is not None and armed.get("action") is None:
                # S2 A6: `stage_advice` armed a window and this is the next
                # committing call since - capture it as a draft rather than
                # posting. `recent_log` both names the ledger position this
                # draft was captured at (`AdviceIn.drafted_at_seq`, for the
                # metrics task to measure how long it sat staged) and is
                # cheaper than a second `fetch_state` just for that number.
                #
                # Review fix 5 (2026-09-14): the whole action dict, `opponent_
                # signature` and `drafted_at_seq` are all built into a local
                # dict before `armed` itself is touched at all, so a reader of
                # `armed` never sees `action` filled in while `opponent_
                # signature`/`drafted_at_seq` are still absent - now moot as a
                # cross-thread concern (the whole section is one lock hold),
                # kept anyway so `armed` itself is only ever assigned once,
                # as a whole.
                drafted_state = self.fetch_state()
                built_action: dict[str, Any] = {
                    "method": method.upper(),
                    "path": path,
                    "body": ready,
                    "reasoning": ready.get("reasoning") or "",
                    "validated": validated,
                    "action_key": action_key,
                    "outcome": outcome,
                }
                if action_key == "decide":
                    # Review fix 6 (2026-09-14): the identity of the pending
                    # decision this draft actually answers, from the board
                    # right now - `_unvalidated_action_still_legal` requires
                    # both to still match the pending decision standing at
                    # the window, not merely that some decision is pending
                    # for this player.
                    drafted_pending = drafted_state.get("pending_decision")
                    built_action["decision_kind"] = (
                        drafted_pending.get("kind") if isinstance(drafted_pending, dict) else None
                    )
                    built_action["decision_generation"] = (
                        drafted_pending.get("generation")
                        if isinstance(drafted_pending, dict)
                        else None
                    )
                opponent_signature = opponent_board_signature(drafted_state, self.player)
                drafted_at_seq = self.recent_log().get("last_seq")
                armed["action"] = built_action
                armed["opponent_signature"] = opponent_signature
                armed["drafted_at_seq"] = drafted_at_seq
                return 200, {
                    "drafted": True,
                    "window": {
                        "step": armed["window"].get("step"),
                        "whose_turn": armed["window"].get("whose_turn"),
                    },
                    "validated": validated,
                    "outcome": outcome,
                }
        status, advice = self._request_json(
            "POST",
            f"/api/games/{self.game_id()}/advice",
            {
                "player": self.player,
                "method": method.upper(),
                "path": path,
                "body": ready,
                "reasoning": ready.get("reasoning") or "",
                "validated": validated,
            },
        )
        if not (isinstance(advice, dict) and advice.get("proposed") is True):
            return status, advice
        return status, {
            "proposed": True,
            "log_seq": advice["log_seq"],
            "summary": advice.get("summary"),
            "outcome": outcome,
            "state": self.fetch_state(),
        }

    def stage_advice(self, step: str, whose_turn: str) -> dict[str, Any]:
        """S2 A6: arm this advisor's *next* committing action call to be
        captured as a draft for the window `(step, whose_turn)`, instead of
        posted as a proposal right away.

        Uses `start_autopass`'s own next-occurrence stamp - the same one
        `pass_until` uses - so naming the step you are standing in right now
        means its NEXT occurrence, never this one, exactly as it does there.
        `resolve_advice_draft` is what later decides the staged draft is
        actually at that window and still holds up before posting it.

        Refused for a seat (`STAGE_ADVICE_ADVISOR_ONLY`), for an unrecognised
        `(step, whose_turn)` (`autopass_target_error`, the same check `pass_
        until` makes), and for the pregame (`STAGE_ADVICE_PREGAME`, review
        fix 4, 2026-09-14 - see its own docstring for why a window staged
        before the first turn begins could never go stale) - none of the
        three sends a request or arms anything.

        Only one window may be armed at a time: calling this again before the
        armed slot has been filled in by a committing call replaces it - the
        previous window is simply forgotten, never queued behind."""
        if not self.advise:
            return {"staged": False, "reason": STAGE_ADVICE_ADVISOR_ONLY}
        problem = autopass_target_error(step, whose_turn)
        if problem:
            return {"staged": False, "reason": problem}
        state = self.fetch_state()
        # Review fix 4 (2026-09-14): two distinct ways there is no real turn
        # position yet to stage a window against. `state["pregame"]` is a
        # dict throughout CR 103's own mulligan/opening-hand phase (`opening.
        # pregame_view`) - already a real `Turn` with `turns_taken == 0`, not
        # the bug on its own, but there is no attackers step or end step
        # happening yet either. `state["turns_taken"] is None` is the actual
        # defect trigger: `game.turn` itself can be `None` even earlier than
        # that (`serialize.py`'s own fallback), and a window stamped then
        # could never go stale on its own - see `STAGE_ADVICE_PREGAME`'s own
        # docstring.
        if isinstance(state.get("pregame"), dict) or state.get("turns_taken") is None:
            return {"staged": False, "reason": STAGE_ADVICE_PREGAME}
        window = start_autopass(state, step, whose_turn)
        # Review fix 1 (2026-09-14): persistent stamps `draft_window_status`
        # reads for the "after" check - unlike `started_step`/`started_turn`
        # (`start_autopass`'s own fields), these are never cleared by
        # `forget_starting_occurrence`, so they still name the exact step and
        # `turns_taken` this was staged at even once the board has long since
        # left it. `turns_taken`, not `turn_number`: CR 500.7's extra turn
        # bumps the former and not the latter (`seatkit-20`'s own `turns_
        # taken` note), and the "after" check has to tell an extra turn apart
        # from the turn it extended.
        window["stamped_step"] = step_position(state)
        window["stamped_turns_taken"] = state.get("turns_taken")
        # `resolve_advice_draft`'s own second, independent staleness bound
        # (`MAX_DRAFT_WINDOW_SEQ_DRIFT`) - the ledger position this window
        # was staged at, the same `recent_log().get("last_seq")` read
        # `run_action` already pays for when it stamps the CAPTURED action's
        # own `drafted_at_seq` a little later in this draft's life.
        window["stamped_seq"] = self.recent_log().get("last_seq")
        self._advice_drafts[self.uid] = {"window": window, "action": None}
        return {"staged": True, "window": {"step": step, "whose_turn": whose_turn}}

    def fetch_state(self, *, include_contents: bool = False) -> dict[str, Any]:
        """This seat's filtered view of the game, right now (`battlefield_state`'s
        answer, minus image trimming duplication - callers that print it do
        that themselves). `include_contents` asks the api for this seat's own
        unordered `library_contents`/`sideboard_contents` too, which the
        default read leaves off."""
        params = {"uid": self.uid}
        if include_contents:
            params["include"] = "contents"
        game_id = self.game_id()
        key = (game_id, self.uid, include_contents)
        cached = self._state_cache.get(key)
        conditional: dict[str, Any] = {"headers": {"If-None-Match": cached[0]}} if cached else {}
        response = self.http.get(f"/api/games/{game_id}", params=params, **conditional)
        if cached and response.status_code == 304:
            # parsed afresh: callers mutate what they are handed
            self.last_state_status = 200
            state = json.loads(cached[1])
        else:
            self.last_state_status = response.status_code
            state = response.json()
            etag = getattr(response, "headers", {}).get("etag")
            if etag and response.status_code == 200:
                # re-inserted so that the first key is the longest unwritten one
                self._state_cache.pop(key, None)
                self._state_cache[key] = (etag, response.content)
                for oldest in list(self._state_cache)[:-STATE_CACHE_MAX]:
                    self._state_cache.pop(oldest, None)
            elif response.status_code in GAME_GONE_STATUSES:
                for stale in [k for k in list(self._state_cache) if k[0] == game_id]:
                    self._state_cache.pop(stale, None)
        _trim_images(state)
        return state

    def hypothetical_facts(self, *, horizon: str | None = None) -> dict[str, Any]:
        """O4's `enters_any`, O7's `unlocks`/`unlocks_by_search`/
        `unlocks_by_basic_search`, item 3's `affordable`, and - only with
        `horizon="next_turn"` (T4) - T5's `payable_any`/`unlocks_next`: this
        seat's own engine-computed facts, one HTTP call (`GET .../playscripts/
        hypothetical-facts`, `hypothetical_facts.build_hypothetical_facts`
        server-side). This process holds no `Game` of its own -
        `run_action`/`fetch_state` are its only way to reach one - so these
        selector fields cannot be answered any other way from here.
        Call it only when `playscripts.conditions.needs_hypothetical` says a
        play's selectors need it at all, `horizon="next_turn"` only when
        `conditions.needs_next_turn` says the second, `assuming_untapped`
        pass is actually needed too, and cache the answer (`playscripts.
        runtime`'s own cache) rather than calling this once per script
        judged against an unchanged board. `horizon` left out (the default)
        sends no such query param at all - byte for byte the request this
        route always received.

        Raises `HypotheticalFactsUnavailable` (D2) on a non-200 status or a
        body that is not JSON, rather than handing a caller a 404's error
        body or letting a bare `JSONDecodeError` escape - either one, read
        silently, is indistinguishable from a real, empty answer. Unchanged
        by `horizon`: a broken fetch is a broken fetch either way."""
        params: dict[str, str] = {"uid": self.uid}
        if horizon is not None:
            params["horizon"] = horizon
        response = self.http.get(
            f"/api/games/{self.game_id()}/playscripts/hypothetical-facts",
            params=params,
        )
        self.last_state_status = response.status_code
        if response.status_code != 200:
            raise HypotheticalFactsUnavailable(response.status_code)
        try:
            return response.json()
        except ValueError:
            raise HypotheticalFactsUnavailable(response.status_code) from None

    def recent_log(self, *, since: int = 0, limit: int = RECENT_LOG_ENTRIES) -> dict[str, Any]:
        """The tail of this seat's own view of the action log - what happened,
        in the game's words, since `since` (0 for "the whole history, tailed").

        This is the half of the seat's question that no answer used to carry.
        Every state-bearing answer already says what this seat *can do*
        (`available_actions`); none of them said what had *been done*, so
        `prompt.py` told the agent to read `battlefield_state` and then `game_log` -
        two tool calls and two whole inference cycles for one question. Now
        `run_action`, `pass_until`, `block_until_wake` and `battlefield_state` all
        carry this, and the pair collapses to one call.

        One HTTP request, and it can never raise: like `available_actions`
        (see there for the same reasoning at greater length) this is called on
        paths that have already performed a mutating action and must still
        return that action's own outcome, so every failure comes back as
        `log_error` naming what went wrong rather than as an exception. An
        empty `entries` with no `log_error` means "nothing has happened since
        `since`" and nothing else.

        `omitted` is how many entries `limit` dropped off the front. It exists
        so a seat is never quietly handed less than happened: a non-zero
        `omitted` is the signal to call `game_log` for the rest, and the
        entries themselves are headlines (`LOG_HEADLINE_FIELDS`) rather than
        whole rows, which `game_log` also still serves in full.
        """
        params = {"uid": self.uid, "since": since}
        if limit > 0:
            params["limit"] = limit
        try:
            response = self.http.get(f"/api/games/{self.game_id()}/log", params=params)
        except _AMBIGUOUS_TIMEOUTS as exc:
            return _log_unavailable(since, f"the log call timed out: {exc}")
        except httpx.HTTPError as exc:
            return _log_unavailable(since, f"could not reach the API for the log: {exc}")
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if response.status_code != 200 or not isinstance(payload, dict):
            detail = payload.get("detail") if isinstance(payload, dict) else response.text.strip()
            return _log_unavailable(
                since, f"the log call answered HTTP {response.status_code}: {detail}"
            )
        entries = [entry for entry in (payload.get("log") or []) if isinstance(entry, dict)]
        last_seq = payload.get("last_seq", since)
        # A row whose action is still being written has nothing to tell yet. The watermark
        # stays behind the newest ones, so the next read carries them.
        while entries and entries[-1].get("action") == UNRECORDED_ACTION:
            last_seq = entries.pop()["seq"] - 1
        entries = [entry for entry in entries if entry.get("action") != UNRECORDED_ACTION]
        kept = entries[-limit:] if limit and len(entries) > limit else entries
        # P4: this is the moment the seat is *handed* a ledger position, so
        # this is where the watermark it will name on its next action is set.
        # Only on a real read - `_log_unavailable`'s early returns above never
        # reach here, so a failed log call leaves the previous watermark
        # standing rather than pretending the seat has seen up to `since`.
        if isinstance(last_seq, int):
            self.last_seq = last_seq
        return {
            "entries": [log_headline(entry) for entry in kept],
            "last_seq": last_seq,
            "omitted": payload.get("omitted", 0) + len(entries) - len(kept),
        }

    def declare_plan(
        self,
        *,
        board_read: str | None = None,
        my_role: str | None = None,
        plan: str | None = None,
        expecting: str | None = None,
        because: str | None = None,
        confidence: str = "medium",
        for_turn: str = "current",
        reuse_previous: bool = False,
        still_because: str | None = None,
    ) -> dict[str, Any]:
        """`POST .../plan` (`schemas.DeclarePlanIn`) - a thin passthrough,
        no rule of the engine's own re-implemented here. This mutates no
        `Game` and holds no priority to release, so it goes through
        `call_json` directly rather than `run_action`: there is no wake
        condition to check afterward, and none of `run_action`'s auto-pass
        machinery applies to a call that never touched the board.

        `uid` travels in the request body, not only as the query parameter
        every other call already carries: the route checks it there
        (`app.declare_plan`), because a plan is hidden information about how
        this seat means to play, and the server must confirm the caller
        actually *is* the seat it is declaring for before writing anything
        into that seat's name.

        `for_turn` (`"current"`, the default, or `"next"`) is `DeclarePlanIn.
        for_turn` unchanged - `"next"`, called on the opponent's turn, plans
        ahead for this seat's own next turn instead of holding priority in
        its own upkeep to write one there (live game 2026-09-14).

        **F3: every field but `for_turn`/`reuse_previous` is now optional
        here too**, and only the ones actually given are put on the wire -
        `DeclarePlanIn` tells an omitted field apart from an empty one, which
        `board_read`/`my_role` both lean on (auto board, carried role).
        `expecting`/`because` travel together: give both or neither, since
        together they are `prediction`, and `prediction` is what stays
        required on a fresh declaration. `reuse_previous: True` (with
        `still_because`) copies the seat's last `plan`/`prediction` forward
        instead of sending either.

        Returns `call_json`'s normalised shape either way - `declared: True`
        with the ledger's own `log_seq` on success, or `{"allowed": False,
        "reason": ...}` on a refusal (a blank field, a uid that does not
        open this seat, a fresh declaration missing `plan`/`prediction`, a
        first declaration missing `my_role`, `reuse_previous` with nothing to
        reuse, or - for `for_turn: "next"` - this seat's own turn already
        under way, `code: own_turn_in_progress`) - the same shape every
        action tool's own outcome already is, so a caller checks a refusal
        the one way it already knows rather than learning a second one for
        this call alone.
        """
        body: dict[str, Any] = {
            "player": self.player,
            "uid": self.uid,
            "for_turn": for_turn,
            "reuse_previous": reuse_previous,
        }
        if board_read is not None:
            body["board_read"] = board_read
        if my_role is not None:
            body["my_role"] = my_role
        if plan is not None:
            body["plan"] = plan
        if expecting is not None or because is not None:
            body["prediction"] = {
                "expecting": expecting,
                "because": because,
                "confidence": confidence,
            }
        if still_because is not None:
            body["still_because"] = still_because
        return self.call_json("POST", f"/api/games/{self.game_id()}/plan", body)

    def sources_or_all(
        self, given: str, state: dict[str, Any] | None = None
    ) -> list[str | dict[str, Any]]:
        """Which mana sources to offer: the ones named, else all untapped ones.

        Shared by both transports so "empty means all of them" can only ever
        mean one thing. It used to be written out twice, and the two copies
        already disagreed: `mcp.py` fell back to every untapped source
        whenever the parsed list came back empty, while `seat_cli.py` decided
        on the raw string, so a `--sources` value that parsed to nothing (a
        bare comma, stray whitespace) offered the engine *no* sources at all
        and the action was refused for mana it plainly had.
        """
        named = parse_mana_sources(given)
        if named:
            return named
        return list(self.my_untapped_sources(state if state is not None else self.fetch_state()))

    def my_untapped_sources(self, state: dict[str, Any]) -> list[str]:
        """Every untapped mana source I control, the set the UI offers too.

        Offering all of them lets the engine tap only what the cost needs
        (its payment stops at the shortfall); an agent may also pass an
        explicit, smaller set of source ids to any mana-paying tool.
        """
        return untapped_mana_sources(state, self.player)


def untapped_mana_sources(state: dict[str, Any], player: str) -> list[str]:
    """Every untapped mana source `player` controls, read off a state view.

    One rule, one place: `Seat.my_untapped_sources` is this, and so is what
    `baseline_seat.py` offers the engine when it pays for a cast. Offering
    all of them lets the engine tap only what the cost needs (CR 601.2g -
    its payment stops at the shortfall), which is why a caller with no
    opinion should always offer the lot rather than pick.
    """
    return [
        card["id"]
        for card in state["battlefield"]
        if card["controller"] == player
        and not card["tapped"]
        and any(ability["mana"] for ability in card["abilities"])
    ]


class Seats:
    """The door keeper of the single toolset: uid -> the seat it opens.

    Uids are checked against the game itself (GET /api/games/{id}/seat), so
    this process holds no secrets and claiming a seat is impossible without
    the uid given out at dispatch.
    """

    def __init__(self, api: str, game_id: str | None, *, resolve_by_uid: bool = False) -> None:
        self.api = api.rstrip("/")
        #: `--game` pins this process to one id for its whole life - never
        #: re-discovered. `None` means "whatever's live", re-checked below on
        #: every call rather than cached after the first lookup: this process
        #: is spawned once for a whole session, but a playtest loop boots a
        #: brand new game (brand new id, brand new seat uids) once per game,
        #: so caching the id forever used to leave a long-lived MCP process
        #: silently pointed at a game the API no longer had, indistinguishable
        #: from the process itself being dead.
        self._pinned_game_id = game_id
        self._last_seen_game_id: str | None = None
        #: uid -> what `GET /api/seats/{uid}` said about it: `(player, role,
        #: game_id)`. One lookup per uid for the life of this process - a
        #: buddy pod or a seat pod makes thousands of tool calls and the
        #: answer cannot change for a uid that is still valid (a uid is
        #: never reissued for a different seat, game or role).
        self._by_uid: dict[str, tuple[str, str, str]] = {}
        #: uid -> last-woken `board_signature`, shared by reference into
        #: every `Seat` this mints (`seat_for`) so it survives exactly as
        #: long as `_by_uid` does - the cross-call watermark `block_until_wake`
        #: needs, since a `Seat` itself is remade fresh on every call.
        self._wake_signatures: dict[str, Any] = {}
        #: uid -> that advisor's staged draft (S2 A6) - see `Seat.
        #: _advice_drafts` for the two shapes this holds. Lives here for the
        #: same reason `_wake_signatures` does: `seat_for` mints a fresh `Seat`
        #: on every call, so this is the only thing that survives between a
        #: `stage_advice` call and the committing call it arms.
        self.advice_drafts: dict[str, Any] = {}
        #: `Seat._state_cache`, for every `Seat` this mints.
        self.state_cache: dict[tuple[str, str, bool], tuple[str, bytes]] = {}
        #: uid -> the lock `resolve_advice_draft` claims for that uid (review
        #: fix 5) - shared by reference the same way `advice_drafts` is, for
        #: the same reason: two sync MCP tool calls for the same advisor each
        #: mint their own `Seat` and run in their own thread, and this is
        #: what serialises them onto one draft rather than a fresh, unlocked
        #: dict per call that guards nothing.
        self.advice_draft_locks: dict[str, threading.Lock] = {}
        #: `(game_id, uid)` -> the play-script corpus that uid registered
        #: (`GET /api/games/{id}/seats/{uid}/scripts`), read once by
        #: `playscripts.runtime` and handed to it by reference. It lives here
        #: and never on a `Seat` for the same reason `_wake_signatures` does:
        #: `seat_for` mints a fresh `Seat` on every tool call. Keyed by game
        #: too, because a uid is only ever valid inside the game it opens.
        self.script_corpora: dict[tuple[str, str], dict[str, Any]] = {}
        #: uid -> `prepared.signature` of the last prepare wake, and the armed
        #: plays a `prepare` call left standing (`playscripts.prepared`).
        self.prepare_woke: dict[str, tuple[Any, ...]] = {}
        self.armed_plays: dict[str, dict[str, Any]] = {}
        #: `background_autopass.BackgroundRuns`, set by `mcp.build_server` -
        #: the background `pass_until` runs of this process, by seat uid.
        self.background: Any = None
        #: uid -> the seat's current baton (`baton.BatonStore`), set up here
        #: and replaced by `mcp.main` for `--require-baton`. Held on `Seats`
        #: so stdio (one process per seat) and http (one process, many seats
        #: keyed by uid) both work.
        self.baton = BatonStore()
        #: When each seat uid's previous tool call returned (`mcp._log_timing`).
        self.call_returned: dict[str, float] = {}
        #: 2b T11: the http transport is one long-running process that may
        #: serve several concurrently-live games at once - "the one live
        #: game" (`game_id()` below) stops being a coherent idea for it, and
        #: `--game` becomes optional. `True` makes `seat_for` resolve each
        #: uid independently via `GET /api/seats/{uid}` (T8's seat-lookup
        #: endpoint, `app.find_seat`) instead of assuming a single game -
        #: `mcp.py`'s `main()` sets this only for the http transport, and
        #: only when no `--game` pins one explicitly.
        self._resolve_by_uid = resolve_by_uid
        # One fixed timeout for every real call this client makes - resolved
        # once for this whole process's life, not per `Seat` (`seat_for`
        # hands the same value to every `Seat` it mints, below).
        self.http = httpx.Client(base_url=self.api, timeout=CLIENT_TIMEOUT_SECONDS)
        # A bare float, not `httpx.Timeout(...)`: tests monkeypatch
        # `httpx.Client` itself to hand back a `TestClient` (built on the
        # unrelated `httpx2` package here), so anything constructed through
        # `httpx.Client(...)` is safely swallowed by that patch - but this
        # assignment reaches the concrete instance directly, and handing it
        # a real `httpx.Timeout` object (a foreign type to `httpx2`) breaks
        # that client's own `__repr__`. A float is what every implementation
        # of `.timeout =` already accepts and normalises itself.
        self.http.timeout = CLIENT_TIMEOUT_SECONDS

    def game_id(self) -> str:
        """The game to play: the one pinned via `--game`, or whichever the
        API currently reports live. In the unpinned case this re-asks the API
        every time rather than caching the answer - see `__init__`. When the
        live id has changed since the last call, `_by_uid` is dropped too: a
        new boot hands out brand new uids, and without this an old, cached
        uid would keep resolving to a player name and now be pointed at the
        new game it was never actually issued for."""
        if self._pinned_game_id is not None:
            return self._pinned_game_id
        games = self.http.get("/api/games").json()["games"]
        if not games:
            raise RuntimeError("no live game on the API - start one first")
        current = games[0]["game_id"]
        if current != self._last_seen_game_id:
            self._by_uid.clear()
            self._last_seen_game_id = current
        return current

    def seat_for(self, uid: str) -> Seat | None:
        """The seat this uid opens, or `None` when the uid is nobody's - an
        **advise** `Seat` when the uid is an advisor's rather than a seat's.

        One lookup for both, `GET /api/seats/{uid}` (`app.find_seat`), for
        every transport. That endpoint is the only place a uid's *role* is
        answered at all, and a buddy pod is dispatched as the seat Job with a
        different uid - no flag, no MCP config change, no new placeholder
        says which it is - so asking here is what makes advise mode work
        identically for stdio, shared-HTTP and `mcp-seat` subprocess mode.

        The pinned (`--game`) path used to ask `GET /api/games/{id}/seat`
        instead, which knows nothing about roles and 404s an advisor uid
        outright, so a buddy pinned to its game was simply nobody. It now
        asks the same question as everyone else and keeps its own isolation
        by *checking* the answer: a uid whose own game is not the pinned one
        is still nobody here, which is what `--game` is for.
        """
        uid = uid.strip()
        # Asked first, and only on the single-game path: it is what drops a
        # `_by_uid` cache belonging to a game that has since been replaced
        # (see `game_id`), so it has to run before `_lookup` reads that cache.
        expected_game = None if self._resolve_by_uid else self.game_id()
        found = self._lookup(uid)
        if found is None:
            return None
        player, role, uid_game = found
        if expected_game is not None and expected_game != uid_game:
            # `--game` pins this process to one game on purpose, and the
            # unpinned single-game path follows whichever one is live.
            # Resolving through the global uid lookup must not turn either
            # into a hint: a uid minted for another live game is nobody here,
            # exactly as it was when this path asked that game directly.
            return None
        return Seat(
            player,
            uid,
            self.api,
            uid_game,
            timeout=self.http.timeout,
            advise=role == "advisor",
            wake_signatures=self._wake_signatures,
            advice_drafts=self.advice_drafts,
            advice_draft_locks=self.advice_draft_locks,
            state_cache=self.state_cache,
        )

    def _lookup(self, uid: str) -> tuple[str, str, str] | None:
        """`(player, role, game_id)` for `uid` from `GET /api/seats/{uid}`,
        cached in `_by_uid` - `None` for a uid no live game recognises.

        Cached because it is on the path of every single tool call and the
        answer cannot change while the uid is still valid. It can stop being
        valid (the game it belongs to ends), and the cache is dropped for
        that: `game_id()` clears `_by_uid` the moment the live game id
        changes under an unpinned process, which is why `seat_for` asks it
        before calling this.

        The `resolve_by_uid` (shared-HTTP) path has no such trigger - it
        serves several live games at once, so there is no single "current"
        one whose replacement would signal a stale cache - and it used to ask
        fresh every call for exactly that reason. It now caches too, and the
        cost of that is narrow and visible: a uid whose game has since ended
        resolves to a `Seat` pointed at a game that is gone, and every call
        it makes answers 404 rather than the cleaner "no such seat". That is
        the right trade for a transport whose whole job is thousands of tool
        calls per uid, and the failure is loud either way."""
        cached = self._by_uid.get(uid)
        if cached is not None:
            return cached
        response = self.http.get(f"/api/seats/{uid}")
        if response.status_code != 200:
            return None
        body = response.json()
        # `role` is T11/wave-1's own field. Defaulted rather than required so
        # a toolset built after an api that predates it still resolves seats:
        # "no role reported" can only mean the api has none to report, and an
        # ordinary seat is the safe reading (an advisor uid would be refused
        # by that api's routes anyway, having no advisor support at all).
        found = (body["player"], body.get("role") or "seat", body["game_id"])
        self._by_uid[uid] = found
        return found


def _trim_images(state: dict[str, Any]) -> None:
    """Drop image URLs off every card in a state-shaped dict, in place.

    Pure token-weight trimming for the agent - an agent cannot look at
    pictures - with no bearing on what may be seen: the server has already
    decided that (`visibility.py`) by the time a response gets here.
    `hand_known_to_opponents` goes too: it is for the page.
    """
    state.pop("hand_known_to_opponents", None)
    for key in ("battlefield", "stack", "exile", "command"):
        entries = state.get(key)
        if isinstance(entries, list):
            for entry in entries:
                _strip_card_weight(entry)
    for key in ("hands", "graveyards"):
        entries = state.get(key)
        if isinstance(entries, dict):
            for cards in entries.values():
                for entry in cards or []:
                    _strip_card_weight(entry)
    for key in ("library_contents", "sideboard_contents"):
        entries = state.get(key)
        if isinstance(entries, dict):
            for counted in entries.values():
                for entry in counted or []:
                    if isinstance(entry, dict):
                        _strip_card_weight(entry.get("card"))
    known = state.get("known_cards")
    if isinstance(known, dict):
        for block in known.values():
            if not isinstance(block, dict):
                continue
            for entry in [*(block.get("hand") or []), *(block.get("sideboard") or [])]:
                _strip_card_weight(entry)
            for record in block.get("library") or []:
                if isinstance(record, dict):
                    _strip_card_weight(record.get("card"))


def _strip_card_weight(entry: dict[str, Any]) -> None:
    """Drop per-card fields an agent has no use for (image URLs)."""
    if isinstance(entry, dict):
        for field in ("image", "small_image", "art_crop"):
            entry.pop(field, None)


def _parse_ids(value: str | list[str]) -> list[str]:
    """A comma-separated list of card ids, a JSON list, or a plain list
    already (S2 review finding 1: `arm`'s own call template renders its ids
    as a JSON array literal - `arm=["a", "b"]` - so an agent that reads that
    template and calls the tool with those exact arguments hands this a real
    list, not a string; `arm` accepts both so the template it hands back
    actually works, while a comma-separated string keeps working for the
    CLI and any other existing caller)."""
    if isinstance(value, list):
        return [str(entry) for entry in value]
    value = value.strip()
    if not value:
        return []
    if value.startswith("["):
        return [str(entry) for entry in json.loads(value)]
    return [part.strip() for part in value.split(",") if part.strip()]


def parse_mana_sources(value: str | list[str]) -> list[str | dict[str, Any]]:
    """`mana_sources` out of a comma-separated string (or a JSON/plain list):
    each entry a bare card id, or `<card id>:<ability index>[:<colours>]`
    naming *which* mana ability of the source pays, whatever its cost (CR
    605.3a - Vivi Ornitier's `{0}`, Rakdos Signet's `{1}, {T}`), and the
    colours it makes, one letter per mana ("URR"). The second shape goes out
    as the api's own `ManaSource` (`card_id`, `ability_index`, `colors`) - the
    one parser `seat_cli.py`'s `--sources` and `mcp.py`'s `mana_sources`
    share."""
    entries: list[str | dict[str, Any]] = []
    for token in _parse_ids(value):
        if ":" not in token:
            entries.append(token)
            continue
        card_id, _, rest = token.partition(":")
        index_text, _, colors = rest.partition(":")
        try:
            index = int(index_text)
        except ValueError:
            raise ValueError(
                f"mana source {token!r}: expected <card id>:<ability index>[:<colours>], "
                f"and {index_text!r} is not an ability index"
            ) from None
        entry: dict[str, Any] = {"card_id": card_id.strip(), "ability_index": index}
        letters = [letter.upper() for letter in colors.strip() if not letter.isspace()]
        if letters:
            entry["colors"] = letters
        entries.append(entry)
    return entries


def parse_optional_costs(value: str) -> list[dict[str, Any]]:
    """`OptionalCostChoice` objects out of a comma-separated string - the one
    parser `seat_cli.py`'s `--optional-costs` and `mcp.py`'s `optional_costs`
    share, so both front ends send the same body.

    Each entry is a keyword (`Kicker`), optionally followed by `:`-separated
    arguments: a number is how many times a repeatable cost is paid
    (`Multikicker:2`), an id (or id fragment, which the API then refuses as a
    malformed id) is an object the cost names (`Blight:<creature id>`,
    `Bargain:<artifact id>`, `Reveal:<card id>`), a `{...}` cost is which of
    two printed kicker costs is paid (`Kicker:{W}`, CR 702.33b), and anything
    else is the opponent a gift is promised to (`Gift:bob`)."""
    choices: list[dict[str, Any]] = []
    for entry in value.split(","):
        keyword, *arguments = [part.strip() for part in entry.split(":")]
        if not keyword:
            continue
        choice: dict[str, Any] = {"keyword": keyword}
        for argument in arguments:
            if argument.isdigit():
                choice["times"] = int(argument)
            elif argument.startswith("{"):
                choice["cost"] = argument
            elif _UUID.match(argument) or _ID_FRAGMENT.match(argument):
                choice.setdefault("choosing", []).append(argument)
            elif argument:
                choice["opponent"] = argument
        choices.append(choice)
    return choices


def parse_convoke(value: str) -> list[dict[str, str]]:
    """`ConvokeChoice` objects out of a comma-separated string, where each
    entry is a creature id and, optionally, `:` and the colour symbol that
    creature covers.

    CR 702.51a lets a convoking creature pay "{1} or one mana of that
    creature's color", and those are genuinely different answers: four
    Savannah Lions offered against Conclave Tribunal's `{3}{W}` need three
    against the generic and one named `W`, and offering all four with no
    colour is refused - correctly - with "{W} has no {1} left to pay". An id
    on its own means the generic symbol, which is what the engine's own
    `color=None` already meant, so the plain spelling keeps working unchanged.

    A JSON list of ids is accepted too, the same as `_parse_ids`, and means
    every one against a generic symbol.
    """
    choices: list[dict[str, str]] = []
    for entry in _parse_ids(value):
        card_id, _, color = entry.partition(":")
        choice = {"card_id": card_id.strip()}
        if color.strip():
            choice["color"] = color.strip().upper()
        choices.append(choice)
    return choices


def _parse_pairs(value: str) -> list[dict[str, str]]:
    """A JSON list of {"card": ..., "defender"/"blocked": ...} objects."""
    value = value.strip()
    if not value:
        return []
    parsed = json.loads(value)
    if not isinstance(parsed, list):
        raise ValueError('give a JSON list, e.g. [{"card": "...", "defender": "bob"}]')
    return parsed


# -- the "one call, one action" flow ----------------------------------------


def board_signature(state: dict[str, Any]) -> Any:
    """A fingerprint of everything about the board this seat may see, used
    only to tell "the board changed since the call began" apart from "priority
    bounced straight back with nothing new". Two filtered views compare equal
    under this exactly when nothing visible to this seat differs.

    Public because `baseline_seat.py` needs the same question answered - it
    forgets a refused action only once the board has actually moved - and
    this project has twice shipped two implementations of one rule that
    quietly drifted apart (see this module's own docstring)."""
    return {key: value for key, value in state.items() if key not in _NOT_THE_BOARD}


#: Keys a caller may have bolted onto a state view that are this harness
#: talking, not the board: `wake_reason` (`mcp.wait_for_priority` stamps it
#: on) and `recent_log` (`mcp.battlefield_state`). Both change without the board
#: changing - the log strictly grows - so counting either as board state
#: would wake a seat for its own history.
_NOT_THE_BOARD = frozenset({"wake_reason", "recent_log"})


#: What moves with the turn structure alone. A buddy is not woken for these.
_POSITION_ONLY = frozenset({"step", "phase", "priority_holder", "first_strike_damage_step"})


def advisor_wakes(state: dict[str, Any], before: dict[str, Any], player: str) -> bool:
    """Whether `state` is worth a buddy's answer after `before`, the board it was last
    woken on: the game ended, something besides the step or priority holder changed
    (a pending decision, combat, the stack among them), its human just gained priority
    with a spell or an attack to answer, or holds it having just reached (or gained it
    in) their own main phase or the opponent's end step."""
    if state.get("winner") or state.get("drawn"):
        return True
    board = board_signature(state)
    if any(board[key] != before.get(key) for key in board.keys() - _POSITION_ONLY):
        return True
    step = state.get("step")
    gained = holds_priority(state, player) and not holds_priority(before, player)
    # The board may have been stored on a draft wake, before priority got here.
    if gained and (state.get("stack") or (state.get("combat") or {}).get("attacks")):
        return True
    mine = state.get("active_player") in decides_for(state, player)
    window = step in ("precombat_main", "postcombat_main") if mine else step == "end_step"
    return window and (gained or step != before.get("step")) and holds_priority(state, player)


def decides_for(state: dict[str, Any], me: str) -> frozenset[str]:
    """Every player whose held priority or pending decision is `me`'s move.

    Ordinarily just `me`. CR 723.5: while one player controls another, the
    controller "makes all choices and decisions the controlled player is
    allowed to make", and CR 723.3 leaves the controlled player holding
    priority and still the active player - so `priority_holder` and
    `pending_decision.player` name the controlled player while the move is the
    controller's. `players[].decisions_made_by` (`serialize._player_view`) is
    what says so: this adds every player it names `me` for, and drops `me`
    itself while somebody else is deciding for `me`, whose own priority is
    then nothing `me` can act on (the engine refuses it, CR 723.5).

    Destinations never read this: "mine" and "opponent" stay about whose
    *turn* it is, relative to `me` (`autopass_stop_reason`)."""
    names: set[str] = set()
    controlled = False
    for block in state.get("players") or ():
        if not isinstance(block, dict) or not isinstance(block.get("username"), str):
            continue
        decider = block.get("decisions_made_by") or block["username"]
        if block["username"] == me and decider != me:
            controlled = True
        if decider == me:
            names.add(block["username"])
    if not controlled:
        names.add(me)
    return frozenset(names)


def decided_by(state: dict[str, Any], me: str) -> str | None:
    """Who is making `me`'s decisions this turn when it is somebody else
    (CR 723.5), else None - read off `me`'s own `decisions_made_by`."""
    for block in state.get("players") or ():
        if isinstance(block, dict) and block.get("username") == me:
            decider = block.get("decisions_made_by")
            return decider if isinstance(decider, str) and decider != me else None
    return None


def controlled_notice(state: dict[str, Any], me: str) -> str | None:
    """The engine's own CR 723.5 sentence while somebody else decides for
    `me` (`player_control.refusal`), else None."""
    decider = decided_by(state, me)
    return None if decider is None else f"{decider} is making {me}'s decisions this turn (CR 723.5)"


def held_by_sickness(card: dict[str, Any]) -> bool:
    """Whether summoning sickness stops this card view attacking or using {T}
    (CR 302.6). The view's flag does not look at haste (CR 702.10b)."""
    keywords = card.get("keywords") or ()
    return bool(card.get("summoning_sick")) and not any(k.lower() == "haste" for k in keywords)


def holds_priority(state: dict[str, Any], me: str) -> bool:
    """Whether the priority held right now is `me`'s to act on (`decides_for`)."""
    holder = state.get("priority_holder")
    return holder is not None and holder in decides_for(state, me)


def decision_is_mine(pending: Any, state: dict[str, Any], me: str) -> bool:
    """Whether `pending` (a `pending_decision` block) is `me`'s to answer -
    addressed to `me`, or to a player `me` is deciding for (`decides_for`)."""
    return isinstance(pending, dict) and pending.get("player") in decides_for(state, me)


def paused_on_another(state: dict[str, Any], me: str) -> bool:
    """Whether the game stands still on a decision that is not `me`'s. Whoever
    `priority_holder` names then has no move: a pass would pause too, and be
    stored over the question the other seat is answering (`_pass_until_once`)."""
    pending = state.get("pending_decision")
    over = state.get("winner") or state.get("drawn")
    return pending is not None and not over and not decision_is_mine(pending, state, me)


def compute_wake_reason(
    state: dict[str, Any],
    before: dict[str, Any] | None,
    player: str,
    *,
    wake_to_draft: bool = False,
    draft_staged: bool = False,
) -> str | None:
    """Which wake condition holds for `player` in `state`, or `None`.

    `before` is this seat's filtered view captured when the call began (or
    `None` for a caller that never had one, e.g. a bare status poll) - see the
    module docstring for why "you have priority" alone is not enough.

    `wake_to_draft` (S2 A6, advisor-only - `mcp.wait_for_priority` refuses it
    outright for a seat) adds one more condition, checked last: the board
    changed while `player` does *not* hold priority, provided `draft_staged`
    is false. This is the buddy's own heads-up to start drafting - "the
    opponent just did something, and you have nothing held back yet" - and it
    steps aside the moment a draft *is* staged, because a buddy holding one
    already has the one thing this condition exists to prompt for; it wakes
    again on its own once that draft goes stale (`resolve_advice_draft` drops
    it, and the very next poll's board is "changed" again relative to
    whatever board this seat last saw).
    """
    pending = state.get("pending_decision")
    if state.get("winner") or state.get("drawn"):
        return "game over"
    pregame = state.get("pregame")
    if isinstance(pregame, dict):
        # A game booted from decklists *rests* in CR 103.5's mulligan step and
        # then in CR 103.6's opening-hand step before CR 103.8's first turn.
        # Nobody has priority in either (nothing in CR 103.5 or CR 103.6 grants
        # any), so without this a seat sat in `wait_for_priority` until it timed
        # out while the game waited on that very seat to declare.
        if player in (pregame.get("awaiting_mulligan") or []):
            return "the game is waiting on your CR 103.5 mulligan declaration"
        if pregame.get("opening_hand_actor") == player:
            return "it is your turn to take CR 103.6 opening-hand actions, or finish"
        # ...but a seat that has already declared and is waiting on somebody
        # else's declaration is NOT woken. This used to return "the game has
        # not started yet: another seat owes a pregame declaration", and a
        # non-None reason is exactly what makes `block_until_wake` return
        # before its bound - so every `wait_for_priority(max_seconds=...)` a
        # seat made in the pregame came straight back with an unchanged board
        # and the seat spent a whole inference on it. A live pod
        # (`mtg-seat-3b6613e0`) ran 53 of those back to back, one every 3.2
        # seconds for the whole time its human opponent spent thinking, each
        # answer byte-identical to the last.
        #
        # It is not a wake because there is nothing there to act on. CR 103.5:
        # "First, the starting player declares whether they will take a
        # mulligan. Then each other player in turn order does the same. Once
        # each player has made a declaration, all players who decided to take
        # mulligans do so at the same time" - a seat that has declared has no
        # further move until every seat has, and CR 103.6's opening-hand
        # actions do not begin until "the mulligan process (see rule 103.5) is
        # complete". That is the definition of `NOTHING_NEW_YET`, so `None` is
        # the honest answer and the bounded wait gets to do its job. Both
        # rules were read in full (`mise run rules:find`) in the session that
        # changed this.
        return None
    if decision_is_mine(pending, state, player):
        return f"a decision is waiting for you: {pending.get('prompt')}"
    if (
        state.get("step") in ("untap", "cleanup")
        and state.get("active_player") in decides_for(state, player)
        and not state.get("stack")
    ):
        return "nobody gets priority in this step and it is your turn: advance the game"
    if state.get("stack") and holds_priority(state, player):
        # The engine refuses `advance` outright while the stack is non-empty
        # (CR 500.2, 117.4) - steer towards the one action that is ever legal
        # here, rather than let a player whose `pass` was refused for some
        # other reason fall back to `advance` and bounce off that refusal too.
        return "the stack is non-empty and you have priority: pass_priority to let it resolve"
    if holds_priority(state, player) and (
        before is None or board_signature(state) != board_signature(before)
    ):
        return "you have priority and the board has changed"
    if (
        wake_to_draft
        and not draft_staged
        and not holds_priority(state, player)
        and (before is None or board_signature(state) != board_signature(before))
    ):
        return DRAFT_TIME_WAKE_REASON
    return None


#: `compute_wake_reason`'s `wake_to_draft` answer (S2 A6) - said out loud so
#: `resolve_advice_draft`'s own stale-then-rewoken loop and any test asserting
#: on it have one string to check rather than a substring guess.
DRAFT_TIME_WAKE_REASON = (
    "the board changed and nothing is staged yet: this is not your human's "
    "priority, but it is a good moment to look and stage_advice for the "
    "window you expect next, so a draft is ready the instant it is"
)


#: `block_until_wake`'s answer when it checked and no wake condition holds
#: yet - poll-and-return (see the module docstring's "No transport-level
#: block left to outlast"): the caller polls by calling again itself, rather
#: than this function holding a request open to notice the change for it.
NOTHING_NEW_YET = "nothing new yet - call again to check"

#: The wait's answer, and a run's `stopped_because`, once a read of the game
#: answers 404 or 410: the lobby released it or somebody deleted it
#: (`lobby.reset_game`), so nothing will ever wake this seat in it again.
#: Before this, the 404 body read as a board where nothing was new and the
#: wait polled a deleted game for its whole bound.
GAME_GONE = (
    "the game is gone: it was released or deleted, so there is nothing left to wait for "
    "or to play in it - stop calling the game tools for it"
)

#: The wait's answer, and a run's `stopped_because`, when its caller stopped
#: it (`should_stop`: an MCP call cancelled by an interrupt) before it woke.
WAIT_INTERRUPTED = (
    "the wait was interrupted before anything new happened - call again if you still need to wait"
)

#: The statuses a game read answers once the game is gone.
GAME_GONE_STATUSES = frozenset({404, 410})


def game_gone(seat: Any) -> bool:
    """Whether `seat`'s latest `fetch_state` found its game gone."""
    return getattr(seat, "last_state_status", None) in GAME_GONE_STATUSES


def _arming_moment(state: dict[str, Any], me: str) -> bool:
    """Whether `state` is genuinely `me`'s own moment to have armed scripts
    fire on it (S2 review finding 6): never once the game is over (winner
    or drawn); a decision pending for `me` (in which case `priority_holder`
    cannot be trusted - a paused command rolls the committed game back to
    before the attempt, so the value it carries is simply whoever held
    priority *before* the freeze, not "nobody" - see `_pass_until_once`'s
    own docstring); otherwise `me` genuinely holding priority right now,
    fresh off this very `state`, never a stale reading from before a pause
    that has since cleared."""
    if state.get("winner") or state.get("drawn"):
        return False
    pending = state.get("pending_decision")
    if pending is not None:
        return decision_is_mine(pending, state, me)
    return holds_priority(state, me)


#: Ceiling for `max_seconds` on `block_until_wake`/`pass_until` - the bound
#: that makes bringing a server-side wait back at all safe. MCP 2026-07-28
#: removing resumability (SEP-2577) is why the old *unbounded* wait (up to
#: 570 seconds) was removed outright rather than merely shortened: a call
#: that blocks holding the request open loses it outright if the underlying
#: stream breaks mid-wait, and that risk scales with how long it sits open.
#: This keeps the bound small - comfortably under both this seat's own
#: game-API client timeout (`CLIENT_TIMEOUT_SECONDS`, 30s) and any
#: transport-level read timeout a real MCP client enforces on a single tool
#: call - so the call still always returns, on its own schedule, rather than
#: risking the connection outliving it. A caller-requested `max_seconds`
#: above this is silently capped, never honoured past it.
MAX_WAIT_SECONDS = 25.0

#: How often a bounded wait re-checks the wake condition. Short enough that a
#: wake condition is noticed promptly once it actually holds; long enough not
#: to hammer the game API with a read every few milliseconds.
WAIT_POLL_SECONDS = 1.0

#: `Seat._wake_signatures.get(seat.uid, ...)`'s "nothing cached yet" default -
#: never a real `board_signature`, which is always a `dict` (possibly empty),
#: so `is` against this tells "never woken" apart from "last woken on a board
#: whose signature happened to be falsy".
_NO_CACHED_WAKE_SIGNATURE = object()


def block_until_wake(
    seat: Seat,
    before: dict[str, Any] | None,
    max_seconds: float = 0.0,
    should_stop: Callable[[], bool] | None = None,
    *,
    wake_to_draft: bool = False,
    draft_staged: bool = False,
    answered: list[Any] | None = None,
    sit_out_pauses: bool = False,
    wake_if: Callable[[dict[str, Any]], bool] | None = None,
) -> dict[str, Any]:
    """Check this seat's own state, right now - and, if nothing has changed
    yet, keep checking for up to `max_seconds` (capped at `MAX_WAIT_SECONDS`)
    before giving up and returning `NOTHING_NEW_YET` anyway. Left at its
    default `0.0`, this is exactly the single check-and-return it has always
    been: never blocks, never sleeps.

    This used to poll in an *unbounded* loop for up to a caller-given
    `max_seconds` (60 by default, and an MCP client could ask for more),
    holding one HTTP request open the whole time it waited - up to 570
    seconds for `wait_for_priority` (`mcp.py`). MCP protocol revision
    2026-07-28 removed resumability (SEP-2577): a tool call that blocks like
    that loses the request outright if the underlying stream breaks
    mid-wait, with no way for either side to recover it, so that wait was
    removed outright rather than shortened - the module docstring's "No
    transport-level block left to outlast" section covers the history.

    That removal traded one problem for another: an agent seat with nothing
    to do had no way to wait at all, and started busy-polling with an
    escalating `Bash sleep` between calls instead - the exact log noise a
    predecessor's `pass` re-issued every 1200ms forever was supposed to be
    the last of. `max_seconds` is the bounded version of the wait that was
    removed: it still always returns on its own, and it is capped small
    enough that the SEP-2577 hazard stays negligible (a stream breaking
    during a wait of at most `MAX_WAIT_SECONDS` is the same order of risk as
    it breaking during any other single request) while giving a seat
    something to actually sit on instead of a Bash sleep-and-retry loop it
    has to invent for itself. A caller that needs longer than the bound just
    calls again - `NOTHING_NEW_YET` after the bound elapses says so exactly
    the way it always has, just later than an immediate check would.

    Never touches `store.locked` even while waiting - see the module
    docstring's "why this cannot deadlock": every iteration is an ordinary
    read, and `time.sleep` between them holds nothing.

    `before=None` is not "no baseline" any more - it is "no baseline *for
    this call*", and falls back to `seat`'s own cached `board_signature` from
    the last time a wait woke it (`seat._wake_signatures`, keyed by
    `seat.uid`; empty the first time this uid is ever seen). Without that
    fallback, `compute_wake_reason`'s priority branch treats `before is None`
    as "always different", so a caller with nothing to hand in - `wait_for_
    priority`, `seat_cli wait` - woke on *every* call merely because its
    player held priority, board unchanged or not: an advisor sitting on its
    human's decision spun forever, burning an inference each time. A caller
    that DOES have a real prior board (`run_action`) still passes it
    explicitly and this cache is never consulted for it - only ever a
    fallback for "nothing to compare against", never a second opinion on top
    of one the caller already has.

    The cache is written back on every genuine wake (`reason is not None`),
    regardless of which `before` produced it - `run_action`'s own explicit-
    `before` wake refreshes it too, so a seat's next *bare* wait always diffs
    against the most recent board this seat has actually been shown, whoever
    last saw it.

    `wake_to_draft`/`draft_staged` (S2 A6) thread straight into `compute_wake_
    reason` - see its own docstring. Both default false, which is every
    caller before this feature existed.

    `wake_if` (`wait_and_arm`, a buddy's armed scripts): one more reason to
    wake, asked of a board that changed but woke nobody.

    `sit_out_pauses` (`wait_after_action`): a game paused on somebody else's
    decision (`paused_on_another`) never wakes the seat.
    """
    bare = before is None
    if before is None:
        cached = seat._wake_signatures.get(seat.uid, _NO_CACHED_WAKE_SIGNATURE)
        if cached is not _NO_CACHED_WAKE_SIGNATURE:
            before = cached
    max_seconds = max(0.0, min(max_seconds, MAX_WAIT_SECONDS))
    deadline = time.monotonic() + max_seconds
    while True:
        state = seat.fetch_state()
        if game_gone(seat):
            return {"state": state, "wake_reason": GAME_GONE, "recent_log": seat.recent_log()}
        if should_stop is not None and should_stop():
            return {
                "state": state,
                "wake_reason": WAIT_INTERRUPTED,
                "recent_log": seat.recent_log(),
            }
        if answered is not None:
            # A decision with one legal answer is answered here and never
            # wakes the seat (`auto_answer_forced`); `answered` collects them.
            _answered_state, entries = auto_answer_forced(seat, state)
            answered.extend(entries)
            if answered_cleanly(entries):
                continue
        reason = compute_wake_reason(
            state, before, seat.player, wake_to_draft=wake_to_draft, draft_staged=draft_staged
        )
        # A buddy cannot answer what it is woken for, so a pending decision or mulligan its
        # human sits on would wake it on every call, and so would each step: see `advisor_wakes`.
        if (
            seat.advise
            and bare
            and before is not None
            and not advisor_wakes(state, before, seat.player)
        ):
            reason = None
        if seat.advise and reason is None:
            if _draft_window_reached(seat, state):
                reason = "the window of your staged draft is here"
            elif (
                wake_if is not None
                and (before is None or board_signature(state) != board_signature(before))
                and wake_if(state)
            ):
                reason = "an armed script applies"
        if sit_out_pauses and paused_on_another(state, seat.player):
            reason = None
        remaining = deadline - time.monotonic()
        if reason is not None or remaining <= 0:
            if reason is not None:
                seat._wake_signatures[seat.uid] = board_signature(state)
            # `recent_log` is a sibling of `state`, never a key inside it:
            # callers hand this very `state` back as the next call's `before`
            # (`run_action`, and `test_action_flow.py`), and `board_signature`
            # would then read a growing log as "the board has changed" and
            # wake the seat for its own history.
            return {
                "state": state,
                "wake_reason": reason or NOTHING_NEW_YET,
                "recent_log": seat.recent_log(),
            }
        time.sleep(min(WAIT_POLL_SECONDS, remaining))


def _draft_window_reached(seat: Seat, state: dict[str, Any]) -> bool:
    """Whether `seat` holds a staged draft that this answer would post or drop
    (`resolve_advice_draft`): its window is here and its human holds priority."""
    entry = seat._advice_drafts.get(seat.uid)
    return (
        entry is not None
        and entry.get("action") is not None
        and holds_priority(state, seat.player)
        and draft_window_status(entry["window"], state, seat.player) == "reached"
    )


def _judge_armed_scripts(
    seat: Seat,
    corpora: dict[tuple[str, str], dict[str, Any]] | None,
    *,
    arm: list[str] | None,
    arm_reasoning: str,
    opposing_archetype: str,
    inputs: dict[str, Any] | None,
) -> dict[str, Any] | str | None:
    """`playscripts.arming.arm`, imported lazily: `playscripts` imports this
    module (`script_tools`/`runtime` both read `Seat`/`scripts_enabled_here`
    off it), so importing it back here at module load time would cycle.
    `None` when there is nothing to arm - an empty `arm`, or a caller (like
    `run_action`'s own post-action wake) that never passed a `corpora` cache
    to judge against at all.

    API-7: this only ever judges - `arm()` itself never runs anything any
    more, so there is no run-time budget left to thread through here (the
    old `max_seconds`/`should_stop` this function used to hand down existed
    only for `script_tools.run`, which is gone)."""
    if not arm or corpora is None:
        return None
    from .playscripts import arming as playscript_arming

    return playscript_arming.arm(
        seat,
        corpora,
        arm=arm,
        arm_reasoning=arm_reasoning,
        opposing_archetype=opposing_archetype,
        inputs=inputs,
    )


def _merge_armed(result: dict[str, Any], armed: dict[str, Any] | str | None) -> None:
    """Splice one `_judge_armed_scripts` answer (`playscripts.arming.arm`)
    into `result` (a `block_until_wake`-shaped or `pass_until`-shaped dict,
    both of which carry a `state` key). `armed_applying` (the ids currently
    applying - never a list of fired runs, API-7), `armed_conflict`,
    `armed_unregistered` and `armed_facts_unavailable` are added when
    present. `armed_applying` is also written onto `result["state"]` itself
    - never replacing `state` wholesale, since judging never mutates the
    board - so `script_tools.applicable_hint` can read it straight off the
    very `state` it is about to build `scripts.applicable` from and mark/
    reorder the play it names, with no second wiring path."""
    if armed is None:
        return
    if isinstance(armed, str):
        result["armed_refusal"] = armed
        return
    applying = armed.get("applying") or []
    result["armed_applying"] = applying
    if "armed_conflict" in armed:
        result["armed_conflict"] = armed["armed_conflict"]
    if "armed_unregistered" in armed:
        result["armed_unregistered"] = armed["armed_unregistered"]
    if "armed_facts_unavailable" in armed:
        result["armed_facts_unavailable"] = armed["armed_facts_unavailable"]
    if applying and isinstance(result.get("state"), dict):
        result["state"]["armed_applying"] = applying


#: Every key `wait_and_arm`'s own answer can carry beyond `state`/
#: `wake_reason`/`recent_log` - this module's own docstring above states the
#: full documented contract (`armed_applying`, `armed_conflict`,
#: `armed_error`, `armed_unregistered`) plus `armed_refusal` (`_arming_
#: moment`'s own bad-request refusal, S2 A3) and `armed_facts_unavailable`
#: (`_merge_armed`, D2). A caller that forwards `wait_and_arm`'s answer onto
#: a seat-facing state (`mcp.py`'s `wait_for_priority`, `seat_cli.py`'s
#: `wait`) must copy every one of these, not a subset it happened to
#: remember: `armed_error` in particular is the only way a seat can tell
#: "nothing applies" apart from "arming itself crashed", and a caller that
#: drops it silently reports the crash as though nothing had been armed at
#: all. Updated in step with `_merge_armed`/`arming.arm`'s own answer shape -
#: whichever field moves here is exactly what a seat-facing caller must
#: start (or stop) copying.
ARMED_RESULT_FIELDS = (
    "armed_applying",
    "armed_conflict",
    "armed_refusal",
    "armed_error",
    "armed_unregistered",
    "armed_facts_unavailable",
)


def _reissue_while_idle(
    attempt: Callable[[float, dict[str, Any] | None], dict[str, Any]],
    idle: Callable[[dict[str, Any]], bool],
    max_seconds: float,
    reissue_seconds: float,
    should_stop: Callable[[], bool] | None,
) -> dict[str, Any]:
    """L2: re-issue a capped wait that came back idle, below the model.

    Prod, game 9cec3866 (2026-09-23): every model reply costs 27-100s of
    inference, so a wait that hands back "nothing new yet" at its
    `MAX_WAIT_SECONDS` cap costs a whole inference just to decide to call
    again - and the opponent's move sits unseen for that long. Here the call
    is made again with the same arguments (`attempt(seconds, previous)`: the
    previous idle answer, whose own `resume` a `pass_until` carries forward)
    until `idle` is false or `reissue_seconds` from entry have gone by. Each
    attempt keeps its own `MAX_WAIT_SECONDS` cap and returns on its own; the
    outer bound is what the transport's client allows a single tool call
    (`mcp.IDLE_REISSUE_SECONDS`). A zero `max_seconds` is a poll, never
    re-issued; an interrupt (`should_stop`) ends it."""
    started = time.monotonic()
    result = attempt(max_seconds, None)
    if max_seconds <= 0:
        return result
    while idle(result):
        remaining = started + reissue_seconds - time.monotonic()
        if remaining <= 0 or (should_stop is not None and should_stop()):
            break
        result = attempt(min(max_seconds, remaining), result)
    return result


def wait_and_arm(
    seat: Seat,
    before: dict[str, Any] | None,
    max_seconds: float = 0.0,
    should_stop: Callable[[], bool] | None = None,
    *,
    corpora: dict[tuple[str, str], dict[str, Any]] | None = None,
    arm: list[str] | None = None,
    arm_reasoning: str = "",
    opposing_archetype: str = "*",
    inputs: dict[str, Any] | None = None,
    wake_to_draft: bool = False,
    draft_staged: bool = False,
    reissue_seconds: float = 0.0,
    answer_forced: bool = False,
) -> dict[str, Any]:
    """`block_until_wake`, then judge this seat's armed scripts
    (`playscripts.arming.arm`, API-7 - never runs anything) once the wait
    actually wakes it for a real reason - never on a bare `NOTHING_NEW_YET`,
    a game-gone answer, or an interrupted wait, since none of those is "this
    seat holding priority or a decision pending for it", the one moment
    arming is allowed to act.

    Arming is preferred, never mandatory: `arm` left empty (the default)
    makes this behave exactly like `block_until_wake` always has - this is
    `mcp.wait_for_priority`'s and `mcp-seat wait`'s own wrapper, not a
    replacement for `block_until_wake` itself (`run_action`'s own post-action
    wake check keeps calling that directly, and judges nothing).

    `wake_to_draft`/`draft_staged` (S2 A6) are threaded straight through to
    `block_until_wake` and nowhere else in here - a draft-time wake is not one
    of the "judge the armed scripts" reasons above, only `wake_reason` gains a
    new possible value (`compute_wake_reason`'s own docstring).

    L2: `reissue_seconds` re-issues a `NOTHING_NEW_YET` wait below the model
    (`_reissue_while_idle`) until a real wake or `reissue_seconds` from entry,
    so arming still judges only the one real wake. 0.0 (the default) never
    re-issues.

    `answer_forced` (`mcp.wait_for_priority`): decisions with exactly one
    legal answer are answered while waiting, listed under `auto_answered`."""
    answered: list[Any] | None = [] if answer_forced else None
    if arm:
        from .playscripts import arming as playscript_arming

        problem = playscript_arming.validate_arm_request(
            arm, arm_reasoning, opposing_archetype, inputs
        )
        if problem is not None:
            # S2 review finding 7: refused before the wait itself ever
            # runs - a single immediate check (`max_seconds=0.0`, never the
            # caller's own bound), the same honest board `block_until_wake`
            # always answers with, just never entering its own bounded
            # poll loop for an arm request that cannot use it anyway.
            woken = block_until_wake(
                seat,
                before=before,
                max_seconds=0.0,
                should_stop=should_stop,
                wake_to_draft=wake_to_draft,
                draft_staged=draft_staged,
                answered=answered,
            )
            if answered:
                woken["auto_answered"] = answered
            woken["armed_refusal"] = problem
            return woken

    judged_board: dict[str, Any] | None = None

    def armed_applies(state: dict[str, Any]) -> bool:
        nonlocal judged_board
        # A step-only change wakes nobody, so the same board comes back every poll.
        if not _arming_moment(state, seat.player) or board_signature(state) == judged_board:
            return False
        judged_board = board_signature(state)
        try:
            judged = _judge_armed_scripts(
                seat,
                corpora,
                arm=arm,
                arm_reasoning=arm_reasoning,
                opposing_archetype=opposing_archetype,
                inputs=inputs,
            )
        except Exception:  # noqa: BLE001 - wake: the judge below reports it
            return True
        return isinstance(judged, dict) and bool(
            judged.get("applying") or judged.get("armed_conflict")
        )

    woken = _reissue_while_idle(
        lambda seconds, previous: block_until_wake(
            seat,
            before=before,
            max_seconds=seconds,
            should_stop=should_stop,
            wake_to_draft=wake_to_draft,
            draft_staged=draft_staged,
            answered=answered,
            wake_if=armed_applies if arm else None,
        ),
        lambda answer: answer["wake_reason"] == NOTHING_NEW_YET,
        max_seconds,
        reissue_seconds,
        should_stop,
    )
    if answered:
        woken["auto_answered"] = answered
    if woken["wake_reason"] in (NOTHING_NEW_YET, GAME_GONE, WAIT_INTERRUPTED):
        return woken
    if not _arming_moment(woken["state"], seat.player):
        # S2 review finding 6: `compute_wake_reason` answers a bare "game
        # over" as a real wake once a winner or a draw is set, and none of
        # the three reasons excluded above catch that - there is nothing
        # left here for an armed script to do.
        return woken
    if not arm:
        return woken
    try:
        armed = _judge_armed_scripts(
            seat,
            corpora,
            arm=arm,
            arm_reasoning=arm_reasoning,
            opposing_archetype=opposing_archetype,
            inputs=inputs,
        )
    except Exception as exc:  # noqa: BLE001 - arming must never cost the wait its own answer
        # S2 review finding 2: nothing between here and `playscripts.arming.arm`
        # caught an exception before this (`_guarded`, the MCP decorator, only
        # catches `httpx.HTTPError`), so a bug in arming crashed the whole
        # wait - losing the board it had already fetched - rather than just
        # failing to judge. `woken` is already a complete, honest answer to
        # the wait itself; arming failing must never take that away from the
        # caller, so it is logged once and noted, not raised.
        logger.exception("arming raised for %s while judging %r", seat.uid, arm)
        woken["armed_error"] = f"arming raised {type(exc).__name__}: {exc}"
        return woken
    _merge_armed(woken, armed)
    return woken


def wait_after_action(
    seat: Seat,
    result: dict[str, Any],
    *,
    reissue_seconds: float,
    should_stop: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """`run_action`'s answer, held back until this seat's next real decision.

    An action that gave priority away used to answer "nothing new yet", and
    the model spent a whole reply only to call a wait. This waits right here,
    for at most `reissue_seconds`, and puts the board that woke the seat into
    `result`; the action's own `outcome`/`pass_outcome`/`first` stay.

    `result` comes back unchanged when there is nothing to wait for: the seat
    already has a move, the action or its pass was refused or has an unknown
    outcome (both `allowed: False`), or the seat is an advisor's. A game
    paused on another player's decision is no move, whoever `priority_holder`
    names. `before` is `{}` because the seat has no move when the wait starts,
    so holding priority at all is news. Passes nothing, ever."""
    state = result.get("state")
    if (
        reissue_seconds <= 0
        or seat.advise
        or not isinstance(state, dict)
        or _refused(result.get("outcome"))
        or _refused(result.get("pass_outcome"))
        or (
            compute_wake_reason(state, {}, seat.player) is not None
            and not paused_on_another(state, seat.player)
        )
    ):
        return result
    answered: list[Any] = []
    try:
        woken = _reissue_while_idle(
            lambda seconds, _previous: block_until_wake(
                seat,
                before={},
                max_seconds=seconds,
                should_stop=should_stop,
                answered=answered,
                sit_out_pauses=True,
            ),
            lambda answer: answer["wake_reason"] == NOTHING_NEW_YET,
            min(MAX_WAIT_SECONDS, reissue_seconds),
            reissue_seconds,
            should_stop,
        )
    except httpx.HTTPError:
        # The action landed: losing the API mid-wait must not lose its outcome.
        return result
    result.update(woken)
    result["held_priority"] = holds_priority(woken["state"], seat.player) and not paused_on_another(
        woken["state"], seat.player
    )
    if answered:
        result["auto_answered"] = [*result.get("auto_answered", []), *answered]
    if "available_actions" in result and woken["wake_reason"] != GAME_GONE:
        result["available_actions"] = available_actions(seat, woken["state"])
    return result


def available_actions(seat: Seat, state: dict[str, Any]) -> dict[str, Any]:
    """What this seat can actually do right now - `GET .../legal-actions`
    (`app.py`), the api's own door onto Phase 1's enumeration surface,
    `machines.legal_actions.legal_actions(game, player)` in the engine.

    T11 replaces what this function used to be: one HTTP `dry_run` round trip
    per hand card, per graveyard/exile card with a `cast_options` entry, and
    per battlefield ability, each collapsed into a bare boolean before ever
    reaching this seat. That probe could only ever report "yes" or "no" - a
    dry run either succeeds or it does not - so a modal or X spell whose
    affordability genuinely cannot be judged yet (CR 107.3a: X is not
    announced until the spell is cast) always came back `castable: false`,
    indistinguishable from a card with no red mana in play. The engine's own
    enumeration carries a third answer, `Affordability.UNKNOWN`
    (`models/action.py`), and this function surfaces it rather than hiding it
    the way the old probe structurally had to - each entry under `actions`
    below carries its own `affordable` (`"yes"`/`"no"`/`"unknown"`) and
    `unaffordable_reason`, in the engine's own words.

    One HTTP call, not N: the server computes the whole pool in one request
    (CR 118.6 - an unpayable cast is still a legal one, so nothing here is
    dropped for being unaffordable), rather than this seat driving one dry
    run per candidate itself.

    Nothing here can leak the opponent's hand, either library, or an
    opponent's own cast options: `legal_actions` enumerates only what
    `seat.player` themself controls or holds (its own module docstring), the
    same guarantee the old probe leaned on `visibility.py`'s redaction for.

    `attackers_requested`/`blockers_requested` are read straight off
    `state["pending_decision"]["kind"]` - a `declare_attackers`/
    `declare_blockers` pause (CR 508.1, CR 509.1) addressed to this seat *is*
    this seat's moment to declare, the one case where a pending decision
    names the single legal thing to do rather than merely narrowing the pool
    (which `legal_actions` itself already does server-side: while a decision
    stands, `actions` holds nothing but that decision's own answers, for the
    player it addresses - see the endpoint's own docstring).

    **An empty `actions` means "you legally cannot do anything", and nothing
    else.** Every way this call can fail instead - the API unreachable, a
    read timeout, a 4xx/5xx, a body that is not the expected JSON - comes
    back with `actions_error` naming what went wrong, and `run_action`
    embeds that in all seven of its own answers. Without it a 404 or a 500
    carrying a JSON body parsed cleanly into `payload.get("actions", [])` and
    reached the seat as a silent, confident empty pool - and `Seat.http`
    never calls `raise_for_status`, so nothing upstream would have caught it
    either. The old per-candidate probe degraded on `httpx.HTTPError` for
    exactly this reason; one call in place of N makes the single failure
    total rather than partial, which is a reason to guard it harder, not
    less. The timeout guard is the same `_AMBIGUOUS_TIMEOUTS` split
    `call_json` documents, for the same reason: this is a plain read, so a
    timeout here changed nothing server-side - it is reported, never raised,
    because `run_action` calls this on paths that have already performed a
    mutating action and must still return that action's own outcome.
    """
    try:
        response = seat.http.get(
            f"/api/games/{seat.game_id()}/legal-actions",
            params={
                "uid": seat.uid,
                "player": seat.player,
                # Opt in to the per-action legal-target candidates
                # (`app._attach_target_candidates`). A seat pays ~106 ms of
                # server time for them on a 28-permanent board and saves a
                # whole round trip - and so a whole inference cycle - per
                # action; the browser, which does not set this, asks the same
                # endpoint on a 1.2s poll and already has the board on screen.
                "candidates": True,
            },
        )
    except _AMBIGUOUS_TIMEOUTS as exc:
        return _actions_unavailable(state, f"the legal-actions call timed out: {exc}")
    except httpx.HTTPError as exc:
        return _actions_unavailable(state, f"could not reach the API for legal actions: {exc}")
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if response.status_code != 200 or not isinstance(payload, dict):
        detail = payload.get("detail") if isinstance(payload, dict) else response.text.strip()
        return _actions_unavailable(
            state, f"the legal-actions call answered HTTP {response.status_code}: {detail}"
        )
    return _actions_view(
        state, payload.get("actions") or [], None, not_now=payload.get("not_now") or []
    )


#: What the envelope says once, rather than every row saying it twenty times.
#: Two facts a reader of `actions` needs and cannot get from any single entry:
#: that a `targets` block is ready to be handed straight back, and that a row
#: without one is not a row with no legal targets. CR 118.6 keeps an unpayable
#: cast in the list, and enumerating what it could point at would be bytes
#: spent on a list the seat can do nothing with - so `affordable: "no"` rows
#: carry no candidates, and that is a statement about affordability, never
#: about the board.
TARGETS_NOTE = (
    "an action that targets carries `targets.slots[].candidates` - hand one straight back "
    'as `targets`. A row with `affordable: "no"` is listed (CR 118.6: an unpayable cast is '
    "still a legal one) but carries no candidates, because it cannot be taken yet - that is "
    "NOT 'nothing is legal for it'. `targets.understood: false` means the engine could not "
    "read the targeting phrase and will not guess; name targets yourself."
)


def _actions_view(
    state: dict[str, Any],
    actions: list[Any],
    error: str | None,
    *,
    not_now: list[Any] | None = None,
) -> dict[str, Any]:
    pending = state.get("pending_decision")
    kind = pending.get("kind") if pending is not None else None
    view: dict[str, Any] = {
        "actions": actions,
        # F1: kept apart from `actions` end to end - never merged in, never
        # read by `legal_actions_before`, auto-pass, a "nothing legal" check,
        # a play offer, or the baseline seat's own choice, every one of which
        # reads `actions` alone. `mcp._compact_actions` is what renders these
        # for a seat, each marked `castable_now: "no"` so no tool downstream
        # of it could mistake one for legal.
        "not_now": not_now if not_now is not None else [],
        "attackers_requested": kind == "declare_attackers",
        "blockers_requested": kind == "declare_blockers",
        "pending_decision": pending,
    }
    if any(isinstance(action, dict) and action.get("target_slots") for action in actions):
        view["targets_note"] = TARGETS_NOTE
    if error is not None:
        view["actions_error"] = error
    return view


def _actions_unavailable(state: dict[str, Any], reason: str) -> dict[str, Any]:
    """`available_actions`' answer when the call itself failed: an empty pool
    that says so, rather than one a reader would take for "nothing is legal".
    `attackers_requested`/`blockers_requested`/`pending_decision` are still
    filled in - they are read off the state this seat already has in hand,
    not off the failed call, so they stay true."""
    return _actions_view(
        state,
        [],
        f"{reason} - this is NOT 'you have nothing legal to do': the list could not be "
        "fetched at all. Read your state, or call again.",
    )


def _refused(outcome: Any) -> bool:
    return isinstance(outcome, dict) and outcome.get("allowed") is False


def _game_over(outcome: Any) -> bool:
    """Whether `outcome` is `commands.GameOverError`'s own 409 (CR 104.1) -
    `type: game_over`, named by the server precisely so a client can tell
    this refusal apart from an ordinary one without parsing the sentence
    (see `GameOverError`'s own docstring). It also carries `allowed: False`,
    so `_refused` is true of it too - this is the one case `run_action`'s own
    refusal branch must not answer with `held_priority: True`/"still your
    move": the game is over, so there is no move left to hold (B8-07)."""
    return isinstance(outcome, dict) and outcome.get("type") == "game_over"


def added_mana(outcome: Any) -> bool:
    """Whether `outcome` is a successful activation of a *mana* ability -
    `engine_api.activate_ability` marks exactly those `mana_ability: True`,
    because `Game.activate_ability` returns no stack object for them.

    Why `run_action` treats that as "hold priority" no matter what the caller
    asked for: a mana ability does not use the stack and resolves immediately
    (CR 605.3b), so there is nothing to release priority *for* - and releasing
    it is actively destructive. The auto-pass here is one half of "all players
    pass in succession while the stack is empty", which ends the phase or step
    (CR 500.2, CR 505.2); as it ends, "any unspent mana left in a player's mana
    pool empties" (CR 500.5). So the harness's convenience pass could throw
    away the very mana the call had just made, along with the rest of the
    seat's own main phase. CR 117.3c gives the activating player priority back
    ("if a player has priority when they cast a spell, activate an ability, or
    take a special action, that player receives priority afterward"); for a
    mana ability, keeping it is the only sane default.
    """
    return isinstance(outcome, dict) and outcome.get("mana_ability") is True


def _unknown_outcome(outcome: Any) -> bool:
    """Whether `outcome` is `call_json`'s ambiguous-timeout marker, not an
    ordinary rules refusal - see `UNKNOWN_OUTCOME`. Checked before
    `_refused`: both shapes carry `allowed: False`, but only this one means
    "we do not know what happened", and conflating them would tell a player
    "nothing changed, still your move" about a call that may well have gone
    through."""
    return isinstance(outcome, dict) and outcome.get("unknown_outcome") is True


def _paused(outcome: Any) -> bool:
    """Whether `outcome` is a command that paused on a decision rather than
    completing - `commands.py`'s pause-and-resume: the mutating call itself
    returns immediately with the question attached (`allowed: None`,
    `paused: True`, `pending_decision`), instead of blocking for it the way
    it used to. `run_action` treats this exactly like a decision that used to
    surface mid-flight through `_call_watching_for_self_decision` (below) -
    both mean this seat has to answer through `decide()` before it can tell
    what its own action did. In practice `perform()` now returns fast enough,
    paused or not, that `_call_watching_for_self_decision`'s own polling
    loop rarely gets a chance to fire at all - this is the check that
    actually catches it now."""
    return isinstance(outcome, dict) and outcome.get("paused") is True


def _paused_action_completed(outcome: Any) -> bool:
    """Whether a `_paused(outcome)` already carries its own action's
    definite, completed result alongside the pause, rather than genuinely
    having none yet (X1 follow-up, 2026-09-23 review).

    `app.py`'s generic `_respond` (most actions - `play_land`, `cast`, ...)
    reports `PAUSED` with `allowed: None`: the command never reached
    `store.replace`, so the action itself has not finished and there is
    nothing to report - `_paused`'s `outcome=None` is the honest answer for
    that shape.

    `/decide` and the declare-attackers/declare-blockers aliases
    (`_answer_declaration`) are different: both *resume* a tape already
    paused on a standing decision, and can immediately re-pause on the very
    next question that answer's own commit raises - Malevolent Rumble's
    `may`, accepted, immediately asks `choose_cards`. That commit is
    unambiguously complete (`accepted`/`allowed` is `True`, not `None`), so
    there is a real outcome to hand back even though another decision
    follows it - discarding it would report a `decide(accept=true)` that
    plainly succeeded as if its result were still unknown.
    """
    return isinstance(outcome, dict) and (
        outcome.get("allowed") is True or outcome.get("accepted") is True
    )


def _addressed_to(pending: Any, player: str, state: dict[str, Any]) -> bool:
    """Whether a paused answer's `pending_decision` is this seat's to answer
    - the `player` it names, or one this seat is deciding for (CR 723.5,
    `decides_for` on `state`), never merely the seat whose call paused."""
    return decision_is_mine(pending, state, player)


def _open_prompt(state: dict[str, Any], me: str, raised: dict[str, Any]) -> Any:
    """The question this seat has open now: the one that interrupted a call may be answered
    or replaced by the time the board is read."""
    current = state.get("pending_decision")
    return (current if decision_is_mine(current, state, me) else raised).get("prompt")


def _waiting_on_another_seat(pending: Any) -> str:
    """`wake_reason` for a call that paused on a decision some other seat
    owns: whose it is and what it asks, and that this seat does nothing."""
    who = pending.get("player") if isinstance(pending, dict) else None
    prompt = pending.get("prompt") if isinstance(pending, dict) else None
    asked = f": {prompt}" if prompt else ""
    return (
        f"your action is paused on a decision {who or 'another player'} must make{asked} - "
        "it is not yours to answer; it completes once they do. Call wait_for_priority "
        "(or read state) to see what it came to"
    )


def is_stale(outcome: Any) -> bool:
    """Whether `outcome` is the server's own board-moved refusal
    (`records.BoardMoved`, `app._board_moved`): this seat named a ledger
    position the game had already moved past, and nothing was done.

    **The boolean, never the text.** This reads `stale`, the key the refusal
    carries precisely so no client has to match on prose - the house rule
    from the browser fix of 2026-09-08 ("a refused pass is two different
    things"): ask the board, never pattern-match refusal text, because
    engine wording is not a client contract. A stale refusal is a lost race,
    a rules refusal is a misread, and a run that treats the first as the
    second dies on a board it could simply have re-read.

    Distinct from `_refused` on purpose, even though a stale refusal also
    carries `allowed: False`: this one is the single case where retrying the
    identical action is the *right* move, which is what `run_action` does
    with it - once.
    """
    return isinstance(outcome, dict) and outcome.get("stale") is True


#: Marker `_call_watching_for_self_decision` returns in place of an outcome
#: when it gave up on `perform` because a decision addressed to this same
#: seat showed up first - see that function's docstring for why this is not
#: an ordinary refusal or an `UNKNOWN_OUTCOME` (both of those mean the call
#: itself is done, one way or another; this one is still running).
SELF_DECISION_IN_FLIGHT = "SELF_DECISION_IN_FLIGHT"


def _call_watching_for_self_decision(
    seat: Seat,
    perform: Any,
    poll_seconds: float = POLL_SECONDS,
    ignore: dict[str, Any] | None = None,
) -> tuple[Any, dict[str, Any] | None]:
    """Run `perform` (one mutating call) on a background thread while polling
    this seat's own state for a decision addressed to it, so a decision that
    call itself raises *for this same seat* - CR 608.2d mid-resolution, or CR
    603.3d/601.2c putting one of this seat's own triggered abilities on the
    stack - does not sit unanswerable for the server's whole decision timeout.

    Why a decision like that is otherwise unanswerable: `POST .../decide`
    never takes `store.locked(game_id)` (`decisions.py`'s module docstring),
    so a *different* seat's own poll (`block_until_wake`) notices and answers
    a decision addressed to it promptly, well within the timeout - that path
    already works. But a real caller here is one MCP tool call from one
    client with exactly one request in flight at a time (`mcp.py`'s module
    docstring: "one call, one meaningful action"); it cannot send `decide`
    until `perform`'s own HTTP response comes back, and that response will
    not come back until `Game.ask`, deep inside the very request `perform`
    is waiting on, gets an answer. Nothing server-side can fix this - the
    lock was never the problem for this seat, its own single-threaded
    transport is - so the fix has to add a second, concurrent connection on
    the client side, which is what this function is.

    Returns `(outcome, None)` when `perform` finished before any such
    decision showed up - the ordinary case, including an ordinary refusal or
    a decision addressed to someone else, which this never reacts to (that
    seat's own poll is what answers those, unaffected by this one running
    concurrently). Returns `(SELF_DECISION_IN_FLIGHT, pending_decision)` when
    a decision naming this seat appeared first: `perform`'s own HTTP call is
    abandoned here - not aborted, since a request already sent may already be
    landing server-side - on a daemon thread that finishes or times out on
    its own with nobody left watching. The caller told about the decision
    this way has to answer it (`decide`) as a genuinely separate request
    before checking state or the game log for what the abandoned call itself
    ended up doing.

    `ignore` (X1, 2026-09-23 prod diagnosis): the `pending_decision` already
    standing on this seat when the caller started - `before['pending_
    decision']` in `run_action`/`_pass_until_once` below - passed in whenever
    `perform` is itself what answers that very decision (a `decide` call, or
    `_pass_until_once`'s own "declare nobody"). Until the server actually
    commits `perform`'s request, that same decision keeps showing up on every
    poll - it is not yet resolved, not a fresh one - so without this, the
    first poll to land after `perform` takes longer than `poll_seconds`
    reported it back as SELF_DECISION_IN_FLIGHT, abandoned `perform`'s own
    call before its answer was ever read, and left the caller re-sending the
    same now-superseded generation against a question that had not moved.
    Compared by `(player, kind, generation)`: `generation` is monotonic per
    game (`decisions.PendingDecision.generation`, bumped only when the
    standing question is replaced), so a poll that sees the same triple is
    seeing the same standing question, still unresolved - never a new one to
    ignore by accident. A *different* decision landing on this same seat
    mid-flight - an ETB trigger this call's own resolution raises, or the
    very next question in a chain once `perform` genuinely commits - carries
    a different generation, but when `ignore` is set that chain case is
    `perform`'s own doing (nobody else can resolve a decision addressed to
    this seat), so rather than abandoning it this waits `perform` out and
    hands back its real outcome alongside the new decision. Only when
    `ignore` is `None` - nothing of this seat's own was standing to begin
    with, so a decision showing up is unambiguously independent of
    `perform` - is it still reported as `SELF_DECISION_IN_FLIGHT`, exactly
    as before.
    """
    done = threading.Event()
    box: dict[str, Any] = {}

    def call() -> None:
        try:
            box["outcome"] = perform()
        except Exception as exc:  # re-raised below only if nobody moved on
            box["exception"] = exc
        finally:
            done.set()

    def _is_the_ignored_decision(pending: dict[str, Any]) -> bool:
        return ignore is not None and (
            pending.get("generation"),
            pending.get("player"),
            pending.get("kind"),
        ) == (ignore.get("generation"), ignore.get("player"), ignore.get("kind"))

    threading.Thread(target=call, daemon=True).start()
    while not done.wait(poll_seconds):
        state = seat.fetch_state()
        pending = state.get("pending_decision")
        if (
            pending is not None
            and decision_is_mine(pending, state, seat.player)
            and not _is_the_ignored_decision(pending)
        ):
            if ignore is not None:
                # `ignore`'s own decision is gone - only `perform` could have
                # resolved it - so this is the chain case above, not a
                # concurrent race: wait out the real outcome instead of
                # abandoning it.
                done.wait()
                if "exception" in box:
                    raise box["exception"]
                return box["outcome"], pending
            return SELF_DECISION_IN_FLIGHT, pending
    if "exception" in box:
        raise box["exception"]
    return box["outcome"], None


def run_action(
    seat: Seat,
    perform: Any,
    *,
    hold_priority: bool = False,
    release: bool = True,
    reasoning: str | None = None,
    include_actions: bool = True,
) -> dict[str, Any]:
    """Do one action, then behave the way both transports promise: unless
    told to hold, release priority, then check once for this seat's next
    moment to act - and always return the action's own outcome alongside
    whatever state that check saw, in one answer.

    `perform` is a zero-argument callable performing the actual HTTP call and
    returning its parsed JSON body. `release` is `False` only for `pass`
    itself (the action already *is* releasing priority - calling
    pass-priority a second time on top of it would just be refused, harmlessly,
    but there is no reason to make the extra request).

    **Nothing here bounds a wait, because nothing here waits.**
    `block_until_wake` is poll-and-return (see its own docstring - MCP
    2026-07-28 removed resumability, so this call never holds the request open
    waiting for something to happen), so there is no deadline to accept and
    this takes no `max_seconds`: a parameter that bounds nothing is a lie an
    agent reads as a promise, and the MCP wire format shows a caller no
    per-parameter description to correct it with. A caller that wants to keep
    watching just calls the action tool (or `wait_for_priority`) again;
    `wake_reason` says `NOTHING_NEW_YET` rather than blocking to make that
    true.

    Refusal and `hold_priority` both return **immediately, never blocking**:
    a refused action leaves this seat exactly where it was (still its move,
    try something else), and `hold_priority=True` must never block by
    construction - the check happens before `block_until_wake` is ever
    reached, not by timing or luck.

    One outcome overrides `hold_priority=False` and holds anyway: an activated
    *mana* ability (`added_mana`, see there for the CR 605.3b/500.2/500.5
    reasoning). Both transports get that from here rather than from their own
    defaults, because neither can know whether the ability was a mana ability
    until the answer comes back.

    `perform` itself, and the auto-pass below, both go through
    `_call_watching_for_self_decision` rather than being called directly:
    either can cross a decision addressed to this very seat (an ETB trigger
    the seat itself must target, the cleanup discard closing its own turn,
    ...), which - unlike a decision addressed to someone else - this seat's
    own single in-flight call could never otherwise answer. See that
    function's docstring for the full shape of why.

    `reasoning` (T10): the *triggering* action's own stated reasoning, not a
    second one for the auto-pass this function issues on its behalf. That
    auto-pass is this harness releasing priority after an agent's already-
    reasoned action, not a fresh decision of its own - mcp.py's `act` passes
    the same string through here that the tool call itself gave, so an agent
    seat's auto-release never gets refused with a 422 for a reasoning field
    nothing here would know how to fill in honestly.

    `include_actions=False` leaves `available_actions` out of every answer:
    the play-script runner builds its request bodies from the state view and
    never pays for the enumeration (design D1).
    """
    before = seat.fetch_state()
    # Read by `answered` below, and set here rather than beside the retry
    # that flips it: every return path goes through `answered`, the advise
    # short-circuit included, so it has to be bound before any of them.
    stale_retry = False

    def answered(state: dict[str, Any], **fields: Any) -> dict[str, Any]:
        """One answer shape for all eight of this function's returns, so a
        field can never be added to seven of them and forgotten in the
        eighth. Three things ride together because a seat needs all three
        after every action and used to spend a separate round trip on each:
        the state the action left behind, this seat's legal actions in it,
        and the tail of what has actually happened (`recent_log` - see
        `Seat.recent_log`)."""
        answer = {**fields, "state": state}
        if include_actions:
            answer["available_actions"] = available_actions(seat, state)
        answer["recent_log"] = seat.recent_log()
        if stale_retry:
            # P4, and only when it happened: this action was refused as
            # stale once and re-sent against a freshly read board. A reader
            # of the answer (and of `recent_log`, which carries both rows)
            # can see the race rather than wonder why there are two.
            answer["stale_retry"] = True
        return answer

    if seat.advise:
        # Advise mode short-circuits **before** the auto-pass and the wake
        # check below, and that is the whole point: an advisor releasing
        # priority, or sitting in `block_until_wake` on the strength of an
        # action it did not take, would be driving the game rather than
        # advising it. `perform()` itself does not move the game either -
        # `Seat._advise_answer` turns it into a recorded proposal - so there
        # is nothing here to wake for and nothing to hold.
        #
        # None of the machinery above is reached either: no `expected_seq` is
        # armed (the proposal carries the server's own `based_on_seq`), no
        # stale retry is possible (nothing was committed to be stale against)
        # and `_call_watching_for_self_decision` has no in-flight mutation to
        # watch for a self-addressed decision behind.
        proposal = perform()
        state = proposal.get("state") if isinstance(proposal, dict) else None
        outcome = (
            {key: value for key, value in proposal.items() if key != "state"}
            if isinstance(proposal, dict)
            else proposal
        )
        return answered(
            state if isinstance(state, dict) else seat.fetch_state(),
            outcome=outcome,
            held_priority=None,
            wake_reason=(
                ADVISE_WAKE_REASON
                if isinstance(outcome, dict) and outcome.get("proposed") is True
                else ADVISE_NOTHING_PROPOSED
            ),
        )

    # P4: name the board this action was decided against - the newest ledger
    # position this seat has been handed (`Seat.last_seq`, set by every
    # `recent_log` this function's own answers already carry). One-shot, so
    # the auto-pass below - sent after this action has itself moved the
    # ledger - names nothing and is never refused as stale.
    seat.send_expected_seq_once(seat.last_seq)
    outcome, self_decision = _call_watching_for_self_decision(
        seat, perform, ignore=before.get("pending_decision")
    )
    if self_decision is None and is_stale(outcome):
        # The board moved between this seat's read and this call - a lost
        # race, not a misread. Ask the board what it actually is (the house
        # rule from MEMORY.md 2026-09-08: never pattern-match refusal text),
        # then send the same action once more against it.
        #
        # Once, and never a loop. A seat losing the race twice is a seat
        # whose decision is genuinely out of date, and the honest thing to
        # hand it back is the refusal - with `recent_log` alongside saying
        # what moved - rather than a spin that hides how contended the board
        # is from the very corpus this field exists to feed.
        stale_retry = True
        seat.recent_log()  # re-read: this is what moves `seat.last_seq` on
        seat.send_expected_seq_once(seat.last_seq)
        before = seat.fetch_state()
        outcome, self_decision = _call_watching_for_self_decision(
            seat, perform, ignore=before.get("pending_decision")
        )
    # X1 follow-up (2026-09-23 review): whether `outcome` is already
    # `perform`'s own definite, completed result even though a *further*
    # decision is also being reported alongside it - see
    # `_paused_action_completed`'s docstring for the two ways that happens
    # (the poll-detected chain case below, or `decide`/the declare-attackers-
    # or-blockers aliases immediately re-pausing on their own commit).
    # Computed at each point `self_decision` can be set, before the next one
    # gets a chance to overwrite it and blur the two origins together.
    known_outcome = self_decision is not None and outcome is not SELF_DECISION_IN_FLIGHT
    if self_decision is None and _paused(outcome):
        # `perform()` itself paused (`commands.py`) rather than a decision
        # surfacing mid-flight through the polling race above - see
        # `_paused`'s own docstring for why this is the common case now.
        paused_on = outcome.get("pending_decision")
        if _addressed_to(paused_on, seat.player, before):
            self_decision = paused_on
            known_outcome = _paused_action_completed(outcome)
        else:
            # B3-10: a decision is asked of whoever the resolving object
            # names - bob's pass resolving alice's Galvanic Discharge asks
            # alice. It is not this seat's to answer, and there is nothing
            # for this seat to release or wait on inside this call.
            return answered(
                seat.fetch_state(),
                outcome=outcome,
                held_priority=None,
                wake_reason=_waiting_on_another_seat(paused_on),
            )

    if self_decision is not None:
        state = seat.fetch_state()
        if not known_outcome:
            # `perform()`'s own result genuinely is not known yet: either it
            # paused mid-resolution before reaching its own outcome
            # (`_respond`'s `allowed: None` - the action itself never
            # finished), or it was abandoned mid-flight because a decision
            # addressed to this seat showed up with nothing of this seat's
            # own standing beforehand to attribute it to (X1:
            # `before['pending_decision']` was `None` - see
            # `_call_watching_for_self_decision`'s docstring).
            return answered(
                state,
                outcome=None,
                held_priority=None,
                wake_reason=(
                    "a decision is waiting for you, raised by this very call: "
                    f"{_open_prompt(state, seat.player, self_decision)} - "
                    "answer it with decide() now; "
                    "that unblocks the action you just took, whose own outcome you "
                    "will only see afterward, from `recent_log` below or from state"
                ),
                in_flight_action=True,
            )
        # X1 follow-up (2026-09-23 review): `perform` itself already carries
        # a definite, completed result - it is not an echo of anything, so
        # the caller does not have to wait for `recent_log` to learn it.
        return answered(
            state,
            outcome=outcome,
            held_priority=None,
            wake_reason=(
                "the action you just took succeeded, and its own resolution "
                f"raised a further decision only you can answer: "
                f"{_open_prompt(state, seat.player, self_decision)} - "
                "answer it with decide() now"
            ),
            in_flight_action=True,
        )

    if _unknown_outcome(outcome):
        # A transport timeout, not a rules refusal: re-fetch state (a fresh
        # request - reads never take the game lock, see `block_until_wake`'s
        # docstring, so this is safe even if the timed-out call is still
        # parked server-side) so the answer at least carries the truth as of
        # right now, but word the reason honestly rather than as a refusal -
        # `held_priority` is `None` here on purpose: unlike the other
        # branches, this call cannot say whether it does or does not hold
        # priority, because it does not know whether the action happened.
        state = seat.fetch_state()
        return answered(state, outcome=outcome, held_priority=None, wake_reason=UNKNOWN_OUTCOME)

    if _refused(outcome):
        state = seat.fetch_state()
        if _game_over(outcome):
            # B8-07: CR 104.1 - once the game has ended nothing more can be
            # done in it, so a refusal for that reason must not also claim
            # this seat holds priority or has a move to make; both would
            # flatly contradict "the game is over" in the very same answer.
            # The reason the server already gave (`GameOverError.__str__`)
            # says why, so it is reused rather than re-worded here.
            return answered(
                state,
                outcome=outcome,
                held_priority=None,
                wake_reason=outcome.get("reason")
                or "the game is over (CR 104.1) - read the final state and stop",
            )
        return answered(
            state,
            outcome=outcome,
            held_priority=True,
            wake_reason="refused - nothing changed, still your move",
        )

    if hold_priority or added_mana(outcome):
        state = seat.fetch_state()
        return answered(
            state,
            outcome=outcome,
            held_priority=True,
            wake_reason=(
                "hold_priority=true: kept priority, not blocking"
                if hold_priority
                else (
                    "a mana ability does not use the stack (CR 605.3b), so this kept "
                    "priority for you whatever you asked for: releasing it can end the "
                    "step (CR 500.2), and the mana you just made empties as it does "
                    "(CR 500.5). Spend it now, or pass explicitly to throw it away"
                )
            ),
        )

    pass_outcome = None
    # D16: release only priority this seat actually holds - an action can
    # end with priority somewhere else (a resolution it triggered handed it
    # on), and a pass posted anyway is refused and recorded as this seat's
    # refusal, inflating the audit tallies (`eval_report`'s
    # `rules_error_rate`) with a move nobody chose. `decide` never reaches
    # this release at all (`run_decision`).
    if release and holds_priority(seat.fetch_state(), seat.player):

        def perform_pass() -> Any:
            body: dict[str, Any] = {"player": seat.player}
            if reasoning:
                body["reasoning"] = reasoning
            return seat.call_json(
                "POST", f"/api/games/{seat.game_id()}/actions/pass-priority", body
            )

        pass_outcome, pass_self_decision = _call_watching_for_self_decision(seat, perform_pass)
        if pass_self_decision is None and _paused(pass_outcome):
            paused_on = pass_outcome.get("pending_decision")
            if not _addressed_to(paused_on, seat.player, before):
                return answered(
                    seat.fetch_state(),
                    outcome=outcome,
                    pass_outcome=pass_outcome,
                    held_priority=False,
                    wake_reason=_waiting_on_another_seat(paused_on),
                )
            pass_self_decision = paused_on
        if pass_self_decision is not None:
            # Releasing priority - not the action above, which already came
            # back clean - is what crossed a decision only this seat could
            # ever answer (`put_triggers_on_stack` runs at the top of every
            # `pass_priority`, CR 603.3). Same shape as the check on `perform`
            # itself: report it and let the caller `decide()` as a separate
            # call rather than sit behind its own in-flight pass.
            state = seat.fetch_state()
            return answered(
                state,
                outcome=outcome,
                held_priority=None,
                wake_reason=(
                    "your action went through, but releasing priority raised a "
                    "decision only you can answer: "
                    f"{_open_prompt(state, seat.player, pass_self_decision)} - "
                    "answer it with decide() now; check state or `recent_log` "
                    "afterward for what releasing priority itself then did"
                ),
                in_flight_action=True,
            )
        if _unknown_outcome(pass_outcome):
            # The action itself is confirmed (we are past that check above);
            # it is *releasing priority* that is now ambiguous. Blocking
            # further would silently assume an answer this call does not
            # have - the resolving wake_reason from `block_until_wake` could
            # easily be "you have priority", which is simply not knowable
            # yet.
            state = seat.fetch_state()
            return answered(
                state,
                outcome=outcome,
                pass_outcome=pass_outcome,
                held_priority=None,
                wake_reason=UNKNOWN_OUTCOME,
            )

    woken = block_until_wake(seat, before)
    result = answered(
        woken["state"],
        outcome=outcome,
        held_priority=False,
        wake_reason=woken["wake_reason"],
    )
    if pass_outcome is not None:
        result["pass_outcome"] = pass_outcome
    return result


def run_decision(
    seat: Seat,
    perform: Any,
    *,
    reasoning: str | None = None,
    include_actions: bool = True,
) -> dict[str, Any]:
    """Answer a pending decision (`POST .../decide`), then check once for
    this seat's next moment to act - and **never pass priority on its
    behalf**. Both transports' `decide` go through here.

    A decision is not a priority action (CR 608.2d: the resolving effect's
    player "announces these while applying the effect"), so answering one is
    no reason to release anything. Whoever the engine hands priority to once
    the answer is applied has it: CR 117.3c gives it back to a seat whose own
    cast or activation the decision was part of, and CR 117.3b gives it to
    the active player once a resolving spell or ability finishes. A seat
    that ends up holding it passes by its own choice (CR 117.3d), with `pass`
    or `pass_until` - `pass_until`'s L1 auto-pass still skips a window where
    passing is the only legal move.

    This used to be `run_action`'s default release, and it cost a live game
    (2026-09-23): a seat answered a fetched shockland's "pay 2 life" with an
    opponent's Dismember on the stack, the harness passed for it, the
    opponent passed, and Dismember resolved before the seat could cast the
    Counterspell it had fetched the mana for.

    `held_priority` is read off the board the check saw rather than assumed:
    `True` when the engine gave this seat priority, `False` when someone
    else holds it (or nobody does). No `pass_outcome` is ever present, since
    no pass is ever posted."""
    result = run_action(
        seat, perform, release=False, reasoning=reasoning, include_actions=include_actions
    )
    board = result.get("state")
    if result.get("held_priority") is False and isinstance(board, dict):
        result["held_priority"] = holds_priority(board, seat.player)
    return result


# ------------------------------------------------------------- auto-passing --
#
# One call that keeps passing priority until a *named* point in the turn,
# shared by `mcp.pass_priority(until=...)` and `seat_cli pass --until`, so the
# two transports cannot drift on it. That sharing is the whole finding of this
# repo's front-end parity audit: the mana-ability hold was wrong in one
# transport and right in the other precisely because the behaviour lived in the
# transports instead of here.
#
# The shape is the web UI's, deliberately. The page's autopilot
# had already shipped this for the human player - `autopilotTargets`,
# `startAutopilot`, `autopilotStopReason`, `forgetStartingStep` - and it is the
# proven design, including the two stop toggles a player ticks in the Priority
# panel. A player and an agent stopping in different places would be a bug in
# itself, so the conditions below are the same conditions in the same order.
#
# A seat must still be able to pass one priority at a time. Auto-passing is a
# convenience for stretches where this seat genuinely cannot act; a pass the
# opponent is watching is part of the game (see `docs/ai_seat_brief.md`), and
# nothing here takes that away.

#: The api's own name for CR 510.4's first-strike combat damage step. The
#: engine keeps one `Step.COMBAT_DAMAGE` for both occurrences of it (the
#: `Game.is_first_strike_damage_step` docstring in `magic_cards_model.models
#: .game` explains why - CR 506.1/510.4 both call the second one "a second
#: combat damage step", never a step of its own), so a state dict's own
#: `"step"` field reads `"combat_damage"` in both. `step_position` below is
#: what tells them apart, and this is the name it gives the first one -
#: `serialize.FIRST_STRIKE_DAMAGE` in the server's own engine-side module is
#: the identical string, duplicated rather than imported for the same reason
#: `SCRIPTS_ENABLED_ENV` above is: this module is moving to its own repo,
#: where `magic_cards_model_api.serialize` will not exist to import.
FIRST_STRIKE_DAMAGE = "first_strike_damage"


def step_position(state: dict[str, Any]) -> str | None:
    """The step name this module compares, ranks, stamps and records against:
    `state["step"]` normally, or `FIRST_STRIKE_DAMAGE` while `state
    ["first_strike_damage_step"]` is true. `None` when `state` carries no
    `"step"` at all (a state read before the first turn)."""
    step = state.get("step")
    if step is None:
        return None
    if state.get("first_strike_damage_step"):
        return FIRST_STRIKE_DAMAGE
    return step


#: The steps a run may be told to stop at, in turn order (CR 500.1's phases and
#: their steps), `FIRST_STRIKE_DAMAGE` included between `declare_blockers` and
#: `combat_damage` - CR 510.4's own place for it, between blockers being
#: declared and the (possibly only) combat damage step. `untap` and `cleanup`
#: are deliberately absent: no player receives priority in either (CR 502.4,
#: CR 514.3), so a run that passed its way toward one would be naming a point
#: it can never be given priority in. The same list, and the same two
#: omissions, as `web/src/logic/js/priority.js`'s `STEPS` feeding `autopilotTargets`
#: (`FIRST_STRIKE_DAMAGE` included there too).
AUTOPASS_STEPS = (
    "upkeep",
    "draw",
    "precombat_main",
    "beginning_of_combat",
    "declare_attackers",
    "declare_blockers",
    FIRST_STRIKE_DAMAGE,
    "combat_damage",
    "end_of_combat",
    "postcombat_main",
    "end_step",
)

#: Whose turn the named step has to belong to. `mine` and `opponent` are read
#: against `active_player`; `any` stops at the first occurrence either way.
AUTOPASS_WHOSE_TURN = ("mine", "opponent", "any")


def autopass_target_error(until_step: str, whose_turn: str) -> str | None:
    """Why this destination cannot be run to, or `None` if it can.

    Returned as an ordinary refusal string by both transports rather than
    raised: a mistyped step name is a caller error to correct, not a crash to
    take a long-lived MCP server down with.
    """
    if until_step not in AUTOPASS_STEPS:
        legal = ", ".join(AUTOPASS_STEPS)
        extra = ""
        if until_step in ("untap", "cleanup"):
            extra = (
                f" No player receives priority in the {until_step} step "
                "(CR 502.4, CR 514.3), so no run can ever stop there - name the "
                "step after it instead."
            )
        return f"'{until_step}' is not a step this can stop at. Legal steps: {legal}.{extra}"
    if whose_turn not in AUTOPASS_WHOSE_TURN:
        return (
            f"'{whose_turn}' is not a turn to stop in. "
            f"Legal values: {', '.join(AUTOPASS_WHOSE_TURN)}."
        )
    return None


#: Where a `pass_until` run goes, by the names and meaning of the player's own.
AUTOPASS_UNTIL = ("something", "my_turn", "end_of_turn", "stack_empty", "step")


def autopass_destination(
    until: str, step: str, whose_turn: str, resume: dict[str, Any] | None
) -> tuple[str, str, str, str | None]:
    """`(until, step, whose_turn, problem)` for one call's arguments. Neither
    `until` nor `step` given continues the run `resume` names."""
    if not (until or step) and resume:
        until = str(resume.get("until") or "")
        # A run to a step names no `until`.
        if not until and "whose_turn" in resume:
            step = str(resume.get("step") or "")
            whose_turn = whose_turn if whose_turn != "mine" else resume["whose_turn"]
    until = until or ("step" if step else "")
    problem = None
    if not until:
        problem = (
            f"say where to stop: `until` ({', '.join(AUTOPASS_UNTIL[:-1])}) or a `step` to run to"
        )
    elif until not in AUTOPASS_UNTIL:
        problem = f"'{until}' is not a destination. Legal values: {', '.join(AUTOPASS_UNTIL)}."
    elif until == "step":
        problem = autopass_target_error(step, whose_turn) if step else "until='step' needs a `step`"
    elif step:
        problem = f"until='{until}' takes no `step`: drop one of the two"
    elif whose_turn != "mine":
        problem = f"until='{until}' takes no `whose_turn`: that names whose `step`"
    return until, step, whose_turn, problem


#: What a run has seen and done, kept when the next call changes its destination.
_CARRIED_OVER = ("known_stack_ids", "auto_passed", "auto_answered")


def _carried_over(resume: dict[str, Any] | None) -> dict[str, Any]:
    return {key: resume[key] for key in _CARRIED_OVER if key in (resume or {})}


#: A run's switches, and what each is when neither the call nor `resume` says.
AUTOPASS_SWITCHES = {
    "stop_on_stack": True,
    "stop_when_attacked": False,
    "stop_when_you_can_attack": False,
}


def autopass_switches(
    resume: dict[str, Any] | None, until: str, step: str, **given: bool | None
) -> dict[str, bool]:
    """A switch the call gives wins over the one `resume` carries. Another
    destination keeps only those that add a stop."""
    token = resume or {}
    if until == "step":
        same = "until" not in token and token.get("step") == step
    else:
        same = token.get("until") == until
    switches = {}
    for name, default in AUTOPASS_SWITCHES.items():
        value = given.get(name)
        if value is None:
            kept = token.get(name, default)
            value = kept if same or name != "stop_on_stack" else default
        switches[name] = bool(value)
    return switches


def start_destination(
    resume: dict[str, Any] | None, state: dict[str, Any], until: str
) -> dict[str, Any]:
    """The `resume` token of a run that is not to a step: the one handed back
    for this destination, or a fresh one stamped from the board. What another
    destination's run had not yet seen stays unseen."""
    if resume and resume.get("until") == until:
        return dict(resume)
    from . import seat_rules

    return {
        "until": until,
        **seat_rules.origin(state),
        "known_stack_ids": [obj.get("id") for obj in (state.get("stack") or [])],
        **_carried_over(resume),
    }


def destination_stop_reason(
    state: dict[str, Any], run: dict[str, Any], player: str, stops: dict[str, Any]
) -> str | None:
    """`seat_rules.stop_reason`, asked when the player's own run asks it: with
    priority or a decision in this seat's hands. The stack is judged by the
    caller (`stack_stop_needs_you`). `stops` are the `seat_runs` column."""
    from . import seat_rules

    run.update(seat_rules.mark_left(run, state))
    if isinstance(state.get("pregame"), dict):
        return "the game has not started yet: the pregame (CR 103.5, CR 103.6) is still open"
    pending = state.get("pending_decision")
    mine = decision_is_mine(pending, state, player)
    over = state.get("winner") or state.get("drawn")
    if not (over or mine or holds_priority(state, player)):
        return None
    settings = {"stops": {**stops, "on_stack": False}}
    reason = seat_rules.stop_reason(state, run, settings, [])
    if reason is not None and mine and not over:
        return f"{reason}: {pending.get('prompt')}"
    return reason


def _until_of(until: str, until_step: str, whose_turn: str) -> dict[str, str]:
    if until == "step":
        return {"step": until_step, "whose_turn": whose_turn}
    return {"until": until}


def start_autopass(state: dict[str, Any], until_step: str, whose_turn: str) -> dict[str, Any]:
    """The bookkeeping one auto-pass run carries, stamped from the board it
    starts on. Mirrors `web/src/logic/js/priority.js`'s `startRun` (this function is
    its Python twin).

    `started_turn`/`started_step` are the reason this is a function and not a
    literal: naming the step you are *already standing in* means the NEXT
    occurrence of it, never this one. A run that stopped where it started
    would be a no-op, which is never what the caller meant - "keep passing
    until my next upkeep", asked in an upkeep, is a whole turn of passing.
    `autopass_stop_reason` declines that one occurrence, and
    `forget_starting_occurrence` clears the stamp the moment the board leaves
    it.

    `started_pending_kind` narrows that same exemption for
    `declare_attackers`/`declare_blockers` specifically: a run that began on
    the paused declaration and a run that began in the same step after it was
    answered show the same `(turn_number, step)` pair, and only the pending
    decision's own kind tells "the pause the run began already sitting on"
    apart from the rest of that step - `None` when the run did not begin
    mid-pause at all.

    `known_stack_ids` is the same idea for the stack: only objects that arrive
    *after* the run began count as "something new landed", or a run started
    with a spell already resolving would stop immediately on it. A list rather
    than a set, like every other value here: the whole dict is handed back to
    the caller as `pass_until`'s `resume` token and has to survive a JSON
    round trip through an MCP tool argument.
    """
    pending = state.get("pending_decision")
    return {
        "step": until_step,
        "whose_turn": whose_turn,
        "started_turn": state.get("turn_number"),
        "started_step": step_position(state),
        "started_pending_kind": pending.get("kind") if pending is not None else None,
        "known_stack_ids": [obj.get("id") for obj in (state.get("stack") or [])],
    }


def resume_autopass(
    resume: dict[str, Any] | None, state: dict[str, Any], until_step: str, whose_turn: str
) -> dict[str, Any]:
    """The run `pass_until` is continuing, or a fresh one stamped from the
    board when there is nothing to continue.

    A `resume` token is a previous call's own run dict handed straight back
    (`pass_until`'s answer carries one whenever `finished` is `false`), so
    everything it holds - above all the starting-occurrence stamp
    `start_autopass` documents - stays the stamp of where the run *began*,
    not of wherever the seat happens to be standing when the caller gets
    round to calling again. `step`/`whose_turn` are taken from the arguments
    rather than the token, so a caller that changes its destination mid-run
    gets the new one; every other field is the token's.
    """
    if not resume:
        return start_autopass(state, until_step, whose_turn)
    if "until" in resume:
        # A combat question waiting now was never offered to this run, so none is
        # exempt as the one it started on.
        fresh = start_autopass(state, until_step, whose_turn)
        return {**fresh, "started_pending_kind": None, **_carried_over(resume)}
    run = dict(resume)
    run["step"] = until_step
    run["whose_turn"] = whose_turn
    run.setdefault("known_stack_ids", [])
    return run


def forget_starting_occurrence(run: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
    """Drop the starting-occurrence stamp once the board has actually left that
    occurrence, so the next time that step comes round the run stops there.

    Compares the whole `(turn_number, step)` pair rather than the step alone,
    which is what makes it right even where one turn holds two of the same
    step: CR 500.8 lets an effect add a phase to a turn and CR 500.9 lets one
    add a step, so a second combat phase brings a second declare-attackers step
    on the same turn number. `priority.js`'s `forgetStartingStep` is the same
    function for the same reason.
    """
    if run.get("started_step") is None:
        return run
    still_there = (
        step_position(state) == run["started_step"]
        and state.get("turn_number") == run["started_turn"]
    )
    if not still_there:
        run["started_step"] = None
        run["started_turn"] = None
    return run


# -- S2 A6: buddy drafts ------------------------------------------------------
#
# `stage_advice` arms an advisor's next committing call to be captured as a
# draft rather than posted (`Seat._advise_answer`); the functions below decide,
# on every later poll, whether that draft's window has arrived and whether it
# still holds up. Everything here is a pure function of a state view, the same
# discipline `compute_wake_reason`/`autopass_stop_reason` already keep, so
# `resolve_advice_draft` (the one function with side effects - it can dry-run
# probe the engine and post to `/advice`) stays a thin shell around them.

#: Every step in turn order, `untap`/`cleanup` included - unlike
#: `AUTOPASS_STEPS`, which excludes both because no player ever receives
#: priority in either and a *pass_until run* could never stop there. A draft
#: window is never staged for either step either (`autopass_target_error`
#: refuses both, same as `pass_until`), but a poll can still land on one while
#: watching for a window elsewhere, and this is what lets `draft_window_status`
#: order that against the target step at all.
_FULL_STEP_ORDER = (
    "untap",
    "upkeep",
    "draw",
    "precombat_main",
    "beginning_of_combat",
    "declare_attackers",
    "declare_blockers",
    FIRST_STRIKE_DAMAGE,
    "combat_damage",
    "end_of_combat",
    "postcombat_main",
    "end_step",
    "cleanup",
)


def _step_rank(step: Any) -> int | None:
    """`step`'s position in `_FULL_STEP_ORDER`, or `None` for anything else
    (a state with no live turn, a typo that slipped past `autopass_target_
    error` some other way)."""
    try:
        return _FULL_STEP_ORDER.index(step)
    except ValueError:
        return None


#: The most `turns_taken` may drift past a staged window's own stamp and
#: still count as "reached" rather than stale. This module's own tests cover
#: a delta of 2 as legitimate (staged in one player's combat for the
#: opponent's own upkeep, `test_staged_in_the_opponents_combat_for_upkeep_
#: opponent`); this leaves headroom for an extra turn (CR 500.7) landing
#: before the real next occurrence too, while still catching a window
#: nobody polled across many real turns (the reported case: staged at
#: `turns_taken=2`, first read again at 12).
MAX_DRAFT_WINDOW_TURNS_TAKEN_DRIFT = 4

#: The most `last_seq` may drift past a staged window's own `stamped_seq`
#: (`resolve_advice_draft`'s own second, independent staleness bound) before
#: a "reached" window is treated as stale anyway - many priority passes,
#: casts and responses within the same handful of turns the turns-taken
#: bound alone would still call fresh. Not tied to `records.
#: RECENT_RECORDS_WINDOW` (a different budget, for a different question -
#: "is this row still among the newest ones a bounded scan reaches" rather
#: than "how much has genuinely happened since this was staged"); a local
#: constant so this module states its own reasoning rather than borrowing
#: another module's.
MAX_DRAFT_WINDOW_SEQ_DRIFT = 200


def draft_window_status(window: dict[str, Any], state: dict[str, Any], player: str) -> str:
    """Where `state` stands relative to a staged draft's `window`, one of:

    - `"reached"` - `state.step` is the named step, `whose_turn` matches, and
      this is not the occurrence the window was staged in (the same
      next-occurrence exemption `autopass_stop_reason`'s condition 3 gives
      `pass_until` - naming the step you are standing in means its next
      occurrence, never this one). **Review fix 1**: "the occurrence staged
      in" is decided against `window["stamped_turns_taken"]`/`["stamped_
      step"]`, not `started_turn`'s `turn_number` - CR 500.7's extra turn
      does not move `turn_number`, so a check keyed on it would wrongly read
      an extra turn's own precombat_main as still the occurrence a normal
      turn's precombat_main was staged in, and mask a real "reached" as
      "before" instead.
    - `"before"` - not there yet, whether because the exemption above still
      holds or because the board simply has not reached it.
    - `"after"` - the window's own next occurrence has come and gone.
      **Review fix 1 (2026-09-14)**: this used to ask only whether the
      current step's rank is later than the target's, which is wrong the
      moment the target step's rank comes *before* the step the draft was
      staged in (naming a step's next occurrence can mean next turn) - a
      window staged in precombat_main for "precombat_main mine" read "after"
      the instant the board reached beginning_of_combat *that same turn*,
      when the real next occurrence was still a whole turn away. Fixed by
      stamping the draft's own staging position (`window["stamped_step"]`/
      `window["stamped_turns_taken"]`, set once by `Seat.stage_advice` and
      never touched again - unlike `started_step`/`started_turn`, which
      `forget_starting_occurrence` clears the moment the board leaves them)
      and asking, on `whose_turn`'s own side only:

      - a *later* `turns_taken` than the stamp, standing at or past the
        target step's rank - the next occurrence, in a later turn, has
        already been reached and left behind; or
      - the *same* `turns_taken` as the stamp, but only when the stamp's own
        step ranked *before* the target (so the next occurrence was always
        going to be later this same turn) and the board now ranks past it.

      `turns_taken`, not `turn_number`: CR 500.7's extra turn moves the
      former and not the latter, so a rank check keyed on `turn_number` alone
      cannot tell an extra turn from the turn it extended.
    - `"before"` - not there yet, whether because the same-occurrence
      exemption still holds or because neither `"reached"` nor `"after"`
      condition above holds yet.

    `resolve_advice_draft` treats `"reached"` as postable only once
    `state["priority_holder"] == player` too (CR 117: a step's priority
    windows come one after another, not all at once) - that check is the
    caller's, not this function's, because it is not a question about *where*
    the board is, which is all this answers.
    """
    wanted = window.get("step")
    whose = window.get("whose_turn") or "mine"
    # CR 510.4/506.1: `state["step"]` alone cannot tell the first-strike
    # combat damage step apart from the regular (or only) one - both read
    # `"combat_damage"` - so every comparison against `wanted` below reads
    # this position instead.
    current_position = step_position(state)
    is_yours = state.get("active_player") == player
    whose_matches_now = whose == "any" or (whose == "mine") == is_yours
    # Review fix 4 (2026-09-14): `turns_taken` is `None` throughout CR 103's
    # pregame (`serialize.py` has no `Turn` yet to read one from) - normalised
    # to 0 here rather than treated as "nothing to compare". `Seat.stage_
    # advice` now refuses outright before the game starts (`STAGE_ADVICE_
    # PREGAME`), so this is belt and braces: a window that somehow still
    # carries a `None` stamp must never be the one comparison this whole
    # function cannot make - the old "is not None" guards below turned that
    # `None` into "skip the after check forever", which is exactly how a
    # draft staged before the game started could sit `"held"` immortally,
    # and `wake_to_draft` - which stands aside the moment ANY draft is
    # staged - never woke the advisor again either.
    stamped_turns_taken = window.get("stamped_turns_taken")
    stamped_turns_taken = 0 if stamped_turns_taken is None else stamped_turns_taken
    current_turns_taken = state.get("turns_taken")
    current_turns_taken = 0 if current_turns_taken is None else current_turns_taken
    same_occurrence_started_in = (
        current_position == window.get("stamped_step")
        and current_turns_taken == stamped_turns_taken
    )
    # The step/whose_turn match alone is not "reached": that same step
    # recurs every turn, so with no bound on how far `turns_taken` has
    # drifted past the stamp, a window nobody ever polled during its real
    # next occurrence would read "reached" again at ANY later matching
    # step - staged at `turns_taken=2` and first read again at 12 is not
    # "the moment has arrived", it is one whose one real occurrence came
    # and went long ago and must read "after" instead. `MAX_DRAFT_WINDOW_
    # TURNS_TAKEN_DRIFT` is generous enough to cover the legitimate cases
    # this module's own tests already exercise - an opponent's turn away
    # (+1), an extra turn or two inserted before the target occurrence
    # (+1/+2) - while still catching a window stale by many real turns.
    turns_taken_drift = current_turns_taken - stamped_turns_taken
    within_drift_bound = turns_taken_drift <= MAX_DRAFT_WINDOW_TURNS_TAKEN_DRIFT
    if (
        wanted
        and current_position == wanted
        and whose_matches_now
        and not same_occurrence_started_in
        and within_drift_bound
    ):
        return "reached"
    if same_occurrence_started_in:
        return "before"
    if wanted and current_position == wanted and whose_matches_now and not within_drift_bound:
        return "after"
    target_rank = _step_rank(wanted)
    current_rank = _step_rank(current_position)
    stamped_rank = _step_rank(window.get("stamped_step"))
    if whose_matches_now and target_rank is not None and current_rank is not None:
        later_turn_past_target = (
            current_turns_taken > stamped_turns_taken and current_rank >= target_rank
        )
        same_turn_past_target = (
            current_turns_taken == stamped_turns_taken
            and stamped_rank is not None
            and stamped_rank < target_rank
            and current_rank > target_rank
        )
        if later_turn_past_target or same_turn_past_target:
            return "after"
    return "before"


def opponent_board_signature(state: dict[str, Any], player: str) -> Any:
    """A fingerprint of exactly the slice of the board a staged draft's
    condition (b) is about: the opponent's permanents (id, tap state,
    counters - never the printed card, which cannot change), the ids on the
    stack, and both players' life totals. Deliberately narrower than
    `board_signature`: `player`'s own draw, a card changing hands within
    `player`'s own side, or a floating mana pool must never mark a draft
    stale, and `board_signature` would catch every one of those."""
    permanents = sorted(
        (
            str(card.get("id")),
            bool(card.get("tapped")),
            tuple(sorted((card.get("counters") or {}).items())),
        )
        for card in state.get("battlefield") or []
        if card.get("controller") != player
    )
    stack_ids = tuple(str(obj.get("id")) for obj in state.get("stack") or [])
    life = tuple(sorted((p.get("username"), p.get("life")) for p in state.get("players") or []))
    return (tuple(permanents), stack_ids, life)


def _unvalidated_action_still_legal(
    action: dict[str, Any], state: dict[str, Any], player: str
) -> bool:
    """Condition (c) for the 5 `ACTION_REQUEST_SHAPES` with no `dry_run`
    (`DRY_RUN_SHAPES`'s complement): there is no probe to re-ask, so this
    reads the same board-truth fields `compute_wake_reason`/`autopass_stop_
    reason` already read for exactly these questions, rather than guessing.
    Never card/mechanic legality - only whether this seat could still open
    the request at all, the same narrow question `ADVISE_UNVALIDATED_REASON`
    already says a proposal of one of these was never more than.

    `action` is the drafted `entry["action"]` dict, not merely its
    `action_key` - **review fix 6 (2026-09-14)**: `decide`'s own branch used
    to ask only whether *some* decision was pending for this player, legal
    the moment any decision at all was addressed to them even when it was
    not the one the draft actually answers (a first decision answered by the
    human directly and a second, unrelated one arriving before the window is
    reached, say). `action["decision_kind"]`/`["decision_generation"]`
    (stamped by `_advise_answer` at capture time, from the pending decision
    that was standing then) now have to match the pending decision standing
    now - `generation` (`repository.GameRepository.pause_generation`) is
    exactly the field that tells two decisions of the same `kind` apart."""
    action_key = action.get("action_key") or ""
    pending = state.get("pending_decision")
    if action_key == "decide":
        return (
            pending is not None
            and decision_is_mine(pending, state, player)
            and pending.get("kind") == action.get("decision_kind")
            and pending.get("generation") == action.get("decision_generation")
        )
    if action_key == "actions/declare-blockers":
        return (
            pending is not None
            and decision_is_mine(pending, state, player)
            and pending.get("kind") == "declare_blockers"
        )
    if action_key == "advance":
        return (
            not state.get("stack")
            and state.get("step") in ("untap", "cleanup")
            and state.get("active_player") in decides_for(state, player)
        )
    if action_key == "actions/concede":
        return not state.get("winner") and not state.get("drawn")
    return True


def _script_already_advised(script_exit: Any = None) -> str | None:
    """The id of the script that just proposed in this very answer (`Exit.
    ADVISED`, `playscripts.runtime._advise`), or `None`.

    `script_exit` is the single `script_exit` dict a MANUAL run produces -
    `mcp.run_script`/CLI `script run`'s own answer, whose `script_exit.exit`
    is `"advised"` exactly when that very call proposed.

    API-7 removed this function's other half: review fix 2 (2026-09-14)
    originally widened a single-shape check that only ever looked at
    `woken["state"]["armed"]` - a list of `script_exit`-shaped dicts an
    armed script firing inside a poll produced - to also catch a MANUAL run
    colliding with a reached draft. Arming no longer fires anything at all
    (API-7: `playscripts.arming.arm` only ever judges), so that collision
    can no longer happen inside a poll; only a MANUAL run can still advise
    in the same answer a draft is about to post in, which is exactly what
    `script_exit` alone now covers."""
    if isinstance(script_exit, dict) and script_exit.get("exit") == "advised":
        script = script_exit.get("script")
        return script if isinstance(script, str) else None
    return None


def _pop_draft_if_same(seat: Seat, entry: dict[str, Any]) -> None:
    """Drop `seat`'s staged draft only if it is still the exact object
    `entry` names - never a later one a restage since replaced it with. See
    `resolve_advice_draft`'s own docstring (review fix 5, 2026-09-14) for why
    an unconditional pop is wrong: a `stage_advice` call that lands while an
    earlier draft's own `POST .../advice` is still in flight must survive
    that in-flight call's own cleanup."""
    if seat._advice_drafts.get(seat.uid) is entry:
        seat._advice_drafts.pop(seat.uid, None)


def draft_status_for_answer(
    seat: Seat, state: dict[str, Any], *, script_exit: dict[str, Any] | None = None
) -> dict[str, Any] | None:
    """The `draft` value one answer for `seat` carries right now - shared by
    `mcp._attach_draft` and `seat_cli`'s own per-command draft check
    (2026-09-14 review fix 2) so the CLI and MCP transports report a staged
    draft identically, exactly as they already share `resolve_advice_draft`
    itself.

    `script_exit` is this very answer's own manual script run result, when
    the caller has one - `mcp.run_script`/CLI `script run` only. A thin
    pass-through to `resolve_advice_draft`, which is where the actual
    supersede-vs-hold decision is made: review fix 2's re-review (2026-09-14)
    moved it there after finding the original check here superseded ANY
    captured draft the moment a script advised anywhere in the same answer,
    whether or not that draft's own window had even been reached yet - see
    `resolve_advice_draft`'s own docstring for the fixed gate."""
    return resolve_advice_draft(seat, state, script_exit=script_exit)


def resolve_advice_draft(
    seat: Seat, state: dict[str, Any], *, script_exit: dict[str, Any] | None = None
) -> dict[str, Any] | None:
    """`None` for a seat with nothing staged (a seat, an advisor who has
    never called `stage_advice`, or one whose window is armed but not yet
    filled in by a committing call) - `mcp._tool_result` leaves `draft` off
    the answer entirely in that case, rather than inventing a status for
    "there is nothing to report".

    Otherwise, one poll's worth of the three-condition stale rule:

    (a) **window** (`draft_window_status`): `"before"` answers `{"status":
        "held"}` and changes nothing; `"after"` drops the draft and answers
        `{"status": "stale", "failed": "window"}`; `"reached"` falls through
        to (b)/(c) only once `state["priority_holder"] == seat.player` too -
        the window being the right step is not yet the human's own priority
        window inside it.
    (b) **board** (`opponent_board_signature`): the opponent's board must be
        exactly what it was when this was drafted. A mismatch drops the draft
        and answers `{"status": "stale", "failed": "board"}`.
    (c) **legality**: a validated draft re-runs the same `dry_run` probe
        `_advise_answer` ran to draft it; an unvalidated one asks
        `_unvalidated_action_still_legal`. Either failing drops the draft and
        answers `{"status": "stale", "failed": "legality"}`.
    (d) **a MANUAL run that already advised in this very answer** (review
        fix 2, 2026-09-14, re-review; narrowed by API-7): checked only once
        (a), (b) and (c) all hold and this draft is genuinely about to post
        - `script_exit` (a MANUAL `run_script`/CLI `script run` that just
        proposed) names it, via `_script_already_advised`. Posting the
        draft too would put two `/advice` rows in the ledger for the one
        answer, and `web/src/logic/js/advice_model.js`'s `currentAdvice` (newest-wins)
        would hide whichever posted first without a trace - the draft loses,
        dropped outright, answering `{"status": "superseded_by_script",
        "script": ...}` instead of posting. API-7 dropped this check's other
        half: an ARMED script advising inside a poll used to collide with a
        reached draft the same way, but arming never fires anything any
        more (`playscripts.arming.arm` only ever judges), so only a MANUAL
        run can still collide here.

        This check used to run FIRST, ahead of (a)/(b)/(c), and superseded
        ANY captured draft the instant a script advised anywhere in the same
        answer - a captured draft staged for a window nowhere near reached
        yet lost to a script proposing for an entirely different, current
        moment. Moved here so only a draft that would otherwise post right
        now can ever be superseded; one still `"held"` on window, board or
        legality is untouched by a manual run advising alongside it.

    All three - now four - holding posts for real: `POST .../advice`, carrying
    `drafted_at_seq` from when this was staged, and the draft is dropped
    either way - a posted draft has become a real ledger row, and there is
    nothing left here to hold. `{"status": "posted", "log_seq": ...}` on
    success; a refusal from `/advice` itself (a blank reasoning would have
    already been caught at draft time, so this is not expected in practice,
    but nothing here assumes it cannot happen) drops the draft too and
    answers `{"status": "stale", "failed": "refused"}` rather than leaving a
    draft that will only ever fail the same way parked forever.

    Raises nothing by construction other than what `Seat._request_json`
    itself already contains (an HTTP error is caught there) - `mcp.py`'s own
    caller still wraps this in `try`/`except` per this project's rule that a
    seat's real answer must never be broken by a feature reading alongside
    it, but there is no known way to reach it from here.

    **Review fix 5 (2026-09-14): a per-uid lock around the whole read-check-
    post-pop sequence.** Sync MCP tools each run in their own thread against
    a freshly minted `Seat` (`Seats.seat_for`), so two advisor calls arriving
    close together used to race: both could read the same staged, ready
    draft, both probe it legal, and both `POST .../advice` - two ledger rows
    for one proposal. `lock.acquire(blocking=False)` claims the draft before
    doing any of that work; a second caller that finds the lock already held
    does none of it either and answers `{"status": "held"}` at once, exactly
    as it would have if the window simply were not reached yet - never a
    second probe, never a second POST. The lock is released before this
    returns either way, so it never outlives one call. The final cleanup
    (`_pop_draft_if_same`) checks identity, not merely presence: a `stage_
    advice` call that lands while this one's own `POST .../advice` is still
    in flight replaces `seat._advice_drafts[seat.uid]` with a brand new dict,
    and that restage must survive this call's own cleanup rather than being
    swept away by an unconditional pop.
    """
    if not seat.advise:
        return None
    entry = seat._advice_drafts.get(seat.uid)
    if entry is None or entry.get("action") is None:
        return None
    lock = seat._advice_draft_locks.setdefault(seat.uid, threading.Lock())
    if not lock.acquire(blocking=False):
        return {"status": "held"}
    try:
        # Re-read after claiming the lock: nothing above this point mutated
        # anything, so `entry` itself is still whatever this call is about to
        # act on, but reading it fresh here is what makes the identity check
        # in `_pop_draft_if_same` below mean "the entry THIS call claimed",
        # not "whatever was staged a moment before the lock was even asked
        # for".
        entry = seat._advice_drafts.get(seat.uid)
        if entry is None or entry.get("action") is None:
            return {"status": "held"}
        window = forget_starting_occurrence(dict(entry["window"]), state)
        entry["window"] = window
        status = draft_window_status(window, state, seat.player)
        if status == "before":
            return {"status": "held"}
        if status == "after":
            _pop_draft_if_same(seat, entry)
            return {"status": "stale", "failed": "window"}
        # Second, independent bound on the same "reached" answer:
        # `draft_window_status`'s own `MAX_DRAFT_WINDOW_TURNS_TAKEN_DRIFT`
        # catches a window stale by whole turns, but says nothing about how
        # much has happened WITHIN the turns since staging - many priority
        # passes, casts and responses can pile up `last_seq` well past
        # `window["stamped_seq"]` without ever moving `turns_taken` by more
        # than the drift bound allows. Checked only here, once "reached"
        # already holds, so the ordinary `"before"` poll never pays for the
        # extra `recent_log()` fetch this needs.
        stamped_seq = window.get("stamped_seq")
        if stamped_seq is not None:
            current_seq = seat.recent_log().get("last_seq")
            if (
                isinstance(current_seq, int)
                and current_seq - stamped_seq > MAX_DRAFT_WINDOW_SEQ_DRIFT
            ):
                _pop_draft_if_same(seat, entry)
                return {"status": "stale", "failed": "window"}
        if not holds_priority(state, seat.player):
            return {"status": "held"}
        action = entry["action"]
        current_signature = opponent_board_signature(state, seat.player)
        if current_signature != entry.get("opponent_signature"):
            _pop_draft_if_same(seat, entry)
            return {"status": "stale", "failed": "board"}
        if action["validated"]:
            _probe_status, probe_outcome = seat._request_json(
                action["method"], action["path"], {**action["body"], "dry_run": True}
            )
            legal = isinstance(probe_outcome, dict) and probe_outcome.get("allowed") is True
        else:
            legal = _unvalidated_action_still_legal(action, state, seat.player)
        if not legal:
            _pop_draft_if_same(seat, entry)
            return {"status": "stale", "failed": "legality"}
        scripted = _script_already_advised(script_exit)
        if scripted is not None:
            _pop_draft_if_same(seat, entry)
            return {"status": "superseded_by_script", "script": scripted}
        _post_status, advice = seat._request_json(
            "POST",
            f"/api/games/{seat.game_id()}/advice",
            {
                "player": seat.player,
                "method": action["method"],
                "path": action["path"],
                "body": action["body"],
                "reasoning": action["reasoning"],
                "validated": action["validated"],
                "drafted_at_seq": entry.get("drafted_at_seq"),
            },
        )
        _pop_draft_if_same(seat, entry)
        if not (isinstance(advice, dict) and advice.get("proposed") is True):
            return {"status": "stale", "failed": "refused"}
        return {"status": "posted", "log_seq": advice["log_seq"]}
    finally:
        lock.release()


def autopass_label(run: dict[str, Any]) -> str:
    """How a run names its own destination, for the stop reason it reports."""
    step = (run.get("step") or "").replace("_", " ")
    whose = run.get("whose_turn") or "mine"
    if whose == "mine":
        return f"your {step}"
    if whose == "opponent":
        return f"your opponent's {step}"
    return f"the next {step}"


def autopass_stop_reason(
    state: dict[str, Any],
    run: dict[str, Any],
    player: str,
    *,
    stop_on_stack: bool = True,
    stop_when_attacked: bool = False,
    stop_when_you_can_attack: bool = False,
) -> str | None:
    """Whether this auto-pass run must stop, and why - a pure function of the
    board, so both transports and the tests exercise the real conditions
    without a game in the loop.

    Checked in the same order `web/src/logic/js/priority.js`'s own stop logic checks them -
    see the T2 paragraph below for where a human's autopilot and an agent's
    run no longer stop in the same places by default:

    1. the game is over, or has not started yet (CR 103.5's mulligan step and
       CR 103.6's opening-hand step grant nobody priority, so a run that kept
       "passing" through them would burn its whole bound while the game waited
       on this very seat to declare);
    2. a decision is addressed to this seat (CR 608.2d) - it freezes the game
       until answered, and answering is the only legal move;
    3. the named destination is reached (next occurrence, never the one the
       run started in);
    4. this seat is the active player in its own declare-attackers step, when
       `stop_when_you_can_attack` is on;
    5. this seat is the defending player in a declare-blockers step with
       attackers declared, when `stop_when_attacked` is on;
    6. something new is on the stack, unless `stop_on_stack` is off.
       `_pass_until_once` checks this one itself (L1): it also asks whether
       the seat could do anything about the object (`stack_stop_needs_you`).

    T2: conditions 4 and 5 are opt-in, off by default - the reverse of
    `stop_on_stack`, which stays opt-out. The owner's own run kept getting
    stopped by a combat it had already decided not to act on (nothing to
    attack with, nothing worth blocking with), and `pass_until` has no way to
    tell "stop me, I might want to act" from "stop me anyway, just in case"
    apart from the caller saying so. A caller that DOES want the safety net -
    running through the opponent's turn with creatures that could block, or
    its own turn with creatures that could attack - passes the matching
    parameter `True` for that run.

    This is no longer symmetric with the human UI's own two stops, and it is
    worth stating plainly rather than leaving the old "same three ticks"
    claim standing: `web/src/logic/js/priority.js`'s own comment calls being attacked (a
    `declare_blockers` pause) an *unconditional rule* with no tick at all - a
    human can never turn that stop off, CR 509.1 or not - while a human's own
    `declare_attackers` pause is an ordinary tick on `stops.mine`, ticked ON
    by default. This tool's two parameters cover the same two conditions but
    both default OFF, so neither one matches its UI counterpart's default any
    more (condition 5 never had a UI default to match in the first place - it
    was never a tick there). A caller that wants the human's own protections
    back has to ask for each explicitly.

    Conditions 4 and 5 are the two that are not merely convenience, and they
    exist for one shared reason: **both declarations are turn-based actions
    that "doesn't use the stack" (CR 508.1 for attackers, CR 509.1 for
    blockers; CR 703.4i and CR 703.4j put each immediately after its step
    begins - all verified with `knowledge_search` in the session that wrote
    this), so condition 6 can never see either of them.** Condition 2 is
    different now than it once was: pausing put `DECLARE_ATTACKERS` and
    `DECLARE_BLOCKERS` in `decisions.ANSWERABLE_KINDS` alongside every other
    kind, so `pending_decision` really is set for both - `actions/attack`/
    `actions/declare-blockers` are thin aliases over the same paused-command
    tape `decide` resumes, not a second transport `pending_decision` cannot
    see. So condition 2 has to know to step aside for exactly these two kinds
    and let conditions 4/5 govern them on their own toggles
    (`stop_when_you_can_attack`/`stop_when_attacked`) instead - a bare
    `pending.player == player` check would otherwise fire condition 2 for a
    combat declaration even when the caller explicitly asked not to stop for
    one, since a `pending_decision` addressed to this seat is exactly what a
    paused `declare_attackers`/`declare_blockers` looks like.

    One more point conditions 4 and 5 both rest on: a paused `POST
    .../advance` (or the `pass-priority` that crosses the same turn-based
    action while releasing priority) commits nothing, but a read during the
    pause names the step the question stands in (`serialize._paused_overlay`,
    battle 3 B3-08). `state["step"] == "declare_attackers"` is also true for
    the whole step after the declaration is answered, so it cannot tell the
    two apart; both conditions read `pending_decision["kind"]`, which is
    stamped the moment the question is asked.

    The two costs are different and worth stating separately rather than
    lumping together:

    - without condition 5, a seat running "until my upkeep" through the
      opponent's turn sails through its own declare-blockers step and takes
      the whole attack unblocked - a lost game, not a slow-play annoyance;
    - without condition 4, a seat running "until my postcombat main" passes
      its own declare-attackers step and simply does not attack. That loses an
      attack rather than the game, and what makes it worth stopping for is
      that it is *silent*: the engine's `_ask_declaration`
      (`machines/decisions.py`) falls through to its default answer, and "an
      unscripted player declares nobody, which is always legal", so the turn
      produces no attack and nothing anywhere says why.

    Both are skipped for the occurrence the run *started in*, exactly as
    condition 3 is, and not merely by analogy: asking to auto-pass past combat
    while already standing in that very step is a seat that has looked at
    combat and chosen to move on, and a condition firing on that state would
    stop the run before it moved at all - a dead call rather than a safeguard.
    The next combat is still stopped for, because by then
    `forget_starting_occurrence` has cleared the stamp.

    Deliberately NOT checked in either: whether this seat controls a creature
    that could legally attack, or block any of these attackers. Summoning
    sickness, defender, tap state, evasion, menace, protection and the whole
    of CR 508.1's and CR 509.1's restrictions and requirements are engine
    questions, and guessing at them here would be a worse bug than the ones
    this prevents. "It is your declare-attackers step" and "you are being
    attacked and the game is asking you to block" are the right granularity -
    the same granularity `web/src/logic/js/priority.js` checks at, for its own two stops -
    but not the same defaults (T2's own paragraph above says exactly how they
    differ now).
    """
    if state.get("winner"):
        return f"game over - {state['winner']} won"
    if state.get("drawn"):
        return "game over - drawn"
    if isinstance(state.get("pregame"), dict):
        return "the game has not started yet: the pregame (CR 103.5, CR 103.6) is still open"
    pending = state.get("pending_decision")
    pending_kind = pending.get("kind") if pending is not None else None
    # CR 723.5: a decision addressed to a player this seat is controlling is
    # this seat's to answer (`decision_is_mine`).
    addressed_to_you = decision_is_mine(pending, state, player)
    if addressed_to_you and pending_kind not in ("declare_attackers", "declare_blockers"):
        return f"a decision is waiting for you: {pending.get('prompt')}"

    # Hoisted above all three conditions that use it - the destination and
    # both combat stops - rather than computed inside the destination check,
    # because "not the occurrence this run started in" is one rule that all
    # three obey. `web/src/logic/js/priority.js`'s `sameOccurrence` hoists the same value
    # for the same reason.
    same_occurrence_this_run_started_in = (
        run.get("started_step") is not None
        and step_position(state) == run["started_step"]
        and state.get("turn_number") == run["started_turn"]
    )
    # Conditions 4 and 5 cannot reuse that value on its own: the paused
    # declaration and the rest of its step after it is answered show the
    # same `(turn, step)` pair (see this function's own docstring above).
    # `started_pending_kind`
    # (`start_autopass`) is what tells them apart: the exemption for a given
    # combat kind only holds when the run began already sitting on *that*
    # kind's own pause, not merely on a `(turn, step)` pair a later, different
    # pause happens to have inherited.
    same_combat_pause_this_run_started_in = (
        same_occurrence_this_run_started_in and run.get("started_pending_kind") == pending_kind
    )

    wanted = run.get("step")
    whose = run.get("whose_turn") or "mine"
    if wanted and step_position(state) == wanted:
        is_yours = state.get("active_player") == player
        whose_matches = whose == "any" or (whose == "mine") == is_yours
        if whose_matches and not same_occurrence_this_run_started_in:
            return f"reached {autopass_label(run)}"

    if (
        stop_when_you_can_attack
        and not same_combat_pause_this_run_started_in
        and addressed_to_you
        and pending_kind == "declare_attackers"
    ):
        return (
            "it is your declare-attackers step: declaring attackers does not use "
            "the stack (CR 508.1), so nothing else here would have woken you - "
            "attack, or carry on"
        )

    if (
        stop_when_attacked
        and not same_combat_pause_this_run_started_in
        and addressed_to_you
        and pending_kind == "declare_blockers"
    ):
        attacks = ((state.get("combat") or {}).get("attacks")) or []
        if attacks:
            creatures = "creature" if len(attacks) == 1 else "creatures"
            return (
                f"you are being attacked by {len(attacks)} {creatures} and it is your "
                "declare-blockers step: declaring blockers does not use the stack "
                "(CR 509.1), so nothing else here would have woken you"
            )

    if stop_on_stack:
        arrived = new_stack_objects(state, run)
        if arrived:
            return stack_stop_reason(arrived)
    return None


def new_stack_objects(state: dict[str, Any], run: dict[str, Any]) -> list[dict[str, Any]]:
    """The stack objects that arrived after `run` last looked (`known_stack_ids`)."""
    known = run.get("known_stack_ids") or ()
    return [obj for obj in (state.get("stack") or []) if obj.get("id") not in known]


def stack_stop_reason(arrived: list[dict[str, Any]]) -> str:
    """`autopass_stop_reason`'s condition 6 text, for the first new object."""
    return f"something new went on the stack: {arrived[0].get('name') or arrived[0].get('id')}"


#: Legal-action kinds that never answer a stack object on their own: passing
#: and conceding (always legal), and a mana ability (CR 605.1a) - mana with
#: nothing of this seat's own to spend it on does nothing for a stack of the
#: opponent's objects.
_NOT_A_RESPONSE_KINDS = frozenset({"pass_priority", "concede", "activate_mana"})


def stack_stop_needs_you(
    arrived: list[dict[str, Any]],
    actions_view: dict[str, Any],
    state: dict[str, Any],
    player: str,
) -> bool:
    """L1: whether condition 6 (something new on the stack) is worth handing
    the board back for, given this seat's own `available_actions` read while
    it holds priority over `arrived`.

    Not a rule of its own - the engine's legal-actions enumeration already
    said what is open; this only reads it. Stops (True) when any arrival is
    this seat's own (or a controlled player's, `decides_for`), when the read
    failed (`actions_error` is never "nothing is legal"), or when any row is a
    move other than pass/concede/a mana ability that is not reported
    `affordable: "no"` - an unaffordable cast cannot be taken, and `unknown`
    (a modal or X cost) is given the benefit of the doubt. False means the
    seat's only real move is to pass, so `pass_until` passes it unasked."""
    if any(_is_own(obj, state, player) for obj in arrived):
        return True
    if actions_view.get("actions_error"):
        return True
    for row in actions_view.get("actions") or []:
        if not isinstance(row, dict):
            return True
        if row.get("kind") in _NOT_A_RESPONSE_KINDS:
            continue
        if row.get("affordable") == "no":
            continue
        return True
    return False


def _is_own(obj: dict[str, Any], state: dict[str, Any], player: str) -> bool:
    """Whether a stack object is this seat's own, or a player's it decides for."""
    return obj.get("controller") in (decides_for(state, player) | {player})


def auto_passed_entry(obj: dict[str, Any], state: dict[str, Any]) -> str:
    """One `auto_passed` line: what was passed over, whose, and where."""
    step = (state.get("step") or "").replace("_", " ")
    return (
        f"{obj.get('name') or obj.get('id')} ({obj.get('controller')}'s "
        f"{obj.get('kind') or 'object'}, turn {state.get('turn_number')} {step})"
    )


#: How many priorities one `pass_until` call will give up before handing the
#: board back of its own accord.
#:
#: NOT a wait bound - nothing in that loop waits any more, and every iteration
#: past the first is paid for by a real, completed `pass-priority` that moved
#: the game. This is the safety net under that reasoning: if a pass were ever
#: to come back `allowed: True` without actually releasing priority, the loop's
#: "keep going while I still hold priority" condition would be true forever and
#: nothing else in it would ever stop. A cap on *work done* is honest where a
#: cap on *seconds waited* was not; hitting it is reported as its own stop
#: reason with `finished: false`, the same shape every other early return
#: takes.
MAX_PASSES_PER_CALL = 100

#: `autopass_stop_reason`'s own "reached" message always starts with this -
#: `pass_until`'s own arming wrapper (`_wait_for_own_priority_at_destination`,
#: below) matches on it to tell "reached the named destination" apart from
#: every other stop reason, without duplicating `autopass_label`'s own
#: rendering.
_REACHED_STOP_PREFIX = "reached "


#: `_pass_until_once(background=True)`'s own hand-back: the next pass is the
#: seat's to make, not the background run's.
BACKGROUND_HALT = (
    "the background run stopped short of your own turn: the next pass would be on your "
    "turn or could end your opponent's"
)


#: `_pass_until_once(halt_on_choice=True)`'s hand-back: passing is not all the seat can do.
BACKGROUND_HALT_CHOICE = "the background run stopped: you have something you could do here"


def _background_must_halt(state: dict[str, Any], player: str) -> bool:
    """Whether a background run must leave the next pass to the seat itself:
    it is this seat's own turn (or the turn of a player it decides for), or
    an empty stack in the opponent's end step or cleanup, where passing could
    end their turn and start this seat's own."""
    if state.get("active_player") in decides_for(state, player):
        return True
    return step_position(state) in ("end_step", "cleanup") and not state.get("stack")


def auto_answer_forced(seat: Seat, state: dict[str, Any]) -> tuple[dict[str, Any], list[Any]]:
    """Answer every decision addressed to this seat that has exactly one
    legal answer (`forced_decisions`), so it never costs the model a turn.
    Never for an advisor, which must not move the game."""
    if seat.advise or not decision_is_mine(state.get("pending_decision"), state, seat.player):
        return state, []
    from .forced_decisions import auto_answer_forced as answer_forced

    return answer_forced(seat, state)


def answered_cleanly(entries: list[Any]) -> bool:
    """Whether every auto-answer in `entries` was actually accepted - a
    refusal or an unposted answer leaves the decision standing, and the caller
    must stop for it rather than try again."""
    return bool(entries) and not any(
        isinstance(entry, dict)
        and (entry.get("refused") or entry.get("unknown_outcome") or entry.get("outcome"))
        for entry in entries
    )


def _window_passed_note(stopped_because: str) -> str:
    """`pass_until`'s own `stopped_because` when an armed `theirs`/`either`
    destination came and went without this seat ever holding priority there
    (S2 arming re-review finding 2)."""
    return (
        f"{stopped_because} - but the step moved on before you ever held priority there (or had "
        "a decision pending for you), so nothing armed could ever have been judged applying this "
        "occurrence. Call again to arm for its next one."
    )


def _not_waiting_yet_note(passes: int) -> str:
    """`_pass_until_once`'s own `handed_back` suffix - the truth for a call
    `pass_until`'s own retry loop never actually waited on: `max_seconds=0.0`
    (the default), or a hand-back that loop had no time left to retry even
    once. `passes` here is this one internal call's own count, which is all
    `_pass_until_once` itself ever knows (T3) - `pass_until` replaces this
    with `_waited_note` the moment its own loop genuinely did wait."""
    return (
        f" - this call is not waiting for it: {passes} priorities passed so far. "
        "Call again (with `resume`) to keep going."
    )


def _waited_note(waited_seconds: float, total_passes: int) -> str:
    """T3: `pass_until`'s honest replacement for `_not_waiting_yet_note`,
    spliced onto its final hand-back once its own retry loop has actually
    waited at least once. `waited_seconds` is how long this whole
    `pass_until` call has been running, and `total_passes` is every internal
    `_pass_until_once` call's own count added together - not merely the last
    one's, which is all the stale note above could ever say."""
    return (
        f" - this call waited about {round(waited_seconds)}s for it, "
        f"{total_passes} priorities passed in total. Call again (with `resume`) "
        "to keep going."
    )


def _restate(
    result: dict[str, Any], seat: Seat, state: dict[str, Any], include_actions: bool
) -> None:
    result["state"] = state
    if include_actions:
        result["available_actions"] = available_actions(seat, state)
    result["recent_log"] = seat.recent_log()


def _fill_answer_extras(result: dict[str, Any], seat: Seat, include_actions: bool) -> None:
    """T1: `available_actions`/`recent_log` for `pass_until`'s own final
    answer - called exactly once, after its retry loop has settled on the
    result it is actually about to return, on `result["state"]` as that loop
    left it. Every `_pass_until_once` call inside that loop was made with
    `include_extras=False` (skipping both), so a multi-retry run pays for
    each exactly once here rather than once per thrown-away intermediate
    hand-back. The `not in result` guards are for a stubbed `_pass_until_once`
    (`test_a_non_retryable_hand_back_is_never_retried_by_the_bounded_wait`)
    that builds its own answer, extras included - never overwritten here.

    `GAME_GONE` is the one stop this never fetches `available_actions` for,
    on top of that guard: `_pass_until_once`'s very own first check - before
    `run`/`passes`/`answer` even exist - answers a gone game with a bare dict
    that never carried `available_actions` in the first place, with or
    without `include_actions`, because there is nothing left on a 404/410 game
    to enumerate. Without this, a game that disappeared between two of
    `pass_until`'s own retries would grow an `available_actions` (or
    `actions_error`) key that path never had, off a wasted
    `GET .../legal-actions` against a game already known gone."""
    if (
        include_actions
        and "available_actions" not in result
        and result.get("stopped_because") != GAME_GONE
    ):
        result["available_actions"] = available_actions(seat, result["state"])
    if "recent_log" not in result:
        result["recent_log"] = seat.recent_log()


def _own_priority_wait_note(until_step: str) -> str:
    """`pass_until`'s own `stopped_because` when the bounded wait inside
    `_wait_for_own_priority_at_destination` ends - or never even starts,
    `max_seconds=0.0` being the same thing with the deadline already in the
    past - without this seat ever holding priority at the destination (S2
    arming re-review finding 1). Distinct from `_window_passed_note`: the
    window itself is still open (the board is still sitting on `until_step`)
    - only this one call's own wait ran out, and the `resume` this answer
    carries is exactly what lets the next call keep arming in that same,
    still-open window rather than being read as a fresh run that would
    exempt it all over again."""
    return (
        f"waiting for your priority at {until_step} to judge armed scripts; call again with resume"
    )


def _wait_for_own_priority_at_destination(
    seat: Seat,
    result: dict[str, Any],
    until_step: str,
    deadline: float,
    should_stop: Callable[[], bool] | None,
    include_actions: bool,
    run: dict[str, Any],
    stop_on_stack: bool,
) -> dict[str, Any]:
    """`pass_until`'s own extra wait, entered only once `_pass_until_once`
    has already answered "reached" a destination with something armed for it
    and this seat does not yet hold priority there (S2 arming re-review
    finding 2).

    `autopass_stop_reason` stops a run the instant the named step begins,
    board-wide, regardless of who holds priority there - which for a
    `theirs`/`either` destination is usually still the active opponent's own
    first priority in it (CR 117.3a): a step's active player gets priority
    before anyone else does. Arming needs this seat to actually hold
    priority (or have a decision pending for it) before the play it names
    can actually be run (`runtime._drive` requires holding priority before
    a script's first move - S1 review finding 4a), so judging on the raw
    "reached" board would report nothing applying even when it genuinely
    will the moment this seat gets there, and a caller that did not retry
    would never learn the window had even opened.

    This polls the board directly - never `_pass_until_once`'s own `resume`:
    re-entering its state machine here would reset `started_step`/
    `started_turn` to the step already reached and permanently exempt it
    from ever "reaching" it again (`autopass_stop_reason`'s own
    `same_occurrence_this_run_started_in` check). `run` is the ORIGINAL run
    stamp `_pass_until_once` reached this destination with (`answer`'s own
    `_reached_run`, popped by `pass_until` before calling this) - never
    re-stamped from wherever the seat is standing now - so `give_up`'s own
    `resume` keeps naming the occurrence this run actually started in, and a
    caller that hands it straight back on the next call arms in this same
    window rather than skipping to the next one (S2 arming re-review finding
    1's own repro: "starting-step exemption skips the window to the NEXT end
    step").

    Every way out short of this seat actually getting priority (or a
    decision pending for it) in this same occurrence keeps `finished: False`
    with that same `resume`: the caller interrupting (`should_stop`), and
    the bounded wait itself running out - which includes never running at
    all, the immediate `max_seconds=0.0` case (the loop below never executes
    when `deadline` is already in the past). Only the game going away, or
    the board genuinely leaving `until_step` without this seat ever holding
    priority there (`_window_passed_note` - there is no "this window" left
    to resume into), stay `finished: True`.

    A stack object that arrives while this waits (`stop_on_stack`) is never
    swallowed silently: `_arming_moment` firing on a stack that grew past
    `run`'s own `known_stack_ids` - the stack as it stood when this destination
    was first reached - reports the same stop reason `autopass_stop_reason`'s
    own stack check would have, rather than leaving the stale "reached ..."
    text as if nothing had landed. Arming still judges the board once this
    returns (`pass_until`'s own outer arm check): a script whose own `when`
    needs an empty stack is judged and skipped on its own terms, never
    hard-skipped here."""

    def give_up(reason: str) -> dict[str, Any]:
        result["finished"] = False
        result["stopped_because"] = reason
        result["resume"] = dict(run)
        return result

    while time.monotonic() < deadline:
        if should_stop is not None and should_stop():
            return give_up(WAIT_INTERRUPTED)
        time.sleep(min(WAIT_POLL_SECONDS, max(0.0, deadline - time.monotonic())))
        state = seat.fetch_state()
        if game_gone(seat):
            _restate(result, seat, state, include_actions)
            result["stopped_because"] = GAME_GONE
            return result
        if state.get("winner") or state.get("drawn") or step_position(state) != until_step:
            _restate(result, seat, state, include_actions)
            result["stopped_because"] = _window_passed_note(result["stopped_because"])
            return result
        if _arming_moment(state, seat.player):
            _restate(result, seat, state, include_actions)
            if stop_on_stack:
                arrived = new_stack_objects(state, run)
                if arrived:
                    result["stopped_because"] = stack_stop_reason(arrived)
            return result
    return give_up(_own_priority_wait_note(until_step))


def pass_until(
    seat: Seat,
    *,
    until: str = "step",
    until_step: str = "",
    whose_turn: str = "mine",
    stop_on_stack: bool | None = None,
    stop_when_attacked: bool | None = None,
    stop_when_you_can_attack: bool | None = None,
    resume: dict[str, Any] | None = None,
    reasoning: str | None = None,
    max_seconds: float = 0.0,
    include_actions: bool = True,
    should_stop: Callable[[], bool] | None = None,
    corpora: dict[tuple[str, str], dict[str, Any]] | None = None,
    arm: list[str] | None = None,
    arm_reasoning: str = "",
    opposing_archetype: str = "*",
    inputs: dict[str, Any] | None = None,
    reissue_seconds: float = 0.0,
    report_idle: bool = False,
    wake_if: Callable[[dict[str, Any]], bool] | None = None,
) -> dict[str, Any]:
    """`_pass_until_once` (below), optionally ridden out across a bounded wait
    rather than handed straight back the first time it would otherwise have
    to wait for the opponent.

    `arm` (API-7) judges this seat's armed scripts (`playscripts.arming.arm`)
    - never fires anything - in two places: inside `_pass_until_once`'s own
    loop, the instant this seat holds priority somewhere along the way
    (threaded through via `kwargs` below, so a multi-step run cannot cross
    the very window it was armed for without ever looking), and once more
    here, after the call is about to return with a real stop - `finished:
    True`, or the `MAX_PASSES_PER_CALL` hand-back - covering the one case
    the inner hook cannot: reaching a `theirs`/`either` destination before
    this seat has held priority there at all (`_wait_for_own_priority_at_
    destination`, below). Never on a retryable hand-back (the opponent still
    holds priority): that is not this seat's moment, and arming judging the
    board there would be arming, not the wait, deciding when to look. Arming
    is preferred, never mandatory: an empty `arm` (the default) leaves this
    behaving exactly as it always has.

    Left at its default `max_seconds=0.0`, this is exactly one call to
    `_pass_until_once` and nothing else - the poll-and-return behaviour that
    function's own docstring describes, unchanged for every existing caller.
    A positive `max_seconds` (capped at `MAX_WAIT_SECONDS`, the same ceiling
    `block_until_wake` uses and for the same SEP-2577 reasoning - see its own
    comment) retries a hand-back that is genuinely just *waiting on the
    opponent* - `_pass_until_once` marks it `retryable` when that is what it
    is - sleeping `WAIT_POLL_SECONDS` between attempts, until either the run
    makes it past that wait (possibly all the way to `finished: true`) or the
    bound runs out. `MAX_PASSES_PER_CALL`'s own hand-back is deliberately
    never retried this way: that cap exists so the caller gets to *look at
    the board*, and retrying it automatically would spend the whole bound
    re-hitting the same cap instead.

    `include_actions=False` leaves `available_actions` out of the answer, as
    `run_action`'s own switch does, for the play-script runner.

    The owner's problem this exists for: `wait_for_priority`'s own bounded
    wait (`block_until_wake`) covers the space between a seat's own actions,
    but a `pass_until` run handed back specifically because it is waiting on
    the opponent used to have nothing to sit on either, so a seat with
    nothing else to do reached for `Bash sleep` and a second call instead -
    the exact log noise the owner reported. This is that same bounded wait,
    on this tool too.

    T1: every retryable hand-back this retry loop throws away used to pay for
    a `GET .../legal-actions` and a `GET .../log` it never got to keep -
    `_pass_until_once`'s own `answer`/`handed_back` fetched both unconditionally,
    and a multi-retry run under `max_seconds` paid for them once per discarded
    attempt. `_pass_until_once` is called with `include_extras=False` here for
    exactly that reason, and `_fill_answer_extras` (below) fetches both exactly
    once, on the answer this function is actually about to return - whichever
    of `finished`/retryable-at-deadline/`WAIT_INTERRUPTED`/`MAX_PASSES_PER_CALL`
    that turns out to be. `_wait_for_own_priority_at_destination`'s own further
    wait is untouched: its `_restate` calls are genuine fresh reads, not
    thrown-away retries.

    T3: `passes` on the answer this returns is the sum of every internal
    `_pass_until_once` call's own count, not merely the last one's - a run that
    passed 6 priorities across 3 internal retries before finally handing back
    used to report `passes: 0` (whatever the very last, unretried call
    happened to see) with a hand-back reading "this call is not waiting for
    it", which was simply false once this loop had actually waited. Once this
    loop really has retried at least once, that clause is replaced with how
    long this call waited and how many priorities it passed in total; a call
    that never had to wait (`max_seconds=0.0`, the default, or a hand-back
    this loop never got the chance to retry) keeps the original wording,
    which is still true for it.

    L2: `reissue_seconds` re-issues an idle answer - still waiting on the
    opponent, or still waiting for this seat's own priority at an armed
    destination - below the model, with that answer's own `resume`, until a
    real stop or `reissue_seconds` from entry (`_reissue_while_idle`). Left at
    0.0 (the default) nothing is re-issued.
    """
    if seat.advise:
        # Refused up front, before a single priority is passed: see
        # `ADVISE_NO_PASS_UNTIL`. The answer keeps `_pass_until_once`'s own
        # shape so a caller reads this refusal the one way it already knows.
        state = seat.fetch_state()
        refused = {
            "stopped_because": ADVISE_NO_PASS_UNTIL,
            "passes": 0,
            "finished": True,
            "until": _until_of(until, until_step, whose_turn),
            "state": state,
        }
        if include_actions:
            refused["available_actions"] = available_actions(seat, state)
        refused["recent_log"] = seat.recent_log()
        return refused
    if arm:
        from .playscripts import arming as playscript_arming

        problem = playscript_arming.validate_arm_request(
            arm, arm_reasoning, opposing_archetype, inputs
        )
        if problem is not None:
            # S2 review finding 7: refused before a single priority is
            # passed - the same shape the advise refusal above already
            # uses, `armed_refusal` naming why.
            state = seat.fetch_state()
            refused_arm = {
                "stopped_because": f"arm was refused before any pass: {problem}",
                "passes": 0,
                "finished": True,
                "until": _until_of(until, until_step, whose_turn),
                "state": state,
                "armed_refusal": problem,
            }
            if include_actions:
                refused_arm["available_actions"] = available_actions(seat, state)
            refused_arm["recent_log"] = seat.recent_log()
            return refused_arm
    call_started = time.monotonic()

    def attempt(seconds: float, previous: dict[str, Any] | None) -> dict[str, Any]:
        return _pass_until_bounded(
            seat,
            until=until,
            until_step=until_step,
            whose_turn=whose_turn,
            stop_on_stack=stop_on_stack,
            stop_when_attacked=stop_when_attacked,
            stop_when_you_can_attack=stop_when_you_can_attack,
            resume=resume if previous is None else previous.get("resume"),
            reasoning=reasoning,
            max_seconds=seconds,
            include_actions=include_actions,
            should_stop=should_stop,
            corpora=corpora,
            arm=arm,
            arm_reasoning=arm_reasoning,
            opposing_archetype=opposing_archetype,
            inputs=inputs,
            call_started=call_started,
            passes_before=0 if previous is None else previous["passes"],
            reissued=previous is not None,
            wake_if=wake_if,
        )

    result = _reissue_while_idle(
        attempt,
        lambda answer: bool(answer.get("_idle")),
        max_seconds,
        reissue_seconds,
        should_stop,
    )
    idle = bool(result.pop("_idle", None))
    if report_idle:
        # `mcp.pass_until` reads (and pops) this to decide whether the run
        # continues in the background (`background_autopass`).
        result["_idle"] = idle
    # T1: the one fetch this whole call pays for `available_actions`/
    # `recent_log` with - every internal retry and re-issue skipped it
    # (`include_extras=False`). Before this point `result` carries neither
    # key unless `_pass_until_once` built the answer directly (a stubbed
    # `_pass_until_once` in a test, say), which `_fill_answer_extras` leaves
    # alone.
    _fill_answer_extras(result, seat, include_actions)
    return result


def _pass_until_bounded(
    seat: Seat,
    *,
    until: str,
    until_step: str,
    whose_turn: str,
    stop_on_stack: bool | None,
    stop_when_attacked: bool | None,
    stop_when_you_can_attack: bool | None,
    resume: dict[str, Any] | None,
    reasoning: str | None,
    max_seconds: float,
    include_actions: bool,
    should_stop: Callable[[], bool] | None,
    corpora: dict[tuple[str, str], dict[str, Any]] | None,
    arm: list[str] | None,
    arm_reasoning: str,
    opposing_archetype: str,
    inputs: dict[str, Any] | None,
    call_started: float,
    passes_before: int,
    reissued: bool,
    wake_if: Callable[[dict[str, Any]], bool] | None,
) -> dict[str, Any]:
    """One bounded `pass_until` attempt (see `pass_until`): at most
    `max_seconds` of retrying a hand-back that waits on the opponent, then
    the armed-destination wait and arming. `call_started`/`passes_before`
    are the whole `pass_until` call's own, so a re-issued attempt reports
    how long the call has waited and every priority it passed in total.
    Marks its answer `_idle` (popped by `pass_until`) when it is still only
    waiting - the one answer `_reissue_while_idle` re-issues. `wake_if`, asked
    of each board that waits on the opponent, ends the wait instead (`_woke`)."""
    max_seconds = max(0.0, min(max_seconds, MAX_WAIT_SECONDS))
    deadline = time.monotonic() + max_seconds
    kwargs: dict[str, Any] = {
        "until": until,
        "until_step": until_step,
        "whose_turn": whose_turn,
        "stop_on_stack": stop_on_stack,
        "stop_when_attacked": stop_when_attacked,
        "stop_when_you_can_attack": stop_when_you_can_attack,
        "reasoning": reasoning,
        "include_actions": include_actions,
        "corpora": corpora,
        "arm": arm,
        "arm_reasoning": arm_reasoning,
        "opposing_archetype": opposing_archetype,
        "inputs": inputs,
        # T1: never fetch `available_actions`/`recent_log` inside the retry
        # loop below - only the answer this function actually returns should
        # ever pay for either. `_fill_answer_extras` does that fetch, exactly
        # once, once the loop has settled on its final result.
        "include_extras": False,
    }
    result = _pass_until_once(seat, resume=resume, **kwargs)
    total_passes = passes_before + result["passes"]
    retried = reissued
    woke = False
    while not result["finished"] and result.get("retryable", False):
        woke = wake_if is not None and wake_if(result["state"])
        if woke or time.monotonic() >= deadline:
            break
        if should_stop is not None and should_stop():
            result["stopped_because"] = WAIT_INTERRUPTED
            break
        time.sleep(min(WAIT_POLL_SECONDS, max(0.0, deadline - time.monotonic())))
        result = _pass_until_once(seat, resume=result.get("resume"), **kwargs)
        total_passes += result["passes"]
        retried = True
    retryable = result.get("retryable", False)
    result.pop("retryable", None)
    inner_arm_eligible = result.pop("_arm_eligible", True)
    # Never a real part of this answer's own shape (see `_pass_until_once`'s
    # own `answer` closure) - popped here unconditionally so it never leaks
    # to a caller, whether or not the branch below actually needs it.
    reached_run = result.pop("_reached_run", None)
    # T3: `passes` on a run that actually retried is not this last call's own
    # count - `_pass_until_once` resets that counter on every call - it is
    # every internal call's count added together, and the hand-back text (if
    # this is one) is corrected to match once this loop has genuinely waited.
    if retried and not result["finished"]:
        stale_note = _not_waiting_yet_note(result["passes"])
        if result["stopped_because"].endswith(stale_note):
            result["stopped_because"] = result["stopped_because"][
                : -len(stale_note)
            ] + _waited_note(time.monotonic() - call_started, total_passes)
    result["passes"] = total_passes
    if (
        arm
        and result["finished"]
        and inner_arm_eligible
        and not retryable
        and str(result.get("stopped_because") or "").startswith(_REACHED_STOP_PREFIX)
        and not _arming_moment(result["state"], seat.player)
        and reached_run is not None
    ):
        # S2 arming re-review finding 2: reached the destination without
        # this seat holding priority there yet - see
        # `_wait_for_own_priority_at_destination`'s own docstring.
        result = _wait_for_own_priority_at_destination(
            seat,
            result,
            until_step,
            deadline,
            should_stop,
            include_actions,
            reached_run,
            reached_run.get("stop_on_stack", True),
        )
    # L2: still only waiting - on the opponent (a retryable hand-back this
    # attempt's own bound ran out on), or on this seat's own priority at an
    # armed destination. Both carry the `resume` that keeps the same window.
    if woke:
        result["_woke"] = True
    result["_idle"] = not (woke or result["finished"]) and (
        (retryable and result["stopped_because"] != WAIT_INTERRUPTED)
        or result["stopped_because"] == _own_priority_wait_note(until_step)
    )
    if (
        arm
        and not retryable
        and inner_arm_eligible
        and _arming_moment(result["state"], seat.player)
        # `_pass_until_once`'s own inner hook already judged and reported on
        # this very stop (it always runs first, since it fires the instant
        # this seat holds priority, before `_pass_until_once` ever returns) -
        # never judge a second time for the same answer.
        and "armed_applying" not in result
        and "armed_conflict" not in result
        and "armed_error" not in result
    ):
        try:
            armed = _judge_armed_scripts(
                seat,
                corpora,
                arm=arm,
                arm_reasoning=arm_reasoning,
                opposing_archetype=opposing_archetype,
                inputs=inputs,
            )
        except Exception as exc:  # noqa: BLE001 - see wait_and_arm's own guard
            # S2 review finding 2: a raise here must not cost the run its own
            # stopped_because/passes/state/resume - `result` is already a
            # complete, honest answer to the run itself.
            logger.exception("arming raised for %s while judging %r", seat.uid, arm)
            result["armed_error"] = f"arming raised {type(exc).__name__}: {exc}"
            return result
        _merge_armed(result, armed)
    return result


def _pass_until_once(
    seat: Seat,
    *,
    until: str = "step",
    until_step: str = "",
    whose_turn: str = "mine",
    stop_on_stack: bool | None = None,
    stop_when_attacked: bool | None = None,
    stop_when_you_can_attack: bool | None = None,
    resume: dict[str, Any] | None = None,
    reasoning: str | None = None,
    include_actions: bool = True,
    corpora: dict[tuple[str, str], dict[str, Any]] | None = None,
    arm: list[str] | None = None,
    arm_reasoning: str = "",
    opposing_archetype: str = "*",
    inputs: dict[str, Any] | None = None,
    include_extras: bool = True,
    background: bool = False,
    halt_on_choice: bool = False,
) -> dict[str, Any]:
    """Pass every priority this seat is *currently* able to pass, up to a named
    point in the turn - then return. Never sleeps, never waits for the
    opponent, never holds the request open for a deadline - `pass_until`
    (above) is the public entry point, and the only thing that ever calls
    this directly; its own bounded wait is what a caller who wants to wait
    at all should reach for, not a loop around this function by hand.

    `include_extras` (T1, default `True`): whether the answer this returns
    carries `available_actions`/`recent_log` at all. `pass_until`'s own retry
    loop passes `False` for every call it makes - a hand-back that loop is
    about to throw away and retry has no caller to hand either to - and
    fetches both itself, once, on whichever answer it actually returns
    (`_fill_answer_extras`). `True` (every caller other than `pass_until`'s
    own loop, including a direct call from a test) keeps this exactly as it
    has always been: computed inline, on every return path, unconditionally.

    `corpora`/`arm`/`arm_reasoning`/`opposing_archetype`/`inputs` (API-7) are
    `pass_until`'s own arming arguments, threaded straight through so the
    armed-judge hook below can act on them: without this, a multi-step run
    passed straight through the exact window a play was armed for, since
    only the run's own final stop was ever judged (`pass_until`'s own outer
    arm check, which cannot see any of the priority windows this function
    crosses on its own before returning). An empty `arm` makes the hook a
    no-op, exactly as everywhere else arming is optional.

    This used to run a deadline loop: `max_seconds` (60 by default, and an MCP
    client could ask for more) with a `time.sleep` in every branch that had
    nothing to do yet, so one tool call sat open for as long as the opponent
    took to think. MCP protocol revision 2026-07-28 removed resumability
    (SEP-2577) - a call that blocks like that loses the request outright if the
    underlying stream breaks mid-wait - and this was the tool most likely to be
    holding one open when it did. `block_until_wake` and `wait_for_priority`
    were converted for that reason; this is the same conversion, and
    `max_seconds`/`poll_seconds` are gone rather than kept as inert
    parameters.

    So: check the stop conditions, act, look again, and **return the moment
    this seat would otherwise have to wait for somebody else** - the other
    seat holding priority, or a combat declaration only they can answer. The
    answer says where the run got to; the caller calls again.

    Progress within one call is not waiting and is not capped by the clock:
    every extra lap is paid for by a `pass-priority` that already completed
    and moved the game (or by answering this seat's own frozen combat
    declaration). A seat whose opponent answers promptly can therefore still
    cross several steps in one call, exactly as before - what it can no longer
    do is sit there while nothing happens. `MAX_PASSES_PER_CALL` bounds the
    work rather than the wall clock; see its own comment.

    `resume` is what makes a run that spans several calls one run rather than
    a fresh one each time, and it is not optional bookkeeping: the
    starting-occurrence exemption (`start_autopass`, and conditions 3/4/5 of
    `autopass_stop_reason`) deliberately does not stop for the step the run
    *began* in. Restarting the run on every call would re-stamp that exemption
    against wherever the seat happens to be standing - so a run that came back
    while sitting on its own `declare_attackers` pause would, on the very next
    call, treat that pause as "the step I started in" and pass straight
    through its own attack. That is the exact silent-no-attack defect
    condition 4 exists to prevent. Every answer with `finished: false`
    therefore carries a `resume` token; hand it back unchanged.

    Never touches `store.locked` (it only reads state and posts ordinary
    actions), so it cannot deadlock against the opponent's own moves - the
    same invariant `block_until_wake` documents.

    A `declare_attackers`/`declare_blockers` pause (CR 508.1, CR 509.1)
    addressed to this seat is not always a stop - `stop_when_you_can_attack`/
    `stop_when_attacked` may say not to - but it always freezes the game
    until answered (the turn-based action that would move `state["step"]`
    past it never finished), so when `autopass_stop_reason` does not stop for
    one, this call answers it with "nobody" (`actions/attack`/
    `actions/declare-blockers`, "if any" makes that always legal) before
    looking again. That is progress this seat can make on its own, so it does
    not end the call.

    The answer carries `stopped_because` (which condition fired, or why it
    handed the board back), `passes` (how many priorities this call actually
    gave up), `finished` (`True` only when a real stop condition fired -
    `False` means "call again, with `resume`"), the state it stopped on, and
    this seat's `available_actions` in it, plus `auto_passed` once the run
    has passed over any opponent's stack object unasked (L1: judged while
    this seat holds priority over it, from its own legal actions - see
    `stack_stop_needs_you`; the list rides in `resume`, so it covers the
    whole run).

    A pass refused mid-run stops the run and reports the refusal rather than
    hammering the same refused call again.

    `reasoning` (T10): threaded onto every individual pass this run makes,
    same as `run_action`'s own - "I am auto-passing through this stretch" is
    itself the reasoning an agent seat gives once, for the whole run, not a
    fresh one per pass.

    `background` (`background_autopass`): the same run continued while the
    seat writes its next-turn plan, with one extra rule - never a pass or a
    combat answer on this seat's own turn, and never the pass that could end
    the opponent's turn (`_background_must_halt`). Either hands back
    `BACKGROUND_HALT`, unfinished and not retryable, for the seat's own next
    call to continue.
    """
    before = seat.fetch_state()
    if game_gone(seat):
        return {
            "stopped_because": GAME_GONE,
            "passes": 0,
            "finished": True,
            "until": _until_of(until, until_step, whose_turn),
            "state": before,
            "recent_log": seat.recent_log(),
        }
    run = (
        resume_autopass(resume, before, until_step, whose_turn)
        if until == "step"
        else start_destination(resume, before, until)
    )
    switches = autopass_switches(
        resume,
        until,
        until_step,
        stop_on_stack=stop_on_stack,
        stop_when_attacked=stop_when_attacked,
        stop_when_you_can_attack=stop_when_you_can_attack,
    )
    run.update(switches)
    stop_on_stack, stop_when_attacked, stop_when_you_can_attack = switches.values()
    passes = 0

    def answer(
        state: dict[str, Any],
        reason: str,
        finished: bool = True,
        *,
        arm_eligible: bool = True,
        actions: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        result = {
            "stopped_because": reason,
            "passes": passes,
            "finished": finished,
            "until": _until_of(until, until_step, whose_turn),
            "state": state,
        }
        if run.get("auto_passed"):
            # L1: every stack object this run passed over unasked, across
            # every call of it (the list rides in `resume`).
            result["auto_passed"] = list(run["auto_passed"])
        if run.get("auto_answered"):
            # Every forced decision this run answered for the seat, across
            # every call of it (rides in `resume` the same way).
            result["auto_answered"] = list(run["auto_answered"])
        if include_actions and actions is not None:
            # Already read for this very board (the L1 stack judgement) -
            # `_fill_answer_extras` leaves a present key alone.
            result["available_actions"] = actions
        if not arm_eligible:
            # S2 review finding 6: an ambiguous or refused attempt is not
            # this seat's moment even when the board still looks like one -
            # `_arming_moment` (`pass_until`'s own outer wrapper) reads the
            # state's content, which an unchanged-because-refused board
            # cannot tell apart from a genuine one; this flag is the
            # explicit signal for exactly those two cases. Popped there
            # before the answer ever reaches a caller.
            result["_arm_eligible"] = False
        if include_actions and include_extras and "available_actions" not in result:
            result["available_actions"] = available_actions(seat, state)
        if include_extras:
            result |= {
                # A run crosses windows this seat never looks at, so it is the
                # tool with the most to say about what happened while it was
                # not watching - and until this it said none of it, leaving
                # the seat to spend a second call on `game_log` to find out
                # what it had just passed through. See `Seat.recent_log`.
                "recent_log": seat.recent_log(),
            }
        if not finished:
            # A plain copy: `run` is JSON-safe by construction (see
            # `start_autopass`), and this is the token `resume_autopass`
            # takes straight back on the next call.
            result["resume"] = dict(run)
        if reason.startswith(_REACHED_STOP_PREFIX):
            # `pass_until`'s own arming wrapper needs this run's starting
            # stamp to build a `resume` of its own (S2 arming re-review
            # finding 1, `_wait_for_own_priority_at_destination`) when it
            # reached this destination without this seat holding priority
            # there yet - re-stamping from the board it is standing on
            # (`start_autopass`) would exempt this very occurrence as "the
            # step the run started in" and skip it entirely on retry. A
            # private key: never a real part of this answer's shape, and
            # `pass_until` pops it before anything reaches a caller.
            result["_reached_run"] = dict(run)
        return result

    def handed_back(
        state: dict[str, Any], reason: str, *, retryable: bool = True
    ) -> dict[str, Any]:
        result = answer(
            state,
            f"{reason}{_not_waiting_yet_note(passes)}",
            finished=False,
        )
        # Read by `pass_until`'s own bounded-wait wrapper: `retryable` says
        # whether this hand-back is worth automatically retrying inside that
        # wait. Waiting on the opponent is (the default); the
        # `MAX_PASSES_PER_CALL` cap below is not - retrying it would just
        # spend the whole wait re-hitting the same cap instead of letting
        # the caller look, which is the entire point of that cap.
        result["retryable"] = retryable
        return result

    def answered_forced(state: dict[str, Any]) -> bool:
        """Auto-answer a forced decision standing for this seat; True when
        the run should look at the board again rather than stop for it."""
        _state, entries = auto_answer_forced(seat, state)
        if entries:
            run["auto_answered"] = [*run.get("auto_answered", []), *entries]
        return answered_cleanly(entries)

    while True:
        state = seat.fetch_state()
        if game_gone(seat):
            return answer(state, GAME_GONE)
        standing = state.get("pending_decision")
        standing_kind = standing.get("kind") if standing is not None else None
        # A combat declaration the caller asked to be stopped at is a look at
        # combat, not only a question: it is answered (when forced) at that
        # stop below, never passed through here.
        combat_stop = until == "step" and (
            (standing_kind == "declare_attackers" and stop_when_you_can_attack)
            or (standing_kind == "declare_blockers" and stop_when_attacked)
        )
        if not combat_stop and answered_forced(state):
            continue
        # Condition 6 (the stack) is judged here rather than inside
        # `autopass_stop_reason`: it is the one stop that also asks what this
        # seat could do about it (L1).
        if until == "step":
            reason = autopass_stop_reason(
                state,
                run,
                seat.player,
                stop_on_stack=False,
                stop_when_attacked=stop_when_attacked,
                stop_when_you_can_attack=stop_when_you_can_attack,
            )
        else:
            # Read on every lap: a change counts from the next window.
            stops: dict[str, Any] = {"mine": [], "theirs": []}
            if until == "something":
                from . import seat_rules

                ticked = seat.stops()
                if not isinstance(ticked.get("stops"), dict):
                    return answer(
                        state,
                        f"your stops could not be read: {ticked.get('reason')}",
                        arm_eligible=False,
                    )
                stops = seat_rules.columns_from_settings(ticked)["stops"]
            reason = destination_stop_reason(state, run, seat.player, stops)
        if reason is not None:
            if combat_stop and decision_is_mine(standing, state, seat.player):
                fresh, entries = auto_answer_forced(seat, state)
                if entries:
                    run["auto_answered"] = [*run.get("auto_answered", []), *entries]
                if answered_cleanly(entries):
                    # Still the stop the caller asked for - only the
                    # declaration with one legal answer is already made.
                    who = "attacker" if standing_kind == "declare_attackers" else "blocker"
                    return answer(
                        fresh, f"{reason} - declared nobody for you: there is no legal {who}"
                    )
            return answer(state, reason)

        # L1: a new stack object only hands the board back when this seat
        # could do something about it. That is judged while this seat holds
        # priority over it - CR 117.3c gives the caster priority first, and
        # this seat's legal actions mean nothing before its own priority -
        # so an arrival seen earlier stays "new" (out of `known_stack_ids`)
        # until then. Its own objects stop the run straight away, as before.
        arrived = new_stack_objects(state, run) if stop_on_stack else []
        undecided: set[Any] = set()
        passing_over: list[str] = []
        if arrived:
            if any(_is_own(obj, state, seat.player) for obj in arrived):
                return answer(state, stack_stop_reason(arrived))
            if not holds_priority(state, seat.player) or state.get("pending_decision"):
                # A frozen game's `priority_holder` is stale (see the pending
                # branch below), so a pending decision defers the judgement too.
                undecided = {obj.get("id") for obj in arrived}
            else:
                view = available_actions(seat, state)
                if stack_stop_needs_you(arrived, view, state, seat.player):
                    return answer(state, stack_stop_reason(arrived), actions=view)
                passing_over = [auto_passed_entry(obj, state) for obj in arrived]

        run["known_stack_ids"] = [
            obj.get("id") for obj in (state.get("stack") or []) if obj.get("id") not in undecided
        ]
        forget_starting_occurrence(run, state)

        pending = state.get("pending_decision")
        pending_kind = pending.get("kind") if pending is not None else None
        if decision_is_mine(pending, state, seat.player) and pending_kind in (
            "declare_attackers",
            "declare_blockers",
        ):
            if background and _background_must_halt(state, seat.player):
                return handed_back(state, BACKGROUND_HALT, retryable=False)
            # `autopass_stop_reason` above already decided not to stop for
            # this pause - either it is not addressed to this seat's combat
            # toggles at all, or the seat asked not to stop for combat
            # (`stop_when_you_can_attack=False`/`stop_when_attacked=False`).
            # Either way the game is genuinely frozen (CR 508.1/CR 509.1's
            # turn-based action never finished, so `state["step"]` never
            # moved past it either - see `autopass_stop_reason`'s docstring)
            # until *somebody* answers, and "declare nobody" is always legal
            # ("if any"). `actions/attack`/`actions/declare-blockers` are the
            # aliases that already build the right `pairs` shape for this
            # decision (`app.py`'s `action_attack`/`action_declare_blockers`,
            # thin wrappers over the same paused-command tape `decide`
            # resumes) - used here rather than posting to `decide()` directly
            # with a hand-built answer, matching how a live client answers
            # these two kinds. This is progress this seat can make with
            # nobody's help, so the call carries on rather than handing back.
            if pending_kind == "declare_attackers":
                path = f"/api/games/{seat.game_id()}/actions/attack"
                body: dict[str, Any] = {"attackers": []}
            else:
                path = f"/api/games/{seat.game_id()}/actions/declare-blockers"
                body = {"player": seat.player, "blocks": []}

            def perform_declare(path: str = path, body: dict[str, Any] = body) -> Any:
                # Bound as defaults, not closed over directly: this closure
                # is called before either loop-local is ever reassigned, but
                # ruff's B023 cannot see that this loop always `continue`s or
                # `return`s before its next reassignment, so it flags the
                # bare closure as if the call could run late and see a
                # different `path`/`body` than the one built for it.
                return seat.call_json("POST", path, body)

            outcome, self_decision = _call_watching_for_self_decision(
                seat, perform_declare, ignore=pending
            )
            if self_decision is None and _paused(outcome):
                self_decision = outcome.get("pending_decision")
            if self_decision is not None:
                if answered_forced(seat.fetch_state()):
                    continue
                return answer(
                    seat.fetch_state(),
                    "declaring nobody raised a decision only you can answer: "
                    f"{self_decision.get('prompt')} - answer it with decide() now",
                )
            if _unknown_outcome(outcome):
                return answer(seat.fetch_state(), UNKNOWN_OUTCOME, arm_eligible=False)
            if _refused(outcome):
                return answer(
                    seat.fetch_state(),
                    f"declaring nobody was refused, so the run stopped: {outcome.get('reason')}",
                    arm_eligible=False,
                )
            # Answering a declaration is a turn-based action (CR 508.1, CR
            # 509.1), not a priority pass, so `passes` deliberately does not
            # count it - a caller reading `passes` is asking how many
            # priorities this run gave up, not how many turn-based actions it
            # answered on this seat's behalf.
            continue

        if pending is not None:
            # Any decision still outstanding, addressed to anyone - this seat's
            # own already stopped the run in `autopass_stop_reason`, except the
            # two combat kinds the branch above answers, so what reaches here
            # is somebody else's. Nothing this seat can do moves the game until
            # they answer, and `state["priority_holder"]` cannot be trusted
            # here: a paused command rolls the committed game back to before
            # the attempt (`commands.py`), so the value this state carries is
            # simply whoever held priority before the freeze - not "nobody has
            # priority", which is what a frozen game actually is.
            #
            # Passing on the strength of it is worse than useless. The pass
            # cannot complete (it crosses the same unanswered question), so it
            # pauses too - and `app.py`'s `_run_command` stores that second
            # pause over the first, discarding the question the other seat was
            # about to answer. A run that kept re-posting one is how a stored
            # pause slot got clobbered and an accepted answer went missing. So
            # this is a hand-back: the caller looks, and calls again once the
            # decision is answered.
            if pending_kind in ("declare_attackers", "declare_blockers"):
                frozen_on = f"{pending_kind} (CR 508.1, CR 509.1)"
            else:
                frozen_on = f"{pending_kind} decision (CR 608.2d)"
            return handed_back(
                state,
                f"the game is frozen on {pending.get('player')}'s own "
                f"{frozen_on} and only they can answer it",
            )

        if holds_priority(state, seat.player):
            # API-7, the load-bearing half: judged HERE, with the fresh
            # `state` this very lap already fetched, and BEFORE this seat's
            # priority is passed below - never after. Without this, a run
            # crossing several of this seat's own priority windows in one
            # call (exactly what `pass_until` is for) would check only its
            # own final stop, sailing straight through every armed play's
            # own window on the way there. Arming never fires anything
            # (API-7): an applying play, or a conflict, simply stops this
            # run right here, `finished: true`, so the seat reads the play
            # off `scripts.applicable` (marked `armed: true` there) and
            # sends it itself as its own next committing call.
            if arm:
                from .playscripts import arming as playscript_arming

                try:
                    judged = playscript_arming.arm(
                        seat,
                        corpora,
                        arm=arm,
                        arm_reasoning=arm_reasoning,
                        opposing_archetype=opposing_archetype,
                        inputs=inputs,
                    )
                except Exception as exc:  # noqa: BLE001 - see wait_and_arm's own guard
                    # Arming must never cost this run its own board - the
                    # same discipline `wait_and_arm`/`pass_until`'s own
                    # outer arm call already applies.
                    logger.exception(
                        "arming raised for %s while judging %r inside pass_until",
                        seat.uid,
                        arm,
                    )
                    crashed = answer(
                        state,
                        f"arming raised while judging inside pass_until: "
                        f"{type(exc).__name__}: {exc}",
                    )
                    crashed["armed_error"] = f"arming raised {type(exc).__name__}: {exc}"
                    return crashed
                if isinstance(judged, dict):
                    conflict = judged.get("armed_conflict")
                    applying = judged.get("applying") or []
                    if conflict or applying:
                        state["armed_applying"] = applying
                        if conflict:
                            stopped = answer(
                                state,
                                "two or more armed plays apply at once ("
                                + ", ".join(conflict)
                                + ") - pick one yourself",
                            )
                            stopped["armed_conflict"] = conflict
                        else:
                            stopped = answer(
                                state,
                                f"an armed play now applies: {applying[0]} - see "
                                "scripts.applicable for the ready call",
                            )
                            stopped["armed_applying"] = applying
                        if judged.get("armed_unregistered"):
                            stopped["armed_unregistered"] = judged["armed_unregistered"]
                        if judged.get("armed_facts_unavailable"):
                            stopped["armed_facts_unavailable"] = judged["armed_facts_unavailable"]
                        return stopped
            if passes >= MAX_PASSES_PER_CALL:
                return handed_back(
                    state,
                    f"this one call has already passed {MAX_PASSES_PER_CALL} priorities "
                    "without ever having to wait, which is more than any real stretch "
                    "of a turn needs - handing the board back so you can look at it",
                    retryable=False,
                )

            if background and _background_must_halt(state, seat.player):
                return handed_back(state, BACKGROUND_HALT, retryable=False)
            if halt_on_choice and stack_stop_needs_you(
                [], available_actions(seat, state), state, seat.player
            ):
                return handed_back(state, BACKGROUND_HALT_CHOICE, retryable=False)

            def perform_pass() -> Any:
                body: dict[str, Any] = {"player": seat.player}
                if reasoning:
                    body["reasoning"] = reasoning
                return seat.call_json(
                    "POST", f"/api/games/{seat.game_id()}/actions/pass-priority", body
                )

            # Same shape as `run_action`'s auto-pass: releasing priority runs
            # `put_triggers_on_stack` (CR 603.3) and can raise a decision only
            # this seat can ever answer, which this seat's own single in-flight
            # call could never get to. Hand it back rather than sit behind it.
            outcome, self_decision = _call_watching_for_self_decision(seat, perform_pass)
            if self_decision is None and _paused(outcome):
                # Unlike `_call_watching_for_self_decision`'s own polling
                # (which only ever hands back a decision addressed to this
                # seat - see its docstring), `perform_pass`'s own response
                # carries whatever `pending_decision` the pause landed on,
                # addressed to whoever it names - not necessarily this seat.
                # A pass on the *opponent's* turn is exactly what can cross
                # into their own `declare_attackers` (CR 508.1): this seat's
                # priority round still runs on their turn, and the second
                # pass of that round is what triggers the turn-based action,
                # whichever seat happens to make it.
                self_decision = outcome.get("pending_decision")
            if self_decision is not None and self_decision.get("kind") in (
                "declare_attackers",
                "declare_blockers",
            ):
                if decision_is_mine(self_decision, state, seat.player):
                    # This very pass is what crossed into CR 508.1/CR 509.1's
                    # turn-based action, addressed to this seat itself - not
                    # a decision this seat necessarily has to break out of
                    # the run to answer through `decide()`. Looping back lets
                    # the top of the loop see it fresh: `autopass_stop_reason`
                    # decides whether to stop for it (the same as if it had
                    # been there before this pass was even attempted), and
                    # the branch above answers it with "nobody" when it does
                    # not. Deliberately not counted in `passes` either way -
                    # the pass itself never committed (the paused command's
                    # mutated copy was discarded, same as any other pause),
                    # so nothing here actually released priority yet.
                    continue
                # Addressed to the *other* seat (the case the comment above
                # explains): this seat cannot answer it and spinning on more
                # passes would just cross the exact same wall every time.
                return handed_back(
                    seat.fetch_state(),
                    f"passing crossed {self_decision.get('player')}'s own "
                    f"{self_decision.get('kind')} (CR 508.1, CR 509.1), which only "
                    "they can answer",
                )
            if self_decision is not None and not decision_is_mine(
                self_decision, state, seat.player
            ):
                # A retryable hand-back: the run waits for them, as it does on their priority.
                return handed_back(
                    seat.fetch_state(),
                    f"passing raised {self_decision.get('player')}'s own "
                    f"{self_decision.get('kind')} decision (CR 608.2d), which only they can "
                    "answer",
                )
            if self_decision is not None:
                if answered_forced(seat.fetch_state()):
                    continue
                return answer(
                    seat.fetch_state(),
                    "passing priority raised a decision only you can answer: "
                    f"{self_decision.get('prompt')} - answer it with decide() now",
                )
            if _unknown_outcome(outcome):
                return answer(seat.fetch_state(), UNKNOWN_OUTCOME, arm_eligible=False)
            if _refused(outcome):
                return answer(
                    seat.fetch_state(),
                    f"a pass was refused, so the run stopped: {outcome.get('reason')}",
                    arm_eligible=False,
                )
            passes += 1
            if passing_over:
                run["auto_passed"] = [*run.get("auto_passed", []), *passing_over]
            continue

        return handed_back(
            state,
            "you do not hold priority right now, so there is nothing here to pass",
        )
