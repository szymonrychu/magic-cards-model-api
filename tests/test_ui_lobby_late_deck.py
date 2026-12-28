"""A bundled deck that arrives late must not replace a deck of your own."""

from __future__ import annotations

from ui_node import requires_node, run_module

pytestmark = requires_node


def test_a_late_bundled_deck_leaves_a_pasted_one() -> None:
    result = run_module(
        "render/lobby.js",
        """
        (async () => {
          const select = { value: "", appendChild() {}, addEventListener() {} };
          const text = { value: "" };
          const parts = { "#you-bundled": select, "#you-text": text };
          const tick = () => new Promise((resolve) => setTimeout(resolve, 20));
          let release;
          const late = new Promise((resolve) => { release = resolve; });
          globalThis.document = { createElement: () => ({}) };
          globalThis.fetch = async (path) => {
            if (path.startsWith("/api/decks/")) await late;
            const body = { decks: ["burn.txt"], text: "bundled", games: [] };
            return { ok: true, status: 200, json: async () => body };
          };
          const root = { querySelector: (sel) => parts[sel] ?? null };
          m.mountLobby(root, {}, { startGame: () => {} });
          await tick();
          const asked = select.value;
          // what the touch screen's input listener does on a paste
          text.value = "mine";
          select.value = "";
          release();
          await tick();
          return [asked, text.value];
        })()
        """,
    )
    assert result == ["burn.txt", "mine"]
