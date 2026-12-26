"""Play the human seat through real clicks until the game ends.

Land first, then anything castable, attack with all, pass until. A screenshot at every decision.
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
        # one request at a time: a slow server would otherwise queue our clicks
        if page.js("document.body.classList.contains('busy')"):
            time.sleep(0.5)
            continue
        state = page.state()
        buttons, info = state["buttons"], state.get("turn-info", "")
        if "Game over" in state.get("prompt-box", ""):
            page.shot(f"{tag}-end")
            seconds = time.time() - start
            print(f"{state['prompt-box']} clicks={clicks} seconds={seconds:.0f}", flush=True)
            return True
        key = info.split("priority")[0]
        if key != turn:
            turn, tried = key, set()
            me = state.get("my-badge", "")[:20]
            print(f"{time.time() - start:4.0f}s {info} | {me}", flush=True)
        asked = (
            "decision-window" in state
            or "decision-popover" in state
            or page.visible("#prompt-box button:enabled")
        )
        if (
            "Stop" in buttons
            or not (buttons or asked)
            or ("priority you" not in info and not asked)
        ):
            time.sleep(0.5)
        elif asked and "casting-strip" not in state:
            page.shot(f"{tag}-decision-{clicks}")
            clicks += 1
            question = (state.get("decision-window") or state.get("decision-popover") or "")[:120]
            print("  decision:", question or state.get("prompt-box", "")[:120], flush=True)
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
            for _ in range(20):
                state = page.state()
                if "casting-strip" not in state or "Cast" in state["buttons"]:
                    break
                time.sleep(0.5)
            if "casting-strip" not in state:
                continue
            page.shot(f"{tag}-cast-{clicks}")
            if "Cast" in state["buttons"]:
                click("Cast")
            else:
                targets = [c.replace(" *", "") for c in state.get("opp-battlefield", [])]
                if targets:
                    click(targets[0])
            time.sleep(0.5)
            if "casting-strip" in page.state():
                click("Cancel")
        elif "Pass (confirm attackers)" in buttons or "Attack" in buttons:
            _attack(page)
            page.shot(f"{tag}-attack-{clicks}")
            click("pass") if "Attack" in buttons else click("Pass (confirm attackers)")
        elif "Pass (confirm blockers)" in buttons or "No block" in buttons:
            page.shot(f"{tag}-block-{clicks}")
            click("pass") if "No block" in buttons else click("Pass (confirm blockers)")
        else:
            main_phase = "active you" in info and state.get("step", "").startswith("MAIN")
            mine = main_phase and "stack-row" not in state
            if mine and (_crack(page, tried, click) or _act(page, state, tried, click)):
                continue
            if "stack-row" in state or not click("Pass until"):
                click("Pass")
            _until_changed(page, state)
    print(f"NOT FINISHED after {limit:.0f}s, clicks={clicks}")
    return False


def _answer(page: Page) -> bool:
    """Pick cards until the confirm button lights up, else press whatever answers the question."""
    primary = "#decision-window .dw-actions button.primary:enabled"
    pick = "#decision-window .dw-pick[aria-pressed=false]"
    if not page.visible("#decision-window .dw-pick[aria-pressed=true]"):
        page.click_css(pick)
        time.sleep(0.4)
    for _ in range(10):
        if page.visible(primary) or not page.click_css(pick):
            break
        time.sleep(0.4)
    for selector in (
        primary,
        "#decision-window .dw-actions button:enabled",
        "#decision-popover button:enabled",
        "#prompt-box button:enabled",
    ):
        if page.click_css(selector):
            time.sleep(0.9)
            return True
    return False


def _until_changed(page: Page, before: dict) -> None:
    """Wait for the board to show the last click. A click made while the page is still
    reading the board throws that read away, so a slow server would never catch up."""
    keys = ("turn-info", "step", "prompt-box", "decision-window", "decision-popover", "stack-row")
    for _ in range(60):
        now = page.state()
        if any(now.get(k) != before.get(k) for k in keys):
            return
        time.sleep(0.5)


def _attack(page: Page) -> None:
    ids = page.js(
        "[...document.querySelectorAll('#my-battlefield [data-card-id]')].map(e=>e.dataset.cardId)"
    )
    for card_id in ids:
        if found := page.find(card_id):
            page.click_at(found["x"], found["y"])
            time.sleep(0.3)
        if "popover" in page.state():
            page.key("Escape")


def _crack(page: Page, tried: set[str], click) -> bool:
    """Sacrifice one fetch land: until then it makes no mana."""
    ids = page.js(
        "[...document.querySelectorAll('#my-lands-cards [data-card-id]')].map(e=>e.dataset.cardId)"
    )
    for card_id in ids:
        if card_id in tried:
            continue
        tried.add(card_id)
        click(card_id)
        now = page.state()
        options = [b for b in now["buttons"] if "Sacrifice" in b]
        if "popover" in now and options and click(options[0]):
            return True
        page.key("Escape")
    return False


def _act(page: Page, state: dict, tried: set[str], click) -> bool:
    """Play or cast one card of the hand not yet tried this turn."""
    for card in state.get("my-hand", []):
        name = card.replace(" *", "")
        if name in tried:
            continue
        tried.add(name)
        click(name)
        now = page.state()
        options = [
            b for b in now["buttons"] if b in ("Play", "Cast") or b.startswith(("Play ", "Cast "))
        ]
        if "popover" in now and options and click(options[0]):
            print("  tried", json.dumps(name), page.state().get("toast", "")[:120], flush=True)
            return True
        page.key("Escape")
    return False
