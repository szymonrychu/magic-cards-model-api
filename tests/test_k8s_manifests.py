"""What the seat code and the chart `charts/play-magic` must agree on, and the
seat and buddy Jobs `mise run k8s:render` shows."""

import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CHART = ROOT / "charts/play-magic"


def _api_env() -> dict[str, dict]:
    values = yaml.safe_load((CHART / "values.yaml").read_text())
    return {e["name"]: e for e in values["env"]}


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


def test_seat_job_carries_no_dead_git_committer_vars() -> None:
    """FD6 (5), fb3-parity.md item 10: `gitwork.identity` overrides the
    COMMITTER from `MTG_ROLE`, so `GIT_COMMITTER_NAME`/`GIT_COMMITTER_EMAIL`
    in the agent container's env never took effect - dead config, dropped
    from the manifest (and from `wrapper.oneshot.PASSED_THROUGH`, which
    would otherwise still forward it to the review one-shot for nothing)."""
    text = (ROOT / "deploy/seat-job.yaml").read_text()
    assert "GIT_COMMITTER_NAME" not in text
    assert "GIT_COMMITTER_EMAIL" not in text


def _render_jobs() -> list[dict]:
    from scripts.render_seat_jobs import render_jobs

    return render_jobs({"AGENT_NAMESPACE": "mtg-engine", "MTG_STACK_INSTANCE_ID": "t"})


def _env(job: dict, container: str) -> dict:
    spec = job["spec"]["template"]["spec"]
    c = next(c for c in spec["containers"] if c["name"] == container)
    return {e["name"]: e.get("value") for e in c["env"]}


def test_k8s_render_task_calls_the_seat_job_renderer() -> None:
    mise = (ROOT / "mise.toml").read_text()
    block = mise.split('[tasks."k8s:render"]', 1)[1].split("[tasks.", 1)[0]
    assert "scripts/render_seat_jobs.py" in block


def test_render_jobs_yields_a_seat_job_and_a_buddy_job() -> None:
    seat, buddy = _render_jobs()
    assert seat["kind"] == buddy["kind"] == "Job"
    assert "role" not in "".join(seat["metadata"]["labels"])
    assert any(k.endswith("role") for k in buddy["metadata"]["labels"])


def test_rendered_seat_runs_sonnet_and_buddy_runs_opus() -> None:
    seat, buddy = _render_jobs()
    assert _env(seat, "agent")["MODEL"] == "claude-sonnet-5"
    assert _env(buddy, "agent")["MODEL"] == "claude-opus-5"
    assert _env(seat, "agent")["MTG_ROLE"] != _env(buddy, "agent")["MTG_ROLE"]


def test_rendered_seat_requires_baton_and_buddy_does_not() -> None:
    seat, buddy = _render_jobs()

    def init_env(job: dict) -> dict:
        spec = job["spec"]["template"]["spec"]
        c = next(c for c in spec["initContainers"] if c["name"] == "mcp-config")
        return {e["name"]: e.get("value") for e in c["env"]}

    assert init_env(seat)["MTG_REQUIRE_BATON"] == "1"
    assert init_env(buddy)["MTG_REQUIRE_BATON"] != "1"


def test_prod_seat_and_buddy_jobs_render_the_owner_speed_settings() -> None:
    from magic_cards_model_api.agent_settings import AgentSettings
    from magic_cards_model_api.k8s_seats import ROLE_ADVISOR, K8sSettings, build_job

    env = {name: e.get("value", "") for name, e in _api_env().items()}
    env.setdefault("AGENT_NAMESPACE", "mtg-engine")

    def agent_env(agent: AgentSettings, role: str) -> dict:
        job = build_job(
            K8sSettings.from_env(env),
            game_id="g1",
            uid="u1",
            player="bot",
            agent=agent,
            role=role,
        )
        (c,) = [c for c in job["spec"]["template"]["spec"]["containers"] if c["name"] == "agent"]
        return {e["name"]: e.get("value") for e in c["env"]}

    seat = agent_env(AgentSettings.default(env), "seat")
    assert seat["MODEL"] == "claude-opus-5-5"
    assert seat["EFFORT"] == "low"
    assert not seat.get("MAX_THINKING_TOKENS")
    assert seat["SEAT_AGENT_CHANNEL"] == "off"
    buddy = agent_env(AgentSettings.advisor_default(env), ROLE_ADVISOR)
    assert buddy["MODEL"] == "sonnet"
    assert buddy["EFFORT"] == "high"
    assert not buddy.get("MAX_THINKING_TOKENS")
