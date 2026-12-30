"""Play the human seat through real clicks until the game ends.

Land first, then anything castable, attack with all, then the main button.
A screenshot at every decision.
"""

from __future__ import annotations

import json
import time

from .page import Page


def play(page: Page, tag: str = "auto", limit: float = 1800) -> bool:
    """True when the game reached its end inside `limit` seconds."""
    start = time.time()
    clicks = 0
    tried: set[str] = set()
    turn = None
    unanswered = 0

    def click(what: str) -> bool:
        nonlocal clicks
        found = page.find(what)
        if not found:
            return False
        if found["covered"]:
            print("  COVERED", what, "by", found["covered"], flush=True)
        page.click_at(found["x"], found["y"])
        clicks += 1
        time.sleep(0.9)
        return True

    while time.time() - start < limit:
        state = page.state()
        buttons, waiting = state["buttons"], state["waiting"]
        if waiting == "over":
            page.shot(f"{tag}-end")
            seconds = time.time() - start
            result = state.get("game-over", "Game over")[:200]
            print(f"{result} clicks={clicks} seconds={seconds:.0f}", flush=True)
            return True
        board = _board(page)
        key = board["turn_number"]
        if key != turn:
            turn, tried = key, set()
            print(
                f"{time.time() - start:4.0f}s turn {key} | {state.get('my-life', '')}", flush=True
            )
        if "Stop" in buttons or waiting == "opponent":
            time.sleep(0.5)
        elif "decision-window" in state:
            page.shot(f"{tag}-decision-{clicks}")
            clicks += 1
            print("  decision:", state["decision-window"][:120], flush=True)
            click("All attack")
            if _answer(page):
                unanswered = 0
                _until_changed(page, state)
                continue
            # buttons are off while the page's own request is in flight
            unanswered += 1
            if unanswered > 60:
                print("  stuck on", state, flush=True)
                return False
            time.sleep(1)
        elif "casting-strip" in state:
            page.shot(f"{tag}-cast-{clicks}")
            if not click("strip-confirm") or "casting-strip" in page.state():
                targets = [c.replace(" *", "") for c in state.get("opp-creatures", [])]
                if targets:
                    click(targets[0])
                    click("strip-confirm")
            time.sleep(0.5)
            if "casting-strip" in page.state():
                click("strip-cancel")
        else:
            mine = (
                board["active_player"] == board["you"]
                and board["step"] in ("precombat_main", "postcombat_main")
                and not board["stack"]
            )
            if mine and (_crack(page, board, tried, click) or _act(page, state, tried, click)):
                continue
            click("main-button")
            _until_changed(page, state)
    print(f"NOT FINISHED after {limit:.0f}s, clicks={clicks}")
    return False


def _board(page: Page) -> dict:
    """The game as this seat reads it, for what the page does not say in words."""
    return page.js(
        """(async () => {
        const id = location.pathname.split("/")[1];
        const seat = JSON.parse(localStorage.getItem("mcm.games.v1")).find((g) => g.gameId === id);
        return (await fetch(`/api/games/${id}?uid=${seat.uid}`)).json();
        })()"""
    )


def _answer(page: Page) -> bool:
    """Pick cards until the confirm button lights up, else press whatever answers the question."""
    window = '[data-testid="decision-window"]'
    primary = f"{window} button.primary:enabled"
    pick = f"{window} [data-pick][aria-pressed=false]"
    if not page.visible(f"{window} [data-pick][aria-pressed=true]"):
        page.click_css(pick)
        time.sleep(0.4)
    for _ in range(10):
        if page.visible(primary) or not page.click_css(pick):
            break
        time.sleep(0.4)
    for selector in (
        primary,
        '[data-testid="main-button"]:enabled',
        f'{window} [data-testid^="decision-"]:not([data-testid="decision-fold"]):enabled',
    ):
        if page.click_css(selector):
            time.sleep(0.9)
            return True
    return False


def _until_changed(page: Page, before: dict) -> None:
    """Wait for the board to show the last click."""
    keys = ("waiting", "turn", "phase", "decision-window", "stack-row", "buttons")
    for _ in range(20):
        now = page.state()
        if any(now.get(k) != before.get(k) for k in keys):
            return
        time.sleep(0.5)


def _crack(page: Page, board: dict, tried: set[str], click) -> bool:
    """Sacrifice one fetch land: until then it makes no mana."""
    for card in board["battlefield"]:
        fetch = card["controller"] == board["you"] and "Land" in card["type_line"]
        if not fetch or "acrifice" not in (card.get("oracle_text") or "") or card["id"] in tried:
            continue
        tried.add(card["id"])
        click(card["id"])
        options = [b for b in page.state()["buttons"] if "Sacrifice" in b]
        if options:
            click(options[0])
        page.key("Escape")
        return True
    return False


def _act(page: Page, state: dict, tried: set[str], click) -> bool:
    """Play or cast one card of the hand not yet tried this turn."""
    for card in state.get("my-hand", []):
        name = card.replace(" *", "")
        if name in tried or not card.endswith(" *"):
            continue
        tried.add(name)
        click(name)
        options = [
            b
            for b in page.state()["buttons"]
            if b in ("Play", "Cast") or b.startswith(("Play ", "Cast "))
        ]
        if "menu-popup" in page.state() and options:
            click(options[0])
        print("  tried", json.dumps(name), flush=True)
        return True
    return False
