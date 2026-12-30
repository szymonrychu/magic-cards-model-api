# Play a game from the shell

For agents. No browser pane, no login, no model, no permission prompts. It runs the real UI in a
headless Chromium against a local api with an in-memory store, both bound to 127.0.0.1.

Needs `uv sync` and `mise run web:build` done and a Chromium that is already installed: Playwright's browser cache, or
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
    p click "Marsh Flats"                  # card name, button text, data-testid or card id; plays it
    p click main-button                    # the green button; prints only what changed
    p seq decision-confirm main-button
    p wait                                 # until you are asked something
    p key F6                               # F2 main button, F6 yields through the turn (opponent spells resolve)
    p size 844 390 mobile                  # 1440 900 to go back
    p shot board                           # prints the file path
    p js "document.title"                   # `p state` says `waiting`: me, decision, opponent or over
    p click pass-until                      # also more, strip-confirm, strip-cancel
    mise run play:down

Logs: `.play/api.log`, `.play/chrome.log`, `.play/opponent.log`. Ports 8137 and 9337, override with
`PLAY_PORT` and `PLAY_CDP_PORT`.

The opponent is `scripts/play/opponent.py`, the repo's rule-based `BaselineSeat`. It plays lands,
casts its biggest affordable spell and attacks when safe. It never uses abilities.
