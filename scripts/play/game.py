"""Create a game through the lobby's own route and seat the practice opponent."""

from __future__ import annotations

import json
import sys
import time

from .page import Page
from .server import BASE, spawn, stop

OPPONENT = "practice"

# No seat is an AI seat, so the server starts nothing: the opponent is this script.
_CREATE = """(async (you, them, seed) => {
const ask = async (path, body) => {
  const headers = { "Content-Type": "application/json" };
  const post = body && { method: "POST", headers, body: JSON.stringify(body) };
  const response = await fetch(path, post);
  const answer = await response.json();
  if (!response.ok) throw new Error(path + ": " + JSON.stringify(answer.detail));
  return answer;
};
const seat = async (username, deck) =>
  ({ username, ai: false,
     decklist_text: (await ask("/api/decks/" + encodeURIComponent(deck))).text });
const made = await ask("/api/lobby/games", {
  players: [await seat("you", you), await seat("practice", them)], seed: Number(seed) });
const saved = JSON.parse(localStorage.getItem("mcm.games.v1") || "[]");
saved.push({ gameId: made.game_id, uid: made.seat_uids.you, aiUid: null });
localStorage.setItem("mcm.games.v1", JSON.stringify(saved));
return [made.game_id, made.seat_uids.practice];
})"""


def new(page: Page, you: str, ai: str, seed: str) -> None:
    stop("opponent")
    page.goto("/")
    args = ", ".join(json.dumps(v) for v in (you, ai, seed))
    game_id, uid = page.js(f"{_CREATE}({args})")
    page.goto(f"/{game_id}/")
    spawn(
        "opponent",
        [sys.executable, "-m", "scripts.play.opponent", BASE, game_id, OPPONENT, uid],
    )
    time.sleep(3)
    print("game", game_id)
