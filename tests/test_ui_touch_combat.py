"""Attack with everything, and the numbers that show which creature blocks
which.
"""

from __future__ import annotations

from typing import Any

from ui_node import requires_node, run_module


def _card(card_id: str, controller: str, type_line: str, **over: Any) -> dict[str, Any]:
    return {
        "id": card_id,
        "name": card_id,
        "controller": controller,
        "type_line": type_line,
        "zone": "battlefield",
        "tapped": False,
        "summoning_sick": False,
        **over,
    }


@requires_node
def test_attack_all_and_block_numbers() -> None:
    state = {
        "you": "alice",
        "players": [{"username": "alice"}, {"username": "bob"}],
        "battlefield": [
            _card("a", "alice", "Creature"),
            _card("b", "alice", "Creature"),
            _card("t", "alice", "Creature", tapped=True),
            _card("d", "alice", "Creature", keywords=["Defender"]),
            _card("w", "bob", "Planeswalker"),
        ],
    }
    every, numbers = run_module(
        "combat.js",
        "[m.attackAll(state), m.blockNumbers({x: 'p', y: 'q', z: 'p'})]",
        state=state,
    )
    assert every == {"a": "bob", "b": "bob"}
    assert numbers == {"x": 1, "p": 1, "y": 2, "q": 2, "z": 1}
