"""Drive one seat with a headless Claude Sonnet subprocess.

The natural mechanism, confirmed working on this machine before anything was
built around it: `claude --print --dangerously-skip-permissions --allowedTools
Bash -- "<prompt>"` runs one non-interactive, single-process Claude session
that is itself agentic - it keeps calling the `Bash` tool (here, `seat_cli`)
in a loop until it decides the game is over or it gives up, all inside one
`claude` invocation. `--` before the prompt is load-bearing: `--allowedTools`
is variadic ("Bash <tools...>", `claude --help`) and without a separator it
swallows the prompt text as more tool names, which fails with "Input must be
provided either through stdin or as a prompt argument" - discovered by
running the bare command by hand before writing this module, not assumed.

**Fallback path.** If `claude` is not on PATH, or spawning it fails for any
reason, `start` never raises - it reports `mechanism: "fallback"` and hands
back the exact prompt and uid a human would need to run the same session by
hand in another terminal:

    claude --print --dangerously-skip-permissions --allowedTools Bash -- "<prompt>"

copy-pasted anywhere `claude` and the `mcp-seat` console script (2b T11) are
both on `PATH` - the prompt no longer names a repo directory to `cd` into.
The game is fully playable this way; only the automatic spawn is
unavailable. The UI surfaces this box whenever `mechanism` is `"fallback"`.

**"Visibly alive."** This module does not parse the subprocess's own
reasoning - the ground truth for "what did the AI seat last do" is the game's
own audit log (`audit.entries`, filtered to this seat's actions), which is
exactly as accurate as the log the human's own actions land in, and involves
no guessing about the shape of Claude's stdout. What this module *does* track
per uid is process liveness (`running`), its exit code once it has one, and a
tail of stdout/stderr for surfacing a crash - "thinking" is simply "the
subprocess is still running and has not asked for anything".

That same liveness has a second reader, and a stricter one: `activity` (and
`why_gone` beside it) answers `WORKING` / `STARTING` / `GONE` for
`ai_pregame.py`, which will take a seat's own CR 103.5 declaration away from
it when nothing is playing that seat. `status` is written for a human reading
a panel and may hedge; `activity` may not, so it is a separate method with
three defined answers, and it errs towards `GONE` for anything it cannot
establish - see its docstring for which way each failure falls and why.
"""

from __future__ import annotations

import contextlib
import importlib.resources
import os
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from . import k8s_seats, match_metrics, session_seats
from .agent_settings import AgentSettings

# Re-exported deliberately: `k8s_seats` defines these because it cannot
# import this module (the dependency runs the other way), but the role is a
# runner-lifecycle fact rather than a kubernetes one, so every other caller
# reads them off `ai_seat` - see `k8s_seats.ROLE_SEAT`'s own note.
from .k8s_seats import ROLE_ADVISOR, ROLE_SEAT

__all__ = ["ROLE_ADVISOR", "ROLE_SEAT", "AiSeatRegistry", "AiSeatRunner", "registry"]

#: How many lines of stdout/stderr are kept per runner - enough to show a
#: crash's own error text without holding a whole game transcript in memory
#: for a process that, unlike the audit log, is not the source of truth for
#: what happened in the game.
TAIL_LINES = 200

#: What `AiSeatRegistry.activity` is allowed to conclude about one seat. Three
#: values, not two, because "has not answered yet" splits into two cases that
#: want opposite treatment from `ai_pregame.py`'s backstop:
#:
#: - `WORKING` - a process or an agent holds this seat and is mid-turn. It is
#:   thinking, and however long that takes it is going to answer for itself.
#: - `STARTING` - the seat has been handed over but is not yet able to act
#:   (the container is still booting). It has not had its chance yet, so no
#:   grace period should be running against it.
#: - `GONE` - nothing is playing this seat: never started, failed to start,
#:   exited, errored, or finished its turn without acting. Only this one is
#:   evidence that the human is waiting on nobody.
WORKING = "working"
STARTING = "starting"
GONE = "gone"

#: The `K8sSeats.status` states in which a seat's pod is still alive, and so
#: (after its game is over) still finishing its post-game work -
#: `AiSeatRegistry.finishing`.
FINISHING_K8S_STATES = frozenset({"pending", "idle", "thinking"})


def ai_seat_mode() -> str:
    """`subprocess` (the default, a one-shot `claude --print` per game),
    `wrapper` (hand the seat to the driver, which drives a long-lived
    interactive claude that remembers previous games), or `kubernetes` (each
    AI seat gets its own Job - agent plus driver sidecar - scheduled and
    watched by `k8s_seats.K8sSeats`), or `session` (each AI seat is a Session
    of the session operator - `session_seats.SessionSeats`)."""
    return (os.environ.get("AI_SEAT_MODE") or "subprocess").strip().lower()


def driver_url() -> str:
    return (os.environ.get("DRIVER_URL") or "http://driver:8090").strip()


def driver_urls() -> list[str]:
    """The ordered candidate driver base URLs a wrapper-mode dispatch may
    try, most preferred first.

    `DRIVER_URLS` (comma-separated) lists them explicitly - the Opus-vs-Opus
    compose file (`docker-compose.aivai.yml`, DR7) sets one per seat so two
    AI seats in the same game land on two different driver containers
    instead of the second one 409ing against the first's "one container, one
    match" limit (`mtg_agent/driver/app.py:assign`). Unset - every other
    deployment today (`docker-compose.yml`, the kubernetes seat Job) - this
    is `[driver_url()]`: one element, so `_dispatch_to_driver` takes the
    exact single-driver code path it always has, byte-identical to before
    `DRIVER_URLS` existed."""
    raw = os.environ.get("DRIVER_URLS")
    if raw is None or not raw.strip():
        return [driver_url()]
    urls = [candidate.strip() for candidate in raw.split(",") if candidate.strip()]
    return urls or [driver_url()]


def api_service_url() -> str:
    """Where this seat's `api_base` points, for the `subprocess` and
    `wrapper` mechanisms - the lobby-side counterpart of
    `K8sSettings.from_env`'s `API_SERVICE_URL` read (`k8s_seats.py`), same
    env var and same default, so all three mechanisms agree on where the api
    actually lives regardless of what host a caller's request arrived on.
    Deliberately never derived from the incoming request: after the six-way
    cut, `POST /api/ui/games` and `POST .../ai-seat/start` both arrive at the
    lobby, not the api, so a request-derived URL would point every seat at
    the lobby and every seat call would 404."""
    return (
        os.environ.get("API_SERVICE_URL") or "http://mtg-stack.mtg-engine.svc.cluster.local:8000"
    ).strip()


def _driver_client(base_url: str) -> httpx.Client:
    # Two very different calls share this client: the one-time dispatch
    # handoff (`POST /dispatch`, accepting the assignment - not the whole
    # match) and the play UI's own ~1.2s `GET /status` poll, relayed through
    # `_live_driver_status`/`_driver_activity` to whatever is dispatched
    # right now. Both are ordinary request/response round trips to a driver
    # on the same network, never a long-poll; 30s is a generous bound
    # against jitter and a driver mid-boot, not a step expected to take that
    # long.
    return httpx.Client(base_url=base_url, timeout=30.0)


def claude_available() -> bool:
    return shutil.which("claude") is not None


#: Which brief each role is given. A seat plays; an advisor (B5's buddy)
#: watches the same board through its human's eyes and proposes - two
#: genuinely different jobs, so two briefs rather than one with an `if` in
#: it. Both are package data, read the same way (see `load_brief`).
BRIEF_FILES = {ROLE_SEAT: "ai_seat_brief.md", ROLE_ADVISOR: "ai_buddy_brief.md"}


def load_brief(role: str = ROLE_SEAT) -> str:
    """The raw brief text for `role`, unfilled - package data (2b T11), read
    the same way regardless of how this package got installed
    (editable/path install, a wheel, a wheel unpacked into a container
    image), unlike a repo-relative path: once `ai_seat.py`'s repo
    (`magic-cards-lobby`, per 2b's decomposition map) is a separate container
    from the api's, there is no `docs/` checkout sitting next to it to read
    from disk.

    An unrecognised role reads the seat's brief rather than raising: this is
    on the start path of a seat whose game is already booted, and a brief is
    not the place to refuse one."""
    name = BRIEF_FILES.get(role, BRIEF_FILES[ROLE_SEAT])
    return importlib.resources.files("magic_cards_model_api").joinpath("docs", name).read_text()


def build_prompt(
    *, uid: str, game_id: str, player: str, api_base: str, role: str = ROLE_SEAT
) -> str:
    """The brief for `role` plus this runner's own identifiers, substituted
    in - the same shape a human dispatching a player through `mcp-seat` would
    be given by hand (see `docs/ai_seat_brief.md`, adapted from the CLI
    playtest brief this project already uses, and `docs/ai_buddy_brief.md`
    for the advisor).

    The opening line differs by role because the credential does: a seat
    *is* `player`, while an advisor reads `player`'s view and may not act on
    it (`game_access.py` refuses every mutating request it makes), so
    telling a buddy it is "seated as" the human is the one sentence that
    would make it try."""
    filled = load_brief(role).format(uid=uid, game_id=game_id, api_base=api_base)
    if role == ROLE_ADVISOR:
        opening = (
            f"You are advising {player!r} in game {game_id}, advisor uid {uid}, "
            f"API at {api_base}. You are not seated: you advise, you do not act."
        )
    else:
        opening = (
            f"You are seated as {player!r} in game {game_id}, seat uid {uid}, API at {api_base}."
        )
    return f"{opening}\n\n{filled}"


def command_for(prompt: str, agent: AgentSettings) -> list[str]:
    """The argv `claude` is spawned with. `--` is load-bearing - see the
    module docstring for why omitting it breaks the prompt."""
    return [
        "claude",
        "--print",
        *agent.claude_args(),
        "--dangerously-skip-permissions",
        "--allowedTools",
        "Bash",
        "--",
        prompt,
    ]


@dataclass
class AiSeatRunner:
    """One AI seat's (or advisor's) subprocess and what is known about it
    right now."""

    uid: str
    game_id: str
    player: str
    api_base: str
    agent: AgentSettings
    role: str = ROLE_SEAT
    """`ROLE_SEAT` or `ROLE_ADVISOR` - which brief this process was given
    (`build_prompt`) and what the UI is told it is looking at."""
    process: subprocess.Popen[str] | None = None
    started_at: float = field(default_factory=time.monotonic)
    ended_at: float | None = None
    returncode: int | None = None
    stdout_tail: list[str] = field(default_factory=list)
    stderr_tail: list[str] = field(default_factory=list)
    error: str | None = None
    """Set when the subprocess itself could not be spawned at all - distinct
    from `returncode` (spawned fine, then exited non-zero) so the UI can tell
    "never started" from "ran and then stopped/crashed"."""
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def running(self) -> bool:
        if self.process is None:
            return False
        return self.process.poll() is None

    def _pump(self, stream: Any, tail: list[str]) -> None:
        for line in iter(stream.readline, ""):
            with self._lock:
                tail.append(line.rstrip("\n"))
                del tail[:-TAIL_LINES]
        stream.close()

    def start(self) -> None:
        prompt = build_prompt(
            uid=self.uid,
            game_id=self.game_id,
            player=self.player,
            api_base=self.api_base,
            role=self.role,
        )
        try:
            # 2b T11: no `cwd=API_REPO` any more - `claude` runs `mcp-seat`
            # (an installed console script, reachable on `PATH` regardless of
            # cwd; see `load_brief`) rather than `cd {api_repo} && ... -m
            # magic_cards_model_api.seat_cli`. There is no single "repo
            # directory" left to pin `claude` itself to once this module's
            # own repo (`magic-cards-lobby`) is a container without the
            # api's checkout beside it - it inherits this process's cwd.
            self.process = subprocess.Popen(
                command_for(prompt, self.agent),
                env={**os.environ, **self.agent.env()},
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
            )
        except OSError as exc:
            self.error = f"could not spawn claude: {exc}"
            return
        threading.Thread(
            target=self._pump, args=(self.process.stdout, self.stdout_tail), daemon=True
        ).start()
        threading.Thread(
            target=self._pump, args=(self.process.stderr, self.stderr_tail), daemon=True
        ).start()
        threading.Thread(target=self._wait, daemon=True).start()

    def _wait(self) -> None:
        assert self.process is not None
        self.process.wait()
        self.returncode = self.process.returncode
        self.ended_at = time.monotonic()

    def stop(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()

    def status(self) -> dict[str, Any]:
        with self._lock:
            stdout_tail = list(self.stdout_tail[-20:])
            stderr_tail = list(self.stderr_tail[-20:])
        if self.error is not None:
            state = "error"
        elif self.running():
            state = "thinking"
        elif self.returncode == 0:
            state = "stopped"
        elif self.returncode is not None:
            state = "error"
        else:
            state = "starting"
        return {
            "uid": self.uid,
            "player": self.player,
            "role": self.role,
            "mechanism": "subprocess",
            "state": state,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "returncode": self.returncode,
            "error": self.error,
            "stdout_tail": stdout_tail,
            "stderr_tail": stderr_tail,
        }


def _not_stalled_while_controlled(status: dict[str, Any] | None) -> dict[str, Any] | None:
    """A `stalled` seat whose player somebody else is deciding for, restated.

    CR 723.5: while another player controls this seat's player (Emrakul, the
    Promised End), every choice is theirs, so an agent with nothing running
    is exactly right - not the stranded seat `stalled` warns about. Reported
    `idle`, with the engine's own sentence as the reason."""
    if not status or status.get("state") != "stalled":
        return status
    from . import player_control
    from .store import store

    game_id, player = status.get("game_id"), status.get("player")
    game = store.get(game_id) if isinstance(game_id, str) else None
    if game is None or not isinstance(player, str):
        return status
    controller = player_control.decider(game, player)
    if controller == player:
        return status
    return {**status, "state": "idle", "reason": player_control.refusal(controller, player)}


class AiSeatRegistry:
    """Every AI seat runner this process has started, keyed by seat uid -
    process-lifetime state, same as `store.GameStore`: a restart forgets it,
    and that is fine, since a restarted server has also forgotten every game."""

    def __init__(self) -> None:
        self._runners: dict[str, AiSeatRunner] = {}
        self._dispatched: dict[str, dict[str, Any]] = {}
        #: uid -> why this seat could not be handed to anything at all (no
        #: `claude` on PATH, a driver that did not answer). A seat here is
        #: `GONE` and will stay `GONE`: nothing was started, so nothing is
        #: coming.
        self._unavailable: dict[str, str] = {}
        #: uid -> the `mechanism: "fallback"` status `start` last answered
        #: for it. Kept so `status()` can still answer for a uid nothing is
        #: running, which is what makes a failure *pollable*: the play UI
        #: reads liveness off `decks_api.game_seats` -> `status()`, and a
        #: `None` there renders as a bare "not started" with no reason,
        #: indistinguishable from a runner nobody ever asked for. It matters
        #: most for a buddy, which is started once at game creation and so
        #: has no other answer anywhere for the human to read, and it is
        #: right for a seat too. Written and cleared in lockstep with
        #: `_unavailable`.
        self._fallbacks: dict[str, dict[str, Any]] = {}
        #: uid -> game id, for every F1 follow-up Job this process scheduled.
        #: A cache for `finishing` and `release` only: the cluster is what
        #: says whether one runs (`followup_running`).
        self._followups: dict[str, str] = {}
        self._lock = threading.Lock()

    def _dispatch_to_driver(
        self,
        *,
        uid: str,
        game_id: str,
        player: str,
        api_base: str,
        agent: AgentSettings,
        role: str = ROLE_SEAT,
    ) -> dict[str, Any]:
        """Hand this seat to the driver. Never raises: an unreachable driver
        comes back as a fallback, exactly like a missing `claude` binary, so
        the UI has something to show and the game stays playable.

        `role` rides in the dispatch payload (`DispatchIn.role`), where the
        driver's `assign` reads it to pick the advisor prose.

        **Routing (DR7).** `driver_urls()` is the ordered candidate list;
        `DRIVER_URLS` unset makes it one element, and this method then takes
        exactly the single-driver path it always has - one `/dispatch` call,
        no `/status` probe first, the exact fallback reason text a caller
        elsewhere in this codebase may already be matching on. With more
        than one candidate, this picks the first whose own `GET /status`
        reports nothing assigned to it (idle - `_driver_busy_reason`), then
        dispatches to it; a `409` there (the driver was claimed by another
        request between the probe and this call) moves on to the next
        candidate rather than giving up, and each driver a seat lands on
        holds it (the driver refuses a second assignment with the same
        `409`), so two seats of one game are never sent to the same driver.
        All candidates busy or unreachable gives the same fallback shape,
        naming every driver tried and why."""
        payload: dict[str, Any] = {
            "uid": uid,
            "game_id": game_id,
            "player": player,
            "api_base": api_base,
            "agent": agent.to_wire(),
        }
        if role != ROLE_SEAT:
            # Only for a non-default role, so a driver that predates B5
            # receives the body it always received. `DispatchIn.role`
            # defaults to `seat`, so absence keeps meaning what it meant.
            payload["role"] = role

        bases = driver_urls()
        if len(bases) <= 1:
            # Unchanged from before DRIVER_URLS existed: no idle probe, one
            # dispatch attempt, the same fallback reason wording. Kept as its
            # own branch rather than folded into the loop below so that
            # wording can never drift out from under whatever already reads
            # it - see the docstring.
            base = bases[0]
            try:
                with _driver_client(base) as client:
                    response = client.post("/dispatch", json=payload)
                    response.raise_for_status()
                    answer = response.json()
            except Exception as exc:  # report, never raise - see the docstring
                return {
                    "uid": uid,
                    "player": player,
                    "role": role,
                    "mechanism": "fallback",
                    "state": "not_started",
                    "reason": f"the driver at {base} could not be reached: {exc}",
                }
            return {
                "uid": uid,
                "player": player,
                "role": role,
                "game_id": game_id,
                "mechanism": "wrapper",
                "state": "dispatched",
                "deck": answer.get("deck"),
                "turn_id": answer.get("turnId"),
                "confidence": answer.get("confidence"),
                "archetype": answer.get("archetype"),
                "driver": base,
                "dispatched_at": time.time(),
            }

        tried: list[str] = []
        for base in bases:
            busy_reason = self._driver_busy_reason(base)
            if busy_reason is not None:
                tried.append(f"{base} ({busy_reason})")
                continue
            try:
                with _driver_client(base) as client:
                    response = client.post("/dispatch", json=payload)
            except Exception as exc:  # noqa: BLE001 - try the next candidate
                tried.append(f"{base} (unreachable: {exc})")
                continue
            if response.status_code == 409:
                # The idle probe above raced a concurrent dispatch - the
                # driver's own refusal is the authority here, not the
                # now-stale probe, so this moves on exactly as a driver that
                # never looked idle would.
                detail = None
                with contextlib.suppress(Exception):  # a non-JSON 409 body is still a 409
                    detail = response.json().get("detail")
                tried.append(f"{base} (busy: {detail or 'assigned between probe and dispatch'})")
                continue
            try:
                response.raise_for_status()
                answer = response.json()
            except Exception as exc:  # noqa: BLE001 - try the next candidate
                tried.append(f"{base} (dispatch failed: {exc})")
                continue
            return {
                "uid": uid,
                "player": player,
                "role": role,
                "game_id": game_id,
                "mechanism": "wrapper",
                "state": "dispatched",
                "deck": answer.get("deck"),
                "turn_id": answer.get("turnId"),
                "confidence": answer.get("confidence"),
                "archetype": answer.get("archetype"),
                "driver": base,
                "dispatched_at": time.time(),
            }
        return {
            "uid": uid,
            "player": player,
            "role": role,
            "mechanism": "fallback",
            "state": "not_started",
            "reason": "every driver was busy or unreachable: " + "; ".join(tried),
        }

    def _driver_busy_reason(self, base: str) -> str | None:
        """`None` if `base`'s own `GET /status` reports nothing assigned to
        it (idle - a candidate `_dispatch_to_driver` may try); otherwise why
        it is not one right now, for the fallback message when every
        candidate is skipped: the game it already holds (`/status`'s
        `gameId`, set from the driver's own `current["assignment"]`), or
        that it could not be reached at all. Only consulted when routing
        among more than one driver."""
        try:
            with _driver_client(base) as client:
                answer = client.get("/status").json()
        except Exception as exc:  # noqa: BLE001 - an unreachable driver is not a candidate
            return f"unreachable: {exc}"
        game_id = answer.get("gameId")
        if game_id:
            return f"holding game {game_id}"
        return None

    def _dispatch_to_kubernetes(
        self,
        *,
        uid: str,
        game_id: str,
        player: str,
        agent: AgentSettings,
        role: str = ROLE_SEAT,
    ) -> dict[str, Any]:
        """Hand this seat to `K8sSeats`. Never raises: `k8s_seats.get()`
        failing to load any cluster config, or `create_namespaced_job` itself
        failing for any reason other than 409 AlreadyExists (`K8sSeats.start`
        pops its own seat record and re-raises rather than swallowing this,
        so a retry actually retries instead of finding a stale, already-
        `already_started` seat for a Job that was never created), come back
        as a fallback exactly like an unreachable driver - the registry's
        "never raises" contract does not get to make an exception for this
        mechanism just because it usually behaves."""
        try:
            return k8s_seats.get().start(
                uid=uid, game_id=game_id, player=player, agent=agent, role=role
            )
        except Exception as exc:  # noqa: BLE001 - report, never raise - see the docstring
            return {
                "uid": uid,
                "player": player,
                "role": role,
                "mechanism": "fallback",
                "state": "not_started",
                "reason": f"kubernetes seat scheduling failed: {exc}",
            }

    def _live_driver_status(self, dispatched: dict[str, Any]) -> dict[str, Any]:
        """`dispatched` refreshed from the driver's own `/status`.

        The dispatch answer is a snapshot of one instant - the instant the
        seat was handed over - and returning it unchanged for the rest of the
        game is how an agent that died, hit an auth error, or simply gave up
        kept reporting `state: "dispatched"` to the play UI forever. The
        driver knows better, so ask it; an unreachable driver is itself worth
        reporting, and never raises past here, because this is on the UI's
        poll path.
        """
        status = dict(dispatched)
        try:
            with _driver_client(status.get("driver") or driver_url()) as client:
                answer = client.get("/status").json()
        except Exception as exc:  # noqa: BLE001 - a poll must not 500 the panel
            return status | {"state": "unreachable", "last_error": f"driver unreachable: {exc}"}
        last_error = answer.get("lastError")
        # What the agent is doing right now - one coarse word the driver
        # read off the wrapper's transcript watcher (`mtg_agent/wrapper/
        # activity.py`), carried onto this status because the play UI's AI
        # pill is what shows it. Never a raise and never a KeyError: a
        # driver too old to report it, or one whose agent is unreachable,
        # leaves this `None` and the pill falls back to the state word it
        # has always shown.
        activity = answer.get("agentActivity")
        status["activity"] = activity if isinstance(activity, dict) else None
        status["last_error"] = last_error
        status["last_turn_id"] = answer.get("lastTurnId")
        status["reflected"] = bool(answer.get("reflected"))
        if last_error:
            # The one state the UI paints red and offers a way out of.
            status["state"] = "error"
        elif answer.get("pending"):
            status["state"] = "pending"
        elif "turnActive" in answer and k8s_seats.stranded(answer):
            # Nothing has played this seat past the grace: not the healthy
            # `dispatched` - the same `stalled` `k8s_seats.driver_seat_state`
            # reports for the kubernetes mechanism.
            status["state"] = "stalled"
        return status

    def start(
        self,
        *,
        uid: str,
        game_id: str,
        player: str,
        api_base: str,
        agent: AgentSettings,
        role: str = ROLE_SEAT,
    ) -> dict[str, Any]:
        """Start (or report the existing) runner for `uid`.

        Three mechanisms, chosen by `AI_SEAT_MODE`. `subprocess` (the
        default) spawns a one-shot `claude --print` that forgets the game the
        moment it ends. `wrapper` hands the seat to the driver, which pushes
        turns into a long-lived interactive claude that carries guides and
        notes across games. `kubernetes` schedules one Job (agent plus driver
        sidecar) per seat via `k8s_seats.K8sSeats`.

        `role` is `ROLE_SEAT` or `ROLE_ADVISOR` (B5's buddy) and is the only
        thing that differs between the two: **a buddy reuses this machinery
        rather than cloning it**, so it gets the same three mechanisms, the
        same idempotent start, the same `_unavailable` bookkeeping and the
        same release path a seat does. Per mechanism the role picks the brief
        (`build_prompt`), rides in the driver's dispatch payload
        (`DispatchIn.role`), or picks the Job's name and role label
        (`k8s_seats.build_job`).

        Never raises in any mode: an unavailable `claude` binary, one that
        fails to spawn, an unreachable driver, or a kubernetes seat that could
        not be scheduled (no cluster config, a transport error under the
        Job's create call) all come back as `mechanism: "fallback"` - see the
        module docstring. That stance is not relaxed for an advisor and is
        the reason a buddy is safe to start at all: a buddy is strictly
        optional to play, so a failure to start one must leave a fully
        playable game and a status the UI can render, never an error that
        blocks anything. Calling this again for a uid already started
        returns its current status rather than starting a second runner.
        """
        mode = ai_seat_mode()
        if mode == session_seats.MECHANISM:
            return self.start_session(
                uid=uid, game_id=game_id, player=player, agent=agent, role=role
            )
        if mode in ("wrapper", "kubernetes"):
            with self._lock:
                if uid in self._dispatched:
                    return self._dispatched[uid]
            if mode == "kubernetes":
                status = self._dispatch_to_kubernetes(
                    uid=uid, game_id=game_id, player=player, agent=agent, role=role
                )
            else:
                status = self._dispatch_to_driver(
                    uid=uid,
                    game_id=game_id,
                    player=player,
                    api_base=api_base,
                    agent=agent,
                    role=role,
                )
            # Recorded either way: a dispatch that failed used to be entirely
            # silent here - the UI got a "fallback" status and the container
            # log said nothing, so an unreachable driver looked exactly like
            # an agent that was simply thinking. `.get`, not `[...]`: a
            # kubernetes dispatch can come back `{}` if the seat was released
            # out from under it between `K8sSeats.start` creating the Job and
            # reading its own status back - this must not crash the register.
            if status.get("mechanism") in ("wrapper", "kubernetes"):
                with self._lock:
                    self._dispatched[uid] = status
                    # A uid that failed to dispatch once (driver unreachable,
                    # say) and now succeeds is no longer "unavailable" - stale
                    # here would otherwise outlive the seat it described and
                    # surface in `release()`'s `was_unavailable` for a seat
                    # that, in the end, actually ran.
                    self._unavailable.pop(uid, None)
                    self._fallbacks.pop(uid, None)
                if role == ROLE_SEAT:
                    match_metrics.dispatched(game_id, uid, status["mechanism"])
                if status["mechanism"] == "kubernetes":
                    note = f"scheduled as kubernetes Job {status.get('job')}"
                    if role != ROLE_SEAT:
                        note = f"{role}: {note}"
                else:
                    note = (
                        f"handed to the driver at {status['driver']}: deck="
                        f"{status.get('deck') or 'unrecognised'} "
                        f"({status.get('confidence') or 'no classification'}) "
                        f"turn={status.get('turn_id')}"
                    )
            else:
                reason = status.get("reason") or "the seat did not start"
                note = f"NOT STARTED - {reason}"
                with self._lock:
                    self._unavailable[uid] = str(reason)
                    self._fallbacks[uid] = status
            from . import audit  # lazy: ai_seat is imported by modules audit imports

            audit.record(game_id, "ai_seat", player=player, note=note, role=role)
            return status

        with self._lock:
            existing = self._runners.get(uid)
        if existing is not None:
            return existing.status()

        prompt = build_prompt(uid=uid, game_id=game_id, player=player, api_base=api_base, role=role)
        if not claude_available():
            missing = "the `claude` CLI is not on PATH in this server process"
            fallback = {
                "uid": uid,
                "player": player,
                "role": role,
                "mechanism": "fallback",
                "state": "not_started",
                "reason": missing,
                "command": " ".join(command_for(prompt, agent)),
                "prompt": prompt,
            }
            with self._lock:
                self._unavailable[uid] = missing
                self._fallbacks[uid] = fallback
            return fallback

        runner = AiSeatRunner(
            uid=uid, game_id=game_id, player=player, api_base=api_base, agent=agent, role=role
        )
        runner.start()
        with self._lock:
            self._runners[uid] = runner
            # Same reasoning as the wrapper branch above: a uid that could not
            # start earlier and now has - even if this particular spawn goes
            # on to fail - is no longer the "nothing was ever started" case
            # `_unavailable` exists to record.
            self._unavailable.pop(uid, None)
            self._fallbacks.pop(uid, None)
        status = runner.status()
        if status["state"] != "error" and role == ROLE_SEAT:
            match_metrics.dispatched(game_id, uid, "subprocess")
        if status["state"] == "error":
            # Spawn itself failed (`runner.error` set) - report the fallback
            # command alongside the error, rather than leaving the caller
            # with only "error" and no way to proceed by hand.
            status["mechanism"] = "fallback"
            status["command"] = " ".join(command_for(prompt, agent))
            status["prompt"] = prompt
        return status

    def start_session(
        self,
        *,
        uid: str,
        game_id: str,
        player: str,
        agent: AgentSettings,
        role: str = ROLE_SEAT,
    ) -> dict[str, Any]:
        """A seat as a Session of the agent operator, whatever `AI_SEAT_MODE` is: the lobby's
        in session mode, a simulator match's opponent always."""
        try:
            manager = session_seats.manager()
            if manager.has(uid) and manager.status(uid)["state"] != "stalled":
                return manager.status(uid)
            status = manager.start(uid=uid, game_id=game_id, player=player, agent=agent, role=role)
        except ValueError as exc:
            status = {
                "uid": uid,
                "player": player,
                "role": role,
                "mechanism": "fallback",
                "state": "not_started",
                "reason": str(exc),
            }
        with self._lock:
            if status["mechanism"] == "fallback":
                self._unavailable[uid] = status["reason"]
                self._fallbacks[uid] = status
                note = f"NOT STARTED - {status['reason']}"
            else:
                self._unavailable.pop(uid, None)
                self._fallbacks.pop(uid, None)
                if role == ROLE_SEAT:
                    match_metrics.dispatched(game_id, uid, session_seats.MECHANISM)
                note = f"started as an agent session in pool {status['pool']}"
        from . import audit  # lazy: ai_seat is imported by modules audit imports

        audit.record(game_id, "ai_seat", player=player, note=note, role=role)
        return status

    def start_after_game(self, game_id: str) -> None:
        """The finished game's after-game Sessions (`SessionSeats.start_after`)."""
        with contextlib.suppress(ValueError):  # no session operator configured
            session_seats.manager().start_after(game_id)

    def after_game_pending(self, game_id: str) -> bool:
        try:
            return session_seats.manager().after_pending(game_id)
        except ValueError:
            return False

    def _session(self, uid: str) -> session_seats.SessionSeats | None:
        """The session-seat manager when it holds `uid`, in any mode."""
        try:
            manager = session_seats.manager()
        except ValueError:
            return None
        return manager if manager.has(uid) else None

    def _driver_activity(self, dispatched: dict[str, Any]) -> str:
        """What the driver (or, in kubernetes mode, `K8sSeats.status`) says
        about a seat it was handed.

        `pending` is the driver still trying to reach an agent container that
        is restarting (up to `AGENT_BOOT_WAIT_SECONDS`) - handed over, not yet
        able to act, so `STARTING`. `turn_active` is the honest "claude has
        this turn and has not finished it" signal: the wrapper plays a whole
        match inside one long turn, so a turn that has *finished* while the
        game is still in its pregame means the agent stopped playing - which
        is the exact shape of the hang `ai_pregame.py` exists for, and is
        `GONE` however healthy the container still looks.

        The kubernetes mechanism is treated the same way: `K8sSeats.status`'s
        `pending`/`thinking` states map to `STARTING`/`WORKING`, and every
        other state (`idle`, `gone`, `error`, or a seat `K8sSeats` no longer
        knows about at all) maps to `GONE` - including a transient failure
        reading it at all (a Kubernetes API hiccup must not take down the
        pregame backstop's polling thread any more than an unreachable
        driver is allowed to below).
        """
        if dispatched.get("mechanism") == "kubernetes":
            try:
                status = k8s_seats.get().status(dispatched.get("uid"))
            except Exception:  # noqa: BLE001 - an erroring cluster is a gone seat
                return GONE
            if not status:
                return GONE
            state = status.get("state")
            if state == "pending":
                return STARTING
            if state == "thinking":
                return WORKING
            return GONE
        try:
            with _driver_client(dispatched.get("driver") or driver_url()) as client:
                answer = client.get("/status").json()
        except Exception:  # noqa: BLE001 - an unreachable driver is a gone seat
            return GONE
        if answer.get("lastError"):
            return GONE
        if answer.get("pending"):
            return STARTING
        if answer.get("turnActive") or answer.get("agentBusy"):
            # `agentBusy`: claude holds a turn the driver did not push (a
            # background task woke it, or a message went to the wrapper
            # directly) - playing all the same.
            return WORKING
        # An older driver that does not report `turnActive` at all: fall back
        # to "it was dispatched and has not errored", which is the most this
        # can honestly claim. Never silently upgraded to WORKING on a missing
        # key - `lastTurnId` being set is what says a turn was ever pushed.
        return WORKING if answer.get("lastTurnId") and "turnActive" not in answer else GONE

    def activity(self, uid: str) -> str:
        """Is anything actually playing this seat right now: `WORKING`,
        `STARTING` or `GONE`.

        The question `ai_pregame.py`'s backstop needs answered before it takes
        a decision away from a seat. It is deliberately *not* the same as
        `status`, which is written for a human reading a panel: this returns
        one of three words with a defined meaning for that one caller, and
        errs towards `GONE` for anything it cannot establish - a seat nobody
        ever started, a driver that does not answer - because the failure of
        `GONE` is a bot's default keep, while the failure of `WORKING` is a
        human stranded at a panel with no button that moves.
        """
        manager = self._session(uid)
        if manager is not None:
            state = manager.status(uid)["state"]
            return {"thinking": WORKING, "pending": STARTING}.get(state, GONE)
        with self._lock:
            dispatched = self._dispatched.get(uid)
            runner = self._runners.get(uid)
        if dispatched is not None:
            return self._driver_activity(dispatched)
        if runner is None:
            # Never started, or started and refused (`_unavailable`). Either
            # way nothing is playing this seat.
            return GONE
        if runner.error is not None or runner.returncode is not None:
            return GONE
        return WORKING if runner.running() else STARTING

    def why_gone(self, uid: str) -> str:
        """One line of evidence for a `GONE` verdict, for the audit log.

        The backstop declaring for a seat is a decision taken away from a
        player; a transcript that says only "automatic" leaves nobody able to
        tell a crashed agent from a missing binary from an agent that quietly
        gave up.
        """
        manager = self._session(uid)
        if manager is not None:
            return manager.status(uid)["reason"] or "its agent session is not playing"
        with self._lock:
            dispatched = self._dispatched.get(uid)
            runner = self._runners.get(uid)
            unavailable = self._unavailable.get(uid)
        if dispatched is not None:
            if dispatched.get("mechanism") == "kubernetes":
                try:
                    k8s_status = k8s_seats.get().status(uid)
                except Exception:  # noqa: BLE001 - a generic fallback beats a raise here
                    k8s_status = None
                # `K8sSeats.status`'s own `reason` names the actual cause -
                # "driver unreachable", "job <name> is missing from the
                # cluster", `ImagePullBackOff`, a terminated container's
                # reason - which is worth far more on the audit log than the
                # one generic line every kubernetes seat used to get here
                # regardless of why it was gone.
                if k8s_status and k8s_status.get("reason"):
                    return str(k8s_status["reason"])
            return "the driver reports no live turn for this seat"
        if runner is not None:
            if runner.error is not None:
                return runner.error
            if runner.returncode is not None:
                return f"the seat's claude subprocess exited {runner.returncode}"
            return "the seat's claude subprocess is not running"
        if unavailable is not None:
            return unavailable
        return "no process or agent was ever started for this seat"

    def finishing(self, uid: str) -> bool:
        """Is whatever this registry started for `uid` still alive, and so
        (once its game is over) still doing its post-game work: the
        reflection turn, the Opus review, the handover.

        The question `lobby.post_game_work` asks of every seat and advisor
        uid of a finished game. Per mechanism:

        - `kubernetes`: `K8sSeats.status` reports `pending`, `idle` or
          `thinking` - the pod is still there. The driver ends its own Job
          after the handover (`exit_after_match`), which reads back `gone`.
        - `wrapper`: the driver's `/status` `gameId` is still this
          dispatch's game. A driver that has retired, or moved on to another
          game, is not finishing this one.
        - `subprocess`: the process is still running.

        Everything else is `False`: a uid nothing was started for, a
        fallback, and any error reading the answer - a registry that cannot
        tell must not hold a finished game's row in "recording plays..."
        forever.

        F1's follow-up is post-game work too: a follow-up Job this registry
        scheduled for `uid` that is still running counts as finishing.
        `lobby.post_game_work` also reads the ledger for the follow-ups
        another replica scheduled (`followup_running`).
        """
        with self._lock:
            dispatched = self._dispatched.get(uid)
            runner = self._runners.get(uid)
            followup = uid in self._followups
        if followup and self.followup_running(uid):
            return True
        try:
            if dispatched is not None:
                if dispatched.get("mechanism") == "kubernetes":
                    status = k8s_seats.get().status(uid)
                    return bool(status) and status.get("state") in FINISHING_K8S_STATES
                with _driver_client(dispatched.get("driver") or driver_url()) as client:
                    answer = client.get("/status").json()
                return bool(answer.get("gameId")) and answer["gameId"] == dispatched.get("game_id")
            return runner is not None and bool(runner.running())
        except Exception:  # noqa: BLE001 - an unanswerable seat is not finishing
            return False

    def start_followup(
        self, *, uid: str, game_id: str, player: str, role: str, followup: dict[str, Any]
    ) -> dict[str, Any]:
        """Schedule F1's follow-up DSL-development Job for `uid`'s unfinished
        handover: one bounded Opus turn (`AgentSettings.review_default()`)
        run as `uid` itself - the credential `game_access` already binds to
        `player` - so it can act as that player and nobody else, and nothing
        is minted or widened.

        Kubernetes mode only: a follow-up needs a pod of its own with a
        fresh /guides clone. Every other mode answers `state: unavailable`
        with the reason. Never raises: a cluster that refuses answers
        `state: failed`. `followup` is the payload `app.py` built from the
        ledger; `state` is otherwise `scheduled`, or `exists` when the
        cluster already held this uid's follow-up."""
        mode = ai_seat_mode()
        if mode != "kubernetes":
            return {
                "uid": uid,
                "mechanism": None,
                "state": "unavailable",
                "reason": (
                    f"AI_SEAT_MODE={mode}: a follow-up runs only as a kubernetes Job, "
                    "with a /guides clone of its own"
                ),
            }
        try:
            status = k8s_seats.get().start_followup(
                uid=uid,
                game_id=game_id,
                player=player,
                role=role,
                agent=AgentSettings.review_default(),
                followup=followup,
            )
        except Exception as exc:  # noqa: BLE001 - report, never raise
            return {
                "uid": uid,
                "mechanism": "kubernetes",
                "state": "failed",
                "reason": f"kubernetes follow-up scheduling failed: {exc}",
            }
        with self._lock:
            self._followups[uid] = game_id
        return status

    def followup_running(self, uid: str) -> bool | None:
        """Whether `uid`'s F1 follow-up Job is still running, read off the
        cluster (any replica answers the same); `False` in any mode but
        kubernetes, where none is ever scheduled; `None` when the cluster
        cannot be read."""
        if ai_seat_mode() != "kubernetes":
            return False
        try:
            return bool(k8s_seats.get().followup_running(uid))
        except Exception:  # noqa: BLE001 - unknown, and the caller says what that means
            return None

    def start_review_followup(
        self, *, uid: str, game_id: str, player: str, review_key: str | None = None
    ) -> dict[str, Any]:
        """FD7 gap 15 (parity item 15), completed: schedule the human seat
        `uid`'s own post-game review Job (`k8s_seats.build_review_job`,
        `mode: "review"` - a real DR3 narrative review declaration, not a
        DSL-development follow-up turn).

        **Kubernetes mode only, exactly like F1's own follow-up**: a review
        needs a pod of its own with a fresh /guides clone and the same push
        credentials, which only a kubernetes Job has. In `compose` (or any
        other mode) this answers `state: unavailable` with the reason - a
        human seat never gets an automatic review outside kubernetes,
        because compose mode has no follow-up mechanism at all for ANY
        seat, human or AI. Never raises: a cluster that refuses answers
        `state: failed`.

        `review_key` (FD7-r1) is this game's admin key
        (`lobby._start_human_seat_reviews` reads it off `store`) - carried
        straight into the Job's own assignment, never read or used here,
        since `app.declare_ai_review`'s AI-seat check is the only reader."""
        mode = ai_seat_mode()
        if mode != "kubernetes":
            return {
                "uid": uid,
                "mechanism": None,
                "state": "unavailable",
                "reason": (
                    f"AI_SEAT_MODE={mode}: a human seat's own post-game review runs only as a "
                    "kubernetes Job, with a /guides clone of its own - compose mode has no "
                    "follow-up mechanism at all, for a human seat or an AI one"
                ),
            }
        try:
            status = k8s_seats.get().start_review_followup(
                uid=uid,
                game_id=game_id,
                player=player,
                agent=AgentSettings.review_default(),
                review_key=review_key,
            )
        except Exception as exc:  # noqa: BLE001 - report, never raise
            return {
                "uid": uid,
                "mechanism": "kubernetes",
                "state": "failed",
                "reason": f"kubernetes review scheduling failed: {exc}",
            }
        return status

    def mechanism(self, uid: str) -> str | None:
        """What this registry holds for `uid` - `subprocess`, `wrapper` or
        `kubernetes` or `session` - or `None` when it holds nothing `release`
        would let go of. Never asks the driver, the cluster or the operator."""
        if self._session(uid) is not None:
            return session_seats.MECHANISM
        with self._lock:
            dispatched = self._dispatched.get(uid)
            if dispatched is not None:
                return dispatched.get("mechanism")
            return "subprocess" if uid in self._runners else None

    def status(self, uid: str) -> dict[str, Any] | None:
        """What is known about `uid` right now, or `None` for a uid nothing
        was ever started for.

        A uid whose last `start` came back a fallback answers that fallback
        rather than `None` - see `_fallbacks`: "we tried and could not" and
        "nobody has asked" are different answers, and only the first has a
        reason worth showing a human."""
        manager = self._session(uid)
        if manager is not None:
            return _not_stalled_while_controlled(manager.status(uid))
        with self._lock:
            dispatched = self._dispatched.get(uid)
            runner = self._runners.get(uid)
            fallback = self._fallbacks.get(uid)
        if dispatched is not None:
            if dispatched.get("mechanism") == "kubernetes":
                return _not_stalled_while_controlled(k8s_seats.get().status(uid))
            return _not_stalled_while_controlled(self._live_driver_status(dispatched))
        if runner is not None:
            return runner.status()
        return dict(fallback) if fallback is not None else None

    def stop(self, uid: str) -> bool:
        """Stop whatever is playing `uid`.

        For a kubernetes seat this deletes the Job outright (there is no
        "pause" for a Job the way `terminate()` pauses a subprocess), so the
        registry's own record of it must go too - `K8sSeats` has already
        forgotten the uid by the time `.stop()` returns, and leaving
        `_dispatched[uid]` behind would make a later `start()` for the same
        uid hand back that stale, now-nonexistent status forever instead of
        scheduling a fresh Job.
        """
        manager = self._session(uid)
        if manager is not None:
            return manager.stop(uid)
        with self._lock:
            dispatched = self._dispatched.get(uid)
            runner = self._runners.get(uid)
        if dispatched is not None and dispatched.get("mechanism") == "kubernetes":
            k8s_seats.get().stop(uid)
            with self._lock:
                self._dispatched.pop(uid, None)
                self._unavailable.pop(uid, None)
                self._fallbacks.pop(uid, None)
            return True
        if runner is None:
            return False
        runner.stop()
        return True

    def _release_from_driver(self, dispatched: dict[str, Any]) -> dict[str, Any]:
        """Tell the driver this seat is over, so the agent is free for the
        next game.

        This is the same end-of-match path the driver already runs when a game
        finishes (`retire`): the assignment is dropped and the agent's session
        ends, so the next dispatch gets a container with no memory of the
        abandoned game. It does NOT touch anything the continuous agent keeps
        on disk - the notes under `./memory` are a mounted volume neither this
        call nor the driver ever writes to. Never raises: a driver we cannot
        reach is reported, not propagated into the lobby's request.
        """
        base = dispatched.get("driver") or driver_url()
        payload = {"uid": dispatched.get("uid"), "game_id": dispatched.get("game_id")}
        try:
            with _driver_client(base) as client:
                response = client.post("/release", json=payload)
                if response.status_code >= 400:
                    return {
                        "released": False,
                        "reason": f"the driver answered {response.status_code}",
                    }
                return {"released": True, "driver": base, **response.json()}
        except Exception as exc:  # noqa: BLE001 - an unreachable driver is a released seat
            return {
                "released": False,
                "reason": f"the driver at {base} could not be reached: {exc}",
            }

    def release(self, uid: str) -> dict[str, Any]:
        """Forget this seat entirely, and stop whatever was playing it.

        What "reset the AI seat" means for one uid: a `subprocess`-mode runner
        is terminated, a `wrapper`-mode dispatch is handed back to the driver,
        a `kubernetes`-mode dispatch tells the driver sidecar then deletes the
        Job, and every record this registry kept under the uid - runner,
        dispatch, the reason it was unavailable - is dropped, so a stale
        status can never be polled back out of a finished game. The agent's
        own memory on disk is untouched; see `_release_from_driver` and
        `K8sSeats.release`.
        """
        manager = self._session(uid)
        if manager is not None:
            manager.stop(uid)
            with self._lock:
                self._unavailable.pop(uid, None)
                self._fallbacks.pop(uid, None)
            return {
                "uid": uid,
                "mechanism": session_seats.MECHANISM,
                "subprocess_stopped": False,
                "driver": None,
                "was_unavailable": None,
            }
        with self._lock:
            runner = self._runners.pop(uid, None)
            dispatched = self._dispatched.pop(uid, None)
            unavailable = self._unavailable.pop(uid, None)
            self._fallbacks.pop(uid, None)
            followup = self._followups.pop(uid, None)
        mechanism = dispatched.get("mechanism") if dispatched is not None else None
        if mechanism is None and runner is not None:
            mechanism = "subprocess"
        released: dict[str, Any] = {
            "uid": uid,
            "mechanism": mechanism,
            "subprocess_stopped": False,
            "driver": None,
            "was_unavailable": unavailable,
        }
        if runner is not None:
            released["subprocess_stopped"] = runner.running()
            runner.stop()
        if dispatched is not None:
            if mechanism == "kubernetes":
                released["driver"] = k8s_seats.get().release(uid)
            else:
                released["driver"] = self._release_from_driver(dispatched)
        elif followup is not None:
            # F1's follow-up Job this process scheduled, when the seat's own
            # dispatch is no longer held here (it finished and was
            # forgotten). A follow-up another replica scheduled is stopped
            # by that replica's reconcile once End or Forget takes the game
            # out of the live set.
            try:
                deleted = k8s_seats.get().release_followup(uid)
            except Exception as exc:  # noqa: BLE001 - a release never raises
                deleted = {"deleted": [], "reason": str(exc)}
            if deleted["deleted"]:
                released["mechanism"] = "kubernetes"
                released["driver"] = {"followup": deleted}
        return released


registry = AiSeatRegistry()
