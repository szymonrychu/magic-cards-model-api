"""The home network test build (`mise run lan:up`).

`opponents BASE_URL` runs beside the server and seats the scripted practice
opponent in every AI seat of every game, and in every seat named `PRACTICE`
(a seat that is no AI seat, so the server starts nothing for it). `address PORT UI` prints where to go.
No AI seat is ever started: the image has no `claude`.
"""

from __future__ import annotations

import socket
import subprocess
import sys
import time

import httpx

PRACTICE = "practice-opponent"


def opponents(base: str) -> None:
    running: dict[tuple[str, str], subprocess.Popen[bytes]] = {}
    while True:
        try:
            games = httpx.get(f"{base}/api/lobby/games", timeout=30).raise_for_status().json()
        except httpx.HTTPError as exc:
            print("error:", repr(exc)[:300], flush=True)
            time.sleep(5)
            continue
        live = {
            (game["game_id"], player): uid
            for game in games["games"]
            if not game["is_over"] and not game.get("unloadable")
            for player, uid in game["seats"].items()
            if player in game["agents"] or player == PRACTICE
        }
        for seat in running.keys() - live.keys():
            running.pop(seat).kill()
        for (game_id, player), uid in live.items():
            process = running.get((game_id, player))
            if process is None or process.poll() is not None:
                running[game_id, player] = subprocess.Popen(
                    [sys.executable, "-m", "scripts.play.opponent", base, game_id, player, uid]
                )
        time.sleep(2)


def own_address() -> str:
    """This machine's address on the network it reaches others through."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect(("192.0.2.1", 9))  # no packet is sent
        return probe.getsockname()[0]


def address(port: str, ui: str) -> None:
    url = f"http://{own_address()}:{port}/"
    print(f"\nOpen on a phone in the same network:  {url}")
    if ui == "web":
        print(f"A game page:                          {url}{'0' * 32}/")
    print(
        "\nWARNING: no login. Everyone on this network counts as the owner of every game, "
        "so the board setup routes are open to them without a key too, until you run "
        "`mise run lan:down`."
    )


if __name__ == "__main__":
    {"opponents": opponents, "address": address}[sys.argv[1]](*sys.argv[2:])
