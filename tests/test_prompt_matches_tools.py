"""The prose a seat obeys as instructions - the seat and buddy briefs and the MCP server's own
`SERVER_INSTRUCTIONS` - names MCP tools and their parameters. This ties those names to
`contract/tools.json` (`scripts/export_tools.py`'s static read of the real `@server.tool()`
registrations in `src/magic_cards_model_api/mcp.py`), so renaming a tool or a parameter cannot
silently tell an agent something false.

Three syntactic shapes carry a tool or parameter reference, and this test extracts exactly
those, nothing looser - a bare-word scan over every backtick span is not used because prose
backticks plenty that is not a tool surface at all (`wake_reason` and `finished` are fields on a
tool's *answer*, not a parameter of the call):

1. A call example, `cast(player_uid=..., card=..., hold_priority=True)` - names a tool by the
   text before `(` and every `keyword=` inside the parens by name.
2. A backticked `name=value` fragment on its own - `` `step="upkeep"` `` - names a parameter the
   same way, with no enclosing call.
3. A backticked token in a brief's `## The loop` section, which has to be a real tool or a real
   parameter of *some* tool, unless it is on `NON_TOOL_VOCABULARY`.

Every extraction here is also asserted non-empty by the test that reads it. A prose guard that
silently matches nothing is worse than no guard at all.

Expect this to fail the first time a tool or a parameter it names actually drifts from
`contract/tools.json` - fix the prose, not this parsing.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from magic_cards_model_api.mcp_descriptions import SERVER_INSTRUCTIONS, TOOL_DESCRIPTIONS

REPO_ROOT = Path(__file__).resolve().parent.parent
DOCS = REPO_ROOT / "src" / "magic_cards_model_api" / "docs"
CONTRACT = REPO_ROOT / "contract" / "tools.json"
SEAT_BRIEF = DOCS / "seat_session_brief.md"
BUDDY_BRIEF = DOCS / "buddy_session_brief.md"

#: name -> the prose a playing session is given. The review session's brief names the tools of
#: its own MCP mount, which `contract/tools.json` does not list.
PROSE = {
    "seat_session_brief.md": SEAT_BRIEF.read_text(),
    "buddy_session_brief.md": BUDDY_BRIEF.read_text(),
    "SERVER_INSTRUCTIONS": SERVER_INSTRUCTIONS,
}

#: Backtick vocabulary in the prose that is not this MCP server's tool
#: surface at all, and so is not checked against contract/tools.json.
NON_TOOL_VOCABULARY = {
    # fields on a tool's *answer*, not a parameter of any call
    "wake_reason",
    # seatkit-27: the forced decisions the server answered, and the
    # action's own outcome on a `then_pass` answer
    "auto_answered",
    "first",
    "finished",
    "stopped_because",
    "winner",
    # the log tail every state-bearing answer now carries, and its own two
    # fields - all three are answer shape, none of them a tool or a parameter
    "recent_log",
    "omitted",
    "seq",
    # the shape an action tool's answer now has (`mcp._action_answer`) - the
    # refusal-or-acceptance it leads with, the narrowed board block, and that
    # block's own honesty about what it left out. All three are answer shape;
    # none is a tool or a parameter.
    "outcome",
    "board",
    "pending_decision",
    "cast_options",
    # wave 1's own additions to that answer, and the keys the two-tool loop
    # points a seat at instead of a second call: the board summary that
    # replaces `battlefield_state`, a target slot's honesty about its own
    # cap and where the rest are, the paste-ready answer to a pending
    # decision and the parameter it names, and the payment plan an action
    # reports. All answer shape; none is a tool or a parameter.
    "battlefield_digest",
    # the legal-action list itself: it rides `pass_until`/`pass` and every
    # action's answer, and is the one thing `wait_for_priority`'s state view
    # does not carry - answer shape either way, never a tool or a parameter
    "available_actions",
    "truncated",
    "more_with",
    "answer_with",
    "answer_field",
    "pays_with",
    # the fail-closed notice list every action/pass tool can now carry
    # (commands._attach_notices) and two of its own per-entry fields - answer
    # shape, none of them a tool or a parameter
    "notices",
    "mode_number",
    "source_name",
    # the MCP 2026-07-28 result-shape name, not a tool or a parameter
    "input_required",
    # `run_script`'s typed answer block and every exit it can name - the
    # closed `playscripts.runtime.Exit` vocabulary plus `invalid_input` - and
    # the block's own fields. All answer shape; `script` and `resume` are
    # also parameters, which a mention here never hides from the call checks.
    "script_exit",
    "exit",
    "chain_complete",
    "not_applicable",
    "unforeseen",
    "interrupted",
    "ambiguous",
    "refused",
    "stale",
    "unknown_outcome",
    "needs_plan",
    "already_ran",
    "advised",
    "needs_input",
    "invalid_input",
    "script",
    "moves_done",
    "moves_total",
    "failing_condition",
    "stop_reason",
    "refusal",
    "refusal_source",
    "ambiguous_names",
    "applicable_next",
    "prior_run_id",
    "proposal",
    "unvalidated",
    "scripts_run",
    "record_refusal",
    "resume",
    # FD9's `repeat` move: how many iterations its loop ran, on
    # `ScriptExit`/`RunResult` and rendered in `script_exit` - answer shape,
    # never a tool or a parameter
    "iterations",
    # `list_scripts`'s listing and its conflict entries - answer shape too
    # (`opposing_archetype` is also a parameter, echoed back as asserted)
    "opposing_archetype",
    "deck_slug",
    "guides_revision",
    "scripts",
    "applicable",
    "runtime_conflict",
    "id",
    "name",
    "priority",
    "applies",
    "advice_only",
    "conflicts",
    "code",
    "path",
    "plays",
    "dimensions",
    "message",
    # local Python names in this module, no MCP meaning
    "briefing",
    "current_game_path",
    "None",
    # the mtg MCP server's own name, not one of its tools
    "mtg",
    # a different MCP server (spellslinger) and its own tools
    "spellslinger",
    "knowledge_search",
    "resolve_cards",
}

_IDENT = r"[a-zA-Z_][a-zA-Z0-9_]*"
_CALL_RE = re.compile(rf"\b({_IDENT})\(([^()]*)\)")
_KWARG_RE = re.compile(rf"\b({_IDENT})\s*=")
_INLINE_KWARG_RE = re.compile(rf"`({_IDENT})=")
_BACKTICK_IDENT_RE = re.compile(rf"`({_IDENT})`")
#: A call example, narrowed enough that its *name* can be asserted against
#: the contract rather than skipped. `_CALL_RE` cannot be: it runs over the
#: whole module, so two thirds of what it finds is this file's own Python
#: (`guide_paths.rglob(...)`, `len(...)`, `_clause_count(text)`), which is why
#: `test_every_call_example_names_a_real_tool_and_real_parameters` skips every
#: name absent from the contract - and skipping exactly the names that drifted
#: is the one thing a drift guard must not do. A tool-call example in prose is
#: never an attribute access and never a private name, so both are excluded
#: here; `_looks_like_a_call_example` does the rest.
_CALL_EXAMPLE_RE = re.compile(r"(?<![.\w])([a-zA-Z][a-zA-Z0-9_]*)\(([^()]*)\)")
#: A backticked span, and the whole tokens inside one - `-` and `_` are part
#: of a token, so containment is exact. A loose `verb in text` let `pass` be
#: satisfied by `pass_until` and by the English "Do NOT **pass**
#: `mana_sources`" two bullets down, and `cast` by `casting`; a verb the
#: prose actually teaches is always backticked.
_BACKTICK_SPAN_RE = re.compile(r"`([^`]+)`")
_VERB_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")


def _load_contract() -> dict[str, set[str]]:
    """tool name -> its parameter names, from contract/tools.json."""
    data = json.loads(CONTRACT.read_text())
    return {tool["name"]: {p["name"] for p in tool["parameters"]} for tool in data["tools"]}


def extract_tool_calls(source: str) -> list[tuple[str, list[str]]]:
    """Every `name(kwarg=..., ...)` call example - (tool name, kwarg names)."""
    calls = []
    for match in _CALL_RE.finditer(source):
        name, args = match.group(1), match.group(2)
        kwargs = _KWARG_RE.findall(args)
        calls.append((name, kwargs))
    return calls


def extract_inline_kwargs(source: str) -> list[str]:
    """Every standalone `` `name=value` `` parameter mention."""
    return _INLINE_KWARG_RE.findall(source)


def _looks_like_a_call_example(args: str, params: set[str]) -> bool:
    """Whether `name(<args>)` is prose showing a call, rather than this
    module's own Python. Every argument has to read like one: a `keyword=`,
    an elided `...`, or a bare parameter name of some real tool. That rejects
    `card(s)` (prose: "1 card(s) chosen"), `is_file()` and `join(parts)`,
    and accepts `battlefield_state(player_uid)` and
    `cast(player_uid=..., card="...", dry_run=True)`."""
    args = args.strip()
    if not args:
        # `foo()` is Python here (`readouterr()`, `to_wire()`), never a tool
        # example: every tool takes `player_uid` at least.
        return False
    for part in args.split(","):
        part = part.strip()
        if not part:
            return False
        if part == "..." or part in params or re.match(rf"^{_IDENT}\s*=", part):
            continue
        return False
    return True


def extract_call_examples(source: str, params: set[str]) -> list[tuple[str, list[str]]]:
    """Every call example whose name is worth asserting against the contract
    - (tool name, kwarg names). See `_CALL_EXAMPLE_RE`."""
    return [
        (match.group(1), _KWARG_RE.findall(match.group(2)))
        for match in _CALL_EXAMPLE_RE.finditer(source)
        if _looks_like_a_call_example(match.group(2), params)
    ]


def _loop_section(text: str) -> str:
    """The prose stating the loop - `## The loop` through the next heading, if any."""
    start = text.index("## The loop")
    end = text.find("\n## ", start + len("## The loop"))
    return text[start:] if end == -1 else text[start:end]


def _verbs(text: str) -> set[str]:
    """Every whole token the prose backticks - the verbs it actually teaches,
    for exact containment. See `_BACKTICK_SPAN_RE`."""
    return {
        token for span in _BACKTICK_SPAN_RE.findall(text) for token in _VERB_TOKEN_RE.findall(span)
    }


def test_the_script_answer_vocabulary_is_never_checked_as_tool_surface():
    """`run_script` answers with a typed `script_exit` and `list_scripts` with
    a listing, and prose teaching either names their exits and fields in
    backticks. None of those words is a tool or a parameter, so all of them
    are on `NON_TOOL_VOCABULARY` - every `runtime.Exit` value (plus
    `invalid_input`, the typed exit the runner gains for an input that does
    not fit its catalog), every `script_exit` field and every listing field
    the tools emit."""
    from magic_cards_model_api.playscripts import runtime, script_tools

    words = (
        {exit.value for exit in runtime.Exit}
        | {"invalid_input"}
        | set(script_tools.SCRIPT_EXIT_FIELDS)
        | set(script_tools.LISTING_FIELDS)
    )
    missing = sorted(words - NON_TOOL_VOCABULARY)
    assert not missing, f"NON_TOOL_VOCABULARY is missing script answer words: {missing}"


def test_every_call_example_names_a_real_tool_and_real_parameters():
    contract = _load_contract()
    params = {name for names in contract.values() for name in names}
    prose = [*PROSE.values(), *TOOL_DESCRIPTIONS.values()]
    calls = [call for text in prose for call in extract_call_examples(text, params)]
    assert calls, "no call example at all - this guard is asserting on an empty list"
    for name, kwargs in calls:
        assert name in contract, f"the prose shows `{name}(...)`, which is not a tool"
        for kwarg in kwargs:
            assert kwarg in contract[name], f"`{kwarg}` is not a parameter of `{name}`"


def test_every_inline_kwarg_mention_is_a_real_parameter():
    contract = _load_contract()
    all_params = {name for names in contract.values() for name in names}
    mentions = [(n, k) for n, text in PROSE.items() for k in extract_inline_kwargs(text)]
    assert mentions, (
        "extract_inline_kwargs found nothing - this guard is asserting on an empty list"
    )
    for name, kwarg in mentions:
        assert kwarg in all_params, f"{name} mentions `{kwarg}=...`, a parameter of no tool"


@pytest.mark.parametrize("name", ["seat_session_brief.md", "buddy_session_brief.md"])
def test_every_loop_token_is_a_real_tool_or_parameter(name):
    contract = _load_contract()
    known = set(contract) | {p for names in contract.values() for p in names}
    tokens = [
        t
        for t in _BACKTICK_IDENT_RE.findall(_loop_section(PROSE[name]))
        if t not in NON_TOOL_VOCABULARY
    ]
    assert tokens, f"nothing backticked in {name}'s loop - this guard is vacuous"
    for token in tokens:
        assert token in known, f"{name}'s loop names `{token}`, neither a tool nor a parameter"


#: The instruction wave 1 exists to remove, in every spelling it has been
#: written in, plus the framing that made an unconditional board read read as
#: the right thing to do. None of these may appear in any brief again.
#:
#: The unbackticked spellings are here because the buddy brief used one: "read
#: the state and the log, work it out". Only the *board* half of that is
#: retired, on every surface - the buddy's log read is a genuine exception and
#: `test_buddy_lifecycle.py` says what makes it one.
RETIRED_ROUTINE_READS = (
    "read `battlefield_state`, read `game_log`",
    "read `battlefield_state` and then `game_log`",
    "read `state`, read the `log`",
    "read `state`, read the `log` for everything",
    "read the state and the log",
    "read the state, read the log",
    "read the state and log",
    "which is the right default",
)


def test_no_prose_instructs_a_routine_board_or_log_read():
    """The measured defect: `mtg-seat-3b6613e0` spent 65 tool calls on one
    agent activation, and "what happened, and what can I do" was two of every
    three of them because the brief said to read the board and then the log."""
    for name, text in PROSE.items():
        flat = " ".join(text.split())
        for retired in RETIRED_ROUTINE_READS:
            assert retired not in flat, f"{name} tells a seat to {retired!r} as a matter of course"


def test_the_server_instructions_forbid_the_calls_every_answer_already_answers():
    flat = " ".join(SERVER_INSTRUCTIONS.split())
    for key in ("state", "available_actions", "recent_log", "answer_with"):
        assert f"`{key}`" in flat or f"`pending_decision.{key}`" in flat, key
    assert "Do not call it or game_log after an action" in flat
    assert "`mana_sources`" in flat and "automatic payment" in flat


def test_the_seat_loop_is_stated_in_terms_of_the_real_verbs():
    """One committing call after another, stated with the tool names a seat types."""
    contract = _load_contract()
    section = _loop_section(PROSE["seat_session_brief.md"])
    flat = " ".join(section.split())
    # Exact tokens, never substrings: `pass` must not be satisfied by `pass_until`.
    named = _verbs(flat)
    for verb in (
        "wait_for_priority",
        "pass_until",
        "pass",
        "cast",
        "decide",
        "activate",
        "play_land",
        "declare_attackers",
        "declare_blockers",
    ):
        assert verb in contract, f"`{verb}` is not a real tool"
        assert verb in named, f"the seat brief's loop never names `{verb}`"
    assert "Exactly one committing call" in flat
    assert "nothing in between" in flat


def test_the_wait_states_that_arming_only_judges():
    """`playscripts.arming.arm` only judges an armed id against the board; a seat that
    believed arming runs it would wait forever for a run nobody sends."""
    flat = " ".join(TOOL_DESCRIPTIONS["wait_for_priority"].split())
    assert "arming never runs anything - send the returned `call` yourself" in flat


#: The keys a `wait` answer does NOT carry. Asserted against the running code
#: below, then used to pin the prose.
WAIT_CARRIES_NEITHER = ("available_actions", "recent_log")


def test_wait_is_the_one_answer_carrying_neither_actions_nor_log(client, game, monkeypatch, capsys):
    """The behavioural fact the prose has to match, read off the real CLI:
    `pass-until`'s answer carries `available_actions` and `recent_log`, and
    `wait`'s answer carries neither."""
    import httpx
    from fastapi.testclient import TestClient

    from magic_cards_model_api import seat_cli
    from magic_cards_model_api.main import app
    from magic_cards_model_api.store import store

    monkeypatch.setattr(httpx, "Client", lambda *a, **k: TestClient(app))
    uids = {name: uid for uid, name in store.seat_uids(game).items()}

    assert seat_cli.run(["--uid", uids["alice"], "--game", game, "wait"]) == 0
    waited = json.loads(capsys.readouterr().out)
    for key in WAIT_CARRIES_NEITHER:
        assert key not in waited, (
            f"`wait` now carries `{key}` - if that is deliberate, the brief's "
            "exception for it is what has to change"
        )

    assert seat_cli.run(["--uid", uids["alice"], "--game", game, "pass-until", "end_step"]) == 0
    passed = json.loads(capsys.readouterr().out)
    for key in WAIT_CARRIES_NEITHER:
        assert key in passed, f"`pass-until` no longer carries `{key}`, which the loop leans on"


def test_a_wait_answer_still_carries_the_decision_that_woke_it(client, game, monkeypatch, capsys):
    """What a `wait` answer *is* good for, and the reason the brief can keep
    sending a seat to it: `pending_decision` is part of the state itself, so
    the paste-ready `answer_with` rides a bare `wait` even though no action
    list does."""
    import httpx
    from fastapi.testclient import TestClient
    from test_decisions import advance_into_cleanup

    from magic_cards_model_api import seat_cli
    from magic_cards_model_api.main import app
    from magic_cards_model_api.store import store

    for _ in range(8):
        client.post(
            f"/api/games/{game}/cards",
            json={"card": "Mountain", "player": "alice", "zone": "hand"},
        )
    assert advance_into_cleanup(game) is not None, "cleanup never asked alice to discard"

    monkeypatch.setattr(httpx, "Client", lambda *a, **k: TestClient(app))
    uids = {name: uid for uid, name in store.seat_uids(game).items()}
    assert seat_cli.run(["--uid", uids["alice"], "--game", game, "wait"]) == 0
    waited = json.loads(capsys.readouterr().out)

    pending = waited.get("pending_decision")
    assert pending, "a bare `wait` no longer shows the decision that woke it"
    assert pending["answer_with"], "a `wait` answer's decision carries no paste-ready call"


def test_the_mcp_wait_carries_the_log_but_no_action_list(client, game, monkeypatch):
    """The same question asked of the MCP transport, because the answer there
    is different and the prose has to match the transport it is written for:
    `mcp.wait_for_priority` merges `recent_log` into the state view it hands
    back (so "recent_log rides every answer" is true), but a state view is
    not an action list - `available_actions` comes with `pass_until`/`pass`
    and with every action's own answer."""
    import asyncio

    import httpx
    from fastapi.testclient import TestClient

    from magic_cards_model_api.main import app
    from magic_cards_model_api.mcp import build_server
    from magic_cards_model_api.seatkit import Seats
    from magic_cards_model_api.store import store

    monkeypatch.setattr(httpx, "Client", lambda *a, **k: TestClient(app))
    uids = {name: uid for uid, name in store.seat_uids(game).items()}
    server = build_server(Seats(api="http://testserver", game_id=game))
    raw = asyncio.run(server.call_tool("wait_for_priority", {"player_uid": uids["alice"]}))
    answer = json.loads(raw.content[0].text)

    assert "recent_log" in answer, "the MCP wait no longer carries the log tail the prose promises"
    assert "available_actions" not in answer, (
        "the MCP wait now carries an action list - then the prompt's note that "
        "it does not is what has to change"
    )

    assert "available_actions" in TOOL_DESCRIPTIONS["wait_for_priority"], (
        "the wait's description never tells a seat that it hands back no `available_actions`"
    )


def test_run_script_and_stage_script_state_the_dsl_first_rule():
    from test_front_end_parity import _tool_functions, build_a_server

    docstrings = {
        name: (fn.__doc__ or "") for name, fn in _tool_functions(build_a_server()).items()
    }
    for name in ("run_script", "stage_script", "list_scripts", "pass_until"):
        assert "DSL-first" in docstrings[name], (
            f"{name}'s own docstring never states the DSL-first rule - it is the only "
            "instruction the model reading it gets"
        )
