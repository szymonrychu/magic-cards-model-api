"""A simulator match can give the opponent the play scripts of an unmerged guides branch."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from sim_claude_kit import GREEN, _game_id, _manager, _start
from sim_claude_kit import fake_registry as fixture_registry

from magic_cards_model_api.sim.manager import SimRefused
from magic_cards_model_api.store import store

fake_registry = fixture_registry
GUIDES = Path(__file__).parent / "fixtures" / "guides"
DECK = (GUIDES / "decks" / "dimir-frog" / "decklist.txt").read_text()
BRANCH = "dream/dimir-frog-abc1234"


@pytest.fixture
def repo(tmp_path, monkeypatch) -> None:
    source = tmp_path / "source"
    shutil.copytree(GUIDES, source / "mtg-decks")
    who = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    for command in (["init", "-q", "-b", BRANCH], ["add", "-A"], [*who, "commit", "-qm", "x"]):
        subprocess.run(["git", "-C", str(source), *command], check=True)
    monkeypatch.setenv("GUIDES_REPO", f"file://{source}")
    monkeypatch.setenv("GUIDES_PATH", "mtg-decks")


@pytest.mark.usefixtures("fake_registry", "repo")
def test_the_opponent_gets_the_scripts_of_the_branch() -> None:
    manager = _manager()
    match_id = _start(manager, GREEN, DECK, plays_branch=BRANCH)["match_id"]

    game_id = _game_id(manager, match_id)
    corpora = {name: store.scripts(game_id, uid) for uid, name in store.seat_uids(game_id).items()}
    assert corpora["rival"]["deck_slug"] == "dimir-frog" and corpora["rival"]["scripts"]
    assert corpora["caller"] is None
    manager.cancel(match_id)


@pytest.mark.usefixtures("fake_registry", "repo")
@pytest.mark.parametrize(("deck", "branch"), [(DECK, "dream/gone"), (GREEN, BRANCH)])
def test_a_match_without_scripts_to_try_fails(deck: str, branch: str) -> None:
    manager = _manager()
    match_id = _start(manager, GREEN, deck, plays_branch=branch)["match_id"]

    answer = manager.status(match_id)
    assert answer["status"] == "failed" and "plays_branch" in answer["error"]


@pytest.mark.usefixtures("fake_registry")
@pytest.mark.parametrize("branch", ["main", "--upload-pack=x", "dream/../main", "dream/a\n"])
def test_only_a_dream_branch_is_taken(branch: str) -> None:
    with pytest.raises(SimRefused, match="plays_branch"):
        _manager().start(GREEN, GREEN, plays_branch=branch)


@pytest.mark.usefixtures("fake_registry")
def test_a_tried_branch_does_not_count_for_scores() -> None:
    with pytest.raises(SimRefused, match="count for scores"):
        _manager().start(GREEN, GREEN, plays_branch=BRANCH, counts_for_scores=True)
