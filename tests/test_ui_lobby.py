"""`ui/render/lobby.js`'s `mountLobby` against a fake DOM and a stubbed global
`fetch` - no fixture server, no library, the same "run the real shipped
module under Node" approach every other `test_ui_*.py` file uses.

`mountLobby` had no tests of its own before this whole-branch review. The one
covered here is its most basic promise: `loadBundledDecks` fires a
`GET /api/decks` and appends one `<option>` per name it gets back to
*both* seat pickers (`#you-bundled` and `#ai-bundled`) - the two-select
fan-out is the part worth pinning, since a one-select test would not catch a
regression that only wired one of them.
"""

from __future__ import annotations

from typing import Any

import pytest
from ui_node import requires_node, run_module

pytestmark = requires_node

# A DOM minimal enough for `lobby.js`'s own needs: it never goes through
# `dom.js`'s `h()` (no build step there either - `document.createElement`
# and direct `.value`/`.textContent` assignment, same as the classic script
# it was ported from), so this fake DOM stays plain rather than reusing the
# heavier `h()`-compatible one `test_ui_ribbon.py` needs - a getter-only
# `textContent` (that shape) would throw the moment `loadBundledDecks` does
# `opt.textContent = name` in strict-mode ES module code.
FAKE_DOM = """
class El {
  constructor(tag) {
    this.tagName = tag;
    this.children = [];
    this.attrs = {};
    this.listeners = {};
    this.value = "";
    this.textContent = "";
  }
  appendChild(c) { this.children.push(c); c.parentNode = this; return c; }
  setAttribute(k, v) { this.attrs[k] = v; if (k === "id") this.id = v; }
  addEventListener(type, fn) { this.listeners[type] = fn; }
  querySelector(sel) {
    if (!sel.startsWith("#")) return null;
    const id = sel.slice(1);
    const walk = (node) => {
      if (!node) return null;
      if (node.attrs && node.attrs.id === id) return node;
      for (const c of node.children || []) {
        const found = walk(c);
        if (found) return found;
      }
      return null;
    };
    return walk(this);
  }
}

globalThis.document = new El("#document");
document.createElement = (t) => new El(t);

function boxed(id) {
  const el = document.createElement("select");
  el.setAttribute("id", id);
  document.appendChild(el);
  return el;
}
"""


GAMES = [
    {
        "game_id": "g1",
        "players": ["you", "bot"],
        "turn_number": 3,
        "phase": "precombat_main",
        "is_over": False,
        "agents": {"bot": {"model": "opus", "effort": "max", "max_thinking_tokens": None}},
        "seats": {"you": "u1"},
        "created_at": "2026-09-08T12:00:00+00:00",
    }
]
SAVED = [{"gameId": "g1", "uid": "u1", "aiUid": "u2"}]


def test_lobby_rows_join_server_games_with_saved_seats() -> None:
    rows = run_module("lobby_model.js", "m.lobbyViewModel(games, saved)", games=GAMES, saved=SAVED)
    assert rows == [
        {
            "gameId": "g1",
            "opponent": "bot",
            "turn": 3,
            "phase": "precombat_main",
            "over": False,
            "archived": False,
            "unloadable": None,
            "recordedEnding": None,
            "endedAt": None,
            "createdAt": "2026-09-08T12:00:00+00:00",
            "postGameWork": False,
            "model": "opus",
            "effort": "max",
            "myUid": "u1",
            "aiUid": "u2",
        }
    ]


GAMES_MIXED = [
    {
        "game_id": "g1",
        "players": ["you", "bot"],
        "turn_number": 3,
        "phase": "precombat_main",
        "is_over": False,
        "agents": {"bot": {"model": "opus", "effort": "max", "max_thinking_tokens": None}},
        # Both of this browser's own uids can land in `seats` here - the
        # human seat "you" (u1) and the AI seat "bot" (u2), since
        # `refreshGames` sends both uids in its `?uids=` query and the
        # server includes every `seats` entry whose uid is in that list.
        # "bot" is listed first on purpose - the row must still name "you"
        # as `me` (via the saved entry's own `uid`), not "whichever key
        # comes first".
        "seats": {"bot": "u2", "you": "u1"},
    },
    {
        # A game this browser never saved and holds no seat uid in -
        # `lobbyViewModel` must drop it, never fall back to treating
        # `players[0]` as "the opponent".
        "game_id": "g2",
        "players": ["stranger1", "stranger2"],
        "turn_number": 1,
        "phase": "beginning",
        "is_over": False,
        "agents": {},
        "seats": {},
    },
]
SAVED_MIXED = [{"gameId": "g1", "uid": "u1", "aiUid": "u2"}]


def test_lobby_view_model_keeps_only_owned_games_and_names_the_right_opponent() -> None:
    rows = run_module(
        "lobby_model.js", "m.lobbyViewModel(games, saved)", games=GAMES_MIXED, saved=SAVED_MIXED
    )
    assert len(rows) == 1
    assert rows[0]["gameId"] == "g1"
    assert rows[0]["opponent"] == "bot"
    assert rows[0]["myUid"] == "u1"


# ---------------------------------------------------------------------------
# The "May not be fully supported" panel (flow 6, W2) - `renderValidation`
# tested directly, the same way `lobbyViewModel` is above: a plain object
# stands in for the DOM element, since the function only ever assigns its
# `innerHTML`.
# ---------------------------------------------------------------------------

VALID_RESULT_NO_WARNINGS = {
    "valid": True,
    "errors": [],
    "warnings": [],
    "mainboard_size": 60,
    "sideboard_size": 0,
    "support_warnings": [],
}

VALID_RESULT_WITH_WARNINGS = {
    "valid": True,
    "errors": [],
    "warnings": [],
    "mainboard_size": 60,
    "sideboard_size": 0,
    "support_warnings": [
        {
            "card": "Inscrutable Husk",
            "status": "silent",
            "clauses": [
                {
                    "text": "whenever this creature glimmers, frobnicate target zorblax",
                    "outcome": "silent",
                    "reason": "nothing in the engine reads this text",
                }
            ],
        },
        {"card": "Alhammarret's Archive", "status": "unaudited", "clauses": []},
    ],
}


def test_render_validation_shows_the_support_warnings_panel() -> None:
    html = run_module(
        "render/lobby.js",
        """
        (() => {
          const out = { innerHTML: "" };
          m.renderValidation(out, result);
          return out.innerHTML;
        })()
        """,
        result=VALID_RESULT_WITH_WARNINGS,
    )
    assert "May not be fully supported" in html
    assert "Inscrutable Husk" in html
    assert "glimmers" in html
    # `unaudited` renders as "likely not working" in its visible text - the
    # raw word only survives as a styling hook (`support-unaudited`, a CSS
    # class), never as something a person reads.
    assert "likely not working" in html
    assert ">unaudited<" not in html


def test_render_validation_hides_the_panel_with_no_support_warnings() -> None:
    """Empty state shows nothing: not an empty panel, no panel at all."""
    html = run_module(
        "render/lobby.js",
        """
        (() => {
          const out = { innerHTML: "" };
          m.renderValidation(out, result);
          return out.innerHTML;
        })()
        """,
        result=VALID_RESULT_NO_WARNINGS,
    )
    assert "support-warnings" not in html
    assert "May not be fully supported" not in html


def test_validate_and_report_renders_support_warnings_from_the_server() -> None:
    """End to end through the lobby's own validate button: `POST
    /api/decks/validate`'s `support_warnings` reaches the panel under
    `#you-validation`, the same div the legality lines render into.

    `mountLobby` also fires `loadBundledDecks` and `refreshGames` on mount -
    both hit the same stubbed `fetch` and get back a validation-shaped body
    they cannot use, but both already swallow their own errors
    (`.catch(console.error)`), so neither one disturbs the validate button's
    own click handler this test actually drives.
    """
    result = run_module(
        "render/lobby.js",
        FAKE_DOM
        + """
        (async () => {
          const text = document.createElement("textarea");
          text.setAttribute("id", "you-text");
          text.value = "60 Mountain";
          document.appendChild(text);
          const out = document.createElement("div");
          out.setAttribute("id", "you-validation");
          document.appendChild(out);
          const btn = document.createElement("button");
          btn.setAttribute("id", "you-validate");
          document.appendChild(btn);

          globalThis.fetch = async () => ({
            ok: true,
            status: 200,
            json: async () => result,
          });

          m.mountLobby(document, { get: () => ({}), set: () => {}, subscribe: () => () => {} }, {
            startGame: () => {},
          });
          btn.listeners.click();
          await new Promise((resolve) => setTimeout(resolve, 20));
          return out.innerHTML;
        })()
        """,
        result=VALID_RESULT_WITH_WARNINGS,
    )
    assert "May not be fully supported" in result
    assert "Inscrutable Husk" in result


def test_mount_lobby_populates_both_bundled_deck_selects() -> None:
    result = run_module(
        "render/lobby.js",
        FAKE_DOM
        + """
        (async () => {
          const you = boxed("you-bundled");
          const ai = boxed("ai-bundled");

          const fetchCalls = [];
          globalThis.fetch = async (path) => {
            fetchCalls.push(path);
            return {
              ok: true,
              status: 200,
              json: async () => ({ decks: ["Modern Burn", "Modern Affinity"] }),
            };
          };

          const store = { get: () => ({}), set: () => {}, subscribe: () => () => {} };
          m.mountLobby(document, store, { startGame: () => {} });
          // `loadBundledDecks` is fired inside `mountLobby` without being
          // awaited (see that module's own comment on why) - give its
          // promise chain a tick to land before reading the selects back.
          await new Promise((resolve) => setTimeout(resolve, 20));

          return {
            fetchCalls,
            you: you.children.map((o) => ({ value: o.value, text: o.textContent })),
            ai: ai.children.map((o) => ({ value: o.value, text: o.textContent })),
          };
        })()
        """,
    )
    # `/api/lobby/games` rides along because `mountLobby` also refreshes the
    # games table, and it now asks the server even with `mcm.games.v1` empty
    # (it used to short-circuit to an empty table, which is exactly why a
    # second computer saw nothing - see `refreshGames`). The subject of this
    # test is the two deck selects; the game-list call is asserted properly
    # in `test_the_lobby_asks_the_server_even_with_nothing_saved` below.
    assert result["fetchCalls"] == ["/api/decks", "/api/lobby/games"]
    expected = [
        {"value": "Modern Burn", "text": "Modern Burn"},
        {"value": "Modern Affinity", "text": "Modern Affinity"},
    ]
    assert result["you"] == expected
    assert result["ai"] == expected


def test_lobby_table_renders_a_row_and_end_ends_the_game() -> None:
    """`mountLobby` reads `mcm.games.v1`, joins it against
    `GET /api/lobby/games?uids=...` through `lobbyViewModel`, and renders one
    `<tr>` per row into `#games-tbody`. Clicking a row's End button calls
    `DELETE /api/lobby/games/{id}?uid=<my seat uid>`.

    End used to *drop* the row from `mcm.games.v1`. It now keeps it, stamped
    `endedAt`, and the row re-renders as an ended one - because `DELETE` is a
    soft delete (`games.archived_at`) whose entire purpose is that a finished
    game stays reviewable, and `GET .../review` needs a seat uid that only
    this browser ever held. Dropping the entry made the server's archive
    unreachable forever. The row's own Forget button drops it when a person
    means to."""
    result = run_module(
        "render/lobby.js",
        FAKE_DOM
        + """
        (async () => {
          const table = document.createElement("table");
          table.setAttribute("id", "games-table");
          const tbody = document.createElement("tbody");
          tbody.setAttribute("id", "games-tbody");
          table.appendChild(tbody);
          document.appendChild(table);

          const storageData = { "mcm.games.v1": JSON.stringify(saved) };
          globalThis.localStorage = {
            getItem: (k) => (k in storageData ? storageData[k] : null),
            setItem: (k, v) => { storageData[k] = v; },
            removeItem: (k) => { delete storageData[k]; },
          };

          const fetchCalls = [];
          globalThis.fetch = async (path, opts) => {
            const method = (opts && opts.method) || "GET";
            fetchCalls.push(`${method} ${path}`);
            if (path.startsWith("/api/decks")) {
              return { ok: true, status: 200, json: async () => ({ decks: [] }) };
            }
            if (method === "DELETE") {
              return { ok: true, status: 200, json: async () => ({ deleted: true }) };
            }
            return { ok: true, status: 200, json: async () => ({ games }) };
          };

          const store = { get: () => ({}), set: () => {}, subscribe: () => () => {} };
          m.mountLobby(document, store, { startGame: () => {} });
          await new Promise((resolve) => setTimeout(resolve, 20));

          const rowText = tbody.children[0].children.map((td) => td.textContent);
          const actionsCell = tbody.children[0].children[tbody.children[0].children.length - 1];
          const endBtn = actionsCell.children[1];
          endBtn.listeners.click();
          await new Promise((resolve) => setTimeout(resolve, 20));

          return {
            fetchCalls,
            rowText,
            rowCountAfter: tbody.children.length,
            savedAfter: JSON.parse(storageData["mcm.games.v1"] || "[]"),
          };
        })()
        """,
        games=GAMES,
        saved=SAVED,
    )
    assert "GET /api/lobby/games?uids=u1%2Cu2" in result["fetchCalls"]
    assert result["rowText"][0] == "bot"
    assert result["rowText"][5] == "playing"
    assert "DELETE /api/lobby/games/g1?uid=u1" in result["fetchCalls"]
    assert result["rowCountAfter"] == 1
    assert len(result["savedAfter"]) == 1
    kept = result["savedAfter"][0]
    assert kept["gameId"] == "g1"
    assert kept["uid"] == "u1", "the seat uid the review needs must survive End"
    assert kept["opponent"] == "bot"
    assert kept["endedAt"]


def test_lobby_end_keeps_the_row_when_the_server_refuses_the_delete() -> None:
    """A refused (non-2xx) `DELETE` must not drop the row from `mcm.games.v1`
    or the table - only a `DELETE` the server actually agreed to may do
    either. The refusal's message lands in `#start-error` instead."""
    result = run_module(
        "render/lobby.js",
        FAKE_DOM
        + """
        (async () => {
          const table = document.createElement("table");
          table.setAttribute("id", "games-table");
          const tbody = document.createElement("tbody");
          tbody.setAttribute("id", "games-tbody");
          table.appendChild(tbody);
          document.appendChild(table);
          const errEl = document.createElement("div");
          errEl.setAttribute("id", "start-error");
          document.appendChild(errEl);

          const storageData = { "mcm.games.v1": JSON.stringify(saved) };
          globalThis.localStorage = {
            getItem: (k) => (k in storageData ? storageData[k] : null),
            setItem: (k, v) => { storageData[k] = v; },
            removeItem: (k) => { delete storageData[k]; },
          };

          const fetchCalls = [];
          globalThis.fetch = async (path, opts) => {
            const method = (opts && opts.method) || "GET";
            fetchCalls.push(`${method} ${path}`);
            if (path.startsWith("/api/decks")) {
              return { ok: true, status: 200, json: async () => ({ decks: [] }) };
            }
            if (method === "DELETE") {
              return {
                ok: false,
                status: 404,
                json: async () => ({ detail: "that uid is no seat in this game" }),
              };
            }
            return { ok: true, status: 200, json: async () => ({ games }) };
          };

          const store = { get: () => ({}), set: () => {}, subscribe: () => () => {} };
          m.mountLobby(document, store, { startGame: () => {} });
          await new Promise((resolve) => setTimeout(resolve, 20));

          const actionsCell = tbody.children[0].children[tbody.children[0].children.length - 1];
          const endBtn = actionsCell.children[1];
          endBtn.listeners.click();
          await new Promise((resolve) => setTimeout(resolve, 20));

          return {
            rowCountAfter: tbody.children.length,
            savedAfter: JSON.parse(storageData["mcm.games.v1"] || "[]"),
            errorText: errEl.textContent,
          };
        })()
        """,
        games=GAMES,
        saved=SAVED,
    )
    assert result["rowCountAfter"] == 1
    assert result["savedAfter"] == SAVED
    assert "that uid is no seat in this game" in result["errorText"]


# ------------------------------------------------------- the review's door --
#
# The post-game review is only reachable from the lobby, and only for a game
# that is finished - a live game's plans and reasoning are hidden information
# about how a seat intends to play, so the door itself is the first gate and
# the endpoint's own 409 is the second.

GAMES_OVER = [
    {
        "game_id": "g1",
        "players": ["you", "bot"],
        "turn_number": 11,
        "phase": "postcombat_main",
        "is_over": True,
        "agents": {"bot": {"model": "opus", "effort": "max", "max_thinking_tokens": None}},
        "seats": {"you": "u1"},
    }
]


def test_a_game_the_server_no_longer_lists_stays_in_the_table_as_an_ended_one() -> None:
    """`DELETE /api/lobby/games/{id}` soft-deletes (`games.archived_at`) so a
    finished game stays reviewable - which is worth nothing if the browser
    throws away the seat uid the review needs. An ended game keeps its row,
    marked, with the opponent's name it was saved with."""
    rows = run_module(
        "lobby_model.js",
        "m.lobbyViewModel(games, saved)",
        games=[],
        saved=[
            {
                "gameId": "g1",
                "uid": "u1",
                "aiUid": "u2",
                "endedAt": "2026-09-08T20:00:00Z",
                "opponent": "bot",
            }
        ],
    )
    assert len(rows) == 1
    assert rows[0]["gameId"] == "g1"
    assert rows[0]["archived"] is True
    assert rows[0]["over"] is True
    assert rows[0]["opponent"] == "bot"
    assert rows[0]["myUid"] == "u1"


def test_a_live_game_is_not_marked_archived() -> None:
    rows = run_module("lobby_model.js", "m.lobbyViewModel(games, saved)", games=GAMES, saved=SAVED)
    assert rows[0]["archived"] is False


def test_a_finished_game_offers_show_thinking_and_a_live_one_does_not() -> None:
    """The entry point, and the gate on it: the button exists only on a row
    the lobby already knows is over, and it hands the review the game's id
    and this browser's own seat uid."""
    result = run_module(
        "render/lobby.js",
        FAKE_DOM
        + """
        (async () => {
          const tbody = document.createElement("tbody");
          tbody.setAttribute("id", "games-tbody");
          document.appendChild(tbody);

          const storageData = { "mcm.games.v1": JSON.stringify(saved) };
          globalThis.localStorage = {
            getItem: (k) => (k in storageData ? storageData[k] : null),
            setItem: (k, v) => { storageData[k] = v; },
            removeItem: (k) => { delete storageData[k]; },
          };
          globalThis.fetch = async (path) => {
            if (path.startsWith("/api/decks")) {
              return { ok: true, status: 200, json: async () => ({ decks: [] }) };
            }
            return { ok: true, status: 200, json: async () => ({ games }) };
          };

          const shown = [];
          const store = { get: () => ({}), set: () => {}, subscribe: () => () => {} };
          m.mountLobby(document, store, { startGame: () => {}, showReplay: (r) => shown.push(r) });
          await new Promise((resolve) => setTimeout(resolve, 20));

          const cell = tbody.children[0].children[tbody.children[0].children.length - 1];
          const labels = cell.children.map((b) => b.textContent);
          const review = cell.children.find((b) => b.textContent === "Replay");
          if (review) review.listeners.click();
          return { labels, shown };
        })()
        """,
        games=GAMES_OVER,
        saved=SAVED,
    )
    assert "Replay" in result["labels"]
    assert result["shown"] == [{"gameId": "g1", "uid": "u1"}]

    live = run_module(
        "render/lobby.js",
        FAKE_DOM
        + """
        (async () => {
          const tbody = document.createElement("tbody");
          tbody.setAttribute("id", "games-tbody");
          document.appendChild(tbody);
          const storageData = { "mcm.games.v1": JSON.stringify(saved) };
          globalThis.localStorage = {
            getItem: (k) => (k in storageData ? storageData[k] : null),
            setItem: (k, v) => { storageData[k] = v; },
            removeItem: (k) => { delete storageData[k]; },
          };
          globalThis.fetch = async (path) => {
            if (path.startsWith("/api/decks")) {
              return { ok: true, status: 200, json: async () => ({ decks: [] }) };
            }
            return { ok: true, status: 200, json: async () => ({ games }) };
          };
          const store = { get: () => ({}), set: () => {}, subscribe: () => () => {} };
          m.mountLobby(document, store, { startGame: () => {}, showReplay: () => {} });
          await new Promise((resolve) => setTimeout(resolve, 20));
          const cell = tbody.children[0].children[tbody.children[0].children.length - 1];
          return cell.children.map((b) => b.textContent);
        })()
        """,
        games=GAMES,
        saved=SAVED,
    )
    assert "Replay" not in live, (
        "a live game must never offer the review - it would hand one seat the other's plan mid-game"
    )


# A game the server lists but says this build cannot decode: `unloadable`
# carries the engine's own refusal, and every board-derived scalar is at its
# unknown value, exactly as `decks_api.LobbyGameSummary` describes.
GAMES_UNLOADABLE = [
    {
        "game_id": "g1",
        "players": ["you", "bot"],
        "turn_number": None,
        "phase": None,
        "is_over": False,
        "agents": {"bot": {"model": "opus", "effort": "max", "max_thinking_tokens": None}},
        "seats": {"you": "u1"},
        "unloadable": (
            "Game snapshot was written at schema_version=3, but this build "
            "decodes schema_version=5."
        ),
    }
]


def test_the_view_model_carries_the_reason_a_game_cannot_be_opened() -> None:
    rows = run_module(
        "lobby_model.js",
        "m.lobbyViewModel(games, saved)",
        games=GAMES_UNLOADABLE,
        saved=SAVED,
    )
    assert len(rows) == 1
    assert rows[0]["unloadable"] == GAMES_UNLOADABLE[0]["unloadable"]
    assert rows[0]["gameId"] == "g1"
    assert rows[0]["opponent"] == "bot", (
        "a game that cannot be decoded must still name who was playing it"
    )
    loadable = run_module(
        "lobby_model.js", "m.lobbyViewModel(games, saved)", games=GAMES, saved=SAVED
    )
    assert loadable[0]["unloadable"] is None


def test_an_unopenable_game_offers_end_but_never_open() -> None:
    """Open would only ever get a 409 back (`app._game_unloadable`), and the
    one action that helps is End - which is also what frees the slot the row
    still counts against (`_live_ui_game_ids`)."""
    result = run_module(
        "render/lobby.js",
        FAKE_DOM
        + """
        (async () => {
          const tbody = document.createElement("tbody");
          tbody.setAttribute("id", "games-tbody");
          document.appendChild(tbody);
          const storageData = { "mcm.games.v1": JSON.stringify(saved) };
          globalThis.localStorage = {
            getItem: (k) => (k in storageData ? storageData[k] : null),
            setItem: (k, v) => { storageData[k] = v; },
            removeItem: (k) => { delete storageData[k]; },
          };
          globalThis.fetch = async (path) => {
            if (path.startsWith("/api/decks")) {
              return { ok: true, status: 200, json: async () => ({ decks: [] }) };
            }
            return { ok: true, status: 200, json: async () => ({ games }) };
          };
          const store = { get: () => ({}), set: () => {}, subscribe: () => () => {} };
          m.mountLobby(document, store, { startGame: () => {}, showReplay: () => {} });
          await new Promise((resolve) => setTimeout(resolve, 20));
          const cells = tbody.children[0].children;
          const actions = cells[cells.length - 1];
          const stateCell = cells[cells.length - 2];
          return {
            labels: actions.children.map((b) => b.textContent),
            state: stateCell.textContent,
            title: stateCell.attrs.title || null,
          };
        })()
        """,
        games=GAMES_UNLOADABLE,
        saved=SAVED,
    )
    assert result["labels"] == ["End"], (
        "Open on a game this build cannot decode only ever answers 409 - offer End, "
        f"got {result['labels']}"
    )
    assert result["state"] == "unopenable"
    assert result["title"] == GAMES_UNLOADABLE[0]["unloadable"], (
        "the reason must be readable in the lobby, not only in the payload"
    )


# ---------------------------------------------------------------------------
# cross-device: the owner arrives on a second computer with empty storage
# ---------------------------------------------------------------------------
#
# "User must be able to start a game on one computer and finish on the other."
# The server half is `decks_api.list_lobby_games` handing the *owner* the full
# `seats` map (`tests/test_lobby_cross_device.py`); this is the browser half.
# A fresh browser has nothing in `mcm.games.v1`, so `saved` is empty and every
# uid in the row comes from the server - which means `lobbyViewModel` can no
# longer lean on a saved entry to know which of the two seats is the human's.

#: One server row as the *owner* now receives it: both seats, no saved entry
#: anywhere. "bot" is listed first on purpose - the human seat must be picked
#: because it is the one with no agent, never because of key order.
GAMES_OWNED = [
    {
        "game_id": "g1",
        "players": ["you", "bot"],
        "turn_number": 3,
        "phase": "precombat_main",
        "is_over": False,
        "agents": {"bot": {"model": "opus", "effort": "max", "max_thinking_tokens": None}},
        "seats": {"bot": "u2", "you": "u1"},
    }
]


def test_an_owned_row_with_nothing_saved_still_renders_and_is_playable() -> None:
    """The defect, at the view-model level: a second computer holds no saved
    entry for this game at all, so the row exists only because the server said
    the logged-in user owns it. It must render (not be filtered out as "some
    other browser's game") and must carry a real `myUid`, or Open is dead."""
    rows = run_module("lobby_model.js", "m.lobbyViewModel(games, [])", games=GAMES_OWNED)
    assert len(rows) == 1
    assert rows[0]["gameId"] == "g1"
    assert rows[0]["myUid"] == "u1", "the human seat's uid, not the AI's"
    assert rows[0]["aiUid"] == "u2"
    assert rows[0]["opponent"] == "bot"
    assert rows[0]["model"] == "opus"


def test_the_human_seat_is_the_one_with_no_agent_not_the_first_key() -> None:
    """How "my seat" is told from the AI's with nothing saved: the row already
    carries `agents`, keyed by player name, so the seat that is *not* in it is
    the human's. Key order is the server's dict iteration order and says
    nothing - here the AI seat comes first, and picking it would put the
    player in the bot's seat."""
    rows = run_module("lobby_model.js", "m.lobbyViewModel(games, [])", games=GAMES_OWNED)
    assert rows[0]["myUid"] != "u2"
    assert rows[0]["myUid"] == "u1"


HUMAN_VS_HUMAN = [
    {
        "game_id": "g1",
        "players": ["alice", "bob"],
        "turn_number": 1,
        "phase": "beginning",
        "is_over": False,
        # No AI seat at all: `agents` is empty, so "the seat with no agent"
        # matches both. This must still produce a usable row rather than
        # throw or hand back a null uid.
        "agents": {},
        "seats": {"alice": "u1", "bob": "u2"},
    }
]


def test_a_human_vs_human_owned_row_still_gets_a_uid_and_no_ai_uid() -> None:
    rows = run_module("lobby_model.js", "m.lobbyViewModel(games, [])", games=HUMAN_VS_HUMAN)
    assert len(rows) == 1
    assert rows[0]["myUid"] in ("u1", "u2")
    assert rows[0]["opponent"] in ("alice", "bob")
    assert rows[0]["aiUid"] is None, "there is no AI seat to (re)start in this game"


def test_a_saved_uid_still_wins_over_the_no_agent_heuristic() -> None:
    """The pre-existing rule is unchanged where a saved entry exists: this
    browser's own `uid` names its seat, even if that seat happens to be the
    AI's (a browser that started the game holds both uids)."""
    rows = run_module(
        "lobby_model.js",
        "m.lobbyViewModel(games, saved)",
        games=GAMES_OWNED,
        saved=[{"gameId": "g1", "uid": "u2", "aiUid": "u1"}],
    )
    assert rows[0]["myUid"] == "u2"
    assert rows[0]["aiUid"] == "u1"


def test_the_lobby_asks_the_server_even_with_nothing_saved() -> None:
    """`refreshGames` used to skip the network entirely when `mcm.games.v1`
    was empty and render an empty table - which is precisely why a second
    computer saw nothing. It must always ask, and with no `uids` parameter
    when it holds none, so the server can answer from the bearer token."""
    result = run_module(
        "render/lobby.js",
        FAKE_DOM
        + """
        (async () => {
          const table = document.createElement("table");
          table.setAttribute("id", "games-table");
          const tbody = document.createElement("tbody");
          tbody.setAttribute("id", "games-tbody");
          table.appendChild(tbody);
          document.appendChild(table);

          const storageData = {};
          globalThis.localStorage = {
            getItem: (k) => (k in storageData ? storageData[k] : null),
            setItem: (k, v) => { storageData[k] = v; },
            removeItem: (k) => { delete storageData[k]; },
          };

          const fetchCalls = [];
          globalThis.fetch = async (path, opts) => {
            const method = (opts && opts.method) || "GET";
            fetchCalls.push(`${method} ${path}`);
            if (path.startsWith("/api/decks")) {
              return { ok: true, status: 200, json: async () => ({ decks: [] }) };
            }
            return { ok: true, status: 200, json: async () => ({ games }) };
          };

          const opened = [];
          const store = { get: () => ({}), set: () => {}, subscribe: () => () => {} };
          m.mountLobby(document, store, { startGame: (t) => opened.push(t) });
          await new Promise((resolve) => setTimeout(resolve, 20));

          const actionsCell = tbody.children[0].children[tbody.children[0].children.length - 1];
          actionsCell.children[0].listeners.click();

          return { fetchCalls, rowCount: tbody.children.length, opened };
        })()
        """,
        games=GAMES_OWNED,
    )
    assert "GET /api/lobby/games" in result["fetchCalls"], (
        "with nothing saved the lobby must still ask the server, and without "
        f"a uids parameter - calls were {result['fetchCalls']}"
    )
    assert result["rowCount"] == 1, "the owner's row must render on a fresh browser"
    assert result["opened"] == [{"game_id": "g1", "uid": "u1", "aiUid": "u2"}], (
        "Open must hand the game screen the server-supplied uid"
    )


# The same row, for a game the ledger records as having ended
# (`decks_api.LobbyGameSummary.recorded_ending`). The board is still
# undecodable and still unopenable - but the review of it reads, rebuilt
# from that same ledger, so the door to it must be here.
GAMES_UNLOADABLE_ENDED = [{**GAMES_UNLOADABLE[0], "recorded_ending": 191}]


def test_the_view_model_carries_the_ledgers_record_of_an_ending() -> None:
    rows = run_module(
        "lobby_model.js",
        "m.lobbyViewModel(games, saved)",
        games=GAMES_UNLOADABLE_ENDED,
        saved=SAVED,
    )
    assert rows[0]["recordedEnding"] == 191
    plain = run_module(
        "lobby_model.js", "m.lobbyViewModel(games, saved)", games=GAMES_UNLOADABLE, saved=SAVED
    )
    assert plain[0]["recordedEnding"] is None


def _actions_for(games: list[dict[str, Any]]) -> dict[str, Any]:
    return run_module(
        "render/lobby.js",
        FAKE_DOM
        + """
        (async () => {
          const tbody = document.createElement("tbody");
          tbody.setAttribute("id", "games-tbody");
          document.appendChild(tbody);
          const storageData = { "mcm.games.v1": JSON.stringify(saved) };
          globalThis.localStorage = {
            getItem: (k) => (k in storageData ? storageData[k] : null),
            setItem: (k, v) => { storageData[k] = v; },
            removeItem: (k) => { delete storageData[k]; },
          };
          globalThis.fetch = async (path) => {
            if (path.startsWith("/api/decks")) {
              return { ok: true, status: 200, json: async () => ({ decks: [] }) };
            }
            return { ok: true, status: 200, json: async () => ({ games }) };
          };
          const shown = [];
          const store = { get: () => ({}), set: () => {}, subscribe: () => () => {} };
          m.mountLobby(document, store, { startGame: () => {}, showReplay: (r) => shown.push(r) });
          await new Promise((resolve) => setTimeout(resolve, 20));
          const cells = tbody.children[0].children;
          const actions = cells[cells.length - 1];
          const review = actions.children.find((b) => b.textContent === "Replay");
          if (review) review.listeners.click();
          return {
            labels: actions.children.map((b) => b.textContent),
            reviewTitle: review ? review.title || review.attrs.title || null : null,
            shown,
          };
        })()
        """,
        games=games,
        saved=SAVED,
    )


def test_an_unopenable_game_the_ledger_says_ended_still_offers_its_review() -> None:
    """The defect this pins: a game somebody played to the end became
    unreachable the day the engine's schema moved. The board is still
    undecodable and Open is still withheld - but `GET .../review` rebuilds
    the whole reading from the ledger, so hiding the door would be hiding a
    page that works."""
    result = _actions_for(GAMES_UNLOADABLE_ENDED)
    assert result["labels"] == ["End", "Replay"], result["labels"]
    assert result["shown"] == [{"gameId": "g1", "uid": "u1"}]
    assert "ledger" in (result["reviewTitle"] or "").lower(), (
        "the button must say what it will show - a reading rebuilt from the "
        f"ledger, not a final board - got {result['reviewTitle']!r}"
    )


def test_an_unopenable_game_with_no_recorded_ending_offers_no_review_button() -> None:
    """Nothing establishes that this game is finished: not the board (it
    cannot be read) and not the ledger. A review of a game still being played
    would hand one seat the other's plan, and the route refuses it - so there
    is no button here to press, rather than one that 409s."""
    result = _actions_for(GAMES_UNLOADABLE)
    assert result["labels"] == ["End"]
    assert result["shown"] == []


# --------------------------------------------------------------------------
# telling two games apart: a short game id, a relative timestamp, and
# newest-first ordering (see magic_cards_model_api.decks_api.
# list_lobby_games for the server half of the ordering fix)
# --------------------------------------------------------------------------


def test_short_game_id_is_the_first_eight_hex_chars() -> None:
    """The lobby row's disambiguator is the same prefix a human already sees
    in server logs and URLs - `game_id` is a bare `uuid4().hex`
    (`app.py`'s own docstring), so the first 8 chars is a short, stable slice
    of the real id, not a fabricated label."""
    assert (
        run_module("lobby_model.js", "m.shortGameId(id)", id="045634daabcffa11beef00112233445")
        == "045634da"
    )


def test_short_game_id_handles_a_missing_id() -> None:
    assert run_module("lobby_model.js", "m.shortGameId(id)", id=None) == "-"


def _iso_ms_before(now_ms: int, delta_ms: int) -> str:
    from datetime import UTC, datetime

    return datetime.fromtimestamp((now_ms - delta_ms) / 1000, tz=UTC).isoformat()


def test_relative_time_buckets() -> None:
    """Pure and deterministic: `nowMs` is passed explicitly rather than read
    from the wall clock, so this pins exact wording without being sensitive
    to when the test happens to run."""
    now = 1_800_000_000_000  # an arbitrary fixed instant, ms since epoch
    assert run_module("lobby_model.js", "m.relativeTime(iso, now)", iso=None, now=now) is None
    assert (
        run_module("lobby_model.js", "m.relativeTime(iso, now)", iso="not-a-date", now=now) is None
    )
    assert (
        run_module(
            "lobby_model.js",
            "m.relativeTime(iso, now)",
            iso=_iso_ms_before(now, 5_000),
            now=now,
        )
        == "just now"
    )
    assert (
        run_module(
            "lobby_model.js",
            "m.relativeTime(iso, now)",
            iso=_iso_ms_before(now, 3 * 60_000),
            now=now,
        )
        == "3m ago"
    )
    assert (
        run_module(
            "lobby_model.js",
            "m.relativeTime(iso, now)",
            iso=_iso_ms_before(now, 2 * 3_600_000),
            now=now,
        )
        == "2h ago"
    )
    assert (
        run_module(
            "lobby_model.js",
            "m.relativeTime(iso, now)",
            iso=_iso_ms_before(now, 5 * 86_400_000),
            now=now,
        )
        == "5d ago"
    )
    # Past the 30-day bucket, an absolute date rather than "40d ago" - by
    # that point "how long ago" is no longer the useful question.
    forty_days_iso = _iso_ms_before(now, 40 * 86_400_000)
    expected_date = forty_days_iso[:10]
    assert (
        run_module("lobby_model.js", "m.relativeTime(iso, now)", iso=forty_days_iso, now=now)
        == expected_date
    )
    # Clock skew (a timestamp that is technically in the future) must not
    # read as a negative duration - it reads the same as "just now".
    assert (
        run_module(
            "lobby_model.js",
            "m.relativeTime(iso, now)",
            iso=_iso_ms_before(now, -10_000),
            now=now,
        )
        == "just now"
    )


def test_row_timestamp_prefers_created_at_falls_back_to_ended_at() -> None:
    """The single "when" a row can show: `createdAt` for a live/listed row,
    `endedAt` for one only `mcm.games.v1` still remembers (the server no
    longer lists an archived game, so it never carries a `created_at`)."""
    assert (
        run_module(
            "lobby_model.js",
            "m.rowTimestamp(row)",
            row={"createdAt": "2026-09-01T00:00:00Z", "endedAt": "2026-09-05T00:00:00Z"},
        )
        == "2026-09-01T00:00:00Z"
    )
    assert (
        run_module(
            "lobby_model.js",
            "m.rowTimestamp(row)",
            row={"createdAt": None, "endedAt": "2026-09-05T00:00:00Z"},
        )
        == "2026-09-05T00:00:00Z"
    )
    assert (
        run_module(
            "lobby_model.js", "m.rowTimestamp(row)", row={"createdAt": None, "endedAt": None}
        )
        is None
    )


def test_ended_rows_sort_newest_ended_first() -> None:
    """Two browser-ended games this server no longer lists must still read
    newest-first, same as the live rows above them - `lobbyViewModel` sorts
    them by `endedAt` itself since the server has nothing left to sort."""
    saved = [
        {
            "gameId": "old",
            "uid": "u1",
            "aiUid": "u2",
            "opponent": "bot",
            "endedAt": "2026-09-01T00:00:00Z",
        },
        {
            "gameId": "new",
            "uid": "u3",
            "aiUid": "u4",
            "opponent": "bot",
            "endedAt": "2026-09-08T00:00:00Z",
        },
    ]
    rows = run_module("lobby_model.js", "m.lobbyViewModel(games, saved)", games=[], saved=saved)
    assert [r["gameId"] for r in rows] == ["new", "old"]


def test_lobby_row_carries_the_server_created_at() -> None:
    rows = run_module("lobby_model.js", "m.lobbyViewModel(games, saved)", games=GAMES, saved=SAVED)
    assert rows[0]["createdAt"] == "2026-09-08T12:00:00+00:00"


def test_the_games_table_shows_a_short_id_and_a_populated_started_cell() -> None:
    """The row-level regression this whole defect traces to: two games
    against the same opponent on the same decks used to render identically.
    A short, stable id and a populated timestamp cell are what tell them
    apart now."""
    games_with_id = [{**GAMES[0], "game_id": "045634daabcffa11beef00112233445"}]
    saved_for_id = [{"gameId": "045634daabcffa11beef00112233445", "uid": "u1", "aiUid": "u2"}]
    result = run_module(
        "render/lobby.js",
        FAKE_DOM
        + """
        (async () => {
          const table = document.createElement("table");
          table.setAttribute("id", "games-table");
          const tbody = document.createElement("tbody");
          tbody.setAttribute("id", "games-tbody");
          table.appendChild(tbody);
          document.appendChild(table);
          const storageData = { "mcm.games.v1": JSON.stringify(saved) };
          globalThis.localStorage = {
            getItem: (k) => (k in storageData ? storageData[k] : null),
            setItem: (k, v) => { storageData[k] = v; },
            removeItem: (k) => { delete storageData[k]; },
          };
          globalThis.fetch = async (path) => {
            if (path.startsWith("/api/decks")) {
              return { ok: true, status: 200, json: async () => ({ decks: [] }) };
            }
            return { ok: true, status: 200, json: async () => ({ games }) };
          };
          const store = { get: () => ({}), set: () => {}, subscribe: () => () => {} };
          m.mountLobby(document, store, { startGame: () => {} });
          await new Promise((resolve) => setTimeout(resolve, 20));
          const cells = tbody.children[0].children;
          const gameCell = cells[1];
          const startedCell = cells[2];
          const stateCell = cells[cells.length - 2];
          return {
            rowText: cells.map((td) => td.textContent),
            gameTitle: gameCell.attrs.title || null,
            startedTitle: startedCell.attrs.title || null,
            stateClass: stateCell.className || null,
          };
        })()
        """,
        games=games_with_id,
        saved=saved_for_id,
    )
    assert result["rowText"][1] == "045634da"
    assert result["gameTitle"] == "045634daabcffa11beef00112233445"
    assert result["rowText"][2] != "-"
    assert result["startedTitle"] and "2026-09-08" in result["startedTitle"]
    assert "state-playing" in (result["stateClass"] or "")


# ---------------------------------------------------------------------------
# the create-game form: the buddy opt-in and the Opus defaults
# ---------------------------------------------------------------------------

#: The create-game form, on top of `FAKE_DOM`: every field `startGame` reads,
#: a stubbed `fetch` that validates every deck and captures the create body,
#: and `submitCreate(opts)`, which mounts the real lobby, clicks the real
#: `#start-game` and returns what was POSTed. Shared with
#: `test_buddy_lifecycle.py`, which sends the captured body to the real server.
#: 2026-09-19: the form carries no model/effort/thinking fields any more
#: (`#ai-model`/`#ai-effort`/`#ai-thinking`, `#you-buddy-model`/
#: `#you-buddy-effort`/`#you-buddy-thinking` are gone from `ui/index.html`) -
#: model, effort and thinking budget are a fixed server-side deployment
#: choice (`AgentSettings.default`), not a request field, so `lobbyForm`
#: only builds what a request can still name: the two decks, the buddy
#: toggle, and the seed.
LOBBY_FORM = """
function field(id, value, tag = "input") {
  const el = document.createElement(tag);
  el.setAttribute("id", id);
  el.value = value;
  document.appendChild(el);
  return el;
}

function lobbyForm(o) {
  field("you-name", o.youName || "you");
  field("ai-name", o.aiName || "claude");
  field("you-text", o.youDeck || "52 Mountain", "textarea");
  field("ai-text", o.aiDeck || "52 Forest", "textarea");
  field("you-validation", "", "div");
  field("ai-validation", "", "div");
  field("start-error", "", "div");
  field("seed", "");
  const toggle = field("you-buddy", "on");
  toggle.type = "checkbox";
  toggle.checked = Boolean(o.buddy);
  if (o.rogueAiBuddy) {
    const rogue = field("ai-buddy", "on");
    rogue.type = "checkbox";
    rogue.checked = true;
  }
  return { toggle, start: field("start-game", "", "button") };
}

const tick = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function submitCreate(o) {
  const form = lobbyForm(o);
  const posted = [];
  globalThis.fetch = async (path, opts) => {
    const method = (opts && opts.method) || "GET";
    const ok = (payload) => ({ ok: true, status: 200, json: async () => payload });
    if (method === "POST" && path === "/api/lobby/games") {
      posted.push(JSON.parse(opts.body));
      const seat_uids = {};
      seat_uids[o.youName || "you"] = "u1";
      seat_uids[o.aiName || "claude"] = "u2";
      return ok({ game_id: "g1", seat_uids });
    }
    if (path === "/api/decks/validate") {
      return ok({ valid: true, mainboard_size: 60, sideboard_size: 0, errors: [], warnings: [] });
    }
    if (path.startsWith("/api/decks")) return ok({ decks: [] });
    return ok({ games: [] });
  };
  const store = { get: () => ({}), set: () => {}, subscribe: () => () => {} };
  const started = [];
  m.mountLobby(document, store, { startGame: (t) => started.push(t) });
  await tick(20);
  if (o.afterMount) o.afterMount(form);
  form.start.listeners.click();
  await tick(50);
  return {
    posted,
    started,
    error: document.querySelector("#start-error").textContent,
  };
}
"""


def _submit(opts: dict[str, Any]) -> dict[str, Any]:
    return run_module("render/lobby.js", FAKE_DOM + LOBBY_FORM + "submitCreate(opts)", opts=opts)


def test_opting_in_sends_the_buddy_flag_on_the_human_seat() -> None:
    result = _submit({"buddy": True})
    assert len(result["posted"]) == 1, f"no create request was sent: {result}"
    human, ai = result["posted"][0]["players"]
    assert human == {
        "username": "you",
        "decklist_text": "52 Mountain",
        "ai": False,
        "buddy": True,
    }
    assert ai == {"username": "claude", "decklist_text": "52 Forest", "ai": True}


def test_not_opting_in_sends_no_buddy_field() -> None:
    result = _submit({"buddy": False})
    assert len(result["posted"]) == 1, f"no create request was sent: {result}"
    human, ai = result["posted"][0]["players"]
    assert human == {"username": "you", "decklist_text": "52 Mountain", "ai": False}
    assert ai["ai"] is True
    assert "buddy" not in ai


def test_an_ai_seat_never_carries_a_buddy_even_with_a_checked_control_for_it() -> None:
    """The buddy is tied to the seat being human, not to which checkbox
    exists: a checked `#ai-buddy` (no such control ships, but nothing about
    the AI seat's entry may depend on that) still yields no buddy on it,
    while the human's own opt-in in the same request still goes through."""
    result = _submit({"buddy": True, "rogueAiBuddy": True})
    assert len(result["posted"]) == 1, f"no create request was sent: {result}"
    human, ai = result["posted"][0]["players"]
    assert human["buddy"] is True
    assert ai["ai"] is True
    assert "buddy" not in ai


def test_seat_entry_drops_a_buddy_on_an_ai_seat() -> None:
    entry = run_module(
        "lobby_model.js",
        "m.seatEntry({ username: 'bot', decklistText: 'd', ai: true, buddy: true })",
    )
    assert entry == {"username": "bot", "decklist_text": "d", "ai": True}
    human = run_module(
        "lobby_model.js",
        "m.seatEntry({ username: 'you', decklistText: 'd', ai: false, buddy: true })",
    )
    assert human == {"username": "you", "decklist_text": "d", "ai": False, "buddy": True}


def test_the_buddy_controls_follow_the_seat() -> None:
    """No settings sub-panel left to gate (2026-09-19) - the only thing a
    seat's AI-ness still decides is whether its buddy toggle is usable."""
    assert run_module("lobby_model.js", "m.buddyControlState({ ai: true })") == {
        "toggleDisabled": True
    }
    assert run_module("lobby_model.js", "m.buddyControlState({ ai: false })") == {
        "toggleDisabled": False
    }


def test_the_page_offers_the_buddy_on_the_human_picker_alone() -> None:
    from pathlib import Path

    html = (Path(__file__).resolve().parents[1] / "ui" / "index.html").read_text()
    you_start = html.index('id="picker-you"')
    ai_start = html.index('id="picker-ai"')
    you_picker, ai_picker = html[you_start:ai_start], html[ai_start:]
    ai_picker = ai_picker[: ai_picker.index('class="lobby-footer"')]
    assert 'id="you-buddy"' in you_picker, "#you-buddy is not on the human picker"
    assert "buddy" not in ai_picker.lower(), "the AI seat's picker offers a buddy"
    # 2026-09-19: model/effort/thinking budget are gone from both pickers -
    # a fixed server-side deployment choice now, never a request field.
    for control in (
        "you-buddy-model",
        "you-buddy-effort",
        "you-buddy-thinking",
        "ai-model",
        "ai-effort",
        "ai-thinking",
        "ai-model-suggestions",
    ):
        assert f'id="{control}"' not in html, f"#{control} is still on the page"


# ---------------------------------------------------------------------------
# U1: "recording plays..." while the pod finishes its post-game work, then
# Replay + Forget once it has released itself
# ---------------------------------------------------------------------------
#
# `decks_api.LobbyGameSummary.post_game_work` (A3) is true on a finished row
# for as long as the AI seat's pod is still writing guides/reflection and has
# not released itself. `lobby_model.js` carries it through as `postGameWork`;
# `gameState` reads it alongside `over` to tell a still-working row from a
# released one.

GAMES_RECORDING = [
    {
        "game_id": "g1",
        "players": ["you", "bot"],
        "turn_number": 11,
        "phase": "postcombat_main",
        "is_over": True,
        "post_game_work": True,
        "agents": {"bot": {"model": "opus", "effort": "max", "max_thinking_tokens": None}},
        "seats": {"you": "u1"},
    }
]

#: Same finished game, released: `post_game_work` has gone false.
GAMES_RELEASED = [{**GAMES_RECORDING[0], "post_game_work": False}]


def test_a_finished_row_carries_post_game_work_from_the_server() -> None:
    recording = run_module(
        "lobby_model.js", "m.lobbyViewModel(games, saved)", games=GAMES_RECORDING, saved=SAVED
    )
    assert recording[0]["postGameWork"] is True
    released = run_module(
        "lobby_model.js", "m.lobbyViewModel(games, saved)", games=GAMES_RELEASED, saved=SAVED
    )
    assert released[0]["postGameWork"] is False
    # A row the server never sent `post_game_work` on (a live game, which
    # never carries the field at all) must default to false, never
    # `undefined` - `gameState` does a plain boolean read.
    live = run_module("lobby_model.js", "m.lobbyViewModel(games, saved)", games=GAMES, saved=SAVED)
    assert live[0]["postGameWork"] is False


def test_an_archived_row_never_reports_post_game_work() -> None:
    """An ended row is built entirely from `mcm.games.v1` - `list_lobby_games`
    has already dropped it, so there is no server field to read, and it must
    never be told apart from a released row by accident."""
    rows = run_module(
        "lobby_model.js",
        "m.lobbyViewModel(games, saved)",
        games=[],
        saved=[
            {
                "gameId": "g1",
                "uid": "u1",
                "aiUid": "u2",
                "endedAt": "2026-09-08T20:00:00Z",
                "opponent": "bot",
            }
        ],
    )
    assert rows[0]["postGameWork"] is False


def _lobby_row(games: list[dict[str, Any]], saved: list[dict[str, Any]] = SAVED) -> dict[str, Any]:
    return run_module(
        "render/lobby.js",
        FAKE_DOM
        + """
        (async () => {
          const tbody = document.createElement("tbody");
          tbody.setAttribute("id", "games-tbody");
          document.appendChild(tbody);
          const errEl = document.createElement("div");
          errEl.setAttribute("id", "start-error");
          document.appendChild(errEl);
          const storageData = { "mcm.games.v1": JSON.stringify(saved) };
          globalThis.localStorage = {
            getItem: (k) => (k in storageData ? storageData[k] : null),
            setItem: (k, v) => { storageData[k] = v; },
            removeItem: (k) => { delete storageData[k]; },
          };
          globalThis.fetch = async (path, opts) => {
            const method = (opts && opts.method) || "GET";
            if (path.startsWith("/api/decks")) {
              return { ok: true, status: 200, json: async () => ({ decks: [] }) };
            }
            return { ok: true, status: 200, json: async () => ({ games }) };
          };
          const store = { get: () => ({}), set: () => {}, subscribe: () => () => {} };
          m.mountLobby(document, store, { startGame: () => {}, showReplay: () => {} });
          await new Promise((resolve) => setTimeout(resolve, 20));
          const cells = tbody.children[0].children;
          const actions = cells[cells.length - 1];
          const state = cells[cells.length - 2];
          return {
            stateText: state.textContent,
            labels: actions.children.map((b) => b.textContent),
            actionCount: actions.children.length,
          };
        })()
        """,
        games=games,
        saved=saved,
    )


def test_a_recording_row_shows_its_own_text_and_no_buttons_at_all() -> None:
    result = _lobby_row(GAMES_RECORDING)
    assert result["stateText"] == "recording plays..."
    assert result["labels"] == []
    assert result["actionCount"] == 0


def test_a_released_row_offers_show_thinking_and_forget_never_open_or_end() -> None:
    result = _lobby_row(GAMES_RELEASED)
    assert result["stateText"] == "over"
    assert result["labels"] == ["Replay", "Forget"], result["labels"]


def test_pending_playing_and_unopenable_rows_keep_open_and_end_unaffected() -> None:
    """(e): the new "recording"/"over" branching must not touch any other
    state - `GAMES` (playing) still offers Open + End, same as before."""
    result = _lobby_row(GAMES)
    assert result["stateText"] == "playing"
    assert result["labels"] == ["Open", "End"]


def test_forget_on_a_released_row_archives_it_then_drops_it_from_storage() -> None:
    """Unlike an archived row's own (local-only) Forget, a released row is
    not archived yet - Forget here must call the same soft-archive `DELETE`
    End uses, and only drop the row from `mcm.games.v1` (not upsert it as
    ended) once the server has agreed."""
    result = run_module(
        "render/lobby.js",
        FAKE_DOM
        + """
        (async () => {
          const tbody = document.createElement("tbody");
          tbody.setAttribute("id", "games-tbody");
          document.appendChild(tbody);
          const errEl = document.createElement("div");
          errEl.setAttribute("id", "start-error");
          document.appendChild(errEl);
          const storageData = { "mcm.games.v1": JSON.stringify(saved) };
          globalThis.localStorage = {
            getItem: (k) => (k in storageData ? storageData[k] : null),
            setItem: (k, v) => { storageData[k] = v; },
            removeItem: (k) => { delete storageData[k]; },
          };
          const fetchCalls = [];
          globalThis.fetch = async (path, opts) => {
            const method = (opts && opts.method) || "GET";
            fetchCalls.push(`${method} ${path}`);
            if (path.startsWith("/api/decks")) {
              return { ok: true, status: 200, json: async () => ({ decks: [] }) };
            }
            if (method === "DELETE") {
              return { ok: true, status: 200, json: async () => ({ archived: true }) };
            }
            return { ok: true, status: 200, json: async () => ({ games }) };
          };
          const store = { get: () => ({}), set: () => {}, subscribe: () => () => {} };
          m.mountLobby(document, store, { startGame: () => {}, showReplay: () => {} });
          await new Promise((resolve) => setTimeout(resolve, 20));
          const actions = tbody.children[0].children[tbody.children[0].children.length - 1];
          const forget = actions.children.find((b) => b.textContent === "Forget");
          forget.listeners.click();
          await new Promise((resolve) => setTimeout(resolve, 20));
          return {
            fetchCalls,
            rowCountAfter: tbody.children.length,
            savedAfter: JSON.parse(storageData["mcm.games.v1"] || "[]"),
          };
        })()
        """,
        games=GAMES_RELEASED,
        saved=SAVED,
    )
    assert "DELETE /api/lobby/games/g1?uid=u1" in result["fetchCalls"]
    assert result["savedAfter"] == [], "the row must be dropped outright, not kept as ended"


def test_forget_on_a_released_row_treats_a_404_as_success_too() -> None:
    """A race with another tab's own End/Forget may have archived the game
    already - Forget still wants the same outcome, gone from this browser's
    list, so a 404 counts as agreement."""
    result = run_module(
        "render/lobby.js",
        FAKE_DOM
        + """
        (async () => {
          const tbody = document.createElement("tbody");
          tbody.setAttribute("id", "games-tbody");
          document.appendChild(tbody);
          const errEl = document.createElement("div");
          errEl.setAttribute("id", "start-error");
          document.appendChild(errEl);
          const storageData = { "mcm.games.v1": JSON.stringify(saved) };
          globalThis.localStorage = {
            getItem: (k) => (k in storageData ? storageData[k] : null),
            setItem: (k, v) => { storageData[k] = v; },
            removeItem: (k) => { delete storageData[k]; },
          };
          globalThis.fetch = async (path, opts) => {
            const method = (opts && opts.method) || "GET";
            if (path.startsWith("/api/decks")) {
              return { ok: true, status: 200, json: async () => ({ decks: [] }) };
            }
            if (method === "DELETE") {
              return { ok: false, status: 404, json: async () => ({ detail: "not found" }) };
            }
            return { ok: true, status: 200, json: async () => ({ games }) };
          };
          const store = { get: () => ({}), set: () => {}, subscribe: () => () => {} };
          m.mountLobby(document, store, { startGame: () => {}, showReplay: () => {} });
          await new Promise((resolve) => setTimeout(resolve, 20));
          const actions = tbody.children[0].children[tbody.children[0].children.length - 1];
          const forget = actions.children.find((b) => b.textContent === "Forget");
          forget.listeners.click();
          await new Promise((resolve) => setTimeout(resolve, 20));
          return {
            savedAfter: JSON.parse(storageData["mcm.games.v1"] || "[]"),
            errorText: errEl.textContent,
          };
        })()
        """,
        games=GAMES_RELEASED,
        saved=SAVED,
    )
    assert result["savedAfter"] == []
    assert result["errorText"] == ""


def test_forget_on_a_released_row_leaves_it_on_any_other_error() -> None:
    result = run_module(
        "render/lobby.js",
        FAKE_DOM
        + """
        (async () => {
          const tbody = document.createElement("tbody");
          tbody.setAttribute("id", "games-tbody");
          document.appendChild(tbody);
          const errEl = document.createElement("div");
          errEl.setAttribute("id", "start-error");
          document.appendChild(errEl);
          const storageData = { "mcm.games.v1": JSON.stringify(saved) };
          globalThis.localStorage = {
            getItem: (k) => (k in storageData ? storageData[k] : null),
            setItem: (k, v) => { storageData[k] = v; },
            removeItem: (k) => { delete storageData[k]; },
          };
          globalThis.fetch = async (path, opts) => {
            const method = (opts && opts.method) || "GET";
            if (path.startsWith("/api/decks")) {
              return { ok: true, status: 200, json: async () => ({ decks: [] }) };
            }
            if (method === "DELETE") {
              return { ok: false, status: 500, json: async () => ({ detail: "boom" }) };
            }
            return { ok: true, status: 200, json: async () => ({ games }) };
          };
          const store = { get: () => ({}), set: () => {}, subscribe: () => () => {} };
          m.mountLobby(document, store, { startGame: () => {}, showReplay: () => {} });
          await new Promise((resolve) => setTimeout(resolve, 20));
          const actions = tbody.children[0].children[tbody.children[0].children.length - 1];
          const forget = actions.children.find((b) => b.textContent === "Forget");
          forget.listeners.click();
          await new Promise((resolve) => setTimeout(resolve, 20));
          return {
            rowCountAfter: tbody.children.length,
            savedAfter: JSON.parse(storageData["mcm.games.v1"] || "[]"),
            errorText: errEl.textContent,
          };
        })()
        """,
        games=GAMES_RELEASED,
        saved=SAVED,
    )
    assert result["rowCountAfter"] == 1, "a refused Forget must leave the row in place"
    assert result["savedAfter"] == SAVED
    assert "boom" in result["errorText"]


def test_archived_forget_stays_local_only_and_untouched() -> None:
    """(e): an already-archived row's own Forget is unchanged - dropped from
    `mcm.games.v1` with no network call at all, unlike the new released-row
    Forget above."""
    saved_archived = [
        {
            "gameId": "g1",
            "uid": "u1",
            "aiUid": "u2",
            "endedAt": "2026-09-08T20:00:00Z",
            "opponent": "bot",
        }
    ]
    result = run_module(
        "render/lobby.js",
        FAKE_DOM
        + """
        (async () => {
          const tbody = document.createElement("tbody");
          tbody.setAttribute("id", "games-tbody");
          document.appendChild(tbody);
          const storageData = { "mcm.games.v1": JSON.stringify(saved) };
          globalThis.localStorage = {
            getItem: (k) => (k in storageData ? storageData[k] : null),
            setItem: (k, v) => { storageData[k] = v; },
            removeItem: (k) => { delete storageData[k]; },
          };
          const fetchCalls = [];
          globalThis.fetch = async (path, opts) => {
            const method = (opts && opts.method) || "GET";
            fetchCalls.push(`${method} ${path}`);
            if (path.startsWith("/api/decks")) {
              return { ok: true, status: 200, json: async () => ({ decks: [] }) };
            }
            return { ok: true, status: 200, json: async () => ({ games: [] }) };
          };
          const store = { get: () => ({}), set: () => {}, subscribe: () => () => {} };
          m.mountLobby(document, store, { startGame: () => {}, showReplay: () => {} });
          await new Promise((resolve) => setTimeout(resolve, 20));
          const actions = tbody.children[0].children[tbody.children[0].children.length - 1];
          const forget = actions.children.find((b) => b.textContent === "Forget");
          forget.listeners.click();
          await new Promise((resolve) => setTimeout(resolve, 20));
          return {
            fetchCalls,
            savedAfter: JSON.parse(storageData["mcm.games.v1"] || "[]"),
          };
        })()
        """,
        games=[],
        saved=saved_archived,
    )
    assert not any(c.startswith("DELETE") for c in result["fetchCalls"]), (
        "archived Forget must never call the network"
    )
    assert result["savedAfter"] == []


# ---------------------------------------------------------------------------
# (f): while any row is recording, the lobby re-polls on a bounded interval
# and stops once none is
# ---------------------------------------------------------------------------


def test_the_lobby_repolls_while_recording_and_stops_once_released() -> None:
    result = run_module(
        "render/lobby.js",
        FAKE_DOM
        + """
        (async () => {
          const tbody = document.createElement("tbody");
          tbody.setAttribute("id", "games-tbody");
          document.appendChild(tbody);
          const storageData = { "mcm.games.v1": JSON.stringify(saved) };
          globalThis.localStorage = {
            getItem: (k) => (k in storageData ? storageData[k] : null),
            setItem: (k, v) => { storageData[k] = v; },
            removeItem: (k) => { delete storageData[k]; },
          };

          let recording = true;
          globalThis.fetch = async (path) => {
            if (path.startsWith("/api/decks")) {
              return { ok: true, status: 200, json: async () => ({ decks: [] }) };
            }
            const games = recording ? recordingGames : releasedGames;
            return { ok: true, status: 200, json: async () => ({ games }) };
          };

          const realSetTimeout = globalThis.setTimeout;
          const realClearTimeout = globalThis.clearTimeout;
          let nextId = 1;
          const timers = new Map();
          const scheduled = [];
          const cleared = [];
          globalThis.setTimeout = (fn, ms) => {
            if (ms === m.RECORDING_POLL_MS) {
              const id = nextId++;
              timers.set(id, fn);
              scheduled.push(id);
              return id;
            }
            return realSetTimeout(fn, ms);
          };
          globalThis.clearTimeout = (id) => {
            if (timers.has(id)) {
              cleared.push(id);
              timers.delete(id);
              return;
            }
            return realClearTimeout(id);
          };

          const store = { get: () => ({}), set: () => {}, subscribe: () => () => {} };
          m.mountLobby(document, store, { startGame: () => {}, showReplay: () => {} });
          await new Promise((resolve) => realSetTimeout(resolve, 20));
          const scheduledAfterMount = scheduled.length;

          // Fire the scheduled poll, this time with the game released -
          // the re-poll itself must find nothing recording and stop, never
          // scheduling a further one.
          recording = false;
          const fn = timers.get(scheduled[0]);
          timers.delete(scheduled[0]);
          await fn();
          await new Promise((resolve) => realSetTimeout(resolve, 20));

          return {
            scheduledAfterMount,
            scheduledTotal: scheduled.length,
            clearedTotal: cleared.length,
          };
        })()
        """,
        games=None,
        saved=SAVED,
        recordingGames=GAMES_RECORDING,
        releasedGames=GAMES_RELEASED,
    )
    assert result["scheduledAfterMount"] == 1, "a recording row must schedule exactly one re-poll"
    assert result["scheduledTotal"] == 1, "a released row must not schedule a further re-poll"


def test_a_live_row_never_schedules_a_recording_repoll() -> None:
    result = run_module(
        "render/lobby.js",
        FAKE_DOM
        + """
        (async () => {
          const tbody = document.createElement("tbody");
          tbody.setAttribute("id", "games-tbody");
          document.appendChild(tbody);
          const storageData = { "mcm.games.v1": JSON.stringify(saved) };
          globalThis.localStorage = {
            getItem: (k) => (k in storageData ? storageData[k] : null),
            setItem: (k, v) => { storageData[k] = v; },
            removeItem: (k) => { delete storageData[k]; },
          };
          globalThis.fetch = async (path) => {
            if (path.startsWith("/api/decks")) {
              return { ok: true, status: 200, json: async () => ({ decks: [] }) };
            }
            return { ok: true, status: 200, json: async () => ({ games }) };
          };
          const realSetTimeout = globalThis.setTimeout;
          const scheduled = [];
          globalThis.setTimeout = (fn, ms) => {
            if (ms === m.RECORDING_POLL_MS) { scheduled.push(fn); return scheduled.length; }
            return realSetTimeout(fn, ms);
          };
          const store = { get: () => ({}), set: () => {}, subscribe: () => () => {} };
          m.mountLobby(document, store, { startGame: () => {}, showReplay: () => {} });
          await new Promise((resolve) => realSetTimeout(resolve, 20));
          return { scheduled: scheduled.length };
        })()
        """,
        games=GAMES,
        saved=SAVED,
    )
    assert result["scheduled"] == 0


# ---------------------------------------------------------------------------
# The wait popup: why a game cannot start, and the way on
# ---------------------------------------------------------------------------


def _places(reason: str | None, **more: Any) -> dict[str, Any]:
    empty = {"running": None, "places": None, "turn": None, "minutes": None, "resets_at": None}
    return {"reason": reason, **empty, **more}


_FULL = "All places are taken. "


@pytest.mark.parametrize(
    ("places", "text", "detail", "buttons"),
    [
        (
            _places("full", running=8, places=8, turn=7, minutes=25),
            _FULL + "About 25 minutes until the next one is free.",
            "8 of 8 games running, the next to end is in turn 7.",
            [],
        ),
        (
            _places("full", running=8, places=8, turn=2, minutes=65),
            _FULL + "More than an hour until the next one is free.",
            "8 of 8 games running, the next to end is in turn 2.",
            [],
        ),
        (
            _places("full", running=8, places=8),
            _FULL + "No time can be given.",
            "8 of 8 games running.",
            [],
        ),
        (
            _places("no_buddy", running=4, places=4, minutes=10),
            "All buddies are taken.",
            "",
            ["Start without a buddy", "Wait for a buddy"],
        ),
        (
            _places("weekly_limit", resets_at="2027-01-02T12:00:00Z"),
            "The AI has used its weekly budget. New games are possible again on 2 January, 12:00.",
            "",
            [],
        ),
        (_places("weekly_limit"), "The AI has used its weekly budget.", "", []),
        (_places(None, running=7, places=8), "A place is free.", "", ["Start"]),
    ],
)
def test_wait_popup_model(
    places: dict[str, Any],
    text: str,
    detail: str,
    buttons: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TZ", "UTC")  # the date is shown in the browser's own time
    view = run_module("lobby_model.js", "m.waitPopupModel(places)", places=places)
    assert (view["text"], view["detail"]) == (text, detail)
    assert [b["label"] for b in (view["main"], view["second"]) if b] == buttons


# A refused first start, one poll (its 15 s cut short), then a press of the main button.
WAIT_FLOW = """
async function waitFlow(o) {
  const form = lobbyForm(o);
  const popup = field("wait-popup", "", "div");
  popup.hidden = true;
  const text = field("wait-text", "", "p");
  field("wait-detail", "", "p");
  const main = field("wait-main", "", "button");
  field("wait-second", "", "button");
  field("wait-close", "", "button");
  const realTimeout = globalThis.setTimeout;
  globalThis.setTimeout = (fn, ms) => realTimeout(fn, ms === 15000 ? 100 : ms);
  const posted = [];
  const asked = [];
  globalThis.fetch = async (path, opts) => {
    const method = (opts && opts.method) || "GET";
    const ok = (payload) => ({ ok: true, status: 200, json: async () => payload });
    if (method === "POST" && path === "/api/lobby/games") {
      posted.push(JSON.parse(opts.body).players);
      if (posted.length === 1) {
        return { ok: false, status: 409, json: async () => ({ detail: o.refusal }) };
      }
      return ok({ game_id: "g1", seat_uids: { you: "u1", claude: "u2" } });
    }
    if (path.startsWith("/api/lobby/places")) {
      asked.push(path);
      return ok(o.polled);
    }
    if (path === "/api/decks/validate") return ok({ valid: true, errors: [], warnings: [] });
    if (path.startsWith("/api/decks")) return ok({ decks: [] });
    return ok({ games: [] });
  };
  const store = { get: () => ({}), set: () => {}, subscribe: () => () => {} };
  const started = [];
  m.mountLobby(document, store, { startGame: (t) => started.push(t) });
  await tick(20);
  form.start.listeners.click();
  await tick(30);
  const refused = { open: !popup.hidden, text: text.textContent, button: main.textContent };
  await tick(150);
  const polled = { text: text.textContent, button: main.textContent };
  main.onclick();
  await tick(200);
  return {
    refused,
    polled,
    posted,
    asked,
    started: started.length,
    open: !popup.hidden,
    error: document.querySelector("#start-error").textContent,
  };
}
"""


def _wait_flow(opts: dict[str, Any]) -> dict[str, Any]:
    script = FAKE_DOM + LOBBY_FORM + WAIT_FLOW + "waitFlow(opts)"
    return run_module("render/lobby.js", script, opts=opts)


def test_a_refused_start_waits_for_a_place_and_starts_the_same_players() -> None:
    result = _wait_flow(
        {"buddy": True, "refusal": _places("full", minutes=25), "polled": _places(None)}
    )
    assert result["refused"]["open"] is True
    assert result["refused"]["text"].startswith("All places are taken.")
    assert result["polled"] == {"text": "A place is free.", "button": "Start"}
    first, second = result["posted"]
    assert first == second
    assert (result["started"], result["open"], result["error"]) == (1, False, "")
    # One question only: starting stops the polling.
    assert result["asked"] == ["/api/lobby/places?buddy=true"]


def test_start_without_a_buddy_sends_the_same_decks_without_one() -> None:
    refusal = _places("no_buddy", running=4, places=4)
    result = _wait_flow({"buddy": True, "refusal": refusal, "polled": refusal})
    assert result["refused"]["button"] == "Start without a buddy"
    first, second = result["posted"]
    assert first[0].pop("buddy") is True
    assert first == second
    assert result["started"] == 1
