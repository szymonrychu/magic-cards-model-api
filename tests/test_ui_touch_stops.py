"""A step's stop cycles through whose turn it stops on."""

from __future__ import annotations

from ui_node import requires_node, run_module


@requires_node
def test_a_step_cycles_off_mine_theirs_both() -> None:
    result = run_module(
        "priority.js",
        """
        let stops = { mine: [], theirs: [] };
        const seen = [];
        for (let i = 0; i < 4; i++) {
          const next = m.nextStopSide(stops, "draw");
          seen.push(next);
          stops = {
            mine: ["mine", "both"].includes(next) ? ["draw"] : [],
            theirs: ["theirs", "both"].includes(next) ? ["draw"] : [],
          };
          seen.push(m.stopSide(stops, "draw"));
        }
        seen
        """,
    )
    assert result == ["mine", "mine", "theirs", "theirs", "both", "both", "off", "off"]
