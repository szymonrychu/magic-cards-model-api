"""The caller's seat of a live simulator match over HTTP, mounted at `/sim/play` (endpoint
`/sim/play/mcp`): the seat tools of `seat_mcp.py` plus `play_guide`, behind `MTG_SIM_TOKEN`.

Only the uid `sim_match_claude_start` answered, of a match that is still live, is admitted, so
the holder of the token reads nothing of the opponent's seat, a lobby game or an ended match.
"""

from __future__ import annotations

import importlib.resources
from collections.abc import Callable
from typing import Any

from mcp.server.mcpserver import MCPServer

from magic_cards_model_api import seat_mcp
from magic_cards_model_api.mcp import SERVER_INSTRUCTIONS
from magic_cards_model_api.seatkit import Seats
from magic_cards_model_api.sim import server as sim_server
from magic_cards_model_api.sim.claude import ClaudeMatchManager

INSTRUCTIONS = """\
Your seat of one live mtg-sim match. Call play_guide() first; every other tool takes the
player_uid you were briefed with.
"""

REFUSED = (
    "refused: this server plays only your own seat of a live simulator match, and that"
    " player_uid is not one (a finished match is closed: stop and report back)"
)


STARTING = "the match is still starting: wait a few seconds and make the same call again"


def play_guide_text(wait_s: float) -> str:
    """The playing rules of the session seat brief, without its opening (uids, opponent), the
    plan gate (AI seats only) and what only a session seat lacks, then the rules every seat tool
    server states in its instructions."""
    brief = (
        importlib.resources.files("magic_cards_model_api")
        .joinpath("docs", "seat_session_brief.md")
        .read_text()
    )
    rules = brief[brief.index("## How long your turn is") : brief.index("## Plan before you act")]
    return (
        "# Playing your seat\n\nEvery tool takes your uid as `player_uid`. A refusal that the"
        " match is over ends your work. In the game you are the player `caller` and your"
        " opponent is `rival`; as a target or defender, `me` and `opponent` mean the same. Give"
        " your `reasoning` on every action: the log shows it after the match. A wait returns"
        f" after at most {wait_s:g} s: an answer saying nothing new yet (or that it is not"
        " waiting any longer) means nothing happened, so call the same wait again.\n\n"
        "One turn number covers both players' turns. To let your own spell resolve without"
        " passing any further, call `wait_for_priority`, not `pass_until`. Your opponent sees"
        " none of your reasoning, plans or reports before the match ends.\n\n"
        + rules.strip()
        + "\n\n## The tools\n\n"
        # The server's own instructions are replaced by `INSTRUCTIONS`, so they are said here.
        + SERVER_INSTRUCTIONS
    )


def build_play_server(
    seats: Seats, claude: ClaudeMatchManager, *, wait_seconds: float
) -> MCPServer:
    """`wait_seconds` bounds one wait call: the caller's client moves a call of over 2 minutes
    to the background."""

    async def guard(uid: str, _context: Any) -> str | Callable[[], None]:
        if claude.is_starting_uid(uid):
            return STARTING
        return (lambda: None) if claude.is_caller_uid(uid) else REFUSED

    server = seat_mcp.build_seat_server(seats, wait_seconds=wait_seconds, guard=guard)
    server._lowlevel_server.instructions = INSTRUCTIONS

    @server.tool()
    async def play_guide() -> str:
        """How to play your seat: the pregame and the loop."""
        return play_guide_text(wait_seconds)

    return server


mount = seat_mcp.ToolMount(
    sim_server._env_token,
    "sim disabled: MTG_SIM_TOKEN is not configured",
    lambda: build_play_server(
        seat_mcp.seats_client(), sim_server.claude, wait_seconds=sim_server.limits.play_wait_s
    ),
)
