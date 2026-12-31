"""What the code and the chart `charts/play-magic` must agree on."""

import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CHART = ROOT / "charts/play-magic"


def test_the_default_opponent_runs_sonnet_low_and_the_buddy_high() -> None:
    seats = yaml.safe_load((CHART / "values.yaml").read_text())["sessionSeats"]
    first, buddy = seats["seats"][0], seats["buddy"]
    assert (first["model"], first["effort"]) == ("sonnet", "low")
    assert (buddy["model"], buddy["effort"]) == ("sonnet", "high")


def test_every_session_agent_caches_its_prompt_for_five_minutes() -> None:
    command = ["helm", "template", "t", str(CHART), "--set", "sessionSeats.enabled=true"]
    rendered = subprocess.run(command, check=True, capture_output=True, text=True).stdout
    agents = [d for d in yaml.safe_load_all(rendered) if d and d["kind"] == "Agent"]
    seats = yaml.safe_load((CHART / "values.yaml").read_text())["sessionSeats"]["seats"]
    assert len(agents) == len(seats) + 2
    for agent in agents:
        env = {e["name"]: e["value"] for e in agent["spec"]["envs"]}
        assert env["CLAUDE_CODE_PROMPT_CACHE_TTL"] == "5m"
        settings = agent["spec"]["claudeSettings"]
        assert settings["autoCompactWindow"] == 200000
        hooked = agent["metadata"]["name"] != "play-magic-review"
        assert set(settings["hooks"]) == {"PreToolUse"} | ({"PreCompact"} if hooked else set())


def test_the_chart_sets_every_variable_the_uploads_need() -> None:
    from magic_cards_model_api.player_upload import Settings

    template = (CHART / "templates/deployment.yaml").read_text()
    names = [line.split()[-1] for line in template.splitlines() if "name: PLAYER_RAG_" in line]
    env = {**dict.fromkeys(names, "x"), "PLAYER_RAG_SINCE": "2027-01-01T00:00:00Z"}
    assert set(env) == set(names) and Settings.from_env(env) is not None
    values = yaml.safe_load((CHART / "values.yaml").read_text())["playerDocuments"]
    assert values["enabled"] is False
