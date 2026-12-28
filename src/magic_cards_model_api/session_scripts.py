"""The script writer: one agent session that reads a finished interactive game and submits play
scripts, which a workflow of the guides repo later fetches from `export_sets`.

The writer reads text typed by players, so these tools are all it has. Its four tools are served
at `/seat/scripts/mcp`. Each takes a ticket signed with `SEAT_MCP_TOKEN` for one game, so it
opens that game only and survives an API restart.
"""

from __future__ import annotations

import hashlib
import hmac
import importlib.resources
import json
import logging
import os
import re
import shutil
import tempfile
import threading
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from . import audit
from .guides import DeckGuide
from .playscripts import lint, report
from .playscripts.inputs import load_inputs, newest_matchup_keys
from .playscripts.schema import json_schema
from .seat_scripts import deck_guide
from .sim import gamelog
from .sim.claude import SIM_OWNER, ClaudeMatchManager
from .store import store

logger = logging.getLogger(__name__)

MAX_SCRIPTS = 3
MAX_REASONS_CHARS = 4000
#: The longest of the 179 present scripts: name 125, intent 6,234, the whole file 10,283.
#: `note` is bounded by the schema.
MAX_PROSE_CHARS = {"name": 200, "intent": 8000}
MAX_SCRIPT_CHARS = 20_000
EXPORT_DAYS = 30
#: Under the importer's limit of 5 MB for one export.
MAX_EXPORT_BYTES = 4_000_000
#: The writer's row is among the last of a finished game's ledger.
_EXPORT_ROWS = 50
#: What one `game_record` answer holds; a longer game has more parts.
RECORD_PART_CHARS = 120_000
#: `detail["role"]` of the writer's `plays_outcome` row.
ROLE = "writer"
_PREFIX = "scripts"
_NAME = re.compile(r"(?=.{1,80}$)[a-z0-9]+(-[a-z0-9]+)*")
_REFUSED = "refused: unknown ticket, or its game cannot be read"
#: Fields the checker holds to ids and keys that exist, so they cannot carry a player name.
_CLOSED_FIELDS = ("id", "next", "opposing_archetypes")
_record_lock = threading.Lock()


def interactive(game_id: str) -> bool:
    """A lobby game, not the simulator's, with at least one AI seat and one human seat."""
    if game_id not in store.ui_games() or store.owner_user_id(game_id) == SIM_OWNER:
        return False
    seats = set(store.seat_uids(game_id).values())
    ai = store.ai_players(game_id)
    return bool(seats & ai) and bool(seats - ai)


def _signature(game_id: str) -> str:
    key = (os.environ.get("SEAT_MCP_TOKEN") or "").encode()
    return hmac.new(key, f"{_PREFIX}/{game_id}".encode(), hashlib.sha256).hexdigest()[:32]


def ticket_for(game_id: str) -> str | None:
    """The writer's credential for `game_id`; none unless the game is interactive."""
    if not os.environ.get("SEAT_MCP_TOKEN") or not interactive(game_id):
        return None
    return f"{_PREFIX}:{game_id}:{_signature(game_id)}"


def game_of(ticket: str) -> str | None:
    """The game a ticket was signed for, or `None` for anything this server did not sign."""
    prefix, _, rest = ticket.partition(":")
    game_id, _, signature = rest.rpartition(":")
    if prefix != _PREFIX or not game_id or not os.environ.get("SEAT_MCP_TOKEN"):
        return None
    same = hmac.compare_digest(signature.encode(), _signature(game_id).encode())
    return game_id if same else None


def _finished(game_id: str) -> bool:
    archived = store.archived(game_id)
    return archived is not None and archived.game is not None and archived.game.is_over


def _readable(ticket: str) -> str | None:
    """The ticket's game while it may be read: finished, and not yet ended from the lobby."""
    game_id = game_of(ticket)
    if game_id is None or not interactive(game_id) or not _finished(game_id):
        return None
    return game_id


def brief(game_id: str) -> str | None:
    """The writer's prompt, or `None` when this game gets no writer."""
    ticket = ticket_for(game_id)
    if ticket is None:
        return None
    text = (
        importlib.resources.files("magic_cards_model_api")
        .joinpath("docs", "scripts_session_brief.md")
        .read_text()
    )
    return text.format(ticket=ticket, game_id=game_id, max_scripts=MAX_SCRIPTS)


def _scrub(game_id: str, text: str) -> str:
    """`text` without any credential of the game: players write parts of it."""
    archived = store.archived(game_id)
    secrets = [
        *(archived.seat_uids if archived else []),
        archived.admin_key if archived else None,
        *store.advisor_uids(game_id),
    ]
    for secret in secrets:
        if secret:
            text = text.replace(secret, "<redacted>")
    return text


def _anonymous(game_id: str, text: str) -> str:
    """`text` without credentials and player names, for what leaves with the export."""
    archived = store.archived(game_id)
    for player in archived.seat_uids.values() if archived else []:
        text = re.sub(rf"(?<!\w){re.escape(player)}(?!\w)", "a player", text, flags=re.IGNORECASE)
    return _scrub(game_id, text)


def _decks(root: Path, game_id: str) -> dict[str, DeckGuide | None]:
    decklists = store.decklists(game_id)
    return {
        player: deck_guide(root, decklists[player]) if decklists.get(player) else None
        for player in sorted(store.seat_uids(game_id).values())
    }


def record_text(game_id: str, part: int = 1) -> str:
    ledger = ClaudeMatchManager._read_ledger(game_id)
    if ledger is None:
        return "The game record cannot be read."
    rows, _, names = ledger
    flt = gamelog.LogFilter(kinds="all", board="changes")
    body = "\n".join(line.text for line in gamelog.project(rows, names, flt))
    ending = next(
        (
            r["payload"]
            for r in reversed(rows)
            if r["payload"].get("action") == audit.GAME_OVER_ACTION
        ),
        None,
    )
    head = [
        f"players: {', '.join(sorted(store.seat_uids(game_id).values()))}",
        f"AI seats: {', '.join(sorted(store.ai_players(game_id)))}",
        f"result: {ending['detail'].get('note') if ending else 'not recorded'}",
    ]
    for player, decklist in store.decklists(game_id).items():
        head.append(f"\ndecklist of {player}:\n{decklist.strip()}")
    text = _scrub(game_id, "\n".join(head) + "\n\n" + body)
    parts = range(0, len(text), RECORD_PART_CHARS)
    if not 1 <= part <= len(parts):
        return f"refused: this record has {len(parts)} part(s)"
    start = parts[part - 1]
    return f"part {part} of {len(parts)}\n{text[start : start + RECORD_PART_CHARS]}"


def _written_and_ran(rows: list[dict[str, Any]], player: str) -> list[dict[str, Any]]:
    """The documents of the plays `player` wrote during the game and then ran."""
    ran = {c.dsl["id"] for c in report.adhoc_script_candidates(rows, player)}
    details = (row["payload"].get("detail") or {} for row in rows)
    return [
        {**detail["play"], "id": detail["id"]}
        for detail in details
        if detail.get("seat") == player and "play" in detail and detail["id"] in ran
    ]


def candidates(root: Path, game_id: str) -> str:
    """Each player's deck with its present scripts, and for an AI seat what a script missed."""
    rows = store.records(game_id)
    ai = store.ai_players(game_id)
    players = []
    for player, guide in _decks(root, game_id).items():
        entry: dict[str, Any] = {"player": player, "ai": player in ai, "deck": None}
        if guide is not None:
            corpus = guide.plays()
            declared, _ = load_inputs(guide.root, root)
            entry.update(
                deck=guide.slug,
                scripts=list(corpus.scripts),
                inputs=declared or [],
                archetype_keys=sorted(newest_matchup_keys(guide.root)),
            )
        if player in ai:
            missed = report.development_candidates(rows, game_id, player)
            entry.update(declined_or_passed_over=missed.plays, played_by_hand=missed.lines)
            entry["written_plays_that_ran"] = _written_and_ran(rows, player)
        players.append(entry)
    return _scrub(game_id, json.dumps({"players": players, "format": json_schema()}))


def _lint(root: Path, deck: str) -> tuple[set[tuple[str, str, str]], list[lint.PlaysWarning]]:
    errors, warnings, _, _ = lint.run_check(root, [deck])
    return {(e.code, e.path, e.message) for e in errors}, warnings


def _problems(root: Path, deck: str, drafts: dict[str, Any]) -> dict[str, list[str]]:
    """What the present checker says of `drafts` beside the deck's set and did not say before."""
    reasons: dict[str, list[str]] = {name: [] for name in drafts}
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        shutil.copytree(root / "decks" / deck, scratch / "decks" / deck)
        shutil.copytree(root / "meta", scratch / "meta")
        plays = scratch / "decks" / deck / "plays"
        plays.mkdir(exist_ok=True)
        errors_before, warnings_before = _lint(scratch, deck)
        for name, doc in drafts.items():
            present = plays / f"{name}.json"
            if present.is_file():
                old = json.loads(present.read_text(encoding="utf-8"))
                if doc.get("priority") != old.get("priority"):
                    reasons[name].append("priority: a present script keeps its priority")
            present.write_text(json.dumps(doc), encoding="utf-8")
        errors, warnings = _lint(scratch, deck)
    paths = {f"decks/{deck}/plays/{name}.json": name for name in drafts}
    for code, path, message in sorted(errors - errors_before):
        for name in [paths[path]] if path in paths else drafts:
            reasons[name].append(f"{code}: {message}")
    known = {(w.code, frozenset(w.plays)) for w in warnings_before}
    for warning in warnings:
        if (warning.code, frozenset(warning.plays)) in known:
            continue
        for name in [n for n in drafts if n in warning.plays] or drafts:
            reasons[name].append(f"{warning.code}: {warning.message}")
    return reasons


def _names_a_player(root: Path, game_id: str, doc: dict[str, Any]) -> bool:
    """Whether a text field other than prose holds a player name. A string that is card text
    (`you may pay 2 life`, for a player called `you`) names nobody."""
    cards = lint.CardIndex.load(root / "meta" / "card-data.json")
    return any(
        field not in _CLOSED_FIELDS
        and _anonymous(game_id, text) != text
        and not cards.phrase_matches(text)
        for _, field, text in lint._machine_strings(doc)
    )


def _draft(root: Path, game_id: str, name: str, content: Any) -> tuple[Any, str | None]:
    """`(script, None)` as it would be stored, or `(None, why not)`."""
    try:
        doc = json.loads(content) if isinstance(content, str) else content
        if not isinstance(doc, dict):
            return None, "content is not a JSON object"
        if len(json.dumps(doc, indent=2, ensure_ascii=False)) > MAX_SCRIPT_CHARS:
            return None, f"content is over {MAX_SCRIPT_CHARS} characters"
        for key in lint.PROSE_KEYS:
            if isinstance(doc.get(key), str):
                doc[key] = _anonymous(game_id, doc[key])
                if len(doc[key]) > MAX_PROSE_CHARS.get(key, MAX_SCRIPT_CHARS):
                    return None, f"{key} is over {MAX_PROSE_CHARS[key]} characters"
        dumped = json.dumps(doc, ensure_ascii=False)
        if (
            _anonymous(game_id, name) != name
            or _scrub(game_id, dumped) != dumped
            or _names_a_player(root, game_id, doc)
        ):
            return None, "holds a player name, or a credential of the game"
    except ValueError:
        return None, "content is not a JSON object"
    except RecursionError:
        return None, "content is nested too deeply"
    return doc, None


def _checked(
    root: Path, game_id: str, deck: str, scripts: Sequence[dict[str, Any]]
) -> tuple[dict[str, Any], dict[str, list[str]]] | str:
    """The drafts as they would be stored and what refuses each, or why none was looked at."""
    slugs = {guide.slug for guide in _decks(root, game_id).values() if guide is not None}
    if deck not in slugs or not _NAME.fullmatch(deck):
        allowed = ", ".join(sorted(slugs)) or "none has a deck folder"
        return f"refused: deck must be one of this game's: {allowed}"
    if not 1 <= len(scripts) <= MAX_SCRIPTS:
        return f"refused: send 1 to {MAX_SCRIPTS} scripts"
    drafts: dict[str, Any] = {}
    refused: dict[str, list[str]] = {}
    for script in scripts:
        name = str(script.get("name"))
        if not _NAME.fullmatch(name) or name == "inputs" or name in drafts or name in refused:
            return f"refused: {name!r} is not a script name, or is there twice"
        doc, why = _draft(root, game_id, name, script.get("content"))
        if why:
            refused[name] = [why]
        else:
            drafts[name] = doc
    try:
        reasons = {**refused, **(_problems(root, deck, drafts) if drafts else {})}
    except Exception as exc:  # noqa: BLE001 - nothing is accepted unchecked
        logger.warning("script check failed (%s)", type(exc).__name__)
        return "refused: the checker cannot run"
    return drafts, reasons


def _answer(reasons: dict[str, list[str]]) -> str:
    return json.dumps(
        {"scripts": [{"name": n, "ok": not why, "reasons": why} for n, why in reasons.items()]}
    )


def check(root: Path, game_id: str, deck: str, scripts: Sequence[dict[str, Any]]) -> str:
    checked = _checked(root, game_id, deck, scripts)
    return checked if isinstance(checked, str) else _answer(checked[1])


def submit(
    root: Path, game_id: str, deck: str, scripts: Sequence[dict[str, Any]], reasons: str
) -> str:
    """Check the scripts again and store them all, or nothing."""
    # JSONB cannot store a NUL; dumping shows a raw one and an escaped one alike.
    if "\\u0000" in json.dumps([deck, list(scripts), reasons]):
        return "refused: nothing stored. The text holds a NUL character (\\u0000): remove it"
    if not scripts:
        return record_outcome(game_id, reasons=reasons)
    if not interactive(game_id):
        return "refused: the game was ended from the lobby; submit an empty list with the reason"
    checked = _checked(root, game_id, deck, scripts)
    if isinstance(checked, str):
        return checked
    drafts, problems = checked
    if any(problems.values()):
        return f"refused: nothing stored. {_answer(problems)}"
    stored = [
        {"name": name, "content": json.dumps(doc, indent=2, ensure_ascii=False) + "\n"}
        for name, doc in drafts.items()
    ]
    return record_outcome(game_id, deck=deck, scripts=stored, reasons=reasons)


def _writer_detail(row: dict[str, Any]) -> dict[str, Any] | None:
    payload = row["payload"]
    if payload.get("action") != audit.PLAYS_OUTCOME_ACTION or payload["detail"].get("role") != ROLE:
        return None
    return payload["detail"]


def reported(game_id: str) -> bool:
    return any(_writer_detail(row) for row in store.records(game_id))


def record_outcome(
    game_id: str,
    *,
    deck: str | None = None,
    scripts: Sequence[dict[str, str]] = (),
    reasons: str = "",
) -> str:
    """The writer's one `plays_outcome` row: accepted scripts, or why there are none."""
    if not scripts and not reasons.strip():
        return "refused: no scripts needs a reason"
    if len(reasons) > MAX_REASONS_CHARS:
        return f"refused: reasons are at most {MAX_REASONS_CHARS} characters"
    with _record_lock:
        if reported(game_id):
            return "refused: this game's outcome is already recorded"
        audit.record(
            game_id,
            audit.PLAYS_OUTCOME_ACTION,
            role=ROLE,
            deck=deck,
            scripts=list(scripts),
            reasons=_anonymous(game_id, reasons),
        )
    return "recorded"


def export_sets() -> list[dict[str, Any]]:
    """The accepted script sets of the last `EXPORT_DAYS` days, oldest first
    (`GET /seat/scripts/export`), cut off before `MAX_EXPORT_BYTES`."""
    cutoff = datetime.now(UTC) - timedelta(days=EXPORT_DAYS)
    found: list[tuple[datetime, dict[str, Any]]] = []
    # A game created a day before the cutoff can still have been submitted after it.
    for game_id in store.ids_since((cutoff - timedelta(days=1)).isoformat()):
        for row in store.recent_records(game_id, _EXPORT_ROWS):
            detail = _writer_detail(row)
            at = datetime.fromisoformat(row["created_at"]) if detail else None
            if detail and detail["scripts"] and at >= cutoff:
                entry = {
                    "game": game_id,
                    "deck": detail["deck"],
                    "title": f"plays: {detail['deck']} after game {game_id}",
                    "reasons": detail["reasons"],
                    "scripts": detail["scripts"],
                }
                found.append((at, entry))
    sets: list[dict[str, Any]] = []
    size = 0
    for _, entry in sorted(found, key=lambda item: item[0]):
        size += len(json.dumps(entry)) + 2
        if size > MAX_EXPORT_BYTES:
            break
        sets.append(entry)
    return sets


def build_server(root: Path) -> MCPServer:
    """The writer's tools over the guides at `root` (`decks/` and `meta/`)."""
    server = MCPServer(name="mtg-scripts")
    always = {"anthropic/alwaysLoad": True, "anthropic/maxResultSizeChars": 500_000}

    @server.tool(meta=always)
    def game_record(ticket: str, part: int = 1) -> str:
        """The finished game: result, decklists and every action with its reason. The first
        line says how many parts there are."""
        game_id = _readable(ticket)
        return record_text(game_id, part) if game_id else _REFUSED

    @server.tool(meta=always)
    def script_candidates(ticket: str) -> str:
        """Both decks' present scripts, the offers an AI seat passed over, the lines it played
        by hand again and again, and the JSON Schema of a script."""
        game_id = _readable(ticket)
        return candidates(root, game_id) if game_id else _REFUSED

    @server.tool(meta=always)
    def check_scripts(ticket: str, deck: str, scripts: list[dict[str, Any]]) -> str:
        """Check drafts beside the deck's present set; nothing is stored. `scripts` is a list of
        {"name": "<play id>", "content": "<the script's JSON>"}."""
        game_id = _readable(ticket)
        return check(root, game_id, deck, scripts) if game_id else _REFUSED

    @server.tool(meta=always)
    def submit_scripts(ticket: str, deck: str, scripts: list[dict[str, Any]], reasons: str) -> str:
        """Once, at the end: the same check again, then the scripts are stored; one refusal
        stores none. `reasons` says why, in plain lines; with an empty `scripts` it is required."""
        game_id = game_of(ticket)
        if game_id is None or not _finished(game_id):
            return _REFUSED
        return submit(root, game_id, deck, scripts, reasons)

    return server
