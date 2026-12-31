"""2b T11: the brief becomes package data, and a human seat is told to run
the installed `mcp-seat` console script rather than `cd {api_repo} &&
.venv/bin/python -m magic_cards_model_api.seat_cli`.

Once `ai_seat.py`'s repo (`magic-cards-lobby`, per 2b's decomposition map)
is a different container than the api's, there is no `{api_repo}` checkout
next to it to `cd` into - the brief has to be self-contained package data,
and the CLI it tells a human/agent seat to run has to be reachable by name
on `PATH`, which is exactly what a `[project.scripts]` entry gives an
installed package.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

from magic_cards_model_api import seat_cli

ROOT = Path(__file__).resolve().parents[1]


def test_mcp_seat_console_script_is_registered_and_points_at_seat_cli() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())
    scripts = pyproject["project"]["scripts"]
    assert scripts.get("mcp-seat") == "magic_cards_model_api.seat_cli:run"


def test_seat_cli_run_is_the_entry_point_the_script_names() -> None:
    assert callable(seat_cli.run)
