"""The prompt a session seat starts with: the rules of play, its uid and its deck card."""

from __future__ import annotations

import base64
import importlib.resources
import logging
import os
import subprocess
from pathlib import Path

from .guides import GuideLibrary, parse_decklist
from .matchup_card import render_matchup_card
from .seat_scripts import register
from .store import store
from .visibility import SIM_OWNER

logger = logging.getLogger(__name__)

GUIDES_REPO = "https://github.com/szymonrychu/mtg-decks.git"
SCRIPTS_PARAGRAPH = """## Play scripts

Your deck has play scripts: short fixed lines of play. When an answer lists one under
`scripts.applicable` and it is right for this board, send its `call` (`run_script`, with your
own `reasoning`) instead of making the moves one by one. `list_scripts` shows them all."""
NOTE_PARAGRAPH = """## When the game is over

As soon as an answer shows a winner or a draw, call `post_reflection` once with what decided
the game, in a few sentences, then stop. Never put your uid in it."""
#: What the matchup cards may take of the whole brief, shared when two branches are offered.
CARDS_CAP_BYTES = 11 * 1024


def guides_root() -> Path:
    return Path(os.environ.get("GUIDES_ROOT") or "/tmp/mtg-decks")


def decks_root() -> Path:
    """What holds `decks/` and `meta/` inside the guides clone."""
    return guides_root() / (os.environ.get("GUIDES_PATH") or "")


def clone_guides() -> None:
    """A read-only copy of the deck guides, cloned once and brought up to date on every later
    call; a failed update keeps the old copy. Never raises: a seat without one plays from its
    decklist. The token goes to git through the environment only, and nothing git says is
    logged."""
    token, root = (os.environ.get("GH_PAT") or "").strip(), guides_root()
    cloned = (root / ".git").is_dir()
    if not token or (not cloned and (decks_root() / "decks").is_dir()):
        return
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    env = {
        **os.environ,
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "http.extraHeader",
        "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}",
    }
    repo = os.environ.get("GUIDES_REPO") or GUIDES_REPO
    commands = [["clone", "--quiet", "--depth", "1", repo, str(root)]]
    if cloned:
        commands = [
            ["-C", str(root), "fetch", "--quiet", "--depth", "1", "origin", "HEAD"],
            ["-C", str(root), "reset", "--quiet", "--hard", "FETCH_HEAD"],
        ]
    try:
        for command in commands:
            subprocess.run(["git", *command], env=env, check=True, capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("deck guides update failed (%s)", type(exc).__name__)


def _lobby_session(game_id: str) -> bool:
    """A lobby game while the lobby's seats are Sessions; never a simulator match."""
    from .ai_seat import ai_seat_mode

    return (
        ai_seat_mode() == "session"
        and game_id in store.ui_games()
        and store.owner_user_id(game_id) != SIM_OWNER
    )


def _scripted(game_id: str, uid: str, decklist: str) -> bool:
    """Whether the seat has play scripts, registering its deck's set the first time."""
    if store.scripts(game_id, uid) is not None:
        return True
    return register(game_id, uid, decklist, root=decks_root(), repo=guides_root()) > 0


def _cards(decklist_text: str) -> str:
    try:
        decklist = parse_decklist(decklist_text)
        guides = GuideLibrary(decks_root()).identify(decklist).guides or (None,)
        cap = CARDS_CAP_BYTES // len(guides)
        return "\n\n".join(
            render_matchup_card(guide, decklist, target_bytes=cap, hard_cap_bytes=cap).text
            for guide in guides
        )
    except Exception as exc:  # noqa: BLE001 - a broken guide must not cost the seat
        logger.warning("seat card failed (%s)", type(exc).__name__)
        return ""


BRIEFS = {"seat": "seat_session_brief.md", "advisor": "buddy_session_brief.md"}


def build(uid: str, game_id: str, player: str, role: str = "seat") -> str:
    opponents = [name for name in store.seat_uids(game_id).values() if name != player]
    decklist = (store.decklists(game_id) or {}).get(player) or ""
    owner = "Your" if role == "seat" else f"{player}'s"
    rules = (
        importlib.resources.files("magic_cards_model_api")
        .joinpath("docs", BRIEFS[role])
        .read_text()
    )
    extra: list[str] = []
    if role == "seat" and _lobby_session(game_id):
        if decklist and _scripted(game_id, uid, decklist):
            rules = rules.replace(", no play scripts", "")
            extra.append(SCRIPTS_PARAGRAPH)
        extra.append(NOTE_PARAGRAPH)
    return "\n\n".join(
        part
        for part in (
            rules.format(
                uid=uid, game_id=game_id, player=player, opponent=", ".join(opponents) or "-"
            ),
            f"## {owner} decklist\n\n```\n{decklist.strip()}\n```" if decklist else "",
            _cards(decklist) if decklist else "",
            *extra,
        )
        if part
    )
