"""A session seat's play scripts, registered by the API from its own copy of the deck guides
(a seat Job's driver did this for itself)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path

from . import records
from .guides import DeckGuide, GuideLibrary, parse_decklist
from .guides_revision import guides_revision
from .store import store

logger = logging.getLogger(__name__)


def deck_guide(root: Path, decklist_text: str) -> DeckGuide | None:
    """The one guide of `root/decks` this list is, if there is one."""
    return GuideLibrary(root).identify(parse_decklist(decklist_text)).guide


def register(game_id: str, uid: str, decklist_text: str, *, root: Path, repo: Path) -> int:
    """Register the deck's scripts under seat `uid` and answer how many; 0 registers nothing.

    `root` holds `decks/` and `meta/`; `repo` is the git checkout around it, whose revision is
    recorded. Never raises: a seat without scripts still plays.
    """
    try:
        if not records.scripts_enabled():
            return 0
        guide = deck_guide(root, decklist_text)
        if guide is None:
            return 0
        corpus = guide.plays()
        for notice in corpus.notices:
            logger.warning("skipped play file %s (%s)", notice.path, notice.code)
        if not corpus.scripts:
            return 0
        store.register_scripts(
            game_id,
            uid,
            {
                "deck_slug": guide.slug,
                "guides_revision": guides_revision(repo),
                "scripts": list(corpus.scripts),
                "inputs": list(corpus.inputs),
                "registered_at": datetime.now(UTC).isoformat(),
            },
        )
        return len(corpus.scripts)
    except Exception as exc:  # noqa: BLE001 - a broken guide must not cost the seat
        logger.warning("seat scripts failed (%s)", type(exc).__name__)
        return 0
