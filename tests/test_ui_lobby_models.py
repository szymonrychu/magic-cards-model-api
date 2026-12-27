"""The lobby's model/effort drop-down and the route that fills it."""

from __future__ import annotations

import pytest
from test_ui_lobby import FAKE_DOM
from ui_node import requires_node, run_module

PAIRS = [
    {"model": "opus", "effort": "low"},
    {"model": "sonnet", "effort": "low"},
    {"model": "opus", "effort": "high"},
    {"model": "sonnet", "effort": "high"},
    {"model": "opus", "effort": "medium"},
    {"model": "sonnet", "effort": "medium"},
]


def test_the_route_lists_the_seat_pools_pairs_default_first(client, monkeypatch) -> None:
    monkeypatch.setenv("SEAT_POOLS", "opus/low=a,sonnet/high=b")
    monkeypatch.setenv("AI_SEAT_MODE", "session")
    assert client.get("/api/lobby/seat-pairs").json() == {
        "pairs": [{"model": "opus", "effort": "low"}, {"model": "sonnet", "effort": "high"}],
        "sessions": True,
    }


@requires_node
@pytest.mark.parametrize(
    ("pairs", "options", "chosen"),
    [
        (
            PAIRS,
            [
                "opus high",
                "opus medium",
                "opus low",
                "sonnet high",
                "sonnet medium",
                "sonnet low",
            ],
            "opus/low",
        ),
        (PAIRS[3:4], ["sonnet high"], "sonnet/high"),
    ],
)
def test_the_drop_down_is_in_the_owners_order_with_the_default_chosen_and_sent(
    pairs, options, chosen
) -> None:
    result = run_module(
        "render/lobby.js",
        FAKE_DOM
        + """
        (async () => {
          const select = boxed("ai-agent");
          for (const id of ["you-name", "ai-name", "you-text", "ai-text",
                            "you-validation", "ai-validation", "start-game"]) {
            boxed(id).value = id;
          }
          let created = null;
          globalThis.fetch = async (path, opts) => {
            const post = opts && opts.method === "POST";
            if (post && path.endsWith("/games")) created = JSON.parse(opts.body);
            const body = path.endsWith("/seat-pairs") ? { pairs }
              : path.endsWith("/validate") ? { valid: true, errors: [] }
              : post ? { game_id: "g", seat_uids: {} }
              : { decks: [], games: [] };
            return { ok: true, status: 200, json: async () => body };
          };
          const store = { get: () => ({}), set: () => {}, subscribe: () => () => {} };
          m.mountLobby(document, store, { startGame: () => {} });
          await new Promise((resolve) => setTimeout(resolve, 20));
          const shown = {
            options: select.children.map((o) => o.textContent),
            chosen: select.value,
          };
          document.querySelector("#start-game").listeners.click();
          await new Promise((resolve) => setTimeout(resolve, 20));
          return { ...shown, players: created.players };
        })()
        """,
        pairs=pairs,
    )
    assert result["options"] == options
    assert result["chosen"] == chosen
    you, ai = result["players"]
    assert "model" not in you
    assert f"{ai['model']}/{ai['effort']}" == chosen


@requires_node
def test_a_finished_game_reads_reviewing_when_seats_are_sessions() -> None:
    result = run_module(
        "render/lobby.js",
        FAKE_DOM
        + """
        (async () => {
          boxed("ai-agent");
          const tbody = boxed("games-tbody");
          const game = { game_id: "g1", players: ["you", "bot"], is_over: true,
                         post_game_work: true, agents: {}, seats: { you: "u1" } };
          globalThis.fetch = async (path) => ({
            ok: true,
            status: 200,
            json: async () => path.endsWith("/seat-pairs")
              ? { pairs: [], sessions: true }
              : { decks: [], games: [game] },
          });
          const store = { get: () => ({}), set: () => {}, subscribe: () => () => {} };
          m.mountLobby(document, store, { startGame: () => {} });
          await new Promise((resolve) => setTimeout(resolve, 20));
          return tbody.children[0].children[5].textContent;
        })()
        """,
    )
    assert result == "reviewing..."
