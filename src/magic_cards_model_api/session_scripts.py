"""The script writer: one agent session that reads a finished interactive game, drafts play
scripts and says which branch holds them.

Its four tools are served at `/seat/scripts/mcp`. Each takes a ticket signed with
`SEAT_MCP_TOKEN` for one game, so it opens that game only and survives an API restart.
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
from collections.abc import Sequence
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
#: What one `game_record` answer holds; a longer game has more parts.
RECORD_PART_CHARS = 120_000
#: `detail["role"]` of the writer's `plays_outcome` row.
ROLE = "writer"
_PREFIX = "scripts"
_NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
_REFUSED = "refused: unknown ticket, or its game cannot be read"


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
    secrets = [
        *store.seat_uids(game_id),
        *store.advisor_uids(game_id),
        store.admin_key(game_id),
    ]
    for secret in secrets:
        if secret:
            text = text.replace(secret, "<redacted>")
    return text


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
        (r["payload"] for r in reversed(rows) if r["payload"]["action"] == audit.GAME_OVER_ACTION),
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


def check(root: Path, game_id: str, deck: str, scripts: Sequence[dict[str, Any]]) -> str:
    slugs = {guide.slug for guide in _decks(root, game_id).values() if guide is not None}
    if deck not in slugs:
        allowed = ", ".join(sorted(slugs)) or "none has a deck folder"
        return f"refused: deck must be one of this game's: {allowed}"
    if not 1 <= len(scripts) <= MAX_SCRIPTS:
        return f"refused: send 1 to {MAX_SCRIPTS} scripts"
    drafts: dict[str, Any] = {}
    unread: dict[str, list[str]] = {}
    for script in scripts:
        name, content = str(script.get("name")), script.get("content")
        if not _NAME.fullmatch(name) or name == "inputs" or name in drafts or name in unread:
            return f"refused: {name!r} is not a script name, or is there twice"
        try:
            doc = json.loads(content) if isinstance(content, str) else content
        except ValueError:
            doc = None
        if isinstance(doc, dict):
            drafts[name] = doc
        else:
            unread[name] = ["content is not a JSON object"]
    try:
        reasons = {**unread, **(_problems(root, deck, drafts) if drafts else {})}
    except Exception as exc:  # noqa: BLE001 - nothing is accepted unchecked
        logger.warning("script check failed (%s)", type(exc).__name__)
        return "refused: the checker cannot run"
    return json.dumps(
        {"scripts": [{"name": n, "ok": not why, "reasons": why} for n, why in reasons.items()]}
    )


def reported(game_id: str) -> bool:
    return any(
        row["payload"]["action"] == audit.PLAYS_OUTCOME_ACTION
        and row["payload"]["detail"].get("role") == ROLE
        for row in store.records(game_id)
    )


def record_outcome(
    game_id: str,
    *,
    names: Sequence[str] = (),
    pull_request: str | None = None,
    reason: str | None = None,
    repo: str = "",
) -> str:
    """The writer's one `plays_outcome` row: the URL of its branch or pull request in `repo`
    (`owner/name`), or why there is none."""
    if reported(game_id):
        return "refused: this game's outcome is already recorded"
    if bool(pull_request) == bool(reason and reason.strip()):
        return "refused: give a pull_request, or a reason for none"
    if pull_request:
        prefix = f"https://github.com/{repo}/"
        if not (repo and names and pull_request.startswith(prefix)):
            return f"refused: pull_request is a URL under {prefix}, with the script names it holds"
    if len(names) > MAX_SCRIPTS or not all(_NAME.fullmatch(name) for name in names):
        return f"refused: at most {MAX_SCRIPTS} script names"
    audit.record(
        game_id,
        audit.PLAYS_OUTCOME_ACTION,
        role=ROLE,
        names=list(names),
        pull_request=pull_request or None,
        reason=_scrub(game_id, reason) if reason else None,
    )
    return "recorded"


def build_server(root: Path, repo: str) -> MCPServer:
    """The writer's tools over the guides at `root` (`decks/` and `meta/`), for scripts that go
    to the GitHub repo `repo` (`owner/name`)."""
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
    def report_scripts(
        ticket: str,
        names: list[str],
        pull_request: str | None = None,
        reason: str | None = None,
    ) -> str:
        """Once, at the end: in `pull_request` the URL `publish-plays` printed for these scripts,
        or in `reason` why there is none."""
        game_id = game_of(ticket)
        if game_id is None or not _finished(game_id):
            return _REFUSED
        return record_outcome(
            game_id, names=names, pull_request=pull_request, reason=reason, repo=repo
        )

    return server
