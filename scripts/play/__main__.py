"""usage: python -m scripts.play COMMAND

up | down | new [YOUR_DECK OPP_DECK SEED] | auto [SECONDS]
state | wait | click NAME [INDEX] | seq NAME NAME ... | key KEY
shot NAME | size WIDTH HEIGHT [mobile] | goto PATH | js EXPRESSION
"""

from __future__ import annotations

import json
import sys
import time

from . import auto, game, server
from .page import Page

DECKS = ("boros_energy.txt", "dimir_control.txt", "7")


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    command, args = argv[0], argv[1:]
    if command == "down":
        server.down()
        return 0
    if command == "up":
        server.up()
        print(f"up: {server.BASE}")
        return 0
    if command == "auto":
        ours = not server.answers(f"{server.BASE}/api/health")
        try:
            server.up()
            page = Page()
            game.new(page, *DECKS)
            return 0 if auto.play(page, limit=float(args[0]) if args else 1800) else 1
        finally:
            print(f"screenshots: {server.RUN / 'shots'}")
            if ours:
                server.down()
    if not server.answers(f"{server.CDP}/json"):
        print("not running, start with: python -m scripts.play up")
        return 1
    page = Page()
    if command == "new":
        game.new(page, *(args + list(DECKS[len(args) :])))
    elif command == "goto":
        page.goto(args[0] if args else "/")
    elif command == "js":
        print(json.dumps(page.js(args[0]), indent=1))
        return 0
    elif command == "shot":
        print(page.shot(args[0]))
        return 0
    elif command == "size":
        page.size(int(args[0]), int(args[1]), len(args) > 2)
        return 0
    elif command == "key":
        page.key(args[0])
    elif command == "click":
        found = page.find(args[0], int(args[1]) if len(args) > 1 else 0)
        if not found:
            print("NOT FOUND")
        else:
            if found["covered"]:
                print("COVERED BY", found["covered"])
            page.click_at(found["x"], found["y"])
    elif command == "seq":
        for name in args:
            found = page.find(name)
            if not found:
                print("NOT FOUND", name)
                break
            if found["covered"]:
                print(name, "COVERED BY", found["covered"])
            page.click_at(found["x"], found["y"])
            time.sleep(1.2)
    elif command not in ("state", "wait"):
        print(__doc__)
        return 2
    if command in ("click", "seq", "wait", "key", "new"):
        time.sleep(0.8)
        page.settle()
    page.show(full=command == "state")
    return 0


sys.exit(main(sys.argv[1:]))
