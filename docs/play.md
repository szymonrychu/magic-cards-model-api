# Play a game from the shell

For agents. No browser pane, no login, no model, no permission prompts. It runs the real UI in a
headless Chromium against a local api with an in-memory store, both bound to 127.0.0.1.

Needs `uv sync` done and a Chromium that is already installed: Playwright's browser cache, or
`CHROME_BIN=/path/to/chrome`. Nothing is installed for you.

## Whole game by itself

    mise run play:auto          # starts, plays one game to the end, stops; exit 1 if unfinished
    mise run play:auto 3600     # time limit in seconds (default 1800)

Screenshots are in `.play/shots/`.

## Step by step

    mise run play:up
    p() { uv run python -m scripts.play "$@"; }
    p new                                  # boros_energy vs dimir_control, seed 7
    p new izzet_prowess.txt eldrazi_ramp.txt 3
    p state                                # the board in about 10 lines
    p click "Marsh Flats"                  # card name, button text, data-testid or card id
    p click Play                           # prints only what changed
    p seq "Ragavan, Nimble Pilferer" Cast
    p wait                                 # until you are asked something
    p key F6                               # F2 Pass, F6 Pass until
    p size 844 390 mobile                  # 1440 900 to go back
    p shot board                           # prints the file path
    p js "document.body.dataset.waitingFor"   # me, decision, opponent or over
    p click pass                            # also pass-until, decision-confirm
    mise run play:down

In mobile mode the page loads again at every command, because the touch emulation ends with the
command and the page reloads when its pointer type changes. A half-made action (an open menu, a
cast being announced) is lost, so do each whole action in one `p seq`.

Logs: `.play/api.log`, `.play/chrome.log`, `.play/opponent.log`. Ports 8137 and 9337, override with
`PLAY_PORT` and `PLAY_CDP_PORT`.

The opponent is `scripts/play/opponent.py`, the repo's rule-based `BaselineSeat`. It plays lands,
casts its biggest affordable spell and attacks when safe. It never uses abilities.
