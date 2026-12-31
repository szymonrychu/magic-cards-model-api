"""What the compose stack must keep: migrations run one-shot, no committed password."""

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def compose() -> dict:
    return yaml.safe_load((ROOT / "docker-compose.yml").read_text())


def test_every_built_services_context_is_the_parent_so_the_engine_is_in_scope(compose):
    """magic-cards-model is a path dependency at ../magic-cards-model, so a
    build context of `.` cannot see it. `postgres` is a stock image with no
    `build` of its own, so only the services this repo actually builds need
    this."""
    for name, service in compose["services"].items():
        if "build" not in service:
            continue
        assert service["build"]["context"] == "..", name


def test_the_game_publishes_8000(compose):
    assert "8000:8000" in compose["services"]["game"]["ports"]


def test_postgres_host_port_is_overridable_not_hardcoded(compose):
    """A worktree checkout's postgres must be able to bind an ephemeral host
    port (scripts/compose_env.py exports POSTGRES_HOST_PORT=0 for it) rather
    than fighting the main checkout's own postgres for the fixed :5432 - see
    that module's own docstring."""
    ports = [str(p) for p in compose["services"]["postgres"]["ports"]]
    assert any("POSTGRES_HOST_PORT" in p and p.endswith(":5432") for p in ports), ports
    assert "5432:5432" not in ports


def test_the_real_env_file_is_gitignored():
    assert "\n.env\n" in "\n" + (ROOT / ".gitignore").read_text()


def test_migrate_is_profile_gated_so_a_plain_up_never_starts_it(compose):
    """The plan's binding requirement: migrations run "as a one-shot ... never
    from app startup and never from an init container". `profiles` is what
    keeps `docker compose up` (no `--profile`) from ever starting `migrate`
    on its own - dropping this key is exactly the regression this pins."""
    assert compose["services"]["migrate"].get("profiles") == ["migrate"]


def test_no_service_depends_on_migrate(compose):
    """Nothing may wait on `migrate` in its `depends_on` - that would turn
    the one-shot into something `docker compose up` starts transitively,
    the same failure mode `profiles` alone is not enough to rule out if a
    later change adds a dependency edge instead of removing the gate."""
    for name, service in compose["services"].items():
        depends_on = service.get("depends_on") or {}
        assert "migrate" not in depends_on, name


def test_no_application_entrypoint_runs_alembic_upgrade_head():
    """Migrations must never run from `game`'s own startup or from an init
    container - only from the one-shot `migrate` service/`mise run
    db:migrate`. `docker-compose.yml`'s `game`/`agent`/`driver` services have
    no `command` override (they use the image's own `CMD`), so this checks
    the one place a startup path could hide: the `Dockerfile`s' `CMD`/
    `ENTRYPOINT`, plus any `command:` a service might someday set."""
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    for name, service in compose["services"].items():
        command = service.get("command")
        if command is None:
            continue
        joined = " ".join(command) if isinstance(command, list) else str(command)
        assert "alembic" not in joined or name == "migrate", name

    assert "alembic" not in (ROOT / "Dockerfile").read_text()


def _repo_file(name: str) -> str:
    return (ROOT / name).read_text()


def test_no_committed_file_carries_a_postgres_password_literal() -> None:
    """`POSTGRES_PASSWORD` must never be assigned a literal in a tracked file.

    Only two forms are allowed: empty (`.env.example`, documenting the key), or
    a shell interpolation of the variable itself.
    """
    interpolation = re.compile(r"\$\{[^}]*\}|\$\([^)]*\)|\$[A-Za-z_][A-Za-z0-9_]*")
    assignment = re.compile(r"POSTGRES_PASSWORD\s*[=:]\s*(\S+)")
    offenders = []
    for name in (".env.example", "docker-compose.yml", ".github/workflows/ci.yml", "mise.toml"):
        for line in _repo_file(name).splitlines():
            # Blank every shell interpolation first, so a line like
            # `POSTGRES_PASSWORD=${POSTGRES_PASSWORD:?...}` is not read as an
            # assignment of the text inside its own default clause.
            stripped = interpolation.sub("", line)
            match = assignment.search(stripped)
            # Once interpolations are blanked, an allowed line leaves nothing
            # but quotes behind: `POSTGRES_PASSWORD=""` or `POSTGRES_PASSWORD=`.
            if match and match.group(1).strip("\"'"):
                offenders.append(f"{name}: {line.strip()}")
    assert offenders == [], f"a postgres password literal is committed: {offenders}"


def test_compose_refuses_to_interpolate_without_a_password() -> None:
    """No `:-` default: compose must fail loudly rather than fall back."""
    compose = _repo_file("docker-compose.yml")
    assert "POSTGRES_PASSWORD:-" not in compose
    assert "${POSTGRES_PASSWORD:?" in compose


def test_the_generated_password_file_is_gitignored() -> None:
    assert ".postgres-password" in _repo_file(".gitignore")


def test_the_migrate_service_is_given_components_not_an_assembled_dsn() -> None:
    """`alembic/env.py` builds the DSN through `db.database_url_from_env`.

    Passing components rather than a URL is what the Helm chart will do with
    CloudNativePG's Secret keys, and it keeps a `user:password@host` shape out
    of this committed file - secret scanning flags that pattern even when every
    part of it is a variable reference.
    """
    migrate = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]["migrate"]
    env = dict(pair.split("=", 1) for pair in migrate["environment"])
    assert "DATABASE_URL" not in env
    for key in (
        "POSTGRES_HOST",
        "POSTGRES_PORT",
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
        "POSTGRES_DB",
    ):
        assert key in env, f"migrate needs {key} to build its DSN"


def test_no_committed_file_carries_a_credentialed_uri() -> None:
    """No `scheme://user:password@host` anywhere, assembled or not."""
    uri = re.compile(r"://[^/\s\"']*:[^/\s\"']*@")
    offenders = [
        f"{name}: {line.strip()}"
        for name in ("docker-compose.yml", ".github/workflows/ci.yml", ".env.example")
        for line in _repo_file(name).splitlines()
        if uri.search(line)
    ]
    assert offenders == [], f"a credentialed URI is committed: {offenders}"
