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

logger = logging.getLogger(__name__)

GUIDES_REPO = "https://github.com/szymonrychu/mtg-decks.git"
#: What the matchup cards may take of the whole brief, shared when two branches are offered.
CARDS_CAP_BYTES = 11 * 1024


def guides_root() -> Path:
    return Path(os.environ.get("GUIDES_ROOT") or "/tmp/mtg-decks")


def clone_guides() -> None:
    """A read-only copy of the deck guides for the cards. Never raises: a seat without one
    plays from its decklist. The token goes to git through the environment only."""
    token, root = os.environ.get("GH_PAT"), guides_root()
    if not token or (root / "decks").is_dir():
        return
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    env = {
        **os.environ,
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "http.extraHeader",
        "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}",
    }
    try:
        subprocess.run(
            ["git", "clone", "--quiet", "--depth", "1", GUIDES_REPO, str(root)],
            env=env,
            check=True,
            capture_output=True,
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("deck guides clone failed (%s)", type(exc).__name__)


def _cards(decklist_text: str) -> str:
    try:
        decklist = parse_decklist(decklist_text)
        guides = GuideLibrary(guides_root()).identify(decklist).guides or (None,)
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
    from .store import store

    opponents = [name for name in store.seat_uids(game_id).values() if name != player]
    decklist = (store.decklists(game_id) or {}).get(player) or ""
    owner = "Your" if role == "seat" else f"{player}'s"
    rules = (
        importlib.resources.files("magic_cards_model_api")
        .joinpath("docs", BRIEFS[role])
        .read_text()
    )
    return "\n\n".join(
        part
        for part in (
            rules.format(
                uid=uid, game_id=game_id, player=player, opponent=", ".join(opponents) or "-"
            ),
            f"## {owner} decklist\n\n```\n{decklist.strip()}\n```" if decklist else "",
            _cards(decklist) if decklist else "",
        )
        if part
    )
