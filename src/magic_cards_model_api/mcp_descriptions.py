"""The agent-facing text the seat MCP server serves: one description per tool,
plus the server instructions shared by all of them.

Claude Code truncates every MCP tool description and the server instructions
at `CLAUDE_CODE_MAX_MCP_DESCRIPTION_LENGTH` characters, so a tool served its
whole Python docstring loses everything past the cut. These are written for
the model reading them, each within `DESCRIPTION_CAP`; the docstrings in
`mcp.py` stay the developer documentation. Guidance shared by many tools is
stated once, in `SERVER_INSTRUCTIONS`, which the client loads into the system
prompt.
"""

from __future__ import annotations

DESCRIPTION_CAP = 4096

_SPECIAL_HOLD = (
    "HOLDS PRIORITY BY DEFAULT (a special action, CR 116.3; see instructions): "
    "pass `hold_priority=false` only to hand priority over."
)

_THEN_PASS = "`then_pass=true`: pass once afterwards (see instructions)."

SERVER_INSTRUCTIONS = """\
You are one seat in a Magic: The Gathering game run by a faithful rules engine. These rules \
apply to every tool.

Identity: pass your secret seat uid as `player_uid` on every call. You see everything public \
plus your own hidden cards; the opponent's hand and every library stay hidden.

`reasoning`: why you are doing this, in your own words. Required on every action tool for an \
agent seat (a missing one is refused with a 422 naming the field).

One call, one action: every action tool performs the action, waits for your next decision if it \
gave up priority, and returns in one answer: the outcome, `state` (the board it left behind), \
`available_actions` (the engine's own legal list; its `not_now` lists casts blocked only by \
timing or a prohibition, each with the reason - never legal now), `recent_log` \
(new since your last answer) and `wake_reason`. Answers are short text lines; log entries and card \
texts come once, `battlefield_state` repeats them. Do not call it or game_log after an action.

So act on the answer you hold. Call wait_for_priority or pass_until only when `wake_reason` says \
"nothing new yet", or to skip ahead; they and run_script wait up to `max_seconds` (max 25, \
re-issued by the server while quiet). Never Bash sleep between calls.

Decisions: a decision pending for you arrives shaped `input_required` (result_type \
"input_required"). Answer it with `decide`, pasting `pending_decision.answer_with`. A client \
retry of that call never re-runs the tool; the retry returns the decision as ordinary text - \
answer it with decide the same way. Decisions with exactly one legal answer (no legal attacker \
or blocker, a single legal target, a yes-branch that is illegal, one trigger to order, one mode) \
are answered by the server with reasoning "auto-answered by the seat harness ..." (recorded in \
the game log) and listed in the answer's `auto_answered` field; you only ever see decisions with \
a real choice.

Priority after an action (`hold_priority`):
- Release by default: cast, activate (non-mana), equip, level_up, reconfigure, \
declare_attackers/blockers. \
They use the stack; releasing is how they resolve. Set `hold_priority=true` to act again or \
respond to your own spell first (CR 117.3c: you keep priority after casting; the flag only \
decides whether the harness auto-passes for you).
- These hold priority by default: play_land, suspend, plot, foretell, turn_face_up, \
bring_companion, unlock_door (special actions: CR 116.3 gives you priority afterward, CR 116.1 \
they do not use the stack) and cycle (an activated ability, CR 117.3c). Releasing after these \
throws away the rest of your main phase.
- activate ALWAYS holds after a mana ability (CR 605.3b), whatever `hold_priority` says.
- decide never passes; whoever the engine gives priority to keeps it.
- `then_pass` (cast, activate, decide, play_land; default false): after the action succeeds, if \
you still hold priority and nothing is pending for you, it passes priority once exactly as \
`pass` would and returns the pass's answer, with the action's outcome under `first`. Use it when \
your next call would have been a bare pass (letting your own spell or trigger resolve).

`baton` (only where a tool lists it): the token pass_baton gave you; acting tools without it \
are refused (BATON_*). Reads need none.

Common parameters: ids are comma-separated strings. `mana_sources`: source ids to tap; empty \
lets the engine's automatic payment tap only what the cost needs from your untapped sources. \
`dry_run`: true asks "could I?" without changing anything (never blocks).

CR 723 control (e.g. Emrakul, the Promised End): while `deciding_for` in the state names a \
player, their priority and pending decisions are yours - act for them with your own uid, even \
though `priority_holder` and `pending_decision.player` still name them. While \
`decisions_made_by` on your own player block names somebody else, nothing is yours but conceding.

Refusals come back in the engine's own words: read the reason, fix the call, retry. When \
something looks wrong, report_problem and play on.
"""

BATON_DESCRIPTION = (
    "Pass this token as `baton` on every acting call for this seat. `state: next` means it "
    "goes live when the current holder's priority window closes - await_baton until then. "
    "Refusals: BATON_NOT_YET, BATON_SPENT, BATON_STALE, BATON_REQUIRED, BATON_BUSY; "
    "battlefield_state, game_log and list_scripts need none."
)

TOOL_DESCRIPTIONS: dict[str, str] = {
    "pass_baton": """\
Orchestrator only; never acts in the game. Mints a `baton` for seat `player_uid`: `state: live` \
when the seat has none, else `state: next`, made live by the server when the current holder's \
call that gives priority away returns (an earlier unpromoted next dies). Never revokes, never \
blocks. Answers `live_holder_since`, `last_commit`, `in_flight`. `revoke` (recovery only): live \
at once; an in-flight wait is interrupted (BATON_REVOKED), an acting call finishes first \
(`revoke`: `applied` or `queued_behind:<tool>`).""",
    "await_baton": """\
Future agent's wait; never acts. Blocks until `baton` goes live, then answers `{live: true, \
last_commit, pending_decision, board}` (board: compact battlefield_state) - you are current: \
revalidate the plan and act with this baton. Else `{live: false, state}`: `next` after \
`max_seconds` (max 600; call again), `spent`/`stale` at once (end your run).""",
    "wait_for_priority": """\
Check whether it is your moment to act, then hand you the board. Wakes when: a decision is \
waiting for you (answer with decide; arrives input_required); you have priority (act, or pass); \
the game is over; a step nobody gets priority in (untap, cleanup) while you are active player \
(nothing asked; it ends on its own); the pregame is waiting on you (your CR 103.5 mulligan or CR \
103.6 opening-hand actions). Waiting on another seat's pregame declaration is not a wake. Under \
CR 723 control it wakes you for the controlled player too.

Action tools already wait; use this when you have done nothing yet, or after `nothing new yet`.

`max_seconds` (default in the schema): use this instead of Bash sleep. 0 checks once. \
Positive (max 25): \
keeps checking that long, re-issued by the server while nothing is new for about two minutes; \
then `wake_reason` says `nothing new yet - call again to check` - a quiet stretch, not a \
failure: call again the same way. `the game is gone: ...`: stop calling tools for it. `the wait \
was interrupted`: the call was cancelled.

Only an advisor gets `available_actions` here; a seat's list rides its actions.

`arm`, `arm_reasoning`, `opposing_archetype`, `inputs`: as for pass_until's `arm`, judged on a \
real wake; arming never runs anything - send the returned `call` yourself.

`wake_to_draft` (advisor only, default false): also wake when the board changes before your \
human has priority and no draft is staged - the cue to stage_advice. A staged draft shows in \
every answer as `draft`: `{"status": "held"}`, `{"status": "posted", "log_seq": ...}`, or \
`{"status": "stale", "failed": "window"|"board"|"legality"}` (dropped; draft another).""",
    "battlefield_state": """\
The game as you may see it: your hand, both public boards, life, mana, turn, priority, combat; \
the opponent's hand and libraries are sizes only. Resends every visible card text and the last \
log entries.

`sections`: comma-separated keys to keep: `battlefield`, `hands`, `graveyards`, `exile` (with \
`exile_pile`), `command`, `stack`, `combat`, `players`, `play_permissions`, `pregame`, \
`pending_decision`, \
`recent_log`, `known_cards`, `library_contents`, `sideboard_contents`. Empty = all but the last \
two, which are yours only, sorted by name, never in order. `known_cards`: hidden cards you \
have been shown. An `only:` line marks a narrowed answer: an absent section is not an empty zone.

`side`: `both` (default), `mine` or `opponent`; yours is marked `(you)` (`focus.you` in a JSON \
answer). It does not narrow `combat`, `pregame`, `pending_decision` or `recent_log`.

`pending_decision`: the question for `decide`. `moved_label`/`kept_label` are authoritative; on \
`choose_cards`, `exact` says whether it is exactly `amount` (CR 701.23d) or up to (CR 701.23b); \
`card_labels` names each card, `default_cards` is what silence takes.""",
    "cast": """\
Cast a spell. `card`: name or id. `targets`: comma-separated card ids, player names or stack \
ability ids - the spell's targets (CR 601.2c), never cost payments. `modes`: comma-separated. \
`x_value`: X. `spell_face`: a split or adventurer card (CR 715) has one `cast` row per face in \
`available_actions`; send that row's string (empty = front half). An Adventure goes to exile, \
castable from there later.

`keyword`: the permission or alternative cost (CR 118.9) you cast by; read it from the card's \
`cast_options` in battlefield_state, never guess. E.g. "Flashback", "Plot" or "Foretell" (on a \
later turn), "Evoke", \
"Dash", "Warp", "Sneak" (your declare blockers step only; name the attacker to return in \
`choosing`). A permission in `play_permissions` needs none. A cascade or suspend free cast is \
accepted through `decide`, never cast later.

Costs that name objects (comma-separated ids):
- `choosing`: what an alternative cost needs (Solitude's evoke, "Exile a white card from your \
hand": that card).
- `alternative_cost`: a keywordless one - send the option's `alternative_cost` string; \
`choosing` feeds it. Only one alternative cost.
- `sacrificing`, `discarding`, `exiling`, `tapping`: for a printed additional cost, paid on \
top of mana.
- `optional_costs`: as the cast row's `optional_costs` spells them: "Kicker", "Kicker:{W}", \
"Multikicker:2", "Gift:<opponent>", "Bargain:<id>" (likewise Blight, Reveal, Escalate), \
"Entwine" (list every mode in `modes`), "Harmonize:<creature id>" (with keyword="Harmonize"), \
"Collect evidence", "Pay life". `understood: false` cannot be paid.
- `delve`: graveyard ids, one per generic mana. `convoke`: untapped creatures; a bare id pays \
generic, `<id>:W` a coloured symbol. `improvise`: untapped artifacts, one generic each.

Releases priority and waits unless `hold_priority=true`. """
    + _THEN_PASS,
    "suspend": """\
Suspend a card from your hand (CR 116.2f, CR 702.62a): pay its suspend cost and exile it with \
its time counters. `card`: name or id in your hand. `x_value`: Suspend X's X (required). One \
counter comes off in each of your upkeeps; when the last one does, you may cast it without \
paying its mana cost - that offer arrives as a decision, and accepting it in decide casts it \
at once.

"""
    + _SPECIAL_HOLD,
    "plot": """\
Plot a card from your hand (CR 116.2k, CR 702.170b): pay its plot cost and exile it. `card`: \
name or id in your hand. On any later turn cast it from exile without paying its mana cost: \
`cast(card=..., keyword="Plot")`.

"""
    + _SPECIAL_HOLD,
    "foretell": """\
Foretell a card (CR 116.2h, CR 702.143b): pay {2} and exile it from your hand face down \
(opponents see only a face-down card). `card`: name or id in your hand. On any later turn cast \
it from exile for its foretell cost: `cast(card=..., keyword="Foretell")`.

"""
    + _SPECIAL_HOLD,
    "cycle": """\
Cycle a card from your hand (CR 702.29a): pay its cycling cost, discard it, draw a card \
(typecycling: search for that type). `card`: name or id. `ability_index`: which cycling \
ability, almost always 0. `sacrificing`: land ids for a sacrifice cycling cost, from the card's \
`special_actions.cycling[].sacrifice`.

Only for an actual cycling ability: a card discarding itself as another ability's cost (Waker of \
Waves, Boseiju's Channel) is `activate`, as is a "has no cycling ability number N" refusal. \
Cycling uses the stack.

HOLDS PRIORITY BY DEFAULT: not a special action but an activated ability, and CR 117.3c keeps \
priority with you. Pass `hold_priority=false` to release; the draw resolves only then.""",
    "play_land": """\
Play a land from your hand (your one per turn, unless an effect allows more). `card`: name or id.

HOLDS PRIORITY BY DEFAULT: a land play is a special action (CR 116.2a, CR 116.3). Releasing \
throws away the rest of your main phase - including the spell the land just paid for. Pass \
`hold_priority=false` only to hand priority over. """
    + _THEN_PASS,
    "activate": """\
Activate one ability of a card you control: a permanent's ability, or one that works from \
another zone because its cost or effect says so (CR 113.6j: Waker of Waves' `{1}{U}, Discard \
this card`, Boseiju's Channel, from hand). Use `cycle` only for an actual cycling ability; equip, \
level_up and reconfigure have their own tools.

`card_id`, `ability_index`: the number from that card's `abilities` list in the same state view \
you act on (0-based). On the battlefield, intrinsic mana abilities come after printed ones; in \
hand, graveyard or exile the list holds only abilities that function there, renumbered from 0 - \
never carry a number across zones.

`targets`: comma-separated ids. `modes`: a modal ability's mode numbers, else asked. \
`color`: W, U, B, R, G or C when the ability chooses a color of \
mana (Birds of Paradise); for N mana in any combination, one per mana (`U,R,R`). \
`sacrificing`/`discarding`/`exiling`: ids for the cost's object-naming part (CR 118.3), as many \
as it asks; `exiling` also covers graveyard costs (Scrapheap Scrounger). `x_value`: X in the \
cost (CR 107.3a, Fiend Artisan); omitted when needed is refused, never taken as 0.

A MANA ability ALWAYS HOLDS PRIORITY, even with `hold_priority=false`: it does not use the stack \
(CR 605.3b), and a pass could end the step (CR 500.2) and empty the mana it made (CR 500.5). \
Spend it, or `pass` deliberately to discard it. Any other ability goes on the stack: it releases \
priority and waits, unless `hold_priority=true`. """
    + _THEN_PASS,
    "equip": """\
Attach an Equipment you control to a creature you control, paying its equip cost (CR 702.6a; \
sorcery timing, CR 307.5). `card_id`: the Equipment; `target`: the creature's id. Legal equips \
are `available_actions` rows of kind `equip` (cost, candidates); equip has no `abilities` index \
for `activate`. It uses the stack: releases priority and waits unless \
`hold_priority=true`; the Equipment attaches when it resolves.""",
    "level_up": """\
Put a level counter on a leveler you control, paying its level up cost (CR 702.87a; sorcery \
timing, CR 307.5). `card_id`: the leveler. Legal level ups are `available_actions` rows of kind \
`level_up` (cost); level up has no `abilities` index for `activate`. It uses the stack: releases \
priority and waits unless `hold_priority=true`; the counter goes on when it resolves.""",
    "reconfigure": """\
An Equipment's reconfigure (CR 702.151a; sorcery timing, CR 307.5). `card_id`: the Equipment. \
With `target` (another creature you control), attach it; with `target` empty, unattach it (only \
while attached). Legal ones are `available_actions` rows of kind `reconfigure`: the attach row \
has target candidates, the unattach row `unattach: true`; no `abilities` index for `activate`. \
It uses the stack: releases priority and waits unless `hold_priority=true`.""",
    "turn_face_up": """\
Turn a face-down permanent you control (morph, megamorph, disguise or manifested) face up, \
paying the cost that reveals (CR 702.37e, CR 701.40b-d). `card_id`: the permanent's own id (from \
your board, even face down). `procedure`: only for a manifested permanent that also has morph or \
disguise, choosing which procedure (CR 701.40c-d); else empty.

"""
    + _SPECIAL_HOLD,
    "bring_companion": """\
Pay {3} to put your companion from outside the game into your hand (CR 116.2g): once per game, \
in your own main phase, with the stack empty. Names no card - the companion was chosen at deck \
load.

"""
    + _SPECIAL_HOLD,
    "unlock_door": """\
Unlock a locked half ("door") of a Room you control by paying that door's mana cost (CR 709.5e). \
`card_id`: the Room's id; `door`: the door's printed name (e.g. "Ritual Chamber"). Only in your \
own main phase with an empty stack.

"""
    + _SPECIAL_HOLD,
    "declare_attackers": """\
Declare all attackers at once, in your declare attackers step. `attackers`: JSON list `[{"card": \
"<attacker id>", "defender": "<player name or planeswalker id>"}]`. Releases priority and waits, \
unless `hold_priority=true`.""",
    "declare_blockers": """\
Declare all your blocks at once, in the declare blockers step. `blocks`: JSON list `[{"blocker": \
"<your creature id>", "blocked": "<attacker id>"}]`. Releases priority and waits, unless \
`hold_priority=true`.""",
    "decide": """\
Answer your pending decision. Send `pending_decision.answer_with` (it carries `generation`), \
filling the <placeholder> (parameter `answer_field`). By `kind`:

- `choose_cards` (discard, reveal, every library search): `card_ids` from `cards`. `exact` \
true = exactly `amount` ids (CR 701.23d); false = 0 to `amount` (CR 701.23b, CR 107.1c), the \
empty answer is a real answer. A search is one pick, not a walk (CR 701.23a): `cards` holds \
every legal candidate. `source` names the card asking, so what you may find (Wooded Foothills \
finds Breeding Pool): choose the best by `card_labels` (same order as `cards`) and \
`card_details`; your library is stripped from state (CR 400.2). `default_cards` is what silence \
takes.
- `choose_targets`: `targets` from `pending_decision.targets`, up to `target_maximum`; empty = \
none.
- `may`, `pay_life`, `pay_energy`, `pay_mana`: `accept`; `affirmative_is_legal` false = yes is \
refused. `pay_mana` with accept takes `mana_sources` from the decision's. `default_may` is what \
silence costs.
- `pay_energy_amount`: `energy_amount`; `pay_life_amount`: `life_amount`; `choose_an_amount`: \
`amount`. 0 to `pending_decision.amount`; 0 declines.
- `choose_a_quality`: `choice` = a color letter from `options` (empty `options`: a card name or \
creature type). `choose_a_mode`: `choice` = the exact mode text.
- `scry` and `surveil` (any look-then-split): `moved` = the `cards` you opt into; `top_order` \
(ids, topmost first) orders what goes on top. `pending_decision.exact` true = exactly \
`pending_decision.amount`, false = 0 to `pending_decision.amount`. `moved_label` (chosen) and \
`kept_label` (rest) are authoritative on where each half goes; the kind is not (Devourer of \
Destiny arrives as `scry`; the rest are exiled). Only when both labels are absent or empty: \
scry puts chosen on the bottom (CR 701.22a), surveil in the graveyard (CR 701.25a), the rest on \
top.
- `opening_hand_action`: `accept`. `put_on_top_or_bottom`: `top`. \
`put_into_hand_or_graveyard`: `to_hand`. `choose_pile`: `pile_one` (`cards` is pile one).
- `choose_players`: `usernames` from `players`, empty declines; answer its twin `choose_cards` \
too.
- `order_triggers`: `order` = every id in `cards` once, bottom of the stack first (last listed \
resolves first).
- `assign_combat_damage`: `damage` = JSON list of {"target", "amount"} summing to `amount`: \
blockers `cards[1:]` (`cards[0]` attacks), with trample also a player or planeswalker in \
`targets`, once every blocker has `lethal_damage`.
- `mulligan`, `declare_attackers`, `declare_blockers`: answerable here too.

A replaced question refuses `generation`: re-read. DECIDE NEVER PASSES PRIORITY unless \
`then_pass=true`; `held_priority` true = your move.""",
    "pass": """\
Pass priority once: "I am done for now" (CR 117.3d). Use it only when you hold priority once \
with your next action already decided - e.g. in response to something. For any stretch of \
windows you will not act in use `pass_until`: repeated single passes cost a round trip and an \
agent turn each. Under CR 723 control this passes for the player you control.

`outcome`: "resolve_top" (both passed with a non-empty stack: its top resolved, priority goes \
round again), "end_step" (both passed on an empty stack: the step ended and the next began; \
`settled_through` lists steps crossed that give no priority), or "passed" (the other seat \
decides now). No `hold_priority`; a refusal returns at once.""",
    "pass_until": """\
Keep passing priority until something worth a look (DSL-first: see `arm`).

Give one of:
- `until="something"` (default for nothing to do): a stop (`set_stops`), a new stack object, \
attack or decision; a new turn of yours with no stop ticked. `"my_turn"` (ignores stops), \
`"end_of_turn"`, `"stack_empty"` also end on those others.
- `step`: upkeep, draw, precombat_main, beginning_of_combat, declare_attackers, \
declare_blockers, first_strike_damage, combat_damage, end_of_combat, postcombat_main, end_step \
(NEXT occurrence if you are in it). `whose_turn`: "mine" (default), "opponent", "any".

`finished: true`: a stop, named in `stopped_because`. \
`finished: false`: the opponent holds priority or must answer; send `resume` back verbatim to \
go on (a fresh run fires no stop in its starting step). The run then continues in the \
background through their turn, halting before any pass on yours and \
before the pass that would end theirs, so `declare_plan(for_turn="next")` meanwhile; \
`background` says what it did. Other acting tools stop it; battlefield_state, game_log, \
set_stops, list_scripts and report_problem (and declare_plan) do not.

`max_seconds` (default in the schema): how long to keep retrying (max 25; 0 returns at once).

`stop_on_stack` (default true) stops for an opponent's spell or trigger you can respond to; the \
rest is in `auto_passed`, read it. `stop_on_stack=false` only when you will respond to nothing. \
In a `step` run, both off by default: without `stop_when_attacked=true` you block nothing and take \
the whole attack (CR 509.1); without `stop_when_you_can_attack=true` you attack with nothing \
that turn (CR 508.1): "I am not attacking this turn".

Holding mana up represents a trick: pass by hand where that matters. `reasoning` is said once, \
for every pass. `arm`: script ids \
by priority, judged before each pass; one that applies stops the run with its `call` for you to \
send (two = `armed_conflict`). Needs `arm_reasoning`; `opposing_archetype`/`inputs` as for \
run_script.""",
    "set_stops": """\
Your stops: the steps `pass_until(until="something")` ends at, kept for the whole game. `stops` \
maps a step (as for `pass_until`'s `step`) to "mine", "theirs" or "both" and replaces the whole \
set (keep your main phases); a step left out is off, {} is none. Leave `stops` out to read them. \
A run already going follows the change from its next window.""",
    "run_script": """\
Run a play script: its moves in order, then the one `next` script that applies. DSL-first: \
script a multi-step or repetitive sequence (a mana loop: a `repeat` move) instead of chaining \
manual calls.

Give one of `script` (id) or `body` (inline play document, staged and run; `errors` = nothing \
ran). It waits for the script's `when`, checks conditions, makes each move as played by hand, \
answers decisions from its `answers` and passes only over its own objects until they resolve - \
never beyond its last move unless that move is `pass`.

`reasoning` required. `opposing_archetype` (`*` if unknown) and `inputs` (facts the board \
cannot show, by name) decide which scripts apply. `wait=false`: do not wait for `when`. \
`max_seconds` caps the call (max 25).

Answer: `script_exit` and a narrowed `board`. `exit`: `chain_complete`, `not_applicable` \
(`failing_condition`), `needs_input`, `invalid_input`, `unforeseen`, `interrupted`, \
`ambiguous`, `refused`, `stale`, `unknown_outcome`, `needs_plan` (declare_plan first), \
`already_ran` or `advised`; `moves_done`/`moves_total`. `exit` null = time ran out: send \
`script_exit.resume` back as `resume`.""",
    "stage_script": """\
Stage an inline play document as an ad-hoc script for this game, without running it - for a \
multi-step or repetitive sequence you face now (a mana loop: a `repeat` move). DSL-first: script \
such sequences instead of chaining manual calls. Staging never runs anything.

`body`: one play document in the registered-script format; its `id` is replaced with a fresh \
one. `reasoning`: why you are scripting this (recorded for the post-game review). Answer `{"id": \
..., "warnings": [...]}`: pass `id` as run_script's `script`; `warnings` are conflicts with your \
other scripts, never a refusal. A schema or lint refusal returns `{"errors": [...]}`. \
`run_script(body=...)` stages and runs in one call.""",
    "list_scripts": """\
Your play scripts, highest priority first, judged against the board now; nothing runs. \
DSL-first: check here before chaining manual calls for a multi-step or repetitive sequence (or \
stage_script one for this board).

Each says whether it `applies`; if not, `failing_condition`: the `list` that stopped it \
(`priority` = disabled, `opposing_archetypes`, `when`, `true`, `false`, or `hypothetical` = \
needs engine facts this listing could not fetch, `seen` says why), its `index`, and what it \
`seen`. `needs_input` names a required input you did not supply. `conflicts`: scripts that could \
both apply at one decision point. `runtime_conflict` true = more than one applies now \
(`applicable` names them). `opposing_archetype` and `inputs` mean what they mean for \
run_script.""",
    "mulligan": """\
Declare your mulligan (CR 103.5) before the game starts; `battlefield_state`'s `pregame` says \
who is still owed. `take=true` mulligans (shuffle back, draw seven); `take=false` keeps. Keeping \
bottoms one card per mulligan taken (`pregame.cards_to_bottom`): `bottom` = that many ids from \
your hand; empty lets the back of your hand go.

HTTP 409 with `overruled`: a backstop already declared for you and yours was NOT applied. \
Retrying cannot help - you hold the dealt hand; say so with report_problem and play on.""",
    "opening_hand_action": """\
Take an opening-hand action (CR 103.6), or finish. `pregame.opening_hand_options` lists yours \
(Leyline of the Void onto the battlefield, Gemstone Caverns' reveal); \
`pregame.opening_hand_actor` says whose turn it is. `card`: one id from that list. Call with no \
`card` when done - that passes to the next seat, and the last seat finishing starts turn 1.

HTTP 409 with `overruled`: a backstop already declined for you and the action was NOT taken (the \
card stays in hand). Retrying cannot reopen it; report it and play on.
409 `repeated`: nothing moved since it was refused; never resend, follow `detail`.""",
    "declare_plan": """\
Declare how you read your turn. Required: an agent seat's first mutating action of its own turn \
is refused (422, naming `plan`) until this is called for that turn.

Pass first, plan second: never compose a plan while you hold priority with nothing to do - \
nothing moves while you hold it. Default to `for_turn="next"` during your opponent's turn once \
you do not hold priority (e.g. while pass_until runs in the background).

One short sentence each:
- `board_read`: what matters that the engine's compact board (free when blank) would not show.
- `my_role`: your role in the matchup; required on your first declaration only, blank carries \
the last forward.
- `plan`: what you intend this turn, and why.
- `expecting`/`because`/`confidence` ("low"/"medium"/"high", default "medium"): what you expect \
the opponent to do and the read behind it - always worth writing fresh.

`reuse_previous=true` plus one line in `still_because` copies your last plan and prediction \
forward when nothing changed. `for_turn`: "current" (default) or "next"; "next" while your own \
turn is under way is refused (409, `own_turn_in_progress`). `plan` and `expecting`/`because` are \
required unless reused.""",
    "stage_advice": """\
Advisor only (refused for a seat): capture your next committing call (`cast`, `activate`, \
...) as a draft for the window (`step`, `whose_turn`) instead of posting it now, so it \
is ready the instant your human gets priority there. `step`/`whose_turn` as for pass_until (the \
step your human is in means its NEXT occurrence). It is probed like a proposal and held; answers \
carry `draft` (see wait_for_priority) until it posts itself or goes stale. Staging again \
replaces it - one draft at a time.""",
    "report_problem": """\
Log a problem the moment something looks wrong, then carry on (also write it to your \
problems.md). `text`: what you did, what the rules say should have happened, and what happened \
instead. `category`:
- `engine` (default): a rules/engine/api bug.
- `dsl`: a play the play-script DSL could not express - name the missing condition or move kind. \
Already covered: `declare_attackers`, `declare_blockers` and a bare `pass` as moves; \
`top_order`/`position`/`targets`, a standalone `pending_decision` answer, `compare` and `all_of` \
as conditions.
- `ux`: friction with these MCP tools (overcomplicated calls, confusing answers, mergeable steps).
Anything else is refused.""",
    "game_log": """\
The full action log: everything both players did or tried, allowed and refused, newest last, \
each with its board snapshot (your view). Usually unnecessary: every board-carrying answer has a \
`recent_log`. Use it for a line `N earlier: game_log since=X limit=M` there (that call answers \
the entries you were not shown, then those you were; in a JSON answer: `omitted` above zero), \
to go further back, or for an entry's full snapshot. `limit`: keep the last N (default 40). \
`since`: a `seq` you have (the number after `#`, or `last_seq`) - returns only newer entries.""",
}
