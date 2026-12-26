"""Create a game through the real lobby form and seat the practice opponent."""

from __future__ import annotations

import json
import sys
import time

from .page import Page
from .server import BASE, spawn, stop

OPPONENT = "practice"

_FILL = """(async (you, ai, seed) => {
for (const [id, value] of [['you-bundled', you], ['ai-bundled', ai]]) {
  const select = document.getElementById(id);
  if (![...select.options].some(o => o.value === value)) return 'no bundled deck ' + value;
  select.value = value; select.dispatchEvent(new Event('change'));
}
document.getElementById('ai-name').value = 'practice';
document.getElementById('seed').value = seed;
for (let i = 0; i < 50; i++) {
  const filled = id => document.getElementById(id).value;
  if (filled('you-text') && filled('ai-text')) return '';
  await new Promise(r => setTimeout(r, 100));
}
return 'the deck lists did not load';
})"""

_SEAT = """(() => {
const id = location.pathname.match(/[0-9a-f]{32}/)?.[0];
const saved = JSON.parse(localStorage.getItem('mcm.games.v1') || '[]');
const game = Object.values(saved).find(g => (g.gameId || g.game_id) === id);
return game ? [id, game.aiUid] : null;
})()"""


_FORGET_AI = """(() => {
const saved = JSON.parse(localStorage.getItem('mcm.games.v1') || '[]');
const list = Object.values(saved);
for (const game of list) delete game.aiUid;
localStorage.setItem('mcm.games.v1', JSON.stringify(list));
})()"""


def new(page: Page, you: str, ai: str, seed: str) -> None:
    stop("opponent")
    page.goto("/")
    time.sleep(1)
    args = ", ".join(json.dumps(v) for v in (you, ai, seed))
    if problem := page.js(f"{_FILL}({args})"):
        sys.exit(problem)
    button = page.find("Start game")
    page.click_at(button["x"], button["y"])
    for _ in range(90):
        if seat := page.js(_SEAT):
            break
        time.sleep(1)
    else:
        sys.exit(f"the game did not start: {page.state().get('start-error', 'no error shown')}")
    game_id, uid = seat
    # The opponent is this script, not an AI seat: drop its uid from the page, so
    # the board does not report on an agent that will never start.
    page.js(_FORGET_AI)
    page.goto(f"/{game_id}/")
    spawn(
        "opponent",
        [sys.executable, "-m", "scripts.play.opponent", BASE, game_id, OPPONENT, uid],
    )
    time.sleep(3)
    print("game", game_id)
